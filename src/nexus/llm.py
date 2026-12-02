"""LLM layer for NEXUS agents.

One place that talks to the language model. It retries temporary failures
with exponential backoff, falls back to the next model in the list, and logs
every call (model, attempt, duration, tokens, error) for the agent activity log.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable

RETRYABLE = {429, 500, 502, 503, 504}   # busy or rate limited: wait and retry
SKIP_MODEL = {404}                      # model not available: try the next one
FATAL = {400, 401, 403}                 # bad request or bad key: stop now
# Comma-separated backup models, tried in order when the primary is busy.
DEFAULT_FALLBACKS = "gemini-3.8-flash,gemini-3.5-flash,gemini-2.5-flash"


class LLMError(RuntimeError):
    """Raised when no model could answer."""


@dataclass
class LLMCall:
    model: str
    attempt: int
    duration_ms: float
    ok: bool
    status: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    error: str | None = None


@dataclass
class LLMResult:
    text: str
    model: str
    calls: list[LLMCall] = field(default_factory=list)


def _status_of(exc: Exception) -> int | None:
    for attr in ("code", "status_code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    return None


class LLM:
    def __init__(self, models: list[str], client=None, max_retries: int = 3,
                 base_delay: float = 2.0, sleep: Callable[[float], None] = time.sleep):
        if not models:
            raise ValueError("at least one model is required")
        self.models = models
        self.max_retries = max_retries
        self.base_delay = base_delay
        self._sleep = sleep
        if client is None:
            from google import genai  # imported here so tests need no network
            client = genai.Client()
        self._client = client
        self.log: list[LLMCall] = []

    @classmethod
    def from_env(cls, **kwargs) -> "LLM":
        primary = os.environ.get("NEXUS_LLM_MODEL", "gemini-4-hydrogen")
        fallbacks = os.environ.get("NEXUS_LLM_FALLBACK", DEFAULT_FALLBACKS)
        models = [primary] + [m.strip() for m in fallbacks.split(",")]
        return cls(list(dict.fromkeys(m for m in models if m)), **kwargs)

    def generate(self, prompt: str, system: str | None = None) -> LLMResult:
        config = {"system_instruction": system} if system else None
        calls: list[LLMCall] = []
        last_error = "no attempt made"
        for model in self.models:
            for attempt in range(1, self.max_retries + 1):
                start = time.perf_counter()
                try:
                    response = self._client.models.generate_content(
                        model=model, contents=prompt, config=config)
                except Exception as exc:  # noqa: BLE001 - classified below
                    status = _status_of(exc)
                    call = LLMCall(model, attempt, self._ms(start), False, status,
                                   error=f"{type(exc).__name__}: {str(exc)[:200]}")
                    calls.append(call)
                    self.log.append(call)
                    last_error = call.error
                    if status in FATAL:
                        raise LLMError(f"{model} rejected the request ({status}): {call.error}") from exc
                    if status in RETRYABLE and attempt < self.max_retries:
                        self._sleep(self.base_delay * 2 ** (attempt - 1))
                        continue
                    break  # 404, unknown error, or retries used up: next model
                usage = getattr(response, "usage_metadata", None)
                call = LLMCall(model, attempt, self._ms(start), True, 200,
                               getattr(usage, "prompt_token_count", None),
                               getattr(usage, "candidates_token_count", None))
                calls.append(call)
                self.log.append(call)
                return LLMResult((response.text or "").strip(), model, calls)
        raise LLMError(f"all models failed; last error: {last_error}")

    @staticmethod
    def _ms(start: float) -> float:
        return round((time.perf_counter() - start) * 1000, 1)

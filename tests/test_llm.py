"""Tests for the LLM layer, using a fake client (no network, no API key)."""
import pytest

from nexus.llm import LLM, LLMError


class FakeError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


class FakeResponse:
    def __init__(self, text):
        self.text = text
        self.usage_metadata = type("U", (), {"prompt_token_count": 10,
                                             "candidates_token_count": 2})()


class FakeClient:
    """Plays a script: for each model, a list of outcomes (int = error code, str = reply)."""

    def __init__(self, script):
        self.script = {m: list(v) for m, v in script.items()}
        self.models = self
        self.seen = []

    def generate_content(self, model, contents, config=None):
        self.seen.append(model)
        outcome = self.script[model].pop(0)
        if isinstance(outcome, int):
            raise FakeError(outcome)
        return FakeResponse(outcome)


def make(script, models=("main", "backup")):
    sleeps = []
    llm = LLM(list(models), client=FakeClient(script), sleep=sleeps.append)
    return llm, sleeps


def test_success_first_try():
    llm, sleeps = make({"main": ["hello"]})
    result = llm.generate("hi")
    assert result.text == "hello" and result.model == "main"
    assert sleeps == [] and len(result.calls) == 1
    assert result.calls[0].tokens_in == 10


def test_retries_503_then_succeeds_with_backoff():
    llm, sleeps = make({"main": [503, 503, "ok"]})
    result = llm.generate("hi")
    assert result.text == "ok" and result.model == "main"
    assert sleeps == [2.0, 4.0]
    assert [c.ok for c in result.calls] == [False, False, True]


def test_falls_back_when_main_keeps_failing():
    llm, _ = make({"main": [503, 503, 503], "backup": ["from backup"]})
    result = llm.generate("hi")
    assert result.model == "backup" and result.text == "from backup"
    assert len(result.calls) == 4


def test_404_skips_model_without_retry():
    llm, sleeps = make({"main": [404], "backup": ["ok"]})
    result = llm.generate("hi")
    assert result.model == "backup" and sleeps == []


def test_bad_key_stops_immediately():
    llm, _ = make({"main": [401], "backup": ["never used"]})
    with pytest.raises(LLMError, match="401"):
        llm.generate("hi")
    assert llm._client.seen == ["main"]


def test_all_models_fail():
    llm, _ = make({"main": [503, 503, 503], "backup": [429, 429, 429]})
    with pytest.raises(LLMError, match="all models failed"):
        llm.generate("hi")
    assert len(llm.log) == 6


def test_from_env_reads_comma_separated_fallbacks(monkeypatch):
    monkeypatch.setenv("NEXUS_LLM_MODEL", "main")
    monkeypatch.setenv("NEXUS_LLM_FALLBACK", "b1, b2,main,,b3")
    llm = LLM.from_env(client=FakeClient({}))
    assert llm.models == ["main", "b1", "b2", "b3"]

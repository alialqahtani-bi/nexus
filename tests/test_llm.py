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


def test_busy_primary_moves_to_backup_without_waiting():
    llm, sleeps = make({"main": [503], "backup": ["from backup"]})
    result = llm.generate("hi")
    assert result.model == "backup" and result.text == "from backup"
    assert sleeps == [] and len(result.calls) == 2


def test_waits_only_when_every_model_is_busy():
    llm, sleeps = make({"main": [503, "ok"], "backup": [429]})
    result = llm.generate("hi")
    assert result.text == "ok" and result.model == "main"
    assert sleeps == [2.0]
    assert [c.ok for c in result.calls] == [False, False, True]


def test_404_model_is_not_tried_again():
    llm, sleeps = make({"main": [404], "backup": [503, "ok"]})
    result = llm.generate("hi")
    assert result.model == "backup"
    assert llm._client.seen == ["main", "backup", "backup"]


def test_bad_key_stops_immediately():
    llm, _ = make({"main": [401], "backup": ["never used"]})
    with pytest.raises(LLMError, match="401"):
        llm.generate("hi")
    assert llm._client.seen == ["main"]


def test_all_models_fail():
    llm, sleeps = make({"main": [503, 503, 503], "backup": [429, 429, 429]})
    with pytest.raises(LLMError, match="all models failed"):
        llm.generate("hi")
    assert len(llm.log) == 4 and sleeps == [2.0]  # 2 rounds by default


def test_all_models_missing_stops_without_waiting():
    llm, sleeps = make({"main": [404], "backup": [404]})
    with pytest.raises(LLMError, match="all models failed"):
        llm.generate("hi")
    assert sleeps == [] and len(llm.log) == 2


def test_from_env_reads_comma_separated_fallbacks(monkeypatch):
    monkeypatch.setenv("NEXUS_LLM_MODEL", "main")
    monkeypatch.setenv("NEXUS_LLM_FALLBACK", "b1, b2,main,,b3")
    llm = LLM.from_env(client=FakeClient({}))
    assert llm.models == ["main", "b1", "b2", "b3"]


def test_from_env_reads_timeout(monkeypatch):
    monkeypatch.setenv("NEXUS_LLM_TIMEOUT_S", "15")
    captured = {}

    class Spy(LLM):
        def __init__(self, models, **kw):
            captured.update(kw)
            super().__init__(models, **kw)

    Spy.from_env(client=FakeClient({}))
    assert captured["timeout_s"] == 15.0


def test_time_budget_stops_new_attempts():
    now = [0.0]
    llm = LLM(["main", "backup"], client=FakeClient({"main": [503, 503], "backup": [503, 503]}),
              sleep=lambda s: now.__setitem__(0, now[0] + s), budget_s=1.0, clock=lambda: now[0])
    with pytest.raises(LLMError, match="time budget"):
        llm.generate("hi")
    assert len(llm.log) == 2  # round 1 ran, the 2 s backoff used up the 1 s budget

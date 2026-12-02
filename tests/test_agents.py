"""Tests for the NEXUS agents with a scripted fake LLM and a fake database (offline)."""
import json
from types import SimpleNamespace

import pytest

from nexus.agents import core


class ScriptedLLM:
    """Returns the next scripted reply on each call and records the prompts."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def generate(self, prompt, system=None):
        self.prompts.append(prompt)
        return SimpleNamespace(text=self.replies.pop(0))


def allow_all(sql):
    return SimpleNamespace(allowed=True, sql=f"SELECT * FROM ({sql}) q LIMIT 1000",
                           reason="", tables=["mart.fact_sales"])


def deny_all(sql):
    return SimpleNamespace(allowed=False, sql="", reason="only SELECT is allowed", tables=[])


# ------------------------------------------------------------------ helpers
def test_parse_json_handles_fences_and_text():
    assert core.parse_json('```json\n{"route": "sql"}\n```') == {"route": "sql"}
    assert core.parse_json('Sure! {"sql": "SELECT 1"} done') == {"sql": "SELECT 1"}
    with pytest.raises(ValueError):
        core.parse_json("no json here")


def test_extract_numbers_ignores_citations_and_reads_arabic_digits():
    assert core.extract_numbers("Revenue 201,967,515.83 SAR [E1]") == [201967515.83]
    assert core.extract_numbers("الإيراد ١٢٣٫٥ ريال [E2]") == [123.5]


def test_number_supported_allows_rounding_only():
    assert core.number_supported(83.33, [83.3333333])
    assert core.number_supported(12, [12.0])
    assert not core.number_supported(84, [83.3333333])


# ------------------------------------------------------------------ agents
def test_orchestrator_is_deterministic_and_rejects_empty_or_huge_questions():
    assert core.orchestrator({"question": "Top branch?"})["route"] == "sql"
    assert core.orchestrator({"question": "   "})["route"] == "reject"
    out = core.orchestrator({"question": "x" * (core.MAX_QUESTION_CHARS + 1)})
    assert out["route"] == "reject" and out["log"][0]["ok"] is False


def test_orchestrator_sends_problem_questions_to_findings_without_llm():
    for q in ["ما المشكلات الحالية في الشركة؟", "وش المشاكل؟", "What problems do we have?",
              "Any anomalies or risks this month?"]:
        assert core.orchestrator({"question": q})["route"] == "findings", q
    for q in ["ما أعلى فرع إيرادًا؟", "Revenue of Riyadh in March", "Top 5 products by units"]:
        assert core.orchestrator({"question": q})["route"] == "sql", q


def test_sql_analyst_does_not_retry_when_llm_is_down():
    from nexus.llm import LLMError

    class DownLLM:
        def generate(self, prompt, system=None):
            raise LLMError("all models failed")
    out = core.sql_analyst({"question": "Top branch?"}, DownLLM(), allow_all)
    assert out["sql_attempts"] == core.MAX_SQL_ATTEMPTS and "LLM unavailable" in out["sql_error"]


def test_sql_analyst_can_reject_non_data_question():
    out = core.sql_analyst({"question": "Write a poem"},
                           ScriptedLLM(['{"route": "reject", "reason": "not data"}']), allow_all)
    assert out["route"] == "reject" and out["route_reason"] == "not data"


def test_sql_analyst_uses_guard_and_reports_rejection():
    llm = ScriptedLLM(['{"sql": "DELETE FROM mart.fact_sales"}'])
    out = core.sql_analyst({"question": "q"}, llm, deny_all)
    assert out["safe_sql"] == "" and "rejected by SQL guard" in out["sql_error"]
    assert out["sql_attempts"] == 1


def test_sql_analyst_retry_prompt_contains_previous_error():
    llm = ScriptedLLM(['{"sql": "SELECT 1"}'])
    core.sql_analyst({"question": "q", "sql_error": "column x does not exist", "sql_attempts": 1},
                     llm, allow_all)
    assert "column x does not exist" in llm.prompts[0]


def test_executor_creates_numbered_evidence():
    out = core.executor({"safe_sql": "SELECT 1", "evidence": [{"id": "E1"}]},
                        lambda sql: (["total"], [[100.5]]))
    assert out["evidence"][0]["id"] == "E2" and out["evidence"][0]["rows"] == [[100.5]]


def test_executor_reports_database_error():
    def boom(sql):
        raise RuntimeError('column "x" does not exist\nLINE 1')
    out = core.executor({"safe_sql": "SELECT x"}, boom)
    assert out["sql_error"] == 'database error: column "x" does not exist'


def test_validator_accepts_supported_numbers():
    state = {"question": "Top branch in 2026?",
             "answer": "Riyadh led with 1,234.50 SAR [E1].",
             "evidence": [{"id": "E1", "columns": ["city", "revenue"], "rows": [["Riyadh", 1234.5]]}]}
    assert core.validator(state)["validation"]["ok"] is True


def test_validator_rejects_invented_number():
    state = {"question": "Revenue?", "answer": "Revenue was 999 SAR [E1].",
             "evidence": [{"id": "E1", "columns": ["revenue"], "rows": [[1234.5]]}]}
    v = core.validator(state)["validation"]
    assert v["ok"] is False and v["unsupported"] == [999.0]


def test_validator_requires_citation():
    state = {"question": "Revenue?", "answer": "Revenue was 1234.5 SAR.",
             "evidence": [{"id": "E1", "columns": ["revenue"], "rows": [[1234.5]]}]}
    assert "answer does not cite evidence" in core.validator(state)["validation"]["problems"]


# ------------------------------------------------------------------ full graph (needs langgraph)
def test_full_graph_retries_after_db_error_then_validates():
    pytest.importorskip("langgraph")
    from nexus.agents.graph import ask

    llm = ScriptedLLM([
        '{"route": "sql", "sql": "SELECT bad FROM mart.fact_sales"}',
        '{"sql": "SELECT SUM(revenue) AS total FROM mart.fact_sales"}',
        "Total revenue is 201,967,515.83 SAR [E1].",
    ])
    calls = []

    def fake_db(sql):
        calls.append(sql)
        if "bad" in sql:
            raise RuntimeError('column "bad" does not exist')
        return ["total"], [[201967515.83]]

    state = ask("What is total revenue?", llm, allow_all, fake_db)
    assert state["validation"]["ok"] is True
    assert state["sql_attempts"] == 2 and len(calls) == 2
    assert len(llm.prompts) == 3  # 2 SQL attempts + writer; routing costs no extra LLM call
    agents = [e["agent"] for e in state["log"]]
    assert agents == ["orchestrator", "sql_analyst", "executor", "sql_analyst",
                      "executor", "writer", "validator"]


def test_full_graph_stops_on_reject():
    pytest.importorskip("langgraph")
    from nexus.agents.graph import ask

    llm = ScriptedLLM(['{"route": "reject", "reason": "not data"}'])
    state = ask("Write me a poem", llm, allow_all, lambda sql: ([], []))
    assert state["route"] == "reject" and "answer" not in state
    assert len(llm.prompts) == 1
    assert [e["agent"] for e in state["log"]] == ["orchestrator", "sql_analyst"]


def test_real_sql_guard_blocks_llm_delete():
    pytest.importorskip("sqlglot")
    from nexus.sql_guard import validate

    llm = ScriptedLLM(['{"sql": "DELETE FROM mart.fact_sales"}'])
    out = core.sql_analyst({"question": "q"}, llm, validate)
    assert out["safe_sql"] == "" and "rejected by SQL guard" in out["sql_error"]


def test_writer_falls_back_to_evidence_when_llm_fails():
    class DownLLM:
        def generate(self, prompt, system=None):
            raise RuntimeError("503 UNAVAILABLE")
    state = {"question": "Top branch?", "evidence": [
        {"id": "E1", "columns": ["city", "total_revenue"], "rows": [["Riyadh", 40123456.78]], "row_count": 1}]}
    out = core.writer(state, DownLLM())
    assert out["writer_fallback"] is True and "Riyadh" in out["answer"] and "[E1]" in out["answer"]
    assert core.validator(dict(state, answer=out["answer"]))["validation"]["ok"] is True


# ------------------------------------------------------------------ findings route (detectors as evidence)
FINDINGS = [
    {"detector": "D2", "type": "cost_spike", "entity": {"branch_id": "B05", "expense_type": "rent"},
     "since": "2026-06-01", "summary": "B05 rent at 157% of baseline",
     "metrics": {"branch_id": "B05", "expense_type": "rent", "ratio": 1.57, "peer_median": 1.01}},
    {"detector": "D1", "type": "sales_decline", "entity": {"branch_id": "B07"},
     "since": "2026-05-01", "summary": "B07 units at 63% of baseline",
     "metrics": {"branch_id": "B07", "ratio": 0.63, "peer_median": 0.97}},
]


def test_sql_analyst_routes_general_problem_questions_to_findings():
    out = core.sql_analyst({"question": "What problems do we have?"},
                           ScriptedLLM(['{"route": "findings", "reason": "general"}']), allow_all)
    assert out["route"] == "findings" and "sql" not in out


def test_findings_agent_builds_prioritised_evidence_with_arabic_details():
    out = core.findings_agent({"question": "q", "evidence": []}, lambda: FINDINGS)
    e = out["evidence"][0]
    assert e["id"] == "E1" and e["row_count"] == 2
    assert [r[1] for r in e["rows"]] == ["D1", "D2"]  # high priority (sales decline) first
    assert "B05" in e["rows"][1][6] and "157%" in e["rows"][1][6]


def test_findings_answer_is_validated_against_detector_evidence():
    out = core.findings_agent({"question": "q", "evidence": []}, lambda: FINDINGS)
    state = {"question": "ما المشكلات؟", "evidence": out["evidence"],
             "answer": "توجد 2 مشكلتان: إيجار B05 عند 157% [E1]، ومبيعات B07 عند 63% [E1]."}
    assert core.validator(state)["validation"]["ok"] is True
    state["answer"] = "إيجار B05 عند 190% [E1]."
    assert core.validator(state)["validation"]["ok"] is False


def test_findings_agent_reports_detector_failure():
    def broken():
        raise RuntimeError("database down")
    out = core.findings_agent({"question": "q"}, broken)
    assert "evidence" not in out and out["log"][0]["ok"] is False


def test_full_graph_findings_route_uses_detectors_not_sql():
    pytest.importorskip("langgraph")
    from nexus.agents.graph import ask

    # Keyword route: no LLM call at all - findings are listed directly.
    llm = ScriptedLLM([])
    sql_calls = []
    state = ask("ما المشكلات الحالية؟", llm, allow_all,
                lambda sql: sql_calls.append(sql) or ([], []), run_findings=lambda: FINDINGS)
    assert state["validation"]["ok"] is True and sql_calls == [] and llm.prompts == []
    assert "157%" in state["answer"]
    assert [e["agent"] for e in state["log"]] == ["orchestrator", "findings", "writer", "validator"]

    # Wording the keywords miss: the SQL analyst routes it to findings.
    llm = ScriptedLLM(['{"route": "findings", "reason": "general"}'])
    state = ask("How is the business doing overall?", llm, allow_all,
                lambda sql: ([], []), run_findings=lambda: FINDINGS)
    assert [e["agent"] for e in state["log"]] == ["orchestrator", "sql_analyst", "findings",
                                                  "writer", "validator"]


def test_findings_fallback_answer_is_readable_arabic_and_validated():
    out = core.findings_agent({"question": "q", "evidence": []}, lambda: FINDINGS)
    answer = core.evidence_answer(out["evidence"], "ما المشكلات؟")
    assert "نتائج المحللين" in answer and "157%" in answer and answer.count("[E1]") == 2
    state = {"question": "ما المشكلات؟", "evidence": out["evidence"], "answer": answer}
    assert core.validator(state)["validation"]["ok"] is True
    assert "AI writer unavailable" in core.evidence_answer(out["evidence"], "What problems?")


def test_writer_lists_findings_without_llm():
    out = core.findings_agent({"question": "q", "evidence": []}, lambda: FINDINGS)
    state = {"question": "What problems?", "route": "findings", "evidence": out["evidence"]}
    w = core.writer(state, ScriptedLLM([]))
    assert w["answer"].startswith("Verified analyst findings") and w["log"][0]["ok"] is True

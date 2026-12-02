"""Web interface: JSON API with fake database/LLM, and the HTTP server end to end."""
import json
import sys
import threading
import urllib.request
from decimal import Decimal
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus.web import api


def allow_all(sql):
    return SimpleNamespace(allowed=True, sql=sql, reason="", tables=[])


def fake_select(sql):
    if "first_month" in sql:
        return (["first_month", "last_month", "revenue", "cogs", "gross_profit", "gross_margin_pct",
                 "opex", "operating_profit", "units"],
                [(date(2025, 6, 1), date(2026, 11, 1), Decimal("100.50"), Decimal("60"), Decimal("40.50"),
                  Decimal("40.30"), Decimal("10"), Decimal("30.50"), 7)])
    if "GROUP BY s.month" in sql:
        return (["month", "revenue", "gross_profit"],
                [(date(2026, 1, 1), Decimal("50.25"), Decimal("20")), (date(2026, 2, 1), Decimal("50.25"), Decimal("20.5"))])
    return ([], [])  # detectors: no findings


def test_overview_returns_kpis_trend_and_findings_as_json():
    data = api.overview(fake_select, allow_all)
    assert data["kpi"]["revenue"] == Decimal("100.50") and len(data["monthly"]) == 2
    assert data["findings"] == [] and data["detectors_total"] == 7
    text = api.dumps(data).decode("utf-8")
    assert '"revenue": 100.5' in text and '"first_month": "2025-06-01"' in text


def test_overview_refuses_sql_the_guard_rejects():
    deny = lambda sql: SimpleNamespace(allowed=False, sql="", reason="nope", tables=[])  # noqa: E731
    with pytest.raises(ValueError, match="SQL guard"):
        api.overview(fake_select, deny)


def test_answer_validates_question_and_returns_agent_trace():
    assert api.answer("   ", None, None, allow_all, fake_select)["ok"] is False
    assert api.answer("x" * 501, None, None, allow_all, fake_select)["ok"] is False

    llm = SimpleNamespace(log=[SimpleNamespace(model="m", ok=True, status=200, duration_ms=1500, error=None)])
    state = {"route": "sql", "answer": "B01 [E1]", "validation": {"ok": True, "numbers_checked": 1},
             "evidence": [{"id": "E1", "sql": "SELECT 1", "columns": ["a"], "rows": [[1]], "row_count": 1}],
             "log": [{"agent": "writer", "action": "write", "ok": True, "detail": "", "ms": 1.0}]}
    out = api.answer("Top branch?", lambda q, l, g, r: state, lambda: llm, allow_all, fake_select)
    assert out["ok"] and out["answer"] == "B01 [E1]" and out["llm_calls"][0]["seconds"] == 1.5


def test_page_uses_text_nodes_not_innerhtml():
    page = (Path(__file__).resolve().parents[1] / "src/nexus/web/static/index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in page and 'dir="rtl"' in page


def test_http_server_end_to_end(monkeypatch):
    pytest.importorskip("psycopg")
    pytest.importorskip("langgraph")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import web

    monkeypatch.setattr(web, "run_select", fake_select)
    monkeypatch.setattr(web, "validate", allow_all)
    monkeypatch.setattr(web, "ask", lambda q, llm, g, r: {"route": "sql", "answer": "ok [E1]",
                                                           "validation": {"ok": True}, "evidence": [], "log": []})
    monkeypatch.setattr(web, "make_llm", lambda: SimpleNamespace(log=[]))
    server = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert b"NEXUS" in urllib.request.urlopen(base + "/").read()
        overview = json.loads(urllib.request.urlopen(base + "/api/overview").read())
        assert overview["kpi"]["units"] == 7
        req = urllib.request.Request(base + "/api/ask", data=json.dumps({"question": "q?"}).encode(),
                                     headers={"Content-Type": "application/json"})
        assert json.loads(urllib.request.urlopen(req).read())["answer"] == "ok [E1]"
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/etc/passwd")
    finally:
        server.shutdown()

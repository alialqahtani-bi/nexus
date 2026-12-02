"""JSON API behind the web page. Pure functions: the server passes in the
database runner and the LLM factory, so everything here is testable with fakes.

Every number shown in the page comes from these functions, i.e. from SQL that
passed the SQL guard and ran with the read-only role.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import decimal
import json
import time
from typing import Callable

from nexus.detectors import run_detectors
from nexus.report import KPI_SQL, PRIORITY, PRIORITY_LABEL, TITLES, arabic_summary

MONTHLY_SQL = """
SELECT s.month, ROUND(SUM(s.revenue), 2) AS revenue, ROUND(SUM(s.revenue - s.cogs), 2) AS gross_profit
FROM mart.fact_sales AS s GROUP BY s.month ORDER BY s.month"""

MAX_QUESTION_CHARS = 500


def to_jsonable(value):
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def dumps(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, default=to_jsonable).encode("utf-8")


def _guarded(sql: str, guard: Callable) -> str:
    verdict = guard(sql)
    if not verdict.allowed:
        raise ValueError(f"SQL guard rejected the query: {verdict.reason}")
    return verdict.sql


def overview(run_select: Callable, guard: Callable) -> dict:
    """KPIs, monthly trend and the detector findings, for the dashboard."""
    start = time.perf_counter()
    cols, rows = run_select(_guarded(KPI_SQL, guard))
    kpi = dict(zip(cols, rows[0])) if rows else {}
    cols, rows = run_select(_guarded(MONTHLY_SQL, guard))
    monthly = [dict(zip(cols, r)) for r in rows]
    findings, log = run_detectors(run_select, guard=guard)
    items = []
    for f in sorted((dataclasses.asdict(x) for x in findings),
                    key=lambda f: (PRIORITY.get(f["type"], 9), f.get("since") or "")):
        items.append({"detector": f["detector"], "type": f["type"],
                      "title": TITLES.get(f["type"], f["type"]),
                      "priority": PRIORITY_LABEL.get(PRIORITY.get(f["type"], 3), ""),
                      "priority_rank": PRIORITY.get(f["type"], 3),
                      "since": f.get("since"), "details": arabic_summary(f), "sql": f["sql"]})
    return {"kpi": kpi, "monthly": monthly, "findings": items,
            "detectors_ok": sum(1 for x in log if x["ok"]), "detectors_total": len(log),
            "seconds": round(time.perf_counter() - start, 2)}


def answer(question: str, ask: Callable, llm_factory: Callable, guard: Callable,
           run_select: Callable) -> dict:
    """Run the agent workflow for one question and return what the page shows."""
    question = (question or "").strip()
    if not question or len(question) > MAX_QUESTION_CHARS:
        return {"ok": False, "error": f"السؤال فارغ أو أطول من {MAX_QUESTION_CHARS} حرف"}
    llm = llm_factory()
    start = time.perf_counter()
    state = ask(question, llm, guard, run_select)
    calls = getattr(llm, "log", [])
    return {
        "ok": True,
        "question": question,
        "route": state.get("route"),
        "route_reason": state.get("route_reason", ""),
        "answer": state.get("answer", ""),
        "validation": state.get("validation", {}),
        "evidence": state.get("evidence", []),
        "log": state.get("log", []),
        "llm_calls": [{"model": c.model, "ok": c.ok, "status": c.status,
                       "seconds": round(c.duration_ms / 1000, 1), "error": (c.error or "")[:120]}
                      for c in calls],
        "seconds": round(time.perf_counter() - start, 1),
    }

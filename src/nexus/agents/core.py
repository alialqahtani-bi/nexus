"""NEXUS agents - the work each agent does, independent of the graph library.

Agents:
  orchestrator  (deterministic)  checks the question is usable (not empty, not too long) and sends
                                 obvious "what problems do we have?" questions straight to findings
  sql_analyst   (LLM + guard)    decides if company data can answer it; if yes writes one SELECT,
                                 which the SQL guard must approve (one LLM call does both)
  executor      (deterministic)  runs the approved SQL with the read-only role; result = evidence
  findings      (deterministic)  for "what problems do we have?" questions: runs the 7 analyst
                                 detectors and turns their findings into evidence (no LLM SQL)
  writer        (LLM)            writes the answer from the evidence only, citing [E1], [E2] ...
  validator     (deterministic)  every number in the answer must exist in the evidence
"""
from __future__ import annotations

import datetime as dt
import decimal
import json
import re
import time
from typing import Any, Callable

from nexus.catalog import MART_CATALOG
from nexus.llm import LLMError

MAX_SQL_ATTEMPTS = 3
MAX_EVIDENCE_ROWS = 50

MAX_QUESTION_CHARS = 500

# General "what is wrong?" questions (Arabic and English). These go straight to the
# detector findings with no LLM routing call. Questions about one metric do not match.
PROBLEM_QUESTION = re.compile(
    r"(مشكل|مشاكل|مخاطر|تنبيه|تنبيهات|شذوذ|ما الخطأ|وش الغلط|يحتاج انتباه|تحتاج انتباه"
    r"|\bproblems?\b|\bissues?\b|\brisks?\b|\banomal|\balerts?\b|what.{0,20}wrong"
    r"|needs? attention)", re.IGNORECASE)

SQL_SYSTEM = """You are a PostgreSQL analyst for a retail analytics system.
If the question cannot be answered from the company data described below, reply with JSON only:
{"route": "reject", "reason": "<short>"}.
If the question asks in general what problems, risks, anomalies, alerts or issues the business has,
or what needs attention or action now (not one specific metric), reply with JSON only:
{"route": "findings", "reason": "<short>"}. The analyst detectors already answer that.
Otherwise write ONE read-only SELECT query that answers the question.
Rules: only tables in schema mart, always schema-qualified (mart.fact_sales); no INSERT/UPDATE/DELETE/DDL;
aggregate in SQL; ROUND money and ratios to 2 decimals; compute every number the answer needs
(totals, differences, percentages) inside the query; return at most 50 rows.
Reply with JSON only: {"route": "sql", "sql": "<query>", "explanation": "<one sentence>"}.
""" + MART_CATALOG

WRITER_SYSTEM = """You write short answers for business managers.
Use ONLY the evidence tables given. Copy numbers exactly as they appear in the evidence
(you may round to 2 decimals). Never estimate, never compute new numbers, never use K/M abbreviations.
Cite the evidence id after each fact, like [E1]. Answer in the same language as the question.
If the evidence is empty, say that no data was found."""


# ------------------------------------------------------------------ helpers
def parse_json(text: str) -> dict:
    """Extract the first JSON object from an LLM reply (handles ```json fences)."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError(f"no JSON object in reply: {text[:120]!r}")
        candidate = text[start:end + 1]
    return json.loads(candidate)


def to_jsonable(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def log_entry(agent: str, action: str, ok: bool, detail: str, start: float) -> dict:
    return {"agent": agent, "action": action, "ok": ok, "detail": detail[:300],
            "ms": round((time.perf_counter() - start) * 1000, 1)}


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


def extract_numbers(text: str) -> list[float]:
    """All numbers in a text. Ignores evidence citations like [E1]. Handles Arabic digits."""
    text = re.sub(r"\[E\d+\]", " ", str(text).translate(_ARABIC_DIGITS))
    numbers = []
    for match in _NUMBER.findall(text):
        cleaned = match.replace(",", "")
        try:
            numbers.append(float(cleaned))
        except ValueError:
            continue
    return numbers


def number_supported(value: float, allowed: list[float]) -> bool:
    for b in allowed:
        if abs(value - b) < 1e-9:
            return True
        for digits in range(0, 5):
            if abs(value - round(b, digits)) < 1e-9:
                return True
    return False


# ------------------------------------------------------------------ agents
def orchestrator(state: dict, llm=None) -> dict:
    """Cheap entry check, no LLM call. The data/not-data decision is made by the
    SQL analyst in the same call that writes the query (saves one LLM round trip)."""
    start = time.perf_counter()
    question = (state.get("question") or "").strip()
    if not question:
        route, reason = "reject", "empty question"
    elif len(question) > MAX_QUESTION_CHARS:
        route, reason = "reject", f"question longer than {MAX_QUESTION_CHARS} characters"
    elif PROBLEM_QUESTION.search(question):
        route, reason = "findings", "general problems question: analyst detectors answer it"
    else:
        route, reason = "sql", "passed to SQL analyst"
    return {"route": route, "route_reason": reason,
            "log": [log_entry("orchestrator", "route", route != "reject", f"{route}: {reason}", start)]}


def sql_analyst(state: dict, llm, guard: Callable) -> dict:
    start = time.perf_counter()
    attempts = state.get("sql_attempts", 0) + 1
    prompt = f"Question: {state['question']}"
    if state.get("sql_error"):
        prompt += f"\n\nYour previous query failed: {state['sql_error']}\nWrite a corrected query."
    try:
        reply = parse_json(llm.generate(prompt, system=SQL_SYSTEM).text)
        if reply.get("route") == "findings" and not reply.get("sql"):
            return {"sql_attempts": attempts, "route": "findings",
                    "route_reason": str(reply.get("reason", "general problems question")),
                    "log": [log_entry("sql_analyst", "route", True, "findings: use analyst detectors", start)]}
        if reply.get("route") == "reject" and not reply.get("sql"):
            reason = str(reply.get("reason", "not answerable from company data"))
            return {"sql_attempts": attempts, "route": "reject", "route_reason": reason,
                    "log": [log_entry("sql_analyst", "route", False, f"reject: {reason}", start)]}
        sql = str(reply.get("sql", "")).strip()
    except LLMError as exc:
        # Every model is down or the time budget is used up: retrying cannot help.
        return {"sql_attempts": MAX_SQL_ATTEMPTS, "sql": "", "safe_sql": "",
                "sql_error": f"LLM unavailable: {exc}",
                "log": [log_entry("sql_analyst", "write_sql", False, f"LLM unavailable: {exc}", start)]}
    except Exception as exc:  # noqa: BLE001
        return {"sql_attempts": attempts, "sql": "", "safe_sql": "", "sql_error": f"bad reply: {exc}",
                "log": [log_entry("sql_analyst", "write_sql", False, f"bad reply: {exc}", start)]}
    verdict = guard(sql)
    if not verdict.allowed:
        return {"sql_attempts": attempts, "sql": sql, "safe_sql": "",
                "sql_error": f"rejected by SQL guard: {verdict.reason}",
                "log": [log_entry("sql_guard", "check", False, verdict.reason, start)]}
    return {"sql_attempts": attempts, "sql": sql, "safe_sql": verdict.sql, "sql_error": "",
            "log": [log_entry("sql_analyst", "write_sql", True, f"approved; tables {verdict.tables}", start)]}


def executor(state: dict, run_select: Callable) -> dict:
    start = time.perf_counter()
    if not state.get("safe_sql"):
        return {"log": [log_entry("executor", "skip", False, "no approved SQL", start)]}
    try:
        columns, rows = run_select(state["safe_sql"])
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return {"sql_error": f"database error: {msg}",
                "log": [log_entry("executor", "run_sql", False, msg, start)]}
    evidence_id = f"E{len(state.get('evidence', [])) + 1}"
    clean_rows = [[to_jsonable(v) for v in row] for row in rows[:MAX_EVIDENCE_ROWS]]
    item = {"id": evidence_id, "sql": state["safe_sql"], "columns": list(columns),
            "rows": clean_rows, "row_count": len(rows)}
    return {"evidence": [item], "sql_error": "",
            "log": [log_entry("executor", "run_sql", True, f"{evidence_id}: {len(rows)} rows", start)]}


def findings_agent(state: dict, run_findings: Callable) -> dict:
    """Evidence from the deterministic detectors. run_findings() returns finding dicts
    (detector, type, entity, since, summary, metrics)."""
    from nexus.report import PRIORITY, PRIORITY_LABEL, TITLES, arabic_summary

    start = time.perf_counter()
    try:
        findings = run_findings()
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return {"log": [log_entry("findings", "run_detectors", False, msg, start)]}
    findings = sorted(findings, key=lambda f: (PRIORITY.get(f["type"], 9), f.get("since") or ""))
    columns = ["finding_no", "detector", "problem", "priority", "entity", "since",
               "details_ar", "details_en"]
    rows = []
    for no, f in enumerate(findings, start=1):
        entity = ", ".join(f"{k}={v}" for k, v in (f.get("entity") or {}).items())
        rows.append([no, f["detector"], TITLES.get(f["type"], f["type"]),
                     PRIORITY_LABEL.get(PRIORITY.get(f["type"], 3), ""), entity,
                     f.get("since") or "", arabic_summary(f), f.get("summary", "")])
    evidence_id = f"E{len(state.get('evidence', [])) + 1}"
    item = {"id": evidence_id, "sql": "analyst detectors D1-D7 (see .\\nexus.ps1 detect)",
            "columns": columns, "rows": rows[:MAX_EVIDENCE_ROWS], "row_count": len(rows)}
    return {"evidence": [item],
            "log": [log_entry("findings", "run_detectors", True,
                              f"{evidence_id}: {len(rows)} finding(s)", start)]}


ARABIC = re.compile(r"[\u0600-\u06FF]")


def evidence_answer(evidence: list, question: str = "", llm_down: bool = True) -> str:
    """Plain answer built from the evidence itself, used when the LLM writer is unavailable."""
    if not evidence:
        return ""
    arabic = bool(ARABIC.search(question))
    if len(evidence) == 1 and "details_ar" in evidence[0]["columns"]:
        # Detector findings: one readable line per problem, in the question's language.
        e, cols = evidence[0], evidence[0]["columns"]
        idx = {c: cols.index(c) for c in cols}
        if llm_down:
            head = (f"(المساعد اللغوي غير متاح الآن - هذه نتائج المحللين المتحقق منها مباشرة، {e['row_count']} نتيجة)"
                    if arabic else
                    f"(AI writer unavailable - verified analyst findings shown directly, {e['row_count']} finding(s))")
        else:
            head = (f"نتائج المحللين المتحقق منها، {e['row_count']} نتيجة مرتبة حسب الأولوية:"
                    if arabic else
                    f"Verified analyst findings, {e['row_count']} finding(s) by priority:")
        lines = [head]
        for row in e["rows"]:
            detail = row[idx["details_ar"]] if arabic else row[idx["details_en"]]
            lines.append(f"{row[idx['finding_no']]}. [{row[idx['priority']]}] {row[idx['problem']]}: "
                         f"{detail} [{e['id']}]")
        return "\n".join(lines)
    lines = ["(AI writer unavailable - showing the verified query result directly)"]
    for e in evidence:
        for row in e["rows"][:10]:
            pairs = ", ".join(f"{c}: {v}" for c, v in zip(e["columns"], row))
            lines.append(f"- {pairs} [{e['id']}]")
        if e["row_count"] > 10:
            lines.append(f"- ... {e['row_count'] - 10} more row(s) [{e['id']}]")
    return "\n".join(lines)


def writer(state: dict, llm) -> dict:
    start = time.perf_counter()
    evidence = state.get("evidence", [])
    if state.get("route") == "findings" and evidence:
        # The detector findings are already a complete, verified answer: list them
        # directly (about 2 s in total) instead of waiting for the LLM to rephrase them.
        answer = evidence_answer(evidence, state.get("question", ""), llm_down=False)
        return {"answer": answer,
                "log": [log_entry("writer", "list_findings", True, "deterministic list, no LLM", start)]}
    blocks = [f"[{e['id']}] columns: {e['columns']}\nrows: {json.dumps(e['rows'], ensure_ascii=False)}"
              for e in evidence]
    prompt = f"Question: {state['question']}\n\nEvidence:\n" + ("\n\n".join(blocks) or "(none)")
    try:
        answer = llm.generate(prompt, system=WRITER_SYSTEM).text
    except Exception as exc:  # noqa: BLE001
        answer = evidence_answer(evidence, state.get("question", ""))
        detail = f"LLM failed, used evidence fallback: {exc}" if answer else str(exc)
        return {"answer": answer, "writer_fallback": bool(answer),
                "log": [log_entry("writer", "write", False, detail, start)]}
    return {"answer": answer, "log": [log_entry("writer", "write", True, f"{len(answer)} chars", start)]}


def validator(state: dict) -> dict:
    start = time.perf_counter()
    answer = state.get("answer", "")
    evidence = state.get("evidence", [])
    allowed = extract_numbers(state.get("question", ""))
    for e in evidence:
        for row in e["rows"]:
            for cell in row:
                if isinstance(cell, (int, float)) and not isinstance(cell, bool):
                    allowed.append(float(cell))
                else:
                    allowed.extend(extract_numbers(str(cell)))
    found = extract_numbers(answer)
    unsupported = [n for n in found if not number_supported(n, allowed)]
    cited = bool(re.search(r"\[E\d+\]", answer))
    problems = []
    if not answer:
        problems.append("empty answer")
    if not evidence:
        problems.append("no evidence")
    if evidence and not cited:
        problems.append("answer does not cite evidence")
    if unsupported:
        problems.append("numbers not in evidence: " + ", ".join(f"{n:g}" for n in unsupported))
    ok = not problems
    result = {"ok": ok, "numbers_checked": len(found), "unsupported": unsupported, "problems": problems}
    return {"validation": result,
            "log": [log_entry("validator", "check", ok,
                              f"{len(found)} numbers checked" if ok else "; ".join(problems), start)]}

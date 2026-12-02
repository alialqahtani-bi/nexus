r"""Ask NEXUS a business question.

    .\nexus.ps1 ask "Which branch had the highest revenue in 2026?"

Runs the agent workflow (orchestrator -> SQL analyst -> SQL guard -> executor ->
writer -> validator; general "what problems do we have?" questions use the analyst
detectors as evidence instead of new SQL) against the real database with the READ-ONLY role, prints the
answer with its evidence and validation, and appends the run to logs/agent_runs.jsonl.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import psycopg  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from nexus.agents.graph import ask  # noqa: E402
from nexus.llm import LLM  # noqa: E402
from nexus.sql_guard import validate  # noqa: E402

load_dotenv(ROOT / ".env")


def run_select(sql):
    with psycopg.connect(
        host=os.environ["NEXUS_DB_HOST"], port=os.environ["NEXUS_DB_PORT"],
        dbname=os.environ["NEXUS_DB_NAME"], user=os.environ["NEXUS_READER_USER"],
        password=os.environ["NEXUS_READER_PASSWORD"], connect_timeout=10,
    ) as conn, conn.cursor() as cur:
        cur.execute(sql)
        return [d.name for d in cur.description], cur.fetchall()


def main():
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print('Usage: .\\nexus.ps1 ask "your question"')
        return 2
    question = sys.argv[1].strip()
    # One question may spend at most NEXUS_ASK_BUDGET_S seconds on the LLM (default 90).
    llm = LLM.from_env(budget_s=float(os.environ.get("NEXUS_ASK_BUDGET_S", "90")))
    start = time.perf_counter()
    state = ask(question, llm, validate, run_select)
    seconds = time.perf_counter() - start

    print("=" * 72)
    print("QUESTION:", question)
    print("=" * 72)
    if state.get("route") == "reject":
        print("Not a data question for NEXUS:", state.get("route_reason", ""))
    else:
        v = state.get("validation", {})
        print(state.get("answer", "(no answer)"))
        print("-" * 72)
        for e in state.get("evidence", []):
            print(f"[{e['id']}] {e['row_count']} row(s) from:\n    {e['sql']}")
        print("-" * 72)
        if v.get("ok"):
            print(f"VALIDATED: {v['numbers_checked']} number(s) checked against the evidence")
        else:
            print("NOT VALIDATED:", "; ".join(v.get("problems", [])))
    print("-" * 72)
    print("Agent activity:")
    for item in state.get("log", []):
        print(f"  {'OK ' if item['ok'] else 'ERR'} {item['agent']:<12} {item['action']:<10} "
              f"{item['ms']:>8.1f} ms  {item['detail']}")
    calls = llm.log
    print("LLM calls:")
    for c in calls:
        status = "OK " if c.ok else f"ERR {c.status or ''}".strip()
        print(f"  {status:<8} {c.model:<22} {c.duration_ms / 1000:>6.1f} s  {(c.error or '')[:70]}")
    tokens = sum((c.tokens_in or 0) + (c.tokens_out or 0) for c in calls)
    print(f"LLM calls: {len(calls)} | tokens: {tokens} | total time: {seconds:.1f} s")

    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    record = {
        "time": datetime.now(timezone.utc).isoformat(), "question": question,
        "route": state.get("route"), "answer": state.get("answer"),
        "validation": state.get("validation"), "evidence_sql": [e["sql"] for e in state.get("evidence", [])],
        "log": state.get("log", []), "llm_calls": len(calls), "tokens": tokens, "seconds": round(seconds, 2),
    }
    with open(logs / "agent_runs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    return 0 if state.get("route") == "reject" or state.get("validation", {}).get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())

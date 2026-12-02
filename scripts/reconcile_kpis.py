"""NEXUS - live cross-engine reconciliation.

Computes every registered KPI twice: with SQL on PostgreSQL (read-only role)
and with DAX on the Power BI semantic model (read-only MCP). A KPI is
VERIFIED only when both engines agree.
"""
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import psycopg  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from nexus.metrics import AGENT_RUN_METRICS, build_dax, build_sql, reconcile  # noqa: E402
from nexus.tools.powerbi_mcp import PowerBIMCP  # noqa: E402

load_dotenv(ROOT / ".env")


def run_sql(query):
    with psycopg.connect(
        host=os.environ["NEXUS_DB_HOST"],
        port=os.environ["NEXUS_DB_PORT"],
        dbname=os.environ["NEXUS_DB_NAME"],
        user=os.environ["NEXUS_READER_USER"],
        password=os.environ["NEXUS_READER_PASSWORD"],
        connect_timeout=10,
    ) as conn, conn.cursor() as cur:
        cur.execute(query)
        names = [d.name for d in cur.description]
        return dict(zip(names, cur.fetchone()))


async def run_dax(query):
    async with PowerBIMCP() as pbi:
        await pbi.connect()
        rows = await pbi.execute_dax(query)
        return rows[0] if rows else {}, pbi.calls


async def main():
    metrics = AGENT_RUN_METRICS
    print("[1/3] SQL engine  (PostgreSQL, role nexus_reader)...")
    sql_row = run_sql(build_sql(metrics))
    print("[2/3] DAX engine  (Power BI Desktop via MCP, read-only)...")
    dax_row, calls = await run_dax(build_dax(metrics))
    print("[3/3] Reconciling...")
    checks = reconcile(metrics, sql_row, dax_row)

    print()
    print("KPI                     SQL        DAX   Status")
    print("-" * 52)
    for c in checks:
        sql_txt = "-" if c.sql_value is None else "%g" % float(c.sql_value)
        dax_txt = "-" if c.dax_value is None else "%g" % float(c.dax_value)
        status = "VERIFIED" if c.ok else "MISMATCH " + c.note
        print(c.metric.ljust(20), sql_txt.rjust(8), dax_txt.rjust(10), " ", status)
    print("-" * 52)
    print("MCP audit log:")
    for call in calls:
        print("  ", call.tool, call.operation, str(call.duration_ms) + " ms",
              "OK" if call.ok else "ERROR")
    failed = sum(not c.ok for c in checks)
    print("-" * 52)
    print("ALL %d KPIs VERIFIED BY BOTH ENGINES" % len(checks) if failed == 0
          else "%d KPI(s) DID NOT RECONCILE" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
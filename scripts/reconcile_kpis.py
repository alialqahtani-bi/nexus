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

from nexus.metrics import AGENT_RUN_METRICS, COMPANY_METRICS, build_dax, build_sql, reconcile  # noqa: E402
from nexus.tools.powerbi_mcp import PowerBIMCP, PowerBIMCPError  # noqa: E402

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


TABLES_DAX = 'EVALUATE SELECTCOLUMNS(INFO.VIEW.TABLES(), "Name", [Name])'


async def run_dax(metrics):
    """Run every metric in one DAX query. If that fails, run them one by one
    so the report says exactly which KPI (or table) is the problem."""
    errors = {}
    async with PowerBIMCP() as pbi:
        instances = await pbi.list_instances()
        port = await pbi.connect()
        try:
            rows = await pbi.execute_dax(build_dax(metrics))
            return (rows[0] if rows else {}), errors, pbi.calls, port, None
        except PowerBIMCPError:
            pass
        row = {}
        for m in metrics:
            try:
                r = await pbi.execute_dax(build_dax([m]))
                row.update(r[0] if r else {})
            except PowerBIMCPError as exc:
                errors[m.name] = str(exc)
        try:
            tables = sorted(r.get("Name") or r.get("[Name]") or ""
                            for r in await pbi.execute_dax(TABLES_DAX))
        except PowerBIMCPError:
            tables = None
        titles = [f"{i.get('parentWindowTitle')} (port {i.get('port')})" for i in instances]
        return row, errors, pbi.calls, port, (tables, titles)


GROUPS = [
    ("Agent runs", AGENT_RUN_METRICS, "mart.agent_runs"),
    ("Company (sales, opex, inventory)", COMPANY_METRICS, None),
]


def fmt(value):
    if value is None:
        return "-"
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return "(empty)" if str(value).strip() == "" else str(value)[:16]


async def main():
    failed = total = 0
    all_calls = []
    diagnosis = []
    for title, metrics, table in GROUPS:
        print(f"=== {title}")
        print("  [1/3] SQL engine  (PostgreSQL, role nexus_reader)...")
        sql_row = run_sql(build_sql(metrics, table))
        print("  [2/3] DAX engine  (Power BI Desktop via MCP, read-only)...")
        dax_row, errors, calls, port, tables = await run_dax(metrics)
        all_calls += calls
        if errors:
            tables, titles = tables
            for name, err in errors.items():
                short = err.split("errorMessage")[-1][:160]
                print(f"  DAX error in {name}: {short}")
            diagnosis.append(f"Open Power BI windows: {'; '.join(titles) or 'none'}")
            diagnosis.append(f"Connected to port {port}. Tables in that model: "
                             + (", ".join(t for t in tables if t) if tables else "(could not list)"))
        print("  [3/3] Reconciling...")
        checks = reconcile(metrics, sql_row, dax_row)
        print()
        print("  " + "KPI".ljust(30) + "SQL".rjust(18) + "DAX".rjust(18) + "   Status")
        print("  " + "-" * 76)
        for c in checks:
            status = "VERIFIED" if c.ok else "MISMATCH " + c.note
            print("  " + c.metric.ljust(30) + fmt(c.sql_value).rjust(18)
                  + fmt(c.dax_value).rjust(18) + "   " + status)
        print()
        if any(str(c.dax_value).strip() == "" for c in checks if c.dax_value is not None):
            diagnosis.append(f"{title}: DAX returned empty values - the tables have no data yet. "
                             "Click Refresh in Power BI, then run this again.")
        failed += sum(not c.ok for c in checks)
        total += len(checks)
    print("MCP audit log:")
    for call in all_calls:
        print("  ", call.tool, call.operation, str(call.duration_ms) + " ms",
              "OK" if call.ok else "ERROR")
    if diagnosis:
        print("-" * 52)
        print("DIAGNOSIS:")
        for line in diagnosis:
            print("  " + line)
    print("-" * 52)
    print("ALL %d KPIs VERIFIED BY BOTH ENGINES" % total if failed == 0
          else "%d of %d KPI(s) DID NOT RECONCILE" % (failed, total))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

r"""Build the NEXUS executive report from the real database.

    .\nexus.ps1 report

Runs the KPI query and all detectors (read-only role, SQL guard), then writes
reports/executive_report_<date>.html and opens it.
"""
import dataclasses
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import psycopg  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from nexus.detectors import run_detectors  # noqa: E402
from nexus.report import KPI_SQL, build_report  # noqa: E402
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
    verdict = validate(KPI_SQL)
    if not verdict.allowed:
        print("KPI query rejected by SQL guard:", verdict.reason)
        return 1
    columns, rows = run_select(verdict.sql)
    kpi = dict(zip(columns, rows[0]))
    findings, log = run_detectors(run_select, guard=validate)
    failed = [x for x in log if not x["ok"]]
    note = "" if not failed else f"تنبيه: {len(failed)} محلل لم يكتمل تشغيله."
    page = build_report(kpi, [dataclasses.asdict(f) for f in findings], note)
    out_dir = ROOT / "reports"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"executive_report_{datetime.now():%Y-%m-%d_%H%M}.html"
    out.write_text(page, encoding="utf-8")
    print(f"Report: {out.relative_to(ROOT)} | {len(findings)} findings | detectors ok: "
          f"{len(log) - len(failed)}/{len(log)}")
    if os.name == "nt":
        os.startfile(out)  # noqa: S606 - opens the report in the default browser
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())

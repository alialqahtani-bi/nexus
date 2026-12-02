"""NEXUS - database load, SQL reconciliation and security test."""
import csv
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
CSV_PATH = ROOT / "data" / "sample" / "agent_runs.csv"

EXPECTED = {
    "Total Runs": 12,
    "Successful": 10,
    "Failed": 2,
    "Total Tokens": 12650,
    "Avg Duration Sec": 18.5,
    "Total Retries": 4,
}

DDL = """
CREATE TABLE IF NOT EXISTS mart.agent_runs (
    run_id       serial PRIMARY KEY,
    run_date     date    NOT NULL,
    agent        text    NOT NULL,
    task_type    text    NOT NULL,
    status       text    NOT NULL CHECK (status IN ('Success', 'Failed')),
    duration_sec integer NOT NULL CHECK (duration_sec >= 0),
    tokens       integer NOT NULL CHECK (tokens >= 0),
    retries      integer NOT NULL DEFAULT 0 CHECK (retries >= 0)
)
"""

KPI_SQL = """
SELECT
    COUNT(*)                                  AS "Total Runs",
    COUNT(*) FILTER (WHERE status = 'Success') AS "Successful",
    COUNT(*) FILTER (WHERE status = 'Failed')  AS "Failed",
    SUM(tokens)                               AS "Total Tokens",
    AVG(duration_sec)                         AS "Avg Duration Sec",
    SUM(retries)                              AS "Total Retries"
FROM mart.agent_runs
"""

BLOCKED = [
    ("INSERT into mart", "INSERT INTO mart.agent_runs (run_date, agent, task_type, status, duration_sec, tokens) VALUES ('2026-11-03', 'X', 'X', 'Success', 1, 1)"),
    ("DROP mart table", "DROP TABLE mart.agent_runs"),
    ("CREATE in app", "CREATE TABLE app.hack (id int)"),
]


def connect(role):
    prefix = "NEXUS_APP" if role == "app" else "NEXUS_READER"
    return psycopg.connect(
        host=os.environ["NEXUS_DB_HOST"],
        port=os.environ["NEXUS_DB_PORT"],
        dbname=os.environ["NEXUS_DB_NAME"],
        user=os.environ[prefix + "_USER"],
        password=os.environ[prefix + "_PASSWORD"],
        connect_timeout=10,
    )


def load_data():
    with open(CSV_PATH, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    with connect("app") as conn, conn.cursor() as cur:
        cur.execute(DDL)
        cur.execute("TRUNCATE mart.agent_runs RESTART IDENTITY")
        cur.executemany(
            "INSERT INTO mart.agent_runs (run_date, agent, task_type, status, duration_sec, tokens, retries) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            [(r["RunDate"], r["Agent"], r["TaskType"], r["Status"],
              int(r["DurationSec"]), int(r["Tokens"]), int(r["Retries"])) for r in rows],
        )
    return len(rows)


def main():
    failures = 0
    print("[1/3] Loading CSV into mart.agent_runs as nexus_app...")
    print("      loaded", load_data(), "rows")

    print("[2/3] Computing KPIs with SQL as nexus_reader...")
    with connect("reader") as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(KPI_SQL)
            names = [d.name for d in cur.description]
            values = dict(zip(names, cur.fetchone()))
            print()
            print("Metric             Expected  SQL Value  Result")
            print("-" * 48)
            for name, expected in EXPECTED.items():
                actual = float(values[name])
                ok = abs(actual - expected) < 1e-9
                failures += 0 if ok else 1
                print(name.ljust(18), str(expected).rjust(8), ("%g" % actual).rjust(10),
                      " PASS" if ok else " FAIL")

            print()
            print("[3/3] Security: these must all be REJECTED for nexus_reader")
            print("-" * 48)
            for label, statement in BLOCKED:
                try:
                    cur.execute(statement)
                    failures += 1
                    print(label.ljust(22), "ALLOWED  FAIL  <- security hole")
                except psycopg.Error as exc:
                    reason = type(exc).__name__
                    print(label.ljust(22), "BLOCKED  PASS ", "(" + reason + ")")

    print("-" * 48)
    if failures == 0:
        print("ALL CHECKS PASSED")
    else:
        print(failures, "CHECK(S) FAILED")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
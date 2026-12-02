r"""Run the NEXUS analyst detectors on the real database and score them.

    .\nexus.ps1 detect

Every detector query passes the SQL guard and runs with the READ-ONLY role.
Prints the findings, then scores them against evaluation/ground_truth.json
(the planted problems), and saves a report to logs/findings_<time>.json.
"""
import dataclasses
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import psycopg  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from nexus.detectors import DETECTORS, run_detectors  # noqa: E402
from nexus.evaluation import evaluate  # noqa: E402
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
    start = time.perf_counter()
    findings, log = run_detectors(run_select, guard=validate)
    seconds = time.perf_counter() - start
    titles = {d.id: f"{d.title} ({d.agent})" for d in DETECTORS}

    print("=" * 78)
    print("NEXUS detectors - findings")
    print("=" * 78)
    for entry in log:
        mark = "OK " if entry["ok"] else "ERR"
        print(f"{mark} {entry['detector']} {titles[entry['detector']]:<52} {entry['detail']}")
        for f in findings:
            if f.detector == entry["detector"]:
                print(f"      - since {f.since}: {f.summary}")

    truth_path = ROOT / "evaluation" / "ground_truth.json"
    result = None
    if truth_path.exists():
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        result = evaluate([dataclasses.asdict(f) for f in findings], truth)
        print("-" * 78)
        print("Evaluation against the planted problems (answer key used only for scoring):")
        for r in result["rows"]:
            print(f"  {'FOUND' if r['detected'] else 'MISSED':<6} {r['id']} {r['type']:<24} "
                  f"{'month OK' if r['since_correct'] else 'month ?':<9} {r['note']}")
        print("-" * 78)
        print(f"Detection: {result['detected']}/{result['planted']} planted problems "
              f"({result['detection_rate']:.0%}) | start month correct: {result['since_correct']}/{result['planted']}")
        print(f"Precision: {result['precision']:.0%} ({result['false_positives']} false positive(s) "
              f"out of {result['findings']} findings) | time: {seconds:.1f} s")

    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    out = logs / f"findings_{datetime.now():%Y-%m-%d_%H%M%S}.json"
    out.write_text(json.dumps({"findings": [dataclasses.asdict(f) for f in findings], "log": log,
                               "evaluation": result, "seconds": round(seconds, 2)},
                              ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"Report saved: {out.relative_to(ROOT)}")
    failed = any(not e["ok"] for e in log)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

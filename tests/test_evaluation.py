"""Tests for detector scoring against an answer key (offline)."""
from nexus.evaluation import evaluate

TRUTH = [
    {"id": "T1", "type": "sales_decline", "branch": "B07", "from": "2026-05-01"},
    {"id": "T4", "type": "dead_stock", "products": ["P1", "P2", "P3", "P4", "P5"], "from": "2026-06-01"},
    {"id": "T7", "type": "duplicate_rows", "sale_ids_original": [10, 20], "month": "2026-09-01"},
]


def f(type_, since, summary="x", **entity):
    return {"type": type_, "since": since, "summary": summary, "entity": entity}


def test_perfect_detection():
    findings = [f("sales_decline", "2026-05-01", branch="B07")]
    findings += [f("dead_stock", "2026-06-01", product=p) for p in ["P1", "P2", "P3", "P4", "P5"]]
    findings += [f("duplicate_rows", "2026-09-01", duplicate_of=10, sale_id=99),
                 f("duplicate_rows", "2026-09-01", duplicate_of=20, sale_id=98)]
    r = evaluate(findings, TRUTH)
    assert r["detected"] == 3 and r["false_positives"] == 0 and r["precision"] == 1.0
    assert r["since_correct"] == 3


def test_wrong_branch_is_a_miss_and_a_false_positive():
    r = evaluate([f("sales_decline", "2026-05-01", branch="B02")], TRUTH)
    assert r["detected"] == 0 and r["false_positives"] == 1 and r["precision"] == 0.0


def test_partial_dead_stock_below_80_percent_is_a_miss():
    findings = [f("dead_stock", "2026-06-01", product=p) for p in ["P1", "P2", "P3"]]
    row = [x for x in evaluate(findings, TRUTH)["rows"] if x["id"] == "T4"][0]
    assert row["detected"] is False and row["note"] == "3/5 products"


def test_wrong_month_detected_but_not_on_time():
    r = evaluate([f("sales_decline", "2026-01-01", branch="B07")], TRUTH)
    assert r["detected"] == 1 and r["since_correct"] == 0


def test_no_findings():
    r = evaluate([], TRUTH)
    assert r["detected"] == 0 and r["precision"] == 0.0 and r["findings"] == 0

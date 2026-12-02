"""Tests for the detectors: structure, SQL guard compatibility, and summaries (offline)."""
import pytest

from nexus.detectors import DETECTORS, run_detectors


def test_detector_ids_unique_and_read_only_sql():
    ids = [d.id for d in DETECTORS]
    assert len(ids) == len(set(ids)) == 7
    for d in DETECTORS:
        first = d.sql.strip().split()[0].upper()
        assert first in ("SELECT", "WITH"), d.id


@pytest.mark.parametrize("detector", DETECTORS, ids=[d.id for d in DETECTORS])
def test_every_detector_passes_the_sql_guard(detector):
    pytest.importorskip("sqlglot")
    from nexus.sql_guard import validate
    verdict = validate(detector.sql)
    assert verdict.allowed, f"{detector.id}: {verdict.reason}"
    assert all(t.startswith("mart.") for t in verdict.tables)


def test_run_detectors_builds_findings_and_logs_errors():
    def fake_db(sql):
        if "fact_opex" in sql and "expense_type" in sql:
            raise RuntimeError("connection lost\nmore")
        if "percentile_cont(0.5)" in sql and "units" in sql and "branch_id" in sql and "share" in sql:
            return ["branch_id", "ratio", "peer_median", "since"], [["B07", 0.63, 0.97, "2026-05-01"]]
        return [], []

    findings, log = run_detectors(fake_db)
    assert [f.entity for f in findings] == [{"branch": "B07"}]
    assert findings[0].since == "2026-05-01" and "63%" in findings[0].summary
    d2 = [x for x in log if x["detector"] == "D2"][0]
    assert d2["ok"] is False and d2["detail"] == "connection lost"


def test_guard_rejection_is_logged_not_raised():
    from types import SimpleNamespace
    deny = lambda sql: SimpleNamespace(allowed=False, reason="nope", sql="")  # noqa: E731
    findings, log = run_detectors(lambda sql: ([], []), guard=deny)
    assert findings == [] and all(not x["ok"] for x in log)

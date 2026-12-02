"""Unit tests for the metrics registry and SQL/DAX reconciliation."""
from nexus.metrics import AGENT_RUN_METRICS, COMPANY_METRICS, Metric, build_dax, build_sql, reconcile

M = [Metric("A", "COUNT(*)", "COUNTROWS(t)"), Metric("B", "AVG(x)", "AVERAGE(t[x])", 1e-6)]


def test_build_sql_has_every_metric():
    sql = build_sql(M)
    assert sql.startswith("SELECT")
    assert 'COUNT(*) AS "A"' in sql and 'AVG(x) AS "B"' in sql
    assert sql.endswith("FROM mart.agent_runs")


def test_build_dax_has_every_metric():
    assert build_dax(M) == 'EVALUATE ROW("A", COUNTROWS(t), "B", AVERAGE(t[x]))'


def test_reconcile_all_match():
    checks = reconcile(M, {"A": 12, "B": 18.5}, {"A": 12, "B": 18.5000001})
    assert all(c.ok for c in checks)


def test_reconcile_detects_mismatch():
    checks = reconcile(M, {"A": 12, "B": 18.5}, {"A": 11, "B": 18.5})
    assert [c.ok for c in checks] == [False, True]
    assert "diff=1" in checks[0].note


def test_reconcile_missing_value_fails():
    checks = reconcile(M, {"A": 12}, {"A": 12, "B": 1})
    assert checks[1].ok is False


def test_registry_names_are_unique():
    names = [m.name for m in AGENT_RUN_METRICS]
    assert len(names) == len(set(names))


def test_build_sql_without_table_has_no_from():
    sql = build_sql([Metric("R", "(SELECT 1)", "1")], table=None)
    assert sql == 'SELECT\n    (SELECT 1) AS "R"'


def test_company_metrics_are_unique_and_read_only_mart():
    names = [m.name for m in COMPANY_METRICS]
    assert len(names) == len(set(names))
    sql = build_sql(COMPANY_METRICS, table=None).lower()
    assert "mart.fact_sales" in sql and "mart.fact_opex" in sql
    for word in ("insert", "update", "delete", "drop"):
        assert word not in sql


def test_company_metrics_pass_sql_guard():
    pytest = __import__("pytest")
    pytest.importorskip("sqlglot")
    from nexus.sql_guard import validate
    assert validate(build_sql(COMPANY_METRICS, table=None)).allowed

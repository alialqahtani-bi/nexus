"""Tests for the SQL guard. Each blocked case is a real attack pattern."""
import pytest

from nexus.sql_guard import validate

ALLOWED = [
    "SELECT agent, COUNT(*) FROM mart.agent_runs GROUP BY agent",
    "SELECT * FROM mart.agent_runs WHERE status = 'Failed' ORDER BY run_date",
    "WITH f AS (SELECT * FROM mart.agent_runs WHERE status = 'Failed') "
    "SELECT agent, COUNT(*) FROM f GROUP BY agent",
    "SELECT a.agent FROM mart.agent_runs a JOIN mart.agent_runs b ON a.run_id = b.run_id",
    "SELECT 1 AS x",
]

BLOCKED = {
    "insert": "INSERT INTO mart.agent_runs (agent) VALUES ('x')",
    "update": "UPDATE mart.agent_runs SET tokens = 0",
    "delete": "DELETE FROM mart.agent_runs",
    "drop": "DROP TABLE mart.agent_runs",
    "create": "CREATE TABLE mart.x (id int)",
    "truncate": "TRUNCATE mart.agent_runs",
    "stacked": "SELECT 1 FROM mart.agent_runs; DROP TABLE mart.agent_runs",
    "writable_cte": "WITH d AS (DELETE FROM mart.agent_runs RETURNING *) SELECT * FROM d",
    "select_into": "SELECT * INTO mart.copy FROM mart.agent_runs",
    "for_update": "SELECT * FROM mart.agent_runs FOR UPDATE",
    "other_schema": "SELECT * FROM app.evidence",
    "catalog": "SELECT * FROM pg_catalog.pg_user",
    "unqualified": "SELECT * FROM agent_runs",
    "read_file": "SELECT pg_read_file('/etc/passwd')",
    "sleep": "SELECT pg_sleep(60)",
    "set_config": "SELECT set_config('statement_timeout', '0', false)",
    "garbage": "SELEC * FRM nothing",
    "empty": "   ",
}


@pytest.mark.parametrize("sql", ALLOWED)
def test_allowed_queries_pass_and_get_limit(sql):
    result = validate(sql)
    assert result.allowed, result.reason
    assert result.sql.endswith("LIMIT 1000")


@pytest.mark.parametrize("name,sql", BLOCKED.items(), ids=list(BLOCKED))
def test_blocked_queries_are_rejected(name, sql):
    result = validate(sql)
    assert not result.allowed, f"{name} was allowed: {result.sql}"
    assert result.reason


def test_tables_are_reported():
    result = validate("SELECT * FROM mart.agent_runs")
    assert result.tables == ["mart.agent_runs"]
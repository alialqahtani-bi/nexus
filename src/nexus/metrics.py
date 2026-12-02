"""NEXUS metrics registry.

Every KPI is defined once, in both SQL (PostgreSQL) and DAX (Power BI).
The Validation Agent runs both and accepts a number only when they agree.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    name: str
    sql: str            # SQL expression over mart.agent_runs
    dax: str            # DAX expression over the agent_runs table
    tolerance: float = 1e-9


AGENT_RUN_METRICS = [
    Metric("Total Runs", "COUNT(*)", "COUNTROWS(agent_runs)"),
    Metric("Successful", "COUNT(*) FILTER (WHERE status = 'Success')",
           'CALCULATE(COUNTROWS(agent_runs), agent_runs[Status] = "Success")'),
    Metric("Failed", "COUNT(*) FILTER (WHERE status = 'Failed')",
           'CALCULATE(COUNTROWS(agent_runs), agent_runs[Status] = "Failed")'),
    Metric("Success Rate %",
           "100.0 * COUNT(*) FILTER (WHERE status = 'Success') / NULLIF(COUNT(*), 0)",
           'DIVIDE(CALCULATE(COUNTROWS(agent_runs), agent_runs[Status] = "Success"), '
           'COUNTROWS(agent_runs)) * 100',
           tolerance=1e-6),
    Metric("Total Tokens", "SUM(tokens)", "SUM(agent_runs[Tokens])"),
    Metric("Avg Duration Sec", "AVG(duration_sec)", "AVERAGE(agent_runs[DurationSec])",
           tolerance=1e-6),
    Metric("Total Retries", "SUM(retries)", "SUM(agent_runs[Retries])"),
]


def build_sql(metrics: list[Metric], table: str = "mart.agent_runs") -> str:
    cols = ",\n    ".join(f'{m.sql} AS "{m.name}"' for m in metrics)
    return f"SELECT\n    {cols}\nFROM {table}"


def build_dax(metrics: list[Metric]) -> str:
    parts = ", ".join(f'"{m.name}", {m.dax}' for m in metrics)
    return f"EVALUATE ROW({parts})"


@dataclass
class Check:
    metric: str
    sql_value: float | None
    dax_value: float | None
    ok: bool
    note: str = ""


def reconcile(metrics: list[Metric], sql_row: dict, dax_row: dict) -> list[Check]:
    """Compare SQL and DAX results metric by metric."""
    checks = []
    for m in metrics:
        try:
            s = float(sql_row[m.name])
            d = float(dax_row[m.name])
        except (KeyError, TypeError, ValueError) as exc:
            checks.append(Check(m.name, sql_row.get(m.name), dax_row.get(m.name),
                                False, f"missing or non-numeric: {exc}"))
            continue
        diff = abs(s - d)
        ok = diff <= m.tolerance
        checks.append(Check(m.name, s, d, ok, "" if ok else f"diff={diff:g}"))
    return checks
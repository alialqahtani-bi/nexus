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


_SALES = "FROM mart.fact_sales"
MONEY = 0.005  # half a halala: values are stored with 2 decimals

# Company KPIs. The DAX side uses the measures defined in the Power BI model,
# so this also checks that the model's measures are correct.
COMPANY_METRICS = [
    Metric("Total Revenue", f"(SELECT SUM(revenue) {_SALES})", "[Total Revenue]", MONEY),
    Metric("Total COGS", f"(SELECT SUM(cogs) {_SALES})", "[Total COGS]", MONEY),
    Metric("Gross Profit", f"(SELECT SUM(revenue) - SUM(cogs) {_SALES})", "[Gross Profit]", MONEY),
    Metric("Gross Margin %",
           f"(SELECT 100 * (SUM(revenue) - SUM(cogs)) / NULLIF(SUM(revenue), 0) {_SALES})",
           "[Gross Margin %]", 1e-6),
    Metric("Units Sold", f"(SELECT SUM(units) {_SALES})", "[Units Sold]"),
    Metric("Sales Rows", f"(SELECT COUNT(*) {_SALES})", "[Sales Rows]"),
    Metric("Total OpEx", "(SELECT SUM(amount) FROM mart.fact_opex)", "[Total OpEx]", MONEY),
    Metric("Operating Profit",
           f"((SELECT SUM(revenue) - SUM(cogs) {_SALES}) - (SELECT SUM(amount) FROM mart.fact_opex))",
           "[Operating Profit]", MONEY),
    Metric("Inventory Value (Last Month)",
           "(SELECT SUM(on_hand_value) FROM mart.fact_inventory "
           "WHERE month = (SELECT MAX(month) FROM mart.fact_inventory))",
           "[Inventory Value (Last Month)]", MONEY),
    Metric("Branches", "(SELECT COUNT(*) FROM mart.dim_branch)", "COUNTROWS(dim_branch)"),
    Metric("Products", "(SELECT COUNT(*) FROM mart.dim_product)", "COUNTROWS(dim_product)"),
]


def build_sql(metrics: list[Metric], table: str | None = "mart.agent_runs") -> str:
    """One SELECT with a column per metric. table=None for self-contained
    scalar sub-queries (used by COMPANY_METRICS, which span several tables)."""
    cols = ",\n    ".join(f'{m.sql} AS "{m.name}"' for m in metrics)
    sql = f"SELECT\n    {cols}"
    return sql if table is None else f"{sql}\nFROM {table}"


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

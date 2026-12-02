"""NEXUS anomaly detectors - deterministic analysts.

Each detector is one read-only SQL query over schema mart, built from generic business
rules (compare each entity with its own past and with its peers). None of them knows the
planted answers. Every query passes the SQL guard and runs with the read-only role, and
every finding keeps the SQL that produced it as evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Window: the first 6 months are the baseline, the last 6 months are "recent".
BASE = "(SELECT MIN(month) FROM mart.fact_sales)"
LAST = "(SELECT MAX(month) FROM mart.fact_sales)"


@dataclass
class Detector:
    id: str
    agent: str
    title: str
    rule: str
    sql: str


@dataclass
class Finding:
    detector: str
    type: str
    agent: str
    entity: dict
    since: str | None
    summary: str
    metrics: dict = field(default_factory=dict)
    sql: str = ""


DETECTORS = [
    Detector(
        "D1", "sales_analyst", "Branch sales decline",
        "Recent 6-month units vs first 6 months, compared with the median branch; "
        "flag branches 15+ points below the median.",
        f"""
WITH m AS (
  SELECT branch_id, month, SUM(units) AS units FROM mart.fact_sales GROUP BY branch_id, month
), r AS (
  SELECT branch_id,
         SUM(units) FILTER (WHERE month >= {LAST} - INTERVAL '5 months') AS recent,
         SUM(units) FILTER (WHERE month <= {BASE} + INTERVAL '5 months') AS base
  FROM m GROUP BY branch_id
), s AS (
  SELECT branch_id, recent::numeric / NULLIF(base, 0) AS ratio FROM r
), med AS (
  SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY ratio) AS med FROM s
), share AS (
  SELECT m.branch_id, m.month,
         m.units::numeric / SUM(m.units) OVER (PARTITION BY m.month) AS sh
  FROM m
), base_share AS (
  SELECT branch_id, AVG(sh) AS bs FROM share
  WHERE month <= {BASE} + INTERVAL '5 months' GROUP BY branch_id
)
SELECT s.branch_id, ROUND(s.ratio, 4) AS ratio, ROUND(med.med::numeric, 4) AS peer_median,
       (SELECT MIN(sh.month) FROM share sh JOIN base_share b USING (branch_id)
         WHERE sh.branch_id = s.branch_id AND sh.sh < b.bs * 0.85) AS since
FROM s, med
WHERE s.ratio < med.med - 0.15
ORDER BY s.ratio""",
    ),
    Detector(
        "D2", "financial_analyst", "Operating cost spike",
        "Recent 6-month average of each branch expense vs its first 6 months, compared with "
        "the same expense in other branches; flag 20+ points above the peer median.",
        f"""
WITH r AS (
  SELECT branch_id, expense_type,
         AVG(amount) FILTER (WHERE month >= {LAST} - INTERVAL '5 months') AS recent,
         AVG(amount) FILTER (WHERE month <= {BASE} + INTERVAL '5 months') AS base
  FROM mart.fact_opex GROUP BY branch_id, expense_type
), s AS (
  SELECT branch_id, expense_type, recent / NULLIF(base, 0) AS ratio, base FROM r
), med AS (
  SELECT expense_type, percentile_cont(0.5) WITHIN GROUP (ORDER BY ratio) AS med
  FROM s GROUP BY expense_type
)
SELECT s.branch_id, s.expense_type, ROUND(s.ratio, 4) AS ratio, ROUND(med.med::numeric, 4) AS peer_median,
       (SELECT MIN(o.month) FROM mart.fact_opex o
         WHERE o.branch_id = s.branch_id AND o.expense_type = s.expense_type
           AND o.amount > s.base * 1.25) AS since
FROM s JOIN med USING (expense_type)
WHERE s.ratio > med.med + 0.20
ORDER BY s.ratio DESC""",
    ),
    Detector(
        "D3", "financial_analyst", "Supplier margin erosion",
        "Gross margin of each supplier's products, last 6 months vs first 6 months; "
        "flag a drop of more than 5 percentage points.",
        f"""
WITH m AS (
  SELECT p.supplier_id, s.month, SUM(s.revenue) AS rev, SUM(s.cogs) AS cogs
  FROM mart.fact_sales s JOIN mart.dim_product p USING (product_id)
  WHERE s.unit_price <= p.list_price * 2
  GROUP BY p.supplier_id, s.month
), r AS (
  SELECT supplier_id,
         1 - SUM(cogs) FILTER (WHERE month <= {BASE} + INTERVAL '5 months')
           / NULLIF(SUM(rev) FILTER (WHERE month <= {BASE} + INTERVAL '5 months'), 0) AS base_margin,
         1 - SUM(cogs) FILTER (WHERE month >= {LAST} - INTERVAL '5 months')
           / NULLIF(SUM(rev) FILTER (WHERE month >= {LAST} - INTERVAL '5 months'), 0) AS recent_margin
  FROM m GROUP BY supplier_id
)
SELECT r.supplier_id, ROUND(r.base_margin, 4) AS base_margin, ROUND(r.recent_margin, 4) AS recent_margin,
       (SELECT MIN(m.month) FROM m
         WHERE m.supplier_id = r.supplier_id AND 1 - m.cogs / NULLIF(m.rev, 0) < r.base_margin - 0.05) AS since
FROM r
WHERE r.base_margin - r.recent_margin > 0.05
ORDER BY r.base_margin - r.recent_margin DESC""",
    ),
    Detector(
        "D4", "inventory_analyst", "Dead stock",
        "Products with zero sales in every branch for the last 3 months that still have stock on hand.",
        f"""
WITH recent AS (
  SELECT product_id, SUM(units) AS units FROM mart.fact_sales
  WHERE month >= {LAST} - INTERVAL '2 months' GROUP BY product_id
), stock AS (
  SELECT product_id, SUM(on_hand_units) AS on_hand, SUM(on_hand_value) AS value
  FROM mart.fact_inventory WHERE month = {LAST} GROUP BY product_id
), last_sale AS (
  SELECT product_id, MAX(month) AS last_month FROM mart.fact_sales WHERE units > 0 GROUP BY product_id
)
SELECT r.product_id, st.on_hand, ROUND(st.value, 2) AS stock_value,
       (l.last_month + INTERVAL '1 month')::date AS since
FROM recent r JOIN stock st USING (product_id) LEFT JOIN last_sale l USING (product_id)
WHERE r.units = 0 AND st.on_hand > 0
ORDER BY st.value DESC""",
    ),
    Detector(
        "D5", "inventory_analyst", "Stockout of a best seller",
        "Branch-product months with zero stock and zero sales, for products in the top 5% "
        "of that branch by average monthly units.",
        """
WITH avg_units AS (
  SELECT branch_id, product_id, AVG(units) AS avg_units FROM mart.fact_sales GROUP BY branch_id, product_id
), cutoff AS (
  SELECT branch_id, percentile_cont(0.95) WITHIN GROUP (ORDER BY avg_units) AS p95
  FROM avg_units GROUP BY branch_id
)
SELECT s.branch_id, s.product_id, MIN(s.month) AS since, COUNT(*) AS months_out,
       ROUND(MAX(a.avg_units), 2) AS normal_monthly_units
FROM mart.fact_sales s
JOIN mart.fact_inventory i USING (month, branch_id, product_id)
JOIN avg_units a USING (branch_id, product_id)
JOIN cutoff c USING (branch_id)
WHERE i.on_hand_units = 0 AND s.units = 0 AND a.avg_units >= c.p95
GROUP BY s.branch_id, s.product_id
ORDER BY months_out DESC""",
    ),
    Detector(
        "D6", "anomaly_detector", "Abnormal selling price",
        "Sales lines priced above 2x or below 0.5x the product list price.",
        """
SELECT s.sale_id, s.month AS since, s.branch_id, s.product_id, s.unit_price, p.list_price,
       ROUND(s.unit_price / p.list_price, 2) AS price_ratio
FROM mart.fact_sales s JOIN mart.dim_product p USING (product_id)
WHERE s.unit_price > p.list_price * 2 OR (s.unit_price < p.list_price * 0.5 AND s.units > 0)
ORDER BY price_ratio DESC""",
    ),
    Detector(
        "D7", "data_engineer", "Duplicate sales lines",
        "More than one sales line for the same month, branch and product.",
        """
SELECT month AS since, branch_id, product_id, COUNT(*) AS copies,
       MIN(sale_id) AS first_sale_id, MAX(sale_id) AS duplicate_sale_id,
       ROUND(SUM(revenue) - MIN(revenue), 2) AS extra_revenue
FROM mart.fact_sales
GROUP BY month, branch_id, product_id
HAVING COUNT(*) > 1
ORDER BY month, branch_id, product_id""",
    ),
]

_TYPES = {"D1": "sales_decline", "D2": "cost_spike", "D3": "supplier_cost_increase",
          "D4": "dead_stock", "D5": "stockout", "D6": "price_anomaly", "D7": "duplicate_rows"}


def _iso(value) -> str | None:
    return None if value is None else str(value)[:10]


def _summarise(d: Detector, row: dict) -> tuple[dict, str]:
    if d.id == "D1":
        return ({"branch": row["branch_id"]},
                f"Branch {row['branch_id']} units at {float(row['ratio']):.0%} of baseline "
                f"vs {float(row['peer_median']):.0%} for the median branch")
    if d.id == "D2":
        return ({"branch": row["branch_id"], "expense": row["expense_type"]},
                f"{row['expense_type']} in {row['branch_id']} at {float(row['ratio']):.0%} of baseline "
                f"vs {float(row['peer_median']):.0%} for peers")
    if d.id == "D3":
        return ({"supplier": row["supplier_id"]},
                f"Supplier {row['supplier_id']} gross margin {float(row['base_margin']):.1%} -> "
                f"{float(row['recent_margin']):.1%}")
    if d.id == "D4":
        return ({"product": row["product_id"]},
                f"Product {row['product_id']}: no sales for 3+ months, {row['on_hand']} units "
                f"({row['stock_value']} SAR) on hand")
    if d.id == "D5":
        return ({"branch": row["branch_id"], "product": row["product_id"]},
                f"Best seller {row['product_id']} out of stock in {row['branch_id']} for "
                f"{row['months_out']} month(s); normally {row['normal_monthly_units']} units/month")
    if d.id == "D6":
        return ({"branch": row["branch_id"], "product": row["product_id"], "sale_id": row["sale_id"]},
                f"Sale {row['sale_id']}: {row['product_id']} in {row['branch_id']} at "
                f"{row['price_ratio']}x list price")
    return ({"sale_id": row["duplicate_sale_id"], "duplicate_of": row["first_sale_id"]},
            f"Sale {row['duplicate_sale_id']} duplicates sale {row['first_sale_id']} "
            f"({row['branch_id']}, {row['product_id']}, {_iso(row['since'])})")


def run_detectors(run_select, guard=None) -> tuple[list[Finding], list[dict]]:
    """Run every detector. Returns (findings, log). guard: optional SQL guard function."""
    findings, log = [], []
    for d in DETECTORS:
        sql = d.sql.strip()
        if guard is not None:
            verdict = guard(sql)
            if not verdict.allowed:
                log.append({"detector": d.id, "ok": False, "detail": f"SQL guard: {verdict.reason}"})
                continue
            sql = verdict.sql
        try:
            columns, rows = run_select(sql)
        except Exception as exc:  # noqa: BLE001
            log.append({"detector": d.id, "ok": False, "detail": str(exc).splitlines()[0]})
            continue
        for values in rows:
            row = dict(zip(columns, values))
            entity, summary = _summarise(d, row)
            metrics = {k: (float(v) if hasattr(v, "as_integer_ratio") else str(v) if v is not None else None)
                       for k, v in row.items() if k not in ("since",)}
            findings.append(Finding(d.id, _TYPES[d.id], d.agent, entity, _iso(row.get("since")),
                                    summary, metrics, sql))
        log.append({"detector": d.id, "ok": True, "detail": f"{len(rows)} finding(s)"})
    return findings, log

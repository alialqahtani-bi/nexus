"""Tests for the executive report (offline)."""
from nexus.report import build_report, group_findings

KPI = {"first_month": "2025-06-01", "last_month": "2026-11-01", "revenue": 1000.5, "cogs": 600,
       "gross_profit": 400.5, "gross_margin_pct": 40.03, "opex": 100, "operating_profit": 300.5, "units": 50}


def f(type_, summary, since="2026-01-01"):
    return {"type": type_, "summary": summary, "since": since, "sql": "SELECT 1 FROM mart.x <b>", "entity": {}}


def test_groups_are_ordered_by_priority_and_numbered():
    groups = group_findings([f("dead_stock", "a"), f("dead_stock", "b"), f("sales_decline", "c")])
    assert [(g["id"], g["type"], len(g["items"])) for g in groups] == [
        ("F1", "sales_decline", 1), ("F2", "dead_stock", 2)]


def test_report_contains_kpis_findings_recommendations_and_escapes_html():
    page = build_report(KPI, [f("sales_decline", "Branch B07 units at 63% <x>")])
    assert 'dir="rtl"' in page and "1,000.50" in page and "40.03" in page
    assert "Branch B07 units at 63% &lt;x&gt;" in page
    assert "F1" in page and "مراجعة أداء الفرع" in page
    assert "mart.x &lt;b&gt;" in page and "<b>" not in page.split("<pre>")[1]


def test_report_with_no_findings():
    page = build_report(KPI, [])
    assert "0 مشكلة" in page


def test_arabic_summary_uses_query_values_and_falls_back():
    from nexus.report import arabic_summary
    rent = {"type": "cost_spike", "summary": "EN", "metrics": {
        "branch_id": "B05", "expense_type": "Rent", "ratio": 1.5664, "peer_median": 1.0092}}
    text = arabic_summary(rent)
    assert "الإيجار" in text and "B05" in text and "157%" in text and "101%" in text
    assert arabic_summary({"type": "cost_spike", "summary": "EN", "metrics": {}}) == "EN"


def test_months_arabic_count():
    from nexus.report import _months
    assert _months(1) == "شهر واحد"
    assert _months(2.0) == "شهرين"
    assert _months(5) == "5 أشهر"
    assert _months(12) == "12 شهرًا"

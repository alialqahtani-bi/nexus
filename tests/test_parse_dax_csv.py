"""Unit tests for DAX result parsing. Run offline: no Power BI needed."""
from nexus.tools.powerbi_mcp import parse_dax_csv


def test_single_row_measures():
    text = "[Total Runs],[Successful],[Avg Duration Sec]\n12,10,18.5\n"
    assert parse_dax_csv(text) == [
        {"Total Runs": 12, "Successful": 10, "Avg Duration Sec": 18.5}
    ]


def test_table_qualified_columns_and_many_rows():
    text = "agent_runs[Agent],[Runs]\nSQL Analyst,3\nBI Agent,2\n"
    assert parse_dax_csv(text) == [
        {"Agent": "SQL Analyst", "Runs": 3},
        {"Agent": "BI Agent", "Runs": 2},
    ]


def test_quoted_value_with_comma():
    text = '[Agent],[Runs]\n"BI, Agent",2\n'
    assert parse_dax_csv(text) == [{"Agent": "BI, Agent", "Runs": 2}]


def test_byte_order_mark_is_ignored():
    assert parse_dax_csv("\ufeff[x]\n1\n") == [{"x": 1}]


def test_empty_result():
    assert parse_dax_csv("") == []
    assert parse_dax_csv("   ") == []
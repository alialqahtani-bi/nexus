"""Business data catalog given to the agents. Describes mart tables in plain words."""

MART_CATALOG = """\
PostgreSQL schema "mart" (read-only). Currency: SAR. Monthly data from 2025-06-01 to 2026-11-01.
Every month value is the FIRST day of that month (date).

mart.dim_branch(branch_id text PK, city text, region text)
  8 branches, e.g. B01 Riyadh, B07 Madinah.
mart.dim_product(product_id text PK, product_name text, category text, supplier_id text, list_price numeric)
  300 products in 6 categories, 5 suppliers (SUP-01 .. SUP-05).
mart.fact_sales(sale_id int PK, month date, branch_id text, product_id text, units int,
                unit_price numeric, revenue numeric, unit_cost numeric, cogs numeric)
  One row per month x branch x product. revenue = units * unit_price. cogs = units * unit_cost.
  Gross profit = revenue - cogs.
mart.fact_inventory(month date, branch_id text, product_id text, on_hand_units int, on_hand_value numeric)
  Stock on hand at month end.
mart.fact_opex(month date, branch_id text, expense_type text, amount numeric)
  expense_type is one of: Rent, Salaries, Utilities, Marketing.
"""

"""NEXUS - load the generated company data into PostgreSQL (schema mart).

Runs as nexus_app (owner). Recreates the tables, bulk-loads the CSV files
with COPY, then verifies row counts and revenue totals against the files,
reading back as nexus_reader to prove the analyst role can see the data.
"""
import csv
import os
import sys
from decimal import Decimal
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "company"
load_dotenv(ROOT / ".env")

DDL = """
DROP TABLE IF EXISTS mart.fact_sales, mart.fact_inventory, mart.fact_opex,
                     mart.dim_product, mart.dim_branch CASCADE;

CREATE TABLE mart.dim_branch (
    branch_id text PRIMARY KEY,
    city      text NOT NULL,
    region    text NOT NULL
);
CREATE TABLE mart.dim_product (
    product_id   text PRIMARY KEY,
    product_name text NOT NULL,
    category     text NOT NULL,
    supplier_id  text NOT NULL,
    list_price   numeric(12,2) NOT NULL CHECK (list_price > 0)
);
CREATE TABLE mart.fact_sales (
    sale_id    integer PRIMARY KEY,
    month      date    NOT NULL,
    branch_id  text    NOT NULL REFERENCES mart.dim_branch,
    product_id text    NOT NULL REFERENCES mart.dim_product,
    units      integer NOT NULL CHECK (units >= 0),
    unit_price numeric(12,2) NOT NULL CHECK (unit_price >= 0),
    revenue    numeric(14,2) NOT NULL,
    unit_cost  numeric(12,2) NOT NULL CHECK (unit_cost >= 0),
    cogs       numeric(14,2) NOT NULL
);
CREATE TABLE mart.fact_inventory (
    month         date    NOT NULL,
    branch_id     text    NOT NULL REFERENCES mart.dim_branch,
    product_id    text    NOT NULL REFERENCES mart.dim_product,
    on_hand_units integer NOT NULL CHECK (on_hand_units >= 0),
    on_hand_value numeric(14,2) NOT NULL,
    PRIMARY KEY (month, branch_id, product_id)
);
CREATE TABLE mart.fact_opex (
    month        date NOT NULL,
    branch_id    text NOT NULL REFERENCES mart.dim_branch,
    expense_type text NOT NULL,
    amount       numeric(14,2) NOT NULL CHECK (amount >= 0),
    PRIMARY KEY (month, branch_id, expense_type)
);
CREATE INDEX ON mart.fact_sales (month, branch_id);
CREATE INDEX ON mart.fact_sales (product_id);
"""

TABLES = ["dim_branch", "dim_product", "fact_sales", "fact_inventory", "fact_opex"]


def connect(role):
    prefix = "NEXUS_APP" if role == "app" else "NEXUS_READER"
    return psycopg.connect(
        host=os.environ["NEXUS_DB_HOST"], port=os.environ["NEXUS_DB_PORT"],
        dbname=os.environ["NEXUS_DB_NAME"], user=os.environ[prefix + "_USER"],
        password=os.environ[prefix + "_PASSWORD"], connect_timeout=10,
    )


def csv_facts(name):
    """Row count and revenue total straight from the CSV file."""
    with open(DATA / name, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    revenue = sum(Decimal(r["revenue"]) for r in rows) if "revenue" in rows[0] else None
    return len(rows), revenue


def main():
    print("[1/3] Creating tables in mart (as nexus_app)...")
    with connect("app") as conn, conn.cursor() as cur:
        cur.execute(DDL)
        print("[2/3] Loading CSV files with COPY...")
        for table in TABLES:
            path = DATA / f"{table}.csv"
            with open(path, encoding="utf-8") as f:
                header = f.readline().strip()
                with cur.copy(f"COPY mart.{table} ({header}) FROM STDIN WITH (FORMAT csv)") as copy:
                    copy.write(f.read())
            print(f"      {table:<16} loaded")
        cur.execute("ANALYZE")

    print("[3/3] Verifying against the files (as nexus_reader)...")
    failures = 0
    with connect("reader") as conn, conn.cursor() as cur:
        for table in TABLES:
            expected_rows, expected_rev = csv_facts(f"{table}.csv")
            cur.execute(f"SELECT COUNT(*) FROM mart.{table}")
            rows = cur.fetchone()[0]
            ok = rows == expected_rows
            line = f"      {table:<16} rows {rows:>6} / {expected_rows:<6}"
            if expected_rev is not None:
                cur.execute(f"SELECT SUM(revenue) FROM mart.{table}")
                rev = cur.fetchone()[0]
                ok = ok and rev == expected_rev
                line += f"  revenue {rev:,.2f} / {expected_rev:,.2f}"
            failures += 0 if ok else 1
            print(line, "PASS" if ok else "FAIL")
    print("ALL TABLES LOADED AND VERIFIED" if failures == 0 else f"{failures} TABLE(S) FAILED")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
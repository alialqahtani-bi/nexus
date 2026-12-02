"""NEXUS - synthetic retail company with planted business problems.

Writes CSV files to data/company/ and the answer key to evaluation/ground_truth.json.
Deterministic: the same seed always gives the same data.
"""
import csv
import json
import math
import random
from datetime import date
from pathlib import Path

SEED = 2026
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "company"
EVAL = ROOT / "evaluation"

MONTHS = [date(2025 + (5 + i) // 12, (5 + i) % 12 + 1, 1) for i in range(18)]  # Jun 2025 - Nov 2026
BRANCHES = [  # id, city, region, size factor
    ("B01", "Riyadh", "Central", 1.6), ("B02", "Jeddah", "Western", 1.4),
    ("B03", "Dammam", "Eastern", 1.1), ("B04", "Najran", "Southern", 0.7),
    ("B05", "Abha", "Southern", 0.8), ("B06", "Makkah", "Western", 1.2),
    ("B07", "Madinah", "Western", 1.0), ("B08", "Tabuk", "Northern", 0.6),
]
CATEGORIES = [  # name, price range SAR, cost ratio
    ("Coffee & Tea", (25, 120), 0.58), ("Dates & Sweets", (30, 200), 0.55),
    ("Perfumes & Oud", (80, 900), 0.45), ("Home Appliances", (150, 1500), 0.70),
    ("Personal Care", (15, 90), 0.52), ("Electronics Accessories", (20, 300), 0.62),
]
SUPPLIERS = ["SUP-01", "SUP-02", "SUP-03", "SUP-04", "SUP-05"]
OPEX_BASE = {"Rent": 42000, "Salaries": 95000, "Utilities": 9000, "Marketing": 12000}

# ---- planted problems (the answer key) ----
DECLINE_BRANCH, DECLINE_FROM, DECLINE_FACTOR = "B07", 11, 0.65
RENT_BRANCH, RENT_FROM, RENT_FACTOR = "B05", 12, 1.55
COST_SUPPLIER, COST_FROM, COST_FACTOR = "SUP-03", 9, 1.22
DEAD_PRODUCTS, DEAD_FROM = [f"P{n:04d}" for n in range(291, 301)], 12
STOCKOUT_BRANCH, STOCKOUT_PRODUCT, STOCKOUT_MONTHS = "B02", "P0007", (14, 15)
PRICE_ANOMALY = ("B03", "P0120", 8, 10.0)
DUPLICATE_MONTH, DUPLICATE_COUNT = 15, 3


def build_products(rng):
    products = []
    for c_idx, (cat, (lo, hi), ratio) in enumerate(CATEGORIES):
        for k in range(50):
            pid = f"P{c_idx * 50 + k + 1:04d}"
            price = round(rng.uniform(lo, hi), 2)
            supplier = SUPPLIERS[(c_idx + k) % len(SUPPLIERS)]
            popularity = rng.lognormvariate(2.6, 0.6)
            if pid == STOCKOUT_PRODUCT:
                popularity = 60.0  # a clear best seller
            cost = round(price * ratio * rng.uniform(0.9, 1.1), 2)
            products.append((pid, f"{cat.split()[0]} item {k + 1:02d}", cat, supplier,
                             price, cost, popularity))
    return products


def main():
    rng = random.Random(SEED)
    OUT.mkdir(parents=True, exist_ok=True)
    EVAL.mkdir(parents=True, exist_ok=True)
    products = build_products(rng)

    sales, inventory, opex = [], [], []
    sale_id = 0
    for m_idx, month in enumerate(MONTHS):
        season = 1 + 0.15 * math.sin(2 * math.pi * (month.month - 3) / 12)
        for b_id, _, _, size in BRANCHES:
            for pid, _, _, supplier, price, cost, pop in products:
                units = max(0, round(pop * size * season * rng.uniform(0.8, 1.2)))
                if b_id == DECLINE_BRANCH and m_idx >= DECLINE_FROM:
                    units = round(units * DECLINE_FACTOR)
                if pid in DEAD_PRODUCTS and m_idx >= DEAD_FROM:
                    units = 0
                stockout = b_id == STOCKOUT_BRANCH and pid == STOCKOUT_PRODUCT and m_idx in STOCKOUT_MONTHS
                if stockout:
                    units = 0
                unit_cost = round(cost * (COST_FACTOR if supplier == COST_SUPPLIER and m_idx >= COST_FROM else 1), 2)
                unit_price = round(price * rng.uniform(0.95, 1.0), 2)
                if (b_id, pid, m_idx) == PRICE_ANOMALY[:3]:
                    unit_price = round(unit_price * PRICE_ANOMALY[3], 2)
                sale_id += 1
                sales.append([sale_id, month.isoformat(), b_id, pid, units, unit_price,
                              round(units * unit_price, 2), unit_cost, round(units * unit_cost, 2)])
                on_hand = 0 if stockout else round(pop * size * rng.uniform(1.2, 1.8))
                if pid in DEAD_PRODUCTS and m_idx >= DEAD_FROM:
                    on_hand = round(pop * size * 1.5)  # stock stays on the shelf
                inventory.append([month.isoformat(), b_id, pid, on_hand, round(on_hand * unit_cost, 2)])
            for item, base in OPEX_BASE.items():
                amount = base * size * rng.uniform(0.95, 1.05)
                if b_id == RENT_BRANCH and item == "Rent" and m_idx >= RENT_FROM:
                    amount *= RENT_FACTOR
                opex.append([month.isoformat(), b_id, item, round(amount, 2)])

    dup_rows = [r for r in sales if r[1] == MONTHS[DUPLICATE_MONTH].isoformat() and r[4] > 0]
    duplicated = rng.sample(dup_rows, DUPLICATE_COUNT)
    for row in duplicated:
        sale_id += 1
        sales.append([sale_id] + row[1:])

    def write(name, header, rows):
        with open(OUT / name, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        print(f"  {name:<26}{len(rows):>7} rows")

    print("Writing data/company/")
    write("dim_branch.csv", ["branch_id", "city", "region"], [b[:3] for b in BRANCHES])
    write("dim_product.csv", ["product_id", "product_name", "category", "supplier_id", "list_price"],
          [p[:5] for p in products])
    write("fact_sales.csv", ["sale_id", "month", "branch_id", "product_id", "units",
                             "unit_price", "revenue", "unit_cost", "cogs"], sales)
    write("fact_inventory.csv", ["month", "branch_id", "product_id", "on_hand_units",
                                 "on_hand_value"], inventory)
    write("fact_opex.csv", ["month", "branch_id", "expense_type", "amount"], opex)

    truth = [
        {"id": "T1", "type": "sales_decline", "branch": DECLINE_BRANCH,
         "from": MONTHS[DECLINE_FROM].isoformat(), "detail": "units down about 35%"},
        {"id": "T2", "type": "cost_spike", "branch": RENT_BRANCH, "expense": "Rent",
         "from": MONTHS[RENT_FROM].isoformat(), "detail": "rent up about 55%"},
        {"id": "T3", "type": "supplier_cost_increase", "supplier": COST_SUPPLIER,
         "from": MONTHS[COST_FROM].isoformat(), "detail": "unit cost up 22%, margin falls"},
        {"id": "T4", "type": "dead_stock", "products": DEAD_PRODUCTS,
         "from": MONTHS[DEAD_FROM].isoformat(), "detail": "no sales but stock on hand"},
        {"id": "T5", "type": "stockout", "branch": STOCKOUT_BRANCH, "product": STOCKOUT_PRODUCT,
         "months": [MONTHS[i].isoformat() for i in STOCKOUT_MONTHS], "detail": "best seller at zero stock"},
        {"id": "T6", "type": "price_anomaly", "branch": PRICE_ANOMALY[0], "product": PRICE_ANOMALY[1],
         "month": MONTHS[PRICE_ANOMALY[2]].isoformat(), "detail": "unit price 10x normal"},
        {"id": "T7", "type": "duplicate_rows", "sale_ids_original": [r[0] for r in duplicated],
         "month": MONTHS[DUPLICATE_MONTH].isoformat(), "detail": "3 sales lines duplicated"},
    ]
    (EVAL / "ground_truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    print(f"Answer key: evaluation/ground_truth.json ({len(truth)} planted problems)")


if __name__ == "__main__":
    main()
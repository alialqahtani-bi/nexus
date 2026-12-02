"""Score NEXUS detector findings against the planted answer key (evaluation/ground_truth.json).

The answer key is only read here, AFTER detection, to measure quality. The detectors never see it.
"""
from __future__ import annotations


def _truth_since(t: dict) -> str | None:
    return t.get("from") or t.get("month") or (t.get("months") or [None])[0]


def _matches(t: dict, f: dict) -> bool:
    e = f["entity"]
    kind = t["type"]
    if f["type"] != kind:
        return False
    if kind == "sales_decline":
        return e.get("branch") == t["branch"]
    if kind == "cost_spike":
        return e.get("branch") == t["branch"] and e.get("expense") == t["expense"]
    if kind == "supplier_cost_increase":
        return e.get("supplier") == t["supplier"]
    if kind == "dead_stock":
        return e.get("product") in t["products"]
    if kind in ("stockout", "price_anomaly"):
        return e.get("branch") == t["branch"] and e.get("product") == t["product"]
    if kind == "duplicate_rows":
        return e.get("duplicate_of") in t["sale_ids_original"]
    return False


def evaluate(findings: list[dict], truth: list[dict]) -> dict:
    """Detection rate over planted problems, plus precision and timing over findings."""
    rows = []
    used = set()
    for t in truth:
        hits = [i for i, f in enumerate(findings) if _matches(t, f)]
        used.update(hits)
        if t["type"] == "dead_stock":
            found = {findings[i]["entity"]["product"] for i in hits}
            recall = len(found & set(t["products"])) / len(t["products"])
            detected = recall >= 0.8
            note = f"{len(found)}/{len(t['products'])} products"
        elif t["type"] == "duplicate_rows":
            found = {findings[i]["entity"]["duplicate_of"] for i in hits}
            recall = len(found) / len(t["sale_ids_original"])
            detected = recall >= 0.8
            note = f"{len(found)}/{len(t['sale_ids_original'])} duplicates"
        else:
            detected = bool(hits)
            note = findings[hits[0]]["summary"] if hits else "not found"
        on_time = detected and any(findings[i]["since"] == _truth_since(t) for i in hits)
        rows.append({"id": t["id"], "type": t["type"], "detected": detected,
                     "since_correct": on_time, "note": note})
    false_positives = [f for i, f in enumerate(findings) if i not in used]
    detected = sum(r["detected"] for r in rows)
    return {
        "planted": len(truth),
        "detected": detected,
        "detection_rate": detected / len(truth) if truth else 0.0,
        "since_correct": sum(r["since_correct"] for r in rows),
        "findings": len(findings),
        "false_positives": len(false_positives),
        "precision": (len(findings) - len(false_positives)) / len(findings) if findings else 0.0,
        "rows": rows,
        "false_positive_findings": [f["summary"] for f in false_positives],
    }

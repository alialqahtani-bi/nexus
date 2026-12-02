"""NEXUS executive report (Arabic, HTML).

Built only from query results: the KPI row and the detector findings. Every number in the
report is copied from a query result; every recommendation points to the finding (F1, F2 ...)
that justifies it, and every finding points to the SQL that produced it.
"""
from __future__ import annotations

import html
from datetime import datetime

KPI_SQL = """
WITH s AS (
  SELECT MIN(month) AS first_month, MAX(month) AS last_month,
         SUM(revenue) AS revenue, SUM(cogs) AS cogs, SUM(units) AS units
  FROM mart.fact_sales
), o AS (SELECT SUM(amount) AS opex FROM mart.fact_opex)
SELECT s.first_month, s.last_month, ROUND(s.revenue, 2) AS revenue, ROUND(s.cogs, 2) AS cogs,
       ROUND(s.revenue - s.cogs, 2) AS gross_profit,
       ROUND(100 * (s.revenue - s.cogs) / NULLIF(s.revenue, 0), 2) AS gross_margin_pct,
       ROUND(o.opex, 2) AS opex, ROUND(s.revenue - s.cogs - o.opex, 2) AS operating_profit,
       s.units
FROM s, o"""

TITLES = {
    "sales_decline": "تراجع مبيعات فرع",
    "cost_spike": "ارتفاع غير طبيعي في المصاريف",
    "supplier_cost_increase": "تآكل هامش ربح مورّد",
    "dead_stock": "مخزون راكد",
    "stockout": "نفاد منتج من الأكثر مبيعًا",
    "price_anomaly": "سعر بيع غير معتاد",
    "duplicate_rows": "سجلات مبيعات مكررة",
}
PRIORITY = {"supplier_cost_increase": 1, "sales_decline": 1, "cost_spike": 2, "stockout": 2,
            "dead_stock": 3, "price_anomaly": 3, "duplicate_rows": 3}
PRIORITY_LABEL = {1: "عالية", 2: "متوسطة", 3: "تشغيلية"}
ACTIONS = {
    "sales_decline": "مراجعة أداء الفرع ميدانيًا (التشغيل، المنافسة، الموظفين) ومقارنة تشكيلة المنتجات بالفروع المماثلة.",
    "cost_spike": "مراجعة عقد/فاتورة البند ومقارنته بالفروع الأخرى، والتفاوض أو البحث عن بديل.",
    "supplier_cost_increase": "إعادة التفاوض مع المورّد أو تعديل أسعار البيع للمنتجات المتأثرة، أو تنويع الموردين.",
    "dead_stock": "تصريف المخزون (عرض أو نقل لفرع آخر) وإيقاف طلبات الشراء الجديدة لهذه المنتجات.",
    "stockout": "رفع حد إعادة الطلب للمنتج في الفرع ومراجعة سلسلة التوريد لمنع تكرار النفاد.",
    "price_anomaly": "التحقق من سجل البيع (خطأ إدخال أم تسعير خاطئ) وتصحيحه في النظام المصدر.",
    "duplicate_rows": "حذف السجلات المكررة من النظام المصدر بعد التحقق، وإضافة قيد يمنع التكرار.",
}


EXPENSES_AR = {"Rent": "الإيجار", "Salaries": "الرواتب", "Utilities": "الخدمات", "Marketing": "التسويق"}


def _num(value) -> float:
    return float(value)


def _id(value) -> str:
    """Show ids without a decimal part (metrics may store 19920 as 19920.0)."""
    try:
        number = float(value)
        return str(int(number)) if number.is_integer() else str(value)
    except (TypeError, ValueError):
        return str(value)


def _months(value) -> str:
    """Arabic count of months: شهر واحد، شهرين، 3 أشهر، 11 شهرًا."""
    n = int(round(_num(value)))
    if n == 1:
        return "شهر واحد"
    if n == 2:
        return "شهرين"
    if 3 <= n <= 10:
        return f"{n} أشهر"
    return f"{n} شهرًا"


def _pct(value) -> str:
    return f"{_num(value) * 100:.0f}%"


def arabic_summary(f: dict) -> str:
    """Arabic sentence for one finding, built from its query values. Falls back to the English summary."""
    m, kind = f.get("metrics") or {}, f["type"]
    try:
        if kind == "sales_decline":
            return (f"مبيعات الفرع {m['branch_id']} (بالوحدات) نزلت إلى {_pct(m['ratio'])} من مستواها الأساسي، "
                    f"بينما الفرع المتوسط عند {_pct(m['peer_median'])}")
        if kind == "cost_spike":
            item = EXPENSES_AR.get(str(m["expense_type"]), m["expense_type"])
            return (f"{item} في الفرع {m['branch_id']} وصل إلى {_pct(m['ratio'])} من مستواه الأساسي، "
                    f"بينما بقية الفروع عند {_pct(m['peer_median'])}")
        if kind == "supplier_cost_increase":
            return (f"هامش الربح الإجمالي لمنتجات المورّد {m['supplier_id']} انخفض من "
                    f"{_num(m['base_margin']) * 100:.1f}% إلى {_num(m['recent_margin']) * 100:.1f}%")
        if kind == "dead_stock":
            return (f"المنتج {m['product_id']}: لا مبيعات منذ 3 أشهر أو أكثر، وفي المخزون "
                    f"{_num(m['on_hand']):,.0f} وحدة بقيمة {_num(m['stock_value']):,.2f} ريال")
        if kind == "stockout":
            return (f"المنتج {m['product_id']} من الأكثر مبيعًا نفد من الفرع {m['branch_id']} لمدة "
                    f"{_months(m['months_out'])}، ومبيعاته المعتادة {_num(m['normal_monthly_units']):,.2f} وحدة شهريًا")
        if kind == "price_anomaly":
            return (f"عملية البيع {_id(m['sale_id'])}: المنتج {m['product_id']} في الفرع {m['branch_id']} بيع بسعر "
                    f"{_num(m['unit_price']):,.2f} ريال، أي {_num(m['price_ratio']):.2f} ضعف سعر القائمة "
                    f"({_num(m['list_price']):,.2f} ريال)")
        if kind == "duplicate_rows":
            return (f"عملية البيع {_id(m['duplicate_sale_id'])} مكررة من العملية {_id(m['first_sale_id'])} "
                    f"(الفرع {m['branch_id']}، المنتج {m['product_id']})، وتضيف إيرادًا غير حقيقي قدره "
                    f"{_num(m['extra_revenue']):,.2f} ريال")
    except (KeyError, TypeError, ValueError):
        pass
    return f["summary"]


def _fmt(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return html.escape(str(value))
    return f"{number:,.2f}" if number % 1 else f"{number:,.0f}"


def group_findings(findings: list[dict]) -> list[dict]:
    """One report item per (type), keeping all its findings; numbered F1, F2 ... by priority."""
    groups: dict[str, list[dict]] = {}
    for f in findings:
        groups.setdefault(f["type"], []).append(f)
    ordered = sorted(groups.items(), key=lambda kv: (PRIORITY.get(kv[0], 9), kv[0]))
    return [{"id": f"F{i}", "type": t, "items": items} for i, (t, items) in enumerate(ordered, 1)]


def build_report(kpi: dict, findings: list[dict], validation_note: str = "") -> str:
    groups = group_findings(findings)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    e = html.escape
    kpi_cards = [
        ("الإيرادات (ريال)", kpi["revenue"]), ("مجمل الربح (ريال)", kpi["gross_profit"]),
        ("هامش الربح الإجمالي %", kpi["gross_margin_pct"]), ("المصاريف التشغيلية (ريال)", kpi["opex"]),
        ("الربح التشغيلي (ريال)", kpi["operating_profit"]), ("الوحدات المباعة", kpi["units"]),
    ]
    parts = [f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>NEXUS - التقرير التنفيذي</title>
<style>
body{{font-family:"Segoe UI",Tahoma,Arial,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#1f2937;line-height:1.6}}
h1{{margin-bottom:4px}} .muted{{color:#6b7280;font-size:14px}}
.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:16px 0}}
.card{{border:1px solid #e5e7eb;border-radius:8px;padding:12px}} .card b{{display:block;font-size:20px}}
table{{border-collapse:collapse;width:100%;margin:8px 0 16px}} td,th{{border:1px solid #e5e7eb;padding:6px 8px;text-align:right;vertical-align:top}}
th{{background:#f9fafb}} .p1{{color:#b91c1c;font-weight:bold}} .p2{{color:#b45309;font-weight:bold}} .p3{{color:#1d4ed8;font-weight:bold}}
pre{{background:#f9fafb;border:1px solid #e5e7eb;padding:8px;overflow-x:auto;direction:ltr;text-align:left;font-size:12px}}
@media print{{pre{{white-space:pre-wrap;word-break:break-all;overflow:visible;font-size:9px}}
h2,h3{{break-after:avoid}}tr,li,pre{{break-inside:avoid}}
body{{-webkit-print-color-adjust:exact;print-color-adjust:exact}}}}
.ok{{background:#ecfdf5;border:1px solid #a7f3d0;padding:8px 12px;border-radius:8px}}
</style></head><body>
<h1>NEXUS - التقرير التنفيذي</h1>
<div class="muted">الفترة: {e(str(kpi['first_month'])[:10])} إلى {e(str(kpi['last_month'])[:10])} | أُنشئ: {now} | العملة: ريال سعودي</div>
<h2>المؤشرات الرئيسية</h2><div class="cards">"""]
    for label, value in kpi_cards:
        parts.append(f'<div class="card">{e(label)}<b>{_fmt(value)}</b></div>')
    parts.append("</div>")
    parts.append(f"<h2>ملخص: {len(groups)} مشكلة تحتاج قرارًا ({len(findings)} نتيجة تفصيلية)</h2>")
    parts.append("<table><tr><th>#</th><th>المشكلة</th><th>الأولوية</th><th>منذ</th><th>التفاصيل</th></tr>")
    for g in groups:
        p = PRIORITY.get(g["type"], 3)
        since = min((i["since"] or "") for i in g["items"]) or "-"
        detail = e(arabic_summary(g["items"][0])) + (f" (+{len(g['items']) - 1} أخرى)" if len(g["items"]) > 1 else "")
        parts.append(f'<tr><td>{g["id"]}</td><td>{e(TITLES.get(g["type"], g["type"]))}</td>'
                     f'<td class="p{p}">{PRIORITY_LABEL[p]}</td><td>{e(since)}</td><td>{detail}</td></tr>')
    parts.append("</table><h2>التوصيات</h2><table><tr><th>التوصية</th><th>مبنية على</th></tr>")
    for g in groups:
        parts.append(f"<tr><td>{e(ACTIONS.get(g['type'], '-'))}</td><td>{g['id']}</td></tr>")
    parts.append("</table><h2>التفاصيل والأدلة</h2>")
    for g in groups:
        parts.append(f"<h3>{g['id']} - {e(TITLES.get(g['type'], g['type']))}</h3><ul>")
        for item in g["items"]:
            parts.append(f"<li>منذ {e(item['since'] or '-')}: {e(arabic_summary(item))}</li>")
        parts.append(f"</ul><div class='muted'>الاستعلام الذي أنتج هذه النتيجة (قراءة فقط):</div>"
                     f"<pre>{e(g['items'][0]['sql'])}</pre>")
    parts.append(f"""<h2>كيف نضمن صحة الأرقام</h2>
<div class="ok">كل رقم في هذا التقرير منقول من نتيجة استعلام SQL مسجّل أعلاه، نُفّذ بحساب قراءة فقط بعد مروره على حارس SQL.
لم يُستخدم نموذج لغوي لحساب أي رقم أو كتابة أي توصية في هذا التقرير. {e(validation_note)}</div>
</body></html>""")
    return "\n".join(parts)

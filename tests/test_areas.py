"""M8: the six-area builder (insights/areas.py). Pure: a saved P&L report and/or a saved sales upload in, the six areas
out. Every figure carries a formula and its source; missing data is said in words, never shown as zero."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from gambit.insights.areas import AREA_ORDER, build_areas
from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine

P1, P2 = "P2023-01-01_2023-12-31", "P2024-01-01_2024-12-31"


def metric(formula, period, value, *, cmp=None, subject_key=None, subject=None, refs=("line:L00001",)):
    mid = f"{formula}.v1:{cmp}:{period}" if cmp else f"{formula}.v1:{period}"
    if subject_key:
        mid += ":" + subject_key
    return {"id": mid, "formula_id": f"{formula}.v1", "label": formula.replace("_", " ").capitalize(), "period_id": period,
            "comparison_period_id": cmp, "subject": subject, "value_kind": "money", "value": str(value), "status": "ok",
            "evidence_refs": list(refs), "reason": None, "missing": []}


def report(*, revenue=(100000, 90000), marketing=(10000, 10000), gross=("0.60", "0.50")):
    metrics = []
    for period, rev, mkt, gm in zip((P1, P2), revenue, marketing, gross):
        metrics += [metric("net_revenue", period, rev), metric("gross_margin", period, gm),
                    metric("operating_margin", period, "0.20"), metric("net_margin", period, "0.10"),
                    metric("net_profit", period, 10000), metric("total_expenses", period, 80000)]
        if mkt is not None:
            metrics += [metric("expense_category_total", period, mkt, subject_key="opex:marketing",
                               subject="Marketing (opex)", refs=("line:L00009",)),
                        metric("expense_category_contribution", period, "0.10", subject_key="opex:marketing")]
    metrics.append({**metric("period_comparability", P2, True, cmp=P1), "id": f"period_comparability.v1:{P1}:{P2}",
                    "value": True})
    change = (Decimal(revenue[1]) - Decimal(revenue[0])) / Decimal(revenue[0])
    metrics.append(metric("revenue_percentage_change", P2, change, cmp=P1))
    periods = [{"period_id": p, "start_date": s, "end_date": e, "label": f"{s[:4]}", "status": "analyzed"}
               for p, s, e in ((P1, "2023-01-01", "2023-12-31"), (P2, "2024-01-01", "2024-12-31"))]
    return {"result_status": "complete", "business_label": "Harbor Cafe", "reporting_periods": periods, "metrics": metrics}


def upload(kind=SalesKind.DETAIL):
    return SavedUpload("up1", "alice", None, kind, "square_items", "Square item sales", "layout", "x" * 64, "{}",
                       date(2024, 1, 1), date(2024, 3, 31), 0, 0, "2024-04-01")


def line(row, amount, day, *, customer=None, item="Latte", qty=None, discount=None):
    return StoredLine(row, Decimal(amount), day, None, None, None, None if discount is None else Decimal(discount), None, None,
                      False, None if qty is None else Decimal(qty), None, item, None, None, None, None, None, customer)


def sales(customers=("Ann", "Bo", "Cy", "Di", "Ed"), repeaters=1):
    rows, n = [], 2
    for i, name in enumerate(customers):
        days = [date(2024, 1, 5), date(2024, 2, 5)] if i < repeaters else [date(2024, 1, 5 + i)]
        for d in days:
            rows.append(line(n, "10.00", d, customer=name, qty="2"))
            n += 1
    return rows


def area(view, key):
    return next(a for a in view.areas if a.key == key)


def all_figures(view):
    return [f for a in view.areas for f in a.figures] + list(view.findings)


def test_the_six_areas_always_come_in_the_owners_order():
    assert [a.key for a in build_areas(None, None, None, []).areas] == list(AREA_ORDER)
    assert [a.title for a in build_areas(None, None, None, []).areas] == [
        "Customer Retention", "Revenue", "Marketing", "Operational Efficiency", "Demand Forecasting", "Pricing"]


def test_with_nothing_uploaded_every_area_names_the_file_that_would_answer_it():
    view = build_areas(None, None, None, [])
    assert {a.status for a in view.areas} == {"needs_file"}
    assert all(a.unlock for a in view.areas)
    assert view.findings == ()


def test_a_pl_alone_answers_revenue_efficiency_and_marketing_and_asks_for_sales_for_the_rest():
    view = build_areas(report(), "rep1", None, [])
    assert area(view, "revenue").status == "partly"
    assert area(view, "operational_efficiency").status == "ready"
    assert area(view, "marketing").status == "ready"
    assert area(view, "pricing").status == "partly"
    for key in ("customer_retention", "demand_forecasting"):
        assert area(view, key).status == "needs_file" and "sales" in area(view, key).unlock.lower()
    marketing = {f.label: f for f in area(view, "marketing").figures}
    share = marketing["Marketing spend as a share of net revenue"]
    assert share.value == "11.11%"  # 10,000 / 90,000 in the latest period
    assert "L00009" in share.source and "/" in share.formula
    assert "sales" in view.next_upload.lower()


def test_a_pl_with_no_marketing_line_says_so_in_words_not_zero():
    view = build_areas(report(marketing=(None, None)), "rep1", None, [])
    a = area(view, "marketing")
    assert a.status == "needs_file" and not a.figures
    assert any("no marketing" in c.lower() for c in a.cannot)


def test_sales_alone_answers_retention_and_demand_and_asks_for_a_pl():
    view = build_areas(None, None, upload(), sales())
    assert area(view, "customer_retention").status == "ready"
    assert area(view, "demand_forecasting").status == "ready"
    assert area(view, "operational_efficiency").status == "needs_file"
    assert "profit and loss" in area(view, "operational_efficiency").unlock.lower()
    retention = {f.label: f.value for f in area(view, "customer_retention").figures}
    assert retention["Repeat customers"] == "1 of 5 (20.0%)"
    demand = area(view, "demand_forecasting")
    assert any("2 months" in c and "12" in c for c in demand.cannot)


def test_both_files_give_something_real_in_every_area():
    view = build_areas(report(), "rep1", upload(), sales())
    assert all(a.status != "needs_file" for a in view.areas)
    assert view.next_upload is None


def test_every_figure_has_a_formula_and_a_source():
    for f in all_figures(build_areas(report(), "rep1", upload(), sales())):
        assert f.formula and f.source, f


def test_a_summary_sales_file_cannot_show_retention_and_says_why():
    view = build_areas(None, None, upload(SalesKind.SUMMARY), sales())
    a = area(view, "customer_retention")
    assert not any(f.label == "Repeat customers" for f in a.figures)
    assert any("summary" in c.lower() for c in a.cannot)


def test_pl_patterns_lead_the_findings_and_there_are_at_most_three():
    view = build_areas(report(), "rep1", upload(), sales(customers=("Ann", "Bo", "Cy", "Di", "Ed", "Fy"), repeaters=0))
    assert 1 <= len(view.findings) <= 3
    assert view.findings[0].area_key in ("revenue", "pricing", "operational_efficiency")  # a P&L pattern first
    assert any("fell" in f.text for f in view.findings)


@pytest.mark.parametrize("repeaters, flagged", [(1, False), (0, True)])
def test_repeat_customers_under_20_percent_is_a_finding_and_exactly_20_is_not(repeaters, flagged):
    view = build_areas(None, None, upload(), sales(repeaters=repeaters))
    assert any("came back" in f.text for f in view.findings) is flagged


def test_one_customer_over_20_percent_of_sales_is_a_finding():
    rows = sales()
    big = [line(100 + i, "100.00", date(2024, 3, 1), customer="Big Co") for i in range(2)]
    view = build_areas(None, None, upload(), rows + big)
    assert any("Big Co" in f.text and f.area_key == "customer_retention" for f in view.findings)


def test_one_item_over_40_percent_of_sales_is_a_finding_and_exactly_40_is_not():
    four = [line(i, "40.00", date(2024, 1, 2), item="Cake") for i in range(1)] + \
           [line(10 + i, "20.00", date(2024, 1, 2), item=f"Tea {i}") for i in range(3)]
    assert not any("Cake" in f.text for f in build_areas(None, None, upload(), four).findings)  # exactly 40%
    more = four + [line(50, "1.00", date(2024, 1, 2), item="Cake")]
    assert any("Cake" in f.text and f.area_key == "revenue" for f in build_areas(None, None, upload(), more).findings)


def test_average_price_needs_quantity_and_is_never_guessed():
    with_qty = {f.label: f.value for f in area(build_areas(None, None, upload(), sales()), "pricing").figures}
    assert with_qty["Average price: Latte"] == "$5.00"  # 10.00 / 2 on every row
    no_qty = [line(i, "10.00", date(2024, 1, 2)) for i in range(2, 6)]
    labels = [f.label for f in area(build_areas(None, None, upload(), no_qty), "pricing").figures]
    assert not any(l.startswith("Average price") for l in labels)

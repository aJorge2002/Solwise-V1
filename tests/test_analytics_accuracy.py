"""Wrong figures found by the generated-file oracle on 2026-12-22, one small file per cause, each keyed by hand.

Every case here gave a wrong number, a wrong name or a false alarm before that day's fixes."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from gambit.crm_import.aging import analyze_aging, read_aging
from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow
from gambit.crm_import.pipeline import analyze_pipeline, read_pipeline
from gambit.crm_import.stock import analyze_stock, read_stock
from gambit.crm_import.targets import analyze_targets, read_targets
from gambit.crm_import.values import read_amount
from gambit.insights.changes import build_changes
from gambit.insights.patterns import _dec, percent_text
from gambit.insights.pricing import build_pricing
from gambit.insights.products import build_products
from gambit.insights.retention import build_retention
from gambit.insights.sales_overview import build_overview
from gambit.insights.viewmodel import _display
from gambit.sales_import.contracts import Field, SalesKind, SalesOptions
from gambit.sales_import.reader import import_sales
from gambit.sales_store.store import SavedUpload, StoredLine

TODAY = date(2026, 12, 22)
JANUARY = (date(2026, 1, 1), date(2026, 1, 31))


def sales(text: str, **options):
    return import_sales(text.encode(), SalesOptions(today=TODAY, **options))


def summary(text: str):
    return sales(text, kind=SalesKind.SUMMARY, header_row=1, columns={0: Field.ITEM, 1: Field.AMOUNT}, period=JANUARY)


def upload(start: date, end: date) -> SavedUpload:
    return SavedUpload("u1", "alice", None, SalesKind.DETAIL, None, "Sales", "manual", "x" * 64, "{}", start, end, 0, 0, "2026-12-22")


def sale(row, day, amount, *, item="Latte", name=None, qty=1, discount=None, cost=None, refund=False):
    return StoredLine(row, Decimal(amount), day, None, None, None, Decimal(discount) if discount else None, None, None, refund,
                      None if qty is None else Decimal(qty), None, item, None, None, None, None, None, name,
                      Decimal(cost) if cost else None)


# ---------------------------------------------------------------- percentages rounded once, from the exact fraction

def test_a_percentage_is_rounded_once_from_its_exact_fraction():
    metric = {"value_kind": "ratio", "value": "0.150650", "value_exact": "150650400/1000000000"}   # 15.06504%: 15.07, not 15.06
    assert percent_text(_dec(metric)) == "15.07%" and _display(metric) == "15.07%"
    metric = {"value_kind": "ratio", "value": "-0.123550", "value_exact": "-123549600/1000000000"}  # 12.35496%: 12.35, not 12.36
    assert _display(metric) == "-12.35%"


def test_a_tiny_negative_percentage_is_zero_not_minus_zero():
    assert percent_text(Decimal("-0.00001")) == "0.00%" and percent_text(Decimal("-0.0001")) == "-0.01%"


def test_a_report_saved_without_the_exact_fraction_still_shows_its_percentage():
    assert _display({"value_kind": "ratio", "value": "0.250000", "value_exact": None}) == "25.00%"
    assert _display({"value_kind": "ratio", "value": "0.250000"}) == "25.00%"


# ---------------------------------------------------------------- total rows in a sales file

def test_a_customer_or_item_whose_name_starts_with_total_is_a_sale():
    result = sales("Customer,Date,Item,Quantity,Amount\nTotal Wine,2026-01-05,Case,1,100.00\nBob,2026-01-06,Case,1,50.00\n")
    assert result.counts.net_sales == Decimal("150.00") and result.counts.subtotals == 0
    result = summary("Item,Net sales\nLatte,100.00\nTotal Gym Pass,70.00\nTea,30.00\nTotal,200.00\n")
    assert result.counts.net_sales == Decimal("200.00") and "Total Gym Pass" in {l.item for l in result.lines}


@pytest.mark.parametrize("label", ["Total", "Totals", "TOTAL:", "Grand Total", "Subtotal", "Sub-total", "Total sales", "Net total"])
def test_every_common_total_row_is_left_out_of_a_summary(label):
    result = summary(f"Item,Net sales\nLatte,100.00\nTea,50.00\n{label},150.00\n")
    assert result.counts.net_sales == Decimal("150.00") and result.counts.subtotals == 1


def test_a_total_row_named_after_what_it_adds_up_is_left_out_by_its_arithmetic():
    result = summary("Item,Net sales\nLatte,100.00\nTea,50.00\nTotal drinks,150.00\nCake,20.00\n")
    assert result.counts.net_sales == Decimal("170.00") and result.counts.subtotals == 1


def test_a_grand_total_row_in_a_detail_file_does_not_make_it_unreadable():
    result = sales("Item,Date,Quantity,Amount\nCase,2026-01-05,1,100.00\nCup,2026-01-06,1,50.00\nGrand Total,,2,150.00\n")
    assert result.counts.net_sales == Decimal("150.00") and result.counts.subtotals == 1 and not result.hard_to_read


# ---------------------------------------------------------------- discounts under a dollar

def test_discounts_all_under_a_dollar_are_money_when_the_rows_prove_it():
    result = sales("Date,Item,Quantity,Unit Price,Discount,Amount\n2026-01-05,Latte,1,4.00,0.50,3.50\n2026-01-06,Latte,2,4.00,1.00,7.00\n")
    assert [l.discount for l in result.lines] == [Decimal("0.50"), Decimal("1.00")]


def test_discount_rates_are_still_read_as_rates():
    result = sales("Date,Item,Quantity,Unit Price,Discount,Amount\n2026-01-05,Latte,1,4.00,0.50,2.00\n2026-01-06,Latte,2,4.00,0.10,7.20\n")
    assert [l.discount for l in result.lines] == [Decimal("2.00"), Decimal("0.80")]


def test_discounts_that_could_be_rates_or_cents_are_never_dropped_silently():
    result = sales("Date,Item,Quantity,Discount,Amount\n2026-01-05,Latte,1,0.50,3.50\n2026-01-06,Latte,2,0,8.00\n")
    problem = next(p for p in result.problems if p.code == "discount_unclear")
    assert problem.rows == (2,) and "average prices are after them" in problem.message
    assert result.counts.net_sales == Decimal("11.50") and all(l.discount is None or not l.discount for l in result.lines)
    clear = sales("Date,Item,Quantity,Discount,Amount\n2026-01-05,Latte,1,$0.50,3.50\n")
    assert clear.lines[0].discount == Decimal("0.50") and not clear.problems


# ---------------------------------------------------------------- one name, one customer or item

def test_the_same_name_in_another_case_is_one_customer_and_one_item_on_every_page():
    lines = [sale(2, date(2026, 1, 1), "10.00", name="Bob Ray"), sale(3, date(2026, 1, 9), "20.00", name="BOB RAY", item="LATTE"),
             sale(4, date(2026, 1, 31), "5.00", name="Bob Ray")]
    up = upload(date(2026, 1, 1), date(2026, 1, 31))
    over = build_overview(up, lines)
    assert [(r.label, r.amount) for r in over.top_items] == [("Latte", Decimal("35.00"))]
    assert [(r.label, r.amount) for r in over.top_customers] == [("Bob Ray", Decimal("35.00"))]
    assert over.repeat_customers.value == 1
    assert [(c.name, c.visits) for c in build_retention(up, lines).customers] == [("Bob Ray", 3)]
    assert [h.item for h in build_pricing(up, lines).items] == ["Latte"]


def test_a_refund_on_another_day_is_not_a_second_purchase():
    lines = [sale(2, date(2026, 1, 5), "10.00", name="Ann"), sale(3, date(2026, 1, 9), "-10.00", name="Ann", refund=True)]
    assert build_overview(upload(date(2026, 1, 1), date(2026, 1, 31)), lines).repeat_customers.value == 0


def test_a_customer_with_only_a_refund_is_not_counted_as_bought_once():
    lines = [sale(2, date(2026, 1, 5), "10.00", name="Ann"), sale(3, date(2026, 1, 9), "-10.00", name="Cy", refund=True)]
    view = build_retention(upload(date(2026, 1, 1), date(2026, 1, 31)), lines)
    once = next(f for f in view.figures if f.label == "Bought once")
    assert once.value == "1 of 1"
    assert {c.name: c.status for c in view.customers} == {"Ann": "one_visit", "Cy": "no_purchase"}


# ---------------------------------------------------------------- months side by side

def test_months_that_are_not_next_to_each_other_are_never_compared():
    lines = [sale(2, date(2025, 7, 1), "3.34"), sale(3, date(2025, 12, 31), "24565.30")]
    assert build_changes(lines) is None
    assert build_products(lines, None).products[0].trend is None


def test_a_first_month_the_file_only_partly_covers_is_not_compared():
    daily = [sale(d, date(2026, 1, d), "10.00") for d in range(20, 32)] + [sale(40 + d, date(2026, 2, d), "10.00") for d in range(1, 29)]
    assert build_changes(daily) is None                       # 12 days against 28 is not a rise in sales
    monthly = [sale(2, date(2026, 1, 20), "10.00"), sale(3, date(2026, 2, 28), "20.00")]
    assert build_changes(monthly).change_percent == 100       # one sale a month: nothing says January started late


# ---------------------------------------------------------------- price changes

def test_a_price_change_is_judged_on_the_exact_price_not_the_rounded_one():
    # 1.94 / 10 = 0.194 (shown 0.19), then 1.96 / 10 = 0.196 (shown 0.20): a 1% move, not 5%
    lines = [sale(2, date(2026, 1, 1), "1.94", qty=10), sale(3, date(2026, 2, 28), "1.96", qty=10)]
    view = build_pricing(upload(date(2026, 1, 1), date(2026, 2, 28)), lines)
    assert view.changes == () and [m.price for m in view.items[0].months] == [Decimal("0.19"), Decimal("0.20")]


def test_a_move_of_exactly_five_percent_is_a_price_change():
    # 4.32 / 38 = 0.113684..., then 1.08 / 10 = 0.108: exactly 5% down
    lines = [sale(2, date(2026, 1, 1), "4.32", qty=38), sale(3, date(2026, 2, 28), "1.08", qty=10)]
    change = build_pricing(upload(date(2026, 1, 1), date(2026, 2, 28)), lines).changes[0]
    assert (change.direction, change.move) == ("down", "5.0%")


def test_a_quantity_only_held_steady_if_the_months_with_no_sales_count():
    # 10 a month at 4.00; at 5.00 one month of 10, then nothing for two months (the shop kept selling tea)
    lines = [sale(2 + m, date(2026, m, 10), "40.00", qty=10) for m in (1, 2, 3)] + [sale(9, date(2026, 4, 10), "50.00", qty=10)]
    lines += [sale(20 + m, date(2026, m, 28), "3.00", item="Tea") for m in range(1, 7)]
    view = build_pricing(upload(date(2026, 1, 1), date(2026, 6, 30)), lines)
    change = next(c for c in view.changes if c.item == "Latte")
    assert change.after_months == ("2026-04", "2026-05", "2026-06") and change.after == (10, 0, 0)
    assert not [i for i in view.worth_testing if i.rule == "rise_held"]


# ---------------------------------------------------------------- stock

STOCK = (b"SKU,Description,On Hand,Unit Cost,Value\nA,Screw,1000,0.005,5.00\nB,Nut,3,0.3333,1.00\nTotal,,1003,,6.00\n")


def test_a_unit_cost_below_a_cent_is_kept_for_the_product_page():
    costs = analyze_stock(read_stock(STOCK), TODAY)["unit_costs"]
    assert [c["cost"] for c in costs] == ["0.005", "0.3333"]
    product = build_products([sale(2, date(2026, 1, 5), "50.00", item="Screw", qty=1000)], None, stock_costs=costs).products[0]
    assert product.cost == Decimal("5.000") and product.gross_profit == Decimal("45.000")


def test_a_stated_value_that_only_differs_by_rounding_to_the_cent_is_not_an_error():
    analysis = analyze_stock(read_stock(STOCK), TODAY)
    assert analysis["flags"] == [] and analysis["value_differs"] == []
    wrong = analyze_stock(read_stock(STOCK.replace(b"0.3333,1.00", b"0.3333,1.02")), TODAY)
    assert [v["sku"] for v in wrong["value_differs"]] == ["B"]


# ---------------------------------------------------------------- cash flow

CASH = ("Statement of cash flows,2025\nOpening cash,100\nCash flows from operating activities,\nReceipts,50\nOther,10\n"
        "Net cash from operating activities,60\nCash flows from investing activities,\nEquipment,-5\nOther,{other}\n"
        "Net cash from investing activities,{net}\nClosing cash,{close}\n")


@pytest.mark.parametrize(("other", "net", "close"), [(10, 5, 165), (30, 25, 185)])
def test_a_line_called_other_in_two_sections_is_two_lines(other, net, close):
    month = analyze_cashflow(read_cashflow(CASH.format(other=other, net=net, close=close).encode()))
    assert (month["months"][0]["operating"], month["months"][0]["investing"]) == ("60.00", f"{net}.00")
    assert month["months"][0]["status"] == "balanced" and month["flags"] == []


def test_a_repeat_inside_one_section_is_still_counted_once():
    data = CASH.format(other=10, net=5, close=165).replace("Receipts,50\n", "Receipts,50\nReceipts,50\n").encode()
    out = analyze_cashflow(read_cashflow(data))
    assert out["months"][0]["operating"] == "60.00" and [f["code"] for f in out["flags"]] == ["duplicate_row"]


def test_a_difference_in_cents_is_never_said_to_be_zero():
    out = analyze_cashflow(read_cashflow(b"Statement of cash flows,2025\nOpening cash,100.25\nReceipts from operating,50\nClosing cash,150.75\n"))
    assert "(0.50 apart)" in next(f["text"] for f in out["flags"] if f["code"] == "does_not_add_up")


# ---------------------------------------------------------------- aging

def test_a_bucket_across_90_days_leaves_over_90_unknown():
    out = analyze_aging(read_aging(b"A/R Aging Summary\nCustomer,Current,1-60,61-120,Over 120,Total\nAcme,10,20,40,5,75\nBeta,1,2,3,4,10\n"))
    assert out["over_90"] is None
    out = analyze_aging(read_aging(b"A/R Aging Summary\nCustomer,Current,1-60,61-120,Over 120,Total\nAcme,10,20,0,5,35\nBeta,1,2,0,4,7\n"))
    assert out["over_90"] == "9.00"      # nothing sits in the 61-120 bucket, so the older one is all there is


def test_a_customer_whose_name_starts_with_total_is_owed_money_too():
    out = analyze_aging(read_aging(b"A/R Aging Summary\nCustomer,Current,1-30,31-60,Total\nAcme,10,20,40,70\nTotal Wine,1,2,3,6\nTotal,11,22,43,76\n"))
    assert out["outstanding"] == "76.00" and out["parties"] == 2 and out["total_row"]["status"] == "agrees"


# ---------------------------------------------------------------- pipeline and targets

def test_a_negative_shorthand_amount_is_negative():
    assert read_amount("(25k)").value == Decimal(-25000) and read_amount("-$1.5m").value == Decimal(-1500000)
    assert read_amount("$25k").value == Decimal(25000)


def test_the_total_row_of_a_deals_export_is_not_a_deal():
    out = analyze_pipeline(read_pipeline(b"Deal Name,Deal Stage,Amount,Probability\nA,Proposal,100,50%\nTotal Fitness,Proposal,25,50%\nTotal,,125,\n"), TODAY)
    assert out["deal_count"] == 2 and out["groups"]["other"]["count"] == 0 and out["groups"]["open"]["known_amount"] == "125.00"


def test_quarters_that_have_not_happened_yet_are_not_part_of_the_target_to_date():
    out = analyze_targets(read_targets(b"Rep,Annual Target,Q1 Act,Q2 Act,Q3 Act,Q4 Act\nAnn,400,100,100,,\nBob,400,110,100,,\n"))
    assert [(r["ytd_target"], r["attainment"], r["flags"]) for r in out["reps"]] == [("200.00", "1.0000", []), ("200.00", "1.0500", [])]
    assert out["team"]["attainment"] == "1.0250" and out["quarters"] == [1, 2]
    assert any("Q3" in n and "Q4" in n for n in out["notes"])


def test_the_equity_tile_shows_the_newest_date_whatever_the_column_order():
    from gambit.web.home_glance import balance_tile
    day = lambda as_at, equity: {"state": "analysed", "as_at": as_at, "metrics": {"equity": {"status": "ok", "value": equity}}}   # noqa: E731
    for dates in ([day("2025-12-31", "170.00"), day("2024-12-31", "150.00")], [day("2024-12-31", "150.00"), day("2025-12-31", "170.00")]):
        assert balance_tile({"currency": "USD", "dates": dates}, "/x")["value"] == "$170.00"


def test_the_figures_behind_a_loss_add_up_to_it():
    from gambit.books.report import analyze_to_report
    from gambit.insights.owner_overview import _pl_priority
    from gambit.insights.patterns import _Index
    rows = [("Sales", "revenue", "100.00"), ("Refunds", "revenue_adjustment", "0.00"), ("Goods", "cogs", "60.00"), ("Rent", "opex", "70.00"),
            ("Interest", "other_income", "5.00"), ("Bank", "other_expense", "3.00"), ("Tax", "tax", "4.00")]
    data = "period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis\n" + "".join(
        f"2025-01-01,2025-01-31,{a},{c},,{v},USD,1,detail,accrual\n" for a, c, v in rows)
    report = analyze_to_report(data.encode())
    evidence = _pl_priority(report, _Index(report), "", "", "USD").evidence
    found = {k.split(" (")[0]: Decimal(v.replace("$", "")) for k, v in evidence.inputs}
    assert found["Net profit"] == found["Net revenue"] - found["Total expenses"] + found["Other income"] - found["Tax"] == Decimal("-32.00")
    assert "before tax" in dict((k, k) for k, _v in evidence.inputs if k.startswith("Total expenses")).popitem()[0]


def test_a_quarter_one_rep_has_not_reported_is_still_flagged():
    out = analyze_targets(read_targets(b"Rep,Annual Target,Q1 Act,Q2 Act\nAnn,400,100,\nBob,400,110,100\n"))
    assert out["reps"][0]["missing_quarters"] == [2] and out["reps"][0]["ytd_target"] == "200.00"

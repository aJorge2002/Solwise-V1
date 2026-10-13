"""M6 Task 7: the overview's figures, each with its formula and source rows; truncation is disclosed."""
from datetime import date
from decimal import Decimal

from gambit.insights.sales_overview import MAX_EVIDENCE_ROWS, build_overview
from gambit.sales_import import SalesKind
from gambit.sales_store import SavedUpload, StoredLine


def line(row, amount, day=None, name=None, code=None, item="Latte", refund=False, tax=None, tip=None, start=None, end=None):
    return StoredLine(row, Decimal(amount), day, start, end, None, None, Decimal(tax) if tax else None,
                      Decimal(tip) if tip else None, refund, None, None, item, None, None, None, None, code, name)


def upload(kind=SalesKind.DETAIL):
    return SavedUpload("u1", "alice", "b1", kind, "square_item_sales", "Square item sales", "layout", "a" * 64, "{}",
                       date(2024, 1, 1), date(2024, 2, 28), 5, 0, "2026-10-11T00:00:00Z")


LINES = [
    line(2, "9.00", date(2024, 1, 5), "Jane Doe", 1, tax="0.72", tip="1.00"),
    line(3, "3.25", date(2024, 1, 6), None, None, item="Muffin"),
    line(4, "4.50", date(2024, 2, 11), "Jane Doe", 1),
    line(5, "18.00", date(2024, 2, 12), "Ann Lee", 2, item="Beans"),
    line(6, "-4.50", date(2024, 2, 12), "Jane Doe", 1, refund=True),
]


def figure(overview, figure_id):
    return next(f for f in overview.totals if f.figure_id == figure_id)


def test_totals_keep_refunds_tax_and_tips_apart():
    o = build_overview(upload(), LINES)
    assert figure(o, "gross_sales").value == Decimal("34.75")
    assert figure(o, "refunds").value == Decimal("-4.50")
    assert figure(o, "net_sales").value == Decimal("30.25")
    assert figure(o, "tax").value == Decimal("0.72") and figure(o, "tips").value == Decimal("1.00")
    assert figure(o, "net_sales").source_rows == (2, 3, 4, 5, 6)


def test_by_month_top_items_and_top_customers():
    o = build_overview(upload(), LINES)
    assert [(m.label, m.amount) for m in o.by_month] == [("2024-01", Decimal("12.25")), ("2024-02", Decimal("18.00"))]
    assert o.top_items[0].label == "Beans"
    assert [(c.label, c.amount) for c in o.top_customers] == [("Ann Lee", Decimal("18.00")), ("Jane Doe", Decimal("9.00"))]


def test_repeat_customers_count_distinct_purchase_dates():
    o = build_overview(upload(), LINES)
    assert o.repeat_customers.value == 1          # Jane Doe bought on 2024-01-05 and 2024-02-11


def test_the_share_with_no_customer_is_an_exact_decimal():
    share = build_overview(upload(), LINES).no_customer_share
    assert share.value == Decimal("10.7") and share.source_rows == (3,)      # 3.25 / 30.25 x 100 = 10.74...


def test_codes_are_shown_when_names_were_deleted():
    nameless = [line(2, "9.00", date(2024, 1, 5), None, 7)]
    o = build_overview(upload(), nameless)
    assert o.top_customers[0].label == "Customer 0007"


def test_a_summary_says_what_it_cannot_support():
    summary = [line(2, "135.00", None, "Jane Doe", 1, start=date(2024, 1, 1), end=date(2024, 3, 31))]
    o = build_overview(upload(SalesKind.SUMMARY), summary)
    assert o.repeat_customers is None
    assert any("retention" in text for text in o.cannot_support)


def test_discounts_are_shown_separately_when_the_file_states_them():
    with_discount = [StoredLine(2, Decimal("8.00"), date(2024, 1, 5), None, None, Decimal("9.00"), Decimal("1.00"),
                                None, None, False, None, None, "Latte", None, None, None, None, None, None)]
    o = build_overview(upload(), with_discount)
    assert figure(o, "discounts").value == Decimal("1.00") and figure(o, "discounts").source_rows == (2,)
    assert figure(o, "net_sales").value == Decimal("8.00")
    assert all(f.figure_id != "discounts" for f in build_overview(upload(), LINES).totals)   # none stated: no figure


def test_evidence_is_cut_at_twenty_rows_and_says_so():
    many = [line(i, "1.00", date(2024, 1, 1)) for i in range(2, 2 + 30)]
    net = figure(build_overview(upload(), many), "net_sales")
    assert len(net.source_rows) == MAX_EVIDENCE_ROWS and net.rows_total == 30

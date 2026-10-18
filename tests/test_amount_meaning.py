"""What a generic amount column (Price) means, from an anonymized order history (2026-10-17).

The fixture is derived from a real marketplace order history: 231 orders, 190 shipped, 41 canceled; shipped Price 6,343.46,
Tax 388.88, Shipping 1,524.08. The file does not say whether Price includes tax and shipping, so Solwise asks and, until
answered, shows the recorded order total. No name or address is in the fixture."""
import csv
import io
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from gambit.insights.chat import SalesContext, _sales_block
from gambit.insights.sales_basis import basis_of
from gambit.insights.sales_overview import build_overview
from gambit.sales_import import SalesKind
from gambit.sales_import.contracts import Field, SalesOptions
from gambit.sales_import.reader import import_sales
from gambit.sales_store.store import StoredLine
from gambit.web.sales_flow import matching_json

D = Decimal
FIXTURE = Path(__file__).parent / "fixtures" / "sales" / "order_history_price_tax_shipping.csv"
DATA = FIXTURE.read_bytes()


def read(basis=None, data=DATA):
    return import_sales(data, SalesOptions(amount_basis=basis))


def overview(result, options=None):
    upload = SimpleNamespace(kind=SalesKind.DETAIL, matching_json=matching_json(result, options or SalesOptions()))
    lines = [StoredLine(l.source_row, l.amount, l.sale_date, None, None, l.gross_amount, l.discount, l.tax, l.tip, l.refund,
                        l.quantity, l.unit_price, l.item, l.item_category, l.order_id, l.channel, l.location, None,
                        l.customer_name, l.product_cost, l.shipping, l.order_total) for l in result.lines]
    return build_overview(upload, lines), lines, upload


def figure(o, figure_id):
    return next(f for f in o.totals if f.figure_id == figure_id)


# ---------------------------------------------------------------- the file itself

def test_the_file_has_231_unique_orders_190_shipped_and_41_canceled():
    rows = list(csv.DictReader(io.StringIO(DATA.decode("utf-8"))))
    assert len(rows) == 231 and len({r["Order ID"] for r in rows}) == 231
    assert sum(r["Order status"] == "Shipped" for r in rows) == 190 and sum(r["Order status"] == "Canceled" for r in rows) == 41
    assert not any(r["Buyer"].startswith(("Ronnie", "Habib")) for r in rows)   # anonymized: no real names


def test_canceled_orders_are_left_out_once_and_never_become_refunds():
    result = read()
    assert result.counts.rows_read == 190 and result.counts.voided == 41 and result.counts.rows_left_out == 41
    assert not any(l.refund for l in result.lines) and len(result.lines) == 190


def test_shipped_totals_match_the_file():
    result = read()
    assert result.columns[3] is Field.AMOUNT and result.columns[5] is Field.SHIPPING
    assert sum(l.amount for l in result.lines) == D("6343.46")
    assert sum(l.tax for l in result.lines) == D("388.88") and sum(l.shipping for l in result.lines) == D("1524.08")


# ---------------------------------------------------------------- the meaning of Price

def test_an_unresolved_meaning_asks_one_optional_question_and_keeps_the_recorded_total():
    result = read()
    questions = [q for q in result.questions if q.question_id == "amount_basis"]
    assert len(questions) == 1 and not questions[0].blocking and result.status.value == "ready"   # the report is not blocked
    assert "189 of 190" in questions[0].prompt and "does not say" in questions[0].prompt           # evidence, not a claim
    assert result.counts.net_sales == D("6343.46") and all(l.order_total is None for l in result.lines)


def test_inclusive_meaning_gives_merchandise_sales_and_keeps_the_recorded_total():
    result = read("order_total")
    assert result.counts.net_sales == D("4430.50")
    assert sum(l.order_total for l in result.lines) == D("6343.46")
    assert all(l.amount == l.order_total - l.tax - l.shipping for l in result.lines)
    assert all(q.question_id != "amount_basis" for q in result.questions)


def test_merchandise_only_meaning_does_not_subtract_tax_or_shipping_again():
    result = read("merchandise")
    assert result.counts.net_sales == D("6343.46") and all(l.order_total is None for l in result.lines)


def test_an_amount_named_net_sales_beside_a_shipping_column_is_not_questioned():
    data = b"Order ID,Date,Item,Net Sales,Shipping,Status\nA1,2026-01-05,Mug,10.00,2.00,Shipped\nA2,2026-01-06,Mug,20.00,2.00,Shipped\n"
    result = import_sales(data, SalesOptions(kind=SalesKind.DETAIL))
    assert not any(q.question_id == "amount_basis" for q in result.questions) and result.counts.net_sales == D("30.00")


# ---------------------------------------------------------------- labels, refunds, consistency

def test_unresolved_is_never_called_net_sales_and_refunds_are_not_provided():
    o, lines, upload = overview(read())
    assert basis_of(upload).kind == "unresolved"
    assert figure(o, "net_sales").label == "Recorded order total" and figure(o, "net_sales").value == D("6343.46")
    assert all(f.label != "Net sales" for f in o.totals)
    refunds = figure(o, "refunds")
    assert refunds.value is None and "not provided" in refunds.formula and "not the same as zero" in refunds.formula
    assert figure(o, "tax").value == D("388.88") and figure(o, "shipping").value == D("1524.08")
    assert figure(o, "tax").label == "Tax (as listed)" and "may already be inside that total" in o.basis.note


def test_inclusive_shows_the_recorded_total_tax_shipping_and_merchandise():
    result = read("order_total")
    o, lines, upload = overview(result, SalesOptions(amount_basis="order_total"))
    assert basis_of(upload).kind == "order_total"
    assert figure(o, "recorded_order_total").value == D("6343.46")
    assert figure(o, "tax").value == D("388.88") and figure(o, "shipping").value == D("1524.08")
    lead = figure(o, "net_sales")
    assert lead.value == D("4430.50") and lead.label.startswith("Merchandise sales") and "refunds not reported" in lead.label
    assert figure(o, "refunds").value is None
    assert "not counted as sales or as a cost" in o.basis.note   # shipping is neither revenue nor expense here


def test_every_view_reconciles_to_the_same_metric():
    for basis, expected in ((None, D("6343.46")), ("order_total", D("4430.50")), ("merchandise", D("6343.46"))):
        result = read(basis)
        o, lines, upload = overview(result, SalesOptions(amount_basis=basis))
        lead = figure(o, "net_sales").value
        assert lead == expected == sum(l.amount for l in lines)
        assert sum(r.amount for r in o.by_month) == lead                       # monthly chart
        assert sum(r.amount for r in o.top_items) <= lead and sum(r.amount for r in o.top_customers) <= lead
        block, rows = _sales_block(SalesContext(o, "USD", result.counts.date_from, result.counts.date_to), "USD")
        sent = {engine_id: figure_ for engine_id, _kind, _ref, figure_, _entry in rows}
        assert sent["sales:net_sales"]["label"] == figure(o, "net_sales").label           # AI payload, same label...
        assert D(sent["sales:net_sales"]["value"].replace("$", "").replace(",", "")) == lead  # ...and the same number
        assert "sales:refunds" not in sent and "refunds are not provided" in block["note"]  # never sent as zero
        month_labels = {f["label"] for k, f in sent.items() if k.startswith("sales:month:")}
        assert month_labels == {figure(o, "net_sales").label}


def test_explicit_zero_refunds_still_show_as_zero():
    data = (b"Order ID,Date,Item,Amount,Refund Amount,Shipping,Status\n"
            b"A1,2026-01-05,Mug,10.00,0.00,2.00,Shipped\nA2,2026-01-06,Mug,20.00,0.00,2.00,Shipped\n")
    options = SalesOptions(kind=SalesKind.DETAIL, amount_basis="order_total", refund_amounts="before")
    result = import_sales(data, options)
    assert result.counts.net_sales == D("26.00")   # 30.00 recorded - 4.00 shipping
    o, _lines, _upload = overview(result, options)
    assert figure(o, "refunds").value == D("0")


def test_refund_rows_are_provided_and_summed():
    data = b"Order ID,Date,Item,Amount\nA1,2026-01-05,Mug,100.00\nA2,2026-01-06,Mug,-30.00\n"
    options = SalesOptions(kind=SalesKind.DETAIL, negatives_are_refunds=True)
    result = import_sales(data, options)
    o, _lines, _upload = overview(result, options)
    assert figure(o, "refunds").value == D("-30.00") and figure(o, "net_sales").value == D("70.00")


def test_buyers_matched_by_name_repeat_on_different_dates_and_the_formula_says_names_are_not_ids():
    o, _lines, _upload = overview(read("order_total"))
    assert o.repeat_customers.value == 9
    assert "names are not guaranteed to be unique" in o.repeat_customers.formula


def test_the_status_filter_is_not_limited_to_the_word_shipped():
    data = (b"Order ID,Date,Item,Amount,Tax,Shipping,Status\nA1,2026-01-05,Mug,10.00,0.00,2.00,Delivered\n"
            b"A2,2026-01-06,Mug,20.00,0.00,2.00,Canceled\nA3,2026-01-07,Mug,30.00,0.00,2.00,Completed\n")
    result = import_sales(data, SalesOptions(kind=SalesKind.DETAIL))
    assert result.counts.net_sales == D("40.00") and result.counts.voided == 1


# ---------------------------------------------------------------- reading gaps found by the 2026-10-18 audit

def test_a_utf16_export_is_read_like_the_same_file_in_utf8():
    text = "Date,Customer,Item,Quantity,Amount\n2026-01-05,Ann,Mug,1,20.00\n2026-01-06,Bo,Plate,2,30.00\n"
    utf8 = import_sales(text.encode(), SalesOptions(kind=SalesKind.DETAIL))
    utf16 = import_sales(text.encode("utf-16"), SalesOptions(kind=SalesKind.DETAIL))
    assert utf16.status == utf8.status and utf16.counts.net_sales == utf8.counts.net_sales == D("50.00")


def test_utf32_and_unmarked_utf16_are_still_refused():
    text = "Date,Customer,Item,Quantity,Amount\n2026-01-05,Ann,Mug,1,20.00\n"
    assert any(p.code == "unsupported_encoding" for p in import_sales(text.encode("utf-32"), SalesOptions()).problems)
    assert import_sales(text.encode("utf-16-le"), SalesOptions()).status.value == "refused"


def test_a_quantity_that_is_not_a_number_is_reported_and_the_sale_still_counts():
    data = b"Order ID,Date,Item,Quantity,Amount\nA1,2026-01-05,Mug,one,20.00\nA2,2026-01-06,Mug,2,30.00\nA3,2026-01-07,Mug,N/A,10.00\n"
    result = import_sales(data, SalesOptions(kind=SalesKind.DETAIL))
    problem = next(p for p in result.problems if p.code == "unreadable_quantity")
    assert problem.rows == (2, 4) and "2 rows have a quantity" in problem.message
    assert result.counts.net_sales == D("60.00")


def test_a_file_with_headings_and_no_rows_says_so_instead_of_asking_what_kind_of_file_it_is():
    for data in (b"Date,Customer,Item,Quantity,Amount\n", b"Date,Customer,Item,Quantity,Amount\n\n,,,,\n"):
        result = import_sales(data, SalesOptions())
        assert result.status.value == "refused" and [p.code for p in result.problems] == ["no_data_rows"] and not result.questions

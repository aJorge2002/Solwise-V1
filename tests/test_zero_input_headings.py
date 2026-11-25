"""Zero-input Task 1: exporter headings normalise the same way; a month column is a period."""
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType

import pytest

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.layouts import PLAIN_HEADINGS, plain_heading, recognise
from gambit.sales_import.reader import import_sales, read_sales_grid
from gambit.sales_import.values import read_month

TODAY = date(2026, 10, 15)
FIXTURES = Path(__file__).parent / "fixtures" / "zero_input"


@pytest.mark.parametrize("raw, plain", [
    ("net_sales_usd", "net sales"), ("unit_price_usd", "unit price"), ("Net Sales ($)", "net sales"),
    ("NET-SALES-GBP", "net sales"), ("order_date", "order date"), ("Created (UTC)", "created (utc)"),
])
def test_separators_are_turned_into_spaces_before_currency_marks_are_removed(raw, plain):
    assert plain_heading(raw) == plain


def test_a_snake_case_export_is_recognised_with_no_questions():
    data = (b"order_id,line_id,order_date,customer_id,product_name,quantity,unit_price_usd,discount_usd,refund_usd,"
            b"net_sales_usd,order_status,currency\r\n"
            b"HG-1,1,2026-04-06,C1,Tote,1,38.00,1.90,0.00,36.10,Completed,USD\r\n"
            b"HG-2,1,2026-04-07,C2,Bottle,2,32.00,3.20,0.00,60.80,Completed,USD\r\n"
            b"HG-3,1,2026-04-08,C1,Tote,1,38.00,0.00,0.00,38.00,Completed,USD\r\n")
    match = recognise(read_sales_grid(data))
    assert match is not None
    assert Field.AMOUNT in match.columns.values() and Field.SALE_DATE in match.columns.values()


@pytest.mark.parametrize("text, expected", [
    ("2026-01", (date(2026, 1, 1), date(2026, 1, 31))), ("2026-02", (date(2026, 2, 1), date(2026, 2, 28))),
    ("Jan 2026", (date(2026, 1, 1), date(2026, 1, 31))), ("September 2026", (date(2026, 9, 1), date(2026, 9, 30))),
    ("2026-13", None), ("2026-01-05", None), ("Total", None), ("", None),
])
def test_read_month(text, expected):
    assert read_month(text) == expected


def test_month_and_period_headings_are_period_start_only_without_a_sale_date_heading():
    assert PLAIN_HEADINGS["month"] is Field.PERIOD_START
    assert PLAIN_HEADINGS["period"] is Field.PERIOD_START
    assert PLAIN_HEADINGS["sales month"] is Field.PERIOD_START
    from gambit.sales_import.layouts import _from_plain_headings
    summary = read_sales_grid(b"Month,Customer,Net Sales ($)\r\n2026-01,Acme,100\r\n")
    match = _from_plain_headings(summary)
    assert match is not None and match.kind is SalesKind.SUMMARY
    assert match.columns == {0: Field.PERIOD_START, 1: Field.CUSTOMER_NAME, 2: Field.AMOUNT}
    detail = read_sales_grid(b"Order Date,Month,Order ID,Customer,Net Sales ($)\r\n2026-01-05,2026-01,A1,Acme,100\r\n")
    match = recognise(detail)
    assert match is not None
    assert Field.PERIOD_START not in match.columns.values() and Field.SALE_DATE in match.columns.values()
    assert 1 not in match.columns


def test_a_monthly_summary_reads_each_month_as_its_own_period():
    data = (b"Month,Orders,Gross Sales ($),Discounts ($),Refunds ($),Net Sales ($)\r\n"
            b"2026-01,130,7305,133.8,77.15,7094.05\r\n2026-02,150,8246,125.7,136.6,7983.7\r\n")
    result = import_sales(data, SalesOptions(kind=SalesKind.SUMMARY, header_row=1, today=TODAY, placeholders=frozenset(),
                                             columns=MappingProxyType({0: Field.PERIOD_START, 5: Field.AMOUNT})))
    assert result.status is ImportStatus.READY
    assert [(l.period_start, l.period_end) for l in result.lines] == [
        (date(2026, 1, 1), date(2026, 1, 31)), (date(2026, 2, 1), date(2026, 2, 28))]


def test_a_detail_export_with_a_month_column_reads_as_before():
    data = (FIXTURES / "sales_transactions_2026.csv").read_bytes()
    result = import_sales(data, SalesOptions(today=TODAY))
    assert result.status is ImportStatus.READY
    assert result.layout == "generic_headings"
    assert result.counts.net_sales == Decimal("81557.95")


def test_the_snake_case_sales_file_is_now_recognised():
    match = recognise(read_sales_grid((FIXTURES / "live_test_sales.csv").read_bytes()))
    assert match is not None
    assert Field.AMOUNT in match.columns.values() and Field.SALE_DATE in match.columns.values()


MONTHLY = (b"Month,Orders,Gross Sales ($),Discounts ($),Refunds ($),Net Sales ($)\r\n"
           b"2026-01,130,7305,133.8,77.15,7094.05\r\n2026-02,150,8246,125.7,136.6,7983.7\r\n")
NO_ASK = dict(today=TODAY, placeholders=frozenset())


def test_a_monthly_summary_is_read_with_no_input():
    result = import_sales(MONTHLY, SalesOptions(**NO_ASK))
    assert result.status is ImportStatus.READY
    assert result.counts.net_sales == Decimal("15077.75")
    # a refunded row is a sale line and a refund line, so read each month once, in file order
    assert list(dict.fromkeys((l.period_start, l.period_end) for l in result.lines)) == [
        (date(2026, 1, 1), date(2026, 1, 31)), (date(2026, 2, 1), date(2026, 2, 28))]


def test_a_full_date_period_column_still_asks_for_the_period():
    data = b"Month,Net Sales ($)\r\n2026-01-05,100\r\n2026-02-05,200\r\n"
    result = import_sales(data, SalesOptions(kind=SalesKind.SUMMARY, header_row=1,
                                             columns=MappingProxyType({0: Field.PERIOD_START, 1: Field.AMOUNT}), **NO_ASK))
    assert result.status is not ImportStatus.READY
    assert any(q.question_id == "period" for q in result.questions)


def test_total_and_full_date_rows_among_months_are_left_out_not_summed():
    data = MONTHLY + b"Total,280,15551,259.5,213.75,15077.75\r\n2026-03-05,1,10,0,0,10\r\n"
    result = import_sales(data, SalesOptions(**NO_ASK))
    assert {l.source_row for l in result.lines} == {2, 3}
    assert result.counts.net_sales == Decimal("15077.75")
    assert result.counts.rows_left_out >= 2


def test_an_explicit_period_wins_over_the_month_cells():
    result = import_sales(MONTHLY, SalesOptions(period=(date(2026, 1, 1), date(2026, 2, 28)), **NO_ASK))
    assert {(l.period_start, l.period_end) for l in result.lines} == {(date(2026, 1, 1), date(2026, 2, 28))}

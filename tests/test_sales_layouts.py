"""M6 Task 4: known layouts are recognised by their headings, read with no questions where nothing is ambiguous."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.layouts import recognise
from gambit.sales_import.reader import import_sales, read_sales_grid

FIX = Path(__file__).parent / "fixtures" / "sales"
TODAY = date(2026, 10, 11)
NO_PLACEHOLDERS = dict(today=TODAY, placeholders=frozenset())


def load(name: str) -> bytes:
    return (FIX / name).read_bytes()


@pytest.mark.parametrize("name, layout_id, kind", [
    ("square_item_sales.csv", "square_item_sales", SalesKind.DETAIL),
    ("square_transactions.csv", "square_transactions", SalesKind.DETAIL),
    ("toast_item_details.csv", "toast_item_details", SalesKind.DETAIL),
    ("qb_sales_by_customer_detail.csv", "qb_sales_by_customer_detail", SalesKind.DETAIL),
    ("qb_sales_by_customer_summary.csv", "qb_sales_by_customer_summary", SalesKind.SUMMARY),
    ("qb_sales_by_item_summary.csv", "qb_sales_by_item_summary", SalesKind.SUMMARY),
])
def test_each_known_layout_is_recognised(name, layout_id, kind):
    match = recognise(read_sales_grid(load(name)))
    assert match is not None and match.layout_id == layout_id and match.kind is kind


def test_an_extra_column_does_not_stop_recognition_and_is_ignored():
    data = load("square_item_sales.csv").replace(b"Card Brand,PAN Suffix", b"Card Brand,PAN Suffix,My Extra", 1)
    match = recognise(read_sales_grid(data))
    assert match is not None and match.layout_id == "square_item_sales"
    assert 32 not in match.columns


def test_square_item_sales_reads_refunds_and_never_keeps_card_digits():
    result = import_sales(load("square_item_sales.csv"), SalesOptions(**NO_PLACEHOLDERS))
    assert result.status is ImportStatus.READY, (result.questions, result.problems, result.checks)
    assert [l.amount for l in result.lines] == [Decimal("9.00"), Decimal("3.25"), Decimal("-4.50")]
    assert result.lines[2].refund is True                 # Event Type: Refund
    assert result.lines[0].tax == Decimal("0.72")
    headings = result.headings
    assert headings.index("PAN Suffix") in result.contact_columns


def test_square_transactions_keeps_tax_and_tip_out_of_the_amount():
    result = import_sales(load("square_transactions.csv"), SalesOptions(**NO_PLACEHOLDERS))
    line = result.lines[0]
    assert line.amount == Decimal("9.00") and line.tax == Decimal("0.72") and line.tip == Decimal("1.00")


def test_toast_voids_are_left_out():
    result = import_sales(load("toast_item_details.csv"), SalesOptions(**NO_PLACEHOLDERS, date_order="MDY"))
    assert [l.source_row for l in result.lines] == [2] and result.counts.voided == 1


def test_quickbooks_detail_takes_the_customer_from_group_rows():
    result = import_sales(load("qb_sales_by_customer_detail.csv"), SalesOptions(**NO_PLACEHOLDERS, date_order="MDY"))
    assert result.status is ImportStatus.READY, (result.questions, result.problems, result.checks)
    assert [(l.customer_name, l.amount) for l in result.lines] == [
        ("Jane Doe", Decimal("90.00")), ("Jane Doe", Decimal("45.00")), ("Ann Lee", Decimal("54.00"))]
    assert result.counts.subtotals == 3                   # two "Total for" rows and TOTAL


def test_quickbooks_summary_takes_its_period_from_the_title():
    result = import_sales(load("qb_sales_by_customer_summary.csv"), SalesOptions(**NO_PLACEHOLDERS))
    assert result.status is ImportStatus.READY, (result.questions, result.problems, result.checks)
    assert {(l.customer_name, l.period_start, l.period_end) for l in result.lines} == {
        ("Jane Doe", date(2024, 1, 1), date(2024, 3, 31)), ("Ann Lee", date(2024, 1, 1), date(2024, 3, 31))}


def test_quickbooks_item_summary_reads_items_and_quantities():
    result = import_sales(load("qb_sales_by_item_summary.csv"), SalesOptions(**NO_PLACEHOLDERS))
    assert [(l.item, l.quantity, l.amount) for l in result.lines] == [
        ("Catering Tray", Decimal("3"), Decimal("135.00")), ("Coffee Beans", Decimal("3"), Decimal("54.00"))]


def test_a_quickbooks_profit_and_loss_is_not_taken_for_a_sales_summary():
    """Both have a blank first heading and a single "Total" column; only the title row tells them apart."""
    pl = (Path(__file__).parent / "fixtures" / "books_import" / "accounting_export_single.csv").read_bytes()
    assert recognise(read_sales_grid(pl)) is None



# ---------------------------------------------------------------- 2026-10-12: a sales file recognised from plain headings

ORDERS = (b"Order #,Order Date,Customer,Region,Channel,SKU,Qty,Unit Price,Discount,Line Total,Sales Rep,Paid?\n"
          b"SO-1,2026-07-20,Amazon Marketplace,,Amazon,SW-PL1200,20,54.99,,1099.80,,Y\n"
          b"SO-2,2026-07-21,NetHaus GmbH,DE,Trade,SW-RT-5G,2,329.00,0.1,592.20,Tom,N\n")


def test_ordinary_order_headings_are_recognised_without_matching_by_hand():
    match = recognise(read_sales_grid(ORDERS))
    assert match is not None and match.layout_id == "generic_headings"
    fields = {i: f for i, f in match.columns.items()}
    assert fields == {0: Field.ORDER_ID, 1: Field.SALE_DATE, 2: Field.CUSTOMER_NAME, 3: Field.LOCATION, 4: Field.CHANNEL,
                      5: Field.ITEM, 6: Field.QUANTITY, 7: Field.UNIT_PRICE, 8: Field.DISCOUNT, 9: Field.AMOUNT}


SNAKE_CASE_ORDERS = (
    b"order_id,order_date,customer_id,sku,product_name,sales_channel,quantity,unit_price,gross_sales,"
    b"discount_amount,refund_amount,net_sales,cost_of_goods_sold,order_status,currency\n"
    b"A1,2026-01-02,C1,SKU-1,Cap,online,2,10.00,20.00,2.00,0.00,18.00,8.00,paid,USD\n"
    b"A2,2026-01-03,C2,SKU-2,Hat,shop,1,15.00,15.00,0.00,15.00,0.00,refunded,USD\n"
)


def test_self_describing_snake_case_export_is_recognised_and_proves_refunds_are_already_in_net_sales():
    match = recognise(read_sales_grid(SNAKE_CASE_ORDERS))
    assert match is not None and match.layout_id == "generic_headings"
    assert set(match.columns.values()) >= {
        Field.ORDER_ID, Field.SALE_DATE, Field.ITEM, Field.CHANNEL, Field.QUANTITY, Field.UNIT_PRICE,
        Field.GROSS_AMOUNT, Field.DISCOUNT, Field.REFUND_AMOUNT, Field.AMOUNT, Field.STATUS,
    }
    assert match.columns[4] is Field.ITEM and 3 not in match.columns
    result = import_sales(SNAKE_CASE_ORDERS, SalesOptions(**NO_PLACEHOLDERS))
    assert result.status is ImportStatus.READY, (result.questions, result.checks)
    assert not any(q.question_id == "refund_amounts" for q in result.questions)
    assert result.counts.net_sales == Decimal("18.00")
    check = next(check for check in result.checks if check.name == "refund_basis")
    assert check.passed and "after refunds" in check.detail


@pytest.mark.parametrize("header", [
    b"Deal ID,Deal Name,Company,Deal Stage,Amount,Close Date,Create Date",  # a CRM pipeline: not sales
    b"Invoice No,Supplier,Inv Date,Due Date,Net,VAT,Gross,Currency,Status",  # supplier bills: costs, not sales
    b"Scan Time,First Name,Last Name,Company,Email,Phone,Rating",  # trade-show leads
    b"SKU,Description,Qty On Hand,Unit Cost,Reorder Pt",  # a stock report
])
def test_files_that_are_not_sales_are_not_recognised_from_their_headings(header):
    assert recognise(read_sales_grid(header + b"\nx,y,z,1,2,3,4\n")) is None


def test_a_discount_rate_column_is_read_as_money_off_and_the_quantity_check_passes():
    """2026-10-12, the owner's order export: Line Total = Qty x Unit Price x (1 - Discount), the discount written as
    5% or 0.1. Each row's discount becomes money (rounded to the cent); the check allows that cent of rounding."""
    data = (b"Order #,Order Date,Customer,SKU,Qty,Unit Price,Discount,Line Total\n"
            b"SO-1,2026-06-17,Smith's Electrical,SW-SW08-POE,10,58.4,5%,554.81\n"
            b"SO-2,2026-06-05,Amazon Marketplace,SW-RT-5G-X,20,329,0.1,5922\n"
            b"SO-3,2026-07-20,Amazon Marketplace,SW-PL1200-2PK,20,54.99,,1099.8\n")
    match = recognise(read_sales_grid(data))
    assert match.columns[6] == Field.DISCOUNT
    result = import_sales(data, SalesOptions(kind=SalesKind.DETAIL, header_row=match.header_row,
                                             columns=match.columns, date_order="MDY", negatives_are_refunds=True))
    assert result.status is ImportStatus.READY, [c.detail for c in result.checks]
    discounts = {l.source_row: l.discount for l in result.lines}
    assert discounts == {2: Decimal("29.20"), 3: Decimal("658.00"), 4: None}
    assert all(c.passed for c in result.checks)


def test_a_money_discount_column_is_left_as_money():
    data = (b"Order Date,Item,Qty,Unit Price,Discount,Line Total\n2026-06-17,Cap,2,10,3.00,17.00\n"
            b"2026-06-18,Hat,1,20,0,20.00\n")
    match = recognise(read_sales_grid(data))
    result = import_sales(data, SalesOptions(kind=SalesKind.DETAIL, header_row=match.header_row, columns=match.columns,
                                             date_order="MDY", negatives_are_refunds=True))
    assert [l.discount for l in result.lines] == [Decimal("3.00"), Decimal("0")]


def test_a_whole_number_in_a_rate_column_is_a_percentage_only_when_the_rows_prove_it():
    head = b"Order Date,Item,Qty,Unit Price,Discount,Line Total\n"
    proved = head + b"2026-06-17,Cap,10,100,15,850\n2026-06-18,Hat,2,10,5%,19\n"  # 15 = 15%: 10 x 100 x 0.85 = 850
    money = head + b"2026-06-17,Cap,10,100,15,985\n2026-06-18,Hat,2,10,5%,19\n"   # 15 = 15 off: not a rate column
    def read(data):
        m = recognise(read_sales_grid(data))
        return import_sales(data, SalesOptions(kind=SalesKind.DETAIL, header_row=m.header_row, columns=m.columns,
                                               date_order="MDY", negatives_are_refunds=True))
    assert [l.discount for l in read(proved).lines] == [Decimal("150.00"), Decimal("1.00")]
    assert read(money).lines[0].discount != Decimal("150.00")


def test_whole_numbers_that_sometimes_look_like_money_off_are_never_read_as_percentages():
    head = b"Order Date,Item,Qty,Unit Price,Discount,Line Total\n"
    mixed = head + b"2026-06-17,Cap,10,100,15,850\n2026-06-18,Hat,10,100,15,985\n2026-06-19,Bag,2,10,5%,19\n"
    m = recognise(read_sales_grid(mixed))
    r = import_sales(mixed, SalesOptions(kind=SalesKind.DETAIL, header_row=m.header_row, columns=m.columns,
                                         date_order="MDY", negatives_are_refunds=True))
    assert Decimal("150.00") not in [l.discount for l in r.lines]  # one row says 15%, another 15 off: undecided

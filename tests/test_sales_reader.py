"""M6 Task 3: the sales reader with an explicit column matching. Ask, never guess; blank is never zero."""
from datetime import date
from decimal import Decimal
from pathlib import Path

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.reader import import_sales

FIX = Path(__file__).parent / "fixtures" / "sales"
GENERIC = (FIX / "generic_detail.csv").read_bytes()
MESSY = (FIX / "messy_detail.csv").read_bytes()
TODAY = date(2026, 10, 11)
GENERIC_COLUMNS = {0: Field.SALE_DATE, 1: Field.ITEM, 2: Field.QUANTITY, 3: Field.UNIT_PRICE, 4: Field.AMOUNT,
                   5: Field.CUSTOMER_NAME}
ANSWERED = dict(kind=SalesKind.DETAIL, header_row=1, columns=GENERIC_COLUMNS, today=TODAY,
                placeholders=frozenset({"walk-in"}), negatives_are_refunds=True)


def test_an_unrecognised_file_with_no_matching_is_hard_to_read():
    result = import_sales(GENERIC, SalesOptions(today=TODAY))
    assert result.status is ImportStatus.NEEDS_ANSWERS
    assert "layout_not_recognised" in result.hard_to_read
    assert result.lines == ()


def test_the_owners_matching_reads_every_line_and_drops_the_email_column():
    result = import_sales(GENERIC, SalesOptions(**ANSWERED))
    assert result.status is ImportStatus.READY, (result.problems, result.questions, result.checks)
    assert 6 in result.contact_columns and 6 not in result.columns
    assert [line.source_row for line in result.lines] == [2, 3, 4, 5, 6]
    assert result.lines[0].amount == Decimal("9.00") and result.lines[0].customer_name == "Jane Doe"


def test_a_blank_amount_is_left_out_and_never_zero():
    result = import_sales(GENERIC, SalesOptions(**ANSWERED))
    assert all(line.source_row != 7 for line in result.lines)
    assert any(p.code == "blank_amount" and p.rows == (7,) for p in result.problems)
    assert result.counts.blank_amount == 1
    assert result.counts.net_sales == Decimal("9.00") + Decimal("3.25") + Decimal("4.50") + Decimal("18.00") - Decimal("4.50")


def test_placeholders_are_found_and_count_as_no_customer_once_confirmed():
    unconfirmed = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "placeholders": None}))
    assert "Walk-in" in unconfirmed.placeholders_found
    assert any(q.question_id == "placeholders" for q in unconfirmed.questions)
    confirmed = import_sales(GENERIC, SalesOptions(**ANSWERED))
    muffin = next(line for line in confirmed.lines if line.source_row == 3)
    assert muffin.customer_name is None


def test_unmarked_negative_amounts_are_asked_about():
    asked = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "negatives_are_refunds": None}))
    assert any(q.question_id == "negatives" and q.blocking for q in asked.questions)
    assert asked.status is ImportStatus.NEEDS_ANSWERS
    refunds = import_sales(GENERIC, SalesOptions(**ANSWERED))
    assert next(l for l in refunds.lines if l.source_row == 6).refund is True
    left_out = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "negatives_are_refunds": False}))
    assert all(l.source_row != 6 for l in left_out.lines)


def test_negative_rows_left_out_by_choice_are_counted_and_listed():
    result = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "negatives_are_refunds": False}))
    assert any(p.code == "negatives_left_out" and p.rows == (6,) for p in result.problems)
    assert result.counts.rows_left_out == 2          # row 6 (negative, the owner's choice) and row 7 (blank amount)


def test_names_are_never_merged_by_guesswork():
    data = GENERIC.replace(b"Ann Lee", b"Jane D.")
    result = import_sales(data, SalesOptions(**ANSWERED))
    assert {l.customer_name for l in result.lines} >= {"Jane Doe", "Jane D."}


MESSY_COLUMNS = {0: Field.SALE_DATE, 1: Field.ITEM, 2: Field.QUANTITY, 3: Field.AMOUNT, 4: Field.TAX, 5: Field.TIP,
                 6: Field.STATUS, 7: Field.CUSTOMER_NAME}
MESSY_ANSWERED = dict(kind=SalesKind.DETAIL, header_row=3, columns=MESSY_COLUMNS, today=TODAY, date_order="MDY",
                      two_digit_years=True, placeholders=frozenset(), negatives_are_refunds=False)


def test_two_digit_years_are_asked_not_assumed():
    result = import_sales(MESSY, SalesOptions(**{**MESSY_ANSWERED, "two_digit_years": None}))
    assert any(q.question_id == "two_digit_years" for q in result.questions)
    assert result.status is ImportStatus.NEEDS_ANSWERS


def test_messy_file_titles_footers_totals_voids_refunds_tax_and_tips():
    result = import_sales(MESSY, SalesOptions(**MESSY_ANSWERED))
    assert result.status is ImportStatus.READY, (result.problems, result.questions, result.checks)
    rows = {line.source_row: line for line in result.lines}
    assert set(rows) == {4, 6}                       # row 5 voided, row 7 total, row 8 footer
    assert rows[4].amount == Decimal("4.50") and rows[4].tax == Decimal("0.36") and rows[4].tip == Decimal("1.00")
    assert rows[4].sale_date == date(2024, 3, 1)
    assert rows[6].refund is True and rows[6].amount == Decimal("-4.50")
    assert result.counts.voided == 1 and result.counts.subtotals == 1


def test_footer_rows_are_left_out_and_listed():
    result = import_sales(MESSY, SalesOptions(**MESSY_ANSWERED))
    assert any(p.code == "skipped" and p.rows == (8,) for p in result.problems)
    assert result.counts.rows_left_out == 3          # row 5 voided, row 7 total, row 8 footer


def test_an_email_in_the_name_column_is_dropped_and_counted():
    result = import_sales(MESSY, SalesOptions(**MESSY_ANSWERED))
    row4 = next(l for l in result.lines if l.source_row == 4)
    assert row4.customer_name is None
    assert result.counts.names_dropped_as_contact == 1


def test_future_dates_fail_the_check():
    result = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "today": date(2024, 2, 1)}))
    assert result.status is ImportStatus.NEEDS_ANSWERS
    assert any(c.name == "no_future_dates" and not c.passed for c in result.checks)


def test_quantity_times_price_must_match_the_amount():
    data = GENERIC.replace(b"2024-01-05,Latte,2,4.50,9.00", b"2024-01-05,Latte,2,4.50,7.00")
    result = import_sales(data, SalesOptions(**ANSWERED))
    check = next(c for c in result.checks if c.name == "quantity_x_price")
    assert check.rows == (2,)


def test_european_decimals_are_refused_with_a_message():
    data = GENERIC.replace(b"18.00,Ann", b"\"1.018,00\",Ann")
    result = import_sales(data, SalesOptions(**ANSWERED))
    assert result.status is ImportStatus.REFUSED
    assert any(p.code == "european_decimals" for p in result.problems)


def test_many_unreadable_rows_make_the_file_hard_to_read():
    bad = b"\n".join([GENERIC.splitlines()[0]] + [b"soon,Latte,1,4.50,4.50,Jane Doe,"] * 30) + b"\n"
    result = import_sales(bad, SalesOptions(**ANSWERED))
    assert "many_unreadable_rows" in result.hard_to_read


def test_too_many_columns_is_refused():
    wide = (",".join(f"c{i}" for i in range(61)) + "\n" + ",".join("1" for _ in range(61)) + "\n").encode()
    result = import_sales(wide, SalesOptions(today=TODAY))
    assert result.status is ImportStatus.REFUSED


def test_same_input_same_result():
    a = import_sales(GENERIC, SalesOptions(**ANSWERED))
    b = import_sales(GENERIC, SalesOptions(**ANSWERED))
    assert a == b


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): a positive refund is asked about

POSITIVE_REFUND = (b"Sold On,Product,Units,Total,Buyer,Kind\n2025-06-01,Coffee beans,2,36.00,Dee Shah,Sale\n"
                   b"2025-06-03,Coffee beans,1,18.00,Eli Ford,Sale\n2025-06-09,Coffee beans,1,18.00,Dee Shah,Refund\n")
REFUND_COLUMNS = {0: Field.SALE_DATE, 1: Field.ITEM, 2: Field.QUANTITY, 3: Field.AMOUNT, 4: Field.CUSTOMER_NAME, 5: Field.STATUS}


def refund_options(**extra):
    return SalesOptions(kind=SalesKind.DETAIL, header_row=1, columns=REFUND_COLUMNS, today=TODAY, **extra)


def test_a_refund_written_as_a_positive_amount_is_asked_about_never_added_to_sales():
    """Found by the accuracy benchmark (S-H1): the refund was added, net sales 72.00 instead of 36.00 + 18.00 - 18.00."""
    asked = import_sales(POSITIVE_REFUND, refund_options())
    assert asked.status is ImportStatus.NEEDS_ANSWERS
    assert any(q.question_id == "positive_refunds" and q.blocking for q in asked.questions)
    assert sum((l.amount for l in asked.lines), Decimal(0)) == Decimal("54.00")  # the refund row is held back until answered


def test_answered_take_off_a_positive_refund_reduces_sales_and_leave_out_lists_it():
    taken = import_sales(POSITIVE_REFUND, refund_options(positive_refunds_reduce=True))
    assert taken.status is ImportStatus.READY
    refund = next(l for l in taken.lines if l.source_row == 4)
    assert refund.refund is True and refund.amount == Decimal("-18.00")
    assert sum((l.amount for l in taken.lines), Decimal(0)) == Decimal("36.00")
    left = import_sales(POSITIVE_REFUND, refund_options(positive_refunds_reduce=False))
    assert all(l.source_row != 4 for l in left.lines)
    assert any(p.code == "positive_refunds_left_out" and p.rows == (4,) for p in left.problems)
    assert left.counts.rows_left_out == 1


FAILED_PAYMENT = (b"Date,Amount,Customer,Status\n"
                  b"2025-06-01,250.00,Ana,Paid\n"
                  b"2025-06-02,40.00,Cy,Failed\n"
                  b"2025-06-03,30.00,Dee,Declined\n")


def test_failed_and_declined_payment_rows_are_excluded_and_disclosed():
    columns = {0: Field.SALE_DATE, 1: Field.AMOUNT, 2: Field.CUSTOMER_NAME, 3: Field.STATUS}
    result = import_sales(FAILED_PAYMENT, SalesOptions(kind=SalesKind.DETAIL, header_row=1, columns=columns,
                                                        today=TODAY, placeholders=frozenset()))
    assert result.status is ImportStatus.READY
    assert [line.source_row for line in result.lines] == [2]
    assert result.counts.net_sales == Decimal("250.00")
    assert result.counts.rows_left_out == 2
    assert any(p.code == "failed_payment" and p.rows == (3, 4) for p in result.problems)

"""Adversarial review of the refund-basis inference (Codex, 2026-10-14; reviewed by Claude): the sales reader may decide
"the amount is before/after refunds" ONLY when every refunded row proves one and the same arithmetic from gross, discount,
refund and net. Anything weaker must stay a visible question. Synthetic rows; no owner file content."""
from datetime import date
from decimal import Decimal

import pytest

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.reader import import_sales

HEAD = "order_id,order_date,gross_sales,discount_amount,refund_amount,net_sales,order_status\n"
TODAY = date(2026, 10, 11)


F = Field
COLUMNS = {0: F.ORDER_ID, 1: F.SALE_DATE, 2: F.ITEM, 3: F.QUANTITY, 4: F.GROSS_AMOUNT, 5: F.DISCOUNT, 6: F.REFUND_AMOUNT,
           7: F.AMOUNT, 8: F.STATUS}   # the matching the owner (or the heading layout) gives; the inference is independent of it


def read(rows: str, **extra):
    return import_sales((HEAD + rows).encode(), SalesOptions(kind=SalesKind.DETAIL, header_row=1, columns=COLUMNS, today=TODAY,
                                                             placeholders=frozenset(), **extra))


def asks_basis(result) -> bool:
    return any(q.question_id == "refund_amounts" for q in result.questions)


def net(result) -> Decimal:
    return result.counts.net_sales


BEFORE = "A1,2025-03-01,Cap,1,100.00,10.00,30.00,90.00,paid\n"      # 100 - 10 = 90 = net: the net is BEFORE the 30 refund
AFTER = "A2,2025-03-02,Cap,1,100.00,10.00,30.00,60.00,paid\n"       # 100 - 10 - 30 = 60 = net: the net is AFTER the refund
PLAIN = "A3,2025-03-03,Cap,1,50.00,0.00,0.00,50.00,paid\n"


def test_every_refunded_row_proving_before_is_read_as_before_and_said_so():
    result = read(BEFORE + PLAIN)
    assert result.status is ImportStatus.READY and net(result) == Decimal("110.00")      # 90 - 30 + 50
    assert any(c.name == "refund_basis" and c.passed and "before" in c.detail for c in result.checks)


def test_every_refunded_row_proving_after_is_read_as_after():
    result = read(AFTER + PLAIN)
    assert result.status is ImportStatus.READY and net(result) == Decimal("110.00")      # 60 + 30 - 30 + 50 = 110
    assert any(c.name == "refund_basis" and "after" in c.detail for c in result.checks)


def test_mixed_bases_are_asked_not_guessed():
    result = read(BEFORE + AFTER)
    assert asks_basis(result) and result.status is not ImportStatus.READY


def test_arithmetic_that_proves_neither_is_asked():
    assert asks_basis(read("A4,2025-03-04,Cap,1,100.00,10.00,30.00,77.00,paid\n"))


@pytest.mark.parametrize("row", [
    "A5,2025-03-05,Cap,1,,10.00,30.00,90.00,paid\n",              # gross blank
    "A6,2025-03-06,Cap,1,100.00,,30.00,90.00,paid\n",             # discount blank
    "A7,2025-03-07,Cap,1,100.00,n/a,30.00,90.00,paid\n",          # discount unreadable
    "A8,2025-03-08,Cap,1,100.00,10.00,30.00,,paid\n",             # net blank
])
def test_a_missing_or_unreadable_cell_on_a_refunded_row_is_never_treated_as_zero(row):
    assert asks_basis(read(BEFORE + row))


def test_a_refund_of_one_cent_cannot_tell_before_from_after_so_it_is_asked():
    assert asks_basis(read("A9,2025-03-09,Cap,1,100.00,0.00,0.01,100.00,paid\n"))


def test_one_cent_of_rounding_in_the_stated_net_is_tolerated():
    result = read("B1,2025-03-01,Cap,1,100.00,10.00,30.00,90.01,paid\n")
    assert result.status is ImportStatus.READY and any(c.name == "refund_basis" for c in result.checks)


def test_only_zero_refunds_give_no_evidence_and_no_question():
    result = read(PLAIN)
    assert not asks_basis(result) and not any(c.name == "refund_basis" for c in result.checks)


def test_refunds_written_as_negative_numbers_prove_the_same_thing():
    result = read("C1,2025-03-01,Cap,1,100.00,10.00,-30.00,90.00,paid\n")
    assert net(result) == Decimal("60.00")


def test_a_total_row_does_not_change_the_inference_or_the_totals():
    result = read(BEFORE + PLAIN + "Total,,,,150.00,10.00,30.00,140.00,\n")
    assert result.status is ImportStatus.READY and net(result) == Decimal("110.00")


def test_an_explicit_owner_answer_wins_over_the_inference():
    result = read(BEFORE, refund_amounts="after")
    assert net(result) == Decimal("120.00") - Decimal("30.00") == Decimal("90.00") or net(result) == Decimal("90.00")
    assert not any(c.name == "refund_basis" for c in result.checks)       # nothing was inferred, the owner chose


def test_failed_payments_never_add_to_net_sales_whatever_they_prove():
    result = read(BEFORE + "D1,2025-03-04,Cap,1,100.00,10.00,30.00,90.00,failed\n")
    assert net(result) == Decimal("60.00")


def test_two_columns_claiming_the_same_role_are_not_read_as_a_layout():
    data = ("order_id,order_date,net_sales,amount\nA1,2025-03-01,10.00,10.00\n").encode()
    result = import_sales(data, SalesOptions(today=TODAY))
    assert "layout_not_recognised" in result.hard_to_read

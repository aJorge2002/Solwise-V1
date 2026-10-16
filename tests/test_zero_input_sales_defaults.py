"""Zero-input Task 5: the sales questions a file cannot answer get a recorded default."""
import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.defaults import apply_defaults
from gambit.sales_import.reader import import_sales

TODAY = date(2026, 10, 15)
LIVE = Path(__file__).parent / "fixtures" / "zero_input" / "live_test_sales.csv"


def run(data, **kw):
    opts = SalesOptions(today=TODAY, **kw)
    return apply_defaults(data, opts, import_sales(data, opts))


def test_kind_is_detail_when_there_is_an_order_number():
    data = b"Order Date,Order ID,Product,Amount\r\n2026-01-01,A1,Tote,10\r\n2026-01-01,A2,Tote,12\r\n2026-01-02,A3,Mug,8\r\n"
    opts, assumed = run(data)
    assert opts.kind in (None, SalesKind.DETAIL)
    assert all(a.id != "kind" or a.value == "detail" for a in assumed)


def test_a_date_order_only_one_way_works_is_used_without_doubt():
    data = b"Date,Product,Amount\r\n13/01/2026,Tote,10\r\n14/01/2026,Mug,12\r\n02/03/2026,Tote,8\r\n"  # 02/03 is ambiguous, so the reader asks
    opts, assumed = run(data)
    order = [a for a in assumed if a.id == "date_order"]
    assert opts.date_order == "DMY" and order and not order[0].confirm


def test_a_date_order_both_ways_and_no_tie_break_is_a_doubt():
    data = b"Date,Product,Amount\r\n01/02/2026,Tote,10\r\n02/01/2026,Mug,12\r\n"
    opts, assumed = run(data)
    order = [a for a in assumed if a.id == "date_order"]
    assert opts.date_order == "MDY" and order and order[0].confirm


def test_nothing_is_defaulted_when_nothing_is_asked():
    data = b"Order Date,Order ID,Product,Net Sales ($)\r\n2026-01-01,A1,Tote,10\r\n2026-01-02,A2,Mug,12\r\n2026-01-03,A3,Mug,8\r\n"
    opts, assumed = run(data)
    assert assumed == ()


def test_the_material_money_questions_stay_open():
    data = b"Date,Product,Amount\r\n2026-01-01,Tote,10\r\n2026-01-02,Mug,-12\r\n2026-01-03,Mug,8\r\n"
    opts, assumed = run(data)
    assert "negatives" not in {a.id for a in assumed}
    assert "negatives" in {q.question_id for q in import_sales(data, opts).questions}


def test_the_months_with_no_gaps_rule_picks_the_order_when_both_read():
    # 05/06 is 6 May (MDY) or 5 June (DMY). With April, May 20 and July in the file, only June leaves no empty month.
    data = b"Date,Product,Amount\r\n2026-04-01,Tote,10\r\n05/06/2026,Mug,12\r\n2026-07-01,Tote,8\r\n2026-05-20,Tote,8\r\n"
    opts, assumed = run(data)
    order = [a for a in assumed if a.id == "date_order"][0]
    assert opts.date_order == "DMY" and not order.confirm
    assert "no gaps" in order.evidence


def test_the_owner_file_becomes_ready_with_recorded_defaults():
    data = LIVE.read_bytes()
    opts, assumed = run(data)
    by_id = {a.id: a for a in assumed}
    assert opts.date_order == "MDY" and by_id["date_order"].confirm is False
    assert opts.exact_copies == "once"
    assert by_id["exact_copies"].value == "once"
    result = import_sales(data, opts)
    assert result.questions == () and result.hard_to_read == ()
    assert result.status is ImportStatus.READY and [c.name for c in result.checks if not c.passed] == []   # no failed arithmetic check
    # Independent route: the csv module, each distinct row once, net_sales_usd summed.
    seen, expected = set(), Decimal(0)
    for row in csv.reader(io.StringIO(LIVE.read_text(encoding="utf-8-sig"), newline="")):
        if tuple(row) in seen:
            continue
        seen.add(tuple(row))
        expected += Decimal(row[11]) if row[11] != "net_sales_usd" else 0
    assert expected < sum(Decimal(r[11]) for r in csv.reader(io.StringIO(LIVE.read_text(encoding="utf-8-sig"))) if r[11] != "net_sales_usd")
    assert result.counts.net_sales == expected
    assert by_id["date_order"].evidence.startswith("this order keeps 1 unclear date inside")


def test_the_owner_file_is_ready_after_defaults():
    data = LIVE.read_bytes()
    opts, _ = run(data)
    assert import_sales(data, opts).status is ImportStatus.READY




def test_us_style_dates_with_no_other_evidence_are_a_doubt():
    data = b"Date,Product,Amount\r\n01/02/2026,Tote,10\r\n02/01/2026,Mug,12\r\n03/01/2026,Tote,8\r\n"
    opts, assumed = run(data)
    order = [a for a in assumed if a.id == "date_order"][0]
    assert opts.date_order == "MDY" and order.confirm


def test_one_unclear_date_among_october_dates_is_read_day_first():
    data = (b"Date,Product,Amount\r\n2026-10-01,Tote,10\r\n2026-10-05,Mug,12\r\n2026-10-12,Tote,8\r\n"
            b"09/10/2026,Tote,9\r\n")
    opts, assumed = run(data)
    order = [a for a in assumed if a.id == "date_order"][0]
    assert opts.date_order == "DMY" and not order.confirm and "inside the file's other dates" in order.evidence


def kind_assumption(heading, columns):
    data = (heading + "\nA1,Tote,10\nA2,Mug,12\nA3,Tote,8\n").encode()
    opts = SalesOptions(header_row=1, columns=columns, today=TODAY, placeholders=frozenset())
    result = import_sales(data, opts)
    assert "kind" in {q.question_id for q in result.questions}
    _, assumed = apply_defaults(data, opts, result)
    return [a for a in assumed if a.id == "kind"][0]


def test_kind_with_no_order_number_or_period_is_a_doubt():
    kind = kind_assumption("Product,Name,Amount", {0: Field.ITEM, 1: Field.CUSTOMER_NAME, 2: Field.AMOUNT})
    assert kind.value == "detail" and kind.confirm
    assert kind.evidence == "no order numbers or period column, so each row is read as one sale"


def test_kind_with_an_order_number_is_not_a_doubt():
    kind = kind_assumption("Order,Product,Amount", {0: Field.ORDER_ID, 1: Field.ITEM, 2: Field.AMOUNT})
    assert kind.value == "detail" and not kind.confirm and kind.evidence == "it has order numbers"


REFUND_HEAD = "order_id,order_date,gross_sales,discount_amount,refund_amount,net_sales,order_status\n"
REFUND_COLUMNS = {0: Field.ORDER_ID, 1: Field.SALE_DATE, 2: Field.GROSS_AMOUNT, 3: Field.DISCOUNT, 4: Field.REFUND_AMOUNT,
                  5: Field.AMOUNT, 6: Field.STATUS}
PARTIAL = b"Sold,Order,Total,Refund\n2026-01-01,A1,100.00,30.00\n2026-01-02,A2,50.00,0.00\n2026-01-03,A3,70.00,\n"
POSITIVE = (b"Sold On,Product,Units,Total,Buyer,Kind\n2026-06-01,Coffee,2,36.00,Dee,Sale\n"
            b"2026-06-03,Coffee,1,18.00,Eli,Sale\n2026-06-09,Coffee,1,18.00,Dee,Refund\n")


@pytest.mark.parametrize("data, columns, question", [
    ((REFUND_HEAD + "A1,2026-03-01,100.00,10.00,30.00,90.00,paid\nA2,2026-03-02,100.00,10.00,30.00,60.00,paid\n").encode(),
     REFUND_COLUMNS, "refund_amounts"),
    (PARTIAL, {0: Field.SALE_DATE, 1: Field.ORDER_ID, 2: Field.AMOUNT, 3: Field.REFUND_AMOUNT}, "blank_refunds"),
    (POSITIVE, {0: Field.SALE_DATE, 1: Field.ITEM, 2: Field.QUANTITY, 3: Field.AMOUNT, 4: Field.CUSTOMER_NAME, 5: Field.STATUS},
     "positive_refunds"),
])
def test_refund_questions_are_never_defaulted(data, columns, question):
    opts0 = SalesOptions(kind=SalesKind.DETAIL, header_row=1, columns=columns, today=TODAY, placeholders=frozenset(),
                         **({"refund_amounts": "before"} if question == "blank_refunds" else {}))
    first = import_sales(data, opts0)
    assert question in {q.question_id for q in first.questions}
    opts, assumed = apply_defaults(data, opts0, first)
    assert question not in {a.id for a in assumed}
    assert (opts.refund_amounts, opts.blank_refunds_are_none, opts.positive_refunds_reduce) == (
        opts0.refund_amounts, None, None)
    assert question in {q.question_id for q in import_sales(data, opts).questions}

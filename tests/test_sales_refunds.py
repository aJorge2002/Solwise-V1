"""Refund slice (2026-10-14, intake survey): every sale and every refund counts exactly once.

The intake survey (docs/accuracy/intake-survey.md) matched the refund-amount columns of reconstructed Shopify,
WooCommerce and Stripe exports and got 86.00, 77.76 and 330.00 instead of 112.60, 104.36 and 370.00: a refunded order
was turned into a negative row (status "refunded") and its refund amount was never read (the refund field was a yes/no
marker only). The rows below are the survey's own synthetic rows, not genuine vendor exports."""
from datetime import date
from decimal import Decimal

import pytest

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.reader import import_sales

TODAY = date(2026, 10, 11)
F = Field

SHOPIFY = b"""Name,Email,Financial Status,Paid at,Fulfillment Status,Fulfilled at,Accepts Marketing,Currency,Subtotal,Shipping,Taxes,Total,Discount Code,Discount Amount,Shipping Method,Created at,Lineitem quantity,Lineitem name,Lineitem price,Lineitem sku,Billing Name,Refunded Amount,Id
#1001,ana@example.com,paid,2025-03-01 10:15:22 -0800,fulfilled,2025-03-02 09:00:00 -0800,yes,USD,40.00,5.00,3.20,48.20,,0.00,Standard,2025-03-01 10:15:20 -0800,2,Mug,20.00,MUG-1,Ana Diaz,0.00,5001
#1002,ben@example.com,paid,2025-03-02 12:01:00 -0800,fulfilled,2025-03-03 09:00:00 -0800,no,USD,55.00,5.00,4.40,64.40,SPRING10,5.50,Standard,2025-03-02 12:00:58 -0800,1,Tote,25.00,TOTE-1,Ben Ode,0.00,5002
#1002,ben@example.com,,,,,,,,,,,,,,2025-03-02 12:00:58 -0800,1,Print,30.00,PRINT-1,,,5002
#1003,ana@example.com,refunded,2025-03-05 08:30:00 -0800,unfulfilled,,yes,USD,20.00,5.00,1.60,26.60,,0.00,Standard,2025-03-05 08:29:50 -0800,1,Mug,20.00,MUG-1,Ana Diaz,26.60,5003
"""
SHOPIFY_COLUMNS = {0: F.ORDER_ID, 2: F.STATUS, 3: F.SALE_DATE, 11: F.AMOUNT, 17: F.ITEM, 20: F.CUSTOMER_NAME,
                   21: F.REFUND_AMOUNT}

WOO = b"""Order Number,Order Status,Order Date,First Name (Billing),Last Name (Billing),Email (Billing),Payment Method Title,Cart Discount Amount,Order Subtotal Amount,Order Shipping Amount,Order Total Tax Amount,Order Total Amount,Order Refund Amount
1201,completed,2025-03-01 10:00,Ana,Diaz,ana@example.com,Credit Card,0.00,35.00,5.00,2.80,42.80,0.00
1202,completed,2025-03-02 11:30,Ben,Ode,ben@example.com,PayPal,3.00,60.00,0.00,4.56,61.56,0.00
1203,refunded,2025-03-03 09:15,Ana,Diaz,ana@example.com,Credit Card,0.00,20.00,5.00,1.60,26.60,26.60
"""
WOO_COLUMNS = {0: F.ORDER_ID, 1: F.STATUS, 2: F.SALE_DATE, 11: F.AMOUNT, 12: F.REFUND_AMOUNT}

STRIPE = b"""id,Description,Created (UTC),Amount,Amount Refunded,Currency,Captured,Fee,Mode,Status,Customer ID,Customer Email
ch_3A,Invoice 0001,2025-03-01 14:22:10,250.00,0.00,usd,true,7.55,Live,Paid,cus_A,ana@example.com
ch_3B,Invoice 0002,2025-03-04 09:10:00,120.00,0.00,usd,true,3.78,Live,Paid,cus_B,ben@example.com
ch_3C,Invoice 0003,2025-03-08 16:45:31,80.00,80.00,usd,true,2.62,Live,Refunded,cus_A,ana@example.com
ch_3D,Subscription,2025-03-09 11:00:00,40.00,0.00,usd,false,0.00,Live,Failed,cus_C,cy@example.com
"""
STRIPE_COLUMNS = {0: F.ORDER_ID, 2: F.SALE_DATE, 3: F.AMOUNT, 4: F.REFUND_AMOUNT, 9: F.STATUS}


def read(data, columns, **extra):
    return import_sales(data, SalesOptions(kind=SalesKind.DETAIL, header_row=1, columns=columns, today=TODAY,
                                           placeholders=frozenset(), **extra))


def total(result, refund=None):
    return sum((l.amount for l in result.lines if refund is None or l.refund is refund), Decimal(0))


# ---------------------------------------------------------------- the survey's three exports, keyed by hand


@pytest.mark.parametrize("data, columns, net, gross, refunded, refund_row", [
    (SHOPIFY, SHOPIFY_COLUMNS, "112.60", "139.20", "-26.60", 5),   # 48.20 + 64.40 + 26.60 - 26.60; row 4 has no amount
    (WOO, WOO_COLUMNS, "104.36", "130.96", "-26.60", 4),           # 42.80 + 61.56 + 26.60 - 26.60
    (STRIPE, STRIPE_COLUMNS, "370.00", "450.00", "-80.00", 4),     # 250 + 120 + 80 - 80; the failed 40.00 is left out
], ids=["shopify", "woocommerce", "stripe"])
def test_a_refund_amount_column_takes_each_refund_off_once(data, columns, net, gross, refunded, refund_row):
    result = read(data, columns, refund_amounts="before")
    assert result.status is ImportStatus.READY, (result.questions, result.checks, result.hard_to_read)
    assert result.counts.net_sales == Decimal(net)
    assert total(result, refund=False) == Decimal(gross)
    assert total(result, refund=True) == Decimal(refunded)
    # provenance: the refunded order is one sale line and one refund line, both pointing at its own row of the file
    from_row = [l for l in result.lines if l.source_row == refund_row]
    assert sorted((l.refund, l.amount) for l in from_row) == [(False, -Decimal(refunded)), (True, Decimal(refunded))]


def test_a_refunded_status_never_turns_the_sale_itself_into_a_refund_when_the_refund_amount_is_read():
    """The double count: status "refunded" made row 5 a -26.60 refund, and the refund was then taken off again."""
    result = read(SHOPIFY, SHOPIFY_COLUMNS, refund_amounts="before", positive_refunds_reduce=True)
    assert result.counts.net_sales == Decimal("112.60")
    assert not any(q.question_id == "positive_refunds" for q in result.questions)


def test_whether_amounts_are_before_or_after_refunds_is_asked_and_blocks_until_answered():
    result = read(WOO, WOO_COLUMNS)
    assert result.status is ImportStatus.NEEDS_ANSWERS
    asked = next(q for q in result.questions if q.question_id == "refund_amounts")
    assert asked.blocking and {v for v, _ in asked.options} == {"before", "after"}
    assert all(l.source_row != 4 for l in result.lines)   # the refunded order is held back, never half counted


def test_no_refund_question_when_every_refund_amount_is_zero():
    no_refunds = WOO.replace(b"refunded,2025-03-03", b"completed,2025-03-03").replace(b",26.60,26.60", b",26.60,0.00")
    result = read(no_refunds, WOO_COLUMNS)
    assert result.status is ImportStatus.READY
    assert result.counts.net_sales == Decimal("130.96") and not any(l.refund for l in result.lines)



def test_a_refunded_sale_is_one_row_read_and_raises_no_cross_check_concern():
    from gambit.review.crosscheck import sales_crosscheck
    result = read(SHOPIFY, SHOPIFY_COLUMNS, refund_amounts="before")
    assert len(result.lines) == 4 and result.counts.rows_read == 3   # rows 2, 3 and 5 (twice: sale and refund)
    assert sales_crosscheck(result) == ()

# ---------------------------------------------------------------- partial refunds, and amounts already net of refunds

PARTIAL = b"Date,Order,Amount,Refunded\n2025-05-01,A1,100.00,30.00\n2025-05-02,A2,50.00,0.00\n"
PARTIAL_COLUMNS = {0: F.SALE_DATE, 1: F.ORDER_ID, 2: F.AMOUNT, 3: F.REFUND_AMOUNT}


def test_a_partial_refund_from_an_amount_before_refunds():
    result = read(PARTIAL, PARTIAL_COLUMNS, refund_amounts="before")
    assert result.counts.net_sales == Decimal("120.00")
    assert total(result, refund=False) == Decimal("150.00") and total(result, refund=True) == Decimal("-30.00")


def test_an_amount_already_after_refunds_is_not_reduced_again():
    """The amount 100.00 already has the 30.00 refund taken off: the sale was 130.00, net 100.00."""
    result = read(PARTIAL, PARTIAL_COLUMNS, refund_amounts="after")
    assert result.counts.net_sales == Decimal("150.00")
    assert total(result, refund=False) == Decimal("180.00") and total(result, refund=True) == Decimal("-30.00")
    assert sorted(l.amount for l in result.lines if l.source_row == 2) == [Decimal("-30.00"), Decimal("130.00")]


def test_a_refund_written_as_a_negative_number_means_the_same_money_given_back():
    negative = PARTIAL.replace(b",30.00\n", b",-30.00\n")
    assert read(negative, PARTIAL_COLUMNS, refund_amounts="before").counts.net_sales == Decimal("120.00")


def test_refund_amounts_with_both_signs_are_unclear_and_block():
    mixed = PARTIAL.replace(b",0.00\n", b",-5.00\n")
    result = read(mixed, PARTIAL_COLUMNS, refund_amounts="before")
    assert result.status is not ImportStatus.READY
    check = next(c for c in result.checks if c.name == "refund_signs")
    assert not check.passed and check.rows == (2, 3)


def test_a_refund_larger_than_the_sale_it_belongs_to_blocks():
    too_big = PARTIAL.replace(b"100.00,30.00", b"100.00,130.00")
    result = read(too_big, PARTIAL_COLUMNS, refund_amounts="before")
    assert result.status is not ImportStatus.READY
    check = next(c for c in result.checks if c.name == "refund_within_sale")
    assert not check.passed and check.rows == (2,)


@pytest.mark.parametrize(("amount", "basis", "net"), [("18.00", "before", "13.00"),
                                                         ("13.00", "after", "13.00")])
def test_gross_discount_refund_and_net_columns_prove_the_refund_basis(amount, basis, net):
    data = (b"Date,Item,Qty,Unit Price,Gross Sales,Discount,Refund Amount,Net Sales\n"
            + f"2026-01-02,Cap,2,10.00,20.00,2.00,5.00,{amount}\n".encode())
    columns = {0: F.SALE_DATE, 1: F.ITEM, 2: F.QUANTITY, 3: F.UNIT_PRICE, 4: F.GROSS_AMOUNT,
               5: F.DISCOUNT, 6: F.REFUND_AMOUNT, 7: F.AMOUNT}
    result = read(data, columns)
    assert result.status is ImportStatus.READY
    assert result.counts.net_sales == Decimal(net)
    assert not any(q.question_id == "refund_amounts" for q in result.questions)
    assert any(c.name == "refund_basis" and basis in c.detail for c in result.checks)


def test_inconsistent_gross_discount_refund_and_net_columns_still_ask_instead_of_guessing():
    data = (b"Date,Item,Gross Sales,Discount,Refund Amount,Net Sales\n"
            b"2026-01-02,Cap,20.00,2.00,5.00,12.00\n")
    columns = {0: F.SALE_DATE, 1: F.ITEM, 2: F.GROSS_AMOUNT, 3: F.DISCOUNT,
               4: F.REFUND_AMOUNT, 5: F.AMOUNT}
    result = read(data, columns)
    assert any(q.question_id == "refund_amounts" for q in result.questions)
    assert not any(c.name == "refund_basis" for c in result.checks)


def test_every_refunded_row_must_prove_the_same_basis_before_it_is_inferred():
    data = (b"Date,Item,Gross Sales,Discount,Refund Amount,Net Sales\n"
            b"2026-01-02,Cap,10.00,0.00,2.00,8.00\n"
            b"2026-01-03,Hat,,0.00,2.00,10.00\n")
    columns = {0: F.SALE_DATE, 1: F.ITEM, 2: F.GROSS_AMOUNT, 3: F.DISCOUNT,
               4: F.REFUND_AMOUNT, 5: F.AMOUNT}
    result = read(data, columns)
    assert any(q.question_id == "refund_amounts" for q in result.questions)
    assert not any(c.name == "refund_basis" for c in result.checks)


def test_a_negative_amount_after_refunds_blocks_because_the_refund_exceeds_the_reconstructed_sale():
    negative_net = PARTIAL.replace(b"100.00,30.00", b"-10.00,30.00")
    result = read(negative_net, PARTIAL_COLUMNS, refund_amounts="after", negatives_are_refunds=False)
    assert result.status is not ImportStatus.READY
    check = next(c for c in result.checks if c.name == "refund_within_sale")
    assert not check.passed and check.rows == (2,)


def test_a_blank_refund_beside_an_amount_is_asked_never_read_as_zero():
    blank = PARTIAL.replace(b"50.00,0.00", b"50.00,")
    asked = read(blank, PARTIAL_COLUMNS, refund_amounts="before")
    assert any(q.question_id == "blank_refunds" and q.blocking for q in asked.questions)
    assert all(l.source_row != 3 for l in asked.lines)
    none = read(blank, PARTIAL_COLUMNS, refund_amounts="before", blank_refunds_are_none=True)
    assert none.status is ImportStatus.READY and none.counts.net_sales == Decimal("120.00")
    left = read(blank, PARTIAL_COLUMNS, refund_amounts="before", blank_refunds_are_none=False)
    assert left.counts.net_sales == Decimal("70.00")
    assert any(p.code == "blank_refund_left_out" and p.rows == (3,) for p in left.problems)


def test_a_refunded_status_with_no_refund_amount_is_a_contradiction_and_blocks():
    odd = WOO.replace(b",26.60,26.60", b",26.60,0.00")
    result = read(odd, WOO_COLUMNS, refund_amounts="before")
    assert result.status is not ImportStatus.READY
    check = next(c for c in result.checks if c.name == "refund_status_has_amount")
    assert not check.passed and check.rows == (4,)
    # the status alone never turns the row into a refund once a refund amount column is matched
    assert [(l.refund, l.amount) for l in result.lines if l.source_row == 4] == [(False, Decimal("26.60"))]
    assert not any(q.question_id == "positive_refunds" for q in result.questions)


def test_a_failed_payment_with_a_refund_amount_counts_nothing():
    failed = STRIPE.replace(b"40.00,0.00,usd,false", b"40.00,40.00,usd,false")
    result = read(failed, STRIPE_COLUMNS, refund_amounts="before")
    assert result.counts.net_sales == Decimal("370.00")
    assert all(l.source_row != 5 for l in result.lines)
    assert any(p.code == "failed_payment" and p.rows == (5,) for p in result.problems)


# ---------------------------------------------------------------- one order on several rows

def test_the_same_refund_repeated_on_every_row_of_one_order_blocks():
    """Order A1 has two item rows that both carry the order's 30.00 refund: one refund or two? Unclear, so asked."""
    repeated = b"Date,Order,Amount,Refunded\n2025-05-01,A1,60.00,30.00\n2025-05-01,A1,40.00,30.00\n"
    result = read(repeated, PARTIAL_COLUMNS, refund_amounts="before")
    assert result.status is not ImportStatus.READY
    check = next(c for c in result.checks if c.name == "refund_once_per_order")
    assert not check.passed and check.rows == (2, 3)


def test_a_multi_line_order_with_the_refund_on_its_first_row_counts_it_once():
    lines = b"Date,Order,Amount,Refunded\n2025-05-01,A1,60.00,30.00\n2025-05-01,A1,40.00,0.00\n"
    result = read(lines, PARTIAL_COLUMNS, refund_amounts="before")
    assert result.status is ImportStatus.READY and result.counts.net_sales == Decimal("70.00")


# ---------------------------------------------------------------- a refund marker without an amount

MARKED = (b"Date,Order,Amount,Status\n2025-06-01,B1,36.00,paid\n2025-06-03,B2,18.00,paid\n"
          b"2025-06-09,B3,18.00,refunded\n")
MARKED_COLUMNS = {0: F.SALE_DATE, 1: F.ORDER_ID, 2: F.AMOUNT, 3: F.STATUS}


def test_a_refunded_sale_without_a_refund_amount_offers_sold_and_refunded():
    asked = read(MARKED, MARKED_COLUMNS)
    question = next(q for q in asked.questions if q.question_id == "positive_refunds")
    assert question.blocking and {v for v, _ in question.options} == {"yes", "sold_and_refunded", "no"}
    result = read(MARKED, MARKED_COLUMNS, refunded_sales=True)
    assert result.status is ImportStatus.READY
    assert result.counts.net_sales == Decimal("54.00")             # 36 + 18 + (18 - 18)
    assert sorted((l.refund, l.amount) for l in result.lines if l.source_row == 4) == [
        (False, Decimal("18.00")), (True, Decimal("-18.00"))]


@pytest.mark.parametrize("status", [b"partially_refunded", b"partially refunded"])
def test_a_partial_refund_status_without_a_refund_amount_blocks_instead_of_counting_a_full_sale(status):
    partial = MARKED.replace(b"refunded\n", status + b"\n")
    result = read(partial, MARKED_COLUMNS)
    assert result.status is not ImportStatus.READY
    check = next(c for c in result.checks if c.name == "partial_refund_needs_amount")
    assert not check.passed and check.rows == (4,)


def test_a_refund_amount_matched_as_the_yes_no_marker_is_never_silently_ignored():
    """The survey's own matching: "Refunded Amount" went to the marker, whose 26.60 meant nothing, so 139.20 was saved."""
    columns = {**SHOPIFY_COLUMNS, 21: F.REFUND}
    result = read(SHOPIFY, columns, positive_refunds_reduce=True)
    assert result.status is not ImportStatus.READY
    assert "refund_marker_has_amounts" in result.hard_to_read


# ---------------------------------------------------------------- through the real routes: match, answer, save, reopen

import re  # noqa: E402

from test_sales_web import alice, check_of, env, overview_id, post, text, upload  # noqa: E402,F401  (fixtures)
from test_sales_web import sales_store as sales_store_of  # noqa: E402


def test_shopify_refund_amount_through_the_routes_saves_and_reopens_at_the_hand_key(env, alice):
    url = check_of(upload(env, alice, SHOPIFY, name="orders_export.csv"))
    assert post(env, alice, url + "/answers", {"ans:kind": "detail"}).status_code == 302
    form = {"header_row": "1", **{f"col_{i}": f.value for i, f in SHOPIFY_COLUMNS.items()}}
    assert post(env, alice, url + "/columns", form).status_code == 302
    page = text(alice.get(url))
    assert "Refund amount" in page and "before refunds" in page
    assert post(env, alice, url + "/answers", {"ans:refund_amounts": "before"}).status_code == 302
    sales_id = overview_id(post(env, alice, url + "/analyse"))
    reopened = text(alice.get(f"/sales/{sales_id}"))
    assert "$112.60" in reopened and "$139.20" in reopened and "-$26.60" in reopened.replace("−", "-")
    words = " ".join(re.sub(r"<[^>]+>", " ", reopened).split())
    assert "3 rows read, 1 left out" in words               # row 5 is one sale and one refund: still one row of the file
    assert re.search(r"Net sales : \$112\.60 How calculated [^.]+ From rows 2, 3, 5 of your file", words)
    assert re.search(r"Refunds : -\$26\.60 How calculated [^.]+ From rows 5 of your file", words)
    assert sales_store_of(env).get_upload("id-alice@test.co", sales_id).rows_read == 3


def test_a_refunded_sale_answered_sold_and_refunded_through_the_routes(env, alice):
    # "Payment Status" gives the headings two sales words, so the file is read as sales (not as a profit and loss)
    url = check_of(upload(env, alice, MARKED.replace(b",Status", b",Payment Status"), name="sales.csv"))
    post(env, alice, url + "/answers", {"ans:kind": "detail"})
    form = {"header_row": "1", **{f"col_{i}": f.value for i, f in MARKED_COLUMNS.items()}}
    assert post(env, alice, url + "/columns", form).status_code == 302
    assert post(env, alice, url + "/answers", {"ans:positive_refunds": "sold_and_refunded"}).status_code == 302
    sales_id = overview_id(post(env, alice, url + "/analyse"))
    words = " ".join(re.sub(r"<[^>]+>", " ", text(alice.get(f"/sales/{sales_id}"))).split())
    assert re.search(r"Net sales : \$54\.00", words) and re.search(r"Refunds : -\$18\.00", words)

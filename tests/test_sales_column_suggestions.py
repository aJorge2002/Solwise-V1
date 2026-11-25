"""Step 3 (2026-10-14): deterministic, inspectable sales-column suggestions. Not vendor layouts: a heading is proposed for a
role only when it is the single heading in the file whose normalised text is on a short, fixed list for that role. Two
plausible headings (Subtotal and Total, Created at and Paid at), or none, leave the role unresolved and named. Nothing is
applied or saved until the owner presses "Use this matching"; no AI call, no credit. The fixtures are the intake survey's
reconstructed exports, not genuine vendor files."""
import re
from decimal import Decimal

import pytest
from test_sales_refunds import SHOPIFY, STRIPE, WOO, alice, check_of, env, overview_id, post, text, upload
from test_sales_web import ai_calls

from gambit.books_import.grid import read_grid
from gambit.sales_import import Field
from gambit.sales_import.suggest_columns import propose
from gambit.sales_import.reader import read_sales_grid

F = Field


def proposal(data: bytes, header_row: int = 1):
    return propose(read_sales_grid(data), header_row)


# ---------------------------------------------------------------- the unit: roles proposed, roles left unresolved


def test_stripe_proposes_four_roles_but_leaves_created_timestamp_to_the_owner():
    p = proposal(STRIPE)
    assert dict(p.columns) == {0: F.ORDER_ID, 3: F.AMOUNT, 4: F.REFUND_AMOUNT, 9: F.STATUS, 10: F.CUSTOMER_NAME}  # Customer ID (2026-10-15)
    assert [(u.role, u.candidates) for u in p.unresolved] == [(F.SALE_DATE, ("Created (UTC)",))]


def test_shopify_leaves_subtotal_or_total_and_created_or_paid_unresolved_and_names_the_candidates():
    p = proposal(SHOPIFY)
    assert F.AMOUNT not in p.columns.values() and F.SALE_DATE not in p.columns.values()
    by_role = {u.role: u.candidates for u in p.unresolved}
    assert by_role[F.AMOUNT] == ("Subtotal", "Total")
    assert by_role[F.SALE_DATE] == ("Paid at", "Created at")
    # what is unambiguous is still proposed
    assert dict(p.columns) == {2: F.STATUS, 21: F.REFUND_AMOUNT, 22: F.ORDER_ID}   # "Name" is not guessed to be an order id


def test_woocommerce_leaves_subtotal_or_total_unresolved_but_proposes_date_status_refund_and_order():
    p = proposal(WOO)
    assert dict(p.columns) == {0: F.ORDER_ID, 1: F.STATUS, 2: F.SALE_DATE, 12: F.REFUND_AMOUNT}
    assert [(u.role, u.candidates) for u in p.unresolved] == [(F.AMOUNT, ("Order Subtotal Amount", "Order Total Amount"))]


def test_a_renamed_heading_is_not_guessed():
    renamed = STRIPE.replace(b"Amount Refunded", b"Money Returned").replace(b",Amount,", b",Grand Sum,")
    p = proposal(renamed)
    assert F.REFUND_AMOUNT not in p.columns.values() and F.AMOUNT not in p.columns.values()
    by_role = {u.role: u.candidates for u in p.unresolved}
    assert by_role[F.AMOUNT] == () and by_role[F.REFUND_AMOUNT] == ()
    assert by_role[F.SALE_DATE] == ("Created (UTC)",)  # plausible timestamp, but the owner must decide if it is the sale date


def test_two_status_headings_stay_unresolved_rather_than_picking_one():
    two = b"Date,Total,Status,Payment Status\n2025-01-01,10.00,paid,ok\n"
    p = proposal(two)
    assert F.STATUS not in p.columns.values()
    assert next(u for u in p.unresolved if u.role is F.STATUS).candidates == ("Status", "Payment Status")


@pytest.mark.parametrize("heading", ["Created", "Created at", "Created Date", "Created (UTC)"])
def test_a_created_timestamp_alone_is_not_proposed_as_the_sale_date(heading):
    p = proposal(f"{heading},Total\n2025-01-01,10.00\n".encode())
    assert F.SALE_DATE not in p.columns.values()
    assert next(u for u in p.unresolved if u.role is F.SALE_DATE).candidates == (heading,)


def test_contact_columns_are_never_proposed():
    p = proposal(b"Date,Email,Total\n2025-01-01,a@b.co,10.00\n")
    assert dict(p.columns) == {0: F.SALE_DATE, 2: F.AMOUNT}


def test_a_heading_that_holds_email_addresses_is_dropped_even_if_its_name_looks_like_an_order_id():
    p = proposal(b"Id,Date,Total\na@b.co,2025-01-01,10.00\nc@d.co,2025-01-02,12.00\n")
    assert dict(p.columns) == {1: F.SALE_DATE, 2: F.AMOUNT}


def test_the_same_heading_repeated_is_two_candidates_not_one_match():
    p = proposal(b"Date,Total,Total\n2025-01-01,10.00,12.00\n")
    assert F.AMOUNT not in p.columns.values()
    assert next(u for u in p.unresolved if u.role is F.AMOUNT).candidates == ("Total", "Total")


def test_nothing_is_proposed_for_a_file_with_no_recognised_heading():
    p = proposal(b"A,B,C\n1,2,3\n")
    assert dict(p.columns) == {} and {u.role for u in p.unresolved} >= {F.AMOUNT, F.SALE_DATE}


# ---------------------------------------------------------------- the page: proposed, confirmed by the owner, then keyed


def hidden_choice(page: str, index: int) -> str:
    found = re.search(rf'<select id="col-{index}".*?</select>', page, re.S)
    if found is None:          # a contact column has no choice: it is dropped
        return ""
    select = found.group(0)
    selected = re.search(r'<option value="([^"]*)" selected', select)
    return selected.group(1) if selected else ""


@pytest.mark.parametrize("data, name", [(STRIPE, "stripe.csv"), (WOO, "woo.csv"), (SHOPIFY, "orders.csv")])
def test_the_check_page_shows_the_proposal_with_its_label_and_applies_nothing(env, alice, data, name):
    url = check_of(upload(env, alice, data, name=name))
    post(env, alice, url + "/answers", {"ans:kind": "detail"})
    page = text(alice.get(url))
    assert "Suggested from the headings" in page and "Nothing is used until you" in page
    assert "Suggested by AI" not in page
    assert "Preview checks using these unconfirmed suggestions" in page
    refund_index = 4 if data is STRIPE else 12 if data is WOO else 21
    assert hidden_choice(page, refund_index) == "refund_amount"
    assert post(env, alice, url + "/analyse").status_code == 400   # shown, not applied: the server has no columns yet
    assert ai_calls() == 0


def test_the_page_names_what_was_left_unresolved(env, alice):
    url = check_of(upload(env, alice, SHOPIFY, name="orders.csv"))
    post(env, alice, url + "/answers", {"ans:kind": "detail"})
    words = " ".join(re.sub(r"<[^>]+>", " ", text(alice.get(url))).split())
    left = words.split("Not guessed", 1)[1][:500]
    assert "Subtotal" in left and "Total" in left and "Paid at" in left and "Created at" in left


def test_the_analyse_button_stays_disabled_until_the_owner_confirms_the_matching(env, alice):
    url = check_of(upload(env, alice, STRIPE, name="stripe.csv"))
    post(env, alice, url + "/answers", {"ans:kind": "detail"})
    assert post(env, alice, url + "/analyse").status_code == 400          # the server agrees: not confirmed, not analysed


def test_stripe_reaches_its_hand_key_only_after_confirming_and_answering_the_refund_basis(env, alice):
    url = check_of(upload(env, alice, STRIPE, name="stripe.csv"))
    post(env, alice, url + "/answers", {"ans:kind": "detail"})
    page = text(alice.get(url))
    form = {"header_row": "1", **{f"col_{i}": hidden_choice(page, i) for i in range(12)}, "col_2": "sale_date"}
    assert post(env, alice, url + "/columns", form).status_code == 302
    assert post(env, alice, url + "/analyse").status_code == 400          # the refund basis is still open
    assert post(env, alice, url + "/answers", {"ans:refund_amounts": "before"}).status_code == 302
    sales_id = overview_id(post(env, alice, url + "/analyse"))
    words = " ".join(re.sub(r"<[^>]+>", " ", text(alice.get(f"/sales/{sales_id}"))).split())
    assert re.search(r"Net sales : \$370\.00", words)
    assert ai_calls() == 0


def test_woocommerce_needs_the_owner_to_choose_total_and_then_reaches_its_key(env, alice):
    url = check_of(upload(env, alice, WOO, name="woo.csv"))
    post(env, alice, url + "/answers", {"ans:kind": "detail"})
    page = text(alice.get(url))
    assert hidden_choice(page, 11) == "" and hidden_choice(page, 8) == ""    # subtotal or total: left to the owner
    form = {"header_row": "1", **{f"col_{i}": hidden_choice(page, i) for i in range(13)}, "col_11": "amount"}
    assert post(env, alice, url + "/columns", form).status_code == 302
    post(env, alice, url + "/answers", {"ans:refund_amounts": "before"})
    sales_id = overview_id(post(env, alice, url + "/analyse"))
    assert re.search(r"Net sales : \$104\.36", " ".join(re.sub(r"<[^>]+>", " ", text(alice.get(f"/sales/{sales_id}"))).split()))


def test_a_recognised_layout_or_an_owner_matching_is_never_replaced_by_a_suggestion(env, alice):
    url = check_of(upload(env, alice, STRIPE, name="stripe.csv"))
    post(env, alice, url + "/answers", {"ans:kind": "detail"})
    post(env, alice, url + "/columns", {"header_row": "1", "col_2": "sale_date", "col_3": "amount"})
    page = text(alice.get(url))
    assert "Suggested from the headings" not in page and hidden_choice(page, 4) == ""

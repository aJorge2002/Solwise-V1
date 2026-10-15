"""Step 14 (2026-10-14): a plain sales export is read and formatted without asking. Owner live test: a fictitious export with the
headings Date, Customer Name, Product, Quantity, Unit Price, Total Sales still asked for every column because "Total Sales" was
not a known amount heading. Now (1) a few more exact amount headings are known, and (2) when no heading names the amount but
exactly one numeric column equals quantity x unit price on EVERY row (at least three rows, no discount column), that column is
the amount and the check says why. Ambiguity, partial agreement or a discount column still leaves the owner to choose.
Synthetic fixtures patterned on the structure only."""
import re
from datetime import date
from decimal import Decimal

import pytest
from test_sales_web import alice, check_of, env, overview_id, post, text, upload  # noqa: F401  (fixtures)

from gambit.sales_import import Field, ImportStatus, SalesOptions
from gambit.sales_import.layouts import recognise
from gambit.sales_import.reader import import_sales, read_sales_grid

F = Field
TODAY = date(2026, 10, 14)
ROWS = [("2026-01-03", "Ana Diaz", "Premium Service", 1, "150.00"), ("2026-01-05", "Ben Ode", "Standard Service", 2, "75.00"),
        ("2026-01-08", "Cy Park", "Consultation", 1, "95.00"), ("2026-01-12", "Dee Shah", "Premium Service", 1, "150.00"),
        ("2026-02-02", "Eli Ford", "Standard Service", 3, "75.00")]


def build(amount_heading="Total Sales", extra_heading="", extra_value="", skew=None, rows=ROWS, drop_amount=False):
    head = f"Date,Customer Name,Product,Quantity,Unit Price,{amount_heading}" + (f",{extra_heading}" if extra_heading else "")
    lines = [head]
    for i, (d, c, p, q, price) in enumerate(rows):
        total = f"{Decimal(price) * q:.2f}"
        if skew is not None and i == skew:
            total = "1.00"
        lines.append(f"{d},{c},{p},{q},{price},{total}" + (f",{extra_value}" if extra_heading else ""))
    return ("\n".join(lines) + "\n").encode()


def read(data, **o):
    return import_sales(data, SalesOptions(today=TODAY, **o))


KEY = sum(Decimal(price) * q for *_, q, price in ROWS)       # 150 + 150 + 95 + 150 + 225 = 770.00


def test_the_owners_shape_is_recognised_and_read_without_any_question():
    result = read(build())
    assert result.status is ImportStatus.READY and not result.questions and not result.hard_to_read
    assert {f for f in result.columns.values()} == {F.SALE_DATE, F.CUSTOMER_NAME, F.ITEM, F.QUANTITY, F.UNIT_PRICE, F.AMOUNT}
    assert result.counts.net_sales == KEY == Decimal("770.00") and result.counts.rows_read == 5


@pytest.mark.parametrize("heading", ["Total Sales", "Sales Total", "Total Amount", "Sale Total", "Sales Amount", "total_sales"])
def test_more_ordinary_amount_headings_are_known(heading):
    assert recognise(read_sales_grid(build(amount_heading=heading))) is not None


def test_two_headings_that_both_name_the_amount_are_still_ambiguous():
    # 2026-10-15: still not guessed; the file is recognised and the owner is asked which of the two it is
    data = build(extra_heading="Amount", extra_value="9.99")
    match = recognise(read_sales_grid(data))
    assert match is not None and F.AMOUNT not in match.columns.values() and dict(match.ambiguous) == {F.AMOUNT: (5, 6)}
    assert "pick_amount" in {q.question_id for q in read(data).questions}


# ---------------------------------------------------------------- the amount proved by arithmetic


def test_an_unfamiliar_amount_heading_is_found_when_quantity_times_price_proves_it():
    grid = read_sales_grid(build(amount_heading="Booked ($)"))
    match = recognise(grid)
    assert match is not None and match.columns[5] is F.AMOUNT and match.layout_id == "generic_headings_proved"
    result = read(build(amount_heading="Booked ($)"))
    assert result.status is ImportStatus.READY and result.counts.net_sales == KEY
    assert any(c.name == "amount_proved" and c.passed and "quantity" in c.detail.lower() for c in result.checks)


@pytest.mark.parametrize("data, why", [
    (build(amount_heading="Booked ($)", skew=2), "one row disagrees"),
    (build(amount_heading="Booked ($)", rows=ROWS[:2]), "fewer than three rows"),
    (build(amount_heading="Booked ($)", extra_heading="Discount", extra_value="5.00"), "a discount column makes the amount ambiguous"),
    (build(amount_heading="Booked ($)", extra_heading="Other", extra_value="1.00"), "a second numeric column that is not the amount is fine, see below"),
], ids=["one_row_off", "two_rows", "discount_column", "second_numeric_column"])
def test_the_proof_needs_every_row_and_no_competing_column(data, why):
    match = recognise(read_sales_grid(data))
    if "see below" in why:     # an unrelated extra column must not stop the proof
        assert match is not None and match.columns[5] is F.AMOUNT
    else:
        assert match is None, why


def test_two_columns_that_both_equal_quantity_times_price_are_not_guessed():
    twin = build(amount_heading="Booked ($)").decode().replace("\n", ",Copy\n", 1)
    lines = twin.splitlines()
    out = [lines[0]] + [row + "," + row.split(",")[5] for row in lines[1:]]
    assert recognise(read_sales_grid(("\n".join(out) + "\n").encode())) is None


def test_a_blank_cell_in_the_candidate_column_means_no_proof():
    data = build(amount_heading="Booked ($)").decode().splitlines()
    data[2] = ",".join(data[2].split(",")[:5]) + ","
    assert recognise(read_sales_grid(("\n".join(data) + "\n").encode())) is None


# ---------------------------------------------------------------- through the real routes


def test_upload_goes_straight_to_a_ready_check_page_and_saves_at_the_hand_key(env, alice):
    url = check_of(upload(env, alice, build(), name="fictitious_sales_export.csv"))
    assert "Not guessed" not in text(alice.get(url))   # nothing is left for the owner to choose
    saved = post(env, alice, url + "/analyse")
    sales_id = overview_id(saved)
    words = " ".join(re.sub(r"<[^>]+>", " ", text(alice.get(f"/sales/{sales_id}"))).split())
    assert re.search(r"Net sales : \$770\.00", words)


def test_a_blank_quantity_or_price_on_any_row_means_no_proof():
    for index in (3, 4):
        lines = build(amount_heading="Booked ($)").decode().splitlines()
        cells = lines[2].split(",")
        cells[index] = ""
        lines[2] = ",".join(cells)
        assert recognise(read_sales_grid(("\n".join(lines) + "\n").encode())) is None


# ---------------------------------------------------------------- the suggestion table fills in every other plain heading too


def test_when_the_amount_cannot_be_proved_every_other_plain_heading_is_still_filled_in():
    from gambit.sales_import.suggest_columns import propose
    data = (b"Date,Customer Name,Product,Qty,Unit Price,Mystery\n2026-01-03,Ana,Mug,1,10.00,3.14\n2026-01-04,Ben,Tote,2,5.00,2.71\n"
            b"2026-01-05,Cy,Print,1,7.00,1.41\n")
    proposal = propose(read_sales_grid(data), 1)
    assert dict(proposal.columns) == {0: F.SALE_DATE, 1: F.CUSTOMER_NAME, 2: F.ITEM, 3: F.QUANTITY, 4: F.UNIT_PRICE}
    assert any(u.role is F.AMOUNT and u.candidates == () for u in proposal.unresolved)      # the amount stays the owner's choice

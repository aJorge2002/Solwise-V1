"""Zero-input Task 5b: a plain "refund" heading is the refund amount only when its cells read as money."""
import pytest

from gambit.sales_import import Field
from gambit.sales_import.layouts import recognise
from gambit.sales_import.reader import read_sales_grid


def _match(heading, cells):
    rows = [f"2026-04-0{i + 1},T{i},Tote,{10 + i}.00,{c}" for i, c in enumerate(cells)]
    data = (f"Date,Order Id,Product,Net Sales,{heading}\r\n" + "\r\n".join(rows) + "\r\n").encode()
    match = recognise(read_sales_grid(data))
    assert match is not None
    return match


@pytest.mark.parametrize("heading", ["refund", "Refunded", "refund_usd", "Refund ($)"])
def test_money_values_make_the_refund_amount(heading):
    assert _match(heading, ["0.00", "12.50", "0.00", "30.00"]).columns[4] is Field.REFUND_AMOUNT


@pytest.mark.parametrize("cells", [
    ["0", "1", "0", "1"], ["0.0", "1.0", "1.0", "0.0"],
    ["yes", "no", "yes", "no"], ["true", "false", "true", "false"], ["refunded", "", "refunded", ""],
    ["0.00", "12.50", "n/a text", "30.00"],
    ["12.50", "30.00"],                     # fewer than 3 filled cells
    ["12.50", "", "", "30.00", ""],         # only 2 filled
])
def test_flags_words_and_thin_columns_stay_unused(cells):
    assert 4 not in _match("refund", cells).columns


def test_blank_cells_are_skipped_but_three_money_cells_count():
    assert _match("refund", ["0.00", "", "12.50", "30.00"]).columns[4] is Field.REFUND_AMOUNT


# --- derived refund basis: no gross column, quantity x unit price stands in for it (2026-10-15) ---
from gambit.sales_import.reader import _proved_refund_basis


def _basis(rows, discount=True):
    cols = {Field.QUANTITY: 0, Field.UNIT_PRICE: 1, Field.REFUND_AMOUNT: 2, Field.AMOUNT: 3}
    if discount:
        cols[Field.DISCOUNT] = 4
    return _proved_refund_basis([tuple(r) for r in rows], cols)


AFTER = [("2", "10.00", "18.00", "0.00", "2.00"), ("1", "5.00", "5.00", "0.00", "0.00"),
         ("3", "4.00", "10.00", "0.00", "2.00"), ("1", "9.00", "0.00", "9.00", "0.00"), ("1", "6.00", "6.00", "0.00", "0.00")]
BEFORE = [("2", "10.00", "18.00", "18.00", "2.00"), ("3", "4.00", "10.00", "10.00", "2.00"), ("1", "5.00", "5.00", "5.00", "0.00")]


def test_net_after_refund_is_proved_after():
    assert _basis(AFTER[:1] + AFTER[2:5]) == ("after", 3)


def test_net_before_refund_is_proved_before():
    assert _basis(BEFORE) == ("before", 3)


def test_two_refunded_rows_are_not_enough():
    assert _basis(AFTER[:1] + AFTER[2:3])[0] is None


def test_mixed_rows_are_unproved():
    assert _basis(AFTER[:1] + BEFORE)[0] is None


def test_a_blank_discount_cell_is_no_proof():
    rows = [r[:4] + ("",) if i == 0 else r for i, r in enumerate(AFTER[:1] + AFTER[2:5])]
    assert _basis(rows)[0] is None


def test_no_discount_column_means_zero():
    assert _basis([("2", "10.00", "5.00", "15.00", ""), ("1", "5.00", "5.00", "0.00", ""),
                   ("3", "4.00", "12.00", "0.00", "")], discount=False)[0] == "after"

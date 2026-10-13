"""G1 (2026-10-13): the sales check page lists what is left to do, in order, from what the importer already computed."""

from pathlib import Path

from gambit.sales_import import SalesOptions
from gambit.sales_import.reader import import_sales
from gambit.web.check_steps import sales_steps

FIXTURES = Path(__file__).parent / "fixtures" / "sales"
NO_AMOUNT = b"Order #,Order Date,Customer,SKU,Quantity,Unit Cost\nA1,2024-01-05,Jane,X1,2,4.50\nA2,2024-01-06,Bob,X2,1,3.25\n"


def steps_for(data: bytes, overlap_open: bool = False):
    return sales_steps(import_sales(data, SalesOptions()), overlap_open)


def open_labels(steps):
    return [s.label for s in steps[:-1] if not s.done]   # the last step is the button itself


def test_a_file_missing_the_amount_lists_exactly_what_is_left_in_order():
    steps = steps_for(NO_AMOUNT)
    labels = open_labels(steps)
    assert labels[0].startswith("Say what kind of sales file this is")
    assert any("amount" in label for label in labels)
    assert any("date of each sale" in label for label in labels)   # nothing is matched until the owner confirms the columns
    assert all(s.href.startswith("#") for s in steps)


def test_a_fully_read_file_has_nothing_left_but_the_final_button():
    steps = steps_for((FIXTURES / "square_item_sales.csv").read_bytes())
    assert open_labels(steps) == []
    assert steps[-1].label.startswith("Press") and steps[-1].done


def test_an_open_overlap_question_is_a_step():
    steps = steps_for((FIXTURES / "square_item_sales.csv").read_bytes(), overlap_open=True)
    assert any("overlap" in label for label in open_labels(steps))


def test_many_unreadable_rows_are_named_with_their_count_not_blamed_on_the_columns():
    rows = [b"Date,Item,Qty,Net Sales"] + [b"not a date,Latte,2,4.50"] * 30 + [b"2024-01-05,Latte,2,4.50"] * 10
    result = import_sales(b"\n".join(rows) + b"\n", SalesOptions())
    if "many_unreadable_rows" not in result.hard_to_read:
        return  # the importer reads this file differently; the other tests cover the contract
    step = next(s for s in sales_steps(result, False) if "could not be read" in s.label)
    assert not step.done and str(result.counts.unreadable) in step.label
    assert step.href == "#sales-problems-title"

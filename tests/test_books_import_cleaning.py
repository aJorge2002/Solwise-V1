"""Cleaning at import (owner approved 2026-10-14), two cases the review found.

1. An exact duplicate row (same label, same amounts in every period, directly below its twin) with no printed total to
   settle it used to be counted twice, silently: Wages 14,000 listed twice turned a profit of 8,000 into a loss of 6,000.
   Now the owner is asked (count once, or count both), and a printed total that proves either choice still settles it.
2. One cell that is not an amount ("abc", "see note 3", "3k", "15%", "52.000,00") used to reject the whole file. Now that
   cell is set aside as unknown (never zero), said plainly, and the rest of the file is analysed. A file where no
   amount at all can be read is still rejected.
"""
import pytest

from gambit.books.report import analyze_csv
from gambit.books_import.contracts import ImportOptions, ImportStatus
from gambit.books_import.importer import import_statement, options_with_answers

OPTS = ImportOptions(currency="USD", unit_scale=1, statement_complete=True)


def sheet(*rows: str) -> bytes:
    return ("Account,Jan 2025,Feb 2025\n" + "\n".join(rows) + "\n").encode()


CLEAN = ("Sales,52000,50000", "Cost of goods sold,21000,20500", "Wages,14000,14000", "Rent,6000,6000",
         "Marketing,3000,3000")
DUPLICATED = ("Sales,52000,50000", "Cost of goods sold,21000,20500", "Wages,14000,14000", "Wages,14000,14000",
              "Rent,6000,6000", "Marketing,3000,3000")


def net_profits(result) -> list[str]:
    analysis = analyze_csv(result.canonical_csv)
    return [m.value.display() for m in analysis.metrics
            if m.formula_id.startswith("net_profit") and m.status.value == "ok"]


def duplicate_question(result):
    found = [q for q in result.clarifications if q.kind == "duplicate_row"]
    assert len(found) == 1, [q.kind for q in result.clarifications]
    return found[0]


# ---------------------------------------------------------------- 1. duplicate rows


def test_an_identical_row_directly_below_its_twin_is_asked_about_not_counted_silently():
    result = import_statement(sheet(*DUPLICATED), OPTS)
    assert result.status is ImportStatus.NEEDS_CLARIFICATION
    question = duplicate_question(result)
    assert question.blocking and question.answer_field == "duplicate_rows"
    assert question.answer_key == "5"                       # the second copy: spreadsheet row 5
    assert {o.value for o in question.options} == {"once", "both"}
    assert "Wages" in question.question


def test_counting_the_row_once_gives_the_profit_of_the_file_without_the_repeat():
    result = import_statement(sheet(*DUPLICATED), OPTS)
    question = duplicate_question(result)
    options = options_with_answers(OPTS, [question], {question.id: "once"})
    settled = import_statement(sheet(*DUPLICATED), options)
    assert settled.status is ImportStatus.READY
    assert net_profits(settled) == ["$8,000.00", "$6,500.00"]
    assert any(item.ref == "A5" and "twice" in item.reason for item in settled.excluded) or \
        any("duplicate" in item.reason for item in settled.excluded)


def test_counting_both_rows_keeps_both_when_the_owner_says_they_are_two_real_lines():
    result = import_statement(sheet(*DUPLICATED), OPTS)
    question = duplicate_question(result)
    options = options_with_answers(OPTS, [question], {question.id: "both"})
    settled = import_statement(sheet(*DUPLICATED), options)
    assert settled.status is ImportStatus.READY
    assert net_profits(settled) == ["-$6,000.00", "-$7,500.00"]
    assert not [q for q in settled.clarifications if q.kind == "duplicate_row"]


def test_a_printed_total_that_adds_up_with_both_rows_settles_it_without_a_question():
    rows = DUPLICATED + ("Total operating expenses,37000,37000",)       # 14,000 + 14,000 + 6,000 + 3,000
    result = import_statement(sheet(*rows), OPTS)
    assert not [q for q in result.clarifications if q.kind == "duplicate_row"]


def test_a_printed_total_that_only_adds_up_without_the_repeat_still_counts_it_once_as_before():
    rows = DUPLICATED + ("Total operating expenses,23000,23000",)       # 14,000 + 6,000 + 3,000
    result = import_statement(sheet(*rows), OPTS)
    assert not [q for q in result.clarifications if q.kind == "duplicate_row"]
    assert any("duplicate" in item.reason for item in result.excluded)


@pytest.mark.parametrize("rows", [
    # same amounts under different labels
    ("Sales,52000,50000", "Cost of goods sold,21000,20500", "Rent,6000,6000", "Office rent,6000,6000",
     "Marketing,3000,3000"),
    # the same label again, but not directly below its twin
    ("Sales,52000,50000", "Cost of goods sold,21000,20500", "Wages,14000,14000", "Rent,6000,6000",
     "Wages,14000,14000"),
    # the same label with different amounts
    ("Sales,52000,50000", "Cost of goods sold,21000,20500", "Wages,14000,14000", "Wages,14000,14500",
     "Rent,6000,6000"),
    # a repeated line that is zero everywhere changes nothing
    ("Sales,52000,50000", "Cost of goods sold,21000,20500", "Wages,14000,14000", "Rent,0,0", "Rent,0,0"),
])
def test_only_a_same_label_same_amounts_row_directly_below_its_twin_is_asked_about(rows):
    result = import_statement(sheet(*rows), OPTS)
    assert not [q for q in result.clarifications if q.kind == "duplicate_row"]


def test_the_same_line_in_two_sections_with_a_total_between_them_is_not_a_repeat():
    result = import_statement(sheet("Sales,52000,50000", "Cost of goods sold,21000,20500", "Software,300,300",
                                    "Total Software,300,300", "Software,300,300", "Rent,6000,6000"), OPTS)
    assert not [q for q in result.clarifications if q.kind == "duplicate_row"]


LONG_HEAD = "Start Date,End Date,Account,Category,Amount\n"
LONG_BASE = ("2024-01-01,2024-12-31,Sales,Revenue,40000.00\n2024-01-01,2024-12-31,Refunds,Revenue adjustments,0.00\n"
             "2024-01-01,2024-12-31,Materials,Cost of goods sold,15000.00\n")
LONG_TAIL = ("2024-01-01,2024-12-31,Interest income,Other income,0.00\n2024-01-01,2024-12-31,Bank fees,Other expenses,0.00\n"
             "2024-01-01,2024-12-31,Income tax,Tax,0.00\n")


def long_file(*expense_rows: str) -> bytes:
    return (LONG_HEAD + LONG_BASE + "".join(f"2024-01-01,2024-12-31,{r}\n" for r in expense_rows) + LONG_TAIL).encode()


def test_two_different_accounts_in_one_category_with_the_same_amount_are_not_duplicates_in_the_long_layout():
    # the long layout matches on category, so the account name must be compared as well
    result = import_statement(long_file("Rent,Operating expenses,6000.00", "Insurance,Operating expenses,6000.00"),
                              ImportOptions(currency="USD", unit_scale=1))
    assert not [q for q in result.clarifications if q.kind == "duplicate_row"]


def test_the_same_account_listed_twice_with_the_same_amount_is_asked_about_in_the_long_layout():
    result = import_statement(long_file("Rent,Operating expenses,6000.00", "Rent,Operating expenses,6000.00"),
                              ImportOptions(currency="USD", unit_scale=1))
    assert [q.answer_key for q in result.clarifications if q.kind == "duplicate_row"] == ["6"]


def test_the_duplicate_answer_is_validated_and_can_come_from_a_form():
    with pytest.raises(ValueError):
        ImportOptions(duplicate_rows={5: "twice"})
    with pytest.raises(ValueError):
        ImportOptions(duplicate_rows={0: "once"})
    assert ImportOptions.from_dict({"duplicate_rows": {"5": "once"}}).duplicate_rows == {5: "once"}
    question = duplicate_question(import_statement(sheet(*DUPLICATED), OPTS))
    with pytest.raises(ValueError):
        options_with_answers(OPTS, [question], {question.id: "maybe"})


# ---------------------------------------------------------------- 2. cells that are not amounts


def test_one_cell_that_is_not_an_amount_is_set_aside_not_a_reason_to_reject_the_file():
    rows = list(CLEAN)
    rows[4] = "Marketing,abc,3000"                                         # cell B6
    result = import_statement(sheet(*rows), OPTS)
    assert result.status is ImportStatus.READY
    notes = [i for i in result.issues if i.code == "CELL_SET_ASIDE"]
    assert len(notes) == 1 and not notes[0].blocking
    assert notes[0].row == 6 and notes[0].column == 2
    assert "B6" in notes[0].message and "abc" in notes[0].message and "unknown" in notes[0].message
    assert not [i for i in result.issues if i.code == "INVALID_AMOUNT"]


def test_a_set_aside_cell_is_unknown_never_zero_so_only_its_own_period_loses_its_profit():
    rows = list(CLEAN)
    rows[4] = "Marketing,abc,3000"
    result = import_statement(sheet(*rows), OPTS)
    assert net_profits(result) == ["$6,500.00"]       # February only; January needs the missing marketing figure
    assert all(r.amount != "0" for r in result.records if r.account == "Marketing")


@pytest.mark.parametrize("cell", ["see note 3", "3k", "15%", '"52.000,00"', "TBC?", "12 34"])
def test_other_unreadable_amounts_are_set_aside_the_same_way(cell):
    rows = list(CLEAN)
    rows[4] = f"Marketing,{cell},3000"
    result = import_statement(sheet(*rows), OPTS)
    assert result.status is ImportStatus.READY, [i.message for i in result.issues]
    assert [i.code for i in result.issues if i.code == "CELL_SET_ASIDE"] == ["CELL_SET_ASIDE"]


def test_an_unreadable_printed_total_is_set_aside_and_the_lines_are_still_used():
    rows = CLEAN + ("Total operating expenses,abc,23000",)
    result = import_statement(sheet(*rows), OPTS)
    assert result.status is ImportStatus.READY, [i.message for i in result.issues]
    assert any(i.code == "CELL_SET_ASIDE" and "B7" in i.message for i in result.issues)
    assert net_profits(result)[-1] == "$6,500.00"


@pytest.mark.parametrize("cell", ["=SUM(B1:B2)", "@cmd", "+1+1", "\"=cmd|' /C calc'!A0\"", "#REF!"])
def test_a_set_aside_cell_that_looks_like_a_formula_is_never_echoed_back(cell):
    rows = list(CLEAN)
    rows[4] = f"Marketing,{cell},3000"
    result = import_statement(sheet(*rows), OPTS)
    notes = [i for i in result.issues if i.code == "CELL_SET_ASIDE"]
    assert len(notes) == 1 and "B6" in notes[0].message
    assert not any(bad in notes[0].message for bad in ("=", "@", "+1", "#REF"))


def test_a_file_where_no_amount_can_be_read_is_still_rejected():
    result = import_statement(sheet("Sales,abc,def", "Cost of goods sold,x,y", "Rent,n/a?,??"), OPTS)
    assert result.status is ImportStatus.REJECTED       # the layout cannot even be recognised without real numbers
    assert result.canonical_csv is None

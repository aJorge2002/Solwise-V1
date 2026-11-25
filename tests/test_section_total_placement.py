"""Step 13 (2026-10-14): a line whose NAME says "other expense" but which the file lists under "Operating Expenses" (for example
Interest Expense) is placed by the file's own grouping when, in every period, the section's printed total equals the sum of its
lines WITH that line and would not without it. The placement is disclosed and the owner can still change it. Anything weaker
keeps the question: the printed total excludes the line, a total is missing or does not add up, the line is zero everywhere,
or the conflict is between other kinds of category (tax, revenue, cost of sales). Synthetic files; the shape follows the
owner-supplied Xero-style test file."""
from decimal import Decimal

import pytest
from test_upload_check_web import alice, check_path, env, post, saved_reports, text, upload  # noqa: F401

from gambit.books.report import analyze_csv
from gambit.books_import.importer import ImportOptions, import_statement

HEAD = "Profit and Loss\nHarbor Thread (Fictional)\nAccount,Jun 2026,May 2026\n"


def sheet(interest=("300.00", "300.00"), total=("3300.00", "3300.00"), label="Interest Expense", under="Operating Expenses",
          extra="Rent,3000.00,3000.00\n"):
    return (HEAD + "Trading Income\nSales,10000.00,10000.00\nTotal Trading Income,10000.00,10000.00\n\n" + under + "\n" + extra
            + f"{label},{interest[0]},{interest[1]}\nTotal {under},{total[0]},{total[1]}\n").encode()


def read(data, **o):
    return import_statement(data, ImportOptions(unit_scale=1, currency="USD", calendar_periods=True, **o))


def asks_category(result) -> bool:
    return any(c.kind == "category" and c.blocking for c in result.clarifications)


def opex(result) -> list[Decimal]:
    a = analyze_csv(result.canonical_csv)
    return [Decimal(m.value.minor) / 100 for m in a.metrics if m.formula_id.startswith("operating_expenses") and m.value is not None]


def test_the_files_own_grouping_places_the_line_when_the_printed_total_includes_it():
    result = read(sheet())
    assert not asks_category(result) and result.canonical_csv is not None
    assert opex(result) == [Decimal("3300.00"), Decimal("3300.00")]
    note = next(i for i in result.issues if i.code == "PLACED_BY_PRINTED_TOTAL")
    assert "Interest Expense" in note.message and "printed total" in note.message


@pytest.mark.parametrize("data, why", [
    (sheet(total=("3000.00", "3000.00")), "the printed total leaves the line out"),
    (sheet(total=("3300.00", "9999.00")), "one period's total does not add up either way"),
    (sheet(interest=("0.00", "0.00"), total=("3000.00", "3000.00")), "the line is zero everywhere: the total proves nothing"),
    (sheet(label="Income Tax"), "a tax line is a different kind of conflict"),
    (sheet(label="Sales Refunds", under="Operating Expenses"), "a revenue-side name under expenses"),
], ids=["total_excludes", "total_wrong", "zero_everywhere", "tax_line", "revenue_side"])
def test_anything_less_than_a_reconciling_total_keeps_the_question(data, why):
    assert asks_category(read(data)), why


def test_a_blank_total_in_one_period_keeps_the_question():
    data = sheet().replace(b"Total Operating Expenses,3300.00,3300.00", b"Total Operating Expenses,3300.00,")
    assert asks_category(read(data))


def test_the_owners_own_answer_still_wins():
    result = read(sheet(), category_overrides={"interest expense": "other_expense"})
    assert not asks_category(result) and not any(i.code == "PLACED_BY_PRINTED_TOTAL" for i in result.issues)
    assert opex(result) == [Decimal("3000.00"), Decimal("3000.00")]


def test_an_ordinary_line_under_its_own_section_is_unaffected():
    result = read(sheet(label="Advertising"))
    assert not asks_category(result) and not any(i.code == "PLACED_BY_PRINTED_TOTAL" for i in result.issues)


# ---------------------------------------------------------------- the owner-supplied shape, through the real routes


def test_upload_needs_only_the_units_and_saves_with_interest_in_operating_expenses(env, alice):
    path = check_path(upload(env, alice, sheet(), name="xero_style.csv", units="1"))
    page = text(alice.get(path))
    assert "Which is it?" not in page and "counted there. You can change it." in page
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302 and len(saved_reports(env, alice)) == 1

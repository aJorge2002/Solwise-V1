"""Step 16 (2026-10-14): a "Total <category>" row can settle the unknown lines above it even when none of them is already known,
as long as there are at least two, they add up exactly to the printed total in at least one period and no period disagrees.
The total names the category (Total cost of goods sold); the proof is the arithmetic. One lone line, a disagreeing period, a
total that names no category, or an owner answer keeps the question. Owner live test: Product cost and Inbound freight under
"Total cost of goods sold" were asked about although the file itself added up. Synthetic fixture."""
from gambit.books_import.importer import ImportOptions, import_statement

HEAD = "Account,Apr 2026,May 2026\n"


def sheet(cogs="Product cost,300,330\nInbound freight,24,27\nTotal cost of goods sold,324,357\n", extra=""):
    return (HEAD + "Sales,1000,1100\n" + cogs + extra).encode()


def read(data, **o):
    return import_statement(data, ImportOptions(unit_scale=1, currency="USD", calendar_periods=True, **o))


def category_questions(result):
    return {c.id for c in result.clarifications if c.kind == "category" and c.blocking}


def test_two_unknown_lines_that_add_up_to_the_printed_cogs_total_are_cost_of_goods_sold():
    result = read(sheet())
    assert category_questions(result) == set()
    notes = [i.message for i in result.issues if i.code == "INFERRED_FROM_TOTAL"]
    assert any("Product cost" in n and "cost of goods sold" in n for n in notes) and any("Inbound freight" in n for n in notes)
    assert "cogs" in result.canonical_csv.decode().lower() or "cost" in result.canonical_csv.decode().lower()


def test_a_period_that_disagrees_keeps_the_question():
    assert category_questions(read(sheet(cogs="Product cost,300,330\nInbound freight,24,27\nTotal cost of goods sold,324,999\n")))


def test_a_single_unknown_line_proves_nothing_beyond_adjacency():
    assert category_questions(read(sheet(cogs="Product cost,324,357\nTotal cost of goods sold,324,357\n")))


def test_a_total_that_names_no_category_does_not_settle_anything():
    assert category_questions(read(sheet(cogs="Product cost,300,330\nInbound freight,24,27\nSubtotal,324,357\n")))


def test_the_owners_answer_still_wins():
    result = read(sheet(), category_overrides={"product cost": "opex"})
    assert "category:product cost" not in category_questions(result)
    assert not any("Product cost" in i.message for i in result.issues if i.code == "INFERRED_FROM_TOTAL")


def test_lines_with_a_known_category_behave_as_before():
    # Rent is a known operating expense; the total below it names operating expenses and adds up: unchanged behaviour.
    result = read(sheet(cogs="", extra="Rent,100,100\nPayroll,200,210\nTotal operating expenses,300,310\n"))
    assert category_questions(result) == set()


def test_everyday_gross_sales_names_are_revenue_but_gross_profit_is_still_a_result():
    from gambit.books.contracts import Category, StatedMeasure
    from gambit.books_import.labels import classify_label
    for name in ("Gross product sales", "Product sales", "Product revenue", "Service sales"):
        assert classify_label(name).target is Category.REVENUE, name
    assert classify_label("Gross profit").target is StatedMeasure.GROSS_PROFIT

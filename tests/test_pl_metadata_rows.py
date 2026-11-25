"""Step 15 (2026-10-14): descriptive rows around a profit and loss ("Company, Harbor Goods ...", "Report, Profit and Loss, ... USD
actual dollars") are read as the title block they are, not as amounts. Owner live test: the supplied Solwise_Live_Test_PnL.csv was
refused with "Cell B2 is not an amount" because such rows put text in the first period column. A row is title-block text only when
it lies ABOVE the first number, carries exactly one non-blank amount cell, that cell holds text with no
digit, and the label is not an account, total or section Solwise knows. A text cell in the middle of the table, or beside a
known label (a total that says TBC), is not taken for a title row: since 2026-10-14 it is set aside visibly (CELL_SET_ASIDE: unknown,
never zero, said on the check page) instead of rejecting the file. Synthetic file patterned on the structure; no owner content."""
from decimal import Decimal

from gambit.books.report import analyze_csv
from gambit.books_import.importer import ImportOptions, import_statement

MONTHS = "Account,Apr 2026,May 2026,Jun 2026,Notes\n"


def sheet(head="Company,Harbor Goods (Fictional),,,Synthetic test data\nReport,Profit and Loss,,,Accrual basis; USD actual dollars; monthly amounts\n",
          body="Sales,100,110,120,\nCost of goods sold,40,44,48,\nRent,10,10,10,\n", tail=""):
    return (MONTHS + head + body + tail).encode()


def read(data, **o):
    return import_statement(data, ImportOptions(calendar_periods=True, **o))


def errors(result):
    return [i.code for i in result.issues if i.severity.value == "error"]


def set_aside(result):
    return [i for i in result.issues if i.code == "CELL_SET_ASIDE" and not i.blocking]


def test_title_block_rows_are_read_as_the_preamble_and_declare_currency_units_and_basis():
    result = read(sheet())
    assert errors(result) == [] and result.canonical_csv is not None
    asked = {c.id for c in result.clarifications if c.blocking}
    assert "currency" not in asked and "unit_scale" not in asked          # "USD actual dollars" in the notes declares both
    assert not any(c.id in ("category:company", "category:report") for c in result.clarifications)
    assert "accrual" in result.canonical_csv.decode()


def test_the_figures_are_unchanged_by_the_title_block():
    with_block, without = read(sheet()), read(sheet(head=""), currency="USD", unit_scale=1)
    def revenue(r):
        return [str(m.value.minor) for m in analyze_csv(r.canonical_csv).metrics if m.formula_id.startswith("total_revenue") and m.value]
    assert revenue(with_block) == revenue(without) == ["10000", "11000", "12000"]


def test_text_after_the_last_figure_is_never_taken_for_a_title_row():
    """It could be a mistyped amount ("ABC sales, not-a-number"): it is set aside and said, never silently dropped."""
    tail = "Prepared by,Ana Diaz,,,\nABC sales,not-a-number,,,\n"
    result = read(sheet(head="", tail=tail))
    assert errors(result) == [] and any("not-a-number" in i.message for i in set_aside(result))


def test_text_in_the_middle_of_the_table_is_set_aside_not_dropped_and_not_a_title():
    body = "Sales,100,110,120,\nPrepared by,Ana Diaz,,,\nCost of goods sold,40,44,48,\nRent,10,10,10,\n"
    result = read(sheet(head="", body=body))
    assert errors(result) == [] and any("Ana Diaz" in i.message for i in set_aside(result))


def test_a_known_label_with_text_instead_of_an_amount_is_set_aside_and_said():
    kept = read(sheet(head="", tail="Net profit,TBC,,,\n"))          # "TBC" is a not-available marker: kept as missing, said so
    assert any(i.code == "NOT_AVAILABLE_AS_BLANK" for i in kept.issues)
    known_label = read(sheet(head="Rent,oops!,,,\n", body="Sales,100,110,120,\n"))   # a known account is never a title row
    assert errors(known_label) == [] and any("oops!" in i.message for i in set_aside(known_label))


def test_text_with_a_digit_or_in_several_amount_columns_is_set_aside_and_said():
    assert any("v2" in i.message for i in set_aside(read(sheet(head="Version,v2,,,\n"))))
    assert any("Harbor" in i.message for i in set_aside(read(sheet(head="Company,Harbor,Goods,,\n"))))


def test_a_typo_inside_a_real_data_row_is_set_aside_and_the_other_months_are_still_read():
    result = read(sheet(head="", body="Sales,100,11O,120,\nRent,10,10,10,\n"))
    assert errors(result) == [] and any("11O" in i.message and "C" in i.message for i in set_aside(result))


def test_a_code_in_front_of_actual_dollars_declares_the_currency_but_neither_part_alone_does():
    from gambit.books_import.values import currency_signal
    assert currency_signal("Accrual basis; USD actual dollars; monthly amounts") == "USD"
    assert currency_signal("GBP whole pounds") == "GBP" and currency_signal("eur actual euros") == "EUR"
    assert currency_signal("actual dollars") is None and currency_signal("USD") is None and currency_signal("Actual vs Budget USDA") is None

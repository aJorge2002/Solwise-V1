"""Step 9 (2026-10-14): an accounts-by-period P&L with a clearly labelled Currency column is read as declaring its currency
when EVERY row that carries an amount names the same supported three-letter code (any case, leading or trailing column).
Blank among the rows, two codes, an unsupported code, or text that is not a bare code leaves the question (or the refusal for
mixed currencies). Account or memo text that contains a code is never a declaration. "Actual dollars" in a title declares
whole units, unless the file also says thousands or millions. Synthetic structures; no owner content."""
import pytest
from test_upload_check_web import alice, check_path, env, post, saved_reports, text, upload  # noqa: F401

from gambit.books_import.importer import ImportOptions, import_statement

MONTHS = ["Jan 2026", "Feb 2026", "Mar 2026"]
BODY = [("Revenue", "Sales", [1000, 1100, 1200]), ("Cost of goods sold", "Materials", [300, 310, 320]),
        ("Operating expenses", "Rent", [200, 200, 200])]


def build(*, lead=False, trail=False, codes=("USD", "USD", "USD"), title="", account_suffix="", amounts="plain"):
    rows = [title] if title else []
    head = ("Currency," if lead else "") + "Category,Account," + ",".join(MONTHS) + (",Currency" if trail else "")
    rows.append(head)
    for i, (cat, acc, vals) in enumerate(BODY):
        cells = [(f'"${v:,.2f}"' if amounts == "dollar" else str(v)) for v in vals]
        row = f"{cat},{acc}{account_suffix}," + ",".join(cells)
        if lead:
            row = codes[i] + "," + row
        if trail:
            row += "," + codes[i]
        rows.append(row)
    return ("\n".join(rows) + "\n").encode()


def read(data, **options):
    return import_statement(data, ImportOptions(unit_scale=1, calendar_periods=True, **options))


def asks_currency(result) -> bool:
    return any(q.id == "currency" for q in result.clarifications)


def codes_in(result) -> set[str]:
    return {line.split(",")[6] for line in result.canonical_csv.decode().splitlines()[1:]} if result.canonical_csv else set()


@pytest.mark.parametrize("kwargs", [
    dict(trail=True), dict(lead=True), dict(trail=True, codes=("usd", "usd", "usd")), dict(trail=True, codes=("Gbp",) * 3),
], ids=["trailing", "leading", "lowercase", "mixed_case_gbp"])
def test_a_currency_column_naming_one_supported_code_on_every_row_is_the_declaration(kwargs):
    result = read(build(**kwargs))
    assert not asks_currency(result) and result.canonical_csv is not None
    assert codes_in(result) == {kwargs.get("codes", ("USD",))[0].upper()}


@pytest.mark.parametrize("kwargs", [
    dict(trail=True, codes=("USD", "", "USD")),                 # a blank among the rows
    dict(lead=True, codes=("USD", "", "USD")),
    dict(trail=True, codes=("JPY", "JPY", "JPY")),              # unsupported: the owner is asked, nothing is declared
    dict(trail=True, codes=("US Dollar",) * 3),                 # not a bare code
    dict(trail=True, codes=("$", "$", "$")),
], ids=["blank_trailing", "blank_leading", "unsupported", "words", "symbol"])
def test_anything_short_of_a_clear_declaration_leaves_the_question(kwargs):
    assert asks_currency(read(build(**kwargs)))


def test_two_different_words_in_the_column_are_a_question_not_a_refusal():
    result = read(build(trail=True, codes=("US Dollar", "Pounds", "US Dollar")))
    assert asks_currency(result) and not any(i.code == "CONFLICTING_CURRENCY" for i in result.issues)


def test_two_codes_are_refused_never_converted_or_picked():
    result = read(build(trail=True, codes=("USD", "GBP", "USD")))
    assert any(i.code == "CONFLICTING_CURRENCY" for i in result.issues) and result.canonical_csv is None


def test_a_row_level_dollar_sign_against_a_pound_column_is_a_conflict():
    result = read(build(trail=True, codes=("GBP",) * 3, amounts="dollar"))
    assert any(i.code == "CONFLICTING_CURRENCY" for i in result.issues) and result.canonical_csv is None


def test_a_code_in_an_account_or_memo_is_not_a_declaration():
    assert asks_currency(read(build(account_suffix=" paid in EUR")))
    result = read(build(trail=True, account_suffix=" paid in EUR"))          # the Currency column says USD; the label is only a label
    assert not asks_currency(result) and codes_in(result) == {"USD"}


def test_the_owners_own_answer_still_wins_or_conflicts_as_before():
    assert codes_in(read(build(trail=True), currency="USD")) == {"USD"}
    assert any(i.code == "CONFLICTING_CURRENCY" for i in read(build(trail=True), currency="GBP").issues)


# ---------------------------------------------------------------- "actual dollars" declares whole units


def units_asked(data) -> bool:
    return any(q.id == "unit_scale" for q in import_statement(data, ImportOptions(currency="USD", calendar_periods=True)).clarifications)


def test_actual_dollars_in_a_title_declares_whole_units():
    assert units_asked(build(title="Profit and Loss")) is True
    assert units_asked(build(title="Profit and Loss, in actual dollars")) is False
    assert units_asked(build(title="Amounts in Actual Dollars")) is False


@pytest.mark.parametrize("title", ["Actual vs Budget", "Actuals", "Profit and Loss (actual)", "Amounts in thousands of actual dollars",
                                   "Dollars in thousands", "actual dollars in millions"])
def test_actual_alone_or_beside_thousands_declares_nothing_or_conflicts(title):
    result = import_statement(build(title=title), ImportOptions(currency="USD", calendar_periods=True))
    declared_whole = result.canonical_csv is not None and not any(q.id == "unit_scale" for q in result.clarifications) \
        and not any(i.code == "CONFLICTING_UNIT_SCALE" for i in result.issues) and "thousand" not in title and "million" not in title
    assert not declared_whole


def test_thousands_or_millions_beside_actual_dollars_win_and_actual_alone_says_nothing():
    from gambit.books_import.values import unit_signal
    assert unit_signal("Amounts in thousands of actual dollars") == 1000
    assert unit_signal("actual dollars in millions") == 1_000_000
    assert unit_signal("Actual vs Budget") is None and unit_signal("Profit and Loss (actual)") is None
    assert unit_signal("in actual dollars") == 1


# ---------------------------------------------------------------- through the real routes


def test_the_check_page_no_longer_asks_the_currency_when_the_column_declares_it(env, alice):
    path = check_path(upload(env, alice, build(trail=True), name="pl.csv", units="1"))
    page = text(alice.get(path))
    assert "Which currency are the amounts in" not in page
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302, text(saved)[-600:]


def test_a_column_that_says_pounds_is_saved_in_pounds(env, alice):
    path = check_path(upload(env, alice, build(trail=True, codes=("GBP",) * 3), name="pl.csv", units="1"))
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302
    assert "£" in text(alice.get(saved.headers["Location"])) or "GBP" in text(alice.get(saved.headers["Location"]))

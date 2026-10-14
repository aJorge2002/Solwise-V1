"""2026-10-12 (owner's decision): pounds and euros are analysed in their own currency, never converted."""

from decimal import Decimal

import pytest

from gambit.books.contracts import Money
from gambit.books_import import ImportOptions, ImportStatus, import_statement
from gambit.insights.patterns import money_text
from gambit.sales_import.values import read_money

GBP_FILE = b"GreenLeaf Ltd\nAll figures in \xc2\xa3\n\nLine,2024\nSales,1000\nOperating expenses,400\n"


def test_money_shows_its_own_currency():
    assert Money(123456, "GBP").display() == "£1,234.56"
    assert Money(-500, "EUR").display() == "-€5.00"
    assert money_text(Decimal("1234.5"), "GBP") == "£1,234.50" and money_text(Decimal("2")) == "$2.00"


@pytest.mark.parametrize("data, code", [
    (GBP_FILE, "GBP"),
    (b"Line,2024\nSales,\"\xc2\xa31,000\"\nOperating expenses,\"\xc2\xa3400\"\n", "GBP"),
    (b"Line,2024 (EUR)\nSales,1000\nOperating expenses,400\n", "EUR"),
])
def test_a_file_that_states_pounds_or_euros_is_read_in_that_currency(data, code):
    r = import_statement(data, ImportOptions(unit_scale=1, calendar_periods=True))
    assert r.status is ImportStatus.READY and r.currency.value == code, [i.message for i in r.issues]


def test_a_bare_dollar_sign_still_says_nothing_about_which_dollar():
    r = import_statement(b"Line,2024\nSales,\"$1,000\"\n", ImportOptions(unit_scale=1, calendar_periods=True))
    assert any(q.kind == "currency" for q in r.clarifications)


def test_a_file_mixing_pounds_and_euros_is_refused():
    r = import_statement("Line,2024\nSales,\"£1,000\"\nRent,\"€400\"\n".encode(),
                         ImportOptions(unit_scale=1, calendar_periods=True))
    assert any(i.code == "CONFLICTING_CURRENCY" for i in r.issues)


@pytest.mark.parametrize("text", ["£12.50", "€12.50", "12.50", "$12.50"])
def test_sales_amounts_with_a_pound_or_euro_sign_are_read(text):
    assert read_money(text).value == Decimal("12.50")


def test_the_ai_request_for_nine_months_fits_a_free_groq_plan_and_keeps_every_cited_figure():
    """2026-10-12, real run: 9 months of management accounts made a ~7,000-token request that Groq refused (HTTP 413,
    over the plan's per-minute limit). The request now holds the latest 3 periods plus every figure a finding cites."""
    import json
    from pathlib import Path

    from gambit.books.report import analyze_to_report
    from gambit.insights.interpret import build_input
    from gambit.insights.patterns import notable_patterns
    data = (Path(__file__).parent / "fixtures" / "books" / "owner" / "uk_mgmt_accounts.csv").read_bytes()
    r = import_statement(data, ImportOptions(currency="GBP", unit_scale=1,
                                             category_overrides={"amazon fees": "opex", "misc": "opex"}))
    report = analyze_to_report(r.canonical_csv)
    patterns = notable_patterns(report)
    payload, refs = build_input(report, patterns)
    assert len(json.dumps(payload)) // 4 < 3000  # roughly tokens
    cited = {mid for p in patterns for mid in p.metric_ids}
    sent = {ref.metric_id for ref in refs.values() if ref.kind == "metric"}
    assert cited <= sent
    assert payload["currency"] == "GBP" and all(m["display"].startswith(("£", "-£")) for m in payload["metrics"]
                                                if m["unit"] == "GBP")


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): a sales Currency column is read

from gambit.sales_import import ImportStatus as SalesStatus, SalesKind, SalesOptions
from gambit.sales_import.reader import import_sales
from gambit.web.financials import stated_currency

MIXED_SALES = (b"Date,Item,Qty,Amount,Currency,Customer\n2025-05-01,Sourdough,1,6.00,USD,Ana Ruiz\n"
               b"2025-05-02,Croissant,2,7.00,EUR,Ben Okafor\n2025-05-03,Cake,1,32.00,USD,Cleo Park\n")
EURO_SALES = (b"Date,Item,Qty,Amount,Currency,Customer\n2025-05-01,Sourdough,1,6.00,EUR,Ana Ruiz\n"
              b"2025-05-02,Croissant,2,7.00,eur,Ben Okafor\n")


def test_a_sales_file_whose_currency_column_mixes_currencies_is_refused_never_added_up():
    """Found by the accuracy benchmark (S-A2): the euro row was counted as dollars, net sales 45.00."""
    result = import_sales(MIXED_SALES, SalesOptions(kind=SalesKind.DETAIL))
    assert result.status is SalesStatus.REFUSED and result.lines == ()
    assert "EUR" in result.problems[0].message and "USD" in result.problems[0].message
    assert "never converts" in result.problems[0].message


def test_a_sales_file_whose_currency_column_says_one_currency_is_read_in_it():
    assert stated_currency(EURO_SALES) == "EUR"
    assert import_sales(EURO_SALES, SalesOptions(kind=SalesKind.DETAIL)).status is not SalesStatus.REFUSED

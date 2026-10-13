"""M4.1 importer: exact amount parsing, dates, period labels, declarations and label recognition.

All values are synthetic. Expected results are written out by hand.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from gambit.books.contracts import Category, StatedMeasure
from gambit.books_import.labels import classify_label, label_key, section_heading, split_code
from gambit.books_import.values import (
    basis_signal,
    currency_signal,
    decimal_text,
    find_period_in_text,
    infer_date_order,
    parse_amount_cell,
    parse_date,
    parse_period,
    unit_signal,
)

# ---------------------------------------------------------------- amounts


@pytest.mark.parametrize(
    "text, value, marker",
    [
        ("1234.50", "1234.50", None),
        ("1,234.50", "1234.50", None),
        ("$1,234.50", "1234.50", "$"),
        ("US$1,234.50", "1234.50", "USD"),
        ("USD 1,234.50", "1234.50", "USD"),
        ("1,234.50 USD", "1234.50", "USD"),
        ("€1.234", "1.234", "EUR"),  # a dot is always the decimal point
        ("£ 12", "12", "GBP"),
        ("(1,234.50)", "-1234.50", None),
        ("($1,234.50)", "-1234.50", "$"),
        ("-1,234.50", "-1234.50", None),
        ("-$1,234.50", "-1234.50", "$"),
        ("$-1,234.50", "-1234.50", "$"),
        ("1,234.50-", "-1234.50", None),
        ("\u22121,234.50", "-1234.50", None),  # unicode minus sign
        ("+42", "42", None),
        ("  7  ", "7", None),
        ("0", "0", None),
        ("0.00", "0.00", None),
        ("(0.00)", "0.00", None),
        ("-0", "0", None),
        (".5", "0.5", None),
        ("1,000,000", "1000000", None),
    ],
)
def test_amounts_are_parsed_exactly(text, value, marker):
    cell = parse_amount_cell(text)
    assert cell.kind == "number"
    assert cell.value == Decimal(value) and type(cell.value) is Decimal
    assert cell.marker == marker
    assert not str(cell.value).startswith("-0")


@pytest.mark.parametrize(
    "text",
    ["1.234,56", "1 234", "1,23", "1,2345", "12x", "1e3", "NaN", "Infinity", "--5", "(-5)", "(5-)", "5--",
     "$5 USD", "+(5)", "abc", "$", "USD", "1,234,5", "9" * 41, "0x10", "\u0661\u0662"],
)
def test_ambiguous_or_unsafe_amounts_are_invalid(text):
    assert parse_amount_cell(text).kind == "invalid"


@pytest.mark.parametrize("text", ["=SUM(B2:B5)", "=1+1", "@SUM(1)", "#DIV/0!", "#N/A", "#REF!"])
def test_formulas_and_spreadsheet_errors_are_never_evaluated(text):
    cell = parse_amount_cell(text)
    assert cell.kind == "invalid" and cell.value is None


def test_blank_not_available_dash_and_percent_are_distinct_from_zero():
    assert parse_amount_cell("").kind == "blank"
    assert parse_amount_cell("   ").kind == "blank"
    for text in ("n/a", "N/A", "na", "Not available"):
        assert parse_amount_cell(text).kind == "not_available"
    for text in ("-", "--", "\u2013", "\u2014"):
        assert parse_amount_cell(text).kind == "dash"
    assert parse_amount_cell("12.5%").kind == "percent"
    for kind in ("blank", "not_available", "dash", "percent"):
        assert kind != "number"


def test_decimal_text_is_plain_and_exact():
    assert decimal_text(Decimal("-1234.50")) == "-1234.50"
    assert decimal_text(Decimal("1E+3")) == "1000"
    assert decimal_text(Decimal("-0.00")) == "0.00"
    assert decimal_text(Decimal("0.005")) == "0.005"  # never rounded


# ---------------------------------------------------------------- dates


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2024-01-31", date(2024, 1, 31)),
        ("2024/01/31", date(2024, 1, 31)),
        ("Jan 31, 2024", date(2024, 1, 31)),
        ("January 31 2024", date(2024, 1, 31)),
        ("31 January 2024", date(2024, 1, 31)),
        ("31-Jan-2024", date(2024, 1, 31)),
        ("31st Jan 2024", date(2024, 1, 31)),
        ("01/31/2024", date(2024, 1, 31)),  # can only be month/day
        ("31/01/2024", date(2024, 1, 31)),  # can only be day/month
        ("05/05/2024", date(2024, 5, 5)),  # same either way
    ],
)
def test_unambiguous_dates(text, expected):
    assert parse_date(text).value == expected


def test_numeric_dates_that_read_two_ways_need_an_order():
    parsed = parse_date("01/02/2024")
    assert parsed.value is None and parsed.by_order == {"MDY": date(2024, 1, 2), "DMY": date(2024, 2, 1)}
    assert parse_date("01/02/2024", "DMY").value == date(2024, 2, 1)
    assert parse_date("01/02/2024", "MDY").value == date(2024, 1, 2)


@pytest.mark.parametrize("text", ["2024-02-30", "13/13/2024", "Feb 30, 2024", "31/31/2024", "2024", "yesterday"])
def test_impossible_or_partial_dates_are_not_dates(text):
    parsed = parse_date(text)
    assert parsed is None or parsed.value is None and not parsed.by_order


def test_date_order_is_inferred_only_from_evidence():
    assert infer_date_order(["01/01/2024", "03/31/2024"]) == ("MDY", False)
    assert infer_date_order(["01/01/2024", "31/03/2024"]) == ("DMY", False)
    assert infer_date_order(["01/02/2024", "02/03/2024"]) == (None, False)  # undecided: ask
    assert infer_date_order(["31/01/2024", "01/31/2024"]) == (None, True)  # contradictory
    assert infer_date_order(["2024-01-31"]) == (None, False)


# ---------------------------------------------------------------- period labels


@pytest.mark.parametrize(
    "text, start, end",
    [
        ("Jan - Dec 2023", date(2023, 1, 1), date(2023, 12, 31)),
        ("Jan-Dec 2023", date(2023, 1, 1), date(2023, 12, 31)),
        ("January - December 2023", date(2023, 1, 1), date(2023, 12, 31)),
        ("Jan 2023 - Dec 2023", date(2023, 1, 1), date(2023, 12, 31)),
        ("January 1 - December 31, 2023", date(2023, 1, 1), date(2023, 12, 31)),
        ("Jul 1 - Jun 30, 2024", date(2023, 7, 1), date(2024, 6, 30)),  # an explicit fiscal year
        ("2023-01-01 to 2023-12-31", date(2023, 1, 1), date(2023, 12, 31)),
        ("2024-01-01 - 2024-03-31", date(2024, 1, 1), date(2024, 3, 31)),
        ("Year ended 31 December 2023", date(2023, 1, 1), date(2023, 12, 31)),
        ("For the year ended December 31, 2023", date(2023, 1, 1), date(2023, 12, 31)),
        ("Twelve months ended June 30, 2024", date(2023, 7, 1), date(2024, 6, 30)),
        ("Three months ended 31 March 2024", date(2024, 1, 1), date(2024, 3, 31)),
        ("Quarter ended March 31, 2024", date(2024, 1, 1), date(2024, 3, 31)),
        ("Jan 2024", date(2024, 1, 1), date(2024, 1, 31)),
        ("February 2024", date(2024, 2, 1), date(2024, 2, 29)),
        ("Feb-24", date(2024, 2, 1), date(2024, 2, 29)),
        ("2024-03", date(2024, 3, 1), date(2024, 3, 31)),
        ("03/2024", date(2024, 3, 1), date(2024, 3, 31)),
        ("CY2023", date(2023, 1, 1), date(2023, 12, 31)),
        ("Calendar year 2023", date(2023, 1, 1), date(2023, 12, 31)),
    ],
)
def test_unambiguous_period_labels(text, start, end):
    parsed = parse_period(text)
    assert (parsed.kind, parsed.start, parsed.end) == ("exact", start, end)


@pytest.mark.parametrize(
    "text, start, end",
    [("2023", date(2023, 1, 1), date(2023, 12, 31)), ("Q1 2024", date(2024, 1, 1), date(2024, 3, 31)),
     ("2024 Q4", date(2024, 10, 1), date(2024, 12, 31)), ("H2 2024", date(2024, 7, 1), date(2024, 12, 31))],
)
def test_bare_years_and_quarters_need_the_owner_to_confirm_calendar_periods(text, start, end):
    parsed = parse_period(text)
    assert (parsed.kind, parsed.start, parsed.end) == ("calendar", start, end)


@pytest.mark.parametrize(
    "text", ["FY2024", "FY 2024", "FY24", "Fiscal 2024", "Q1 FY2024", "YTD", "Year to date 2024", "2024-12-31",
             "Dec 31, 2023", "Year ended Dec 28, 2023", "01/02/2024 - 01/03/2024"],
)
def test_periods_that_could_mean_different_months_are_ambiguous(text):
    assert parse_period(text).kind == "ambiguous"


@pytest.mark.parametrize("text", ["Total", "Account", "Product sales", "% Change", "", "Budget", "2023-24"])
def test_non_periods(text):
    assert parse_period(text) is None


def test_a_period_ending_before_it_starts_is_invalid():
    assert parse_period("2024-12-31 to 2024-01-01").kind == "invalid"


def test_periods_inside_title_lines():
    found = find_period_in_text("Profit and Loss for the year ended 31 December 2023")
    assert (found.kind, found.start, found.end) == ("exact", date(2023, 1, 1), date(2023, 12, 31))
    assert find_period_in_text("Sample Co (synthetic)") is None
    assert find_period_in_text("Income statement, amounts in USD") is None


# ---------------------------------------------------------------- declarations


def test_unit_signals():
    assert unit_signal("Income statement (in thousands)") == 1000
    assert unit_signal("Amount ($000s)") == 1000
    assert unit_signal("Amounts in thousands of US dollars") == 1000
    assert unit_signal("(in millions)") == 1_000_000
    assert unit_signal("Revenue 10000 Sales") is None
    assert unit_signal("Profit and Loss") is None


@pytest.mark.parametrize("text", [
    "Income statement, in thousand", "In Thousand", "Amounts in thousand of dollars",  # the singular form
    "Amounts ($K)", "Income statement, amounts in USD, $K", "$K", "$ K", "($ K)",  # $K
    "Sample Co, USD (K)", "usd(k)", "USD ( K )", "Amounts in USD (K)",  # USD (K)
])
def test_the_singular_dollar_k_and_usd_k_forms_declare_thousands(text):
    assert unit_signal(text) == 1000


@pytest.mark.parametrize("text", [
    "K Studio", "Kitchen supplies", "$Kitchen sales", "$Kites", "Revenue (K)", "Kate's Cafe (K)", "Sales 5K", "Parking K",
    "Task K", "USD K", "USD (Kitchen)", "USD (KB)", "in thousandths", "sold in thousand-unit lots", "in thousandfold",
    "Park Avenue Cafe", "OK Corral Diner", "Total Revenue", "$ Kit",
])
def test_an_unrelated_letter_k_never_declares_thousands(text):
    assert unit_signal(text) is None


def test_millions_still_win_and_are_unchanged_by_the_thousand_forms():
    assert unit_signal("in millions") == 1_000_000
    assert unit_signal("$K, in millions") == 1_000_000  # the existing precedence is unchanged
    assert unit_signal("($M)") == 1_000_000 and unit_signal("$ millions") == 1_000_000  # both were already recognised


def test_currency_is_only_taken_from_explicit_declarations():
    assert currency_signal("Amount (USD)") == "USD"
    assert currency_signal("Income statement, amounts in USD") == "USD"
    assert currency_signal("Currency: eur") == "EUR"
    assert currency_signal("Amount (\u20ac)") == "EUR"
    assert currency_signal("CAD Designs Inc (synthetic)") is None  # a name, not a declaration
    assert currency_signal("Amount ($)") is None  # "$" is several currencies


def test_basis_signals():
    assert basis_signal("Accrual Basis Monday, January 15, 2024") == "accrual"
    assert basis_signal("Basis: Cash") == "cash"
    assert basis_signal("Profit and Loss") is None


# ---------------------------------------------------------------- labels


def test_account_codes_are_split_from_names():
    assert split_code("4000 Sales") == ("4000", "Sales")
    assert split_code("6010 \u00b7 Wages") == ("6010", "Wages")
    assert split_code("401k contributions") == (None, "401k contributions")
    assert split_code("4000") == (None, "4000")
    assert label_key("4000 Sales") == "sales"


@pytest.mark.parametrize(
    "label, kind, target",
    [
        ("Sales", "category", Category.REVENUE),
        ("4200 Refunds", "category", Category.REVENUE_ADJUSTMENT),
        ("Cost of Goods Sold (COGS)", "category", Category.COGS),
        ("Interest income", "category", Category.OTHER_INCOME),
        ("Income Tax Expense", "category", Category.TAX),
        ("Gross Profit", "measure", StatedMeasure.GROSS_PROFIT),
        ("Net Operating Income", "measure", StatedMeasure.OPERATING_PROFIT),
        ("Net Income (Loss)", "measure", StatedMeasure.NET_PROFIT),
        ("Payroll", "ambiguous", None),
        ("Sundry", "unknown", None),
        ("EBITDA", "unsupported", None),
        ("Gross margin %", "percent", None),
    ],
)
def test_label_classification(label, kind, target):
    info = classify_label(label)
    assert info.kind == kind and info.target == target


def test_totals_know_what_they_total():
    assert classify_label("Total Income").inner_target is Category.REVENUE
    assert classify_label("Total Cost of Goods Sold").inner_target is Category.COGS
    assert classify_label("Total Expenses").inner_target is Category.OPEX
    payroll = classify_label("Total Payroll Expenses")
    assert payroll.kind == "total" and payroll.inner_key == "payroll expenses" and payroll.inner_target is None
    assert classify_label("Total").inner_key == ""
    assert classify_label("Total Other Income/Expense").kind == "unsupported"


def test_section_headings():
    assert section_heading("Income") is Category.REVENUE
    assert section_heading("Less Cost of Sales") is Category.COGS
    assert section_heading("Expenses") is Category.OPEX
    assert section_heading("Ordinary Income/Expense") == "container"
    assert section_heading("Payroll Expenses") is None


# ---------------------------------------------------------------- fiscal years named by a label, then their end date
# (owner's file 2026-10-12: "FY2023 ended 2023-05-31" was not read, so the whole file was refused)


@pytest.mark.parametrize("text, start, end", [
    ("FY2023 ended 2023-05-31", date(2022, 6, 1), date(2023, 5, 31)),
    ("FY2025 ended 2025-05-31", date(2024, 6, 1), date(2025, 5, 31)),
    ("FY23 ended May 31, 2023", date(2022, 6, 1), date(2023, 5, 31)),
    ("Fiscal year 2024 ended 30 June 2024", date(2023, 7, 1), date(2024, 6, 30)),
    ("FY 2024 ending 2024-12-31", date(2024, 1, 1), date(2024, 12, 31)),
    ("Year 2023 ended 2023-12-31", date(2023, 1, 1), date(2023, 12, 31)),
])
def test_a_fiscal_year_label_before_its_end_date_is_read_from_the_end_date(text, start, end):
    parsed = parse_period(text)
    assert parsed is not None and parsed.kind == "exact" and (parsed.start, parsed.end) == (start, end)


@pytest.mark.parametrize("text", ["FY2023 ended 2023-05-30", "FY2023 ended soon", "FY2023 ended 05/06/2023"])
def test_a_labelled_end_date_that_is_not_a_clear_month_end_is_still_asked_about(text):
    parsed = parse_period(text)
    assert parsed is not None and parsed.kind == "ambiguous"


def test_the_label_alone_is_still_only_a_fiscal_year_with_unknown_months():
    parsed = parse_period("FY2023")
    assert parsed is not None and parsed.kind == "ambiguous"


def test_an_unrecognised_layout_says_how_to_write_the_period_headings():
    from gambit.books_import import ImportOptions, import_statement

    data = b"Line item,Year one,Year two\nRevenue,100,120\nRent,10,12\n"
    result = import_statement(data, ImportOptions(currency="USD", unit_scale=1))
    message = next(i.message for i in result.issues if i.code == "UNRECOGNIZED_LAYOUT")
    assert "2023-06-01 to 2024-05-31" in message and "Year ended 31 May 2024" in message



@pytest.mark.parametrize("text", ["TBC", "tbc", "TBD", "to be confirmed", "pending", "?", "??", "N/A"])
def test_placeholders_mean_not_available_never_zero_and_never_a_refusal(text):
    assert parse_amount_cell(text).kind == "not_available"

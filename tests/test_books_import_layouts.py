"""M4.1 importer: layouts, mapping, questions and validation, checked end to end through the
unchanged gambit.books engine. Expected figures are worked out by hand in the comments.
All data is synthetic.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from pathlib import Path

import pytest

from gambit.books.csv_reader import read_csv
from gambit.books.report import analyze_csv
from gambit.books_import import ImportOptions, ImportStatus, Layout, import_rows, import_statement, options_with_answers

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "books_import"
ENGINE_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "books"
USD = ImportOptions(currency="USD", unit_scale=1)
Y2023 = "P2023-01-01_2023-12-31"
Y2024 = "P2024-01-01_2024-12-31"
ALL_ZERO = frozenset({"revenue_adjustment", "cogs", "other_income", "other_expense", "tax"})


def load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def build(rows: list[list[str]]) -> bytes:
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue().encode("utf-8")


def options(**kwargs) -> ImportOptions:
    return ImportOptions(**{"currency": "USD", "unit_scale": 1, **kwargs})


def engine(result):
    assert result.status is ImportStatus.READY, (result.issues, result.clarifications)
    return analyze_csv(result.canonical_csv)


def minor(analysis, key: str, period: str) -> int | None:
    found = [m for m in analysis.metrics if m.formula_id == f"{key}.v1" and m.period_id == period
             and m.comparison_period_id is None and m.subject is None]
    assert len(found) == 1, (key, period)
    return None if found[0].value is None else found[0].value.minor


def codes(result) -> list[str]:
    return [i.code for i in result.issues]


def question_ids(result) -> set[str]:
    return {q.id for q in result.clarifications}


def blocking_ids(result) -> set[str]:
    return {q.id for q in result.clarifications if q.blocking}


# ---------------------------------------------------------------- 1. the engine's own format


@pytest.mark.parametrize("name", ["valid_period_a.csv", "valid_period_b.csv", "valid_two_periods.csv",
                                  "explicit_zeros.csv", "repeated_lines.csv", "incorrect_totals.csv",
                                  "unsupported_currency.csv", "mismatched_periods.csv"])
def test_existing_gambit_files_pass_through_byte_for_byte(name):
    data = (ENGINE_FIXTURES / name).read_bytes()
    result = import_statement(data)
    assert result.layout is Layout.GAMBIT_LONG and result.status is ImportStatus.READY
    assert result.passthrough and result.canonical_csv == data
    assert "PASSED_THROUGH" in codes(result)
    assert not blocking_ids(result)


def test_gambit_file_with_ambiguous_categories_asks_before_the_engine_refuses():
    data = (ENGINE_FIXTURES / "ambiguous_categories.csv").read_bytes()
    result = import_statement(data)
    assert result.status is ImportStatus.NEEDS_CLARIFICATION and result.canonical_csv is None
    assert blocking_ids(result) == {"category:payroll", "category:other", "category:widgets and gadgets"}
    payroll = next(q for q in result.clarifications if q.id == "category:payroll")
    assert [o.value for o in payroll.options][:2] == ["opex", "cogs"]  # the engine's candidates first
    answered = options_with_answers(None, result.clarifications, {
        "category:payroll": "opex", "category:other": "other_expense", "category:widgets and gadgets": "opex"})
    again = import_statement(data, answered)
    assert again.status is ImportStatus.READY and not again.passthrough
    analysis = engine(again)
    # 60,000 - 0 - 10,000 = 50,000 gross; opex 12,000 + 700 = 12,700; other expense 500; tax 3,000
    assert minor(analysis, "gross_profit", Y2024) == 50_000_00
    assert minor(analysis, "operating_expenses", Y2024) == 12_700_00
    assert minor(analysis, "net_profit", Y2024) is None  # other income is still missing: never assumed zero
    assert "missing:other_income" in question_ids(again)


def test_gambit_file_with_a_missing_category_is_unchanged_unless_the_owner_declares_zero():
    data = (ENGINE_FIXTURES / "missing_values.csv").read_bytes()
    result = import_statement(data)
    assert result.passthrough and "missing:other_expense" in question_ids(result)
    assert not next(q for q in result.clarifications if q.id == "missing:other_expense").blocking
    declared = import_statement(data, ImportOptions(declared_zero_categories={"other_expense"}))
    assert not declared.passthrough
    zero = [r for r in declared.records if r.mapping_basis == "declared_zero"]
    assert len(zero) == 1 and zero[0].amount == "0" and zero[0].source is None
    assert "declared by owner" in zero[0].account


def test_malformed_gambit_file_is_rejected_with_the_engine_code():
    result = import_statement((ENGINE_FIXTURES / "malformed.csv").read_bytes())
    assert result.status is ImportStatus.REJECTED and codes(result) == ["MALFORMED_CSV"]


# ---------------------------------------------------------------- 2. accounting export (one period)


def test_accounting_export_needs_currency_and_units_and_nothing_else():
    result = import_statement(load("accounting_export_single.csv"))
    assert result.layout is Layout.ACCOUNTS_BY_PERIOD and result.status is ImportStatus.NEEDS_CLARIFICATION
    assert blocking_ids(result) == {"currency", "unit_scale"}
    assert result.accounting_basis.value == "accrual" and result.accounting_basis.source == "file"
    (period,) = result.periods
    assert (period.start, period.end, period.source) == (date(2023, 1, 1), date(2023, 12, 31), "preamble")


def test_accounting_export_reproduces_the_hand_calculated_results():
    result = import_statement(load("accounting_export_single.csv"), USD)
    analysis = engine(result)
    assert analysis.result_status.value == "complete" and not analysis.issues
    expected = {
        "total_revenue": 100_000_00,  # 80,000 + 20,000
        "revenue_adjustments": 5_000_00,  # the -5,000 refund line
        "net_revenue": 95_000_00,
        "cost_of_goods_sold": 35_000_00,  # 22,000 + 13,000
        "gross_profit": 60_000_00,
        "operating_expenses": 30_000_00,  # 12,000 + 3,000 + 6,000 + 3,000 + 4,000 + 2,000
        "operating_profit": 30_000_00,
        "other_income": 0, "other_expenses": 0, "tax_expense": 6_000_00,
        "net_profit": 24_000_00,
    }
    for key, value in expected.items():
        assert minor(analysis, key, Y2023) == value, key
    checks = [m for m in analysis.metrics if m.formula_id == "reconciliation_check.v1"]
    assert len(checks) == 9 and all(m.value is True for m in checks)  # every stated total, exactly


def test_accounting_export_lineage_and_mapping():
    result = import_statement(load("accounting_export_single.csv"), USD)
    by_label = {r.account: r for r in result.records}
    wages = by_label["6010 Wages"]
    assert (wages.category, wages.mapping_basis, wages.subcategory) == ("opex", "section", "Payroll Expenses")
    assert wages.source.ref == "B18" and wages.source.text == "12,000.00" and wages.amount == "12000.00"
    assert wages.section == ("Expenses", "Payroll Expenses")
    refund = by_label["4200 Refunds"]
    assert (refund.category, refund.amount, refund.mapping_basis) == ("revenue_adjustment", "-5000.00", "label")
    assert by_label["Total Income"].category == "net_revenue"  # income section holds refunds
    assert by_label["Total Income"].line_role == "stated_subtotal"
    assert by_label["Net Income"].line_role == "stated_total"
    assert "Total Payroll Expenses" not in by_label  # a group subtotal: checked, never added
    assert any(e.ref == "B20" and "checked" in e.reason for e in result.excluded)
    assert result.records[0].engine_line_id == "L00002" and result.records[0].account == "4000 Sales"


# ---------------------------------------------------------------- 3/4. periods in columns, several periods


def test_accounts_by_period_two_years_with_currency_symbols_and_a_total_column():
    result = import_statement(load("accounts_by_period.csv"), ImportOptions(unit_scale=1))
    assert result.currency.value == "USD" and result.currency.source == "file"  # "amounts in USD"
    assert [p.period_id for p in result.periods] == [Y2023, Y2024]
    assert "COLUMN_IGNORED" in codes(result) and "CONFLICTING_TOTAL" not in codes(result)
    analysis = engine(result)
    # 2023: 80,000 + 20,000 - 5,000 = 95,000; -35,000 = 60,000; -30,000 = 30,000; -6,000 = 24,000
    # 2024: 90,000 + 25,000 - 5,500 = 109,500; -41,500 = 68,000; -34,000 = 34,000; +500 - 7,000 = 27,500
    assert [minor(analysis, "net_revenue", p) for p in (Y2023, Y2024)] == [95_000_00, 109_500_00]
    assert [minor(analysis, "gross_profit", p) for p in (Y2023, Y2024)] == [60_000_00, 68_000_00]
    assert [minor(analysis, "net_profit", p) for p in (Y2023, Y2024)] == [24_000_00, 27_500_00]
    change = next(m for m in analysis.metrics if m.formula_id == "revenue_absolute_change.v1")
    assert change.value.minor == 14_500_00
    assert analysis.result_status.value == "complete"
    totals_checked = [e for e in result.excluded if e.reason.startswith("a total across periods")]
    assert len(totals_checked) == 19  # every value row's Total cell equals its two years


def test_periods_by_category_matrix():
    result = import_statement(load("periods_by_category.csv"), USD)
    assert result.layout is Layout.PERIODS_BY_CATEGORY
    analysis = engine(result)
    assert [minor(analysis, "net_profit", p) for p in (Y2023, Y2024)] == [24_000_00, 27_500_00]
    assert minor(analysis, "revenue_adjustments", Y2024) == 5_500_00
    assert len([e for e in result.excluded if "across periods" in e.reason]) == 8


def test_long_variant_with_month_first_dates_and_other_headings():
    result = import_statement(load("long_variant.csv"), ImportOptions(unit_scale=1))
    assert result.layout is Layout.LONG_VARIANT and result.currency.value == "USD"  # "Amount (USD)"
    q1, q2 = "P2024-01-01_2024-03-31", "P2024-04-01_2024-06-30"
    assert [p.period_id for p in result.periods] == [q1, q2]
    analysis = engine(result)
    # Q1: 30,000 - 0 - 9,000 - 4,500 + 25.50 - 10.50 - 3,000 = 13,515.00
    # Q2: 36,000 - 1,000 - 10,800 - 4,700 + 30.00 - 12.25 - 3,500 = 16,017.75
    assert minor(analysis, "net_profit", q1) == 13_515_00
    assert minor(analysis, "net_profit", q2) == 16_017_75


def test_long_variant_with_period_labels():
    data = build([["Period", "Account", "Category", "Amount"],
                  ["Jan 2024", "Sales", "Revenue", "1,000.00"], ["Jan 2024", "Rent", "Operating expenses", "400"],
                  ["Feb 2024", "Sales", "Revenue", "1,200.00"], ["Feb 2024", "Rent", "Operating expenses", "400"]])
    result = import_statement(data, USD)
    assert result.layout is Layout.LONG_VARIANT
    assert [p.period_id for p in result.periods] == ["P2024-01-01_2024-01-31", "P2024-02-01_2024-02-29"]


def test_day_first_dates_are_asked_about_then_used():
    data = build([["Start", "End", "Account", "Category", "Amount"],
                  ["01/02/2024", "01/03/2024", "Sales", "Revenue", "10"]])
    result = import_statement(data, USD)
    assert "dates:order" in blocking_ids(result)
    answered = import_statement(data, options(date_order="DMY"))
    assert [p.period_id for p in answered.periods] == ["P2024-02-01_2024-03-01"]


def test_contradictory_date_orders_are_rejected():
    data = build([["Start", "End", "Account", "Category", "Amount"],
                  ["31/01/2024", "01/31/2024", "Sales", "Revenue", "10"]])
    assert "CONFLICTING_DATE_ORDER" in codes(import_statement(data, USD))


def test_row_based_statement_without_a_header():
    data = build([["Revenue", "100000"], ["Cost of goods sold", "40000"], ["Net income", "60000"]])
    result = import_statement(data, USD)
    assert result.layout is Layout.ACCOUNTS_BY_PERIOD and "period:amount" in blocking_ids(result)
    dated = import_statement(data, options(period_overrides={"amount": (date(2024, 1, 1), date(2024, 12, 31))}))
    assert [p.period_id for p in dated.periods] == [Y2024]
    analysis = engine(dated)
    assert minor(analysis, "total_revenue", Y2024) == 100_000_00


def test_bare_years_need_the_owner_to_confirm_calendar_periods():
    data = build([["", "2023", "2024"], ["Revenue", "100", "120"], ["Refunds", "0", "0"]])
    result = import_statement(data, USD)
    assert "periods:calendar" in blocking_ids(result) and result.canonical_csv is None
    confirmed = import_statement(data, options(calendar_periods=True))
    assert [p.period_id for p in confirmed.periods] == [Y2023, Y2024]
    assert {p.source for p in confirmed.periods} == {"calendar"}
    refused = import_statement(data, options(calendar_periods=False))
    assert {"period:2023", "period:2024"} <= blocking_ids(refused)


def test_fiscal_periods_are_never_guessed():
    result = import_statement(load("ambiguous_labels.csv"), USD)
    assert "periods:fiscal_year_end" in blocking_ids(result) and not result.periods  # asked once for the file


# ---------------------------------------------------------------- 5. currency and negative formats


def test_negative_number_formats_all_mean_the_same_refund():
    for text in ("(500.00)", "-500.00", "500.00-", "\u2212500.00", "($500.00)", "-$500.00"):
        data = build([["", "Jan - Dec 2024"], ["Sales", "10,000.00"], ["Refunds", text]])
        result = import_statement(data, USD)
        refund = next(r for r in result.records if r.account == "Refunds")
        assert refund.amount == "-500.00", text
        assert minor(engine(result), "revenue_adjustments", Y2024) == 500_00


def test_currency_codes_and_symbols():
    data = build([["", "Jan - Dec 2024"], ["Sales", "USD 1,000.00"], ["Refunds", "0"]])
    assert import_statement(data, ImportOptions(unit_scale=1)).currency.value == "USD"
    dollar = build([["", "Jan - Dec 2024"], ["Sales", "$1,000.00"]])
    assert "currency" in blocking_ids(import_statement(dollar, ImportOptions(unit_scale=1)))  # $ is many currencies
    yen = build([["", "Jan - Dec 2024"], ["Sales", "JPY 1,000.00"]])  # GBP and EUR are supported since 2026-10-12
    assert "UNSUPPORTED_CURRENCY" in codes(import_statement(yen, ImportOptions(unit_scale=1)))
    mixed = build([["", "Jan - Dec 2024"], ["Sales", "\u20ac1,000.00"], ["Rent", "\u00a3500"]])
    assert "CONFLICTING_CURRENCY" in codes(import_statement(mixed, ImportOptions(unit_scale=1)))
    assert "CONFLICTING_CURRENCY" in codes(import_statement(dollar, options(currency="EUR")))


def test_declared_thousands_are_scaled_exactly():
    data = build([["Sample Co (in thousands)", ""], ["", "Jan - Dec 2024"], ["Sales", "1,234"], ["Refunds", "0"]])
    result = import_statement(data, ImportOptions(currency="USD"))
    assert result.unit_scale.value == 1000 and result.unit_scale.source == "file"
    assert minor(engine(result), "total_revenue", Y2024) == 1_234_000_00
    assert "CONFLICTING_UNIT_SCALE" in codes(import_statement(data, USD))


def test_amounts_with_more_decimals_than_cents_are_refused_not_rounded():
    data = build([["", "Jan - Dec 2024"], ["Sales", "10.005"]])
    result = import_statement(data, USD)
    assert result.status is ImportStatus.REJECTED and "EXCESS_PRECISION" in codes(result)


# ---------------------------------------------------------------- 6. missing categories


def test_missing_categories_are_asked_about_never_assumed_zero():
    """Without a stated net profit, a category with no lines is asked about, never assumed zero."""
    data = load("missing_categories.csv").replace(b'Net Income,"35,000.00"', b"")
    result = import_statement(data, USD)
    assert result.status is ImportStatus.READY  # the questions are optional
    missing = {q.answer_key for q in result.clarifications if q.kind == "missing_category"}
    assert missing == set(ALL_ZERO)
    assert not any(r.mapping_basis in ("declared_zero", "zero_from_net_profit") for r in result.records)
    analysis = engine(result)
    assert minor(analysis, "total_revenue", Y2024) == 50_000_00
    assert minor(analysis, "net_revenue", Y2024) is None  # refunds unknown, so not 50,000
    assert minor(analysis, "net_profit", Y2024) is None


def test_a_net_income_that_equals_income_minus_expenses_says_there_is_nothing_else():
    """2026-10-12 (owner's spec: zero only when the source explicitly supports it): the statement's own Net Income
    (35,000 = 50,000 - 15,000) shows it has no refunds, cost of goods sold, other income, other expenses or tax."""
    result = import_statement(load("missing_categories.csv"), USD)
    assert not any(q.kind == "missing_category" for q in result.clarifications)
    assert any(i.code == "ZERO_FROM_NET_PROFIT" for i in result.issues)
    analysis = engine(result)
    assert minor(analysis, "net_revenue", Y2024) == 50_000_00
    assert minor(analysis, "net_profit", Y2024) == 35_000_00


def test_declared_zero_categories_complete_the_statement_and_are_labelled():
    result = import_statement(load("missing_categories.csv"), options(declared_zero_categories=ALL_ZERO))
    declared = [r for r in result.records if r.mapping_basis == "declared_zero"]
    assert len(declared) == 5 and all(r.source is None and r.value_state == "explicit_zero" for r in declared)
    assert "DECLARED_ZERO" in codes(result) and not any(q.kind == "missing_category" for q in result.clarifications)
    analysis = engine(result)
    # 50,000 - 0 refunds - 0 COGS = 50,000; - 15,000 opex = 35,000 = stated net income
    assert minor(analysis, "net_profit", Y2024) == 35_000_00
    assert analysis.result_status.value == "complete"


# ---------------------------------------------------------------- 7. ambiguous names


def test_ambiguous_and_unknown_labels_block_until_answered():
    result = import_statement(load("ambiguous_labels.csv"), options(period_overrides={"FY2024": (date(2024, 1, 1), date(2024, 12, 31))}))
    assert blocking_ids(result) == {"category:payroll", "category:sundry"}
    sundry = next(q for q in result.clarifications if q.id == "category:sundry")
    assert sundry.subject == "Sundry" and sundry.locations == ("B4",)
    answered = import_statement(load("ambiguous_labels.csv"), options(
        period_overrides={"FY2024": (date(2024, 1, 1), date(2024, 12, 31))},
        category_overrides={"payroll": "opex", "sundry": "ignore"}))
    assert answered.status is ImportStatus.READY
    assert not any(r.account == "Sundry" for r in answered.records)
    assert any(e.label == "Sundry" and "owner" in e.reason for e in answered.excluded)


def test_a_label_that_contradicts_its_section_is_a_question():
    data = build([["", "Jan - Dec 2024"], ["Expenses", ""], ["Sales", "100"], ["Rent", "50"]])
    result = import_statement(data, USD)
    question = next(q for q in result.clarifications if q.id == "category:sales")
    assert "listed under operating expenses" in question.question
    assert [o.value for o in question.options][:2] == ["revenue", "opex"]


def test_a_category_name_after_its_own_lines_asks_whether_it_is_a_total():
    data = build([["", "Jan - Dec 2024"], ["Revenue", ""], ["Product sales", "800"], ["Service fees", "200"],
                  ["Revenue", "1000"], ["Refunds", "0"]])
    result = import_statement(data, USD)
    assert "row_role:5" in blocking_ids(result)
    as_total = import_statement(data, options(row_roles={5: "subtotal"}))
    analysis = engine(as_total)
    assert minor(analysis, "total_revenue", Y2024) == 1_000_00  # 800 + 200, the 1,000 is only checked
    as_line = import_statement(data, options(row_roles={5: "detail"}))
    assert minor(engine(as_line), "total_revenue", Y2024) == 2_000_00


# ---------------------------------------------------------------- 8. repeated rows and subtotals


def test_repeated_lines_are_summed_and_subtotals_never_added():
    result = import_statement(load("repeated_rows.csv"), options(declared_zero_categories={"revenue_adjustment", "other_income", "other_expense", "tax"}))
    software = [r for r in result.records if r.account == "Software subscription"]
    assert [r.amount for r in software] == ["300.00", "300.00", "450.00"]
    assert all(r.subcategory == "Software" for r in software)
    assert not any(r.account == "Total Software" for r in result.records)
    analysis = engine(result)
    assert minor(analysis, "operating_expenses", Y2024) == 11_050_00  # 300 + 300 + 450 + 10,000
    group = next(m for m in analysis.metrics if m.formula_id == "expense_category_total.v1" and m.subject == "Software (opex)")
    assert group.value.minor == 1_050_00
    assert minor(analysis, "net_profit", Y2024) == 23_950_00  # 40,000 - 5,000 - 11,050


def test_the_same_period_twice_is_rejected():
    data = build([["", "Jan - Dec 2024", "Jan - Dec 2024"], ["Sales", "100", "100"]])
    assert "DUPLICATE_PERIOD" in codes(import_statement(data, USD))


# ---------------------------------------------------------------- 10. conflicting information


def test_a_subtotal_that_contradicts_its_lines_is_rejected():
    result = import_statement(load("conflicting_subtotal.csv"), USD)
    assert result.status is ImportStatus.REJECTED and result.canonical_csv is None
    issue = next(i for i in result.issues if i.code == "CONFLICTING_TOTAL")
    assert "B9" in issue.message and "15500.00" in issue.message and "15000.00" in issue.message


def test_a_total_column_that_contradicts_its_months_is_rejected():
    data = build([["", "Jan 2024", "Feb 2024", "Total"], ["Sales", "100", "200", "301"]])
    result = import_statement(data, USD)
    assert "CONFLICTING_TOTAL" in codes(result) and result.status is ImportStatus.REJECTED


def test_a_title_period_that_contradicts_the_column_heading_is_rejected():
    data = build([["Year ended 31 December 2023", ""], ["", "Jan - Dec 2024"], ["Sales", "100"]])
    assert "CONFLICTING_PERIOD" in codes(import_statement(data, USD))


def test_a_wrong_stated_net_income_is_left_for_the_engine_to_refuse():
    data = build([["", "Jan - Dec 2024"], ["Revenue", "1000"], ["Operating expenses", "400"], ["Net income", "700"]])
    result = import_statement(data, options(declared_zero_categories=ALL_ZERO - {"opex"}))
    analysis = engine(result)  # the importer passes the stated total on; the engine checks it
    assert analysis.result_status.value == "blocked"
    assert "RECONCILIATION_MISMATCH" in [i.error_code for i in analysis.issues]


# ---------------------------------------------------------------- signs, dashes and n/a


def test_costs_written_as_negatives_need_the_owners_answer():
    result = import_statement(load("costs_negative.csv"), USD)
    assert "signs:costs" in blocking_ids(result)
    answered = import_statement(load("costs_negative.csv"), options(
        costs_are_negative=True, declared_zero_categories={"revenue_adjustment", "other_income", "other_expense"}))
    cogs = next(r for r in answered.records if r.category == "cogs")
    assert cogs.amount == "40000" and cogs.source.text == "(40,000)"
    assert any("reversed" in note for note in cogs.notes)
    # 100,000 - 40,000 - 30,000 - 5,000 = 25,000 = the stated net income
    assert minor(engine(answered), "net_profit", Y2024) == 25_000_00


def test_a_positive_cost_contradicts_a_negative_cost_convention():
    data = build([["", "Jan - Dec 2024"], ["Revenue", "1000"], ["Cost of goods sold", "(400)"],
                  ["Operating expenses", "100"]])
    result = import_statement(data, options(costs_are_negative=True))
    assert "SIGN_CONVENTION_MISMATCH" in codes(result)


def test_a_dash_is_asked_about_then_read_as_the_owner_says():
    data = build([["", "Jan - Dec 2024"], ["Sales", "1000"], ["Refunds", "-"]])
    assert "values:dash" in blocking_ids(import_statement(data, USD))
    zero = import_statement(data, options(dash_is_zero=True))
    assert next(r for r in zero.records if r.account == "Refunds").value_state == "explicit_zero"
    missing = import_statement(data, options(dash_is_zero=False))
    refund = next(r for r in missing.records if r.account == "Refunds")
    assert refund.value_state == "blank" and refund.amount == ""


def test_not_available_text_is_kept_as_missing():
    data = build([["", "Jan - Dec 2024"], ["Sales", "1000"], ["Refunds", "n/a"]])
    result = import_statement(data, USD)
    refund = next(r for r in result.records if r.account == "Refunds")
    assert refund.amount == "" and refund.value_state == "blank" and "NOT_AVAILABLE_AS_BLANK" in codes(result)
    assert minor(engine(result), "revenue_adjustments", Y2024) is None


def test_an_account_with_no_values_is_kept_as_missing_not_dropped():
    data = build([["", "Jan - Dec 2024"], ["Expenses", ""], ["Rent", "500"], ["Marketing", ""]])
    result = import_statement(data, USD)
    marketing = next(r for r in result.records if r.account == "Marketing")
    assert marketing.category == "opex" and marketing.value_state == "blank"
    assert minor(engine(result), "operating_expenses", Y2024) is None  # not 500


def test_an_unknown_column_with_numbers_is_a_question_not_dropped():
    data = build([["", "Jan - Dec 2024", "Prior year"], ["Sales", "100", "90"]])
    result = import_statement(data, USD)
    assert "period:prior year" in blocking_ids(result)
    ignored = import_statement(data, options(period_overrides={"Prior year": "ignore"}))
    assert [p.period_id for p in ignored.periods] == [Y2024]
    assert not any(r.source and r.source.column == 3 for r in ignored.records)


def test_parsed_rows_give_the_same_result_as_bytes():
    data = load("accounts_by_period.csv")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8"))))
    from_bytes = import_statement(data, USD)
    from_rows = import_rows(rows, USD)
    assert from_rows.records == from_bytes.records and from_rows.canonical_csv == from_bytes.canonical_csv


# ---------------------------------------------------------------- M3.1 audit regressions


def test_long_variant_total_rows_without_a_line_role_are_stated_not_added():
    data = build([["Start Date", "End Date", "Account", "Category", "Amount"],
                  ["2024-01-01", "2024-12-31", "Product sales", "Revenue", "80000"],
                  ["2024-01-01", "2024-12-31", "Service fees", "Revenue", "20000"],
                  ["2024-01-01", "2024-12-31", "Total revenue", "Revenue", "100000"],
                  ["2024-01-01", "2024-12-31", "Rent", "Operating expenses", "1000"]])
    result = import_statement(data, options(declared_zero_categories=ALL_ZERO))
    total = next(r for r in result.records if r.account == "Total revenue")
    assert (total.line_role, total.mapping_basis) == ("stated_subtotal", "total_label")
    analysis = engine(result)
    assert minor(analysis, "total_revenue", Y2024) == 100_000_00  # 80,000 + 20,000, not 200,000
    checks = [m for m in analysis.metrics if m.formula_id == "reconciliation_check.v1"]
    assert [m.value for m in checks] == [True]  # the stated total is reconciled by the engine


def test_long_variant_total_rows_that_may_be_accounts_are_asked_about():
    rows = [["Start Date", "End Date", "Account", "Category", "Amount"],
            ["2024-01-01", "2024-12-31", "Sales", "Revenue", "5000"],
            ["2024-01-01", "2024-12-31", "Rent", "Operating expenses", "1000"],
            ["2024-01-01", "2024-12-31", "Total Wine purchases", "Operating expenses", "300"]]
    result = import_statement(build(rows), options(declared_zero_categories=ALL_ZERO))
    assert "row_role:4" in blocking_ids(result) and result.canonical_csv is None
    as_line = import_statement(build(rows), options(declared_zero_categories=ALL_ZERO, row_roles={4: "detail"}))
    assert minor(engine(as_line), "operating_expenses", Y2024) == 1_300_00
    as_total = import_statement(build(rows), options(declared_zero_categories=ALL_ZERO, row_roles={4: "subtotal"}))
    assert next(r for r in as_total.records if r.account == "Total Wine purchases").line_role == "stated_subtotal"


def test_a_total_named_account_with_no_other_lines_stays_a_line():
    rows = [["Start Date", "End Date", "Account", "Category", "Amount"],
            ["2024-01-01", "2024-12-31", "Sales", "Revenue", "5000"],
            ["2024-01-01", "2024-12-31", "Total Wine purchases", "Operating expenses", "300"]]
    result = import_statement(build(rows), options(declared_zero_categories=ALL_ZERO))
    assert not any(q.kind == "row_role" for q in result.clarifications)  # nothing it could be totalling
    assert minor(engine(result), "operating_expenses", Y2024) == 300_00


def test_an_explicit_detail_role_on_a_total_row_is_asked_then_kept():
    rows = [["Start Date", "End Date", "Account", "Category", "Amount", "Line role"],
            ["2024-01-01", "2024-12-31", "Product sales", "Revenue", "60", "detail"],
            ["2024-01-01", "2024-12-31", "Service fees", "Revenue", "40", "detail"],
            ["2024-01-01", "2024-12-31", "Total revenue", "Revenue", "100", "detail"]]
    result = import_statement(build(rows), options(declared_zero_categories=ALL_ZERO))
    assert "row_role:4" in blocking_ids(result)  # explicit "detail" is not auto-converted, but asked
    kept = import_statement(build(rows), options(declared_zero_categories=ALL_ZERO, row_roles={4: "detail"}))
    assert next(r for r in kept.records if r.account == "Total revenue").line_role == "detail"
    assert not any(q.kind == "row_role" for q in kept.clarifications)
    assert minor(engine(kept), "total_revenue", Y2024) == 200_00  # the owner confirmed three lines


def test_a_total_cell_that_is_not_an_amount_is_set_aside_and_said_not_a_missing_value():
    """Since 2026-10-14 the file is not rejected: the broken total is set aside (unknown, never zero) and said."""
    data = build([["", "Jan - Dec 2024"], ["Income", ""], ["Sales", "500"], ["Expenses", ""],
                  ["Payroll Expenses", ""], ["Wages", "100"], ["Payroll taxes", "50"],
                  ["Total Payroll Expenses", "#REF!"], ["Rent", "10"]])
    result = import_statement(data, USD)
    assert result.status is not ImportStatus.REJECTED
    issue = next(i for i in result.issues if i.code == "CELL_SET_ASIDE")
    assert not issue.blocking and "B8" in issue.message and "#REF" not in issue.message
    assert "INVALID_AMOUNT" not in codes(result) and "TOTAL_NOT_CHECKED" not in codes(result)


# ---------------------------------------------------------------- native format: "Total ..." rows

NATIVE_HEADER = ["period_start", "period_end", "account", "category", "subcategory", "amount", "currency",
                 "unit_scale", "line_role", "accounting_basis"]


def native(detail_role: str, total_role: str, *, role_column: bool = True, extra: tuple = ()) -> bytes:
    """Revenue 80,000 + 20,000 and operating expenses 6,000 + 4,000, each with a "Total" row."""
    spec = [("Product sales", "Revenue", "80000.00", detail_role), ("Service fees", "Revenue", "20000.00", detail_role),
            ("Total revenue", "Revenue", "100000.00", total_role),
            ("Refunds", "Revenue adjustments", "0.00", detail_role), ("Materials", "Cost of goods sold", "10000.00", detail_role),
            ("Rent", "Operating expenses", "6000.00", detail_role), ("Software", "Operating expenses", "4000.00", detail_role),
            ("Total operating expenses", "Operating expenses", "10000.00", total_role),
            ("Other income", "Other income", "0.00", detail_role), ("Other expenses", "Other expenses", "0.00", detail_role),
            ("Income tax", "Taxes", "2000.00", detail_role), *extra]
    rows = [["2024-01-01", "2024-12-31", a, c, "", amt, "USD", "1", role, "accrual"] for a, c, amt, role in spec]
    header = list(NATIVE_HEADER)
    if not role_column:
        header.remove("line_role")
        rows = [r[:8] + r[9:] for r in rows]
    return build([header] + rows)


def figures(result) -> tuple:
    analysis = engine(result)
    return (analysis.result_status.value, minor(analysis, "total_revenue", Y2024),
            minor(analysis, "operating_expenses", Y2024), minor(analysis, "net_profit", Y2024))


# 100,000 - 0 refunds - 10,000 COGS - 10,000 opex + 0 - 0 - 2,000 tax = 78,000
CORRECT = ("complete", 100_000_00, 10_000_00, 78_000_00)


def test_case_a_explicit_stated_subtotals_pass_through_unchanged():
    data = native("detail", "stated_subtotal")
    result = import_statement(data)
    assert result.passthrough and result.canonical_csv == data
    assert not any(q.kind == "row_role" for q in result.clarifications)
    assert figures(result) == CORRECT


@pytest.mark.parametrize("case, data", [
    ("B blank line roles", native("", "")),
    ("C no line_role column", native("", "", role_column=False)),
    ("E total rows marked detail", native("detail", "detail")),
])
def test_ambiguous_total_rows_block_instead_of_double_counting(case, data):
    result = import_statement(data)
    assert result.status is ImportStatus.NEEDS_CLARIFICATION, case
    assert result.canonical_csv is None and not result.passthrough and result.records == ()
    assert {"row_role:4", "row_role:9"} <= blocking_ids(result)
    question = next(q for q in result.clarifications if q.id == "row_role:4")
    assert question.subject == "Total revenue" and question.answer_field == "row_roles" and question.answer_key == "4"
    assert [o.value for o in question.options] == ["subtotal", "detail"]
    assert question.locations == ("C4",)


@pytest.mark.parametrize("data", [native("", ""), native("", "", role_column=False), native("detail", "detail")])
def test_answering_subtotal_gives_the_correct_figures_and_explicit_roles(data):
    first = import_statement(data)
    answers = {q.id: "subtotal" for q in first.clarifications if q.kind == "row_role"}
    options_ = options_with_answers(None, first.clarifications, answers)
    result = import_statement(data, options_)
    assert result.status is ImportStatus.READY and not result.passthrough
    assert not any(q.kind == "row_role" for q in result.clarifications)  # answered once, never asked again
    roles = {r.account: r.line_role for r in result.records}
    assert roles["Total revenue"] == roles["Total operating expenses"] == "stated_subtotal"
    assert roles["Product sales"] == "detail"
    table = read_csv(result.canonical_csv)  # the role is written into the engine input, not implied
    written = {row.values["account"]: row.values["line_role"] for row in table.rows}
    assert written["Total revenue"] == "stated_subtotal" and written["Rent"] in ("detail", "")
    assert figures(result) == CORRECT
    checks = [m for m in engine(result).metrics if m.formula_id == "reconciliation_check.v1"]
    assert len(checks) == 2 and all(m.value is True for m in checks)  # the engine reconciles both totals


def test_answering_detail_keeps_the_row_as_a_line():
    data = native("", "")
    result = import_statement(data, ImportOptions(row_roles={4: "detail", 9: "detail"}))
    assert result.status is ImportStatus.READY and not any(q.kind == "row_role" for q in result.clarifications)
    assert {r.account: r.line_role for r in result.records}["Total revenue"] == "detail"
    # the owner confirmed every row is a line: 200,000 revenue, 20,000 opex, 168,000 net profit
    assert figures(result) == ("complete", 200_000_00, 20_000_00, 168_000_00)


def test_case_f_a_real_total_named_account_is_never_classified_automatically():
    wine = ("Total Wine purchases", "Operating expenses", "300.00", "")
    data = native("", "stated_subtotal", extra=(wine,))
    result = import_statement(data)
    assert blocking_ids(result) == {"row_role:13"}  # only the wine row is in question
    kept = import_statement(data, ImportOptions(row_roles={13: "detail"}))
    assert {r.account: r.line_role for r in kept.records}["Total Wine purchases"] == "detail"
    # the stated 10,000 opex total no longer matches 6,000 + 4,000 + 300, so the engine refuses it
    analysis = engine(kept)
    assert analysis.result_status.value == "blocked"
    assert "RECONCILIATION_MISMATCH" in [i.error_code for i in analysis.issues]


def test_a_lone_total_named_row_in_native_format_passes_through():
    rows = [NATIVE_HEADER, ["2024-01-01", "2024-12-31", "Total Wine purchases", "Operating expenses", "", "300.00",
                            "USD", "1", "", "accrual"]]
    result = import_statement(build(rows))
    assert result.passthrough and not any(q.kind == "row_role" for q in result.clarifications)


def test_case_d_stated_net_income_with_blank_roles_is_asked_about_first():
    net = ("Net income", "Net income", "78000.00", "stated_total")
    result = import_statement(native("", "", extra=(net,)))
    assert {"row_role:4", "row_role:9"} <= blocking_ids(result) and result.canonical_csv is None
    answered = import_statement(native("", "", extra=(net,)), ImportOptions(row_roles={4: "subtotal", 9: "subtotal"}))
    assert figures(answered) == CORRECT


# ---------------------------------------------------------------- descriptive columns before the line names
# (owner's file 2026-10-12: Company, Data status, Statement, Currency and Unit columns, then "Line item", then one
# column per fiscal year headed "FY2023 ended 2023-05-31". Every line was read as the company's name.)

DESCRIBED = (
    b"Company,Data status,Statement,Currency,Unit,Line item,FY2023 ended 2023-05-31,FY2024 ended 2024-05-31\n"
    b"Sample Co,SYNTHETIC,Profit and loss,USD,dollars,Revenue,48000,51000\n"
    b"Sample Co,SYNTHETIC,Profit and loss,USD,dollars,Cost of goods sold,26400,28050\n"
    b"Sample Co,SYNTHETIC,Profit and loss,USD,dollars,Gross profit,21600,22950\n"
    b"Sample Co,SYNTHETIC,Profit and loss,USD,dollars,Marketing expense,4000,4300\n"
    b"Sample Co,SYNTHETIC,Profit and loss,USD,dollars,Rent,10000,10500\n"
    b"Sample Co,SYNTHETIC,Profit and loss,USD,dollars,Interest expense,250,270\n"
    b"Sample Co,SYNTHETIC,Profit and loss,USD,dollars,Other income,150,120\n"
    b"Sample Co,SYNTHETIC,Profit and loss,USD,dollars,Income tax expense,1500,1600\n"
)


def test_columns_that_say_the_same_on_every_row_describe_the_file_not_the_lines():
    result = import_statement(DESCRIBED, ImportOptions(currency="USD", unit_scale=1))
    assert result.layout is Layout.ACCOUNTS_BY_PERIOD
    labels = {d.label for d in result.mapping}
    assert {"Revenue", "Cost of goods sold", "Marketing expense", "Rent", "Income tax expense"} <= labels
    assert "Sample Co" not in labels
    ignored = {c.header for c in result.columns if c.role == "ignored"}
    assert {"Company", "Data status", "Statement", "Currency", "Unit"} <= ignored
    assert [(p.start, p.end) for p in result.periods] == [(date(2022, 6, 1), date(2023, 5, 31)), (date(2023, 6, 1), date(2024, 5, 31))]


def test_a_single_label_column_and_a_code_column_are_read_as_before():
    plain = b",Jan - Dec 2023\nSales,100\nRent,10\n"
    coded = b"Code,Account,Jan - Dec 2023\n4000,Sales,100\n6100,Rent,10\n"
    for data in (plain, coded):
        labels = {d.label for d in import_statement(data, ImportOptions(currency="USD", unit_scale=1)).mapping}
        assert {"Sales", "Rent"} <= labels, data


def test_a_unit_column_that_says_dollars_means_exact_amounts():
    result = import_statement(DESCRIBED, ImportOptions(currency="USD"))
    assert "unit_scale" not in {q.id for q in result.clarifications}
    assert result.unit_scale.value == 1
    millions = DESCRIBED.replace(b",dollars,", b",millions,")
    assert import_statement(millions, ImportOptions(currency="USD")).unit_scale.value == 1_000_000

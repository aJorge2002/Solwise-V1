"""Phase 3 financial engine: category mapping, normalisation and financial validation."""

from __future__ import annotations

import calendar
from dataclasses import FrozenInstanceError
from datetime import date

import pytest

from books_support import HEADER, PA, PB, build, cents, codes, find, load, money, pnl_rows, row
from gambit.books.contracts import (
    AccountingBasis,
    Category,
    FinancialLine,
    LineRole,
    MappingStatus,
    MetricStatus,
    PeriodType,
    ResultStatus,
    Severity,
    StatedMeasure,
    ValueState,
)
from gambit.books.mapping import classify_period, map_category, parse_unit_scale
from gambit.books.report import analyze_csv
from gambit.books.validate import compare_periods, is_duplicate_import

BASE = dict(
    revenue=10_000_00, adjustments=0, cogs=2_000_00, opex=3_000_00,
    other_income=0, other_expense=0, tax=500_00,
)


def analyze(rows, **build_kwargs):
    return analyze_csv(build(rows, **build_kwargs))


def issue_for(analysis, code):
    matches = [i for i in analysis.issues if i.error_code == code]
    assert matches, f"{code} not reported; got {codes(analysis)}"
    return matches[0]


# ---------------------------------------------------------------- category mapping


@pytest.mark.parametrize(
    "label, category",
    [
        ("Revenue", Category.REVENUE), ("  sales ", Category.REVENUE), ("Gross Revenue", Category.REVENUE),
        ("Refunds and Returns", Category.REVENUE_ADJUSTMENT), ("Contra-Revenue", Category.REVENUE_ADJUSTMENT),
        ("COGS", Category.COGS), ("Cost of Goods Sold", Category.COGS),
        ("Operating Expenses", Category.OPEX), ("SG&A", Category.OPEX),
        ("Other Income", Category.OTHER_INCOME), ("Other Expenses", Category.OTHER_EXPENSE),
        ("Income Taxes", Category.TAX), ("Taxes", Category.TAX),
        ("Net income", StatedMeasure.NET_PROFIT), ("Gross Profit", StatedMeasure.GROSS_PROFIT),
        ("Operating income", StatedMeasure.OPERATING_PROFIT), ("Net sales", StatedMeasure.NET_REVENUE),
    ],
)
def test_known_labels_map_deterministically(label, category):
    mapping = map_category(label)
    assert mapping.category == category and mapping.status is MappingStatus.MAPPED


@pytest.mark.parametrize(
    "label, candidates",
    [("Payroll", {"opex", "cogs"}), ("Other", {"other_income", "other_expense"}),
     ("Expenses", {"opex", "cogs", "other_expense"}), ("Income", {"revenue", "other_income"})],
)
def test_ambiguous_labels_are_suggested_not_assigned(label, candidates):
    mapping = map_category(label)
    assert mapping.category is None and mapping.status is MappingStatus.SUGGESTED
    assert set(mapping.suggestions) == candidates


@pytest.mark.parametrize("label", ["Widgets & Gadgets", "Operating expence", "Revenues (net)", "Misc stuff", ""])
def test_unknown_labels_are_unmapped_with_no_fuzzy_guessing(label):
    mapping = map_category(label)
    assert mapping.category is None and mapping.status is MappingStatus.UNMAPPED


@pytest.mark.parametrize(
    "text, scale",
    [("1", 1), ("units", 1), ("1000", 1000), ("Thousands", 1000), ("1,000", 1000),
     ("millions", 1_000_000), ("1000000", 1_000_000)],
)
def test_declared_unit_scales(text, scale):
    assert parse_unit_scale(text) == scale


@pytest.mark.parametrize("text", ["", "k", "hundreds", "2", "0"])
def test_unit_scale_is_never_guessed(text):
    assert parse_unit_scale(text) is None


@pytest.mark.parametrize(
    "start, end, expected",
    [
        (date(2024, 1, 1), date(2024, 1, 31), PeriodType.MONTH),
        (date(2024, 2, 1), date(2024, 2, 29), PeriodType.MONTH),
        (date(2024, 2, 1), date(2024, 2, 28), PeriodType.OTHER),
        (date(2024, 1, 1), date(2024, 3, 31), PeriodType.QUARTER),
        (date(2024, 2, 1), date(2024, 4, 30), PeriodType.QUARTER),
        (date(2024, 1, 1), date(2024, 12, 31), PeriodType.YEAR),
        (date(2023, 10, 1), date(2024, 9, 30), PeriodType.YEAR),
        (date(2024, 1, 1), date(2024, 6, 30), PeriodType.OTHER),
        (date(2024, 1, 15), date(2024, 2, 14), PeriodType.OTHER),
    ],
)
def test_period_types(start, end, expected):
    assert classify_period(start, end) is expected


# ---------------------------------------------------------------- normalisation


def test_thousands_scale_is_applied_exactly():
    rows = [r[:7] + ["1000"] + r[8:] for r in pnl_rows(**{**BASE, "revenue": 123_450})]
    analysis = analyze(rows)
    assert money(find(analysis, "total_revenue", PB)) == 123_450 * 1000  # $1,234,500.00


def test_excess_precision_is_an_issue_not_a_rounding():
    analysis = analyze([row("Sales", "Revenue", "10.005")])
    assert "EXCESS_PRECISION" in codes(analysis)
    assert analysis.snapshot.lines[0].value_state is ValueState.UNPARSEABLE
    assert analysis.snapshot.lines[0].amount is None
    thousands = analyze([row("Sales", "Revenue", "1.2345678", scale=1000)])
    assert "EXCESS_PRECISION" in codes(thousands)


def test_blank_and_zero_are_kept_distinct():
    analysis = analyze([
        row("Marketing", "Operating expenses", ""),
        row("Rent", "Operating expenses", "0.00"),
        row("Fees", "Operating expenses", "(0.00)"),
        row("Software", "Operating expenses", "12.50"),
    ])
    states = [line.value_state for line in analysis.snapshot.lines]
    assert states == [ValueState.BLANK, ValueState.EXPLICIT_ZERO, ValueState.EXPLICIT_ZERO, ValueState.PRESENT]
    assert analysis.snapshot.lines[0].amount is None
    assert analysis.snapshot.lines[1].amount.minor == 0


def test_parenthetical_negatives_and_signs_are_parsed():
    analysis = analyze([row("Refund", "Revenue adjustments", "(1,000.00)"),
                        row("Refund 2", "Revenue adjustments", "-250.50")])
    assert [line.amount.minor for line in analysis.snapshot.lines] == [-100_000, -25_050]
    assert "AMBIGUOUS_SIGN" not in codes(analysis)  # consistent negative style is accepted


def test_currency_rules():
    assert "UNSUPPORTED_CURRENCY" in codes(analyze([row("Sales", "Revenue", "5.00", currency="JPY")]))
    assert "MISSING_CURRENCY" in codes(analyze([row("Sales", "Revenue", "5.00", currency="")]))
    lower = analyze([row("Sales", "Revenue", "5.00", currency="usd")])
    assert lower.snapshot.currency == "USD" and "UNSUPPORTED_CURRENCY" not in codes(lower)
    mixed = analyze([row("Sales", "Revenue", "5.00"), row("Sales", "Revenue", "5.00", currency="JPY")])
    assert {"MIXED_CURRENCY", "UNSUPPORTED_CURRENCY"} <= set(codes(mixed))
    assert mixed.result_status is ResultStatus.BLOCKED


def test_arbitrary_currency_text_is_never_carried_into_the_snapshot():
    analysis = analyze([row("Sales", "Revenue", "5.00", currency="=HYPERLINK(1)")])
    assert "UNSUPPORTED_CURRENCY" in codes(analysis)
    assert analysis.snapshot.lines[0].currency == ""
    assert "HYPERLINK" not in analysis.issues[0].explanation


def test_a_period_is_never_calculated_without_an_established_currency_or_unit():
    from dataclasses import replace
    from gambit.books.validate import blocked_periods

    snapshot = analyze_csv(load("valid_period_a.csv")).snapshot
    assert blocked_periods(replace(snapshot, currency=None), []) == {PA: ("CURRENCY_NOT_ESTABLISHED",)}
    assert blocked_periods(replace(snapshot, unit_scale=None), []) == {PA: ("UNIT_SCALE_NOT_ESTABLISHED",)}
    assert blocked_periods(snapshot, []) == {}


def test_unit_scale_rules():
    assert "UNKNOWN_UNIT_SCALE" in codes(analyze([row("Sales", "Revenue", "5.00", scale="")]))
    mixed = analyze([row("Sales", "Revenue", "5.00"), row("Sales", "Revenue", "5.00", scale="1000")])
    assert "MIXED_UNIT_SCALE" in codes(mixed)
    assert mixed.snapshot.unit_scale is None and mixed.result_status is ResultStatus.BLOCKED


@pytest.mark.parametrize(
    "start, end, code",
    [("2024-13-01", "2024-12-31", "INVALID_DATE"), ("01/02/2024", "2024-12-31", "INVALID_DATE"),
     ("2024-02-30", "2024-12-31", "INVALID_DATE"), ("2024-01-01", "", "INVALID_DATE"),
     ("2024-12-31", "2024-01-01", "INVALID_PERIOD_BOUNDARY")],
)
def test_invalid_dates_and_boundaries_block_everything(start, end, code):
    good = pnl_rows(**BASE, start="2023-01-01", end="2023-12-31")
    analysis = analyze(good + [row("Sales", "Revenue", "5.00", start=start, end=end)])
    assert code in codes(analysis)
    assert issue_for(analysis, code).period_id is None
    assert set(analysis.blocked) == {p.period_id for p in analysis.snapshot.periods}  # nothing is analysed
    assert find(analysis, "total_revenue", "P2023-01-01_2023-12-31").status is MetricStatus.BLOCKED


def test_text_field_problems():
    assert "MISSING_REQUIRED_VALUE" in codes(analyze([row("", "Revenue", "5.00")]))
    assert "MISSING_REQUIRED_VALUE" in codes(analyze([row("Sales", "", "5.00")]))
    assert "INVALID_CHARACTERS" in codes(analyze([row("Rent\x07", "Operating expenses", "5.00")]))
    assert "INVALID_CHARACTERS" in codes(analyze([row("Rent\u202eevil", "Operating expenses", "5.00")]))
    assert "INVALID_LINE_ROLE" in codes(analyze([row("Sales", "Revenue", "5.00", role="subtotalish")]))
    assert "INVALID_ACCOUNTING_BASIS" in codes(analyze([row("Sales", "Revenue", "5.00", basis="maybe")]))


def test_formula_like_cells_are_inert_text():
    analysis = analyze([row("=cmd|' /C calc'!A0", "Operating expenses", "5.00"),
                        row("@SUM(1+1)", "Revenue", "=1+1")])
    assert analysis.snapshot.lines[0].account_label == "=cmd|' /C calc'!A0"
    assert "INVALID_AMOUNT" in codes(analysis)  # a formula is never evaluated as an amount


def test_account_labels_are_whitespace_normalised_but_original_category_is_kept():
    analysis = analyze([row("  Office \n  rent ", "  operating   EXPENSES ", "5.00")])
    line = analysis.snapshot.lines[0]
    assert line.account_label == "Office rent"
    assert line.original_category_label == "operating EXPENSES"
    assert line.category is Category.OPEX


def test_every_line_keeps_a_traceable_source_reference():
    analysis = analyze_csv(load("valid_period_a.csv"))
    first = analysis.snapshot.lines[0]
    assert (first.line_id, first.source_ref) == ("L00002", "csv:row 2")
    assert len({line.line_id for line in analysis.snapshot.lines}) == len(analysis.snapshot.lines)


# ---------------------------------------------------------------- financial validation


def test_negative_amounts_outside_adjustments_are_ambiguous_and_not_netted():
    rows = pnl_rows(**BASE) + [row("Vendor credit", "Operating expenses", "-100.00")]
    analysis = analyze(rows)
    issue = issue_for(analysis, "AMBIGUOUS_SIGN")
    assert issue.line_id is not None and issue.blocks_calculation
    assert analysis.result_status is ResultStatus.BLOCKED


def test_mixed_sign_revenue_adjustments_are_ambiguous():
    rows = pnl_rows(**BASE) + [row("Refund", "Revenue adjustments", "(50.00)"),
                               row("Discount", "Revenue adjustments", "75.00")]
    assert "AMBIGUOUS_SIGN" in codes(analyze(rows))


def test_result_lines_cannot_be_detail_lines():
    analysis = analyze(pnl_rows(**BASE) + [row("Net income", "Net income", "100.00")])
    assert "STATED_MEASURE_AS_DETAIL" in codes(analysis)


def test_duplicate_source_identity_is_detected_from_explicit_ids_only():
    header = HEADER + ["source_id"]
    dup = analyze(
        [row("Software", "Operating expenses", "10.00") + ["GL-1"],
         row("Hosting", "Operating expenses", "10.00") + ["GL-1"]],
        header=header,
    )
    assert codes(dup).count("DUPLICATE_SOURCE_IDENTITY") == 1
    assert issue_for(dup, "DUPLICATE_SOURCE_IDENTITY").source_ref == "csv:row 3"
    unique = analyze(
        [row("Software", "Operating expenses", "10.00") + ["GL-1"],
         row("Software", "Operating expenses", "10.00") + ["GL-2"]],
        header=header,
    )
    assert "DUPLICATE_SOURCE_IDENTITY" not in codes(unique)


def test_repeated_account_lines_are_legitimate_not_duplicates():
    analysis = analyze_csv(load("repeated_lines.csv"))
    assert not [c for c in codes(analysis) if c.startswith("DUPLICATE")]
    software = [l for l in analysis.snapshot.lines if l.account_label == "Software subscription"]
    assert len(software) == 3 and {l.line_id for l in software} == {"L00005", "L00006", "L00007"}
    assert find(analysis, "operating_expenses").value.minor == 11_050_00  # all three counted


def test_second_stated_total_for_the_same_measure_is_ambiguous():
    rows = pnl_rows(**BASE) + [
        row("Net income", "Net income", "100.00", role="stated_total"),
        row("Net income again", "Net profit", "100.00", role="stated_total"),
    ]
    assert codes(analyze(rows)).count("DUPLICATE_STATED_TOTAL") == 1


def test_conflicting_accounting_basis_in_one_period_blocks_it():
    rows = [row("Sales", "Revenue", "5.00", basis="cash"), row("Rent", "Operating expenses", "1.00", basis="accrual")]
    analysis = analyze(rows)
    assert "CONFLICTING_ACCOUNTING_BASIS" in codes(analysis)
    assert analysis.snapshot.periods[0].accounting_basis is AccountingBasis.UNKNOWN


def test_blank_amount_is_disclosed_but_does_not_block_other_results():
    analysis = analyze(pnl_rows(**BASE) + [row("Marketing", "Operating expenses", "")])
    issue = issue_for(analysis, "BLANK_AMOUNT")
    assert issue.severity is Severity.WARNING and not issue.blocks_calculation
    assert find(analysis, "total_revenue", PB).status is MetricStatus.OK
    assert find(analysis, "operating_expenses", PB).status is MetricStatus.MISSING


def test_unknown_accounting_basis_is_disclosed_never_inferred():
    analysis = analyze(pnl_rows(**BASE, basis=""))
    issue = issue_for(analysis, "ACCOUNTING_BASIS_UNKNOWN")
    assert issue.severity is Severity.INFO
    assert analysis.snapshot.periods[0].accounting_basis is AccountingBasis.UNKNOWN


def test_overlapping_periods_are_flagged_and_not_comparable():
    rows = pnl_rows(**BASE) + pnl_rows(**BASE, start="2024-07-01", end="2024-12-31")
    analysis = analyze(rows)
    assert "OVERLAPPING_PERIODS" in codes(analysis)
    comparability = [m for m in analysis.metrics if m.formula_id.startswith("period_comparability")][0]
    assert comparability.status is MetricStatus.NOT_COMPARABLE


def test_too_many_periods_is_an_error():
    rows: list[list[str]] = []
    for index in range(13):
        year, month = 2023 + index // 12, index % 12 + 1
        last = calendar.monthrange(year, month)[1]
        rows += pnl_rows(**BASE, start=f"{year}-{month:02d}-01", end=f"{year}-{month:02d}-{last:02d}")
    analysis = analyze(rows)
    assert "TOO_MANY_PERIODS" in codes(analysis) and analysis.result_status is ResultStatus.BLOCKED


def test_no_stated_totals_is_disclosed():
    assert "NO_STATED_TOTALS" in codes(analyze(pnl_rows(**BASE)))
    assert "NO_STATED_TOTALS" not in codes(analyze_csv(load("valid_period_a.csv")))


def test_each_issue_carries_the_fields_the_contract_requires():
    analysis = analyze_csv(load("ambiguous_categories.csv"))
    for issue in analysis.issues:
        assert issue.error_code and issue.explanation
        assert isinstance(issue.blocks_confirmation, bool) and isinstance(issue.blocks_calculation, bool)
    ambiguous = issue_for(analysis, "AMBIGUOUS_CATEGORY")
    assert ambiguous.source_ref == "csv:row 5" and ambiguous.period_id == PB
    assert "opex" in ambiguous.explanation and "cogs" in ambiguous.explanation


# ---------------------------------------------------------------- comparability


def _period(start, end, basis=AccountingBasis.ACCRUAL):
    from gambit.books.contracts import ReportingPeriod, period_id_for
    return ReportingPeriod(period_id_for(start, end), start, end, classify_period(start, end), basis)


def test_comparable_periods():
    year_a = _period(date(2023, 1, 1), date(2023, 12, 31))
    year_b = _period(date(2024, 1, 1), date(2024, 12, 31))
    assert compare_periods(year_a, year_b).comparable
    assert compare_periods(year_b, year_a).comparable  # order does not matter
    assert compare_periods(_period(date(2024, 1, 1), date(2024, 1, 31)), _period(date(2024, 2, 1), date(2024, 2, 29))).comparable


@pytest.mark.parametrize(
    "a, b, code",
    [
        (_period(date(2023, 1, 1), date(2023, 12, 31)), _period(date(2024, 1, 1), date(2024, 3, 31)), "PERIOD_TYPE_MISMATCH"),
        (_period(date(2024, 1, 1), date(2024, 12, 31)), _period(date(2024, 7, 1), date(2024, 12, 31)), "OVERLAPPING_PERIODS"),
        (_period(date(2023, 1, 1), date(2023, 12, 31), AccountingBasis.CASH), _period(date(2024, 1, 1), date(2024, 12, 31)), "ACCOUNTING_BASIS_MISMATCH"),
        (_period(date(2023, 1, 1), date(2023, 12, 31), AccountingBasis.UNKNOWN), _period(date(2024, 1, 1), date(2024, 12, 31), AccountingBasis.CASH), "ACCOUNTING_BASIS_MISMATCH"),
        (_period(date(2023, 1, 1), date(2023, 6, 30)), _period(date(2024, 1, 1), date(2024, 5, 31)), "PERIOD_LENGTH_MISMATCH"),
    ],
)
def test_incompatible_periods_are_refused(a, b, code):
    result = compare_periods(a, b)
    assert not result.comparable and result.code == code


def test_two_unknown_bases_compare_with_a_disclosure():
    a = _period(date(2023, 1, 1), date(2023, 12, 31), AccountingBasis.UNKNOWN)
    b = _period(date(2024, 1, 1), date(2024, 12, 31), AccountingBasis.UNKNOWN)
    result = compare_periods(a, b)
    assert result.comparable and "not stated" in result.reason


# ---------------------------------------------------------------- identity and immutability


def test_snapshot_identity_depends_on_content_not_formatting():
    plain = analyze(pnl_rows(**BASE))
    formatted = analyze([r[:5] + [f"${r[5]}"] + r[6:] for r in pnl_rows(**BASE)])
    assert plain.snapshot.content_hash == formatted.snapshot.content_hash
    assert plain.snapshot.snapshot_id == formatted.snapshot.snapshot_id
    assert plain.snapshot.provenance.source_sha256 != formatted.snapshot.provenance.source_sha256
    changed = analyze(pnl_rows(**{**BASE, "revenue": 10_000_01}))
    assert changed.snapshot.content_hash != plain.snapshot.content_hash


def test_duplicate_imports_are_detected_separately_from_duplicate_lines():
    first = analyze(pnl_rows(**BASE)).snapshot
    again = analyze(pnl_rows(**BASE)).snapshot
    other = analyze(pnl_rows(**{**BASE, "tax": 501_00})).snapshot
    assert is_duplicate_import(again, {first.content_hash})
    assert not is_duplicate_import(other, {first.content_hash})


def test_contracts_are_immutable():
    line = analyze(pnl_rows(**BASE)).snapshot.lines[0]
    assert isinstance(line, FinancialLine)
    with pytest.raises((FrozenInstanceError, AttributeError)):
        line.account_label = "changed"  # type: ignore[misc]
    snapshot = analyze(pnl_rows(**BASE)).snapshot
    with pytest.raises((FrozenInstanceError, AttributeError)):
        snapshot.currency = "EUR"  # type: ignore[misc]
    assert isinstance(snapshot.lines, tuple) and isinstance(snapshot.periods, tuple)


def test_line_roles_are_preserved():
    analysis = analyze_csv(load("valid_period_a.csv"))
    roles = {line.line_role for line in analysis.snapshot.lines}
    assert roles == {LineRole.DETAIL, LineRole.STATED_SUBTOTAL, LineRole.STATED_TOTAL}
    assert cents(95_000_00) == "95000.00"

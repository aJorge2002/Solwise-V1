"""Phase 3 financial engine: exact reconciliation of stated totals against detail lines."""

from __future__ import annotations

import pytest

from books_support import PA, PB, build, cents, codes, find, load, pnl_rows, row
from gambit.books.contracts import MetricStatus, ResultStatus
from gambit.books.metrics import trace_lines
from gambit.books.report import analyze_csv

BASE = dict(
    revenue=10_000_00, adjustments=0, cogs=2_000_00, opex=3_000_00,
    other_income=0, other_expense=0, tax=500_00,
)


def stated(account: str, category: str, minor: int | str, role: str = "stated_subtotal") -> list[str]:
    amount = minor if isinstance(minor, str) else cents(minor)
    return row(account, category, amount, role=role)


def checks(analysis):
    return [m for m in analysis.metrics if m.formula_id.startswith("reconciliation_check")]


def analyze(rows):
    return analyze_csv(build(rows))


def test_correct_stated_totals_reconcile_exactly():
    analysis = analyze_csv(load("valid_period_a.csv"))
    results = checks(analysis)
    assert len(results) == 8
    assert all(m.status is MetricStatus.OK and m.value is True for m in results)
    assert "RECONCILIATION_MISMATCH" not in codes(analysis)


def test_stated_totals_are_not_double_counted():
    analysis = analyze_csv(load("valid_period_a.csv"))
    # 80,000 + 20,000 of detail revenue; the stated "Total revenue" line of 100,000 is not added again
    assert find(analysis, "total_revenue", PA).value.minor == 100_000_00
    assert find(analysis, "operating_expenses", PA).value.minor == 30_000_00


@pytest.mark.parametrize("stated_cogs, matches", [(2_000_00, True), (2_000_01, False), (1_999_99, False)])
def test_a_single_cent_decides_the_match(stated_cogs, matches):
    analysis = analyze(pnl_rows(**BASE) + [stated("Total COGS", "Cost of goods sold", stated_cogs)])
    assert ("RECONCILIATION_MISMATCH" not in codes(analysis)) is matches


def test_there_is_no_flat_dollar_tolerance():
    for off_by in (100, 1_00_00):  # one dollar and a hundred dollars
        analysis = analyze(pnl_rows(**BASE) + [stated("Total COGS", "Cost of goods sold", 2_000_00 + off_by)])
        assert "RECONCILIATION_MISMATCH" in codes(analysis)


def test_a_mismatch_blocks_the_period_instead_of_guessing_which_side_is_wrong():
    analysis = analyze(pnl_rows(**BASE) + [stated("Total COGS", "Cost of goods sold", 2_000_01)])
    issue = next(i for i in analysis.issues if i.error_code == "RECONCILIATION_MISMATCH")
    assert issue.blocks_calculation and issue.blocks_confirmation and "$0.01" in issue.explanation
    assert analysis.result_status is ResultStatus.BLOCKED
    net_profit = find(analysis, "net_profit", PB)
    assert net_profit.status is MetricStatus.BLOCKED and net_profit.value is None
    assert find(analysis, "total_revenue", PB).value is None  # nothing is calculated for the period


def test_incorrect_totals_fixture_reports_both_errors_with_source_rows():
    analysis = analyze_csv(load("incorrect_totals.csv"))
    mismatches = [i for i in analysis.issues if i.error_code == "RECONCILIATION_MISMATCH"]
    assert sorted(i.source_ref for i in mismatches) == ["csv:row 14", "csv:row 7"]
    by_row = {i.source_ref: i.explanation for i in mismatches}
    assert "$10,000.01" in by_row["csv:row 7"] and "$10,000.00" in by_row["csv:row 7"]
    assert "$26,500.00" in by_row["csv:row 14"] and "$27,000.00" in by_row["csv:row 14"]
    results = checks(analysis)
    assert sorted(m.status.value for m in results) == ["failed", "failed", "ok", "ok"]
    assert analysis.result_status is ResultStatus.BLOCKED


def test_unrecomputable_totals_are_skipped_and_disclosed_not_failed():
    analysis = analyze_csv(load("missing_values.csv"))
    skipped = [i for i in analysis.issues if i.error_code == "RECONCILIATION_SKIPPED"]
    assert [i.source_ref for i in skipped] == ["csv:row 7"]  # stated COGS, but a COGS line is blank
    assert "RECONCILIATION_MISMATCH" not in codes(analysis)
    statuses = {m.metric_id.rsplit(":", 1)[1]: m.status for m in checks(analysis)}
    assert statuses == {"L00007": MetricStatus.MISSING, "L00010": MetricStatus.OK}


@pytest.mark.parametrize("detail_style, stated_style", [("(500.00)", "500.00"), ("500.00", "(500.00)")])
def test_revenue_adjustments_reconcile_in_either_sign_style(detail_style, stated_style):
    rows = pnl_rows(**BASE) + [
        row("Refund", "Revenue adjustments", detail_style),
        stated("Total adjustments", "Revenue adjustments", stated_style),
    ]
    analysis = analyze(rows)
    assert "RECONCILIATION_MISMATCH" not in codes(analysis)
    assert find(analysis, "revenue_adjustments", PB).value.minor == 500_00


def test_stated_results_are_recomputed_from_detail():
    good = analyze(pnl_rows(**BASE) + [stated("Gross profit", "Gross profit", 8_000_00),
                                       stated("Net income", "Net income", 4_500_00, "stated_total")])
    assert "RECONCILIATION_MISMATCH" not in codes(good) and len(checks(good)) == 2
    bad = analyze(pnl_rows(**BASE) + [stated("Gross profit", "Gross profit", 7_999_99)])
    assert "RECONCILIATION_MISMATCH" in codes(bad)


def test_blank_stated_value_is_disclosed():
    analysis = analyze(pnl_rows(**BASE) + [stated("Total COGS", "Cost of goods sold", "")])
    assert "STATED_VALUE_BLANK" in codes(analysis)
    assert [m.status for m in checks(analysis)] == [MetricStatus.MISSING]
    assert find(analysis, "net_profit", PB).status is MetricStatus.OK  # a blank total never changes the detail


def test_stated_result_without_its_inputs_is_skipped():
    rows = [r for r in pnl_rows(**BASE) if r[3] != "Cost of goods sold"]
    analysis = analyze(rows + [stated("Gross profit", "Gross profit", 8_000_00)])
    assert "RECONCILIATION_SKIPPED" in codes(analysis) and "RECONCILIATION_MISMATCH" not in codes(analysis)


def test_negative_stated_expense_total_is_an_ambiguous_sign():
    analysis = analyze(pnl_rows(**BASE) + [stated("Total COGS", "Cost of goods sold", "(2,000.00)")])
    assert "AMBIGUOUS_SIGN" in codes(analysis)


def test_a_reconciliation_check_cites_the_stated_line_and_the_recomputed_metric():
    analysis = analyze_csv(load("valid_period_a.csv"))
    by_id = {m.metric_id: m for m in analysis.metrics}
    check = next(m for m in checks(analysis) if m.metric_id.endswith(":L00018"))  # Total operating expenses
    assert check.inputs[0] == "line:L00018"
    assert check.inputs[1].startswith("metric:operating_expenses.v1:")
    # the stated line itself plus the five payroll/rent/software/marketing/other detail lines
    assert trace_lines(check.metric_id, by_id) == {"L00018", "L00013", "L00014", "L00015", "L00016", "L00017"}

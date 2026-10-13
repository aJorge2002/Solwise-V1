"""Phase 3 financial engine: deterministic metrics, checked against independent oracles.

Expected values are computed here with plain integers and fractions.Fraction (see
books_support.round_ratio), never by calling the production calculation code. All data is
synthetic.
"""

from __future__ import annotations

import random

import pytest

from books_support import (
    PA, PB, build, cents, find, load, money, pnl_rows, round_ratio, row,
)
from gambit.books.contracts import LineRole, MetricStatus, ValueKind
from gambit.books.metrics import FORMULAS, trace_lines
from gambit.books.report import analyze_csv


def analyze(rows):
    return analyze_csv(build(rows))


def ratio_text(metric) -> str:
    return format(metric.value, "f")


# ---------------------------------------------------------------- the hand-verified reference case


def reference_rows():
    # Gross revenue 100,000; contra-revenue 5,000; COGS 35,000; opex 30,000; other income and
    # other expenses explicitly 0; tax 6,000 (all in cents).
    return pnl_rows(revenue=100_000_00, adjustments=5_000_00, cogs=35_000_00, opex=30_000_00,
                    other_income=0, other_expense=0, tax=6_000_00)


def test_reference_example_matches_hand_calculation():
    analysis = analyze(reference_rows())
    expected = {  # worked by hand: 100,000 - 5,000 = 95,000; - 35,000 = 60,000; - 30,000 = 30,000; - 6,000 = 24,000
        "total_revenue": 100_000_00, "revenue_adjustments": 5_000_00, "net_revenue": 95_000_00,
        "cost_of_goods_sold": 35_000_00, "operating_expenses": 30_000_00, "other_expenses": 0,
        "total_expenses": 65_000_00, "other_income": 0, "tax_expense": 6_000_00,
        "gross_profit": 60_000_00, "operating_profit": 30_000_00, "net_profit": 24_000_00,
    }
    for key, minor in expected.items():
        metric = find(analysis, key, PB)
        assert metric.status is MetricStatus.OK and money(metric) == minor, key
    assert ratio_text(find(analysis, "gross_margin", PB)) == "0.631579"  # 60,000 / 95,000
    assert ratio_text(find(analysis, "operating_margin", PB)) == "0.315789"  # 30,000 / 95,000
    assert ratio_text(find(analysis, "net_margin", PB)) == "0.252632"  # 24,000 / 95,000
    assert ratio_text(find(analysis, "gross_margin", PB)) == round_ratio(60_000_00, 95_000_00)


def test_ratios_keep_their_exact_fraction_alongside_the_rounded_value():
    analysis = analyze(reference_rows())
    assert find(analysis, "gross_margin", PB).exact == (60_000_00, 95_000_00)
    assert find(analysis, "operating_margin", PB).exact == (30_000_00, 95_000_00)
    assert find(analysis, "net_margin", PB).exact == (24_000_00, 95_000_00)
    for metric in analysis.metrics:
        if metric.value_kind is ValueKind.RATIO and metric.status is MetricStatus.OK:
            assert metric.exact is not None and metric.exact[1] > 0
            assert ratio_text(metric) == round_ratio(*metric.exact)
        else:
            assert metric.exact is None, metric.metric_id
    comparison = analyze_csv(load("valid_two_periods.csv"))
    pct = find(comparison, "revenue_percentage_change", PB, earlier=PA)
    assert pct.exact == (109_500_00 - 95_000_00, 95_000_00)


def test_fixture_period_a_equals_the_reference_example_and_period_b_is_hand_checked():
    analysis = analyze_csv(load("valid_two_periods.csv"))
    a = {k: money(find(analysis, k, PA)) for k in ("net_revenue", "gross_profit", "operating_profit", "net_profit")}
    assert a == {"net_revenue": 95_000_00, "gross_profit": 60_000_00, "operating_profit": 30_000_00, "net_profit": 24_000_00}
    # 2024: 115,000 - 5,500 = 109,500; - 41,500 = 68,000; - 34,000 = 34,000; + 500 - 0 - 7,000 = 27,500
    b = {k: money(find(analysis, k, PB)) for k in ("net_revenue", "gross_profit", "operating_profit", "net_profit")}
    assert b == {"net_revenue": 109_500_00, "gross_profit": 68_000_00, "operating_profit": 34_000_00, "net_profit": 27_500_00}
    assert ratio_text(find(analysis, "gross_margin", PB)) == round_ratio(68_000_00, 109_500_00)
    assert ratio_text(find(analysis, "operating_margin", PB)) == round_ratio(34_000_00, 109_500_00)
    assert ratio_text(find(analysis, "net_margin", PB)) == round_ratio(27_500_00, 109_500_00)


def test_period_comparison_is_calculated_for_comparable_periods():
    analysis = analyze_csv(load("valid_two_periods.csv"))
    assert find(analysis, "period_comparability", PB, earlier=PA).value is True
    change = find(analysis, "revenue_absolute_change", PB, earlier=PA)
    assert money(change) == 109_500_00 - 95_000_00
    percentage = find(analysis, "revenue_percentage_change", PB, earlier=PA)
    assert ratio_text(percentage) == round_ratio(14_500_00, 95_000_00) == "0.152632"


def test_expense_totals_contributions_and_category_changes():
    analysis = analyze_csv(load("valid_two_periods.csv"))
    # before tax: COGS + opex + other expenses
    assert money(find(analysis, "total_expenses", PA)) == 35_000_00 + 30_000_00 + 0
    assert money(find(analysis, "total_expenses", PB)) == 41_500_00 + 34_000_00 + 0
    groups_a = {"Materials and supplies (cogs)": 22_000_00, "Fulfilment and shipping (cogs)": 13_000_00,
                "Payroll (opex)": 15_000_00, "Rent (opex)": 6_000_00, "Software (opex)": 3_000_00,
                "Marketing (opex)": 4_000_00, "Other operating (opex)": 2_000_00}
    for subject, amount in groups_a.items():
        assert money(find(analysis, "expense_category_total", PA, subject=subject)) == amount
        share = find(analysis, "expense_category_contribution", PA, subject=subject)
        assert ratio_text(share) == round_ratio(amount, 65_000_00), subject
    groups_b = {"Materials and supplies (cogs)": 27_000_00, "Fulfilment and shipping (cogs)": 14_500_00,
                "Payroll (opex)": 17_000_00, "Rent (opex)": 6_000_00, "Software (opex)": 3_500_00,
                "Marketing (opex)": 5_500_00, "Other operating (opex)": 2_000_00}
    for subject in groups_a:
        change = find(analysis, "expense_category_change", PB, earlier=PA, subject=subject)
        assert money(change) == groups_b[subject] - groups_a[subject], subject


def test_repeated_account_lines_are_all_summed():
    analysis = analyze_csv(load("repeated_lines.csv"))
    software = find(analysis, "expense_category_total", subject="Software (opex)")
    assert money(software) == 300_00 + 300_00 + 450_00
    assert money(find(analysis, "operating_expenses")) == 300_00 + 300_00 + 450_00 + 10_000_00
    # 40,000 - 0 - 5,000 - 11,050 + 0 - 0 - 1,000
    assert money(find(analysis, "net_profit")) == 22_950_00
    share = find(analysis, "expense_category_contribution", subject="Software (opex)")
    assert ratio_text(share) == round_ratio(1_050_00, 5_000_00 + 11_050_00)


# ---------------------------------------------------------------- missing, zero and refusals


def test_explicit_zeros_are_real_values_and_blank_is_not():
    analysis = analyze_csv(load("explicit_zeros.csv"))
    assert money(find(analysis, "cost_of_goods_sold")) == 0
    assert money(find(analysis, "tax_expense")) == 0
    assert money(find(analysis, "gross_profit")) == money(find(analysis, "net_revenue")) == 50_000_00
    assert money(find(analysis, "net_profit")) == 30_000_00
    assert ratio_text(find(analysis, "net_margin")) == round_ratio(30_000_00, 50_000_00) == "0.600000"
    states = {line.account_label: line.value_state.value for line in analysis.snapshot.lines}
    assert states["Direct costs (none: services only)"] == "explicit_zero"


def test_missing_components_make_dependent_results_unavailable_never_zero():
    analysis = analyze_csv(load("missing_values.csv"))
    assert money(find(analysis, "total_revenue", PA)) == 100_000_00
    assert money(find(analysis, "net_revenue", PA)) == 95_000_00
    cogs = find(analysis, "cost_of_goods_sold", PA)
    assert cogs.status is MetricStatus.MISSING and cogs.value is None
    assert "blank" in cogs.reason.lower() and "not zero" in cogs.reason.lower()
    other_expenses = find(analysis, "other_expenses", PA)
    assert other_expenses.status is MetricStatus.MISSING and "not assumed" in other_expenses.reason
    gross = find(analysis, "gross_profit", PA)
    assert gross.status is MetricStatus.MISSING and gross.missing == ("cost_of_goods_sold",)
    net = find(analysis, "net_profit", PA)
    assert net.value is None and net.missing == ("cost_of_goods_sold", "other_expenses")
    assert find(analysis, "net_margin", PA).status is MetricStatus.MISSING
    assert find(analysis, "total_expenses", PA).status is MetricStatus.MISSING
    assert money(find(analysis, "operating_expenses", PA)) == 21_000_00  # what is established is still reported


def test_revenue_is_never_reported_as_profit():
    analysis = analyze(pnl_rows(revenue=50_000_00, adjustments=0, cogs=0, opex=0, other_income=0,
                                other_expense=0, tax=0)[:2])  # revenue only: no costs stated
    assert money(find(analysis, "total_revenue", PB)) == 50_000_00
    for key in ("gross_profit", "operating_profit", "net_profit"):
        assert find(analysis, key, PB).value is None, key


def test_net_profit_depends_on_every_cost_line_and_no_stated_line():
    analysis = analyze_csv(load("valid_period_a.csv"))
    by_id = {m.metric_id: m for m in analysis.metrics}
    net = find(analysis, "net_profit", PA)
    traced = trace_lines(net.metric_id, by_id)
    detail = {line.line_id for line in analysis.snapshot.lines if line.line_role is LineRole.DETAIL}
    assert traced == detail
    categories = {line.category.value for line in analysis.snapshot.lines if line.line_id in traced}
    assert categories == {"revenue", "revenue_adjustment", "cogs", "opex", "other_income", "other_expense", "tax"}


@pytest.mark.parametrize("revenue, adjustments", [(0, 0), (10_000_00, 10_000_00), (10_000_00, 15_000_00)])
def test_margins_need_a_positive_denominator(revenue, adjustments):
    analysis = analyze(pnl_rows(revenue=revenue, adjustments=adjustments, cogs=1_000_00, opex=500_00,
                                other_income=0, other_expense=0, tax=0))
    net_revenue = find(analysis, "net_revenue", PB)
    assert money(net_revenue) == revenue - adjustments  # may be zero or negative, and is reported as such
    for key in ("gross_margin", "operating_margin", "net_margin"):
        margin = find(analysis, key, PB)
        assert margin.status is MetricStatus.INVALID and margin.value is None
        assert "zero or negative" in margin.reason
    assert money(find(analysis, "gross_profit", PB)) == revenue - adjustments - 1_000_00  # still calculated


def test_percentage_change_needs_a_positive_base():
    rows = (pnl_rows(revenue=0, adjustments=0, cogs=0, opex=0, other_income=0, other_expense=0, tax=0,
                     start="2023-01-01", end="2023-12-31")
            + pnl_rows(revenue=10_000_00, adjustments=0, cogs=0, opex=0, other_income=0, other_expense=0, tax=0))
    analysis = analyze(rows)
    assert money(find(analysis, "revenue_absolute_change", PB, earlier=PA)) == 10_000_00
    percentage = find(analysis, "revenue_percentage_change", PB, earlier=PA)
    assert percentage.status is MetricStatus.INVALID and percentage.value is None
    assert "zero or negative" in percentage.reason


def test_zero_total_expenses_make_contributions_invalid():
    analysis = analyze([
        row("Sales", "Revenue", "10.00"), row("Refunds", "Revenue adjustments", "0.00"),
        row("Direct costs", "Cost of goods sold", "0.00"), row("Rent", "Operating expenses", "0.00"),
        row("Other expenses", "Other expenses", "0.00"),
    ])
    share = find(analysis, "expense_category_contribution", subject="Rent (opex)")
    assert share.status is MetricStatus.INVALID and "undefined" in share.reason


def test_incompatible_periods_are_not_compared_or_annualised():
    analysis = analyze_csv(load("mismatched_periods.csv"))
    q1 = "P2024-01-01_2024-03-31"
    comparability = find(analysis, "period_comparability", q1, earlier=PA)
    assert comparability.status is MetricStatus.NOT_COMPARABLE and comparability.value is False
    assert "different lengths" in comparability.reason and "annualise" in comparability.reason
    for key in ("revenue_absolute_change", "revenue_percentage_change"):
        result = find(analysis, key, q1, earlier=PA)
        assert result.status is MetricStatus.NOT_COMPARABLE and result.value is None
    # each period is still analysed on its own: 100,000 - 40,000 - 30,000 - 5,000 and 30,000 - 12,000 - 8,000 - 1,000
    assert money(find(analysis, "net_profit", PA)) == 25_000_00
    assert money(find(analysis, "net_profit", q1)) == 9_000_00
    # nothing was scaled up to a full year (9,000 x 4 = 36,000; 30,000 x 4 = 120,000)
    produced = {m.value.minor for m in analysis.metrics if hasattr(m.value, "minor") and m.value is not None}
    assert not produced & {36_000_00, 120_000_00}


def test_different_accounting_bases_are_not_compared():
    rows = (pnl_rows(revenue=10_000_00, adjustments=0, cogs=0, opex=0, other_income=0, other_expense=0,
                     tax=0, start="2023-01-01", end="2023-12-31", basis="cash")
            + pnl_rows(revenue=12_000_00, adjustments=0, cogs=0, opex=0, other_income=0, other_expense=0,
                       tax=0, basis="accrual"))
    analysis = analyze(rows)
    comparability = find(analysis, "period_comparability", PB, earlier=PA)
    assert comparability.status is MetricStatus.NOT_COMPARABLE and "accounting bases" in comparability.reason
    assert find(analysis, "revenue_absolute_change", PB, earlier=PA).status is MetricStatus.NOT_COMPARABLE


def test_expense_group_present_in_only_one_period_has_no_change_value():
    rows = (pnl_rows(revenue=10_000_00, adjustments=0, cogs=1_000_00, opex=1_000_00, other_income=0,
                     other_expense=0, tax=0, start="2023-01-01", end="2023-12-31")
            + pnl_rows(revenue=10_000_00, adjustments=0, cogs=1_000_00, opex=1_000_00, other_income=0,
                       other_expense=0, tax=0)
            + [row("Marketing", "Operating expenses", "50.00", sub="Marketing")])
    analysis = analyze(rows)
    new_group = find(analysis, "expense_category_change", PB, earlier=PA, subject="Marketing (opex)")
    assert new_group.status is MetricStatus.MISSING and new_group.value is None
    assert "only one of the two periods" in new_group.reason
    unchanged = find(analysis, "expense_category_change", PB, earlier=PA, subject="Operating costs (opex)")
    assert money(unchanged) == 0  # 1,000.00 in both periods


def test_blocked_periods_produce_blocked_results_with_the_reason():
    analysis = analyze_csv(load("ambiguous_categories.csv"))
    for key in ("total_revenue", "net_profit", "gross_margin"):
        metric = find(analysis, key, PB)
        assert metric.status is MetricStatus.BLOCKED and metric.value is None
        assert "AMBIGUOUS_CATEGORY" in metric.reason and "UNMAPPED_CATEGORY" in metric.reason


# ---------------------------------------------------------------- randomised and metamorphic checks


def random_case(rng: random.Random) -> dict[str, int]:
    revenue = rng.randint(0, 500_000_00)
    return dict(
        revenue=revenue, adjustments=rng.randint(0, revenue + 10_000_00),
        cogs=rng.randint(0, 300_000_00), opex=rng.randint(0, 300_000_00),
        other_income=rng.randint(0, 20_000_00), other_expense=rng.randint(0, 20_000_00),
        tax=rng.randint(0, 50_000_00),
    )


def test_random_cases_match_the_integer_and_fraction_oracle():
    rng = random.Random(20240607)
    for _ in range(150):
        v = random_case(rng)
        analysis = analyze(pnl_rows(**v))
        net_revenue = v["revenue"] - v["adjustments"]
        gross = net_revenue - v["cogs"]
        operating = gross - v["opex"]
        net = operating + v["other_income"] - v["other_expense"] - v["tax"]
        assert money(find(analysis, "net_revenue", PB)) == net_revenue
        assert money(find(analysis, "gross_profit", PB)) == gross
        assert money(find(analysis, "operating_profit", PB)) == operating
        assert money(find(analysis, "net_profit", PB)) == net
        assert money(find(analysis, "total_expenses", PB)) == v["cogs"] + v["opex"] + v["other_expense"]
        for key, numerator in (("gross_margin", gross), ("operating_margin", operating), ("net_margin", net)):
            margin = find(analysis, key, PB)
            if net_revenue > 0:
                assert ratio_text(margin) == round_ratio(numerator, net_revenue), v
            else:
                assert margin.status is MetricStatus.INVALID and margin.value is None


def ratios_and_money(analysis):
    return {m.metric_id: (m.status, None if m.value is None else (
        m.value.minor if m.value_kind is ValueKind.MONEY else format(m.value, "f"))) for m in analysis.metrics}


def test_scaling_every_amount_scales_money_and_leaves_ratios_unchanged():
    rng = random.Random(5)
    for _ in range(40):
        v = random_case(rng)
        v = {k: x + 1 for k, x in v.items()}  # keep denominators positive
        small = analyze(pnl_rows(**v))
        large = analyze(pnl_rows(**{k: x * 10 for k, x in v.items()}))
        for key in ("net_revenue", "gross_profit", "operating_profit", "net_profit", "total_expenses"):
            assert money(find(large, key, PB)) == 10 * money(find(small, key, PB))
        for key in ("gross_margin", "operating_margin", "net_margin"):
            small_m, large_m = find(small, key, PB), find(large, key, PB)
            if small_m.status is MetricStatus.OK:
                assert ratio_text(small_m) == ratio_text(large_m)


def test_line_order_and_line_splitting_do_not_change_results():
    rng = random.Random(11)
    v = dict(revenue=90_000_00, adjustments=4_000_00, cogs=30_000_00, opex=20_000_00,
             other_income=1_000_00, other_expense=500_00, tax=5_000_00)
    rows = pnl_rows(**v)
    baseline = ratios_and_money(analyze(rows))
    shuffled = rows[:]
    rng.shuffle(shuffled)
    assert ratios_and_money(analyze(shuffled)) == baseline
    split = [r for r in rows if r[2] != "Operating costs"]
    split += [row("Operating costs", "Operating expenses", cents(12_345_67), sub="Operating costs"),
              row("Operating costs", "Operating expenses", cents(20_000_00 - 12_345_67), sub="Operating costs")]
    split_result = ratios_and_money(analyze(split))
    assert {k: x for k, x in split_result.items() if "reconciliation" not in k} == baseline


def test_declared_unit_scale_gives_the_same_results_as_full_amounts():
    v = dict(revenue=100_000_00, adjustments=5_000_00, cogs=35_000_00, opex=30_000_00,
             other_income=0, other_expense=0, tax=6_000_00)
    full = analyze(pnl_rows(**v))
    in_thousands = analyze([r[:5] + [cents(int(r[5].replace(".", "")) // 1000)] + r[6:7] + ["1000"] + r[8:]
                            for r in pnl_rows(**v)])
    assert ratios_and_money(in_thousands) == ratios_and_money(full)


def test_results_are_deterministic():
    first = analyze_csv(load("valid_two_periods.csv"))
    second = analyze_csv(load("valid_two_periods.csv"))
    assert first.metrics == second.metrics and first.findings == second.findings
    assert first.snapshot.content_hash == second.snapshot.content_hash


def test_every_ok_money_or_ratio_metric_traces_to_source_lines():
    for name in ("valid_two_periods.csv", "repeated_lines.csv", "explicit_zeros.csv", "missing_values.csv",
                 "mismatched_periods.csv"):
        analysis = analyze_csv(load(name))
        by_id = {m.metric_id: m for m in analysis.metrics}
        line_ids = {line.line_id for line in analysis.snapshot.lines}
        for metric in analysis.metrics:
            for ref in metric.inputs:
                kind, _, value = ref.partition(":")
                assert (value in line_ids) if kind == "line" else (value in by_id or kind == "period"), (name, ref)
            if metric.status is MetricStatus.OK and metric.value_kind in (ValueKind.MONEY, ValueKind.RATIO):
                traced = trace_lines(metric.metric_id, by_id)
                assert traced and traced <= line_ids, (name, metric.metric_id)


def test_every_metric_names_a_registered_formula():
    analysis = analyze_csv(load("valid_two_periods.csv"))
    for metric in analysis.metrics:
        key = metric.formula_id.rsplit(".", 1)[0]
        assert key in FORMULAS and FORMULAS[key].formula_id == metric.formula_id
        assert FORMULAS[key].expression

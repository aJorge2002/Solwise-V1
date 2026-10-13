"""Deterministic notable patterns: rules over the engine's own metrics. No AI, no float money."""

from __future__ import annotations

from insights_support import DECLINING, LOSS, NO_COGS, SINGLE_PERIOD, STEADY, report_for

from gambit.books.demo import SAMPLE_CSV
from gambit.insights.patterns import notable_patterns

P23, P24 = "P2023-01-01_2023-12-31", "P2024-01-01_2024-12-31"


def by_rule(patterns):
    out = {}
    for pattern in patterns:
        out.setdefault(pattern.rule, []).append(pattern)
    return out


def test_a_declining_squeezed_business_raises_each_applicable_rule_with_exact_figures():
    patterns = notable_patterns(report_for(DECLINING))
    rules = by_rule(patterns)
    assert set(rules) == {"revenue_decline", "margin_compression", "expenses_outpace_revenue", "expense_group_increase"}
    decline = rules["revenue_decline"][0]
    assert decline.severity == "high"
    assert "fell 10.00%" in decline.text and "$100,000.00" in decline.text and "$90,000.00" in decline.text
    margins = {p.text.split(" fell")[0]: p for p in rules["margin_compression"]}
    assert "Net margin fell from 30.00% to 5.56% (24.44 percentage points)" in margins["Net margin"].text
    assert "Gross margin fell from 60.00% to 50.00% (10.00 percentage points)" in margins["Gross margin"].text
    outpace = rules["expenses_outpace_revenue"][0]
    assert "grew 21.43%" in outpace.text and "net revenue fell 10.00%" in outpace.text
    group = rules["expense_group_increase"]
    assert len(group) == 1 and group[0].text.startswith("Payroll (opex) rose 50.00%")
    assert "$20,000.00" in group[0].text and "$30,000.00" in group[0].text and "35.29%" in group[0].text


def test_every_pattern_cites_real_metrics_of_the_report_and_states_its_rule():
    report = report_for(DECLINING)
    known = {m["id"] for m in report["metrics"]}
    patterns = notable_patterns(report)
    assert patterns
    for pattern in patterns:
        assert pattern.metric_ids and set(pattern.metric_ids) <= known
        assert pattern.rule_text and "not an accounting standard" in pattern.rule_text
        assert pattern.severity in ("high", "medium")


def test_patterns_are_ranked_high_severity_first_with_stable_ids():
    patterns = notable_patterns(report_for(DECLINING))
    severities = [p.severity for p in patterns]
    assert severities == sorted(severities, key=["high", "medium"].index)
    assert [p.id for p in patterns] == [f"N{i:03d}" for i in range(1, len(patterns) + 1)]
    assert notable_patterns(report_for(DECLINING)) == patterns  # deterministic


def test_a_steady_business_and_the_bundled_sample_raise_nothing():
    assert notable_patterns(report_for(STEADY)) == []
    assert notable_patterns(report_for(SAMPLE_CSV.read_bytes())) == []


def test_a_loss_is_flagged_with_the_amount_and_the_swing_from_profit():
    patterns = by_rule(notable_patterns(report_for(LOSS)))
    loss = patterns["net_loss"][0]
    assert loss.severity == "high" and "$10,000.00" in loss.text and "loss" in loss.text
    assert "profit of $40,000.00" in loss.text  # the prior period was profitable


def test_one_period_has_no_comparison_patterns():
    assert notable_patterns(report_for(SINGLE_PERIOD)) == []


def test_missing_inputs_produce_no_pattern_instead_of_a_guess():
    report = report_for(NO_COGS)  # no cost of goods sold: gross profit and margins cannot be calculated
    patterns = notable_patterns(report)
    assert all(p.rule not in ("margin_compression",) for p in patterns)


def test_a_blocked_report_has_no_patterns():
    report = report_for(b"not,a,statement\n1,2,3\n")
    assert notable_patterns(report) == []

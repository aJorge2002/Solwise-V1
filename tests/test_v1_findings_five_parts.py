"""V1 foundation 2A.1: every finding shows five parts: finding, evidence, business impact, next action, uncertainty.

Business impact is money only where the engine already holds the figure (the metric is asserted, never a hard-coded
amount); otherwise it says plainly that the impact in money is not known from this file. A next action is something
to check, never a cause. Synthetic statements only; no AI, no network."""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from insights_support import DECLINING, LOSS, NO_COGS, SINGLE_PERIOD, STEADY, metric, report_for, statement
from test_financial_upload_web import FinEnv, text

from gambit.insights.areas import build_areas
from gambit.insights.patterns import money_text, notable_patterns
from gambit.insights.viewmodel import IMPACT_UNKNOWN, NEXT_ACTIONS, build_dashboard

PATTERN_RULES = {"net_loss", "revenue_decline", "margin_compression", "expenses_outpace_revenue", "expense_group_increase"}
ENGINE_KINDS = {"CALCULATION", "VERIFIED_FACT", "MISSING_INFORMATION", "HYPOTHESIS"}
CAUSE_WORDS = ("because", "caused", "due to", "driven by", "the reason", "as a result of", "led to", "resulted in",
               "is why", "was why")

# A stated total that reconciles, so the engine also writes a VERIFIED_FACT finding; and a period with no stated
# accounting basis, so it writes the note that has no metrics behind it.
WITH_TOTAL = statement(
    (2023, "100000.00", "40000.00", {"Payroll": "20000.00"}),
    (2024, "90000.00", "45000.00", {"Payroll": "30000.00"}),
    extra_rows=("2024-01-01,2024-12-31,Net revenue,Net revenue,,90000.00,USD,1,stated_total,accrual",),
)
NO_BASIS = statement((2024, "104000.00", "41600.00", {"Payroll": "20800.00"})).replace(b",accrual\n", b",\n")
FIXTURES = {"declining": DECLINING, "loss": LOSS, "no_cogs": NO_COGS, "single": SINGLE_PERIOD, "steady": STEADY,
            "with_total": WITH_TOTAL, "no_basis": NO_BASIS}


def dashboards():
    for name, data in FIXTURES.items():
        report = report_for(data)
        yield name, report, build_dashboard(report, notable_patterns(report))


def every_finding():
    for name, report, d in dashboards():
        for f in d["findings"]:
            yield name, report, f


def kind_of(f):
    return f["rule"] if f["kind"] == "pattern" else f["kind"]


def test_the_fixtures_cover_every_pattern_rule_and_every_engine_finding_kind():
    seen = {kind_of(f) for _, _, f in every_finding()}
    assert PATTERN_RULES | ENGINE_KINDS <= seen, (PATTERN_RULES | ENGINE_KINDS) - seen
    assert set(NEXT_ACTIONS) == PATTERN_RULES | ENGINE_KINDS  # one written next action per kind, none unused


def test_every_finding_has_all_five_parts():
    for name, _, f in every_finding():
        where = (name, f["id"], kind_of(f))
        assert f["text"].strip(), where  # 1. finding
        assert f["calculations"] or f["evidence"] or f["evidence_note"], where  # 2. evidence (or why there is none)
        assert f["impact"]["text"].strip(), where  # 3. business impact
        assert f["next_action"].strip(), where  # 4. next action
        assert f["uncertainty"].strip(), where  # 5. uncertainty / limits


def test_money_impact_is_the_engines_own_metric_never_a_new_calculation():
    expected_formula = {"net_loss": "net_profit", "revenue_decline": "revenue_absolute_change",
                        "expense_group_increase": "expense_category_change"}
    checked = set()
    for name, report, f in every_finding():
        impact = f["impact"]
        if impact["money"] is None:
            continue
        held = metric(report, impact["metric_id"])  # the figure must already be in the report
        assert held["status"] == "ok" and held["value_kind"] == "money", (name, f["id"])
        assert impact["money"] == money_text(Decimal(str(held["value"])))
        assert impact["money"] in impact["text"]
        if f["kind"] == "pattern":
            assert held["formula_id"] == expected_formula[f["rule"]] + ".v1", (name, f["rule"])
            assert impact["metric_id"] in [c["metric_id"] for c in f["calculations"]] or f["rule"] != "net_loss"
            checked.add(f["rule"])
        else:
            engine = next(x for x in report["findings"] if x["id"] == f["id"])
            assert impact["metric_id"] in engine["metric_ids"]  # only a figure the finding itself cites
            checked.add(f["kind"])
    assert {"net_loss", "revenue_decline", "expense_group_increase", "CALCULATION", "HYPOTHESIS"} <= checked


def test_a_finding_without_a_money_figure_says_so_and_shows_no_amount():
    no_money = [(name, f) for name, _, f in every_finding() if f["impact"]["money"] is None]
    kinds = {kind_of(f) for _, f in no_money}
    assert {"margin_compression", "expenses_outpace_revenue", "MISSING_INFORMATION", "VERIFIED_FACT"} <= kinds
    for name, f in no_money:
        assert f["impact"]["text"] == IMPACT_UNKNOWN, (name, f["id"])
        assert f["impact"]["metric_id"] is None
        assert not re.search(r"[$£€]|\d", f["impact"]["text"]), (name, f["id"])  # never a made-up 0 or derived figure


def test_the_impact_text_is_plain_about_unknown_money():
    assert "not known from this file" in IMPACT_UNKNOWN and "estimate" in IMPACT_UNKNOWN


@pytest.mark.parametrize("kind", sorted(PATTERN_RULES | ENGINE_KINDS))
def test_next_actions_are_checks_and_never_assert_a_cause(kind):
    action = NEXT_ACTIONS[kind]
    assert action.startswith(("Check ", "Test ")), action
    assert not any(word in action.lower() for word in CAUSE_WORDS), action


def test_uncertainty_keeps_the_rule_and_the_engines_own_limits():
    for name, report, f in every_finding():
        if f["kind"] == "pattern":
            assert "not an accounting standard" in f["uncertainty"], (name, f["id"])
        else:
            engine = next(x for x in report["findings"] if x["id"] == f["id"])
            assert f["uncertainty"] == " ".join(engine["limitations"])


def test_a_finding_with_nothing_behind_it_says_why_instead_of_an_empty_evidence_box():
    found = [f for _, _, f in every_finding() if not f["calculations"] and not f["evidence"]]
    assert found  # the accounting-basis note has no metrics
    for f in found:
        assert "not say" in f["evidence_note"] or "no figures" in f["evidence_note"].lower()


def test_areas_top_findings_from_the_profit_and_loss_carry_the_same_five_parts():
    report = report_for(DECLINING)
    view = build_areas(report, "r1", None, [])
    d = build_dashboard(report, notable_patterns(report))
    by_text = {f["text"]: f for f in d["findings"] if f["kind"] == "pattern"}
    assert view.findings
    for finding in view.findings:
        same = by_text[finding.text]
        assert finding.impact == same["impact"]["text"] and finding.next_action == same["next_action"]
        assert finding.formula == same["uncertainty"]


# ---------------------------------------------------------------- on the page


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def finding_cards(html):
    # 2026-11-17: the top three are open and the rest sit in fold-outs in the same section, so every list counts
    section = html.split('id="fin-findings-title"', 1)[1].split("</section>", 1)[0]
    return [card for block in re.findall(r'<ol class="fin-findings"[^>]*>(.*?)</ol>', section, flags=re.S)
            for card in re.findall(r'<li class="card fin-finding">(.*?)</li>\s*(?=<li class="card fin-finding">|$)', block, flags=re.S)]


def test_the_report_page_shows_the_five_labelled_parts_on_every_finding(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    html = text(alice.get(f"/financials/reports/{report_id}"))
    cards = finding_cards(html)
    report = report_for(DECLINING)
    assert len(cards) == len(build_dashboard(report, notable_patterns(report))["findings"])
    for card in cards:
        for label in ("Finding", "Evidence", "Business impact", "Next action", "Uncertainty and limits"):
            assert f"<dt>{label}</dt>" in card, (label, card[:200])
    change = metric(report, "revenue_absolute_change.v1:P2023-01-01_2023-12-31:P2024-01-01_2024-12-31")
    assert money_text(Decimal(str(change["value"]))) in html  # the engine's change in net revenue, as the impact
    assert IMPACT_UNKNOWN in html
    assert env.model.calls == []  # GET never calls a model


def test_areas_page_shows_impact_and_next_action_for_profit_and_loss_findings(env):
    alice = env.signed_in("alice@test.co")
    env.report_id(env.upload(alice, DECLINING))
    html = text(alice.get("/dashboard?tab=revenue"))   # 2026-10-18: findings live in their area's tab
    top = html.split('<ul class="fin-findings">', 1)[1].split("</ul>", 1)[0]
    assert "<dt>Business impact</dt>" in top and "<dt>Next action</dt>" in top and "<dt>Uncertainty and limits</dt>" in top
    assert env.model.calls == []

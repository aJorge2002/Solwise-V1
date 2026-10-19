"""The exact two-period tools (``insights/analysis.py``) on the owner's 6-month P&L, saved through the real upload route
once per module. Expected figures were checked by hand against the workbook; none is in the code under test."""

from __future__ import annotations

import copy
from decimal import Decimal

import pytest
from test_financial_upload_web import FinEnv
from test_unfamiliar_statements_web import OWNER_ROWS, reports, saved_location, upload
from test_chat_multi_period import workbook
from test_upload_check_web import Clock

from gambit.insights import analysis
from gambit.web.held_uploads import HeldUploads

APRIL, AUGUST, SEPTEMBER = "P2026-04-01_2026-04-30", "P2026-08-01_2026-08-31", "P2026-09-01_2026-09-30"


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    folder = tmp_path_factory.mktemp("analysis")
    env = FinEnv(folder, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    alice = env.signed_in("alice@test.co")
    saved_location(env, alice, upload(env, alice, workbook(), "pnl.xlsx"))
    return reports(folder)[0]


def test_the_bridge_reconciles_to_the_cent_with_the_checked_figures(report):
    bridge = analysis.profit_bridge(analysis.Facts(report), APRIL, SEPTEMBER)
    assert (bridge.outcome.start, bridge.outcome.end, bridge.outcome.change) == (Decimal("3320"), Decimal("-11710"), Decimal("-15030"))
    assert [(p.key, p.start, p.end, p.effect) for p in bridge.parts] == [
        ("net_revenue", Decimal("53700"), Decimal("72500"), Decimal("18800")),
        ("cost_of_goods_sold", Decimal("24300"), Decimal("41500"), Decimal("-17200")),
        ("operating_expenses", Decimal("24440"), Decimal("42480"), Decimal("-18040")),
        ("other_income_less_expenses", Decimal("-140"), Decimal("-230"), Decimal("-90")),
        ("tax_expense", Decimal("1500"), Decimal("0"), Decimal("1500")),
    ]
    assert bridge.status == "reconciled" and bridge.explained == Decimal("-15030") and bridge.difference == 0
    assert all(p.sources for p in bridge.parts) and all(isinstance(p.start, Decimal) for p in bridge.parts)


def test_the_largest_cost_increases_are_individual_lines_with_april_as_the_baseline(report):
    result = analysis.analyse(report, APRIL, SEPTEMBER)
    assert [(c.label, c.start, c.end, c.change) for c in result.ranking] == [
        ("5000 Product cost", Decimal("22200"), Decimal("37000"), Decimal("14800")),
        ("6000 Advertising and marketing", Decimal("6500"), Decimal("19000"), Decimal("12500")),
        ("6010 Fulfillment and outbound shipping", Decimal("4200"), Decimal("7600"), Decimal("3400")),
    ]
    assert [analysis.percent_words(c.percent) for c in result.ranking] == ["+66.67%", "+192.31%", "+80.95%"]
    assert [round(c.percent, 1) for c in result.ranking] == [Decimal("66.7"), Decimal("192.3"), Decimal("81.0")]
    assert all(c.category in analysis.COST_CATEGORIES for c in result.ranking)
    assert [s.where for s in result.ranking[0].sources] == ["row 8 of the file Solwise made from yours",
                                                            "row 138 of the file Solwise made from yours"]


def test_subtotals_totals_and_margins_are_never_line_categories(report):
    labels = {c.label for c in analysis.analyse(report, APRIL, SEPTEMBER).lines}
    assert len(labels) == 20
    assert not {"Net revenue", "Total cost of goods sold", "Gross profit", "Gross margin", "Total operating expenses",
                "Operating profit", "Operating margin", "Profit before income tax", "Net profit / (loss)",
                "Net profit margin"} & labels


def test_a_negative_baseline_gets_no_percentage_and_margins_change_in_exact_points(report):
    result = analysis.analyse(report, APRIL, SEPTEMBER)
    discounts = next(c for c in result.lines if c.label == "4095 Discounts and promotions")
    assert discounts.change == Decimal("-4100") and discounts.percent is None   # -2,400 is not a growth baseline
    gross = next(m for m in result.margins if m.key == "gross_margin")
    assert analysis.ratio_words(gross.start) == "54.75%" and analysis.ratio_words(gross.end) == "42.76%"
    assert analysis.points_words(gross.points) == "-11.99 percentage points"
    assert gross.percent is None   # a margin's change is in points, never a % change


def test_compare_names_the_baseline_and_says_when_a_period_is_not_verified(report):
    facts = analysis.Facts(report)
    revenue = analysis.compare(facts, "net_revenue", AUGUST, SEPTEMBER)
    assert (revenue.change, analysis.percent_words(revenue.percent)) == (Decimal("2900"), "+4.17%")
    unknown = analysis.compare(facts, "net_revenue", AUGUST, "P2026-10-01_2026-10-31", words={AUGUST: "August 2026"})
    assert unknown.change is None and unknown.check == "not verified for P2026-10-01_2026-10-31"


def test_an_unverified_part_makes_the_bridge_incomplete_and_never_reconciled(report):
    partial = copy.deepcopy(report)
    for metric in partial["metrics"]:
        if metric["id"] in (f"tax_expense.v1:{SEPTEMBER}", f"net_profit.v1:{SEPTEMBER}"):
            metric["status"], metric["value"] = "not_calculated", None
    bridge = analysis.profit_bridge(analysis.Facts(partial), APRIL, SEPTEMBER, {SEPTEMBER: "September 2026"})
    assert bridge.status == "incomplete" and bridge.difference is None
    assert bridge.missing == ("Net profit: not verified for September 2026", "Tax expense: not verified for September 2026")
    assert [p.effect for p in bridge.parts[:4]] == [Decimal("18800"), Decimal("-17200"), Decimal("-18040"), Decimal("-90")]
    assert "Reconciled" not in " ".join(analysis.summary_lines(analysis.analyse(partial, APRIL, SEPTEMBER)))


def test_parts_that_do_not_add_up_are_reported_with_the_difference(report):
    wrong = copy.deepcopy(report)
    for metric in wrong["metrics"]:
        if metric["id"] == f"operating_expenses.v1:{SEPTEMBER}":
            metric["value"] = "42480.01"
    bridge = analysis.profit_bridge(analysis.Facts(wrong), APRIL, SEPTEMBER)
    assert bridge.status == "does_not_reconcile" and bridge.difference == Decimal("0.01")


def test_a_stated_subtotal_that_disagrees_with_its_lines_is_a_contradiction(report):
    wrong = copy.deepcopy(report)
    check = next(m for m in wrong["metrics"] if m["id"].startswith(f"reconciliation_check.v1:{SEPTEMBER}")
                 and f"metric:operating_expenses.v1:{SEPTEMBER}" in m["evidence_refs"])
    check["value"] = False
    bridge = analysis.profit_bridge(analysis.Facts(wrong), APRIL, SEPTEMBER)
    assert bridge.status == "does_not_reconcile" and "does not match the lines it should total" in bridge.contradictions[0]


def test_net_interest_is_named_only_when_every_line_is_interest(report):
    renamed = copy.deepcopy(report)
    for line in renamed["provenance_summary"]["lines"].values():
        if line["account"] == "7000 Interest income":
            line["account"] = "7000 Grant income"
    part = analysis.profit_bridge(analysis.Facts(renamed), APRIL, SEPTEMBER).parts[3]
    assert part.label == "Other income less other expenses" and part.effect == Decimal("-90")

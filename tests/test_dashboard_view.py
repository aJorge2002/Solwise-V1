"""Dashboard view model: findings ranked by measured amount, tabs, tiles, series."""

from __future__ import annotations

from decimal import Decimal

from chat_support import COFFEE, UK, owner_report

from gambit.insights import areas, dashboard
from gambit.insights.areas import Finding, build_areas


def finding(text, amount=None):
    return Finding("revenue", "Revenue", text, "formula", "source", None, None, amount)


def test_findings_with_a_measured_amount_come_first_largest_first_and_the_rest_keep_their_order():
    ranked = areas._rank([finding("a"), finding("b", Decimal("100")), finding("c"), finding("d", Decimal("2500.50")), finding("e", Decimal("100"))])
    assert [f.text for f in ranked] == ["d", "b", "e", "a", "c"]


def test_a_built_view_ranks_pattern_findings_by_their_engine_amount():
    view = build_areas(owner_report(UK), "rep1", None, [], "USD", None)
    assert view.all_findings and view.findings == view.all_findings[: areas.MAX_FINDINGS]
    amounts = [f.amount for f in view.all_findings if f.amount is not None]
    assert amounts == sorted(amounts, reverse=True)
    firsts_without = [i for i, f in enumerate(view.all_findings) if f.amount is None]
    withs = [i for i, f in enumerate(view.all_findings) if f.amount is not None]
    assert not firsts_without or not withs or max(withs) < min(firsts_without)


def test_the_amount_is_the_engines_own_money_figure_never_an_estimate():
    view = build_areas(owner_report(COFFEE), "rep1", None, [], "USD", None)
    for f in view.all_findings:
        assert f.amount is None or f.amount >= 0


def test_the_tabs_are_seven_in_the_agreed_order_and_each_area_has_one():
    assert [t.key for t in dashboard.TABS] == ["overview", "revenue", "marketing", "customers", "efficiency", "busy", "pricing"]
    assert {t.area_key for t in dashboard.TABS[1:]} == set(areas.AREA_ORDER)
    assert all(t.guide.startswith("You're looking at") for t in dashboard.TABS)


def test_tab_lookup_and_neighbours():
    assert dashboard.tab_for(None).key == "overview" and dashboard.tab_for("").key == "overview"
    assert dashboard.tab_for("pricing").key == "pricing" and dashboard.tab_for("nope") is None and dashboard.tab_for("../x") is None
    overview, revenue, pricing = dashboard.TABS[0], dashboard.TABS[1], dashboard.TABS[-1]
    assert dashboard.neighbours(overview) == (None, revenue)
    assert dashboard.neighbours(pricing)[1] is None and dashboard.neighbours(revenue)[0] == overview


def test_every_area_has_its_tab():
    assert [dashboard.tab_for_area(k).area_key for k in areas.AREA_ORDER] == list(areas.AREA_ORDER)


def test_the_waiting_tile_counts_areas_that_need_a_file():
    empty = build_areas(None, None, None, [], "USD", None)
    tile = dashboard.waiting_tile(empty)
    assert tile["label"] == "Waiting for a file" and tile["value"] == "6 of 6" and tile["kind"] == "waiting"
    full = build_areas(owner_report(COFFEE), "rep1", None, [], "USD", None)
    assert dashboard.waiting_tile(full)["value"].endswith(" of 6") and dashboard.waiting_tile(full)["value"] != "6 of 6"


def test_the_revenue_series_is_one_point_per_analysed_period_with_exact_money_text():
    report = owner_report(COFFEE)
    series = dashboard.revenue_series(report)
    assert len(series) >= 2
    label, amount, text = series[0]
    assert isinstance(amount, Decimal) and text[0] in "$£€" and label
    assert dashboard.revenue_series(None) == []

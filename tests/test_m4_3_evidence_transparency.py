"""M4.3: financial evidence transparency. Three disclosures, no new calculation and no new recommendation.

1. Reporting units: the scale this report's amounts were read at (exact, thousands, millions), only when the saved report
   reliably records it. When it does not, the page says so and never infers it from the size of the numbers.
2. Report choice: when saved reports share the newest saved time, the owner picks which one is diagnosed. The choice is
   explicit, owner-scoped, business-scoped and not stored; nothing implies one tied report is newer.
3. Known figures: in a partial statement, the amounts the existing engine DID calculate are shown with their periods,
   formulas and source rows, while everything it could not calculate stays "Not available" (never zero).

All data is synthetic; nothing touches a network or a model."""

from __future__ import annotations

import copy
import re
import socket
from decimal import Decimal

import pytest
from insights_support import DECLINING, HEADER, STEADY, report_for
from test_business_diagnosis import SAME, diagnose, diagnosis_page, everything, run_research, same_second, upload
from test_financial_clarification_web import first_upload
from test_financial_unit_scale_web import statement as one_period
from test_financial_upload_web import text
from test_m3_2d_end_to_end import World
from test_m4_2_recommendations import REFUNDS_ROSE, TWO_LINES, allowed_money

from gambit.insights import diagnosis as dx
from gambit.insights.patterns import money_text, notable_patterns
from gambit.insights.viewmodel import build_dashboard, units_disclosure


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def partial_statement() -> bytes:
    """Sales, materials and rent for two years, with NO refunds, other income, other expenses or tax lines. Total revenue,
    cost of goods and rent are independently known; net revenue, profit and margins cannot be calculated."""
    rows = [HEADER]
    for year, sales in ((2023, "65000.00"), (2024, "60000.00")):
        s, e = f"{year}-01-01", f"{year}-12-31"
        rows += [f"{s},{e},Sales,Revenue,Sales,{sales},USD,1,detail,accrual",
                 f"{s},{e},Materials,Cost of goods sold,Materials,12000.00,USD,1,detail,accrual",
                 f"{s},{e},Rent,Operating expenses,Rent,500.00,USD,1,detail,accrual"]
    return ("\n".join(rows) + "\n").encode()


def report_id_of(location: str) -> str:
    return location.rsplit("/", 1)[1]


# ================================================================ reporting units: the core


@pytest.mark.parametrize("scale,name,factor", [(1, "exact amounts", None), (1000, "thousands", "1,000"), (1000000, "millions", "1,000,000")])
def test_the_recorded_scale_is_disclosed_truthfully(scale, name, factor):
    report = report_for(DECLINING)
    report["snapshot"]["unit_scale"] = scale
    units = units_disclosure(report)
    assert units["known"] is True and units["scale"] == scale and units["name"] == name
    assert name in units["text"] and "whole dollars" in units["text"]
    if factor:
        assert f"multiplied by {factor}" in units["text"]
    else:
        assert "no scaling was applied" in units["text"]
    assert "not recorded" not in units["text"]


def test_original_units_are_distinguished_from_the_normalized_figures():
    thousands = units_disclosure({**report_for(DECLINING), "snapshot": {"unit_scale": 1000, "currency": "USD"}})
    assert "your file" in thousands["text"] and "every figure here is in whole dollars" in thousands["text"]
    assert thousands["short"] == "Read as thousands (×1,000)"
    assert units_disclosure({"snapshot": {"unit_scale": 1}})["short"] == "Read as exact amounts"


@pytest.mark.parametrize("snapshot", [None, {}, {"unit_scale": None}, {"unit_scale": 7}, {"unit_scale": True}, {"unit_scale": "1000"},
                                      {"unit_scale": 1000.0}, {"unit_scale": 0}, {"unit_scale": -1000}, "garbage"])
def test_missing_or_unreliable_unit_metadata_is_disclosed_and_never_inferred(snapshot):
    report = report_for(DECLINING)
    if snapshot is None:
        report.pop("snapshot")
    else:
        report["snapshot"] = snapshot
    units = units_disclosure(report)
    assert units["known"] is False and units["scale"] is None
    assert "not recorded" in units["text"] and "does not infer" in units["text"]
    for guess in ("thousands", "millions", "exact", "multiplied"):
        assert guess not in units["text"].lower().replace("does not infer them from the size", "")
    assert units["short"] == "Original units not recorded"


def test_a_missing_report_has_no_units_claim():
    assert units_disclosure(None)["known"] is False


def test_units_reach_the_dashboard_and_each_diagnosis_claim():
    report = report_for(DECLINING)
    report["snapshot"]["unit_scale"] = 1000
    board = build_dashboard(report, notable_patterns(report))
    assert board["units"]["scale"] == 1000
    d = dx.build_diagnosis(business_name="x", report=report, report_id="r", research=None)
    assert d["financial"]["units"]["scale"] == 1000
    assert all("thousands" in f["source"]["units"] for f in d["findings"])  # every financial claim carries its units


def test_disclosing_units_changes_no_figure():
    plain = report_for(DECLINING)
    before = copy.deepcopy(plain)
    d = dx.build_diagnosis(business_name="x", report=plain, report_id="r", research=None)
    assert plain == before and d["findings"][0]["text"].endswith("from $100,000.00 to $90,000.00.")


# ================================================================ reporting units: in the running application


@pytest.mark.parametrize("units,word,figure", [("1", "exact amounts", "$40.00"), ("1000", "thousands", "$40,000.00"),
                                                ("1000000", "millions", "$40,000,000.00")])
def test_the_units_the_amounts_were_read_in_appear_next_to_the_figures(world, units, word, figure):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    done = first_upload(world, alice, one_period(sales="40.00", cogs="15.00", rent="6.00"), units=units,
                        extra={"business_id": biz, "business_label": "Unit books"})
    assert done.status_code == 302
    board = text(alice.get(done.headers["Location"]))
    assert word in board and "Reporting units" in board and figure in board  # the dashboard
    _, page = diagnosis_page(alice, biz)
    assert word in page and figure in page and "whole dollars" in page  # and the diagnosis
    if units != "1":
        assert "multiplied by" in board and "multiplied by" in page


def test_the_page_never_claims_units_it_was_not_given(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    done = first_upload(world, alice, one_period(sales="40.00"), units="1", extra={"business_id": biz})
    board = text(alice.get(done.headers["Location"]))
    assert "thousands" not in board.lower().split("reporting units")[1][:400] and "millions" not in board.lower().split("reporting units")[1][:400]


# ================================================================ report choice: the core


class Saved:
    def __init__(self, report_id, created_at, label="books", generated_at="2026-01-01T00:00:00+00:00"):
        self.report_id, self.created_at, self.business_label, self.generated_at = report_id, created_at, label, generated_at


def test_an_explicit_choice_names_the_chosen_report_and_counts_its_same_time_neighbours():
    reports = [Saved("a1", "2026-04-01T00:00:05+00:00"), Saved("b2", "2026-04-01T00:00:05+00:00"), Saved("c3", "2026-04-01T00:00:01+00:00")]
    choice = dx.choose_report(reports, "b2")
    assert (choice["state"], choice["report_id"], choice["count"], choice["same_time_others"]) == ("chosen", "b2", 3, 1)
    assert dx.choose_report(reports, "c3")["same_time_others"] == 0


@pytest.mark.parametrize("requested", ["zzz", "", "A1", "a1 ", "a1/../b2", None, 5])
def test_a_report_that_is_not_in_the_owners_list_cannot_be_chosen(requested):
    reports = [Saved("a1", "2026-04-01T00:00:05+00:00")]
    assert dx.choose_report(reports, requested) is None


def test_the_tied_entries_carry_what_the_owner_needs_to_tell_them_apart():
    tied = dx.choose_latest_report([Saved("b2", "2026-04-01T00:00:05+00:00", "Books B", "2026-02-02T00:00:00+00:00"),
                                    Saved("a1", "2026-04-01T00:00:05+00:00", "Books A", "2026-01-01T00:00:00+00:00")])["tied"]
    assert [(t["report_id"], t["label"], t["generated_at"]) for t in tied] == [
        ("a1", "Books A", "2026-01-01T00:00:00+00:00"), ("b2", "Books B", "2026-02-02T00:00:00+00:00")]


def test_a_chosen_report_is_labelled_as_chosen_not_as_newest():
    report = report_for(DECLINING, label="Harbor books")
    choice = dx.choose_report([Saved("a1", SAME), Saved("b2", SAME)], "a1")
    d = dx.build_diagnosis(business_name="x", report=report, report_id="a1", research=None, selection=choice)
    note = d["financial"]["selection_note"]
    assert note.startswith("Chosen by you from 2 saved reports") and "did not select it by date" in note
    assert "shares its saved time with 1 other report" in note and "cannot say which of them is newer" in note
    assert "most recent" not in note.lower() and "latest" not in note.lower()


# ================================================================ report choice: in the running application


def two_tied(world, monkeypatch, label_a="Books A", label_b="Books B", data_a=DECLINING, data_b=STEADY):
    same_second(monkeypatch)
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    first = report_id_of(upload(world, alice, biz, data_a, label=label_a))
    second = report_id_of(upload(world, alice, biz, data_b, label=label_b))
    return alice, biz, first, second


def test_a_tie_offers_each_report_as_an_explicit_choice(world, monkeypatch):
    alice, biz, first, second = two_tied(world, monkeypatch)
    _, page = diagnosis_page(alice, biz)
    assert "cannot tell which is newer" in page and "Choose the report to diagnose" in page
    for rid, label in ((first, "Books A"), (second, "Books B")):
        assert f'href="/diagnosis/{biz}?report={rid}"' in page and label in page  # a link to diagnose each, by its existing id
        assert f"/financials/reports/{rid}" in page  # and to open it
    assert "no particular order" in page and page.count("Diagnose this report") == 2
    assert "Choose the report to diagnose in the Financial evidence section" in page and "Open the report you mean" not in page  # seen in the browser: it pointed at the old way
    assert "most recent" not in page.lower() and "latest" not in page.lower() and "Rule-based finding" not in page


def test_choosing_a_report_diagnoses_exactly_that_report_and_says_so(world, monkeypatch):
    alice, biz, first, second = two_tied(world, monkeypatch)
    response = alice.get(f"/diagnosis/{biz}?report={first}")
    assert response.status_code == 200
    page = text(response)
    assert "Books A" in page and "fell 10.00%" in page and "Chosen by you from 2 saved reports" in page
    assert "did not select it by date" in page and "cannot say which of them is newer" in page
    assert "most recent" not in page.lower() and "newest" not in page.lower()  # (the recommendation text says "latest period": that is a period)
    other = text(alice.get(f"/diagnosis/{biz}?report={second}"))
    assert "Books B" in other and "fell 10.00%" not in other and "no issue" in other.lower()  # the other tied report, by itself
    assert f'href="/diagnosis/{biz}"' in page and "Back to the choice of reports" in page  # a way back, to choose the other one


def test_the_choice_is_not_stored_and_does_not_change_the_default(world, monkeypatch):
    alice, biz, first, second = two_tied(world, monkeypatch)
    before = world.books("SELECT id, created_at FROM reports ORDER BY id")
    alice.get(f"/diagnosis/{biz}?report={first}")
    assert world.books("SELECT id, created_at FROM reports ORDER BY id") == before  # nothing was written
    _, page = diagnosis_page(alice, biz)
    assert "cannot tell which is newer" in page  # a plain visit is still a tie: the choice was not remembered


def test_one_owner_cannot_choose_another_owners_report(world, monkeypatch):
    alice, biz, first, second = two_tied(world, monkeypatch)
    bob = world.signed_in("bob@test.co")
    for rid in (first, second):
        response = bob.get(f"/diagnosis/{biz}?report={rid}")
        assert response.status_code == 404
        page = text(response)
        assert "Books A" not in page and "Books B" not in page and "fell 10.00%" not in page and "100000" not in page


def test_a_report_of_another_business_cannot_be_chosen(world, monkeypatch):
    same_second(monkeypatch)
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    other = world.pick(alice, name="Daybreak Gym", typed="Daybreak")
    mine = report_id_of(upload(world, alice, biz, DECLINING, label="Harbor books"))
    theirs = report_id_of(upload(world, alice, other, STEADY, label="Gym books"))
    assert alice.get(f"/diagnosis/{biz}?report={theirs}").status_code == 404  # her own report, but of another business
    assert alice.get(f"/diagnosis/{other}?report={mine}").status_code == 404
    assert alice.get(f"/diagnosis/{biz}?report={mine}").status_code == 200


@pytest.mark.parametrize("bad", ["nope", "../../etc/passwd", "x" * 300, "0" * 32, "a'b", "%00", "a b"])
def test_a_malformed_or_unknown_report_choice_is_a_plain_404(world, bad):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING)
    response = alice.get(f"/diagnosis/{biz}", query_string={"report": bad})
    assert response.status_code == 404 and "Traceback" not in text(response)


def test_signed_out_a_report_choice_goes_to_sign_in_and_shows_nothing(world, monkeypatch):
    alice, biz, first, second = two_tied(world, monkeypatch)
    response = world.app.test_client().get(f"/diagnosis/{biz}?report={first}")
    assert response.status_code == 302 and "/login" in response.headers["Location"]
    assert "Books A" not in text(response)


def test_an_owner_may_also_pick_an_older_saved_report_when_there_is_no_tie(world, monkeypatch):
    stamps = iter(f"2026-04-01T00:00:{n:02d}+00:00" for n in range(0, 40, 5))
    for module in ("service", "sqlite_repository"):
        monkeypatch.setattr(f"gambit.books_store.{module}.utc_now_text", lambda: next(stamps))
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    older = report_id_of(upload(world, alice, biz, DECLINING, label="Older books"))
    upload(world, alice, biz, STEADY, label="Newer books")
    _, default = diagnosis_page(alice, biz)
    assert "Newer books" in default and "Most recently saved of 2 reports" in default
    chosen = text(alice.get(f"/diagnosis/{biz}?report={older}"))
    assert "Older books" in chosen and "Chosen by you" in chosen and "Most recently saved" not in chosen


def test_a_resolved_tie_returns_to_the_normal_default(world, monkeypatch):
    alice, biz, first, second = two_tied(world, monkeypatch)
    csrf = world.csrf(alice)
    alice.post(f"/financials/reports/{first}/delete", data={"csrf": csrf, "scope": "all"})
    _, page = diagnosis_page(alice, biz)
    assert "Books B" in page and "cannot tell which is newer" not in page and "Most recently saved of 1 report" in page


# ================================================================ known figures in a partial statement


def test_the_engine_calculated_figures_are_listed_with_period_formula_and_source():
    d = diagnose(partial_statement())
    assert d["financial"]["state"] == "partial"
    known = {(k["label"], k["period"]): k for k in d["financial"]["known_figures"]}
    revenue = known[("Total revenue (gross)", "2024-01-01 to 2024-12-31")]
    assert revenue["value"] == "$60,000.00" and revenue["metric_id"] == "total_revenue.v1:P2024-01-01_2024-12-31"
    assert revenue["formula"] and "revenue" in revenue["formula"].lower()
    assert revenue["sources"] == [{"source_ref": "csv:row 5", "period": "2024-01-01 to 2024-12-31", "account": "Sales",
                                   "category": "revenue", "amount": "60000.00"}]  # the 2024 Sales row of the file
    assert known[("Total revenue (gross)", "2023-01-01 to 2023-12-31")]["value"] == "$65,000.00"
    assert known[("Cost of goods sold", "2024-01-01 to 2024-12-31")]["value"] == "$12,000.00"
    assert known[("Operating expenses", "2024-01-01 to 2024-12-31")]["value"] == "$500.00"


def test_what_could_not_be_calculated_is_never_listed_as_known_and_never_zero():
    d = diagnose(partial_statement())
    labels = {k["label"] for k in d["financial"]["known_figures"]}
    for unavailable in ("Net revenue", "Gross profit", "Operating profit", "Net profit", "Total expenses", "Revenue adjustments", "Other expenses",
                        "Other income", "Tax expense"):
        assert not any(unavailable.lower() in label.lower() for label in labels), unavailable
    cards = {k["label"]: k for k in d["financial"]["kpis"]}
    for name in ("Net revenue", "Gross profit", "Operating profit", "Net profit"):
        assert cards[name]["available"] is False and cards[name]["display"] == "Not available"
    assert "$0.00" not in everything(d["financial"]["known_figures"]) and "$0.00" not in everything(d["financial"]["kpis"])


def test_every_known_figure_is_the_engines_own_value_and_nothing_is_recalculated():
    report = report_for(partial_statement())
    engine = {m["id"]: m for m in report["metrics"]}
    known = build_dashboard(report, notable_patterns(report))["known_figures"]
    assert known
    for figure in known:
        metric = engine[figure["metric_id"]]
        assert metric["status"] == "ok" and figure["value"] == money_text(Decimal(str(metric["value"])))
    assert {k["value"] for k in known} <= allowed_money(report)  # no figure that the engine or the file did not state


def test_a_complete_report_lists_nothing_extra_in_the_partial_section_and_cards_are_unchanged():
    d = diagnose(DECLINING)
    assert d["financial"]["state"] == "ok"
    board = build_dashboard(report_for(DECLINING), notable_patterns(report_for(DECLINING)))
    assert [k["label"] for k in board["kpis"]] == ["Net revenue", "Total expenses (before tax)", "Gross profit", "Operating profit", "Net profit",
                                                    "Gross margin", "Net margin"]
    assert all(k["available"] for k in board["kpis"])  # the cards already show everything for a complete report


def test_partial_known_figures_do_not_create_findings_or_change_the_verdict():
    d = diagnose(partial_statement())
    assert d["findings"] == [] and d["verdict"]["state"] == "insufficient"  # known amounts are shown, not interpreted
    assert d["next_action"]["kind"] == "complete_statement"


def test_the_partial_dashboard_page_shows_known_figures_beside_the_unavailable_ones(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    location = upload(world, alice, biz, partial_statement())
    board = text(alice.get(location))
    assert "Figures Solwise could calculate" in board and "$60,000.00" in board and "$12,000.00" in board
    # V1 2A: the source row in the owner's terms (no cell recorded for this file, so labelled plainly, never "csv:row")
    assert "row 2 of the file Solwise made from yours" in board and "csv:row" not in board
    assert "2024-01-01 to 2024-12-31" in board and "total_revenue.v1" in board
    assert "Not available" in board and "A category that is not stated is not assumed to be zero" in board
    assert "$0.00" not in board.split("Figures Solwise could calculate")[1].split("</section>")[0]
    assert re.search(r'<div class="fin-table" role="region" tabindex="0" aria-label="[^"]+"><table>', board)  # the wide table scrolls in a reachable, named box (seen at 375 px)


def test_the_partial_diagnosis_page_shows_the_same_known_figures(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, partial_statement())
    _, page = diagnosis_page(alice, biz)
    assert "Figures Solwise could calculate" in page and "$60,000.00" in page and "$12,000.00" in page and "$500.00" in page
    assert "Not available" in page and "not assumed to be zero" in page and "Rule-based finding" not in page


def test_a_complete_report_does_not_show_the_partial_section(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    location = upload(world, alice, biz, DECLINING)
    assert "Figures Solwise could calculate" not in text(alice.get(location))
    _, page = diagnosis_page(alice, biz)
    assert "Figures Solwise could calculate" not in page


def test_known_figures_are_owner_and_business_scoped(world):
    alice, bob = world.signed_in("alice@test.co"), world.signed_in("bob@test.co")
    biz = world.pick(alice)
    other = world.pick(alice, name="Daybreak Gym", typed="Daybreak")
    location = upload(world, alice, biz, partial_statement(), label="Alice partial")
    for client, business in ((bob, biz), (alice, other)):
        _, page = diagnosis_page(client, business)
        assert "Figures Solwise could calculate" not in page and "$60,000.00" not in page and "Alice partial" not in page
    assert alice.get(location).status_code == 200
    assert bob.get(location).status_code == 404  # the report page itself is still alice's alone


# ================================================================ the earlier milestones are unchanged


def test_the_recommendation_and_its_figures_are_unchanged():
    d = diagnose(DECLINING)
    first = d["findings"][0]
    rec = first["recommendation"]
    assert first["rule"] == "revenue_decline" and rec["kind"] == "investigate_sales_breakdown" and rec["cause_established"] is False
    assert rec["measure"]["target"] is None and [b["value"] for b in rec["measure"]["baseline"]] == ["$100,000.00", "$90,000.00"]
    assert first["next_action"] == rec["action"]["headline"] and "before changing anything" in first["next_action"]
    assert d["next_action"]["text"] == first["next_action"]
    assert [f["rule"] for f in d["findings"]] == ["revenue_decline", "margin_compression", "margin_compression",
                                                   "expenses_outpace_revenue", "expense_group_increase"]


def test_the_refund_and_two_line_recommendations_are_unchanged():
    kinds = {name: next(f for f in diagnose(data)["findings"] if f["rule"] == "revenue_decline")["recommendation"]["kind"]
             for name, data in (("refunds", REFUNDS_ROSE), ("two_lines", TWO_LINES))}
    assert kinds == {"refunds": "review_revenue_adjustments", "two_lines": "investigate_sales_breakdown"}


def test_the_research_label_and_citations_survive(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)
    upload(world, alice, biz, DECLINING)
    _, page = diagnosis_page(alice, biz)
    assert "Research source not recorded" in page and "https://harboryoga.test/services" in page and "Recommended next step" in page


def test_the_diagnosis_pages_scroll_every_table_in_a_labelled_region(world, monkeypatch):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, partial_statement())
    _, page = diagnosis_page(alice, biz)
    assert page.count("<table") == page.count('<div class="dx-scroll"') and "Figures Solwise could calculate" in page
    assert re.search(r"Figures Solwise could calculate.*?<div class=\"dx-scroll\" role=\"region\" tabindex=\"0\"", page, re.S)


def only_income_and_tax_missing() -> bytes:
    """Revenue, refunds, materials, rent and other expenses are stated; other income and tax are not. Net revenue, total
    expenses and the expense shares CAN be calculated; profit and margins cannot."""
    rows = [HEADER]
    for year, sales in ((2023, "65000.00"), (2024, "60000.00")):
        s, e = f"{year}-01-01", f"{year}-12-31"
        rows += [f"{s},{e},Sales,Revenue,Sales,{sales},USD,1,detail,accrual", f"{s},{e},Refunds,Revenue adjustments,Refunds,1000.00,USD,1,detail,accrual",
                 f"{s},{e},Materials,Cost of goods sold,Materials,12000.00,USD,1,detail,accrual",
                 f"{s},{e},Rent,Operating expenses,Rent,500.00,USD,1,detail,accrual",
                 f"{s},{e},Bank fees,Other expenses,Bank fees,50.00,USD,1,detail,accrual"]
    return (chr(10).join(rows) + chr(10)).encode()


def test_known_figures_are_amounts_only_and_never_repeat_what_a_summary_card_already_shows():
    d = diagnose(only_income_and_tax_missing())
    assert d["financial"]["state"] == "partial"
    cards = {k["label"]: k for k in d["financial"]["kpis"]}
    assert cards["Net revenue"]["available"] and cards["Total expenses (before tax)"]["available"] and not cards["Net profit"]["available"]
    known = d["financial"]["known_figures"]
    assert known and all(k["value"].startswith("$") and "%" not in k["value"] for k in known)  # amounts, not ratios
    labels = {k["label"] for k in known}
    assert not labels & {"Net revenue", "Total expenses (before tax)", "Gross profit", "Operating profit", "Net profit"}  # the cards show those
    assert "Revenue adjustments" in labels and {k["value"] for k in known if k["label"] == "Revenue adjustments"} == {"$1,000.00"}


def test_figures_of_a_period_that_was_not_analyzed_are_not_listed():
    report = report_for(partial_statement())
    for period in report["reporting_periods"]:
        if period["period_id"].startswith("P2023"):
            period["status"] = "blocked"
    known = build_dashboard(report, notable_patterns(report))["known_figures"]
    assert known and {k["period"] for k in known} == {"2024-01-01 to 2024-12-31"}

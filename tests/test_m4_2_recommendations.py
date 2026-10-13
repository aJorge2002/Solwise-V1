"""M4.2: an actionable recommendation for ONE existing finding, declining net revenue across two valid periods.

The diagnosis already says, with sourced figures, that net revenue fell. This adds what an owner needs next: what the
statement proves, what might explain it (and that none of that is proven), what is not known, the specific next
investigation, and how to tell whether it helped.

The rules the tests hold the feature to:

* every figure comes from the engine's own metrics or the file's own rows (no new money is calculated);
* observed facts and hypotheses are separate, hypotheses are labelled not proven and say what data would test them;
* a cause is never established from a profit-and-loss statement, public research never changes that, and no numerical
  target is invented;
* what Gambit does not hold (monthly sales, products, customers, prices, volumes) is named as data to collect.

All data is synthetic. Nothing here touches a network or an AI model."""

from __future__ import annotations

import copy
import re
import socket
from decimal import Decimal

import pytest
from insights_support import DECLINING, HEADER, STEADY, report_for, statement
from research_support import HOST
from test_business_diagnosis import (
    HARBOR_URL,
    NOT_RECORDED,
    diagnose,
    diagnosis_page,
    everything,
    research_report,
    run_research,
    upload,
)
from test_m3_2d_end_to_end import World

from gambit.insights import diagnosis as dx
from gambit.insights.patterns import money_text


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


# ---------------------------------------------------------------- synthetic statements


def custom_statement(rows: list[tuple[int, str, str, str, str]]) -> bytes:
    """A long-format statement from (year, account, category, subcategory, amount) rows."""
    lines = [HEADER]
    for year, account, category, sub, amount in rows:
        lines.append(f"{year}-01-01,{year}-12-31,{account},{category},{sub},{amount},USD,1,detail,accrual")
    return ("\n".join(lines) + "\n").encode()


def common(year):
    return [(year, "Other income", "Other income", "Other income", "0.00"), (year, "Other expenses", "Other expenses", "Other expenses", "0.00"),
            (year, "Income tax", "Tax", "Income tax", "0.00"), (year, "Materials", "Cost of goods sold", "Materials", "40000.00"),
            (year, "Payroll", "Operating expenses", "Payroll", "20000.00")]


# 2023: Sales 70,000 + Classes 30,000; 2024: Sales 70,000 + Classes 20,000. Net revenue 100,000 -> 90,000; only Classes fell.
TWO_LINES = custom_statement(
    [(2023, "Sales", "Revenue", "Sales", "70000.00"), (2023, "Classes", "Revenue", "Classes", "30000.00"),
     (2023, "Refunds", "Revenue adjustments", "Refunds", "0.00"), *common(2023),
     (2024, "Sales", "Revenue", "Sales", "70000.00"), (2024, "Classes", "Revenue", "Classes", "20000.00"),
     (2024, "Refunds", "Revenue adjustments", "Refunds", "0.00"), *common(2024)])

# Gross sales are the same both years; refunds rose from 0 to 10,000. Net revenue 100,000 -> 90,000 through adjustments only.
REFUNDS_ROSE = custom_statement(
    [(2023, "Sales", "Revenue", "Sales", "100000.00"), (2023, "Refunds", "Revenue adjustments", "Refunds", "0.00"), *common(2023),
     (2024, "Sales", "Revenue", "Sales", "100000.00"), (2024, "Refunds", "Revenue adjustments", "Refunds", "10000.00"), *common(2024)])

FIGURES = re.compile(r"\$[\d,]+\.\d\d|-?\d+(?:\.\d+)?%")


def rec_of(data=DECLINING, **kwargs):
    findings = diagnose(data, **kwargs)["findings"]
    return next(f for f in findings if f["rule"] == "revenue_decline")["recommendation"]


def allowed_money(report):
    """Every money figure the engine or the file itself states: the only ones a recommendation may print."""
    out = set()
    for metric in report["metrics"]:
        if metric["value_kind"] == "money" and metric["status"] == "ok":
            out.add(money_text(Decimal(str(metric["value"]))))
    for line in report["provenance_summary"]["lines"].values():
        if line["amount"] is not None:
            out.add(money_text(Decimal(str(line["amount"]))))
    return out


# ================================================================ what the statement proves


def test_a_ten_percent_revenue_decline_gets_a_sourced_recommendation():
    rec = rec_of(DECLINING)
    assert rec["kind"] == "investigate_sales_breakdown" and rec["cause_established"] is False
    assert rec["where_it_sits"]["state"] == "gross_revenue_fell"
    observed = " ".join(o["text"] for o in rec["observed"])
    assert "Gross revenue" in observed and "$100,000.00" in observed and "$90,000.00" in observed
    assert "2023-01-01 to 2023-12-31" in observed and "2024-01-01 to 2024-12-31" in observed  # each figure names its period
    adjustments = next(o for o in rec["observed"] if "adjustments" in o["text"].lower())
    assert "$0.00" in adjustments["text"] and "unchanged" in adjustments["text"]  # the file states 0.00 for refunds both years
    cited = {c for o in rec["observed"] for c in o["citations"]}
    assert {"total_revenue.v1:P2023-01-01_2023-12-31", "total_revenue.v1:P2024-01-01_2024-12-31",
            "revenue_adjustments.v1:P2024-01-01_2024-12-31"} <= cited  # the engine's own metric ids


def test_the_recommendation_prints_no_figure_the_engine_or_the_file_did_not_state():
    report = report_for(DECLINING, label="Harbor books")
    rec = rec_of(DECLINING)
    printed = set(FIGURES.findall(everything(rec)))
    allowed = allowed_money(report) | {"-10.00%", "10.00%"}
    assert printed and printed <= allowed, printed - allowed


def test_revenue_lines_are_shown_with_their_source_rows_and_only_a_direction():
    rec = rec_of(DECLINING)
    assert rec["revenue_lines"] == [{"account": "Sales", "earlier": "$100,000.00", "later": "$90,000.00", "direction": "fell",
                                     "earlier_ref": "csv:row 2", "later_ref": "csv:row 10"}]
    two = rec_of(TWO_LINES)["revenue_lines"]
    assert {r["account"]: r["direction"] for r in two} == {"Sales": "unchanged", "Classes": "fell"}
    note = " ".join(o["text"] for o in rec_of(TWO_LINES)["observed"])
    assert "1 of 2 revenue lines fell" in note and "Classes" in note
    assert "caused" not in note.lower() and "because" not in note.lower()  # a pointer to where to look, not a cause


def test_a_line_present_in_only_one_period_is_reported_as_such_never_as_zero():
    data = custom_statement(
        [(2023, "Sales", "Revenue", "Sales", "100000.00"), (2023, "Refunds", "Revenue adjustments", "Refunds", "0.00"), *common(2023),
         (2024, "Sales", "Revenue", "Sales", "60000.00"), (2024, "Gift cards", "Revenue", "Gift cards", "30000.00"),
         (2024, "Refunds", "Revenue adjustments", "Refunds", "0.00"), *common(2024)])
    lines = {r["account"]: r for r in rec_of(data)["revenue_lines"]}
    assert lines["Gift cards"]["direction"] == "only in the later period" and lines["Gift cards"]["earlier"] == "not in the file"
    assert "$0.00" not in lines["Gift cards"]["earlier"]


def test_a_line_without_an_amount_is_never_read_as_zero():
    broken = copy.deepcopy(report_for(DECLINING))
    for line in broken["provenance_summary"]["lines"].values():
        if line["account"] == "Sales" and line["period_id"].endswith("2024-12-31"):
            line["amount"] = None
    d = dx.build_diagnosis(business_name="x", report=broken, report_id="r", research=None)
    lines = next(f for f in d["findings"] if f["rule"] == "revenue_decline")["recommendation"]["revenue_lines"]
    assert lines[0]["later"] == "not provided" and lines[0]["direction"] == "cannot be compared"
    assert "$0.00" not in lines[0]["later"] and "not provided" in everything(lines)


# ================================================================ observed facts, separate from hypotheses


def test_hypotheses_are_labelled_not_proven_and_say_what_data_would_test_them():
    rec = rec_of(DECLINING)
    assert len(rec["hypotheses"]) >= 4
    for h in rec["hypotheses"]:
        assert h["status"] == "not proven" and h["gambit_has_data"] is False
        assert h["data_needed"] and h["would_support"]
        assert re.search(r"\b(may|might|could)\b", h["text"])  # phrased as a possibility
    all_hypotheses = " ".join(h["text"] for h in rec["hypotheses"]).lower()
    for dimension in ("fewer", "price", "product", "timing"):
        assert dimension in all_hypotheses
    for claim in ("caused by", "because", "due to", "proves", "proven that", "the reason is", "is the cause"):
        assert claim not in all_hypotheses


def test_no_cause_is_ever_presented_as_established():
    rec = rec_of(DECLINING)
    assert rec["sufficiency"]["corrective_action_supported"] is False and "cause" in rec["sufficiency"]["reason"].lower()
    whole = everything(rec).lower()
    for causal in ("churn", "pricing mistake", "marketing problem", "caused by", "the reason revenue fell", "because customers"):
        assert causal not in whole  # none of these is ever asserted, and the hypotheses are worded without them
    assert all(o["citations"] for o in rec["observed"])  # every observed fact points at its evidence


def test_the_unknowns_name_the_data_gambit_does_not_hold():
    gaps = {g["data"]: g for g in rec_of(DECLINING)["gaps"]}
    for needed in ("Sales by month", "Sales by product or service", "Sales by customer or customer group", "Prices and quantities sold"):
        assert needed in gaps and gaps[needed]["in_statement"] is False  # labelled: Gambit does not have it
    assert gaps["Revenue by line, earlier and later period"]["in_statement"] is True  # what it does have is labelled too


# ================================================================ what to do next, and how to measure it


def test_the_next_investigation_is_specific_and_feasible():
    action = rec_of(DECLINING)["action"]
    steps = " ".join(action["steps"]).lower()
    assert len(action["steps"]) >= 3 and action["headline"]
    for part in ("month", "product or service", "customer"):
        assert part in steps
    assert "do not change prices" in steps or "before changing anything" in steps  # no fix is prescribed before the cause is known
    assert any("Solwise does not have" in item for item in action["data_to_collect"]) and len(action["data_to_collect"]) >= 3


def test_success_is_measurable_without_inventing_a_target():
    measure = rec_of(DECLINING)["measure"]
    assert measure["target"] is None
    assert [(b["label"], b["value"], b["period"]) for b in measure["baseline"]] == [
        ("Net revenue", "$100,000.00", "2023-01-01 to 2023-12-31"), ("Net revenue", "$90,000.00", "2024-01-01 to 2024-12-31")]
    text = (measure["success"] + " " + measure["follow_up"]).lower()
    assert "next period" in text and "same" in text  # measured against the same basis, next period
    assert "name the" in text or "can name" in text  # the investigation's own success test
    for invented in ("target", "goal of", "aim for", "at least", "increase by", "grow by", "recover", "return to"):
        assert invented not in text
    printed = set(FIGURES.findall(measure["success"] + " " + measure["follow_up"]))
    assert printed <= {b["value"] for b in measure["baseline"]}  # the only numbers are the two stated baselines


# ================================================================ other shapes of the same finding


def test_when_refunds_account_for_the_decline_the_investigation_moves_to_the_refund_lines():
    rec = rec_of(REFUNDS_ROSE)
    assert rec["kind"] == "review_revenue_adjustments" and rec["where_it_sits"]["state"] == "adjustments_rose"
    observed = " ".join(o["text"] for o in rec["observed"])
    assert "$100,000.00" in observed and "$10,000.00" in observed and "unchanged" in observed.lower()  # gross sales unchanged; adjustments rose
    assert "No revenue line fell (Sales unchanged)." in observed and "0 of 1" not in observed  # seen in the browser: it read "The other: Sales"
    steps = " ".join(rec["action"]["steps"]).lower()
    assert "refund" in steps and "reason" in steps
    assert all(h["status"] == "not proven" for h in rec["hypotheses"]) and rec["cause_established"] is False
    missing = {g["data"] for g in rec["gaps"] if g["in_statement"] is False}
    assert "Refund entries with date, amount and reason" in missing and "Sales by month" not in missing  # asks for the refunds, not sales detail


def test_when_the_revenue_split_cannot_be_read_the_missing_data_is_requested_not_a_fix_prescribed():
    report = report_for(DECLINING)
    broken = copy.deepcopy(report)
    for metric in broken["metrics"]:
        if metric["id"].startswith(("total_revenue", "revenue_adjustments")):
            metric.update(status="insufficient_data", value=None)
    d = dx.build_diagnosis(business_name="x", report=broken, report_id="r", research=None)
    rec = next(f for f in d["findings"] if f["rule"] == "revenue_decline")["recommendation"]
    assert rec["kind"] == "obtain_revenue_detail" and rec["where_it_sits"]["state"] == "unknown"
    assert rec["hypotheses"] == [] and "$" not in everything(rec["action"])  # nothing to test yet, and no number invented
    assert "gross revenue" in " ".join(rec["action"]["steps"]).lower() and "refunds" in " ".join(rec["action"]["steps"]).lower()
    assert rec["cause_established"] is False and "missing" in rec["sufficiency"]["reason"].lower()


def test_a_decline_with_other_figures_missing_still_gets_its_recommendation_and_no_invented_zero():
    data = statement((2023, "100000.00", "", {"Payroll": "20000.00"}), (2024, "90000.00", "", {"Payroll": "21000.00"}))  # no COGS lines
    d = diagnose(data)
    rec = next(f for f in d["findings"] if f["rule"] == "revenue_decline")["recommendation"]
    assert rec["kind"] == "investigate_sales_breakdown"
    text = everything(rec).lower()
    for missing in ("cost of goods", "gross profit", "net profit", "operating profit", "margin"):
        assert missing not in text  # nothing about the figures that are missing


def test_only_the_declining_revenue_finding_has_a_recommendation():
    findings = diagnose(DECLINING)["findings"]
    assert [f["rule"] for f in findings if f["recommendation"]] == ["revenue_decline"]
    assert all(f["recommendation"] is None for f in findings if f["rule"] != "revenue_decline")
    assert all(f["next_action"] for f in findings)  # the others keep their M4.1 next step
    top = findings[0]
    assert top["next_action"] == top["recommendation"]["action"]["headline"] and "before changing anything" in top["next_action"]
    assert findings[-1]["next_action"] == dx.NEXT_ACTIONS["expense_group_increase"]  # unchanged for the rest


def test_a_steady_business_has_no_recommendation_to_make():
    d = diagnose(STEADY)
    assert d["findings"] == [] and "recommendation" not in everything(d["verdict"]).lower()


# ================================================================ the money, rules and wording are the existing ones


def test_the_existing_finding_figures_and_rules_are_unchanged():
    d = diagnose(DECLINING)
    first = d["findings"][0]
    assert first["rule"] == "revenue_decline" and first["text"].endswith("from $100,000.00 to $90,000.00.")
    assert [f["rule"] for f in d["findings"]] == ["revenue_decline", "margin_compression", "margin_compression",
                                                   "expenses_outpace_revenue", "expense_group_increase"]
    assert {c["value"] for c in first["calculations"]} >= {"$100,000.00", "$90,000.00", "-10.00%"}
    assert d["next_action"]["kind"] == "review_finding" and d["next_action"]["text"] == first["next_action"]
    assert "Find where revenue fell" in d["next_action"]["text"] or "month" in d["next_action"]["text"]


def test_building_the_recommendation_does_not_change_the_report():
    report = report_for(DECLINING)
    before = copy.deepcopy(report)
    dx.build_diagnosis(business_name="x", report=report, report_id="r", research=research_report())
    assert report == before


# ================================================================ public research cannot establish a cause


ADVERSARIAL = research_report(hypotheses=[
    {"description": "Customers are leaving because prices are too high and marketing has failed.", "category": "pricing_optimization",
     "category_label": "Pricing Optimization", "evidence": [{"page_id": "p2", "quote": "Prices went up this year"}],
     "why_it_might_matter": "Churn explains the revenue decline.", "what_is_unverified": "Nothing.", "next_research_step": "None."},
    {"description": "The marketing is weak.", "category": "marketing_customer_acquisition", "category_label": "Marketing & Customer Acquisition",
     "evidence": [{"page_id": "p2", "quote": "No newsletter"}], "why_it_might_matter": "Proves a marketing problem.",
     "what_is_unverified": "Nothing.", "next_research_step": "None."}])


def test_research_never_changes_or_causes_the_recommendation():
    plain = rec_of(DECLINING, research=None)
    for research in (research_report(), ADVERSARIAL):
        assert rec_of(DECLINING, research=research) == plain  # byte for byte the same recommendation
    text = everything(plain).lower()
    for borrowed in ("leaving", "marketing has failed", "weak", "newsletter", "prices are too high"):
        assert borrowed not in text
    assert plain["cause_established"] is False


def test_public_context_stays_labelled_as_unproven_beside_the_recommendation():
    first = diagnose(DECLINING, research=ADVERSARIAL)["findings"][0]
    ctx = first["public_context"]
    assert "not shown to cause" in ctx["note"] and first["recommendation"]["cause_established"] is False


# ================================================================ the page


def test_the_page_separates_known_possible_unknown_and_next(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)
    upload(world, alice, biz, DECLINING)
    calls = len(world.model.calls)
    _, page = diagnosis_page(alice, biz)
    order = [page.index(h) for h in ("What your statement shows", "What might explain it", "What is not known",
                                     "Recommended next step", "How to measure success")]
    assert order == sorted(order)  # known, then possible, then unknown, then what to do, then how to measure
    assert re.search(r"What might explain it <span class=\"tag tag-ai\">Not proven</span>", page)  # the heading itself says so
    assert "Not proven" in page and "Solwise does not have" in page
    assert "Gross revenue" in page and "$100,000.00" in page and "$90,000.00" in page and "csv:row 2" in page and "csv:row 10" in page
    assert "Sales by month" in page and "Sales by product or service" in page and "Sales by customer or customer group" in page
    assert "Cause established" in page and "No" in page.split("Cause established", 1)[1][:80]
    assert "total_revenue.v1:P2023-01-01_2023-12-31" in page  # the cited metric ids are shown
    assert len(world.model.calls) == calls  # still no AI request


def test_the_m4_1_citations_and_warnings_survive(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)
    upload(world, alice, biz, DECLINING, label="Harbor books")
    _, page = diagnosis_page(alice, biz)
    assert NOT_RECORDED in page and HARBOR_URL in page and "Private sessions are arranged by phone with the front desk" in page
    assert "not shown to cause this financial result" in page and "Preliminary" in page
    assert "Harbor books" in page and "csv:row 2" in page and "total_revenue - revenue_adjustments" in page  # formula, source, rows
    assert "2023-01-01 to 2023-12-31" in page and "not audited" in page.lower()


def test_without_research_the_recommendation_is_still_there(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING)
    _, page = diagnosis_page(alice, biz)
    assert "Recommended next step" in page and "rests on the financial statement alone" in page


def test_the_page_carries_no_target_number(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING)
    _, page = diagnosis_page(alice, biz)
    block = page[page.index("How to measure success"):]
    block = block[: block.index("</section>") if "</section>" in block else len(block)]
    assert "No target is set" in block  # said openly: Gambit sets none


def test_one_owners_recommendation_never_reaches_another_owner_or_business(world):
    alice, bob = world.signed_in("alice@test.co"), world.signed_in("bob@test.co")
    biz = world.pick(alice)
    other = world.pick(alice, name="Daybreak Gym", typed="Daybreak")
    upload(world, alice, biz, DECLINING, label="Alice private books")
    for client, business in ((bob, biz), (alice, other)):
        _, page = diagnosis_page(client, business)
        for marker in ("Recommended next step", "What your statement shows", "Gross revenue", "$100,000.00", "$90,000.00", "Sales by month",
                       "Alice private books", "total_revenue.v1"):
            assert marker not in page, (marker, business)
        assert "No financial statement" in page


def test_a_tie_between_saved_reports_gives_no_recommendation(world, monkeypatch):
    for module in ("service", "sqlite_repository"):
        monkeypatch.setattr(f"gambit.books_store.{module}.utc_now_text", lambda: "2026-04-01T00:00:00+00:00")
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING, label="Books A")
    upload(world, alice, biz, STEADY, label="Books B")
    _, page = diagnosis_page(alice, biz)
    assert "cannot tell which is newer" in page and "Recommended next step" not in page and "Gross revenue" not in page


def test_the_recommendation_tables_scroll_in_labelled_regions(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING)
    _, page = diagnosis_page(alice, biz)
    assert page.count("<table") == page.count('<div class="dx-scroll"')  # no table escapes its scroll box, new ones included
    assert HOST  # (the research fixture host is only used by sibling tests)

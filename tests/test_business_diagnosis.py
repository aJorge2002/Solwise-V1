"""M4.1: the first unified business diagnosis, read-only.

One page per saved business that sets the owner's private financial report beside the business's public website
research and says what the evidence supports, how sure that is, what is missing and what to do next.

Two layers are tested, both with synthetic data only:

* the pure core (``gambit.insights.diagnosis``): figures, provenance, insufficiency, and the rule that public research is
  never presented as the cause of a financial result;
* the running application (``/diagnosis/<business_id>``): authorization, per-account isolation, mocked-versus-live
  labelling, and that opening the page never calls the AI or any website.

Everything external is mocked (see test_m3_2d_end_to_end). Nothing here is a live integration."""

from __future__ import annotations

import copy
import itertools
import re
import socket

import pytest
from insights_support import DECLINING, LOSS, NO_COGS, SINGLE_PERIOD, STEADY, report_for
from research_support import HOST, model_json
from test_financial_clarification_web import first_upload
from test_financial_upload_web import text
from test_m3_2d_end_to_end import World

from gambit.insights import diagnosis as dx

HARBOR_URL = f"https://{HOST}/services"


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


# ================================================================ synthetic research reports for the pure core


def research_report(**overrides):
    """A saved website-research report in the shape the research service writes (fictional business)."""
    quote = "Private sessions are arranged by phone with the front desk"
    report = {
        "business_id": "biz1", "business_name": "Harbor Yoga Studio", "website_url": f"https://{HOST}/",
        "researched_at": "2026-03-04T10:00:00+00:00", "model_id": "test-model", "website_verification": "domain_match",
        "source_pages": [{"id": "p2", "url": HARBOR_URL, "topic": "services"}],
        "observed_signals": [{"origin": "page_quote", "page_id": "p2", "label": "Private sessions are arranged by phone", "quote": quote}],
        "hypotheses": [
            {"description": "Booking for private sessions may depend on phone calls.", "category": "operational_efficiency",
             "category_label": "Operational Efficiency", "evidence": [{"page_id": "p2", "quote": quote}],
             "why_it_might_matter": "Phone-only arrangements can take staff time.", "what_is_unverified": "Whether online booking exists elsewhere.",
             "next_research_step": "Check for online booking."},
            {"description": "Group class sizes are small and clearly stated.", "category": "marketing_customer_acquisition",
             "category_label": "Marketing & Customer Acquisition", "evidence": [{"page_id": "p2", "quote": "small groups of up to twelve people"}],
             "why_it_might_matter": "Could be a message worth featuring.", "what_is_unverified": "Whether it is promoted elsewhere.",
             "next_research_step": "Review social media."},
        ],
        "unknowns": [{"origin": "ai", "text": "How many students attend each class is not stated."}],
        "overall_research_status": "ok",
        "provenance": {"fetched_by_gambit": True, "page_text_sent_to_model": True, "verified_by_gambit": False, "preliminary": True},
    }
    report.update(overrides)
    return report


def diagnose(data=DECLINING, *, research=None, report_id="r1", **extra):
    report = report_for(data, label="Harbor books") if data is not None else None
    return dx.build_diagnosis(business_name="Harbor Yoga Studio", report=report, report_id=report_id if report else None,
                              research=research, **extra)


def everything(value):
    """All the text in a nested result, for 'this never appears anywhere' checks."""
    if isinstance(value, dict):
        return " ".join(everything(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(everything(v) for v in value)
    return str(value)


# ================================================================ the core: a defensible finding


def test_a_declining_business_gets_a_ranked_finding_with_exact_figures_and_source_rows():
    d = diagnose(DECLINING, research=research_report())
    assert d["verdict"]["state"] == "finding"
    first = d["findings"][0]
    assert first["rule"] == "revenue_decline" and first["severity"] == "high"
    assert "fell 10.00%" in first["text"] and "$100,000.00" in first["text"] and "$90,000.00" in first["text"]  # hand: (90k-100k)/100k
    assert {c["value"] for c in first["calculations"]} >= {"$100,000.00", "$90,000.00", "-10.00%"}
    assert all(c["period"] and c["formula"] for c in first["calculations"])  # each number names its period and its formula
    rows = {(r["source_ref"], r["period"], r["amount"]) for r in first["source_lines"]}
    assert ("csv:row 2", "2023-01-01 to 2023-12-31", "100000.00") in rows  # the 2023 Sales line of the file
    assert any(period == "2024-01-01 to 2024-12-31" for _, period, _ in rows)  # and a 2024 line
    assert first["source"]["file_label"] == "Harbor books" and first["source"]["analysed_on"] == "2026-01-01"
    assert d["financial"]["state"] == "ok" and d["financial"]["latest_period"] == "2024-01-01 to 2024-12-31"
    assert [f["rule"] for f in d["findings"]] == ["revenue_decline", "margin_compression", "margin_compression",
                                                   "expenses_outpace_revenue", "expense_group_increase"]


def test_a_finding_states_its_assumptions_uncertainty_and_a_concrete_next_action():
    first = diagnose(DECLINING)["findings"][0]
    joined = " ".join(first["assumptions"])
    assert "not audited" in joined and "never treated as zero" in joined
    assert "what changed, not why" in first["uncertainty"]
    assert len(first["next_action"]) > 40 and "revenue" in first["next_action"].lower()  # specific to a revenue decline
    other = diagnose(DECLINING)["findings"][-1]
    assert other["rule"] == "expense_group_increase" and other["next_action"] != first["next_action"]  # each rule has its own step


def test_only_comparisons_between_periods_carry_the_comparability_assumption():
    findings = {f["rule"]: f for f in diagnose(LOSS)["findings"]}
    assert not any("comparable" in a for a in findings["net_loss"]["assumptions"])  # one period's loss compares nothing
    assert any("comparable" in a for a in findings["revenue_decline"]["assumptions"])


def test_the_overall_next_action_follows_the_top_finding():
    d = diagnose(DECLINING)
    assert d["next_action"]["kind"] == "review_finding" and d["next_action"]["text"] == d["findings"][0]["next_action"]


def test_a_loss_is_the_top_finding_for_a_loss_making_business():
    d = diagnose(LOSS)
    assert d["findings"][0]["rule"] == "net_loss" and "a loss of $10,000.00" in d["findings"][0]["text"]


# ================================================================ the core: public research is context, never a cause


def test_related_research_is_offered_as_context_with_citations_and_never_as_the_cause():
    d = diagnose(DECLINING, research=research_report())
    context = d["findings"][0]["public_context"]  # revenue decline -> revenue / marketing / retention areas
    assert context["state"] == "related"
    item = context["items"][0]
    assert item["category_label"] == "Marketing & Customer Acquisition" and "small and clearly stated" in item["description"]
    assert item["quotes"] == [{"quote": "small groups of up to twelve people", "page_id": "p2", "url": HARBOR_URL}]  # a citation per claim
    assert item["unverified"] == "Whether it is promoted elsewhere."
    assert "not shown to cause" in context["note"] and "financial result" in context["note"]
    assert "Operational Efficiency" not in {i["category_label"] for i in context["items"]}  # not related to a revenue decline
    whole = everything({k: v for k, v in d.items() if k != "reading_notes"}).lower()  # the notes only DENY a link, so they are checked below
    for causal in ("caused by", "because of the website", "result of the website", "the website caused", "due to the website", "explains the"):
        assert causal not in whole
    notes = " ".join(d["reading_notes"]).lower()
    assert "no evidence that anything on the website caused" in notes and "not an explanation" in notes


def test_research_in_an_unrelated_area_is_reported_as_unrelated_not_forced_into_the_finding():
    only_ops = research_report(hypotheses=research_report()["hypotheses"][:1])  # operational efficiency only
    context = diagnose(DECLINING, research=only_ops)["findings"][0]["public_context"]  # revenue decline
    assert context["state"] == "unrelated" and context["items"] == []
    assert "no observation in an area related" in context["note"]


def test_a_finding_without_any_saved_research_rests_on_the_statement_alone():
    d = diagnose(DECLINING, research=None)
    assert d["findings"][0]["public_context"]["state"] == "none"
    assert "rests on the financial statement alone" in d["findings"][0]["public_context"]["note"]
    assert d["research"]["state"] == "none"
    assert {"area": "research", "action": "run_research"}.items() <= next(g for g in d["gaps"] if g["area"] == "research").items()
    assert d["verdict"]["state"] == "finding"  # missing research does not block a financial finding


def test_research_never_changes_a_figure_or_a_finding():
    with_research = diagnose(DECLINING, research=research_report())
    without = diagnose(DECLINING, research=None)
    strip = lambda d: [(f["id"], f["rule"], f["text"], f["calculations"], f["source_lines"]) for f in d["findings"]]  # noqa: E731
    assert strip(with_research) == strip(without)


NOT_RECORDED = "Research source not recorded \u2014 independently unverified."


def test_research_source_is_never_guessed_so_it_is_always_disclosed_as_not_recorded():
    """Saved research does not record whether a live provider or a test provider made it (``model_id`` is a constant,
    ``provenance`` has no provider field). So the diagnosis cannot know, and must say so, whatever it is."""
    research = diagnose(DECLINING, research=research_report())["research"]
    assert research["evidence_kind"] == "not_recorded" and research["kind_note"] == NOT_RECORDED
    assert research["kind_label"] == "Research source not recorded"
    assert research["preliminary"] is True and research["researched_on"] == "2026-03-04" and research["model_id"] == "test-model"
    assert research["hypotheses"][0]["quotes"][0]["url"] == HARBOR_URL  # citations are kept
    assert "test" not in research["kind_label"].lower() and "live" not in research["kind_label"].lower()


def test_the_diagnosis_cannot_be_told_what_provider_the_current_application_uses():
    """The old inference from the running app's configuration is gone: there is no such input to give."""
    import inspect

    assert "test_providers" not in inspect.signature(dx.build_diagnosis).parameters


@pytest.mark.parametrize("hint", [
    {"model_usage": {"total_tokens": 150}}, {"model_usage": None}, {"model_id": "openai/gpt-oss-20b"},
    {"provenance": {"fetched_by_gambit": True, "page_text_sent_to_model": True, "verified_by_gambit": False,
                    "preliminary": True, "provider": "live"}},
])
def test_nothing_inside_a_saved_report_is_trusted_as_a_provider_marker(hint):
    """None of the fields a report happens to carry reliably identifies its provider, so none changes the label."""
    research = diagnose(DECLINING, research=research_report(**hint))["research"]
    assert research["evidence_kind"] == "not_recorded" and research["kind_note"] == NOT_RECORDED


# ================================================================ the core: which saved report is the latest


class Saved:
    def __init__(self, report_id, created_at, label="books"):
        self.report_id, self.created_at, self.business_label = report_id, created_at, label


def test_no_saved_report_means_no_choice():
    assert dx.choose_latest_report([]) == {"state": "none", "report_id": None, "saved_at": "", "count": 0, "tied": []}


def test_a_single_report_is_the_latest_by_saved_time():
    choice = dx.choose_latest_report([Saved("a1", "2026-04-01T00:00:05+00:00")])
    assert (choice["state"], choice["report_id"], choice["saved_at"], choice["count"]) == ("unique", "a1", "2026-04-01T00:00:05+00:00", 1)


def test_the_newest_saved_time_wins_whatever_the_ids_or_listing_order():
    reports = [Saved("zzz", "2026-04-01T00:00:09+00:00"), Saved("aaa", "2026-04-01T00:00:01+00:00"), Saved("mmm", "2026-04-01T00:00:05+00:00")]
    for ordering in (reports, reports[::-1], [reports[1], reports[0], reports[2]]):
        assert dx.choose_latest_report(ordering)["report_id"] == "zzz"  # not the highest id, not the last listed: the newest time
    flipped = [Saved("aaa", "2026-04-01T00:00:09+00:00"), Saved("zzz", "2026-04-01T00:00:01+00:00")]
    assert dx.choose_latest_report(flipped)["report_id"] == "aaa"  # and the lowest id wins when it is the newest


def test_reports_saved_in_the_same_second_are_a_tie_and_no_one_is_called_latest():
    reports = [Saved("b2", "2026-04-01T00:00:05+00:00", "Alpha"), Saved("a1", "2026-04-01T00:00:05+00:00", "Zulu"),
               Saved("c0", "2026-04-01T00:00:01+00:00", "Older")]  # labels sort the opposite way to ids
    for ordering in (reports, reports[::-1]):
        choice = dx.choose_latest_report(ordering)
        assert choice["state"] == "tied" and choice["report_id"] is None  # no silent pick
        assert [t["report_id"] for t in choice["tied"]] == ["a1", "b2"]  # a stable order for display only; it implies nothing
        assert {t["saved_at"] for t in choice["tied"]} == {"2026-04-01T00:00:05+00:00"} and "c0" not in everything(choice["tied"])


def test_an_older_tie_does_not_matter_when_one_report_is_newer():
    reports = [Saved("a1", "2026-04-01T00:00:01+00:00"), Saved("b2", "2026-04-01T00:00:01+00:00"), Saved("c3", "2026-04-01T00:00:02+00:00")]
    choice = dx.choose_latest_report(reports)
    assert choice["state"] == "unique" and choice["report_id"] == "c3" and choice["count"] == 3


def test_a_tie_is_explained_and_nothing_is_diagnosed_from_either_report():
    choice = dx.choose_latest_report([Saved("b2", "2026-04-01T00:00:05+00:00", "Second"), Saved("a1", "2026-04-01T00:00:05+00:00", "First")])
    d = dx.build_diagnosis(business_name="Harbor Yoga Studio", report=None, report_id=None, research=research_report(), selection=choice)
    assert d["financial"]["state"] == "ambiguous" and d["verdict"]["state"] == "insufficient" and d["findings"] == []
    gap = next(g for g in d["gaps"] if g["area"] == "financial")
    assert "cannot tell which is newer" in gap["text"] and gap["action"] == "choose_report"
    assert d["next_action"]["kind"] == "choose_report"
    assert [r["report_id"] for r in d["financial"]["tied_reports"]] == ["a1", "b2"] and d["financial"]["kpis"] == []
    outside_notes = everything({k: v for k, v in d.items() if k != "reading_notes"}).lower()
    assert "latest" not in outside_notes and "most recent" not in outside_notes  # no recency claim anywhere


def test_a_unique_choice_states_its_basis_and_how_many_reports_exist():
    reports = [Saved("a1", "2026-04-01T00:00:01+00:00"), Saved("b2", "2026-04-01T00:00:09+00:00")]
    choice = dx.choose_latest_report(reports)
    report = report_for(DECLINING, label="Harbor books")
    d = dx.build_diagnosis(business_name="x", report=report, report_id="b2", research=None, selection=choice)
    assert d["financial"]["selection_note"] == "Most recently saved of 2 reports for this business (saved 2026-04-01T00:00:09+00:00)."


# ================================================================ the core: insufficient evidence is explained, never zeroed


def test_no_financial_report_says_exactly_what_is_missing_and_what_to_do():
    d = diagnose(None, research=research_report())
    assert d["verdict"]["state"] == "insufficient" and d["findings"] == []
    assert d["financial"]["state"] == "none"
    gap = next(g for g in d["gaps"] if g["area"] == "financial")
    assert "No financial statement" in gap["text"] and gap["action"] == "upload_financials"
    assert d["next_action"]["kind"] == "upload_financials"
    assert d["research"]["state"] == "ok"  # the public research is still shown on its own


def test_a_statement_missing_a_category_lists_the_gap_and_shows_no_invented_zero():
    d = diagnose(NO_COGS)
    assert d["financial"]["state"] == "partial" and d["verdict"]["state"] == "insufficient" and d["findings"] == []
    text_ = " ".join(g["text"] for g in d["gaps"] if g["area"] == "financial")
    assert "Cost of goods sold" in text_ and "not assumed to be zero" in text_
    assert d["next_action"]["kind"] == "complete_statement" and "cost of goods sold" in d["next_action"]["text"].lower()
    for kpi in d["financial"]["kpis"]:
        if kpi["label"] in ("Gross profit", "Net profit", "Operating profit", "Total expenses (before tax)"):
            assert kpi["available"] is False and kpi["display"] == "Not available"  # a missing category is never zero
    # A "$0.00" may appear only where the file itself states an explicit 0.00 row (M4.3 lists the amounts the engine could
    # calculate, and a stated zero is a stated value). The missing category is never among them.
    for figure in d["financial"]["known_figures"]:
        assert "cost of goods" not in figure["label"].lower()
        if figure["value"] == "$0.00":
            assert figure["sources"] and all(s["amount"] == "0.00" for s in figure["sources"])
    assert not any(k["display"] == "$0.00" for k in d["financial"]["kpis"])


def test_one_period_cannot_show_a_trend_and_says_so():
    d = diagnose(SINGLE_PERIOD)
    assert d["verdict"]["state"] == "no_issue" and d["findings"] == []
    assert any("Only one period" in g["text"] for g in d["gaps"])
    assert "not a clean bill of health" in d["verdict"]["headline"]


def test_a_steady_business_is_not_given_an_invented_problem():
    d = diagnose(STEADY, research=research_report())
    assert d["verdict"]["state"] == "no_issue" and d["findings"] == []
    assert "no issue" in d["verdict"]["headline"].lower() and "not a clean bill of health" in d["verdict"]["headline"]
    assert d["next_action"]["kind"] == "add_evidence"


def test_research_without_content_is_an_explained_gap_not_an_empty_success():
    empty = research_report(hypotheses=[], observed_signals=[], unknowns=[], overall_research_status="insufficient_content")
    d = diagnose(DECLINING, research=empty)
    assert d["research"]["state"] == "no_content"
    assert any(g["area"] == "research" and "enough" in g["text"] for g in d["gaps"])
    assert d["findings"][0]["public_context"]["state"] == "none"  # nothing was read, so nothing is offered beside the finding


def test_an_unreadable_report_is_explained_and_nothing_is_guessed():
    d = diagnose(None, research=None, research_problem="The research report file could not be read.",
                 financial_problem="A saved financial report did not pass its integrity check and was not used.")
    assert d["research"]["state"] == "unreadable" and d["financial"]["state"] == "unreadable"
    assert d["verdict"]["state"] == "insufficient" and d["findings"] == []
    joined = " ".join(g["text"] for g in d["gaps"])
    assert "could not be read" in joined and "integrity check" in joined


def test_the_core_does_not_change_the_report_it_is_given():
    report = report_for(DECLINING)
    before = copy.deepcopy(report)
    dx.build_diagnosis(business_name="x", report=report, report_id="r", research=research_report())
    assert report == before


# ================================================================ the running application


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def run_research(world, client, biz):
    text(client.post(f"/research/{biz}", follow_redirects=True))
    assert len(world.model.calls) >= 1


def upload(world, client, biz, data, *, units="1", label="Harbor books"):
    response = first_upload(world, client, data, units=units, extra={"business_id": biz, "business_label": label})
    assert response.status_code == 302, text(response)[-400:]
    return response.headers["Location"]


def diagnosis_page(client, biz, status=200):
    response = client.get(f"/diagnosis/{biz}")
    assert response.status_code == status, (response.status_code, text(response)[:300])
    return response, text(response)


def test_the_owner_sees_research_and_financial_evidence_together_with_provenance(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)
    upload(world, alice, biz, DECLINING)
    calls = len(world.model.calls)

    response, page = diagnosis_page(alice, biz)
    assert response.headers["Cache-Control"] == "no-store"
    assert "Harbor Yoga Studio" in page and "Business diagnosis" in page
    assert "Net revenue fell 10.00% between 2023-01-01 to 2023-12-31 and 2024-01-01 to 2024-12-31, from $100,000.00 to $90,000.00." in page
    assert "Harbor books" in page and "csv:row 2" in page and "100000.00" in page  # the file, the row and the figure it came from
    assert "Booking for private sessions may depend on phone calls." in page or "Group class sizes are small" in page  # public research, same page
    assert HARBOR_URL in page and "Private sessions are arranged by phone with the front desk" in page  # cited to its page and quote
    assert "not shown to cause" in page and "Preliminary" in page  # context, not a cause
    assert "Next step" in page  # a concrete next action
    assert len(world.model.calls) == calls and world.network.requests  # opening the page made no AI request (the research run used the network)


def second_app_with_default_providers(world):
    """The same databases and folders, run by an application with NO test provider injected, as a live run would be."""
    from test_auth import AUTH_ENV, FakeAuthClient

    from gambit.web.app import create_app

    holder = {}
    tmp = world.tmp_path
    app = create_app(
        db_path=str(tmp / "live.db"), demo_db_path=str(tmp / "demo.db"), books_db_path=str(tmp / "books.db"), ai_db_path=str(tmp / "ai.db"),
        research_dir=str(tmp / "research"), websites_dir=str(tmp / "websites"), discovery_dir=str(tmp / "discovery"),
        deep_research_dir=str(tmp / "deep"), auth_client_factory=lambda cfg: holder.setdefault("c", FakeAuthClient(cfg)),
        environ={**AUTH_ENV, "GROQ_API_KEY": "gsk_FAKE_TEST_KEY"},
    )
    app.testing = True
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    form = {"csrf": csrf, "email": "alice@test.co", "password": "longenough"}
    client.post("/signup", data=form)
    holder["c"].confirm("alice@test.co")
    client.post("/login", data=form)
    return client


def test_research_saved_by_a_mock_is_never_labelled_live_by_any_application(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)  # saved with the MOCKED website and model
    upload(world, alice, biz, DECLINING)
    for client in (alice, second_app_with_default_providers(world)):  # the test app, and an app with no injected provider
        _, page = diagnosis_page(client, biz)
        assert NOT_RECORDED in page
        assert "Live research" not in page and "Test provider" not in page and "not live evidence" not in page  # no claim either way
        assert "Booking for private sessions may depend on phone calls." in page  # the research itself is still shown
        assert HARBOR_URL in page and "Private sessions are arranged by phone with the front desk" in page  # citations and quotes stay
        assert "Preliminary" in page and "not verified by solwise" in page.lower()  # the existing uncertainty warnings stay
        assert "does not record whether it came from live websites" in page  # and the reason the source cannot be stated


def test_a_second_owner_gets_none_of_the_first_owners_research_or_its_label(world):
    alice, bob = world.signed_in("alice@test.co"), world.signed_in("bob@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)
    _, page = diagnosis_page(bob, biz)
    assert "Booking for private sessions" not in page and HARBOR_URL not in page and "Research source not recorded" not in page


def test_opening_the_page_makes_no_ai_or_website_request(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)
    upload(world, alice, biz, DECLINING)
    requests_before, calls_before = len(world.network.requests), len(world.model.calls)
    searches_before = len(world.model.search_calls)
    for _ in range(3):
        diagnosis_page(alice, biz)
    assert (len(world.network.requests), len(world.model.calls), len(world.model.search_calls)) == (requests_before, calls_before, searches_before)
    assert not any(row for row in world.books("SELECT 1 FROM sqlite_master WHERE name LIKE '%diagnos%'"))  # nothing new is stored


def test_without_a_statement_the_page_lists_what_is_missing_and_links_to_the_upload(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)
    _, page = diagnosis_page(alice, biz)
    assert "No financial statement" in page and f'href="/financials?business_id={biz}"' in page
    assert "not enough" in page.lower() and "$0.00" not in page
    assert "Group class sizes are small" in page or "Booking for private sessions" in page  # research is still there


def test_without_research_the_financial_finding_still_stands_and_research_is_offered(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING)
    _, page = diagnosis_page(alice, biz)
    assert "fell 10.00%" in page and "rests on the financial statement alone" in page
    assert f'href="/research/{biz}"' in page and "No public research" in page


def test_a_partial_statement_shows_the_gap_and_no_invented_zero(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, NO_COGS)
    _, page = diagnosis_page(alice, biz)
    assert "Cost of goods sold" in page and "not assumed to be zero" in page
    assert "Cost of goods sold</th>" not in page and "Not available" in page  # the missing category is not shown as a figure at all
    if "$0.00" in page:  # any zero shown is one the file states, listed with its source row; never an invented one
        assert "csv:row" in page


def test_the_latest_saved_report_for_the_business_is_the_one_diagnosed(world, monkeypatch):
    stamps = (f"2026-04-01T00:00:{n:02d}+00:00" for n in itertools.count())
    for module in ("service", "sqlite_repository"):  # both stamp a time: the saved record and the report inside it
        monkeypatch.setattr(f"gambit.books_store.{module}.utc_now_text", lambda: next(stamps))
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING, label="Older books")
    upload(world, alice, biz, STEADY, label="Newer books")
    _, page = diagnosis_page(alice, biz)
    assert "Newer books" in page and "Older books" not in page and "fell 10.00%" not in page
    assert "no issue" in page.lower()


def test_a_signed_out_visitor_is_sent_to_sign_in_and_sees_nothing(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING)
    anonymous = world.app.test_client()
    response = anonymous.get(f"/diagnosis/{biz}")
    assert response.status_code == 302 and "/login" in response.headers["Location"]
    assert "Harbor" not in text(response) and "100000" not in text(response)


def test_another_account_sees_neither_my_financials_nor_my_research(world):
    alice, bob = world.signed_in("alice@test.co"), world.signed_in("bob@test.co")
    biz = world.pick(alice)
    run_research(world, alice, biz)
    upload(world, alice, biz, DECLINING, label="Alice private books")
    _, page = diagnosis_page(bob, biz)  # the business is shared catalogue data; the evidence is not
    assert "Alice private books" not in page and "fell 10.00%" not in page and "100000" not in page and "90000" not in page
    assert "Booking for private sessions" not in page and "Group class sizes" not in page and "Private sessions are arranged" not in page
    assert "No financial statement" in page and "No public research" in page
    assert len(re.findall(r"\$\d", page)) == 0


def test_a_business_with_two_owners_keeps_each_owners_diagnosis_separate(world):
    alice, bob = world.signed_in("alice@test.co"), world.signed_in("bob@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING, label="Alice books")
    upload(world, bob, biz, STEADY, label="Bob books")
    _, alice_page = diagnosis_page(alice, biz)
    _, bob_page = diagnosis_page(bob, biz)
    assert "Alice books" in alice_page and "Bob books" not in alice_page and "fell 10.00%" in alice_page
    assert "Bob books" in bob_page and "Alice books" not in bob_page and "fell 10.00%" not in bob_page


def test_a_report_for_another_business_is_never_used(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    other = world.pick(alice, name="Daybreak Gym", typed="Daybreak")
    assert other != biz
    upload(world, alice, other, DECLINING, label="Gym books")
    _, page = diagnosis_page(alice, biz)
    assert "Gym books" not in page and "No financial statement" in page


@pytest.mark.parametrize("bad", ["nope", "../etc/passwd", "x" * 400, "1; DROP TABLE businesses", "%00"])
def test_an_unknown_or_malformed_business_id_is_a_plain_404(world, bad):
    alice = world.signed_in("alice@test.co")
    response = alice.get(f"/diagnosis/{bad}")
    assert response.status_code == 404
    assert "Traceback" not in text(response)


def test_a_sample_business_has_no_diagnosis(world):
    import sqlite3

    alice = world.signed_in("alice@test.co")
    alice.post("/discover", data={"business_type": "Harbor Yoga", "location": "San Luis Obispo", "mode": "demo"})  # fills the sample database
    with sqlite3.connect(world.tmp_path / "demo.db") as conn:
        demo_ids = [row[0] for row in conn.execute("SELECT id FROM businesses")]
    assert demo_ids, "the sample database should have a business to test with"
    for business_id in demo_ids:
        assert alice.get(f"/diagnosis/{business_id}").status_code == 404


def test_the_diagnosis_is_read_only_and_post_is_not_allowed(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    csrf = world.csrf(alice)
    assert alice.post(f"/diagnosis/{biz}", data={"csrf": csrf}).status_code == 405
    assert world.books("SELECT COUNT(*) FROM reports") == [(0,)] and world.workspaces() == []  # looking creates nothing


def test_the_business_pages_link_to_the_diagnosis(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    link = re.compile(rf'<a [^>]*href="/diagnosis/{biz}"[^>]*>Business diagnosis</a>')
    assert link.search(text(alice.get(f"/research/{biz}")))
    assert link.search(text(alice.get(f"/financials?business_id={biz}")))
    done = upload(world, alice, biz, DECLINING)
    assert link.search(text(alice.get(done)))


def test_the_diagnosis_page_works_when_the_research_model_is_unavailable(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING)
    world.model.error = RuntimeError("provider down")  # opening the page must not need the provider at all
    _, page = diagnosis_page(alice, biz)
    assert "fell 10.00%" in page
    assert model_json()  # (the provider fixture is only here to show it is unused)


def test_without_accounts_the_diagnosis_does_not_exist(tmp_path):
    from gambit.web.app import create_app

    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), books_db_path=str(tmp_path / "books.db"),
                     ai_db_path=str(tmp_path / "ai.db"), research_dir=str(tmp_path / "research"), environ={})  # accounts are not configured
    app.testing = True
    response = app.test_client().get("/diagnosis/anything")
    assert response.status_code == 404 and "Sign-in is not set up" in text(response)  # private data needs an account


def test_every_table_that_can_scroll_sideways_is_a_labelled_focusable_region(world):
    """Seen in a real browser at 375 px: the wide figure tables scroll inside their own box. Keyboard and screen-reader
    users need to be able to reach and name that box."""
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING)
    _, page = diagnosis_page(alice, biz)
    boxes = re.findall(r'<div class="dx-scroll"([^>]*)>', page)
    assert len(boxes) >= 4
    assert all('role="region"' in b and 'tabindex="0"' in b and "aria-label=" in b for b in boxes)
    assert page.count("<table") == page.count('<div class="dx-scroll"')  # no table escapes its scroll box


# ================================================================ reports saved in the same second


def freeze_time(monkeypatch, *stamps):
    """Both clocks that stamp a saved report return these times in turn, then keep returning the last."""
    it = iter(stamps)
    last = {"v": stamps[-1]}

    def now():
        last["v"] = next(it, last["v"])
        return last["v"]

    for module in ("service", "sqlite_repository"):
        monkeypatch.setattr(f"gambit.books_store.{module}.utc_now_text", now)


SAME = "2026-04-01T00:00:00+00:00"


def same_second(monkeypatch):
    for module in ("service", "sqlite_repository"):
        monkeypatch.setattr(f"gambit.books_store.{module}.utc_now_text", lambda: SAME)


def test_two_reports_saved_in_the_same_second_are_not_silently_ranked(world, monkeypatch):
    same_second(monkeypatch)
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    first = upload(world, alice, biz, DECLINING, label="Books A")
    second = upload(world, alice, biz, STEADY, label="Books B")
    assert world.books("SELECT COUNT(DISTINCT created_at), COUNT(*) FROM reports") == [(1, 2)]  # the store really has a tie
    for _ in range(3):  # the answer is the same every time, whatever order the store lists them in
        _, page = diagnosis_page(alice, biz)
        assert "cannot tell which is newer" in page
        assert "Books A" in page and "Books B" in page and first in page and second in page  # both offered, each linked
        assert "fell 10.00%" not in page and "$100,000.00" not in page and "$104,000.00" not in page  # neither report's figures are used
        assert "most recent" not in page.lower() and "latest" not in page.lower()  # no recency claim
        assert "Rule-based finding" not in page and "not enough" in page.lower()


def test_resolving_a_tie_by_deleting_one_report_selects_the_remaining_one(world, monkeypatch):
    same_second(monkeypatch)
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    first = upload(world, alice, biz, DECLINING, label="Books A")
    upload(world, alice, biz, STEADY, label="Books B")
    csrf = world.csrf(alice)
    assert alice.post(f"{first}/delete", data={"csrf": csrf, "scope": "all"}).status_code in (200, 302)
    _, page = diagnosis_page(alice, biz)
    assert "cannot tell which is newer" not in page and "Books B" in page and "Books A" not in page
    assert "Most recently saved of 1 report" in page


def test_a_clearly_newer_report_is_selected_and_the_basis_is_stated(world, monkeypatch):
    freeze_time(monkeypatch, "2026-04-01T00:00:01+00:00", "2026-04-01T00:00:01+00:00", "2026-04-01T00:00:01+00:00",
                "2026-04-01T00:00:09+00:00")
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING, label="Older books")
    upload(world, alice, biz, STEADY, label="Newer books")
    times = [t for (t,) in world.books("SELECT created_at FROM reports ORDER BY created_at")]
    assert len(set(times)) == 2, times  # the setup gives two different saved times
    _, page = diagnosis_page(alice, biz)
    assert "Newer books" in page and "Older books" not in page and "Most recently saved of 2 reports" in page


def test_one_owners_tied_reports_never_reach_another_owner(world, monkeypatch):
    same_second(monkeypatch)
    alice, bob = world.signed_in("alice@test.co"), world.signed_in("bob@test.co")
    biz = world.pick(alice)
    upload(world, alice, biz, DECLINING, label="Alice A")
    upload(world, alice, biz, STEADY, label="Alice B")
    _, page = diagnosis_page(bob, biz)
    assert "Alice A" not in page and "Alice B" not in page and "cannot tell which is newer" not in page
    assert "No financial statement" in page

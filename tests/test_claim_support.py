"""Claim-to-evidence checks: an exact quote does not prove that a broader statement follows from it.

Deterministic, offline, MOCKED tests (no model call of any kind). The three live-run failures are
reproduced with the exact statements and quotes the live model produced. These checks are
conservative lexical rules, not semantic entailment verification, and the tests say so."""

from __future__ import annotations

import socket

import pytest

from gambit.research.deep_research import analysis, sources as src
from test_deep_research import HOST, Env, ev, html_response, network
from test_deep_research_source_first import NoSearchModel

EX1_QUOTE = ("We focus on individualized attention, creating an experience that helps you move with greater "
             "strength, confidence, and purpose.")
EX2_QUOTE = ("Schedule your Pilates or Lagree class at Powerhouse Fitness in San Luis Obispo. Convenient online "
             "booking for a variety of classes to meet your fitness goals.")
EX3_QUOTE = "Start with one week unlimited ＠ $49"
EX1 = "The studio promotes a welcoming, supportive environment for all fitness levels."
EX2 = "The studio likely offers a variety of class times throughout the week."
EX3 = "The studio may provide unlimited weekly access for a flat fee."
NAME = "Powerhouse Fitness"
PAGE = " ".join([EX1_QUOTE, EX2_QUOTE, EX3_QUOTE, "Private sessions are arranged by phone with the front desk.",
                 "New students can book a free first class online.", "Evening classes had been fully booked for months.",
                 "Memberships cost $49 for one week and are handled in person."])
SOURCE = src.make_source("s1", "https://phfstudio.com/", "company_website", PAGE, False, 1)
OUTSIDE = src.make_source("s2", "https://news.test/a", "groq_discovery", PAGE, False, 1)


def observe(statement, quote, source_id="s1", sources=(SOURCE, OUTSIDE)):
    data = {"answered": True, "observations": [{"statement": statement, "evidence": [ev(source_id, quote)]}],
            "hypotheses": [], "gaps": [], "follow_up_query": ""}
    result = analysis.validate(data, list(sources), company_name=NAME)
    return result["observations"][0] if result["observations"] else result["rejected_items"]


def hypothesize(statement, quote, contradicting=(), source_id="s1"):
    data = {"answered": True, "observations": [], "gaps": [], "follow_up_query": "", "hypotheses": [{
        "statement": statement, "supporting": [ev(source_id, quote)], "contradicting": [ev(source_id, q) for q in contradicting],
        "what_would_confirm": "More evidence."}]}
    result = analysis.validate(data, [SOURCE, OUTSIDE], company_name=NAME)
    return result["hypotheses"][0] if result["hypotheses"] else result["rejected_items"]


# ---------------------------------------------------------------- the three known failures

def test_failure_1_individualized_attention_does_not_support_welcoming_to_all_fitness_levels():
    item = observe(EX1, EX1_QUOTE)
    assert item["classification"] == "unverified_interpretation"
    assert item["evidence"][0]["quote"] == EX1_QUOTE  # the valid evidence is preserved
    text = " ".join(item["review_reasons"]).lower()
    assert "all" in text and "welcom" in text and item["support"]["level"] == "unsupported"
    assert "all" in item["support"]["scope_terms"]


def test_failure_2_a_variety_of_classes_does_not_support_a_variety_of_class_times():
    item = hypothesize(EX2, EX2_QUOTE)
    assert item["classification"] == "unverified_interpretation"
    assert item["supporting"][0]["quote"] == EX2_QUOTE
    reasons = " ".join(item["review_reasons"]).lower()
    assert "throughout" in reasons and "week" in reasons and "time" in reasons


def test_failure_3_a_one_week_introductory_offer_does_not_support_flat_fee_weekly_access():
    item = hypothesize(EX3, EX3_QUOTE)
    assert item["classification"] == "unverified_interpretation"
    assert item["supporting"][0]["quote"] == EX3_QUOTE
    support = item["support"]
    assert support["level"] == "unsupported"
    assert {"flat", "weekly"} <= set(support["scope_terms"])
    assert any("fee" in term for term in support["unmatched_terms"])


# ---------------------------------------------------------------- faithful claims stay accepted

@pytest.mark.parametrize("statement, quote", [
    ("The studio says new students can book a free first class online.", "New students can book a free first class online."),
    ("The studio advertises one week unlimited for $49.", EX3_QUOTE),
    ("Private sessions are arranged by phone.", "Private sessions are arranged by phone with the front desk."),
    ("Memberships cost $49 for one week.", "Memberships cost $49 for one week and are handled in person."),
])
def test_faithful_observations_remain_verified(statement, quote):
    item = observe(statement, quote)
    assert item["classification"] == "verified_observation" and item["support"]["level"] == "full"
    assert item["review_reasons"] == []


def test_a_faithful_hypothesis_remains_supported_not_established():
    item = hypothesize("Private sessions may be arranged by phone.", "Private sessions are arranged by phone with the front desk.")
    assert item["classification"] == "supported_hypothesis" and "not established" in item["status_note"].lower()


# ---------------------------------------------------------------- qualifiers, amounts, periods, negation

@pytest.mark.parametrize("statement, quote, expected", [
    ("Students can book a free class online.", "New students can book a free first class online.", "new"),  # dropped qualifier
    ("The studio sells memberships for $49 per month.", "Memberships cost $49 for one week and are handled in person.", "month"),
    ("Memberships cost $49 for two weeks.", "Memberships cost $49 for one week and are handled in person.", "two"),
    ("Memberships cost $49 for one month.", "Memberships cost $49 for one week and are handled in person.", "month"),
    ("Evening classes were never full.", "Evening classes had been fully booked for months.", "never"),  # negation added
    ("The studio does not offer online booking.", "Convenient online booking for a variety of classes to meet your fitness goals.", "not"),
    ("Classes sold out in March.", "Evening classes had been fully booked for months.", "march"),
])
def test_qualifier_amount_period_and_negation_changes_are_not_verified(statement, quote, expected):
    item = observe(statement, quote)
    assert isinstance(item, dict) and item["classification"] == "unverified_interpretation"
    assert expected in " ".join(item["review_reasons"]).lower()


def test_a_quote_that_negates_the_statement_is_not_support():
    text = "The studio does not offer refunds on memberships."
    page = src.make_source("s1", "https://phfstudio.com/", "company_website", text, False, 1)
    data = {"answered": True, "gaps": [], "follow_up_query": "", "hypotheses": [], "observations": [
        {"statement": "The studio offers refunds on memberships.", "evidence": [ev("s1", text)]}]}
    item = analysis.validate(data, [page], company_name=NAME)["observations"][0]
    assert item["classification"] == "unverified_interpretation" and "not" in " ".join(item["review_reasons"]).lower()


def test_overlapping_keywords_alone_are_not_semantic_support():
    item = observe("Classes, booking, fitness and goals are discussed.", EX2_QUOTE)
    # every content word appears, so the lexical check cannot refute it: it only claims what it says
    assert item["classification"] == "verified_observation"
    assert item["basis"] == "source_attributed" and item["independently_established"] is False


# ---------------------------------------------------------------- same standard for observations and hypotheses

@pytest.mark.parametrize("statement, quote", [(EX1, EX1_QUOTE), (EX2, EX2_QUOTE), (EX3, EX3_QUOTE),
                                              ("Private sessions are arranged by phone.", "Private sessions are arranged by phone with the front desk.")])
def test_observations_and_hypotheses_get_the_same_support_level(statement, quote):
    assert observe(statement, quote)["support"] == hypothesize(statement, quote)["support"]


def test_a_contradicted_hypothesis_still_needs_review_and_keeps_its_unsupported_reasons():
    item = hypothesize(EX3, EX3_QUOTE, contradicting=["Memberships cost $49 for one week and are handled in person."])
    assert item["classification"] == "requires_human_review" and item["review_reasons"]
    assert item["contradicting"][0]["quote"].startswith("Memberships cost")


# ---------------------------------------------------------------- attribution, not independent establishment

def test_every_item_states_who_said_it_and_that_it_is_not_independently_established():
    own = observe("Private sessions are arranged by phone.", "Private sessions are arranged by phone with the front desk.")
    outside = observe("Private sessions are arranged by phone.", "Private sessions are arranged by phone with the front desk.",
                      source_id="s2")
    assert own["basis"] == outside["basis"] == "source_attributed"
    assert own["independently_established"] is outside["independently_established"] is False
    assert own["attributed_to"] == ["the company's own website"] and outside["attributed_to"] == ["an outside web page"]
    assert "not independently established" in own["note"].lower()


def test_existing_quote_and_figure_rejections_are_unchanged():
    page = src.make_source("s1", "https://phfstudio.com/", "company_website", PAGE, False, 1)
    data = {"answered": True, "gaps": [], "follow_up_query": "", "hypotheses": [], "observations": [
        {"statement": "Revenue grew 30%.", "evidence": [ev("s1", EX1_QUOTE)]},
        {"statement": "The studio offers classes.", "evidence": [ev("s1", "This quote is not on the page at all.")]}]}
    result = analysis.validate(data, [page], company_name=NAME)
    assert result["observations"] == []
    assert any("figure" in r["reason"] for r in result["rejected_items"])
    assert any("not found" in r["reason"] for r in result["rejected_items"])


# ---------------------------------------------------------------- through the real source-first pipeline

@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def test_the_three_live_examples_through_source_first_make_one_call_and_verify_nothing(tmp_path):
    net = network()
    net.routes[f"{HOST}/"] = html_response("<html><body>" + "".join(f"<p>{p}</p>" for p in (EX1_QUOTE, EX2_QUOTE, EX3_QUOTE)) + "</body></html>")
    data = {"answered": True, "gaps": [], "follow_up_query": "",
            "observations": [{"statement": EX1, "evidence": [ev("s1", EX1_QUOTE)]}],
            "hypotheses": [{"statement": EX2, "supporting": [ev("s1", EX2_QUOTE)], "contradicting": [], "what_would_confirm": "A timetable."},
                           {"statement": EX3, "supporting": [ev("s1", EX3_QUOTE)], "contradicting": [], "what_would_confirm": "Pricing terms."}]}
    model = NoSearchModel(analyses=[data])
    env = Env(tmp_path, model=model, net=net)
    report = env.run("What does this studio publicly say about its classes and schedule?", mode="source_first").report
    assert len(model.calls) == 1 and model.search_calls == []  # validation added no model call
    assert report["observations"] == [] and report["hypotheses"] == []  # nothing is presented as verified or justified
    items = report["unverified_interpretations"]
    assert len(items) == 3 and all(i["relied_on"] is False and i["review_reasons"] for i in items)
    assert report["status"] == "insufficient_evidence"  # nothing was verified or supported
    assert {p["passage"] for p in report["source_statements"]} == {EX1_QUOTE, EX2_QUOTE, EX3_QUOTE}  # evidence kept


def test_the_report_page_shows_unverified_items_with_their_reasons(tmp_path):
    from test_deep_research_web import Env as WebEnv

    env = WebEnv(tmp_path)
    env.net.routes[f"{HOST}/"] = html_response("<html><body><p>" + EX1_QUOTE + "</p><p>" + "Parking is behind the building. " * 8 + "</p></body></html>")
    env.model = NoSearchModel(analyses=[{"answered": True, "gaps": [], "follow_up_query": "", "hypotheses": [],
                                         "observations": [{"statement": EX1, "evidence": [ev("s1", EX1_QUOTE)]}]}])
    client = env.signed_in("owner@test.co")
    location = env.start(client, question="What does this studio publicly say about itself?", mode=None).headers["Location"]
    html = client.get(location).get_data(as_text=True)
    assert "Unverified interpretation" in html and "Not verified because" in html and EX1_QUOTE in html

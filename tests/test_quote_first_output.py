"""Quote-first V1 research output, and the word-order/voice refinement of the claim checker.

OFFLINE and MOCKED: no Groq or network use (both are blocked here). Faithful paraphrases and unsupported
claims are tested in separate sections so a rule cannot be loosened for one without showing the other."""

from __future__ import annotations

import socket

import pytest

from gambit.research import groq
from gambit.research.deep_research import analysis
from gambit.research.deep_research.claim_checks import check_support
from test_deep_research import Env, HOST, ev, html_response, network
from test_deep_research_source_first import NoSearchModel

QUESTION = "What does this studio publicly say about its classes and booking?"
L_BOOK = "New students can book a free first class online."
L_PHONE = "Private sessions are arranged by phone with the front desk."
L_OFFER = "Start with one week unlimited ＠ $49"
L_FOCUS = "We focus on individualized attention, creating an experience that helps you move with greater strength, confidence, and purpose."
PAGE = ("<html><body>" + "".join(f"<p>{line}</p>" for line in (L_BOOK, L_PHONE, L_OFFER, L_FOCUS))
        + "<p>" + "Parking is behind the building. " * 8 + "</p></body></html>")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("an external call was attempted in an offline test")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(groq, "GroqClient", refuse)


def run(tmp_path, data):
    net = network()
    net.routes[f"{HOST}/"] = html_response(PAGE)
    model = NoSearchModel(analyses=[data])
    report = Env(tmp_path, model=model, net=net).run(QUESTION, mode="source_first").report
    return report, model


def body(observations=(), hypotheses=(), answered=True, gaps=()):
    return {"answered": answered, "observations": list(observations), "hypotheses": list(hypotheses),
            "gaps": list(gaps), "follow_up_query": ""}


def hyp(statement, quote, contradicting=()):
    return {"statement": statement, "supporting": [ev("s1", quote)], "contradicting": [ev("s1", q) for q in contradicting],
            "what_would_confirm": "More evidence."}


def obs(statement, quote):
    return {"statement": statement, "evidence": [ev("s1", quote)]}


# =============================================================== A. legitimate paraphrases (must stay verified)

@pytest.mark.parametrize("statement, quote", [
    ("The studio offers Pilates and Lagree classes.", "Lagree & Pilates Classes in San Luis Obispo"),  # list order swapped
    ("Coffee, tea and juice are served.", "Juice, tea and coffee are served."),
    ("Gluten-free options are offered.", "We offer gluten-free options daily."),  # agentless passive vs active
    ("A rival bakery bought the corner shop.", "The corner shop was bought by a rival bakery."),  # voice change, roles kept
    ("The corner shop was bought by a rival bakery.", "A rival bakery bought the corner shop."),
    ("The studio teaches Pilates classes.", "Pilates classes are taught here."),
    ("Orders must be placed 48 hours in advance.", "Orders must be placed at least 48 hours in advance."),
])
def test_paraphrases_with_the_same_meaning_are_not_flagged_for_order_or_voice(statement, quote):
    result = check_support(statement, [quote], "Maple Street Bakery", ["company_website"])
    assert result["order"] is None
    assert result["level"] == "full", result["reasons"]


def test_two_shared_words_in_a_different_order_are_not_a_role_reversal():
    result = check_support("Classes may be scheduled online via the booking page.",
                           ["Book A Class | Reserve Your Spot Today"], "Powerhouse Fitness", ["company_website"])
    assert result["order"] is None  # still not verified for other reasons ("scheduled", "online"), but not for order
    assert result["level"] != "full"


# =============================================================== B. unsupported claims (must still be refused)

@pytest.mark.parametrize("statement, quote", [
    ("Powerhouse Fitness acquired a rival studio.", "A rival studio acquired Powerhouse Fitness."),
    ("A rival studio was acquired by Powerhouse Fitness.", "A rival studio acquired Powerhouse Fitness."),
    ("The shop sells bread to a cafe.", "A cafe sells bread to the shop."),  # present tense
    ("The owner hired the manager.", "The manager hired the owner."),
    ("The school trains the company.", "The company trains the school."),
    ("The corner shop bought a rival bakery.", "The corner shop was bought by a rival bakery."),
])
def test_reversed_roles_are_still_refused_in_every_voice_and_tense(statement, quote):
    result = check_support(statement, [quote], "Maple Street Bakery", ["company_website"])
    assert result["order"] and result["level"] == "unsupported"


@pytest.mark.parametrize("statement, quote, expected", [
    ("The shop is open on Sundays.", "We are closed on Sundays.", "closed"),
    ("The bakery does not deliver.", "Delivery is available within 5 miles of the shop.", "not"),
    ("Orders require 24 hours notice.", "Orders require 48 hours notice.", "24"),
    ("Sourdough is baked weekly.", "Sourdough is baked daily in our ovens.", "weekly"),
])
def test_contradiction_negation_number_and_period_checks_are_unchanged(statement, quote, expected):
    result = check_support(statement, [quote], "Maple Street Bakery", ["company_website"])
    assert result["level"] == "unsupported" and expected in " ".join(result["reasons"]).lower()


# =============================================================== C. quote-first report structure

def test_the_report_leads_with_exact_source_passages_and_separates_what_is_relied_on(tmp_path):
    data = body(
        observations=[
            obs("The studio says new students can book a free first class online.", L_BOOK),  # verified
            obs("The studio promotes a welcoming environment for all fitness levels.", L_FOCUS),  # over-reach
            obs("Revenue grew 30% after the expansion.", L_PHONE),  # removed (figure), but its quote is real
            obs("The studio is the only one in town.", "This sentence is not on the page at all."),  # invented quote
        ],
        hypotheses=[
            hyp("Private sessions may be arranged by phone.", L_PHONE),  # clearly justified
            hyp("The studio may provide unlimited weekly access for a flat fee.", L_OFFER),  # not justified
        ])
    report, model = run(tmp_path, data)
    assert len(model.calls) == 1 and model.search_calls == []

    assert [o["statement"] for o in report["observations"]] == ["The studio says new students can book a free first class online."]
    assert [h["statement"] for h in report["hypotheses"]] == ["Private sessions may be arranged by phone."]
    unverified = {u["statement"]: u["kind"] for u in report["unverified_interpretations"]}
    assert unverified == {"The studio promotes a welcoming environment for all fitness levels.": "observation",
                          "The studio may provide unlimited weekly access for a flat fee.": "hypothesis"}
    assert all(u["review_reasons"] and u["relied_on"] is False for u in report["unverified_interpretations"])

    passages = {p["passage"]: p for p in report["source_statements"]}
    assert set(passages) == {L_BOOK, L_PHONE, L_OFFER, L_FOCUS}  # every genuine passage survives, including rejected claims'
    assert "This sentence is not on the page at all." not in passages
    assert len(report["source_statements"]) == 4  # L_PHONE is cited twice but listed once
    for passage in report["source_statements"]:
        assert passage["end"] - passage["start"] == len(passage["passage"]) and passage["url"].startswith("https://")
        assert passage["attributed_to"] == ["the company's own website"] and passage["basis"] == "source_attributed"
    assert passages[L_BOOK]["status"] == "verified_observation"
    assert passages[L_BOOK]["restated_as"] == "The studio says new students can book a free first class online."
    assert passages[L_FOCUS]["status"] == "source_passage" and passages[L_FOCUS]["restated_as"] is None
    assert set(passages[L_PHONE]["used_by"]) >= {"supported_hypothesis", "removed_claim"}
    assert [p["status"] for p in report["source_statements"]][0] == "verified_observation"  # verified passages come first
    assert report["answer_basis"] == "verified_observations"


def test_a_removed_claim_keeps_its_genuine_passage_in_the_rejection_record(tmp_path):
    report, _ = run(tmp_path, body(observations=[obs("Revenue grew 30% after the expansion.", L_PHONE)]))
    removed = report["rejected_items"][0]
    assert "figure" in removed["reason"] and removed["passages"][0]["quote"] == L_PHONE
    assert report["source_statements"][0]["passage"] == L_PHONE


def test_when_every_interpretation_fails_the_source_passages_are_still_reported(tmp_path):
    report, _ = run(tmp_path, body(observations=[obs("The studio promotes a welcoming environment for all fitness levels.", L_FOCUS)]))
    assert report["observations"] == [] and report["hypotheses"] == []
    assert [p["passage"] for p in report["source_statements"]] == [L_FOCUS]
    assert report["answer_basis"] == "source_passages_only" and report["status"] == "insufficient_evidence"
    assert any("fully supported" in gap for gap in report["gaps"])


def test_with_no_genuine_quote_there_is_nothing_to_report(tmp_path):
    report, _ = run(tmp_path, body(observations=[obs("The studio is the only one in town.", "Not on the page anywhere at all.")]))
    assert report["source_statements"] == [] and report["answer_basis"] == "none"


def test_a_hypothesis_needs_full_support_to_be_shown_and_a_contradicted_one_goes_to_review(tmp_path):
    data = body(hypotheses=[
        hyp("Private sessions may be arranged by phone.", L_PHONE, contradicting=[L_BOOK]),
        hyp("Demand may be high for evening classes.", L_BOOK),  # adds terms the quote does not contain
    ])
    report, _ = run(tmp_path, data)
    assert [h["classification"] for h in report["hypotheses"]] == ["requires_human_review"]
    assert [u["statement"] for u in report["unverified_interpretations"]] == ["Demand may be high for evening classes."]


def test_the_report_page_shows_source_statements_first_and_marks_interpretations_as_not_relied_on(tmp_path):
    from test_deep_research_web import Env as WebEnv

    env = WebEnv(tmp_path)
    env.net.routes[f"{HOST}/"] = html_response(PAGE)
    env.model = NoSearchModel(analyses=[body(
        observations=[obs("The studio says new students can book a free first class online.", L_BOOK),
                      obs("The studio promotes a welcoming environment for all fitness levels.", L_FOCUS)])])
    client = env.signed_in("owner@test.co")
    location = env.start(client, question=QUESTION, mode=None).headers["Location"]
    html = client.get(location).get_data(as_text=True)
    assert "What the sources say" in html and L_BOOK in html and L_FOCUS in html
    assert html.index("What the sources say") < html.index("Verified observations")
    assert "not relied on" in html.lower() and "welcoming environment" in html


# =============================================================== D. prompt asks for quote-first, justified hypotheses

@pytest.mark.parametrize("phrase", ["as closely as possible", "zero hypotheses", "directly justify"])
def test_the_prompt_asks_for_quote_first_answers_and_rare_hypotheses(phrase):
    assert phrase in analysis.SYSTEM_INSTRUCTION.lower()
    assert analysis.PROMPT_VERSION == "deep-research-analysis-v3"

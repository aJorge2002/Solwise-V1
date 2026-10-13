"""Source-first validation hardening: semantic edge cases, passage linking, prompt and privacy audit.

OFFLINE and MOCKED. Groq is hard-blocked in this module (the real client class and the network both
raise if touched). The checks are conservative lexical rules, not semantic entailment verification;
tests marked "limitation" record behaviour the rules do not catch or over-flag, so it stays visible."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from gambit.research import groq
from gambit.research.deep_research import analysis, sources as src
from test_deep_research import Env, ev, html_response, network, HOST
from test_deep_research_source_first import NoSearchModel

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "deep_research" / "powerhouse_live_replay.json"
NAME = "Powerhouse Fitness"

Q_TEACH = "Pilates classes are taught here."
Q_ACQ = "A rival studio acquired Powerhouse Fitness."
Q_2025 = "The studio opened its second room in 2025."
Q_SEASON = "Summer classes start in June."
Q_OPEN = "The studio is open on weekends."
Q_REFUND = "The studio offers refunds on memberships."
Q_ONE = "We are a Lagree studio in San Luis Obispo."
Q_NEWMEM = "Memberships are available to new students."
Q_FULL = "Classes are full on weekends."
Q_FREE = "Classes are free for new students."
Q_BOOKING = "Convenient online booking for a variety of classes to meet your fitness goals."
Q_PRICE_A = "Memberships are handled in person."
Q_PRICE_B = "Start with one week unlimited ＠ $49"
Q_REVIEW = "Reviewers said booking by phone was slow."
Q_COMPANY = "We are teaching Pilates classes online."
OWN = [Q_TEACH, Q_ACQ, Q_2025, Q_SEASON, Q_OPEN, Q_REFUND, Q_ONE, Q_NEWMEM, Q_FULL, Q_FREE, Q_BOOKING, Q_PRICE_A, Q_PRICE_B,
       Q_COMPANY, "The studio does not offer a refund on class packs."]
OUTSIDE = [Q_TEACH, Q_REVIEW]
S1 = src.make_source("s1", "https://phfstudio.com/", "company_website", "\n".join(OWN), False, 1)
S2 = src.make_source("s2", "https://news.test/a", "groq_discovery", "\n".join(OUTSIDE), False, 1)


@pytest.fixture(autouse=True)
def api_calls_are_hard_blocked(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("an external call was attempted in an offline test")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(groq, "GroqClient", refuse)  # the real Groq client can never be built here


def check(statement, quotes, kind="obs", sources=(S1, S2), cited=("s1",)):
    evidence = [ev(sid, q) for sid, q in zip(cited if len(cited) == len(quotes) else cited * len(quotes), quotes)]
    data = {"answered": True, "gaps": [], "follow_up_query": "", "observations": [], "hypotheses": []}
    if kind == "obs":
        data["observations"] = [{"statement": statement, "evidence": evidence}]
    else:
        data["hypotheses"] = [{"statement": statement, "supporting": evidence, "contradicting": [], "what_would_confirm": "x"}]
    result = analysis.validate(data, list(sources), company_name=NAME)
    return (result["observations"] or result["hypotheses"] or result["rejected_items"])[0]


def verified(item):
    return isinstance(item, dict) and item["classification"] in ("verified_observation", "supported_hypothesis")


def reasons(item):
    return " ".join(item["review_reasons"]).lower()


# ---------------------------------------------------------------- replay of the captured live output

def test_the_captured_live_claims_never_replay_as_verified():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    text = {sid: "\n".join(quotes) for sid, quotes in data["passages"].items()}
    sources = [src.make_source(s["id"], s["url"], s["origin"], text.get(s["id"], ""), False, 1) for s in data["sources"]]
    result = analysis.validate({"answered": False, "gaps": [], "follow_up_query": "",
                                **data["accepted_by_the_original_validator"]}, sources, company_name=data["company"])
    items = result["observations"] + result["hypotheses"]
    assert len(items) == 4 and result["rejected_items"] == []  # the captured quotes are all genuine passages
    assert not any(verified(i) for i in items)  # none of the four over-reaching claims is verified or supported
    assert all(i["review_reasons"] and i["basis"] == "source_attributed" for i in items)
    for item in items:  # the valid evidence is preserved on every item
        assert (item.get("evidence") or item.get("supporting"))[0]["quote"] in "\n".join(text.values())


# ---------------------------------------------------------------- faithful claims with different wording (true positives)

@pytest.mark.parametrize("statement, quote", [
    ("The studio teaches Pilates classes.", Q_TEACH),  # irregular verb, active vs passive voice
    ("A rival studio acquired Powerhouse Fitness.", Q_ACQ),
    ("Powerhouse Fitness was acquired by a rival studio.", Q_ACQ),  # same roles, passive voice
    ("The studio opened a second room in 2025.", Q_2025),
    ("The studio is open on weekends.", Q_OPEN),
    ("The studio sells Lagree classes in San Luis Obispo.", "We sell Lagree classes in San Luis Obispo."),
])
def test_faithful_rewordings_stay_verified(statement, quote):
    page = src.make_source("s1", "https://phfstudio.com/", "company_website", quote, False, 1)
    data = {"answered": True, "gaps": [], "follow_up_query": "", "hypotheses": [],
            "observations": [{"statement": statement, "evidence": [ev("s1", quote)]}]}
    item = analysis.validate(data, [page], company_name=NAME)["observations"][0]
    assert item["classification"] == "verified_observation", item["review_reasons"]


def test_limitation_a_faithful_paraphrase_with_different_words_is_conservatively_not_verified():
    item = check("The studio provides online scheduling.", [Q_BOOKING])
    assert item["classification"] == "unverified_interpretation" and "schedul" in reasons(item)


# ---------------------------------------------------------------- subject/object reversal

@pytest.mark.parametrize("statement", ["Powerhouse Fitness acquired a rival studio.",  # roles swapped, same voice
                                       "A rival studio was acquired by Powerhouse Fitness."])  # voice changed, roles kept
def test_reversed_subject_and_object_are_not_verified(statement):
    item = check(statement, [Q_ACQ])
    assert item["classification"] == "unverified_interpretation" and "order" in reasons(item)


# ---------------------------------------------------------------- incorrect time periods

@pytest.mark.parametrize("statement, quote, expected", [
    ("The studio opened its second room in 2024.", Q_2025, "2024"),
    ("Summer classes start in July.", Q_SEASON, "july"),
    ("The studio currently offers summer classes.", Q_SEASON, "currently"),
    ("Classes start in the winter.", Q_SEASON, "winter"),
    ("Classes are full on weekday mornings.", Q_FULL, "morning"),
])
def test_wrong_or_added_time_periods_are_not_verified(statement, quote, expected):
    item = check(statement, [quote])
    assert item["classification"] == "unverified_interpretation" and expected in reasons(item)
    assert item["support"]["level"] == "unsupported"  # a hard problem, not just an unmatched word


# ---------------------------------------------------------------- unsupported qualifiers

@pytest.mark.parametrize("statement, quote, expected", [
    ("The studio is the only Lagree studio in town.", Q_ONE, "only"),
    ("Memberships are available to everyone.", Q_NEWMEM, "everyone"),
    ("Classes are usually full on weekends.", Q_FULL, "usually"),
    ("Classes are extremely popular and full on weekends.", Q_FULL, "extremely"),
    ("Classes are free for students.", Q_FREE, "new"),  # a narrowing qualifier is dropped
])
def test_added_or_dropped_qualifiers_are_not_verified(statement, quote, expected):
    item = check(statement, [quote])
    assert item["classification"] == "unverified_interpretation" and expected in reasons(item)
    assert item["support"]["level"] == "unsupported"  # a hard problem, not just an unmatched word


# ---------------------------------------------------------------- contradictions and negation

@pytest.mark.parametrize("statement, quote, expected", [
    ("The studio does not offer refunds on memberships.", Q_REFUND, "not"),
    ("The studio is closed on weekends.", Q_OPEN, "closed"),
    ("Classes are paid for new students.", Q_FREE, "paid"),
    ("The studio offers refunds on class packs.", "The studio does not offer a refund on class packs.", "not"),
])
def test_contradictions_and_negation_are_not_verified(statement, quote, expected):
    item = check(statement, [quote])
    assert item["classification"] == "unverified_interpretation" and expected in reasons(item)
    assert item["support"]["level"] == "unsupported"  # a hard problem, not just an unmatched word


# ---------------------------------------------------------------- evidence from unrelated quotes

def test_a_claim_built_from_two_unrelated_quotes_is_not_verified():
    item = check("Memberships start with one week unlimited at $49.", [Q_PRICE_A, Q_PRICE_B])
    assert item["classification"] == "unverified_interpretation" and "separate quotes" in reasons(item)


def test_a_claim_fully_carried_by_one_of_its_quotes_is_still_verified():
    item = check("Memberships are handled in person.", [Q_PRICE_A, Q_PRICE_B])
    assert item["classification"] == "verified_observation"


# ---------------------------------------------------------------- incorrect source attribution

def test_a_statement_attributed_to_the_company_but_cited_from_an_outside_page_is_not_verified():
    item = check("The company says Pilates classes are taught here.", [Q_TEACH], cited=("s2",))
    assert item["classification"] == "unverified_interpretation" and "outside page" in reasons(item)


def test_a_statement_attributed_to_reviewers_but_cited_from_the_company_site_is_not_verified():
    page = src.make_source("s1", "https://phfstudio.com/", "company_website", Q_REVIEW, False, 1)
    data = {"answered": True, "gaps": [], "follow_up_query": "", "hypotheses": [],
            "observations": [{"statement": "Reviewers said booking by phone was slow.", "evidence": [ev("s1", Q_REVIEW)]}]}
    item = analysis.validate(data, [page], company_name=NAME)["observations"][0]
    assert item["classification"] == "unverified_interpretation" and "company's own website" in reasons(item)


def test_a_statement_attributed_to_reviewers_and_cited_from_an_outside_page_is_verified():
    item = check("Reviewers said booking by phone was slow.", [Q_REVIEW], cited=("s2",))
    assert item["classification"] == "verified_observation" and item["attributed_to"] == ["an outside web page"]


def test_a_quote_that_exists_only_in_another_source_is_rejected_for_the_cited_source():
    item = check("Reviewers said booking by phone was slow.", [Q_REVIEW], cited=("s1",))  # the quote is only in s2
    assert isinstance(item, list) is False and item["reason"] and "not found in the cited source" in item["reason"]


# ---------------------------------------------------------------- explicitly insufficient evidence

def test_a_claim_of_absence_needs_a_quote_that_says_so():
    item = check("The studio does not publish a class timetable.", [Q_TEACH])
    assert item["classification"] == "unverified_interpretation" and "not" in reasons(item)


def test_when_nothing_is_verified_the_report_says_so_explicitly(tmp_path):
    net = network()
    net.routes[f"{HOST}/"] = html_response("<html><body><p>We are a Lagree studio in San Luis Obispo with classes daily.</p>"
                                           "<p>" + "Parking is behind the building. " * 8 + "</p></body></html>")
    data = {"answered": True, "gaps": [], "follow_up_query": "", "hypotheses": [], "observations": [
        {"statement": "The studio is the only Lagree studio in town.",
         "evidence": [ev("s1", "We are a Lagree studio in San Luis Obispo")]}]}
    report = Env(tmp_path, model=NoSearchModel(analyses=[data]), net=net).run(
        "What does this studio publicly say about its classes?", mode="source_first").report
    assert report["status"] == "insufficient_evidence"
    assert any("fully supported" in gap for gap in report["gaps"])
    assert report["observations"] == [] and report["unverified_interpretations"][0]["kind"] == "observation"


# ---------------------------------------------------------------- each claim stays linked to its passage

def test_each_quote_records_where_in_its_source_it_was_found():
    item = check("The studio is open on weekends.", [Q_OPEN])
    located = item["evidence"][0]
    assert S1.text[located["start"]:located["end"]] == Q_OPEN
    assert located["source_id"] == "s1" and located["url"] == "https://phfstudio.com/"


# ---------------------------------------------------------------- the prompt asks for narrow, directly supported claims

@pytest.mark.parametrize("phrase", ["narrowly", "own words", "never add", "separate quotes", "each observation",
                                    "attribute", "personal names", "testimonials"])
def test_the_analysis_prompt_asks_for_narrowly_stated_directly_supported_claims(phrase):
    assert phrase in analysis.SYSTEM_INSTRUCTION.lower()
    assert analysis.PROMPT_VERSION == "deep-research-analysis-v3"


# ---------------------------------------------------------------- privacy screening of external-model input

def test_names_next_to_roles_testimonials_and_handles_are_removed_but_business_facts_stay():
    page = "\n".join([
        "Powerhouse Fitness was founded by Jane Doe, owner and head instructor.",
        "Meet Maria Lopez, Lead Instructor.",
        "“Best class I have ever taken!” — Sarah M.",
        "★★★★★ Amazing studio, loved it",
        "What our clients say",
        "Follow us @powerhouse_slo and @jane.doe for updates.",
        "Classes use the Lagree Method on Megaformer machines.",
        "Schedule your Pilates class in San Luis Obispo.",
    ])
    text, counts = src.screen_privacy(page, NAME)
    for private in ("Jane Doe", "Maria Lopez", "Sarah", "Best class I have ever", "Amazing studio", "@powerhouse_slo", "@jane.doe"):
        assert private not in text
    for kept in ("Powerhouse Fitness", "Lagree Method", "Megaformer", "San Luis Obispo", "founded by [name]"):
        assert kept in text
    assert counts["personal_names_redacted"] >= 2 and counts["testimonial_lines_dropped"] >= 2 and counts["handles_redacted"] == 2


def test_screening_never_removes_the_companys_own_name():
    text, counts = src.screen_privacy("Founder Powerhouse Fitness LLC opened in 2020.", NAME)
    assert "Powerhouse Fitness" in text and counts["personal_names_redacted"] == 0


def test_the_model_never_receives_personal_names_testimonials_ids_or_contact_details(tmp_path):
    net = network()
    page = ("<html><body><p>We are a Lagree studio in San Luis Obispo with small group classes every day.</p>"
            "<p>Founded by Jane Doe, owner.</p><p>“Loved it, will return!” — Sarah M.</p>"
            "<p>Call 555-123-4567 or email hello@harboryoga.test. Follow @harbor_yoga.</p>"
            "<p>" + "Parking is behind the building. " * 8 + "</p></body></html>")
    net.routes[f"{HOST}/"] = html_response(page)
    model = NoSearchModel(analyses=[{"answered": False, "observations": [], "hypotheses": [], "gaps": ["x"], "follow_up_query": ""}])
    env = Env(tmp_path, model=model, net=net)
    report = env.run("What does this studio publicly say about its classes?", owner="owner-secret-id", mode="source_first").report
    sent = model.calls[0][1] + model.calls[0][0]
    for private in ("Jane Doe", "Sarah", "Loved it", "555-123-4567", "hello@harboryoga.test", "@harbor_yoga",
                    "owner-secret-id", env.id_of("Harbor Yoga Studio")):
        assert private not in sent
    assert report["privacy"]["personal_names_redacted"] >= 1 and report["privacy"]["testimonial_lines_dropped"] >= 1
    assert "owner id" in " ".join(report["privacy"]["not_sent_to_model"]).lower()
    assert "private documents" in " ".join(report["privacy"]["not_sent_to_model"]).lower()


def test_quotes_are_checked_against_the_screened_text_the_model_actually_saw(tmp_path):
    net = network()
    net.routes[f"{HOST}/"] = html_response(
        "<html><body><p>Founded by Jane Doe, owner.</p><p>We teach Lagree classes in San Luis Obispo every single day.</p>"
        "<p>" + "Parking is behind the building. " * 8 + "</p></body></html>")
    data = {"answered": True, "gaps": [], "follow_up_query": "", "hypotheses": [], "observations": [
        {"statement": "The studio was founded by Jane Doe.", "evidence": [ev("s1", "Founded by Jane Doe, owner.")]},
        {"statement": "The studio teaches Lagree classes.", "evidence": [ev("s1", "We teach Lagree classes in San Luis Obispo every single day.")]}]}
    report = Env(tmp_path, model=NoSearchModel(analyses=[data]), net=net).run(
        "What does this studio publicly say about its classes?", mode="source_first").report
    assert [o["statement"] for o in report["observations"]] == ["The studio teaches Lagree classes."]
    assert any("not found" in r["reason"] for r in report["rejected_items"])


# ---------------------------------------------------------------- the offline guards themselves

def test_the_real_groq_client_and_network_are_blocked_in_this_module():
    with pytest.raises(AssertionError):
        groq.GroqClient("gsk-test")
    with pytest.raises(AssertionError):
        socket.create_connection(("api.groq.com", 443))


def test_an_unrelated_passive_clause_in_the_quote_does_not_trigger_the_voice_rule():
    page = src.make_source("s1", "https://phfstudio.com/", "company_website", Q_PRICE_A + " Memberships cost $49 for one week and are handled in person.", False, 1)
    quote = "Memberships cost $49 for one week and are handled in person."
    data = {"answered": True, "gaps": [], "follow_up_query": "", "hypotheses": [],
            "observations": [{"statement": "Memberships cost $49 for one week.", "evidence": [ev("s1", quote)]}]}
    item = analysis.validate(data, [page], company_name=NAME)["observations"][0]
    assert item["classification"] == "verified_observation" and item["review_reasons"] == []

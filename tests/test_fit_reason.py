"""Why they might fit (2026-12-13, owner): one short line on how the evidence connects to the offer, with the evidence
and its source under it. Observed facts, Solwise's reading and the business's own requests stay apart, and evidence that
only describes what a business does makes a weaker match, whatever contact details it has."""

from __future__ import annotations

from gambit.outreach import cards

SRC = "https://www.clickhere.example/about"
DESCRIBES = "ClickIQ is Click Here Digital's reporting and business intelligence platform."


def lead(signals=(), needs=(), evidence=(), match=None, fit_score=0, email="owner@clickhere.example"):
    return {"id": 1, "decision": "qualified", "contact_email": email, "fit_score": fit_score, "evidence": list(evidence),
            "details": {"lead": True, "brief": {"signals": list(signals)}, "needs": list(needs), "match": match or {},
                        "phones": [{"value": "(225) 555-0133"}]}}


def test_a_quote_that_only_describes_the_business_is_a_weaker_match_even_with_an_email():
    p = lead(signals=[{"text": "", "quote": DESCRIBES, "source_url": SRC}])
    r = cards.reason(p)
    assert r["kind"] == "fact" and r["fit"] == "" and DESCRIBES[:40] in r["text"] and r["url"] == SRC
    assert not cards.strong(p, fit_min=7)   # an email and a phone do not make it a fit
    assert not cards.strong({**p, "fit_score": 9}, fit_min=7)   # nor does an AI score without a connection to the offer
    restated = lead(signals=[{"text": DESCRIBES, "quote": DESCRIBES, "source_url": SRC}])   # "why" only repeats the quote
    assert cards.reason(restated)["kind"] == "fact"


def test_a_reading_that_connects_the_quote_to_the_offer_is_the_reason_with_its_source():
    p = lead(signals=[{"text": "they sell reporting to clients, so research with sources could feed those reports",
                       "quote": DESCRIBES, "source_url": SRC}])
    r = cards.reason(p)
    assert r == {"fit": "They sell reporting to clients, so research with sources could feed those reports.",
                 "basis": "Solwise's reading", "text": f"“{DESCRIBES}”", "url": SRC, "kind": "signal"}
    assert cards.strong(p, fit_min=7)


def test_facts_readings_and_requests_keep_their_own_labels():
    need = cards.reason(lead(needs=[{"fits": True, "gap": "no way to book online", "source_url": SRC}]))
    ask = cards.reason(lead(evidence=[{"kind": "vendor_page", "excerpt": "Vendors: send us your proposal", "url": SRC}]))
    words = cards.reason(lead(match={"quote": "we need a better CRM", "url": SRC}))
    assert (need["basis"], need["fit"]) == ("Checked", "No way to book online.")
    assert ask["basis"] == "They ask" and "invite vendors" in ask["fit"]
    assert words["basis"] == "Their words" and words["text"] == "“we need a better CRM”"
    assert cards.reason(lead()) == {}

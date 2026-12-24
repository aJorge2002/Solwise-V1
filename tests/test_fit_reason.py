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


# 2026-12-13 (owner review of Part 2): the reason a lead qualifies is the reason the email and the call opener give.
from gambit.outreach.buyers import RunInputs   # noqa: E402
from gambit.outreach.checks import copy_problems   # noqa: E402
from gambit.outreach.drafting import build_packet, offline_write   # noqa: E402
from gambit.outreach.textrules import intent_claims, need_claims   # noqa: E402

INPUTS = RunInputs("research with sources for agencies", ("Baton Rouge",), (), "property_managers", (),
                   "a short email exchange", 5)
SENDER = {"business_name": "Fieldnote Research", "sender_name": "Sam Lee", "postal_address": "1 Main Street, Fresno, CA 93721",
          "facts": [{"id": "S1", "text": "We write research with sources for agencies.", "approved": True}]}


def pro(p):
    """A researched lead as the store gives it back (an organization, a brief with an about line)."""
    p["organization"] = "Click Here Digital"
    p["details"]["brief"].setdefault("what", {"text": "A digital marketing agency in Baton Rouge."})
    return p


def opened_with(packet, draft):
    """The recipient fact the draft leads with."""
    return next(u for u in draft["facts_used"] if u.startswith("R"))


def test_a_generic_description_stays_weak_and_no_draft_turns_it_into_intent_or_need():
    p = pro(lead(signals=[{"text": "", "quote": DESCRIBES, "source_url": SRC}]))
    assert not cards.strong(p, fit_min=7)
    packet = build_packet(SENDER, INPUTS, p)
    assert packet["match"] == "weak"
    lead_fact = next(f for f in packet["recipient_facts"] if f["evidence_id"] == packet["lead_fact"])
    assert lead_fact["excerpt"].startswith("ClickIQ is Click Here")   # the email leads with what the card showed
    draft = offline_write(packet)
    assert opened_with(packet, draft) == packet["lead_fact"]
    spoken = " ".join(draft[k] for k in ("subject", "body", "call_opener", "text_message", "follow_up_1", "follow_up_2"))
    assert intent_claims(spoken) == [] and need_claims(spoken) == []
    assert "ClickIQ" in draft["body"] and "ClickIQ" in draft["call_opener"]
    assert copy_problems(packet, draft, SENDER, p) == []
    # an AI writer that turns the description into a need or a request is held for an edit, in the email or the opener
    for bad in ({"body": draft["body"].replace("\n\nWould", " Your team would benefit from this.\n\nWould")},
                {"call_opener": "Hi, this is Fieldnote. Since ClickIQ is a reporting platform, you need sources. Fair?"},
                {"call_opener": "Hi, I saw you're looking for research help for ClickIQ. Can we talk?"}):
        problems = copy_problems(packet, {**draft, **bad}, SENDER, p)
        assert any("Nothing shows they" in x for x in problems), bad


def test_the_email_and_call_opener_lead_with_the_cards_own_evidence():
    cases = {
        "signal": lead(signals=[{"text": "they sell reporting, so sourced research could feed it", "quote": DESCRIBES,
                                 "source_url": SRC}]),
        "need": lead(needs=[{"fits": True, "gap": "No way to book a job online. Every booking needs a phone call.",
                             "source_url": SRC}]),
        "match": lead(match={"quote": "Our reports are built on research with sources.", "url": SRC}),
        "vendor_page": lead(evidence=[{"evidence_id": "R1", "kind": "vendor_page", "url": SRC,
                                       "excerpt": "Vendors: send us your proposal for research services."}]),
    }
    for kind, p in cases.items():
        p = pro(p)
        assert cards.reason(p)["kind"] == kind
        packet = build_packet(SENDER, INPUTS, p)
        assert packet["match"] == ("weak" if kind == "need" else "strong") and packet["lead_fact"], kind   # not found is no proof (2026-12-23)
        draft = offline_write(packet)
        assert opened_with(packet, draft) == packet["lead_fact"], kind
        assert copy_problems(packet, draft, SENDER, p) == [], (kind, copy_problems(packet, draft, SENDER, p))
    need = build_packet(SENDER, INPUTS, pro(cases["need"]))
    draft = offline_write(need)
    assert "Do people book with you online today, or mostly by phone?" in draft["body"] and "did not" not in draft["body"]   # 2026-12-23: what was not found is asked about
    assert "way to book" not in draft["call_opener"] and '"' not in draft["call_opener"]


def test_a_draft_that_leaves_out_the_cards_evidence_is_held():
    p = pro(lead(signals=[{"text": "they sell reporting, so sourced research could feed it", "quote": DESCRIBES,
                           "source_url": SRC}]))
    packet = build_packet(SENDER, INPUTS, p)
    draft = offline_write(packet)
    other = next(f["evidence_id"] for f in packet["recipient_facts"] if f["evidence_id"] != packet["lead_fact"])
    problems = copy_problems(packet, {**draft, "facts_used": [other, "S1"]}, SENDER, p)
    assert any("the lead was chosen for" in x for x in problems)

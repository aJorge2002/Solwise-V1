"""Buyer intent (2026-12-12): a lead is an inferred fit unless a verified request says otherwise, and no current source
supplies one. A seller's own quote button is what they sell, a vendor page is an observation, a Pro research signal is an
observation, and no draft may say the buyer asked, invited or is hiring. Drafts saved before this are held at send.
Fixtures and fakes only; no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from gambit.outreach.buyers import RunInputs
from gambit.outreach.checks import copy_problems
from gambit.outreach.drafting import build_packet, offline_write
from gambit.outreach.htmlparse import parse
from gambit.outreach.qualify import LEGACY_DEMAND_REASON, Decision, EvidenceItem, qualify
from gambit.outreach.sending import LocalOutbox, send_accepted
from gambit.outreach.store import OutreachStore
from gambit.outreach.textrules import intent_claims

WHEN = "2026-12-12T18:00:00Z"
WEB = Path(__file__).resolve().parents[1] / "src" / "gambit" / "outreach" / "fixtures" / "web"
QUOTE_BUTTON = "Request a free quote from our licensed contractors today."
CONTRACTOR_HTML = (f"<html><body><h2>Contact</h2><p>{QUOTE_BUTTON}</p><p>Visit us at 100 Main St, Fresno, CA 93721.</p>"
                   "<p>Email owner@acmeplumb.example</p></body></html>")
TRADES = RunInputs("estimate follow up texts", ("Fresno",), (), "trades", (), "a short call next week", 5)
SENDER = {"business_name": "Clear View", "sender_name": "Sam Lee", "postal_address": "1 Main Street, Fresno, CA 93721",
          "reply_to": "", "alternatives": {},
          "facts": [{"id": "S1", "text": "We send estimate follow up texts for local contractors.", "approved": True}]}
INVITE_BODY = ("Your website says, \"Request a free quote from our licensed contractors today.\" I am with Clear View. We "
               "send estimate follow up texts for local contractors. I am writing in response to your invitation and would "
               "be glad to discuss the scope of that work. If you already have this covered, I am happy to leave it there."
               "\n\nWould a short call next week work for you?")


def contractor():
    pages = [parse("https://acmeplumb.example/", CONTRACTOR_HTML)]
    return qualify("Acme Plumbing", "acmeplumb.example", pages, TRADES, WHEN)


def as_prospect(d: Decision, org: str) -> dict:
    return {"organization": org, "contact_name": d.contact_name, "role": d.role, "demand_level": d.demand_level,
            "evidence": [{"evidence_id": e.evidence_id, "kind": e.kind, "excerpt": e.excerpt, "data": e.data} for e in d.evidence]}


def test_contractor_quote_button_is_what_they_sell_not_a_request():
    d = contractor()
    assert d.decision == "qualified" and d.demand_level == "fit"
    assert "asking for providers" not in d.reason and "a fit" in d.reason
    kinds = [e.kind for e in d.evidence]
    assert "offer" in kinds and "demand" not in kinds and "vendor_page" not in kinds
    assert next(e for e in d.evidence if e.kind == "offer").excerpt == QUOTE_BUTTON


def test_contractor_draft_quotes_the_button_and_claims_nothing():
    """Factual, personalized outreach still works: it opens with their own words and passes every copy check."""
    d = contractor()
    prospect = as_prospect(d, "Acme Plumbing")
    packet = build_packet(SENDER, TRADES, prospect)
    assert packet["demand_level"] == "fit"
    draft = offline_write(packet)
    assert "Request a free quote from our licensed contractors today" in draft["body"]
    assert intent_claims(draft["subject"] + " " + draft["body"]) == []
    assert copy_problems(packet, draft, SENDER, prospect) == []


def test_a_draft_that_claims_an_invitation_is_held_by_the_copy_checks():
    prospect = as_prospect(contractor(), "Acme Plumbing")
    packet = build_packet(SENDER, TRADES, prospect)
    draft = {"subject": "Estimate follow up texts for Acme", "body": INVITE_BODY, "facts_used": ["R3", "S1"]}
    problems = copy_problems(packet, draft, SENDER, prospect)
    assert any("in response to your" in p for p in problems)


def test_vendor_page_is_quoted_as_an_observation_not_an_invitation():
    pages = [parse(f"fixture://valleypm.example/{n}", (WEB / "valleypm.example" / n).read_text(encoding="utf-8"))
             for n in ("index.html", "vendors.html", "properties.html")]
    inputs = RunInputs("commercial window cleaning", ("Fresno",), (), "property_managers", (), "a short call next week", 5)
    d = qualify("Valley Oak Property Group", "valleypm.example", pages, inputs, WHEN)
    assert d.demand_level == "fit" and "not a request to you" in d.reason
    sender = {**SENDER, "facts": [{"id": "S1", "text": "We clean windows for 40 office buildings.", "approved": True}]}
    prospect = as_prospect(d, "Valley Oak Property Group")
    packet = build_packet(sender, inputs, prospect)
    draft = offline_write(packet)
    assert "accepting proposals" in draft["body"] and "invitation" not in draft["body"].lower()
    assert copy_problems(packet, draft, sender, prospect) == []


# ---------------------------------------------------------------- Pro: a cited signal is an observation
PRO_INPUTS = RunInputs("AI receptionist", (), ("33418",), "trades", (), "a short call next week", 5)
PRO_SENDER = {"business_name": "Clear View", "sender_name": "Sam", "postal_address": "1 Main Street",
              "facts": [{"id": "S1", "text": "We answer calls for roofers.", "approved": True}]}
REVIEW = "Called three times and never got a call back"


def pro_prospect():
    return {"organization": "Altec Roofing", "evidence": [], "demand_level": "fit",
            "details": {"brief": {"signals": [{"text": "they may miss calls", "quote": REVIEW,
                                               "source_url": "https://www.yelp.com/biz/altec"}]}}}


def pro_draft(body: str) -> dict:
    return {"subject": "Answering calls for Altec Roofing", "body": body, "facts_used": ["R1", "S1"],
            "call_opener": "Hi, this is Clear View. One review of Altec Roofing mentions a missed call back. Would a short call next week work?",
            "text_message": "Hi, Clear View here. We answer calls for roofers like Altec Roofing. Open to a short call next week?"}


PRO_BODY = ("One review of Altec Roofing said, \"Called three times and never got a call back.\" I am with Clear View, and "
            "we answer calls for roofers so a caller reaches a person while your crew is on a roof. I wondered whether "
            "answering is something your team handles in house or ever considers bringing someone in for."
            "\n\nWould a short call next week work for you?")


def test_pro_brief_signal_is_a_usable_fact_and_follows_the_fit_rules():
    prospect = pro_prospect()
    packet = build_packet(PRO_SENDER, PRO_INPUTS, prospect)
    assert packet["pro"] is True and packet["demand_level"] == "fit"            # no longer "signal"
    assert [f["excerpt"] for f in packet["recipient_facts"]] == [REVIEW]          # still there to personalize with
    assert copy_problems(packet, pro_draft(PRO_BODY), PRO_SENDER, prospect) == []
    claimed = PRO_BODY.replace("I wondered whether", "You asked us whether")
    assert any("you asked" in p for p in copy_problems(packet, pro_draft(claimed), PRO_SENDER, prospect))
    problem = PRO_BODY.replace("I wondered whether answering is", "Your system is failing, and answering is")
    assert any("do not imply a problem" in p for p in copy_problems(packet, pro_draft(problem), PRO_SENDER, prospect))


# ---------------------------------------------------------------- drafts saved before the fix
def legacy(tmp_path):
    store = OutreachStore(tmp_path / "o.db")
    store.save_sender("alice", **{k: SENDER[k] for k in ("business_name", "sender_name", "postal_address", "reply_to",
                                                         "alternatives", "facts")})
    run = store.create_run("alice", TRADES)
    d = Decision(decision="qualified", reason=LEGACY_DEMAND_REASON, demand_level="demand", site_city="Fresno",
                 contact_email="owner@acmeplumb.example", email_status="published", role="published business contact",
                 next_action="a short call next week",
                 evidence=[EvidenceItem("R1", "site", "https://acmeplumb.example/", "Visit us at 100 Main St, Fresno, CA 93721.", WHEN),
                           EvidenceItem("R2", "demand", "https://acmeplumb.example/", QUOTE_BUTTON, WHEN)])
    pid = store.add_prospect("alice", run, "Acme Plumbing", "acmeplumb.example", "https://acmeplumb.example/", "openstreetmap", d)
    draft = store.add_draft("alice", run, pid, "Estimate follow up texts for Acme", INVITE_BODY, ["R2", "S1"], "proposed", [])
    return store, run, pid, draft


def send(store, run, tmp_path):
    return send_accepted("alice", run, store=store, adapter=LocalOutbox(tmp_path / "outbox", "alice"),
                         sender=store.sender("alice"), inputs=TRADES, unsubscribe_url=lambda a: "https://solwise.example/u/tok")


def test_legacy_lead_reads_as_a_fit_and_its_quote_stays_an_observation(tmp_path):
    store, run, pid, draft_id = legacy(tmp_path)
    prospect = store.prospect("alice", pid)
    assert prospect["reason"] == "in your area and a fit, contact published on their site"
    assert store.draft("alice", draft_id)["reason"] == prospect["reason"]
    packet = build_packet(store.sender("alice"), TRADES, prospect)
    assert packet["demand_level"] == "fit"                                       # the saved "demand" label is ignored
    assert [f["kind"] for f in packet["recipient_facts"]] == ["site", "observed"]


def test_legacy_invitation_draft_is_held_at_send_then_an_edit_sends(tmp_path):
    store, run, pid, draft_id = legacy(tmp_path)
    store.set_draft("alice", draft_id, status="accepted")                        # accepted before the fix
    summary = send(store, run, tmp_path)
    assert summary.sent == 0 and summary.held == 1
    held = store.draft("alice", draft_id)
    assert held["status"] == "held" and any("in response to your" in p for p in held["problems"])
    assert not store.contacted("alice", "owner@acmeplumb.example")
    fixed = INVITE_BODY.replace("I am writing in response to your invitation and would be glad to discuss the scope of "
                                "that work.", "A reminder could give the customer a way to ask about the proposed work.")
    prospect = store.prospect("alice", pid)
    packet = build_packet(store.sender("alice"), TRADES, prospect)
    edited = {"subject": held["subject"], "body": fixed, "facts_used": held["facts_used"]}
    assert copy_problems(packet, edited, store.sender("alice"), prospect) == []   # what the Edit route checks
    store.set_draft("alice", draft_id, status="accepted", body=fixed, problems=[], edited=True)
    assert send(store, run, tmp_path).sent == 1
    assert store.draft("alice", draft_id)["status"] == "sent"


def test_intent_claims_ignore_plain_quotes_and_catch_curly_apostrophes():
    assert intent_claims('Your page says "We are accepting proposals from local providers."') == []
    assert intent_claims("Since you’re hiring a receptionist, here is our offer.") == ["you're hiring"]
    assert intent_claims("Thanks for your request.") == ["your request"]


@pytest.mark.parametrize("text", [
    "I saw you're currently hiring a bookkeeper.",
    "I saw you are actively looking for help.",
    "Your team is looking for a cleaner.",
    "Your office has been searching for a new vendor.",
    "You were looking for someone last spring.",
    "You've asked about pricing before.",
    "You have requested a quote.",
    "Thanks for reaching out.",
    "Thank you for getting in touch.",
    "You reached out last week.",
    "Following up on your inquiry.",
    "Your job posting says you want help.",
    "Since you need someone for this.",
])
def test_intent_claims_catch_other_wordings(text):
    # Review of PR #132 (F1): words between "you're" and the verb, other tenses, their team, and pretend replies
    assert intent_claims(text)


@pytest.mark.parametrize("text", [
    "Your team handles estimates in house today.",
    "Your website says, \"Request a free estimate.\"",
    "You can reply to this email with a yes or no.",
    "We are looking for two more local clients this season.",
    "Would it be useful to talk through spreadsheet cleanup by email?",
    "Your shop has been open since 1998.",
])
def test_intent_claims_leave_plain_wording_alone(text):
    assert intent_claims(text) == []

"""Outreach Pro review fixes (2026-11-26). Each test failed before its fix."""

from __future__ import annotations

import json

from gambit.outreach import runs, sources
from gambit.outreach.brief import parse_brief
from gambit.outreach.buyers import RunInputs
from gambit.outreach.checks import copy_problems, protected_spans
from gambit.outreach.drafting import build_packet
from gambit.outreach.htmlparse import parse
from gambit.outreach.qualify import qualify
from test_outreach_pro_run import BRIEFS, CANDS, SITES, by_org, make

INPUTS = RunInputs("AI receptionist", (), ("33418",), "trades", (), "a short call next week", 5)
SITE = "https://altec.example/"


def test_c1_a_business_that_refuses_email_is_never_given_a_listing_email(tmp_path):
    SITES["https://portal.example/"] = ("<html><body><p>Portal Roofing, 9 Main Street, West Palm Beach, FL 33401.</p>"
                                        "<p>We do not accept solicitations by email. Vendors register through our portal.</p>"
                                        "</body></html>")
    CANDS.append(sources.Candidate("Portal Roofing", "https://portal.example/", "claude_search"))
    listing = "https://www.yelp.com/biz/portal-roofing"
    BRIEFS["Portal Roofing"] = (f"EMAIL: office@portalroofing.example | SOURCE: {listing}\nSIGNAL: x | QUOTE: Nobody ever answers the phone there | SOURCE: {listing}\nFIT: 9",
                                [{"url": listing, "cited_text": "Portal Roofing office@portalroofing.example. Nobody ever answers the phone there."}])
    try:
        store, deps, *_ , run = make(tmp_path, count=10)
        runs.execute("alice", run, store=store, deps=deps)
        p = by_org(store, run)["Portal Roofing"]
        assert p["contact_email"] is None and p["decision"] == "held" and p["details"]["lead"] is False
    finally:
        CANDS.pop()
        del SITES["https://portal.example/"], BRIEFS["Portal Roofing"]


def _pro_prospect():
    return {"organization": "Altec Roofing", "evidence": [], "demand_level": "fit",
            "details": {"brief": {"signals": [{"text": "t", "quote": "Called three times and never got a call back",
                                               "source_url": "https://www.yelp.com/biz/altec"}],
                                  "owner": {"text": "Mary-Jane Ortiz", "source_url": SITE}}}}


SENDER = {"business_name": "Clear View", "sender_name": "Sam", "facts": [{"id": "S1", "text": "We answer calls for roofers.", "approved": True}]}


def test_i3_numbers_and_banned_phrases_are_checked_in_the_opener_and_text():
    packet = build_packet(SENDER, INPUTS, _pro_prospect())
    draft = {"subject": "Calls for Altec", "body": "x", "facts_used": ["R1", "S1"],
             "call_opener": "We cut costs 90 percent for roofers.", "text_message": "Just reaching out. Open to a call?"}
    problems = copy_problems(packet, draft, SENDER, _pro_prospect())
    assert any("90" in p for p in problems) and any("just reaching out" in p for p in problems)


def test_m12_m13_signals_once_and_owner_name_protected():
    prospect = {**_pro_prospect(), "evidence": [{"evidence_id": "R1", "kind": "signal", "excerpt": "Called three times and never got a call back", "data": {}}]}
    packet = build_packet(SENDER, INPUTS, prospect)
    quotes = [f["excerpt"] for f in packet["recipient_facts"]]
    assert quotes.count("Called three times and never got a call back") == 1
    assert "Mary-Jane Ortiz" in protected_spans(SENDER, prospect)


def test_i4_i5_what_must_match_and_numbers_match_whole_words():
    cites = [{"url": SITE, "cited_text": "Altec Roofing repairs tile roofs. Copyright 1976. Call 561 747 1990."}]
    b = parse_brief({"text": "\n".join([f"WHAT: Builds luxury swimming pools across Florida | SOURCE: {SITE}",
                                         f"HOURS: Monday to Friday 7 am to 6 pm | SOURCE: {SITE}",
                                         f"RATING: 4.9 | REVIEWS: 12 | ON: Google | SOURCE: {SITE}"]), "citations": cites},
                    "Altec Roofing", "altec.example")
    assert b.what == {} and b.hours == {} and b.ratings == []
    ok = parse_brief({"text": f"WHAT: Repairs tile roofs | SOURCE: {SITE}", "citations": cites}, "Altec Roofing", "altec.example")
    assert ok.what["text"] == "Repairs tile roofs"


def test_i6_classic_runs_keep_5_miles_and_the_city_box(monkeypatch):
    from gambit.discovery import overpass
    from test_outreach_pro_area import FakeGeocoder
    seen = []
    monkeypatch.setattr(overpass, "fetch_elements", lambda cat, area, **k: seen.append(area) or [])
    sources.osm_candidates(RunInputs("x", ("Jupiter",), ("33418",), "trades", (), "a call", 5), geocoder=FakeGeocoder())
    assert any(a.radius_m and abs(a.radius_m - 5 * 1609.344) < 2 for a in seen) and any(not a.radius_m for a in seen)


def test_i7_a_far_first_address_does_not_hide_a_near_second(tmp_path):
    listing = "https://www.bbb.org/two-site-roofing"
    CANDS.append(sources.Candidate("Two Site Roofing", "", "claude_search", listing_url=listing))
    BRIEFS["Two Site Roofing"] = ("\n".join([f"ADDRESS: 10 Las Olas Blvd, Fort Lauderdale, FL 33301 | SOURCE: {listing}",
                                             f"ADDRESS: 5 Oak Street, West Palm Beach, FL 33401 | SOURCE: {listing}",
                                             f"PHONE: (561) 555-0177 | SOURCE: {listing}",
                                             f"SIGNAL: x | QUOTE: Never called me back about my roof | SOURCE: {listing}", "FIT: 8"]),
                                  [{"url": listing, "cited_text": "Two Site Roofing 10 Las Olas Blvd, Fort Lauderdale, FL 33301. "
                                                                  "Two Site Roofing 5 Oak Street, West Palm Beach, FL 33401. Two Site Roofing (561) 555-0177. "
                                                                  "Never called me back about my roof."}])
    try:
        store, deps, *_, run = make(tmp_path, count=10)
        runs.execute("alice", run, store=store, deps=deps)
        assert by_org(store, run)["Two Site Roofing"]["details"]["lead"] is True
    finally:
        CANDS.pop()
        del BRIEFS["Two Site Roofing"]


def test_m10_google_listings_keep_the_map_problems(tmp_path):
    store, deps, *_, run = make(tmp_path)

    class Places:
        def find(self, inputs, owner):
            return []
    deps.places = Places()
    deps.candidates = lambda i: sources.Found(list(CANDS), problems=["33418 could not be found on the map."])
    runs.execute("alice", run, store=store, deps=deps)
    assert any("could not be found on the map" in e["text"] for e in store.events("alice", run))


def test_m11_one_failed_google_request_keeps_the_rest(tmp_path):
    import io
    from gambit.outreach.places import PlacesClient
    from gambit.outreach.store import OutreachStore
    calls = []

    def opener(request, timeout):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("boom")
        return io.BytesIO(json.dumps({"places": [{"displayName": {"text": f"Biz {len(calls)}"}, "googleMapsUri": "https://maps.google.com/?cid=1"}]}).encode())
    found = PlacesClient("k", OutreachStore(tmp_path / "o.db"), opener=opener, today=lambda: "d").find(INPUTS, "alice")
    assert len(found) == 3 and len(calls) == 4

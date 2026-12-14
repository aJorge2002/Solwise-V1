"""Core-job depth fixes (2026-12-08): honest inputs, honest feeds and honest claims. No network, no key."""

from __future__ import annotations

import io

import pytest

from gambit.leadreport import engine, form
from gambit.outreach import runs
from gambit.outreach.buyers import RunInputs
from gambit.outreach.places import PlacesClient, PlacesError
from gambit.outreach.store import OutreachStore
from test_outreach_pro_run import make

FORM = {"service": "Website design", "where": "Fresno, CA", "buyer_kind": "trades", "extra_words": "",
        "next_step": "a short call", "count": "5"}


def test_a_mistyped_zip_is_refused_not_searched_as_a_city():
    with pytest.raises(ValueError, match="five digits"):
        RunInputs.parse({**FORM, "where": "9340"})
    with pytest.raises(ValueError):
        RunInputs.parse({**FORM, "where": "Fresno, 934011"})
    assert RunInputs.parse({**FORM, "where": "93401"}).zips == ("93401",)


def test_a_report_map_failure_reads_as_busy_not_none_found():
    def broken(_inputs):
        raise OSError("map down")
    market = engine.build_market(form.ReportInputs("websites", "Fresno, CA", "trades"), candidates=broken,
                                 fetcher_factory=lambda url: None)
    assert market["found"] == 0 and market["problems"]


class _Fail:
    def __call__(self, request, timeout):
        raise OSError("down")


def test_places_says_why_it_returned_less(tmp_path):
    store = OutreachStore(tmp_path / "o.db")
    inputs = RunInputs("AI receptionist", (), ("33418",), "trades", (), "a call", 5)
    failing = PlacesClient("k", store, opener=_Fail(), today=lambda: "2026-12-08")
    assert failing.find(inputs, "alice") == [] and failing.last_failed == 4 and not failing.last_limited
    capped = PlacesClient("k", store, daily=1, opener=lambda r, timeout: io.BytesIO(b'{"places": []}'),
                          today=lambda: "2026-12-08")
    capped.find(inputs, "bob")
    assert capped.last_limited


def test_failed_searches_and_briefs_are_reported_not_counted(tmp_path):
    store, deps, researcher, writer, first = make(tmp_path)
    store.update_run("alice", first, status="stopped")

    class Down:
        last_searches, last_summary = 0, ""

        def search(self, query):
            raise PlacesError("failed")
    deps.searcher = Down()
    deps.candidates = lambda i: []

    def broken_brief(*args):
        raise PlacesError("timeout")
    researcher.research = broken_brief
    run = store.create_run("alice", RunInputs("AI receptionist", ("Anywhere",), (), "trades", (), "a short call", 5))
    runs.execute("alice", run, store=store, deps=deps)
    r = store.run("alice", run)
    assert r["message"].startswith("The web search did not work this time")     # not "no businesses here"
    events = " ".join(e["text"] for e in store.events("alice", run))
    assert "did not work" in events and "Research on" not in events             # nothing was found to research


def test_partial_results_message_counts_only_searches_that_worked(tmp_path):
    store, deps, researcher, writer, first = make(tmp_path, count=25)
    store.update_run("alice", first, status="stopped")
    calls = []

    class Flaky:
        last_searches, last_summary = 0, ""

        def search(self, query):
            calls.append(query)
            if len(calls) > 1:
                raise PlacesError("failed")
            return list(__import__("test_outreach_pro_run").CANDS), 1000, 100
    deps.searcher = Flaky()
    run = store.create_run("alice", RunInputs("AI receptionist", ("Anywhere",), (), "trades", (), "a short call", 25))
    runs.execute("alice", run, store=store, deps=deps)
    message = store.run("alice", run)["message"]
    assert "1 web search" in message and "did not work" in message and "the map" not in message


def test_finished_message_says_how_many_leads_can_be_emailed(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path, count=2)
    runs.execute("alice", run, store=store, deps=deps)
    message = store.run("alice", run)["message"]
    assert message.startswith("Only 1 of 2 businesses ready to email found, plus 1 to call")   # 2026-12-13: one rule


def test_a_state_after_a_city_is_not_a_place_of_its_own():
    inputs = RunInputs.parse({**FORM, "where": "Fresno, CA, Clovis, California, 93611"})
    # 2026-12-12: the state stays with its city ("Fresno, CA"), so cities with the same name stay apart
    assert inputs.cities == ("Fresno, CA", "Clovis, CA") and inputs.zips == ("93611",)
    with pytest.raises(ValueError, match="whole state"):
        RunInputs.parse({**FORM, "where": "CA"})


def test_an_address_elsewhere_in_the_state_is_not_in_the_area():
    from gambit.outreach.htmlparse import parse
    from gambit.outreach.qualify import qualify
    page = parse("https://gregledmd.example/", "<html><body><p>11160 Warner Ave #303 Fountain Valley CA, 92708</p>"
                                               "<p>Call us at (714) 555-0100.</p></body></html>")
    inputs = RunInputs.parse({**FORM, "where": "Fresno, CA", "buyer_kind": "medical_offices"})
    d = qualify("Medical Center Dental Group", "gregledmd.example", [page], inputs, "2026-12-08T00:00:00Z")
    assert d.site_city != "Ca" and d.decision == "skipped"


def test_a_phone_number_is_not_a_reason():
    from gambit.outreach.brief import parse_brief
    site = "https://alluvial.example/"
    text = "Alluvial Dental. Current Patients: (559) 325-0700. Monday-Saturday: 8:30am-4pm, Sunday: Closed."
    raw = {"text": "\n".join([f"SIGNAL: Two phone lines | QUOTE: Current Patients: (559) 325-0700 | SOURCE: {site}",
                              f"SIGNAL: No evening hours | QUOTE: Monday-Saturday: 8:30am-4pm, Sunday: Closed | SOURCE: {site}"]),
           "citations": [{"url": site, "cited_text": text}]}
    b = parse_brief(raw, "Alluvial Dental", "alluvial.example")
    assert [s["quote"] for s in b.signals] == ["Monday-Saturday: 8:30am-4pm, Sunday: Closed"]


def test_unlocated_businesses_are_looked_up_before_paid_research(tmp_path, monkeypatch):
    from gambit.outreach import places as places_mod
    store, deps, researcher, writer, run = make(tmp_path)
    asked = []

    def fake_locate(client, name, place, owner):
        asked.append((name, place))
        if name == "Jupiter Plumbing":
            return "found", {"address": "100 Center Street, Jupiter, FL 33458", "listing_url": "https://maps.google.com/?cid=7"}
        return "none", None
    monkeypatch.setattr(places_mod, "locate", fake_locate)

    class NoListings:
        last_limited, last_failed = False, 0

        def find(self, inputs, owner):
            return []
    deps.places = NoListings()
    runs.execute("alice", run, store=store, deps=deps)
    p = {x["organization"]: x for x in store.prospects("alice", run)}
    assert ("Unknown Electric", "33418") in asked and "Unknown Electric" not in researcher.asked   # no paid brief
    assert p["Unknown Electric"]["decision"] == "skipped" and "Google listings" in p["Unknown Electric"]["reason"]
    assert "Jupiter Plumbing" in researcher.asked and p["Jupiter Plumbing"]["details"]["lead"] is True
    assert all(name != "Altec Roofing" for name, _ in asked)                                 # has a website: not looked up


def test_locate_matches_the_name_and_respects_limits(tmp_path):
    import json as _json
    from gambit.outreach.places import LOCATE_FIELDS, locate
    store = OutreachStore(tmp_path / "o.db")
    seen = []

    def opener(request, timeout):
        seen.append({k.lower(): v for k, v in request.header_items()})
        body = {"places": [{"displayName": {"text": "Other Business"}, "formattedAddress": "1 A St, Fresno, CA 93721",
                            "googleMapsUri": "https://maps.google.com/?cid=1"},
                           {"displayName": {"text": "Joe's Plumbing Inc"}, "formattedAddress": "9 B St, Fresno, CA 93721",
                            "googleMapsUri": "https://maps.google.com/?cid=2"}]}
        return io.BytesIO(_json.dumps(body).encode())
    client = PlacesClient("k", store, opener=opener, today=lambda: "2026-12-08")
    assert locate(client, "Joe's Plumbing", "Fresno", "alice") == ("found", {"address": "9 B St, Fresno, CA 93721",
                                                                           "listing_url": "https://maps.google.com/?cid=2"})
    assert seen[0]["x-goog-fieldmask"] == LOCATE_FIELDS
    assert locate(client, "Nobody Here", "Fresno", "alice") == ("none", None)
    client.app_daily = 1
    assert locate(client, "Joe's Plumbing", "Fresno", "alice") == ("limited", None)

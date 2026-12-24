"""What a lead lacks and what to offer (2026-11-25, owner): no website, a broken website, and gaps on the site itself."""

from __future__ import annotations

import dataclasses

from gambit.outreach import needs
from gambit.outreach.htmlparse import parse
from gambit.outreach.sources import Candidate, dedupe
from gambit.research.safe_fetch import FetchBlocked

from test_outreach_runs import env, make_inputs, start  # noqa: F401  (env is a pytest fixture)

SERVICE = "AI receptionist that answers calls and books jobs"
BARE = "<html><head><title>Joe's Plumbing</title></head><body><p>Call Joe on 561-555-0100.</p></body></html>"
GOOD = ("<html><head><meta name='viewport' content='width=device-width'>"
        "<script src='https://embed.tawk.to/abc/default'></script></head><body>"
        "<a href='https://calendly.com/joe'>Book a visit</a><form><input name='e'></form>"
        "<p>Email office@joes.example</p></body></html>")


def test_bare_site_shows_every_gap_and_what_fits_first():
    found = needs.site_needs([parse("http://joes.example/", BARE)], SERVICE)
    keys = [n.key for n in found]
    assert set(keys) == {"not_secure", "not_mobile", "no_booking", "no_chat", "no_contact_online"}
    assert keys[:3] == ["no_booking", "no_chat", "no_contact_online"]   # what an AI receptionist answers comes first
    assert all(n.fits for n in found[:3]) and not found[-1].fits
    assert needs.pitch(found, SERVICE).startswith(f"Offer {SERVICE}: we found no online booking (check first)")


def test_a_site_with_booking_chat_and_a_form_has_no_gaps():
    assert needs.site_needs([parse("https://joes.example/", GOOD)], SERVICE) == []


def test_broken_site_is_a_need_but_robots_is_not():
    got = needs.broken_site_needs("https://x.example", "dns_failed", "Could not be looked up.", SERVICE)
    assert [n.key for n in got] == ["site_down"]
    assert needs.broken_site_needs("https://x.example", "robots_disallowed", "robots", SERVICE) == []


def test_dedupe_keeps_no_website_businesses_once_and_prefers_the_website():
    got = dedupe([Candidate("Blackwell AC", "", "openstreetmap", phone="5615550142"),
                  Candidate("Blackwell AC", "", "claude_search", listing_url="https://www.yelp.com/biz/b"),
                  Candidate("Other Co", "", "openstreetmap"),
                  Candidate("Blackwell  AC", "https://blackwell.example", "claude_search")])
    assert [(c.name, c.website, c.phone) for c in got] == [("Blackwell AC", "https://blackwell.example", "5615550142"),
                                                           ("Other Co", "", "")]


def test_run_lists_businesses_without_a_website_as_call_leads(env):  # noqa: F811
    store, deps = env
    deps.candidates = lambda inputs: [
        Candidate("Blackwell Air Conditioning Repair", "", "openstreetmap", phone="(561) 555-0142",
                  address="5380 Donald Ross Rd, Palm Beach Gardens, FL 33418")]
    inputs = dataclasses.replace(make_inputs(), service=SERVICE)
    run = start(store, deps, inputs)
    r = store.run("alice", run)
    assert r["status"] == "done" and r["found"] == 1 and r["held"] == 1
    assert r["message"].startswith("Only 0 of 5 businesses ready to email found, plus 1 to call:")   # 2026-12-13: calls apart
    [p] = store.prospects("alice", run)
    assert p["next_action"] == "Call them" and p["website"] == "" and p["contact_email"] is None
    assert "no website of their own" in p["reason"] and SERVICE in p["reason"]
    det = p["details"]
    assert det["phones"][0]["value"] == "(561) 555-0142" and det["needs"][0]["key"] == "no_website"
    assert det["needs"][0]["fits"] and det["pitch"].startswith(f"Offer {SERVICE}") and det["lead"] is True
    assert p["evidence"] and p["evidence"][0]["kind"] == "need"
    run2 = start(store, deps, inputs)   # a second run does not list the same business again
    assert store.prospects("alice", run2) == [] and store.run("alice", run2)["skipped"] == 1


def test_run_keeps_a_broken_website_as_a_call_lead(env):  # noqa: F811
    store, deps = env
    deps.candidates = lambda inputs: [Candidate("Dead Site Co", "https://dead.example", "openstreetmap")]

    class Dead:
        def fetch_page(self, url):
            raise FetchBlocked("dns_failed", "The website's address could not be looked up.")

        def same_site(self, url):
            return True
    deps.fetcher_factory = lambda url: Dead()
    run = start(store, deps, dataclasses.replace(make_inputs(), service="new website"))
    [p] = store.prospects("alice", run)
    assert p["details"]["needs"][0]["key"] == "site_down" and p["next_action"] == "Call them"
    assert store.run("alice", run)["skipped"] == 0


def test_demo_run_cards_show_needs(env):  # noqa: F811
    store, deps = env
    run = start(store, deps, dataclasses.replace(make_inputs(), service=SERVICE))
    read = [p for p in store.prospects("alice", run) if p["website"]]
    assert read and all("needs" in p["details"] for p in read)


class _ZipGeo:
    """A ZIP is looked up with resolve_zip (the free-text lookup never finds a bare ZIP)."""

    def __init__(self):
        self.zips = []

    def resolve_zip(self, z):
        self.zips.append(z)
        return type("P", (), {"lat": 26.84, "lon": -80.13})()

    def candidates_for(self, text):
        raise AssertionError("a ZIP must not go to the free-text lookup")


def _elements_reply(elements):
    import io
    import json as _json

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    return lambda req, timeout=None: Resp(_json.dumps({"elements": elements}).encode())


def _zip_inputs():
    return dataclasses.replace(make_inputs(), cities=(), zips=("33418",), buyer_kind="trades", service=SERVICE)


def test_zip_run_searches_the_map_around_the_zip_and_keeps_no_website_trades():
    from gambit.outreach.sources import osm_candidates
    geo = _ZipGeo()
    els = [{"type": "node", "id": 7, "lat": 26.84, "lon": -80.13,
            "tags": {"name": "Blackwell Air Conditioning Repair", "craft": "hvac", "phone": "+1 561 555 0142"}}]
    found = osm_candidates(_zip_inputs(), geocoder=geo, opener=_elements_reply(els))
    assert geo.zips == ["33418"] and [(c.name, c.website) for c in found] == [("Blackwell Air Conditioning Repair", "")]
    assert found.problems == []


def test_busy_map_is_asked_twice_then_named_in_the_feed(env):  # noqa: F811
    import urllib.error

    from gambit.outreach.sources import osm_candidates
    calls = []

    def busy(req, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError("u", 504, "busy", {}, None)
    found = osm_candidates(_zip_inputs(), geocoder=_ZipGeo(), opener=busy, pause=lambda s: None)
    assert len(calls) == 2 and list(found) == [] and "did not answer for 33418" in found.problems[0]
    store, deps = env
    deps.candidates = lambda inputs: found
    run = start(store, deps, _zip_inputs())
    assert any("did not answer for 33418" in e["text"] for e in store.events("alice", run))


# ---------------------------------------------------------------- 2026-11-25: the requested count is the leads delivered
class _RoundSearcher:
    """Each search brings two new businesses with no website, each with a phone."""

    def __init__(self):
        self.queries, self.last_summary, self.last_searches = [], "", 1

    def search(self, query):
        self.queries.append(query)
        n = len(self.queries)
        return [Candidate(f"Roofer {n}{x}", "", "claude_search", phone=f"(561) 555-01{n}{i}",
                          listing_url=f"https://www.yelp.com/biz/r{n}{x}") for i, x in enumerate("ab")], 1000, 200


def test_run_searches_again_until_the_requested_leads_are_found(env):  # noqa: F811
    from test_outreach_runs_ai import PAID
    from gambit.outreach.config import OutreachConfig
    store, deps = env
    deps.config = OutreachConfig.from_env({**PAID, "GAMBIT_OUTREACH_RUN_MAX_USD": "5.00"})
    deps.candidates = lambda inputs: [Candidate("Map Roofer", "", "openstreetmap", phone="(561) 555-0100")]
    deps.searcher = _RoundSearcher()
    inputs = dataclasses.replace(make_inputs(count=5), service=SERVICE)
    run = start(store, deps, inputs)
    r = store.run("alice", run)
    leads = [p for p in store.prospects("alice", run) if p["details"].get("lead")]
    # 2026-12-13 (owner): the count is businesses ready to email. These can only be called, so it searches on past
    # 5 leads to call (more rounds) and says so, instead of stopping at 5 phone-only leads
    assert len(leads) > 5 and not any(p["contact_email"] for p in leads)
    assert r["message"].startswith(f"Only 0 of 5 businesses ready to email found, plus {len(leads)} to call")
    assert len(deps.searcher.queries) > 2   # the first search (map short), then more rounds
    assert "Already found, do not list again: map roofer" in deps.searcher.queries[1]
    assert "towns next to these places" in deps.searcher.queries[1]


def test_a_call_lead_without_a_phone_is_looked_up_before_it_counts(env):  # noqa: F811
    from test_outreach_runs_ai import PAID
    from gambit.outreach.config import OutreachConfig
    store, deps = env
    deps.config = OutreachConfig.from_env({**PAID, "GAMBIT_OUTREACH_RUN_MAX_USD": "5.00"})
    deps.candidates = lambda inputs: [Candidate("No Phone Roofing", "", "openstreetmap")]

    class Detailer:
        last_searches, last_summary = 1, ""

        def __init__(self):
            self.calls = 0

        def find_details(self, org, site, place, missing):
            self.calls += 1
            return {"text": "PHONE: (561) 555-0177 | LABEL: Main | SOURCE: https://www.yelp.com/biz/np",
                    "citations": [{"url": "https://www.yelp.com/biz/np", "title": "",
                                   "cited_text": "No Phone Roofing (561) 555-0177"}]}, 900, 100
    deps.detailer = Detailer()
    run = start(store, deps, dataclasses.replace(make_inputs(count=1), service=SERVICE))
    [p] = store.prospects("alice", run)
    assert deps.detailer.calls == 1 and p["details"]["phones"][0]["value"] == "(561) 555-0177" and p["details"]["lead"]


def test_run_cap_grows_with_the_leads_asked_for(env):  # noqa: F811
    from gambit.outreach.runs import _Meter
    store, deps = env
    configured = deps.config.run_max_micro
    assert _Meter("alice", deps, 1).cap == configured
    assert _Meter("alice", deps, 10).cap == max(configured, 3_000_000)
    assert _Meter("alice", deps, 25).cap == max(configured, 6_000_000)   # never past $6 unless set higher

"""M1.6: the whole public-research journey, end to end, with every provider mocked.

    search (name / category / ZIP + radius) -> choose the right business among several -> research it
    -> read a preliminary report whose every claim traces to a source or is labelled a hypothesis
    -> reopen the saved report (also after the app restarts) -> failures stay honest.

Real Flask routes, templates, research workflow, report store and (for the account journeys) the
session store and AI ledger run together. Overpass, the ZIP geocoder, Groq, Supabase and websites are
fakes with fictional businesses, and real sockets are blocked, so nothing here can reach a paid or
live service. These are not real-browser, real-provider or real-authentication tests."""

from __future__ import annotations

import html as htmllib
import itertools
import json
import math
import re
import socket
import sqlite3
import urllib.error
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from research_support import HOST, FakeModel, FakeNetwork, html_response, model_json
from test_deep_research_source_first import QUESTION, NoSearchModel, sf_analysis
from test_deep_research_web import Env as DeepEnv
from test_security_access import Env as AccountsEnv
from test_zip_radius_search import CENTER, MILE_IN_DEGREES, FakeOverpassResponse, FakeZipGeocoder

from gambit.discovery import overpass
from gambit.research.groq import GroqError
from gambit.web.app import create_app

STUDIO, COLLECTIVE, IRON, FAR = "Harbor Yoga Studio", "Harbor Yoga Collective", "Iron Works Gym", "Far Away Fitness"
SECRET = "test-key-not-real"


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def gym(osm_id, name, miles_north=0.0, **tags):
    lat = CENTER[0] + miles_north * MILE_IN_DEGREES
    lon = CENTER[1] + 0.0 * MILE_IN_DEGREES / math.cos(math.radians(CENTER[0]))
    return {"type": "node", "id": osm_id, "lat": lat, "lon": lon, "tags": {"amenity": "gym", "name": name, **tags}}


LISTINGS = [
    gym(1, STUDIO, 0.8, website=f"https://{HOST}/", **{"addr:street": "Higuera St"}),
    gym(2, COLLECTIVE, 2.5, **{"addr:street": "Marsh St"}),  # a similar name, no website known
    gym(3, IRON, 4.0, **{"addr:street": "Broad St"}),
    gym(4, FAR, 40.0),
]


class Journey:
    """The local single-person app (accounts off) with fake Overpass, ZIP geocoder, Groq and websites."""

    def __init__(self, tmp_path, *, model=None, network=None, zip_geocoder=False, elements=None):
        self.tmp_path = tmp_path
        self.elements = LISTINGS if elements is None else elements
        self.model = model or FakeModel(model_json(), search="NONE")
        self.network = network or FakeNetwork()
        self.zip_geocoder = FakeZipGeocoder() if zip_geocoder else None
        self.provider_error: Exception | None = None
        self.app = self._build()
        self.client = self.app.test_client()

    def _opener(self, request, timeout=None):
        if self.provider_error:
            raise self.provider_error
        return FakeOverpassResponse(json.dumps({"elements": self.elements}).encode())

    def _build(self):
        ticks = itertools.count(0, 60)
        extra = {"geocoder": self.zip_geocoder} if self.zip_geocoder else {}
        return create_app(
            db_path=str(self.tmp_path / "live.db"), demo_db_path=str(self.tmp_path / "demo.db"),
            fetch=lambda category, area: overpass.fetch_elements(category, area, opener=self._opener),
            clock=lambda: next(ticks), research_dir=str(self.tmp_path / "research"),
            websites_dir=str(self.tmp_path / "websites"), discovery_dir=str(self.tmp_path / "discovery"),
            site_fetcher_factory=self.network.factory(), client_factory=lambda key: self.model,
            environ={"GROQ_API_KEY": SECRET}, **extra,
        )

    def restart(self):
        """A fresh process over the same folders: nothing is remembered except what was saved to disk."""
        self.app = self._build()
        self.client = self.app.test_client()

    def search(self, typed, location="San Luis Obispo", zip_code="", radius=""):
        data = {"business_type": typed, "location": location, "zip": zip_code, "radius": radius}
        response = self.client.post("/discover", data=data, follow_redirects=True)
        return response.status_code, htmllib.unescape(response.get_data(as_text=True))

    def research(self, business_id):
        response = self.client.post(f"/research/{business_id}", follow_redirects=True)
        return response.status_code, htmllib.unescape(response.get_data(as_text=True))

    def report_page(self, business_id):
        response = self.client.get(f"/research/{business_id}")
        return response.status_code, htmllib.unescape(response.get_data(as_text=True))

    def saved_report(self, business_id):
        files = list((self.tmp_path / "research").rglob(f"{business_id}.json"))
        return json.loads(files[0].read_text("utf-8")) if files else None

    def calls(self):
        return len(self.model.search_calls), len(self.model.calls), len(self.network.requests)


def results(html):
    """[(name, business_id or None)] in the order the results table shows them."""
    table = html.split('id="results"', 1)[-1]
    found = []
    for row in table.split("<tr")[1:]:
        name = re.search(r'<span class="biz-name">([^<]+)</span>', row)
        link = re.search(r'href="/research/([^"?]+)', row)
        if name:
            found.append((name.group(1), link.group(1) if link else None))
    return found


def choose(html, name):
    chosen = dict(results(html))[name]
    assert chosen, f"{name} has no research link"
    return chosen


def page_body(journey, url):
    parts = urlsplit(url)
    return journey.network.routes[parts.netloc + (parts.path or "/")].body.decode("utf-8")


def assert_traceable(journey, business_id, page_html):
    """Every material finding names a source page that was actually read, and every quote is on that page;
    anything the pages cannot support is labelled a hypothesis, an unknown or an AI suggestion."""
    report = journey.saved_report(business_id)
    pages = {p["id"]: p["url"] for p in report["source_pages"]}
    assert pages and all(url.startswith(f"https://{HOST}") for url in pages.values())  # only the business's own site
    assert report["observed_signals"], "no observed signals"
    for signal in report["observed_signals"]:
        assert signal["page_id"] in pages and signal["origin"] in ("rule_based", "page_quote"), signal
        if signal["origin"] == "page_quote":
            assert signal["quote"] in page_body(journey, pages[signal["page_id"]]), signal
    assert report["hypotheses"], "no hypotheses"
    for hypothesis in report["hypotheses"]:
        assert hypothesis["evidence"] and hypothesis["what_is_unverified"], hypothesis  # evidence AND what is missing
        for item in hypothesis["evidence"]:
            assert item["page_id"] in pages and item["quote"] in page_body(journey, pages[item["page_id"]]), item
    assert report["provenance"]["preliminary"] is True and report["provenance"]["verified_by_gambit"] is False
    assert report["unknowns"] and any(u["origin"] == "gambit" for u in report["unknowns"])  # missing evidence is stated
    # ...and the page the owner reads shows all of it.
    assert "Preliminary. Not verified." in page_html and ">Verified<" not in page_html
    for section in ("Observed on the pages", "Pages inspected", "Potential consulting opportunities",
                    "not proven problems", "Unknowns", "Investigated and not investigated"):
        assert section in page_html, section
    for url in pages.values():
        assert url in page_html, url
    for hypothesis in report["hypotheses"]:
        assert hypothesis["description"] in page_html and hypothesis["what_is_unverified"] in page_html
    for unknown in report["unknowns"]:
        assert unknown["text"] in page_html
    assert SECRET not in page_html and "Traceback" not in page_html
    return report


# ---------------------------------------------------------------- A. business name -> selection -> research -> report


def test_a_business_name_search_lets_the_owner_pick_the_right_listing_and_reaches_a_traceable_report(tmp_path):
    journey = Journey(tmp_path)
    status, html = journey.search("Harbor Yoga")
    assert status == 200
    shown = results(html)
    assert [name for name, _ in shown] == [COLLECTIVE, STUDIO]  # both lookalikes shown, nothing merged, no other business
    assert "Marsh St" in html and "Higuera St" in html  # each has its own address so they can be told apart
    assert journey.calls() == (0, 0, 0)  # searching and browsing never researches
    studio, collective = choose(html, STUDIO), choose(html, COLLECTIVE)
    assert studio != collective
    status, report_html = journey.research(studio)  # the explicit click on the chosen one
    assert status == 200 and "Research complete." in report_html
    assert_traceable(journey, studio, report_html)
    assert journey.calls()[:2] == (0, 1)  # the website was already known: no search request, one analysis request
    assert "Not researched yet" in journey.report_page(collective)[1]  # the lookalike was not researched
    assert journey.saved_report(collective) is None


def test_clicking_research_again_reuses_the_saved_report_and_makes_no_new_request(tmp_path):
    journey = Journey(tmp_path)
    studio = choose(journey.search("Harbor Yoga")[1], STUDIO)
    journey.research(studio)
    spent = journey.calls()
    status, html = journey.research(studio)
    assert status == 200 and "Preliminary. Not verified." in html
    assert "Saved report reused." in html and "no new AI request was made" in html
    assert journey.calls()[:2] == spent[:2]  # no Groq request of either kind (re-reading the public pages is free)


# ---------------------------------------------------------------- B. service / category -> selection -> research -> report


def test_a_category_search_leads_to_the_same_traceable_report(tmp_path):
    journey = Journey(tmp_path)
    status, html = journey.search("Gyms")
    assert status == 200 and {name for name, _ in results(html)} >= {STUDIO, COLLECTIVE, IRON}
    studio = choose(html, STUDIO)
    report_html = journey.research(studio)[1]
    assert_traceable(journey, studio, report_html)
    assert journey.saved_report(choose(html, IRON)) is None  # selecting one business researches only that one


# ---------------------------------------------------------------- C. ZIP + radius -> selection -> research -> report


def test_a_zip_and_radius_search_shows_only_nearby_listings_nearest_first_and_reaches_a_traceable_report(tmp_path):
    journey = Journey(tmp_path, zip_geocoder=True)
    status, html = journey.search("Gyms", location="", zip_code="93401", radius="10")
    assert status == 200
    assert [name for name, _ in results(html)] == [STUDIO, COLLECTIVE, IRON]  # nearest first; the 40-mile gym is out
    assert FAR not in html and "within 10 miles" in html
    studio = choose(html, STUDIO)
    report_html = journey.research(studio)[1]
    assert_traceable(journey, studio, report_html)
    wider = journey.search("Gyms", location="", zip_code="93401", radius="50")[1]
    assert FAR in {name for name, _ in results(wider)}  # a larger radius is the person's choice, never automatic
    assert dict(results(wider))[STUDIO] == studio  # the same business keeps the same identity across searches


# ---------------------------------------------------------------- F. reopening the saved report


def test_the_saved_report_reopens_with_no_provider_call_even_after_the_app_restarts(tmp_path):
    journey = Journey(tmp_path)
    studio = choose(journey.search("Harbor Yoga")[1], STUDIO)
    first = journey.research(studio)[1]
    spent = journey.calls()
    journey.restart()
    status, reopened = journey.report_page(studio)
    assert status == 200 and "Preliminary. Not verified." in reopened
    assert_traceable(journey, studio, reopened)
    report = journey.saved_report(studio)
    assert report["hypotheses"][0]["description"] in first and report["hypotheses"][0]["description"] in reopened
    assert journey.calls() == spent  # reopening reads the file; it never fetches or asks the model
    listing = journey.search("Harbor Yoga")[1]
    assert "View research" in listing  # the results point at the saved report
    assert journey.calls() == spent


# ---------------------------------------------------------------- D. failures stay honest


def test_no_matching_business_is_a_calm_state_with_nothing_to_research(tmp_path):
    journey = Journey(tmp_path, elements=[])
    status, html = journey.search("Zzyzx Quartz")
    assert status == 200 and "No listing named" in html and "does not mean" in html
    assert results(html) == [] and "/research/" not in html.split('id="results"', 1)[-1]
    assert journey.calls() == (0, 0, 0)


def test_a_map_provider_outage_is_reported_as_an_outage_not_as_no_results(tmp_path):
    journey = Journey(tmp_path)
    journey.provider_error = urllib.error.HTTPError("https://x", 503, "busy", {}, None)
    status, html = journey.search("Harbor Yoga")
    assert "did not complete" in html and "busy or temporarily unavailable" in html and "No listing named" not in html
    assert results(html) == [] and journey.calls() == (0, 0, 0)


def test_a_model_failure_says_so_saves_nothing_and_invents_no_findings(tmp_path):
    error = GroqError("timeout", "Groq did not answer in time. Nothing was saved; try again later.")
    journey = Journey(tmp_path, model=FakeModel(model_json(), error=error, search="NONE"))
    studio = choose(journey.search("Harbor Yoga")[1], STUDIO)
    status, html = journey.research(studio)
    assert "Research did not complete." in html and "Groq did not answer in time" in html
    assert "Potential consulting opportunities" not in html and "Observed on the pages" not in html
    assert journey.saved_report(studio) is None
    assert "Not researched yet" in journey.report_page(studio)[1] and "View research" not in journey.search("Harbor Yoga")[1]


def test_an_unreachable_website_names_the_cause_and_researches_nothing(tmp_path):
    journey = Journey(tmp_path, network=FakeNetwork({f"{HOST}/": html_response("down", 500)}))
    studio = choose(journey.search("Harbor Yoga")[1], STUDIO)
    _, html = journey.research(studio)
    assert "Research did not complete." in html and "HTTP status 500" in html
    assert journey.model.calls == [] and journey.saved_report(studio) is None  # the model was never asked about a page it did not read
    assert "Potential consulting opportunities" not in html


def test_a_business_with_no_known_website_and_no_search_result_is_not_researched_or_guessed(tmp_path):
    journey = Journey(tmp_path)  # the model's website search says NONE
    collective = choose(journey.search("Harbor Yoga")[1], COLLECTIVE)
    _, html = journey.research(collective)
    assert "No official website could be found" in html and "nothing was researched" in html
    assert journey.model.calls == [] and journey.saved_report(collective) is None


def test_a_claim_quoting_text_that_is_not_on_the_page_is_dropped_not_shown(tmp_path):
    invented = {
        "description": "The studio is closing next month.", "category": "operational_efficiency",
        "evidence": [{"source_id": "p2", "quote": "We are closing our doors next month."}],
        "why_it_might_matter": "A closure would change everything for the studio.",
        "what_is_unverified": "Whether any closure is planned at all.",
        "next_research_step": "Ask the owner about their plans for next month.",
    }
    journey = Journey(tmp_path, model=FakeModel(json.dumps({**json.loads(model_json()), "hypotheses": [invented]}), search="NONE"))
    studio = choose(journey.search("Harbor Yoga")[1], STUDIO)
    _, html = journey.research(studio)
    report = journey.saved_report(studio)
    assert report["hypotheses"] == [] and report["rejected_items"]
    assert "closing" not in html.lower() and "Potential consulting opportunities" in html  # honest about having none
    assert all(s["origin"] == "rule_based" or s["quote"] in page_body(journey, "https://%s/services" % HOST) for s in report["observed_signals"])


# ---------------------------------------------------------------- E, F. accounts: ownership and signed-out behaviour


def test_signed_in_journey_is_private_to_the_account_and_closed_to_visitors(tmp_path):
    env = AccountsEnv(tmp_path)
    alice, bob, visitor = env.signed_in("alice@test.co"), env.signed_in("bob@test.co"), env.app.test_client()

    for client in (alice, bob):
        listing = htmllib.unescape(client.post("/discover", data={"business_type": "Harbor Yoga", "location": "San Luis Obispo"},
                                               follow_redirects=True).get_data(as_text=True))
        assert "Harbor Yoga Studio" in dict(results(listing))
    studio = dict(results(listing))["Harbor Yoga Studio"]
    before = env.spend()

    # a visitor gets nothing: no search, no results, no report, no research
    for method, path in (("get", "/explore"), ("post", "/discover"), ("get", f"/research/{studio}"), ("post", f"/research/{studio}")):
        response = getattr(visitor, method)(path)
        assert response.status_code == 302 and "/login" in response.headers["Location"], (method, path)
    assert env.spend() == before

    alice.post(f"/research/{studio}")
    mine = htmllib.unescape(alice.get(f"/research/{studio}").get_data(as_text=True))  # Alice reopens her saved report
    assert "Preliminary. Not verified." in mine and "Pages inspected" in mine
    assert len(env.model.calls) == 1 and env.model.search_calls == []
    theirs = htmllib.unescape(bob.get(f"/research/{studio}").get_data(as_text=True))
    assert "Not researched yet" in theirs and "Pages inspected" not in theirs  # Bob sees none of Alice's report
    assert len(env.model.calls) == 1  # and his browsing cost nothing
    assert visitor.get(f"/research/{studio}").status_code == 302  # still closed to a visitor afterwards


def test_name_search_to_deep_research_report_is_owned_recorded_and_reopenable(tmp_path):
    env = DeepEnv(tmp_path, expanded=False)
    env.model = NoSearchModel(analyses=[sf_analysis(), sf_analysis()])
    alice, bob, visitor = env.signed_in("alice@test.co"), env.signed_in("bob@test.co"), env.app.test_client()
    listing = htmllib.unescape(alice.post("/discover", data={"business_type": "Harbor Yoga", "location": "San Luis Obispo"},
                                          follow_redirects=True).get_data(as_text=True))
    assert "Harbor Yoga Studio" in dict(results(listing))
    started = env.start(alice, QUESTION, mode="source_first")
    assert started.status_code == 302
    location = started.headers["Location"]
    report_id = location.rsplit("/", 1)[1]
    report = alice.get(location)
    assert report.status_code == 200 and "New students can book a free first class online." in report.get_data(as_text=True)
    assert report_id in alice.get("/deep-research").get_data(as_text=True)  # listed under her saved reports
    assert alice.get(location).status_code == 200  # reopened
    assert bob.get(location).status_code == 404 and report_id not in bob.get("/deep-research").get_data(as_text=True)
    assert visitor.get(location).status_code == 302
    with sqlite3.connect(tmp_path / "ai.db") as conn:  # the spend is recorded once, for the right account, with no content
        rows = conn.execute("SELECT owner_id, report_id, status, purpose FROM ai_usage").fetchall()
    assert len(rows) == 1 and rows[0][0].startswith("id-alice") and rows[0][1] == report_id and rows[0][2] == "settled"
    assert len(env.model.calls) == 1

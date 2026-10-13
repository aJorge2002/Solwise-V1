"""Stage 3 — searching by a typed business type and a typed city, through the Discovery route.

A fake geocoder resolves cities to validated areas, and Overpass is driven through an injected
opener that records the exact query built. No network, no Groq. The critical check is that a
"Restaurants in San Diego" search builds the Overpass query from the San Diego bounds, never SLO,
and that raw city text and client coordinates never appear in a query.
"""

from __future__ import annotations

import html as htmllib
import itertools
import json
import socket
import sqlite3
import urllib.parse
from pathlib import Path

import pytest

from gambit.discovery import geocoding, overpass
from gambit.discovery.overpass import AREAS, CATEGORIES
from gambit.web.app import create_app

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "overpass" / "cafes.json"

# Validated areas the fake geocoder hands back (already in Overpass order).
SAN_DIEGO = overpass.Area("geocoded:san-diego", "San Diego, California, United States", 32.53, -117.61, 33.11, -116.90)
SAN_FRANCISCO = overpass.Area("geocoded:san-francisco", "San Francisco, California, United States", 37.70, -122.52, 37.83, -122.35)
SACRAMENTO = overpass.Area("geocoded:sacramento", "Sacramento, California, United States", 38.44, -121.56, 38.68, -121.36)


class FakeGeocoder:
    """Stands in for the real adapter: canned places, recorded calls, scripted ambiguity/errors."""

    def __init__(self, places=None, *, ambiguous=None, error=None):
        self.places = places or {}  # normalized query -> Area
        self.ambiguous = ambiguous or {}  # normalized query -> [Area, ...]
        self.error = error  # (code, message) to raise for any lookup
        self.calls = 0

    def _norm(self, text):
        return " ".join((text or "").split()).casefold()

    def _candidate(self, area):
        return geocoding.LocationCandidate(display_name=area.label, area=area)

    def resolve(self, text):
        self.calls += 1
        key = self._norm(text)
        if self.error:
            raise geocoding.GeocodingError(*self.error)
        if key in self.ambiguous:
            cands = [self._candidate(a) for a in self.ambiguous[key]]
            raise geocoding.GeocodingError("ambiguous", "Several places match that name. Choose the one you mean.", candidates=cands)
        if key in self.places:
            return self._candidate(self.places[key])
        raise geocoding.GeocodingError("location_not_found", "Gambit could not find that location.")

    def resolve_choice(self, text, display_name):
        self.calls += 1
        for area in self.ambiguous.get(self._norm(text), []):
            if area.label == display_name:
                return self._candidate(area)
        raise geocoding.GeocodingError("location_not_found", "That choice is no longer available.")


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=None):
        return self.payload


class Env:
    def __init__(self, tmp_path, geocoder, clock=None):
        elements = json.loads(FIXTURE.read_text(encoding="utf-8"))["elements"]
        self.payload = json.dumps({"elements": elements}).encode("utf-8")
        self.searched = []  # (category_key, area.key) passed to the real fetch
        self.queries = []  # Overpass query text that would be sent
        self.live_db = tmp_path / "live.db"
        ticks = itertools.count(0, 60)
        self.app = create_app(
            db_path=str(self.live_db), demo_db_path=str(tmp_path / "demo.db"),
            fetch=self._fetch, clock=clock or (lambda: next(ticks)),
            research_dir=str(tmp_path / "research"), websites_dir=str(tmp_path / "websites"),
            discovery_dir=str(tmp_path / "discovery"), geocoder=geocoder, environ={},
        )
        self.client = self.app.test_client()

    def _opener(self, request, timeout=None):
        self.queries.append(urllib.parse.parse_qs(request.data.decode("ascii"))["data"][0])
        return FakeResponse(self.payload)

    def _fetch(self, category, area):
        self.searched.append((category.key, area.key))
        return overpass.fetch_elements(category, area, opener=self._opener)

    def find(self, business_type, location, **extra):
        data = {"business_type": business_type, "location": location, **extra}
        response = self.client.post("/discover", data=data, follow_redirects=True)
        return response.status_code, htmllib.unescape(response.get_data(as_text=True))

    def saved(self):
        if not self.live_db.exists():
            return 0
        conn = sqlite3.connect(self.live_db)
        try:
            return conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]
        finally:
            conn.close()


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def geocoder_with_cities():
    return FakeGeocoder(places={
        "restaurants in san diego, ca": SAN_DIEGO, "san diego, ca": SAN_DIEGO,
        "san francisco, ca": SAN_FRANCISCO, "sacramento, ca": SACRAMENTO,
    })


# ---------------------------------------------------------------- the three example cities

def _assert_city_query(env, area):
    assert env.queries, "no Overpass query was built"
    box = f"({area.south},{area.west},{area.north},{area.east})"
    assert box in env.queries[0]
    # The San Luis Obispo bounds must NOT appear.
    slo = AREAS["san-luis-obispo"]
    assert f"({slo.south},{slo.west},{slo.north},{slo.east})" not in env.queries[0]


def test_restaurants_in_san_diego_builds_the_san_diego_query_not_san_luis_obispo(tmp_path):
    env = Env(tmp_path, FakeGeocoder(places={"san diego, ca": SAN_DIEGO}))
    status, html = env.find("Restaurants", "San Diego, CA")
    assert status == 200 and env.searched == [("restaurant", SAN_DIEGO.key)]
    _assert_city_query(env, SAN_DIEGO)
    assert "amenity" in env.queries[0] and "restaurant" in env.queries[0]  # the fixed category filter
    assert "San Diego, California, United States" in html
    # The fixture returns cafés. A restaurant search must not accept them, whatever a provider sends back.
    assert env.saved() == 0


def test_cafes_in_san_francisco(tmp_path):
    env = Env(tmp_path, FakeGeocoder(places={"san francisco, ca": SAN_FRANCISCO}))
    status, html = env.find("Cafés", "San Francisco, CA")
    assert status == 200 and env.searched == [("cafe", SAN_FRANCISCO.key)]
    _assert_city_query(env, SAN_FRANCISCO)


def test_fitness_facilities_in_sacramento(tmp_path):
    env = Env(tmp_path, FakeGeocoder(places={"sacramento, ca": SACRAMENTO}))
    status, html = env.find("Gyms", "Sacramento, CA")
    assert status == 200 and env.searched == [("fitness", SACRAMENTO.key)]
    _assert_city_query(env, SACRAMENTO)


# ---------------------------------------------------------------- SLO still works

def test_the_existing_san_luis_obispo_area_still_works_through_its_configured_key(tmp_path):
    # The owner flow and the legacy category+area path still use the fixed AREAS key, unchanged.
    env = Env(tmp_path, FakeGeocoder())
    response = env.client.post("/discover", data={"category": "cafe", "area": "san-luis-obispo"}, follow_redirects=True)
    assert response.status_code == 200
    assert env.searched == [("cafe", "san-luis-obispo")]
    slo = AREAS["san-luis-obispo"]
    assert f"({slo.south},{slo.west},{slo.north},{slo.east})" in env.queries[0]


def test_a_typed_city_that_resolves_to_slo_also_works(tmp_path):
    env = Env(tmp_path, FakeGeocoder(places={"san luis obispo, ca": AREAS["san-luis-obispo"]}))
    status, _ = env.find("Cafés", "San Luis Obispo, CA")
    assert status == 200 and env.searched == [("cafe", "san-luis-obispo")]


# ---------------------------------------------------------------- ambiguity

def test_an_ambiguous_city_asks_for_a_choice_and_searches_nothing(tmp_path):
    springfield = [
        overpass.Area("geocoded:springfield-il", "Springfield, Illinois, United States", 39.70, -89.72, 39.84, -89.58),
        overpass.Area("geocoded:springfield-mo", "Springfield, Missouri, United States", 37.10, -93.37, 37.28, -93.18),
    ]
    env = Env(tmp_path, FakeGeocoder(ambiguous={"springfield": springfield}))
    status, html = env.find("Restaurants", "Springfield")
    assert status == 200 and env.searched == []
    assert "Choose a location" in html or "Which location did you mean?" in html
    assert "Springfield, Illinois, United States" in html and "Springfield, Missouri, United States" in html
    assert 'name="chosen_place"' in html  # the radio choices are offered inside the form
    assert env.saved() == 0


def test_choosing_a_candidate_resubmits_and_searches_that_place(tmp_path):
    springfield = [
        overpass.Area("geocoded:springfield-il", "Springfield, Illinois, United States", 39.70, -89.72, 39.84, -89.58),
        overpass.Area("geocoded:springfield-mo", "Springfield, Missouri, United States", 37.10, -93.37, 37.28, -93.18),
    ]
    env = Env(tmp_path, FakeGeocoder(ambiguous={"springfield": springfield}))
    status, html = env.find("Restaurants", "Springfield", chosen_place="Springfield, Missouri, United States")
    assert status == 200 and env.searched == [("restaurant", "geocoded:springfield-mo")]
    _assert_city_query(env, springfield[1])


# ---------------------------------------------------------------- errors / fallbacks

def test_an_unknown_city_shows_a_clear_message_and_searches_nothing(tmp_path):
    env = Env(tmp_path, FakeGeocoder())
    status, html = env.find("Restaurants", "Nowhereville Zzz")
    assert status == 200 and env.searched == [] and env.saved() == 0
    assert "could not find that location" in html.lower() or "Check the location" in html
    assert 'value="Nowhereville Zzz"' in html  # the typed city is preserved
    assert "Nowhereville" not in "".join(env.queries)  # never reached a query


def test_geocoding_disabled_with_no_cache_is_a_clear_unavailable_message(tmp_path):
    env = Env(tmp_path, FakeGeocoder(error=("geocoding_disabled", "City search is not available in this build yet. San Luis Obispo, CA is available, or ask to enable city search.")))
    status, html = env.find("Restaurants", "San Diego, CA")
    assert status == 200 and env.searched == [] and env.saved() == 0
    assert "not available" in html.lower()
    assert "San Diego" not in "".join(env.queries)


def test_a_geocoder_timeout_is_reported_and_claims_no_success(tmp_path):
    env = Env(tmp_path, FakeGeocoder(error=("timeout", "The location service took too long to answer. Try again in a moment.")))
    status, html = env.find("Restaurants", "San Diego, CA")
    assert status == 200 and env.searched == []
    assert "took too long" in html and "Newly saved" not in html


def test_an_oversized_region_from_the_geocoder_is_rejected(tmp_path):
    env = Env(tmp_path, FakeGeocoder(error=("region_too_large", "That location covers too large an area to search. Try a specific city, for example \"San Diego, CA\".")))
    status, html = env.find("Restaurants", "California")
    assert status == 200 and env.searched == [] and env.saved() == 0
    assert "too large an area" in html


def test_an_empty_location_is_rejected_without_a_lookup(tmp_path):
    gc = FakeGeocoder(places={"san diego, ca": SAN_DIEGO})
    gc.error = ("missing_location", "Enter a city or region to search in.")
    env = Env(tmp_path, gc)
    status, html = env.find("Restaurants", "   ")
    assert status == 200 and env.searched == []
    assert "Enter a city or region" in html


# ---------------------------------------------------------------- business-type still gates first

def test_text_with_too_little_to_search_is_refused_before_any_geocoding(tmp_path):
    gc = FakeGeocoder(places={"san diego, ca": SAN_DIEGO})
    env = Env(tmp_path, gc)
    status, html = env.find("ab", "San Diego, CA")
    assert status == 200 and env.searched == [] and env.saved() == 0
    assert gc.calls == 0  # the text is rejected first, so the city is never looked up
    assert "Enter at least three letters or numbers" in html
    assert 'value="San Diego, CA"' in html  # typed city still preserved


def test_a_business_name_is_searched_in_the_geocoded_area_after_the_place_is_resolved(tmp_path):
    gc = FakeGeocoder(places={"san diego, ca": SAN_DIEGO})
    env = Env(tmp_path, gc)
    status, html = env.find("Yoga studios", "San Diego, CA")
    assert status == 200 and gc.calls == 1  # the place is needed for a name search too
    assert [category for category, _ in env.searched] == ["name"]
    assert "name search" in html and "doesn't support this business type" not in html


# ---------------------------------------------------------------- no raw text / coords in queries

def test_raw_city_text_and_client_coordinates_never_enter_the_overpass_query(tmp_path):
    env = Env(tmp_path, FakeGeocoder(places={"san diego, ca": SAN_DIEGO}))
    # A hostile location string plus bogus coordinates the client might try to smuggle in.
    env.client.post("/discover", data={
        "business_type": "Restaurants", "location": "San Diego, CA",
        "lat": "0", "lon": "0", "south": "-90", "area": "evil",
    }, follow_redirects=True)
    assert env.searched == [("restaurant", SAN_DIEGO.key)]
    query = env.queries[0]
    assert "San Diego" not in query and "evil" not in query
    _assert_city_query(env, SAN_DIEGO)


def test_the_cooldown_is_not_consumed_by_an_unresolved_location(tmp_path):
    env = Env(tmp_path, FakeGeocoder(places={"san diego, ca": SAN_DIEGO}), clock=lambda: 100.0)
    env.find("Restaurants", "Nowhereville")  # fails to resolve, no search, no cooldown spent
    status, html = env.find("Restaurants", "San Diego, CA")
    assert env.searched == [("restaurant", SAN_DIEGO.key)] and "Please wait" not in html


# ---------------------------------------------------------------- page form

def test_the_discover_page_has_a_free_text_location_input_with_examples_and_no_area_select(tmp_path):
    env = Env(tmp_path, FakeGeocoder())
    html = htmllib.unescape(env.client.get("/explore").get_data(as_text=True))
    assert '<label for="location">Location</label>' in html
    assert 'name="location"' in html and 'placeholder="City, state, or region"' in html
    assert 'autocomplete="off"' in html
    for example in ("San Diego, CA", "San Francisco, CA", "Sacramento, CA", "New York, NY", "San Luis Obispo, CA"):
        assert f'value="{example}"' in html
    assert 'name="area"' not in html  # the old dropdown is gone from this page
    assert '<label for="business-type">Business name or type</label>' in html  # the type input also takes a name


def test_typing_a_location_contacts_no_service(tmp_path):
    gc = FakeGeocoder(places={"san diego, ca": SAN_DIEGO})
    env = Env(tmp_path, gc)
    env.client.get("/explore?location=San%20Di&business_type=Restaurants")  # a GET never searches
    assert gc.calls == 0 and env.searched == [] and env.queries == []


# ---------------------------------------------------------------- configured-area fallback (Stage 3 fix)

SLO = AREAS["san-luis-obispo"]


def test_a_configured_city_resolves_without_calling_the_geocoder(tmp_path):
    gc = FakeGeocoder()  # no places registered; a geocoder call would raise location_not_found
    env = Env(tmp_path, gc)
    status, html = env.find("Cafés", "San Luis Obispo, CA")
    assert status == 200
    assert env.searched == [("cafe", "san-luis-obispo")]  # the fixed configured key, not a geocoded one
    assert gc.calls == 0  # the configured registry answered; Nominatim was never consulted
    slo = SLO
    assert f"({slo.south},{slo.west},{slo.north},{slo.east})" in env.queries[0]


def test_demo_mode_returns_fictional_results_for_a_configured_city_offline(tmp_path):
    gc = FakeGeocoder()
    env = Env(tmp_path, gc)
    status, html = env.find("Restaurants", "San Luis Obispo, CA", mode="demo")
    assert status == 200
    assert "fictional" in html.lower() and "(demo)" in html
    assert gc.calls == 0 and env.searched == []  # demo path: no geocoding, no Overpass fetch
    assert "City search is not available" not in html


def test_live_configured_city_uses_the_configured_bounding_box(tmp_path):
    gc = FakeGeocoder()
    env = Env(tmp_path, gc)
    env.find("Restaurants", "San Luis Obispo, CA")
    assert env.searched == [("restaurant", "san-luis-obispo")]
    assert env.queries == [overpass.build_query(CATEGORIES["restaurant"], SLO)]
    assert gc.calls == 0


def test_an_unrelated_city_is_not_treated_as_san_luis_obispo(tmp_path):
    # With geocoding disabled and San Diego not configured/cached, it must report unavailable,
    # never silently fall back to the SLO area.
    gc = FakeGeocoder(error=("geocoding_disabled", "City search is not available in this build yet. San Luis Obispo, CA is available, or ask to enable city search."))
    env = Env(tmp_path, gc)
    status, html = env.find("Restaurants", "San Diego, CA")
    assert status == 200 and env.searched == [] and env.queries == []
    assert "not available" in html.lower()
    slo = SLO
    assert f"({slo.south},{slo.west},{slo.north},{slo.east})" not in "".join(env.queries)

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



# ---------------------------------------------------------------- SLO still works


# ---------------------------------------------------------------- ambiguity


# ---------------------------------------------------------------- errors / fallbacks


# ---------------------------------------------------------------- business-type still gates first


# ---------------------------------------------------------------- no raw text / coords in queries


# ---------------------------------------------------------------- page form


def test_typing_a_location_contacts_no_service(tmp_path):
    gc = FakeGeocoder(places={"san diego, ca": SAN_DIEGO})
    env = Env(tmp_path, gc)
    env.client.get("/explore?location=San%20Di&business_type=Restaurants")  # a GET never searches
    assert gc.calls == 0 and env.searched == [] and env.queries == []


# ---------------------------------------------------------------- configured-area fallback (Stage 3 fix)

SLO = AREAS["san-luis-obispo"]




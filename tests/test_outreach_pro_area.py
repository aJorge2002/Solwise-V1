"""Outreach Pro (2026-11-26): the 25 mile area, trade by trade search. Fake geocoder, no network."""

from __future__ import annotations

from types import SimpleNamespace

from gambit.discovery.overpass import Area
from gambit.outreach import sources
from gambit.outreach.area import RunArea
from gambit.outreach.buyers import RunInputs
from gambit.outreach.htmlparse import parse
from gambit.outreach.qualify import qualify

# 33418 is Palm Beach Gardens, FL. West Palm Beach is about 10 miles south, Fort Lauderdale about 55.
POINTS = {"33418": (26.84, -80.14), "33401": (26.71, -80.06), "33301": (26.12, -80.14)}
CITIES = {"Palm Beach Gardens, FL": (26.82, -80.13), "West Palm Beach, FL": (26.71, -80.06),
          "Fort Lauderdale, FL": (26.12, -80.14), "Jupiter": (26.93, -80.09)}


class FakeGeocoder:
    def __init__(self):
        self.calls = []

    def resolve_zip(self, z):
        self.calls.append(z)
        if z not in POINTS:
            raise ValueError("unknown")
        lat, lon = POINTS[z]
        return SimpleNamespace(lat=lat, lon=lon)

    def candidates_for(self, text):
        self.calls.append(text)
        if text not in CITIES:
            return []
        lat, lon = CITIES[text]
        return [SimpleNamespace(area=Area(key=text, label=text, south=lat - .05, west=lon - .05, north=lat + .05, east=lon + .05))]


def inputs(zips=("33418",), cities=(), kind="trades", words=()):
    return RunInputs("AI receptionist", cities, zips, kind, words, "a short call", 10)


def test_zip_within_25_miles_is_near_and_far_is_not():
    area = RunArea(inputs(), FakeGeocoder())
    near = area.near(zip_code="33401")
    assert near is not None and 5 < near[0] < 15 and near[1] == "33418"
    assert area.near(zip_code="33301") is None
    assert area.miles(zip_code="33301")[0] > 25


def test_city_with_state_and_unknown_place():
    area = RunArea(inputs(), FakeGeocoder())
    assert area.near(city="West Palm Beach", state="FL") is not None
    assert area.near(city="Nowhere", state="FL") is None
    assert area.near() is None


def test_each_place_is_geocoded_once():
    geo = FakeGeocoder()
    area = RunArea(inputs(), geo)
    for _ in range(3):
        area.near(zip_code="33401")
    assert geo.calls.count("33401") == 1 and geo.calls.count("33418") == 1


def test_city_run_place_uses_box_centre():
    area = RunArea(inputs(zips=(), cities=("Jupiter",)), FakeGeocoder())
    assert area.near(zip_code="33418") is not None


def _page(text, url="https://altec.example/"):
    return [parse(url, f"<html><body><p>{text}</p><p>Email owner@altec.example</p></body></html>")]


def test_qualify_counts_a_nearby_town_with_its_distance():
    area = RunArea(inputs(), FakeGeocoder())
    pages = _page("Altec Roofing, 1200 Main Street, West Palm Beach, FL 33401, serves the county.")
    d = qualify("Altec Roofing", "altec.example", pages, inputs(), "2026-11-26T00:00:00Z", near=area.near)
    assert d.decision == "qualified" and d.distance is not None and d.distance[1] == "33418"
    without = qualify("Altec Roofing", "altec.example", pages, inputs(), "2026-11-26T00:00:00Z")
    assert without.decision == "skipped"


def test_qualify_far_town_still_skipped_and_hq_never_counts():
    area = RunArea(inputs(), FakeGeocoder())
    far = _page("Office: 10 Las Olas Blvd, Fort Lauderdale, FL 33301.")
    assert qualify("X", "altec.example", far, inputs(), "t", near=area.near).decision == "skipped"
    hq = _page("Corporate headquarters: 1200 Main Street, West Palm Beach, FL 33401.")
    assert qualify("X", "altec.example", hq, inputs(), "t", near=area.near).decision != "qualified"


def test_osm_search_uses_25_miles_for_zip_and_city(monkeypatch):
    from gambit.discovery import overpass
    seen = []
    monkeypatch.setattr(overpass, "fetch_elements", lambda cat, area, **k: seen.append(area) or [])
    sources.osm_candidates(inputs(zips=("33418",), cities=("Jupiter",)), geocoder=FakeGeocoder(), radius=25)
    assert len(seen) == 2 and all(a.radius_m and abs(a.radius_m - 25 * 1609.344) < 2 for a in seen)


def test_trade_words_and_trade_query():
    words = sources.trade_words(inputs(words=("pool service",)))
    assert words[:4] == ("HVAC", "plumbing", "roofing", "electrical") and "pool service" in words
    assert sources.trade_words(inputs(kind="restaurants")) == ()
    q = sources.search_query(inputs(), trade="roofing", radius=25)
    assert "roofing" in q and "within 25 miles of 33418" in q

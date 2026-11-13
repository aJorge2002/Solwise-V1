"""M1.2: search by U.S. ZIP code and radius.

The ZIP is resolved to coordinates by the existing geocoder (Nominatim, opt-in, cached, rate limited);
listings come from the existing OpenStreetMap search and are then filtered and ordered by real distance
from those coordinates. All providers here are fakes; nothing touches a network.
"""

from __future__ import annotations

import html as htmllib
import itertools
import json
import math
import re
import socket
import sqlite3
import urllib.error
import urllib.parse

import pytest

from gambit.discovery import geocoding, overpass
from gambit.discovery.geocoding import Geocoder, GeocodingError, ZipPlace
from gambit.web.app import create_app

CENTER = (35.2689, -120.6637)  # a synthetic ZIP centre
MILE_IN_DEGREES = 1 / 69.0933  # latitude degrees per mile (close enough to place test listings)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def cafe(osm_id, name, miles_north=0.0, miles_east=0.0, **tags):
    lat = CENTER[0] + miles_north * MILE_IN_DEGREES
    lon = CENTER[1] + miles_east * MILE_IN_DEGREES / math.cos(math.radians(CENTER[0]))
    return {"type": "node", "id": osm_id, "lat": lat, "lon": lon, "tags": {"amenity": "cafe", "name": name, **tags}}


# ---------------------------------------------------------------- pure helpers


def test_haversine_matches_known_distances():
    assert overpass.haversine_miles(0, 0, 0, 1) == pytest.approx(69.09, abs=0.1)  # a degree of longitude at the equator
    assert overpass.haversine_miles(35.0, -120.0, 36.0, -120.0) == pytest.approx(69.09, abs=0.2)
    assert overpass.haversine_miles(*CENTER, *CENTER) == 0
    assert overpass.haversine_miles(34.0522, -118.2437, 40.7128, -74.0060) == pytest.approx(2445, abs=15)  # LA to New York


def test_an_area_around_a_point_contains_the_whole_circle_and_remembers_it():
    area = overpass.area_around(*CENTER, 10, key="zip:93401:r10", label="ZIP 93401")
    assert (area.center_lat, area.center_lon, area.radius_m) == (*CENTER, round(10 * 1609.344))
    for bearing in range(0, 360, 15):  # every point on the circle is inside the box
        dlat = 10 * MILE_IN_DEGREES * math.cos(math.radians(bearing))
        dlon = 10 * MILE_IN_DEGREES * math.sin(math.radians(bearing)) / math.cos(math.radians(CENTER[0]))
        assert area.south <= CENTER[0] + dlat <= area.north and area.west <= CENTER[1] + dlon <= area.east
    assert (area.north - area.south) < 0.6  # a 10-mile radius is a small search, not a state


@pytest.mark.parametrize("miles", [0, 3, 7, 100, -5, "10", None, 10.5, True])
def test_only_the_four_offered_radii_are_accepted(miles):
    with pytest.raises(ValueError):
        overpass.area_around(*CENTER, miles, key="k", label="l")


def test_the_radii_are_exactly_5_10_25_and_50():
    assert overpass.RADIUS_CHOICES == (5, 10, 25, 50)


def test_listings_are_filtered_by_real_distance_and_sorted_nearest_first():
    area = overpass.area_around(*CENTER, 10, key="k", label="l")
    inside_box_outside_circle = cafe(5, "Corner Case", miles_north=9.0, miles_east=9.0)  # in the box, 12.7 miles away
    elements = [
        cafe(1, "Far Cafe", miles_north=9.5), cafe(2, "Near Cafe", miles_north=1.0), cafe(3, "Mid Cafe", miles_east=6.0),
        inside_box_outside_circle,
        {"type": "node", "id": 6, "tags": {"amenity": "cafe", "name": "No Coordinates"}},
        {"type": "node", "id": 7, "lat": float("nan"), "lon": -120.6, "tags": {"amenity": "cafe", "name": "Not A Number"}},
        {"type": "node", "id": 8, "lat": "35.27", "lon": "-120.66", "tags": {"amenity": "cafe", "name": "Text Coordinates"}},
        {"type": "way", "id": 9, "center": {"lat": CENTER[0] + 2 * MILE_IN_DEGREES, "lon": CENTER[1]},
         "tags": {"amenity": "cafe", "name": "Way With Centre"}},
    ]
    kept, inside = overpass.nearest_within(elements, area, limit=10)
    assert [e["tags"]["name"] for e in kept] == ["Near Cafe", "Way With Centre", "Mid Cafe", "Far Cafe"]
    assert inside == 4  # the corner listing, the one with no position and the broken ones are not counted


def test_only_the_nearest_are_kept_and_the_full_count_is_reported():
    area = overpass.area_around(*CENTER, 25, key="k", label="l")
    elements = [cafe(i, f"Cafe {i:02d}", miles_north=i * 0.5) for i in range(1, 16)]
    kept, inside = overpass.nearest_within(elements, area, limit=10)
    assert [e["tags"]["name"] for e in kept] == [f"Cafe {i:02d}" for i in range(1, 11)] and inside == 15


def test_radius_queries_use_the_box_and_a_larger_limit_while_category_queries_are_unchanged():
    area = overpass.area_around(*CENTER, 10, key="k", label="l")
    query = overpass.build_query(overpass.CATEGORIES["cafe"], area)
    box = f"({area.south},{area.west},{area.north},{area.east})"
    assert box in query and f"out body center {overpass.RADIUS_QUERY_LIMIT};" in query
    plain = overpass.build_query(overpass.CATEGORIES["cafe"], overpass.AREAS["san-luis-obispo"])
    assert f"out body center {overpass.MAX_RESULTS};" in plain


# ---------------------------------------------------------------- ZIP validation


@pytest.mark.parametrize("typed, expected", [("93401", "93401"), (" 93401 ", "93401"), ("00501", "00501")])
def test_a_five_digit_zip_is_accepted(typed, expected):
    assert geocoding.normalize_zip(typed) == expected


@pytest.mark.parametrize("typed", ["", "9340", "934011", "abcde", "93401-1234", "93 401", "93401; DROP", "٩٣٤٠١",
                                   "9340\n1", "<b>93401</b>", None, 93401])
def test_anything_else_is_not_a_zip(typed):
    assert geocoding.normalize_zip(typed) is None


# ---------------------------------------------------------------- the geocoder's ZIP lookup


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=None):
        return self.payload if limit is None else self.payload[:limit]


def postcode_result(zip_code="93401", lat="35.2689", lon="-120.6637", **extra):
    return {"lat": lat, "lon": lon, "class": "place", "type": "postcode", "addresstype": "postcode",
            "display_name": f"{zip_code}, San Luis Obispo County, California, United States", **extra}


class ZipGeocoderEnv:
    def __init__(self, tmp_path, payload=None, error=None, enabled=True):
        self.requests: list[str] = []
        self.payload = json.dumps([postcode_result()] if payload is None else payload).encode()
        self.error = error
        self.geocoder = Geocoder(enabled=enabled, cache_dir=tmp_path / "geocode", opener=self._open,
                                 clock=itertools.count(0, 10).__next__, sleep=lambda s: None)

    def _open(self, request, timeout=None):
        self.requests.append(request.full_url)
        if self.error:
            raise self.error
        return FakeResponse(self.payload)


def test_the_geocoder_never_makes_a_request_when_live_lookups_are_off(tmp_path):
    env = ZipGeocoderEnv(tmp_path, enabled=False)
    with pytest.raises(GeocodingError) as info:
        env.geocoder.resolve_zip("93401")
    assert info.value.code == "geocoding_disabled" and "ZIP" in info.value.message and env.requests == []


def test_a_zip_is_looked_up_as_a_postal_code_in_the_us_and_returns_validated_coordinates(tmp_path):
    env = ZipGeocoderEnv(tmp_path)
    place = env.geocoder.resolve_zip("93401")
    assert isinstance(place, ZipPlace) and place.zip_code == "93401"
    assert (place.lat, place.lon) == (35.2689, -120.6637) and "San Luis Obispo" in place.display_name
    params = urllib.parse.parse_qs(urllib.parse.urlparse(env.requests[0]).query)
    assert params["postalcode"] == ["93401"] and params["countrycodes"] == ["us"] and "q" not in params
    assert urllib.parse.urlparse(env.requests[0]).netloc == "nominatim.openstreetmap.org"  # the one fixed endpoint


def test_a_successful_zip_lookup_is_cached_so_a_repeat_makes_no_request(tmp_path):
    env = ZipGeocoderEnv(tmp_path)
    env.geocoder.resolve_zip("93401")
    again = env.geocoder.resolve_zip("93401")
    assert again.zip_code == "93401" and len(env.requests) == 1


def test_a_zip_and_a_city_with_similar_text_do_not_share_a_cache_entry(tmp_path):
    env = ZipGeocoderEnv(tmp_path)
    env.geocoder.resolve_zip("93401")
    assert env.geocoder._read_cache("93401") is None  # the city cache is separate from the ZIP cache


@pytest.mark.parametrize("bad", ["9340", "abcde", "93401-1234", ""])
def test_an_invalid_zip_is_refused_without_a_request(tmp_path, bad):
    env = ZipGeocoderEnv(tmp_path)
    with pytest.raises(GeocodingError) as info:
        env.geocoder.resolve_zip(bad)
    assert info.value.code == "invalid_zip" and env.requests == []


@pytest.mark.parametrize("payload", [
    [], [postcode_result(lat="abc")], [postcode_result(lon="")], [postcode_result(lat="nan")], [postcode_result(lat="inf")],
    [postcode_result(lat="51.5", lon="-0.12")],            # London: not in the U.S.
    [postcode_result(lat="95", lon="-120")],               # not a latitude
    [{"lat": "35.27", "lon": "-120.66", "class": "amenity", "type": "restaurant", "display_name": "A Restaurant, 93401"}],
    [postcode_result(zip_code="93402")],                   # a different ZIP is never substituted
    ["not a dict", 42, None],
])
def test_a_zip_with_no_usable_result_is_not_found_and_nothing_is_substituted(tmp_path, payload):
    env = ZipGeocoderEnv(tmp_path, payload=payload)
    with pytest.raises(GeocodingError) as info:
        env.geocoder.resolve_zip("93401")
    assert info.value.code == "zip_not_found" and "93401" in info.value.message


def test_results_far_apart_are_reported_as_ambiguous_rather_than_guessed(tmp_path):
    env = ZipGeocoderEnv(tmp_path, payload=[postcode_result(), postcode_result(lat="40.0", lon="-100.0")])
    with pytest.raises(GeocodingError) as info:
        env.geocoder.resolve_zip("93401")
    assert info.value.code == "zip_ambiguous"


def test_results_for_the_same_place_are_not_ambiguous(tmp_path):
    env = ZipGeocoderEnv(tmp_path, payload=[postcode_result(), postcode_result(lat="35.2701", lon="-120.6650")])
    assert env.geocoder.resolve_zip("93401").zip_code == "93401"


@pytest.mark.parametrize("error, code", [
    (urllib.error.HTTPError("https://x", 503, "busy", {}, None), "service_error"),
    (TimeoutError(), "timeout"),
    (urllib.error.URLError("down"), "unreachable"),
])
def test_a_geocoder_outage_is_its_own_error_and_is_not_cached(tmp_path, error, code):
    env = ZipGeocoderEnv(tmp_path, error=error)
    with pytest.raises(GeocodingError) as info:
        env.geocoder.resolve_zip("93401")
    assert info.value.code == code
    env.error = None
    assert env.geocoder.resolve_zip("93401").zip_code == "93401"  # nothing was remembered from the failure


def test_unreadable_oversized_or_wrongly_shaped_replies_are_refused(tmp_path):
    for payload, code in ((b"not json", "unreadable"), (b'{"lat": 1}', "unreadable"), (b"[" + b" " * (geocoding.MAX_RESPONSE_BYTES + 5) + b"]", "too_large")):
        env = ZipGeocoderEnv(tmp_path)
        env.payload = payload
        with pytest.raises(GeocodingError) as info:
            env.geocoder.resolve_zip("93401")
        assert info.value.code == code


def test_a_tampered_cache_file_is_ignored_and_never_half_used(tmp_path):
    env = ZipGeocoderEnv(tmp_path)
    env.geocoder.resolve_zip("93401")
    (cache_file,) = (tmp_path / "geocode").glob("*.json")
    data = json.loads(cache_file.read_text(encoding="utf-8"))
    data["result"]["lat"] = 999
    cache_file.write_text(json.dumps(data), encoding="utf-8")
    assert env.geocoder.resolve_zip("93401").lat == 35.2689  # re-fetched and re-validated
    assert len(env.requests) == 2


# ---------------------------------------------------------------- the Discover page


class FakeZipGeocoder:
    """Stands in for the geocoder in the web app: knows the ZIPs it is given and counts its calls."""

    def __init__(self, places=None, error=None):
        self.places = places if places is not None else {"93401": ZipPlace("93401", *CENTER, "93401, San Luis Obispo, California, United States")}
        self.error = error
        self.zip_calls: list[str] = []
        self.city_calls = 0

    def resolve_zip(self, text):
        self.zip_calls.append(text)
        if self.error:
            raise self.error
        zip_code = geocoding.normalize_zip(text)
        if zip_code is None:
            raise GeocodingError("invalid_zip", "Enter a five-digit U.S. ZIP code, like 93401.")
        if zip_code not in self.places:
            raise GeocodingError("zip_not_found", f"Gambit could not find ZIP code {zip_code}. Check the digits, or search by city instead. Nothing was searched.")
        return self.places[zip_code]

    def resolve(self, text):
        self.city_calls += 1
        raise GeocodingError("geocoding_disabled", "City search is not available in this build yet.")

    resolve_choice = resolve


class FakeOverpassResponse(FakeResponse):
    pass


class Env:
    def __init__(self, tmp_path, elements=None, geocoder=None):
        self.tmp_path = tmp_path
        self.elements = elements if elements is not None else []
        self.geocoder = geocoder or FakeZipGeocoder()
        self.searched: list[tuple[str, int | None]] = []  # (category key, radius metres)
        self.queries: list[str] = []
        self.provider_error: Exception | None = None
        ticks = itertools.count(0, 60)
        self.app = create_app(
            db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), fetch=self._fetch,
            clock=lambda: next(ticks), research_dir=str(tmp_path / "research"), websites_dir=str(tmp_path / "websites"),
            discovery_dir=str(tmp_path / "discovery"), geocoder=self.geocoder, environ={},
        )
        self.client = self.app.test_client()

    def _opener(self, request, timeout=None):
        if self.provider_error:
            raise self.provider_error
        self.queries.append(urllib.parse.parse_qs(request.data.decode("ascii"))["data"][0])
        return FakeResponse(json.dumps({"elements": self.elements}).encode())

    def _fetch(self, category, area):
        self.searched.append((category.key, area.radius_m))
        return overpass.fetch_elements(category, area, opener=self._opener)

    def search(self, typed, zip_code="", radius="", location="", **extra):
        data = {"business_type": typed, "location": location, "zip": zip_code, "radius": radius, **extra}
        response = self.client.post("/discover", data=data, follow_redirects=True)
        return response.status_code, htmllib.unescape(response.get_data(as_text=True))

    def saved(self):
        if not (self.tmp_path / "live.db").exists():
            return []
        with sqlite3.connect(self.tmp_path / "live.db") as conn:
            return [r[0] for r in conn.execute("SELECT name FROM businesses ORDER BY name")]


def result_names(html):
    return re.findall(r'<span class="biz-name">([^<]+)</span>', html)


LISTINGS = [
    cafe(1, "Harbor Roasters", miles_north=0.8, **{"addr:street": "Higuera St"}),
    cafe(2, "Daybreak Cafe", miles_north=3.0, miles_east=1.0),
    cafe(3, "Quiet Cup", miles_east=8.0),
    cafe(4, "Far Pines Cafe", miles_north=20.0),
    cafe(5, "Distant Brews", miles_north=45.0),
]




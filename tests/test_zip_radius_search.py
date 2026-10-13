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


def test_the_form_offers_an_optional_zip_and_the_four_radii_without_requiring_a_city(tmp_path):
    html = htmllib.unescape(Env(tmp_path).client.get("/explore").get_data(as_text=True))
    assert 'name="zip"' in html and 'inputmode="numeric"' in html and 'maxlength="5"' in html and 'pattern="[0-9]{5}"' in html
    for miles in (5, 10, 25, 50):
        assert f'<option value="{miles}"' in html
    assert re.search(r'<option value="10"[^>]*selected', html)  # 10 miles by default
    location = re.search(r'<input[^>]*name="location"[^>]*>', html).group(0)
    assert "required" not in location  # a ZIP can stand in for the city; the server still insists on one of them


def test_a_zip_and_radius_return_only_listings_within_that_distance_nearest_first(tmp_path):
    env = Env(tmp_path, LISTINGS)
    status, html = env.search("Coffee shops", "93401", "10")
    assert status == 200
    assert result_names(html) == ["Harbor Roasters", "Daybreak Cafe", "Quiet Cup"]
    assert "Found 3 cafés near ZIP 93401 (within 10 miles)" in html
    assert "0.8 mi" in html and "3.2 mi" in html and "8.0 mi" in html
    assert "93401, San Luis Obispo, California, United States" in html  # where the ZIP resolved to
    assert env.searched == [("cafe", round(10 * 1609.344))] and env.geocoder.zip_calls == ["93401"]
    assert env.saved() == ["Daybreak Cafe", "Harbor Roasters", "Quiet Cup"]


def test_a_larger_radius_reaches_further_and_a_smaller_one_narrows(tmp_path):
    env = Env(tmp_path, LISTINGS)
    assert result_names(env.search("Coffee shops", "93401", "5")[1]) == ["Harbor Roasters", "Daybreak Cafe"]
    assert result_names(env.search("Coffee shops", "93401", "25")[1]) == ["Harbor Roasters", "Daybreak Cafe", "Quiet Cup", "Far Pines Cafe"]
    assert "Distant Brews" not in env.search("Coffee shops", "93401", "25")[1]
    assert "Distant Brews" in env.search("Coffee shops", "93401", "50")[1]


def test_the_radius_defaults_to_ten_miles_when_it_is_left_out(tmp_path):
    env = Env(tmp_path, LISTINGS)
    assert result_names(env.search("Coffee shops", "93401", "")[1]) == ["Harbor Roasters", "Daybreak Cafe", "Quiet Cup"]


def test_a_business_name_can_be_combined_with_a_zip_and_radius(tmp_path):
    env = Env(tmp_path, LISTINGS)
    status, html = env.search("Daybreak", "93401", "10")
    assert result_names(html) == ["Daybreak Cafe"] and "Found 1 listing named" in html and "within 10 miles" in html
    assert env.searched == [("name", round(10 * 1609.344))]
    assert "Daybreak" not in env.queries[0] and "[a" in env.queries[0]  # only the strict pattern reaches the query


def test_a_zip_takes_the_place_of_the_city_and_never_calls_the_city_lookup(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("Coffee shops", "93401", "10", location="Los Angeles")
    assert result_names(html) and "Check the location" not in html
    assert env.geocoder.city_calls == 0  # the typed city is ignored, and the page says so
    assert "ZIP code is used instead of the city" in html


def test_a_radius_without_a_zip_is_ignored_and_the_city_search_is_unchanged(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("Coffee shops", "", "50", location="San Luis Obispo")
    assert env.searched == [("cafe", None)] and "within" not in html.split("Found")[1].split("</strong>")[0]


@pytest.mark.parametrize("bad", ["9340", "abcde", "93401-1234", "93 401", "93401; DROP TABLE businesses", "<script>1</script>"])
def test_an_invalid_zip_is_explained_and_nothing_is_looked_up_or_searched(tmp_path, bad):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("Coffee shops", bad, "10")
    assert "Enter a five-digit U.S. ZIP code" in html and 'aria-invalid="true"' in html
    assert env.geocoder.zip_calls == [] and env.searched == [] and env.saved() == []
    assert "<script>1</script>" not in html


@pytest.mark.parametrize("bad", ["7", "100", "abc", "-5", "10.5", "10 "])
def test_a_radius_that_is_not_offered_is_refused(tmp_path, bad):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("Coffee shops", "93401", bad)
    assert "Choose a radius of 5, 10, 25 or 50 miles" in html
    assert env.geocoder.zip_calls == [] and env.searched == []


def test_text_with_too_little_to_search_is_still_refused_before_the_zip_is_looked_up(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("ab", "93401", "10")
    assert "Enter at least three letters or numbers" in html and env.geocoder.zip_calls == []


def test_a_zip_that_cannot_be_found_says_so_and_does_not_search_somewhere_else(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("Coffee shops", "99999", "10")
    assert "could not find ZIP code 99999" in html and "search by city" in html
    assert env.searched == [] and env.saved() == [] and "Found" not in html


def test_the_geocoder_being_switched_off_is_its_own_message(tmp_path):
    env = Env(tmp_path, LISTINGS, geocoder=Geocoder(enabled=False))
    _, html = env.search("Coffee shops", "93401", "10")
    assert "ZIP search needs the location lookup" in html and "GAMBIT_ENABLE_GEOCODING" in html
    assert env.searched == []


def test_a_location_service_outage_is_not_reported_as_a_bad_zip_or_as_no_results(tmp_path):
    env = Env(tmp_path, LISTINGS, geocoder=FakeZipGeocoder(error=GeocodingError("unreachable", "Gambit could not reach the location service. Check your connection.")))
    _, html = env.search("Coffee shops", "93401", "10")
    assert "could not reach the location service" in html
    assert "could not find ZIP" not in html and "No listings" not in html and env.searched == []


def test_a_zip_shared_by_distant_places_asks_for_a_city_instead_of_guessing(tmp_path):
    env = Env(tmp_path, LISTINGS, geocoder=FakeZipGeocoder(error=GeocodingError("zip_ambiguous", "That ZIP code matches places far apart.")))
    _, html = env.search("Coffee shops", "93401", "10")
    assert "matches places far apart" in html and env.searched == []


def test_an_openstreetmap_outage_after_the_zip_resolved_is_its_own_state(tmp_path):
    env = Env(tmp_path, LISTINGS)
    env.provider_error = urllib.error.HTTPError("https://x", 503, "busy", {}, None)
    _, html = env.search("Coffee shops", "93401", "10")
    assert "did not complete" in html and "busy or temporarily unavailable" in html
    assert "No listings" not in html and "could not find ZIP" not in html and env.saved() == []


def test_no_listings_in_the_radius_offers_a_larger_one_and_does_not_widen_it_silently(tmp_path):
    env = Env(tmp_path, [cafe(9, "Distant Brews", miles_north=45.0)])
    _, html = env.search("Coffee shops", "93401", "10")
    assert "No cafés within 10 miles of ZIP 93401" in html and "does not mean" in html
    assert len(env.searched) == 1  # it did not retry with a bigger radius by itself
    forms = re.findall(r'<form[^>]*action="/discover"[^>]*class="[^"]*retry[^"]*"[^>]*>(.*?)</form>|<form[^>]*class="[^"]*retry[^"]*"[^>]*action="/discover"[^>]*>(.*?)</form>', html, re.S)
    assert forms, "a retry form is offered"
    assert 'name="radius" value="25"' in html and 'name="zip" value="93401"' in html and 'name="business_type" value="Coffee shops"' in html


def test_at_the_largest_radius_no_larger_one_is_offered(tmp_path):
    env = Env(tmp_path, [])
    _, html = env.search("Coffee shops", "93401", "50")
    assert "No cafés within 50 miles" in html and "Try a larger radius" not in html


def test_only_the_nearest_ten_are_shown_and_the_page_says_how_many_were_found(tmp_path):
    env = Env(tmp_path, [cafe(100 + i, f"Cafe {i:02d}", miles_north=i * 0.4) for i in range(1, 16)])
    _, html = env.search("Coffee shops", "93401", "10")
    assert result_names(html) == [f"Cafe {i:02d}" for i in range(1, 11)]
    assert "Showing 10 of the 15 listings the provider returned" in html


def test_a_full_provider_reply_warns_that_closer_listings_may_be_missing(tmp_path):
    full = [cafe(1000 + i, f"Cafe {i:03d}", miles_north=1 + i * 0.05) for i in range(overpass.RADIUS_QUERY_LIMIT)]
    env = Env(tmp_path, full)
    _, html = env.search("Coffee shops", "93401", "10")
    assert "may be incomplete" in html and "smaller radius" in html


def test_sample_mode_has_no_locations_so_a_zip_is_not_used(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("Coffee shops", "93401", "10", mode="demo")
    assert "Sample data has no locations" in html and env.geocoder.zip_calls == [] and env.queries == []


def test_the_search_pause_applies_to_zip_searches_too(tmp_path):
    env = Env(tmp_path, LISTINGS)
    env.app.extensions["gambit"].clock = lambda: 100.0
    env.search("Coffee shops", "93401", "10")
    _, html = env.search("Coffee shops", "93401", "25")
    assert "Please wait" in html and len(env.searched) == 1


def test_two_listings_with_the_same_name_are_shown_with_their_own_distance_and_address(tmp_path):
    env = Env(tmp_path, [cafe(1, "Harbor Cafe", miles_north=1.0, **{"addr:street": "Higuera St"}),
                         cafe(2, "Harbor Cafe", miles_north=7.0, **{"addr:street": "Foothill Blvd"})])
    _, html = env.search("Harbor Cafe", "93401", "10")
    assert result_names(html) == ["Harbor Cafe", "Harbor Cafe"]
    assert "Higuera St" in html and "1.0 mi" in html and "Foothill Blvd" in html and "7.0 mi" in html
    assert len(env.saved()) == 2


def test_a_result_can_be_selected_for_the_existing_research_workflow(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("Coffee shops", "93401", "10")
    link = re.search(r'href="(/research/biz_[a-f0-9]+)"', html).group(1)
    page = htmllib.unescape(env.client.get(link).get_data(as_text=True))
    assert "Harbor Roasters" in page and "Not researched yet" in page


def test_a_listing_with_no_position_is_never_included_because_its_distance_cannot_be_checked(tmp_path):
    env = Env(tmp_path, [{"type": "node", "id": 5, "tags": {"amenity": "cafe", "name": "Nowhere Cafe"}}, cafe(6, "Placed Cafe", miles_north=1)])
    _, html = env.search("Coffee shops", "93401", "10")
    assert result_names(html) == ["Placed Cafe"]


def test_signed_out_visitors_cannot_start_a_zip_search_when_accounts_are_on(tmp_path):
    from test_auth import AUTH_ENV
    geocoder = FakeZipGeocoder()
    app = create_app(db_path=str(tmp_path / "l.db"), demo_db_path=str(tmp_path / "d.db"), fetch=lambda c, a: [], geocoder=geocoder, environ=AUTH_ENV)
    response = app.test_client().post("/discover", data={"business_type": "Coffee shops", "location": "", "zip": "93401", "radius": "10"})
    assert response.status_code == 302 and "/login" in response.headers["Location"] and geocoder.zip_calls == []


def test_city_and_name_searches_without_a_zip_still_work_as_before(tmp_path):
    env = Env(tmp_path, [cafe(1, "Harbor Roasters", miles_north=0.8)])
    _, html = env.search("Coffee shops", "", "", location="San Luis Obispo")
    assert result_names(html) == ["Harbor Roasters"] and env.searched == [("cafe", None)]
    assert "within" not in html.split("<strong>Found")[1].split("</strong>")[0]


def test_an_openstreetmap_timeout_is_not_mistaken_for_a_location_service_failure(tmp_path):
    # Both providers use the word "timeout"; the page must say which one failed.
    env = Env(tmp_path, LISTINGS)
    env.provider_error = TimeoutError()
    _, html = env.search("Coffee shops", "93401", "10")
    assert "did not complete" in html and "Check the location" not in html and 'aria-invalid="true"' not in html
    geo = Env(tmp_path / "g", LISTINGS, geocoder=FakeZipGeocoder(error=GeocodingError("timeout", "The location service took too long to answer.")))
    _, html = geo.search("Coffee shops", "93401", "10")
    assert "location service took too long" in html and "did not complete" not in html and geo.searched == []

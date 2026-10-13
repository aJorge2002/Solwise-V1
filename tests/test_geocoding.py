"""Stage 3 — the geocoding adapter and its bounding-box maths, as pure units.

No network: the adapter is driven through an injected opener, and the rate-limit clock/sleep are
injected too. These tests cover conversion, validation, the populated-place filter, caching, the
rate limit, ambiguity, the default-disabled behaviour and every error path.
"""

from __future__ import annotations

import json

import pytest

from gambit.discovery import geocoding, overpass


# ---------------------------------------------------------------- bbox conversion / validation

def test_convert_bbox_reorders_nominatim_south_north_west_east_to_overpass_order():
    # Nominatim gives [south, north, west, east]; Overpass wants (south, west, north, east).
    assert geocoding.convert_bbox(["32.5", "33.1", "-117.6", "-116.9"]) == (32.5, -117.6, 33.1, -116.9)


@pytest.mark.parametrize("bad", [[], ["1", "2", "3"], ["a", "b", "c", "d"], None, "nope", ["1", "2", "3", "nan"]])
def test_convert_bbox_rejects_malformed_or_non_finite_values(bad):
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoding.convert_bbox(bad)
    assert info.value.code == "invalid_bounds"


def test_validate_bounds_accepts_a_normal_city_rectangle():
    geocoding.validate_bounds(32.5, -117.6, 33.1, -116.9)  # does not raise


@pytest.mark.parametrize(
    "coords, code",
    [
        ((33.1, -117.6, 32.5, -116.9), "invalid_bounds"),   # south >= north
        ((32.5, -116.9, 33.1, -117.6), "invalid_bounds"),   # west >= east
        ((-91.0, -117.6, 33.1, -116.9), "invalid_bounds"),  # latitude out of range
        ((32.5, -181.0, 33.1, -116.9), "invalid_bounds"),   # longitude out of range
        ((32.0, -124.0, 42.0, -114.0), "region_too_large"),  # all of California
    ],
)
def test_validate_bounds_rejects_bad_or_oversized_rectangles(coords, code):
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoding.validate_bounds(*coords)
    assert info.value.code == code


def test_normalize_query_lowercases_and_collapses_whitespace():
    assert geocoding.normalize_query("  San   DIEGO,  CA ") == "san diego, ca"


# ---------------------------------------------------------------- a fake Nominatim

def _result(display_name, bbox, *, addresstype="city", klass="boundary", typ="administrative"):
    return {"display_name": display_name, "boundingbox": [str(v) for v in bbox],
            "class": klass, "type": typ, "addresstype": addresstype}


SAN_DIEGO = _result("San Diego, California, United States", [32.53, 33.11, -117.61, -116.90])
SPRINGFIELD = [
    _result("Springfield, Illinois, United States", [39.70, 39.84, -89.72, -89.58]),
    _result("Springfield, Missouri, United States", [37.10, 37.28, -93.37, -93.18]),
    _result("Springfield, Massachusetts, United States", [42.07, 42.15, -72.62, -72.50]),
]


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=None):
        return self._payload


class FakeOpener:
    """Records calls and returns canned JSON (or a canned error/oversized body)."""

    def __init__(self, results, *, raise_exc=None, raw=None):
        self.results = results
        self.raise_exc = raise_exc
        self.raw = raw
        self.calls = 0
        self.urls = []

    def __call__(self, request, timeout=None):
        self.calls += 1
        self.urls.append(request.full_url)
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.raw is not None:
            return FakeResponse(self.raw)
        return FakeResponse(json.dumps(self.results).encode("utf-8"))


def make(results=None, *, enabled=True, cache_dir=None, raise_exc=None, raw=None, clock=None):
    opener = FakeOpener(results or [], raise_exc=raise_exc, raw=raw)
    ticks = iter([0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0])
    geocoder = geocoding.Geocoder(
        enabled=enabled, cache_dir=cache_dir, opener=opener,
        clock=clock or (lambda: next(ticks)), sleep=lambda s: None,
    )
    return geocoder, opener


@pytest.fixture(autouse=True)
def reset_rate_limit():
    geocoding.Geocoder._last_request_at = 0.0
    yield


# ---------------------------------------------------------------- resolve

def test_a_single_city_resolves_to_a_validated_overpass_area():
    geocoder, opener = make([SAN_DIEGO])
    place = geocoder.resolve("San Diego, CA")
    assert place.display_name == "San Diego, California, United States"
    assert isinstance(place.area, overpass.Area)
    assert (place.area.south, place.area.west, place.area.north, place.area.east) == (32.53, -117.61, 33.11, -116.90)
    assert opener.calls == 1
    assert "q=san+diego" in opener.urls[0]  # the normalized query, url-encoded


def test_several_matches_raise_ambiguous_with_candidate_display_names_and_search_nothing():
    geocoder, _ = make(SPRINGFIELD)
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve("Springfield")
    assert info.value.code == "ambiguous"
    names = [c.display_name for c in info.value.candidates]
    assert "Springfield, Illinois, United States" in names and len(names) == 3


def test_choosing_one_of_several_candidates_reresolves_server_side_and_ignores_client_coordinates(tmp_path):
    geocoder, opener = make(SPRINGFIELD, cache_dir=tmp_path)
    place = geocoder.resolve_choice("Springfield", "Springfield, Missouri, United States")
    assert place.display_name == "Springfield, Missouri, United States"
    # The bounds come from the server's own re-resolution, not from anything the browser sent.
    assert (place.area.south, place.area.north) == (37.10, 37.28)


def test_a_choice_that_no_longer_matches_is_refused():
    geocoder, _ = make(SPRINGFIELD)
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve_choice("Springfield", "Springfield, Oregon, United States")
    assert info.value.code == "location_not_found"


def test_an_unknown_city_is_a_clear_not_found_error():
    geocoder, _ = make([])
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve("Nowhereville Zzz")
    assert info.value.code == "location_not_found"


def test_a_result_that_is_only_an_unrelated_poi_does_not_count_as_a_place():
    poi = _result("Joe's Diner", [32.70, 32.71, -117.10, -117.09], klass="amenity", typ="restaurant", addresstype="amenity")
    geocoder, _ = make([poi])
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve("Joe's Diner")
    assert info.value.code == "location_not_found"


def test_an_oversized_region_result_is_dropped_so_whole_states_are_not_searched():
    california = _result("California, United States", [32.5, 42.0, -124.4, -114.1], addresstype="state")
    geocoder, _ = make([california])
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve("California")
    assert info.value.code == "location_not_found"  # the only result was unusable


@pytest.mark.parametrize("text, code", [("", "missing_location"), (" ", "missing_location"), ("a", "missing_location"), ("x" * 200, "invalid_location")])
def test_empty_or_overlong_input_is_refused_without_any_request(text, code):
    geocoder, opener = make([SAN_DIEGO])
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve(text)
    assert info.value.code == code and opener.calls == 0


# ---------------------------------------------------------------- disabled by default

def test_live_geocoding_is_disabled_by_default_and_uncached_cities_are_unavailable(tmp_path):
    geocoder, opener = make([SAN_DIEGO], enabled=False, cache_dir=tmp_path)
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve("San Diego, CA")
    assert info.value.code == "geocoding_disabled" and opener.calls == 0


def test_geocoder_enabled_reads_the_development_flag():
    assert geocoding.geocoder_enabled({"GAMBIT_ENABLE_GEOCODING": "1"}) is True
    assert geocoding.geocoder_enabled({"GAMBIT_ENABLE_GEOCODING": "0"}) is False
    assert geocoding.geocoder_enabled({}) is False
    assert geocoding.geocoder_enabled(None) is False


# ---------------------------------------------------------------- cache

def test_a_successful_lookup_is_cached_so_a_repeat_makes_no_request(tmp_path):
    geocoder, opener = make([SAN_DIEGO], cache_dir=tmp_path)
    first = geocoder.resolve("San Diego, CA")
    assert opener.calls == 1
    again, opener2 = geocoding.Geocoder(enabled=True, cache_dir=tmp_path, opener=FakeOpener([]), clock=lambda: 10.0, sleep=lambda s: None), None
    place = again.resolve("  san diego, ca  ")  # same place after normalisation
    assert place.display_name == first.display_name
    assert (place.area.south, place.area.east) == (first.area.south, first.area.east)


def test_a_cached_city_resolves_even_when_live_geocoding_is_disabled(tmp_path):
    warm, _ = make([SAN_DIEGO], cache_dir=tmp_path)
    warm.resolve("San Diego, CA")
    cold, opener = make([], enabled=False, cache_dir=tmp_path)
    place = cold.resolve("San Diego, CA")
    assert place.display_name == "San Diego, California, United States" and opener.calls == 0


def test_a_corrupt_cache_file_is_ignored_not_half_used(tmp_path):
    geocoder, opener = make([SAN_DIEGO], cache_dir=tmp_path)
    geocoder.resolve("San Diego, CA")
    for path in tmp_path.glob("*.json"):
        path.write_text("{ not json", encoding="utf-8")
    geocoder2, opener2 = make([SAN_DIEGO], cache_dir=tmp_path)
    geocoder2.resolve("San Diego, CA")  # falls back to a fresh request, no error
    assert opener2.calls == 1


# ---------------------------------------------------------------- rate limit

def test_the_adapter_waits_when_requests_come_faster_than_one_per_second():
    slept = []
    now = [100.0]
    geocoder = geocoding.Geocoder(
        enabled=True, opener=FakeOpener([SAN_DIEGO]),
        clock=lambda: now[0], sleep=lambda s: slept.append(s),
    )
    geocoding.Geocoder._last_request_at = 99.5  # half a second ago
    geocoder.resolve("San Diego, CA")
    assert slept and slept[0] == pytest.approx(0.5, abs=1e-6)


# ---------------------------------------------------------------- provider failures

def test_a_timeout_is_reported_safely():
    geocoder, _ = make(raise_exc=TimeoutError())
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve("San Diego, CA")
    assert info.value.code == "timeout"


def test_a_non_list_or_garbage_response_is_reported_as_unreadable():
    geocoder, _ = make(raw=b"<html>not json</html>")
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve("San Diego, CA")
    assert info.value.code == "unreadable"


def test_an_oversized_response_body_is_discarded():
    geocoder, _ = make(raw=b"[" + b" " * (geocoding.MAX_RESPONSE_BYTES + 10) + b"]")
    with pytest.raises(geocoding.GeocodingError) as info:
        geocoder.resolve("San Diego, CA")
    assert info.value.code == "too_large"


def test_no_automatic_retry_happens_on_failure():
    geocoder, opener = make(raise_exc=TimeoutError())
    with pytest.raises(geocoding.GeocodingError):
        geocoder.resolve("San Diego, CA")
    assert opener.calls == 1  # exactly one attempt, never a retry

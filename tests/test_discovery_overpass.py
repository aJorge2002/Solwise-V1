"""Offline tests for the Overpass client and record mapping. No test uses the network."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

from gambit.discovery import overpass
from gambit.discovery.overpass import AREAS, CATEGORIES, DiscoveryError

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "overpass" / "cafes.json"
CAFE, FITNESS, SLO = CATEGORIES["cafe"], CATEGORIES["fitness"], AREAS["san-luis-obispo"]


def payload_bytes(**overrides):
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload.update(overrides)
    return json.dumps(payload).encode("utf-8")


class FakeResponse:
    def __init__(self, body):
        self._body = body

    def read(self, size=-1):
        return self._body if size < 0 else self._body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener_returning(body, seen=None):
    def opener(request, timeout):
        if seen is not None:
            seen.append((request, timeout))
        return FakeResponse(body)

    return opener


def opener_raising(error):
    def opener(request, timeout):
        raise error

    return opener


def http_error(code):
    return urllib.error.HTTPError(overpass.ENDPOINT, code, "error", {}, io.BytesIO(b""))


# --- queries ---


def test_query_uses_only_the_approved_template_and_is_bounded():
    query = overpass.build_query(CAFE, SLO)
    assert query.startswith("[out:json][timeout:25]")
    assert f"[maxsize:{overpass.MAX_QUERY_MAXSIZE}]" in query  # server-side memory budget (8 MB)
    assert overpass.MAX_QUERY_MAXSIZE == 8_000_000 and overpass.MAX_RESPONSE_BYTES == 2_000_000
    assert 'nwr["amenity"="cafe"]["name"](35.256,-120.693,35.31,-120.627);' in query
    assert query.endswith("out body center 10;")


def test_fitness_query_covers_both_approved_tags():
    query = overpass.build_query(FITNESS, SLO)
    assert 'nwr["leisure"="fitness_centre"]["name"]' in query
    assert 'nwr["amenity"="gym"]["name"]' in query


# --- mapping elements to ingestion records ---


def elements():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["elements"]


def test_elements_become_records_with_only_the_fields_that_exist():
    records, skipped = overpass.elements_to_records(elements(), CAFE)
    assert skipped == 1  # the element with no name
    assert [record["name"] for record in records] == [
        "Test Café Alpha",
        "Test Café Beta",
        "Test Café Gamma",
        "Test Café Delta",
    ]
    alpha, beta, gamma, delta = records

    assert alpha["external_id"] == "node/9000001"  # provider-scoped id: OSM type plus number
    assert alpha["industry"] == "Café"
    assert alpha["source_url"] == "https://www.openstreetmap.org/node/9000001"
    assert alpha["primary_domain"] == "www.testcafealpha.example"
    assert alpha["website"] == "https://www.testcafealpha.example/menu"
    assert alpha["location"] == "100 Example Street, Testville, ZZ 00000"
    assert (alpha["lat"], alpha["lon"]) == (35.2801, -120.6601)
    assert alpha["osm_category"] == "amenity=cafe"
    assert alpha["attribution"] == "© OpenStreetMap contributors" and alpha["license"] == "ODbL-1.0"

    assert not {"primary_domain", "website", "location"} & set(beta)  # nothing invented
    assert (beta["lat"], beta["lon"]) == (35.2812, -120.6612)

    assert gamma["external_id"] == "way/9000003"
    assert gamma["primary_domain"] == "testgamma.example" and gamma["website"] == "testgamma.example"
    assert gamma["location"] == "Sample Avenue"
    assert (gamma["lat"], gamma["lon"]) == (35.2823, -120.6623)  # taken from the way's centre

    assert "primary_domain" not in delta and "website" not in delta  # unusable website dropped


def test_phone_numbers_and_email_addresses_are_never_collected():
    records, _ = overpass.elements_to_records(elements(), CAFE)
    text = json.dumps(records)
    assert "555 010" not in text and "hello@" not in text
    assert not any({"phone", "email"} & set(record) for record in records)


@pytest.mark.parametrize(
    "website",
    ["javascript:alert(1)", "ftp://files.example/x", "not a valid website", "http://", "   "],
)
def test_websites_that_are_not_plain_web_addresses_are_dropped(website):
    element = {"type": "node", "id": 1, "tags": {"name": "X", "amenity": "cafe", "website": website}}
    (record,), _ = overpass.elements_to_records([element], CAFE)
    assert "website" not in record and "primary_domain" not in record


@pytest.mark.parametrize(
    "element",
    [
        {"type": "node", "id": 1, "tags": {"name": "   "}},
        {"type": "node", "id": "1", "tags": {"name": "X"}},
        {"type": "area", "id": 1, "tags": {"name": "X"}},
        {"type": "node", "id": 1},
    ],
)
def test_elements_without_a_usable_id_or_name_are_skipped(element):
    assert overpass.elements_to_records([element], CAFE) == ([], 1)


# --- the HTTP call ---


def test_a_successful_search_sends_one_bounded_post_and_returns_elements():
    seen = []
    result = overpass.fetch_elements(CAFE, SLO, opener=opener_returning(payload_bytes(), seen))
    assert len(result) == 5
    (request, timeout), = seen
    assert request.full_url == overpass.ENDPOINT and request.get_method() == "POST"
    assert request.get_header("User-agent") == overpass.USER_AGENT
    assert timeout == overpass.REQUEST_TIMEOUT_SECONDS
    sent = urllib.parse.parse_qs(request.data.decode("ascii"))
    assert sent["data"] == [overpass.build_query(CAFE, SLO)]


@pytest.mark.parametrize(
    "failure, code",
    [
        (http_error(429), "rate_limited"),
        (http_error(504), "service_busy"),
        (http_error(503), "service_busy"),
        (http_error(500), "http_error"),
        (TimeoutError(), "timeout"),
        (urllib.error.URLError(TimeoutError()), "timeout"),
        (urllib.error.URLError("name resolution failed"), "unreachable"),
        (ConnectionResetError(), "unreachable"),
    ],
)
def test_service_failures_become_clear_messages(failure, code):
    with pytest.raises(DiscoveryError) as caught:
        overpass.fetch_elements(CAFE, SLO, opener=opener_raising(failure))
    assert caught.value.code == code
    message = caught.value.message
    assert message and "Traceback" not in message and "urllib" not in message


@pytest.mark.parametrize(
    "body, code",
    [
        pytest.param(b"<html>Gateway timeout</html>", "bad_response", id="html-instead-of-json"),
        pytest.param(b'["not", "an", "object"]', "bad_response", id="json-list"),
        pytest.param(b'{"version": 0.6}', "bad_response", id="no-elements"),
        pytest.param(b"\xff\xfe not utf-8", "bad_response", id="not-utf8"),
        pytest.param(
            b'{"elements": [], "remark": "runtime error: Query timed out in \\"query\\" at line 4."}',
            "query_failed",
            id="query-timed-out",
        ),
        pytest.param(b"x" * (overpass.MAX_RESPONSE_BYTES + 1), "too_large", id="over-size-limit"),
    ],
)
def test_unreadable_or_oversized_replies_are_refused(body, code):
    with pytest.raises(DiscoveryError) as caught:
        overpass.fetch_elements(CAFE, SLO, opener=opener_returning(body))
    assert caught.value.code == code


# --- Stage 3 fix: server-side maxsize raised to 8 MB, client cap unchanged, neutral message ---

def test_the_query_declares_an_eight_megabyte_server_memory_budget_and_keeps_other_limits():
    seen = []
    overpass.fetch_elements(
        CATEGORIES["restaurant"], SLO,
        opener=opener_returning(b'{"elements": []}', seen=seen),
    )
    (request, _timeout), = seen
    sent = urllib.parse.parse_qs(request.data.decode("ascii"))["data"][0]
    assert "[maxsize:8000000]" in sent  # 8 MB server-side memory budget
    assert "[timeout:25]" in sent  # unchanged compute timeout
    assert sent.endswith("out body center 10;")  # unchanged 10-result output cap
    assert 'nwr["amenity"="restaurant"]["name"]' in sent and 'nwr["amenity"="fast_food"]["name"]' in sent


def test_the_client_response_read_cap_is_unchanged_at_two_megabytes():
    assert overpass.MAX_RESPONSE_BYTES == 2_000_000  # client still refuses to read more than 2 MB
    # A reply larger than the client cap (but under the 8 MB server budget) is still discarded.
    oversized = b"x" * (overpass.MAX_RESPONSE_BYTES + 1)
    with pytest.raises(DiscoveryError) as caught:
        overpass.fetch_elements(CAFE, SLO, opener=opener_returning(oversized))
    assert caught.value.code == "too_large"


def test_a_runtime_error_remark_maps_to_a_neutral_query_failed_message():
    body = b'{"elements": [], "remark": "runtime error: query ran out of memory using about 2048 MB."}'
    with pytest.raises(DiscoveryError) as caught:
        overpass.fetch_elements(CAFE, SLO, opener=opener_returning(body))
    assert caught.value.code == "query_failed"
    assert caught.value.message == "The map service could not complete this search. Please try again later."
    assert "overloaded" not in caught.value.message.lower()  # no longer assumes overload
    assert "runtime error" not in caught.value.message.lower()  # raw provider text is not exposed

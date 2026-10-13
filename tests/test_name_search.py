"""M1 search: find a business by NAME (or any word in its name), not only by five fixed categories.

The typed text is reduced to a strict pattern made only of letters, digits and fixed wildcards before it
can reach the Overpass query, and every provider result is checked against that pattern again. Provider
(OpenStreetMap) and websites are fakes: nothing here touches a network.
"""

from __future__ import annotations

import html as htmllib
import itertools
import json
import re
import socket
import sqlite3
import urllib.error
import urllib.parse

import pytest
from research_support import FakeModel, FakeNetwork, model_json

from gambit.discovery import overpass
from gambit.discovery.overpass import AREAS
from gambit.web.app import create_app

AREA = AREAS["san-luis-obispo"]
SAFE_PATTERN = re.compile(r"(?:[a-z0-9]|\[[a-z0-9À-ſ]+\]|\.\{1,3\})+")

ELEMENTS = [
    {"type": "node", "id": 7100001, "lat": 35.280, "lon": -120.660,
     "tags": {"leisure": "fitness_centre", "name": "Harbor Yoga Studio", "addr:street": "Higuera St",
              "website": "https://harboryoga.test/studio"}},
    {"type": "node", "id": 7100002, "lat": 35.270, "lon": -120.650,
     "tags": {"leisure": "fitness_centre", "name": "Harbor Yoga Studio", "addr:street": "Foothill Blvd"}},
    {"type": "node", "id": 7100003, "lat": 35.281, "lon": -120.661,
     "tags": {"craft": "plumber", "name": "Joe's Plumbing & Heating", "website": "https://joesplumbing.test/"}},
    {"type": "node", "id": 7100004, "lat": 35.282, "lon": -120.662, "tags": {"amenity": "cafe", "name": "Café Piñata"}},
    {"type": "node", "id": 7100005, "lat": 35.283, "lon": -120.663, "tags": {"amenity": "cafe", "name": "Daybreak Roasters"}},
    {"type": "node", "id": 7100006, "lat": 35.284, "lon": -120.664, "tags": {"highway": "residential", "name": "Harbor Yoga Lane"}},
]


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=None):
        return self.payload


class Env:
    """Overpass answers with every element no matter what was asked, as a careless provider might."""

    def __init__(self, tmp_path, elements=None, geocoder_environ=None):
        self.tmp_path = tmp_path
        self.payload = json.dumps({"elements": ELEMENTS if elements is None else elements}).encode()
        self.searched: list[tuple[str, str, str]] = []  # (category key, name pattern, area key)
        self.queries: list[str] = []
        self.provider_error: Exception | None = None
        self.network, self.model = FakeNetwork(), FakeModel(model_json(), search="NONE")
        ticks = itertools.count(0, 60)
        self.app = create_app(
            db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), fetch=self._fetch,
            clock=lambda: next(ticks), research_dir=str(tmp_path / "research"), websites_dir=str(tmp_path / "websites"),
            discovery_dir=str(tmp_path / "discovery"), site_fetcher_factory=self.network.factory(),
            client_factory=lambda key: self.model, environ={"GROQ_API_KEY": "k", **(geocoder_environ or {})},
        )
        self.client = self.app.test_client()

    def _opener(self, request, timeout=None):
        if self.provider_error:
            raise self.provider_error
        self.queries.append(urllib.parse.parse_qs(request.data.decode("ascii"))["data"][0])
        return FakeResponse(self.payload)

    def _fetch(self, category, area):
        self.searched.append((category.key, category.name_regex, area.key))
        return overpass.fetch_elements(category, area, opener=self._opener)

    def search(self, typed, location="San Luis Obispo", **extra):
        data = {"business_type": typed, "location": location, **extra}
        response = self.client.post("/discover", data=data, follow_redirects=True)
        return response.status_code, htmllib.unescape(response.get_data(as_text=True))

    def saved(self):
        if not (self.tmp_path / "live.db").exists():
            return []
        with sqlite3.connect(self.tmp_path / "live.db") as conn:
            return [r[0] for r in conn.execute("SELECT name FROM businesses ORDER BY name, rowid")]


# ---------------------------------------------------------------- the sanitizer and the query


@pytest.mark.parametrize("typed, expected_words", [
    ("Harbor Yoga", "harbor.{1,3}yoga"),
    ("  HARBOR   yoga!! ", "harbor.{1,3}yoga"),
    ("Oak & Steam", "oak.{1,3}steam"),
    ("joe's", "joe.{1,3}s"),
    ("plumber", "plumber"),
])
def test_typed_names_become_a_strict_case_free_pattern(typed, expected_words):
    pattern = overpass.clean_name_query(typed)
    assert pattern is not None
    # vowels and n/c also match their accented forms, so "pinata" finds "Piñata"
    assert re.sub(r"\[[^\]]+\]", lambda m: m.group(0)[1], pattern) == expected_words
    assert SAFE_PATTERN.fullmatch(pattern)


@pytest.mark.parametrize("typed", ["", "  ", "a", "ab", "!!", "?? ##", "x" * 100, None])
def test_text_with_too_little_to_search_is_not_a_name_query(typed):
    assert overpass.clean_name_query(typed) is None


@pytest.mark.parametrize("hostile", [
    '"]; out; node(1); //', 'a"~"b', ".*", "(a|b)+", "x\\y", "harbor\nyoga", "'; DROP TABLE businesses; --",
    "<script>alert(1)</script>", "‮evil", "${jndi:ldap}", "[a-z]{1,9}",
])
def test_nothing_but_letters_digits_and_fixed_wildcards_can_reach_the_query(hostile):
    pattern = overpass.clean_name_query(hostile)
    if pattern is None:
        return
    assert SAFE_PATTERN.fullmatch(pattern), pattern
    query = overpass.build_query(overpass.name_category(hostile), AREA)
    body = query.split("(\n", 1)[1]
    lines = [line for line in body.splitlines() if '"name"~"' in line]
    assert len(lines) == len(overpass.NAME_SEARCH_KEYS)
    for line in lines:  # each line is exactly the template with only the safe pattern filled in
        assert re.fullmatch(r'  nwr\["name"~"' + SAFE_PATTERN.pattern + r'",i\]\["[a-z]+"\]\([-0-9.,]+\);', line), line
    assert body.count(";") == len(lines) + 2  # the search lines plus the template's own `);` and `out ...;`: nothing else


def test_the_name_query_is_bounded_to_the_area_and_to_business_like_listings():
    query = overpass.build_query(overpass.name_category("Harbor Yoga"), AREA)
    box = f"({AREA.south},{AREA.west},{AREA.north},{AREA.east})"
    assert f'["name"~"{overpass.clean_name_query("Harbor Yoga")}",i]' in query and box in query
    for key in overpass.NAME_SEARCH_KEYS:
        assert f'["{key}"]{box}' in query  # streets, parks and addresses do not qualify
    assert query.startswith("[out:json]") and "out body center" in query  # same limits as a category search


def test_category_searches_are_unchanged():
    query = overpass.build_query(overpass.CATEGORIES["cafe"], AREA)
    assert '["amenity"="cafe"]["name"]' in query and "~" not in query


def test_results_that_do_not_match_the_name_are_dropped_and_the_industry_comes_from_the_listing():
    category = overpass.name_category("Harbor Yoga")
    records, skipped = overpass.elements_to_records(ELEMENTS, category)
    # "Harbor Yoga Lane" is a street (no business tag): a careless provider returning it does not make it a result
    assert [r["name"] for r in records] == ["Harbor Yoga Studio", "Harbor Yoga Studio"]
    assert records[0]["industry"] == "Fitness Centre" and records[0]["osm_category"] == "leisure=fitness_centre"
    assert skipped == 0  # a non-match is not a "result without a name"
    assert [r["name"] for r in overpass.elements_to_records(ELEMENTS, overpass.name_category("pinata"))[0]] == ["Café Piñata"]


# ---------------------------------------------------------------- the Discover page


def test_a_business_name_finds_matching_listings_and_says_what_was_searched(tmp_path):
    env = Env(tmp_path)
    status, html = env.search("Harbor Yoga")
    assert status == 200
    assert html.count("Harbor Yoga Studio") == 2 and "Daybreak Roasters" not in html and "Joe's Plumbing" not in html
    assert "Harbor Yoga Lane" not in html  # a street is not a business listing
    assert "Found 2 listings named" in html and "Harbor Yoga" in html
    assert "matched against OpenStreetMap listing names" in html  # honest about what a name search is
    assert env.saved() == ["Harbor Yoga Studio", "Harbor Yoga Studio"]
    assert env.searched == [("name", overpass.clean_name_query("Harbor Yoga"), "san-luis-obispo")]
    assert f'"name"~"{overpass.clean_name_query("Harbor Yoga")}",i' in env.queries[0]
    assert "Harbor Yoga" not in env.queries[0]  # the typed text itself never appears, only the strict pattern


def test_a_service_outside_the_five_categories_is_searched_by_name_and_labelled_as_such(tmp_path):
    env = Env(tmp_path)
    status, html = env.search("heating")  # "plumbing" is now a mapped service; "heating" alone is not
    assert "Joe's Plumbing &amp; Heating".replace("&amp;", "&") in html
    assert "not a service search" in html  # the user is told this found names, not plumbers in general
    assert env.searched[0][0] == "name"


def test_a_supported_category_still_searches_by_category_not_name(tmp_path):
    env = Env(tmp_path)
    env.search("Coffee shops")
    assert env.searched == [("cafe", "", "san-luis-obispo")]


def test_accents_do_not_hide_a_business(tmp_path):
    env = Env(tmp_path)
    _, html = env.search("pinata")
    assert "Café Piñata" in html and "Harbor Yoga Studio" not in html


def test_ambiguous_names_show_every_candidate_with_its_own_address_and_source(tmp_path):
    env = Env(tmp_path)
    _, html = env.search("Harbor Yoga Studio")
    assert "Higuera St" in html and "Foothill Blvd" in html
    assert "https://www.openstreetmap.org/node/7100001" in html and "https://www.openstreetmap.org/node/7100002" in html
    assert "Possible duplicate" in html  # the second listing is flagged against the first; they are never merged
    assert len(env.saved()) == 2


def test_no_listing_with_that_name_is_a_calm_distinct_state_not_an_error(tmp_path):
    env = Env(tmp_path, elements=[])
    _, html = env.search("Nonexistent Bakery")
    assert "No listing named" in html and "does not mean" in html and "incomplete" in html
    assert "Check spelling" in html or "spelling" in html
    assert "alert-error" not in html and "Gambit doesn't support" not in html and "did not complete" not in html
    assert env.saved() == []


def test_a_provider_outage_is_its_own_state_and_is_not_called_not_found(tmp_path):
    env = Env(tmp_path)
    env.provider_error = urllib.error.HTTPError("https://x", 503, "busy", {}, None)
    _, html = env.search("Harbor Yoga")
    assert "did not complete" in html and "busy or temporarily unavailable" in html
    assert "No listing named" not in html and env.saved() == []


@pytest.mark.parametrize("typed", ["x", "!!", "ab", "x" * 90])
def test_text_too_short_or_long_to_search_is_refused_with_its_own_message(tmp_path, typed):
    env = Env(tmp_path)
    _, html = env.search(typed)
    assert "Enter at least three letters or numbers" in html or "too long" in html
    assert env.searched == [] and env.saved() == []


def test_a_blank_search_still_asks_for_something_to_search_for(tmp_path):
    env = Env(tmp_path)
    _, html = env.search("   ")
    assert "Enter a business type to search for." in html or "Enter a business name" in html
    assert env.searched == []


def test_an_unknown_city_is_a_location_problem_not_a_name_problem(tmp_path):
    env = Env(tmp_path)
    _, html = env.search("Harbor Yoga", location="Los Angeles")
    assert "Check the location" in html and "No listing named" not in html
    assert env.searched == []  # nothing is searched until the place is known


def test_the_search_pause_applies_to_name_searches_too(tmp_path):
    env = Env(tmp_path)
    env.app.extensions["gambit"].clock = lambda: 100.0
    env.search("Harbor Yoga")
    _, html = env.search("plumbing")
    assert "Please wait" in html and len(env.searched) == 1


def test_a_name_search_in_sample_mode_uses_only_fictional_data_and_no_network(tmp_path):
    env = Env(tmp_path)
    _, html = env.search("Harbor", mode="demo")
    assert "Harbor Roasters" in html and "Harbor Yoga Loft" in html and "Harbor Yoga Studio" not in html
    assert env.searched == [] and env.queries == []
    assert not (tmp_path / "live.db").exists()


def test_the_form_asks_for_a_name_or_a_type_and_does_not_promise_wider_coverage(tmp_path):
    env = Env(tmp_path)
    html = htmllib.unescape(env.client.get("/explore").get_data(as_text=True))
    assert "Business name or type" in html and "Harbor Yoga" in html  # example placeholder
    assert "every business" not in html.lower() and "nationwide" not in html.lower()


# ---------------------------------------------------------------- identity and research


def test_researching_one_of_two_same_named_listings_never_touches_the_other(tmp_path):
    env = Env(tmp_path)
    env.search("Harbor Yoga Studio")
    with sqlite3.connect(tmp_path / "live.db") as conn:
        rows = dict((r[1], r[0]) for r in conn.execute(
            "SELECT b.id, i.external_id FROM businesses b JOIN business_identifiers i ON i.business_id = b.id"))
    first, second = rows["node/7100001"], rows["node/7100002"]
    env.client.post(f"/research/{first}")
    assert [p.name for p in (tmp_path / "research").iterdir()] == [f"{first}.json"]
    assert "Not researched yet" in env.client.get(f"/research/{second}").get_data(as_text=True)
    assert "Potential consulting opportunities" in env.client.get(f"/research/{first}").get_data(as_text=True)
    assert env.model.search_calls == [] and len(env.model.calls) == 1  # the listing with a website needed one analysis only


def test_a_listing_found_by_name_is_searchable_even_without_enough_data_to_analyse(tmp_path):
    env = Env(tmp_path)
    _, html = env.search("Daybreak")
    assert "Daybreak Roasters" in html and "Address not listed" in html and "No website listed" in html
    assert "Research" in html  # it can still be selected; nothing is claimed about its finances


def test_signed_out_visitors_cannot_start_a_name_search_when_accounts_are_on(tmp_path):
    from test_auth import AUTH_ENV
    searches = []
    app = create_app(db_path=str(tmp_path / "l.db"), demo_db_path=str(tmp_path / "d.db"),
                     fetch=lambda c, a: searches.append(1) or [], environ=AUTH_ENV)
    response = app.test_client().post("/discover", data={"business_type": "Harbor Yoga", "location": "San Luis Obispo"})
    assert response.status_code == 302 and "/login" in response.headers["Location"] and searches == []

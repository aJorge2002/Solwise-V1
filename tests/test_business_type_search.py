"""Stage 2 of business-search expansion: a typed, searchable business type on the Discover page.

Typed text is looked up in a fixed list of approved names (no AI, no fuzzy matching) and only the
category key it resolves to is searched. These tests use a mocked Overpass opener and temporary
databases; they never reach the network.
"""

from __future__ import annotations

import html as htmllib
import itertools
import json
import re
import socket
import sqlite3
import urllib.parse
from pathlib import Path

import pytest

from gambit.discovery import business_types, overpass
from gambit.discovery.overpass import AREAS, CATEGORIES
from gambit.web.app import create_app

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "overpass" / "cafes.json"
AREA = "san-luis-obispo"
UNSUPPORTED = "Gambit doesn't support this business type yet. Try one of the available categories."
LABELS = [category.label for category in CATEGORIES.values()]


# ---------------------------------------------------------------- the resolver on its own

def test_the_original_five_categories_come_first_followed_by_the_mapped_services():
    # M1.3 added twelve service categories after the original five (their exact tags are in test_service_categories).
    assert list(CATEGORIES)[:5] == ["cafe", "fitness", "restaurant", "retail", "beauty"]
    assert len(CATEGORIES) == 17 and all(CATEGORIES[key].service for key in list(CATEGORIES)[5:])


@pytest.mark.parametrize("key", list(CATEGORIES))
def test_every_supported_category_resolves_by_key_and_by_its_menu_label(key):
    assert business_types.resolve(key) == key
    assert business_types.resolve(CATEGORIES[key].label) == key


def test_every_suggestion_offered_in_the_list_resolves_to_a_real_category():
    assert business_types.suggestions()[: len(LABELS)] == LABELS
    for name in business_types.suggestions():
        assert business_types.resolve(name) in CATEGORIES, name


@pytest.mark.parametrize(
    "typed, key",
    [
        ("Coffee shop", "cafe"), ("Coffeehouse", "cafe"), ("Café", "cafe"), ("Cafe", "cafe"),
        ("Gym", "fitness"), ("Fitness center", "fitness"), ("Fitness centre", "fitness"),
        ("Restaurant", "restaurant"), ("Fast food", "restaurant"),
        ("Retail store", "retail"), ("Clothing store", "retail"),
        ("Hair salon", "beauty"), ("Hairdresser", "beauty"), ("Spa", "beauty"),
    ],
)
def test_approved_synonyms_resolve_to_the_canonical_category(typed, key):
    assert business_types.resolve(typed) == key


@pytest.mark.parametrize(
    "typed", ["COFFEE SHOP", "coffee shop", "CoFfEe ShOp", "  coffee   shop  ", "coffee\tshop\n", "Coffee-shop", "Coffee shop!"]
)
def test_matching_ignores_case_extra_whitespace_and_punctuation(typed):
    assert business_types.resolve(typed) == "cafe"


@pytest.mark.parametrize(
    "typed, key",
    [("Restaurants", "restaurant"), ("Gyms", "fitness"), ("Coffee shops", "cafe"), ("Hair salons", "beauty"),
     ("Retail stores", "retail"), ("Cafes", "cafe"), ("Cafés", "cafe"), ("Fitness facilities", "fitness"),
     ("Hairdressers", "beauty"), ("Fitness centers", "fitness"), ("Spas", "beauty")],
)
def test_a_plural_last_word_is_accepted(typed, key):
    assert business_types.resolve(typed) == key


@pytest.mark.parametrize(
    "typed",
    ["Yoga studios", "yoga studio", "Yoga", "Pilates", "Pilates studio", "Fitness studio", "Bakery", "Bank",
     "Cafeteria", "Gymnasium", "Coffee", "Restaurant supply", "Gym and yoga studio", "Hair", "Salon equipment",
     "Dental supply", "Plumbing supply", "Roofing materials", "Electrical engineer", "Law school", "restaurant; drop table businesses", "", "   ", "!!!", None],
)
def test_anything_not_on_the_approved_list_is_refused_not_guessed(typed):
    assert business_types.resolve(typed) is None


def test_yoga_is_never_silently_treated_as_fitness():
    for typed in ("yoga", "Yoga studio", "Yoga studios", "hot yoga", "yoga and gym"):
        assert business_types.resolve(typed) != "fitness"
        assert business_types.resolve(typed) is None


def test_every_alias_points_at_a_real_category():
    assert set(business_types._ALIASES) <= set(CATEGORIES)
    assert set(business_types._LOOKUP.values()) == set(CATEGORIES)


# ---------------------------------------------------------------- the Discover page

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
    """An app whose Overpass requests go to a recording stand-in, with temporary databases."""

    def __init__(self, tmp_path, clock=None):
        elements = json.loads(FIXTURE.read_text(encoding="utf-8"))["elements"]
        self.payload = json.dumps({"elements": elements}).encode("utf-8")
        self.searched: list[tuple[str, str]] = []  # (category key, area key) given to the search
        self.queries: list[str] = []  # the Overpass query text that would have been sent
        self.live_db = tmp_path / "live.db"
        ticks = itertools.count(0, 60)  # a minute per call, so the pause between searches never applies
        self.app = create_app(
            db_path=str(self.live_db), demo_db_path=str(tmp_path / "demo.db"),
            fetch=self._fetch, clock=clock or (lambda: next(ticks)),
            research_dir=str(tmp_path / "research"), websites_dir=str(tmp_path / "websites"),
            discovery_dir=str(tmp_path / "discovery"), environ={},
        )
        self.client = self.app.test_client()

    def _opener(self, request, timeout=None):
        self.queries.append(urllib.parse.parse_qs(request.data.decode("ascii"))["data"][0])
        return FakeResponse(self.payload)

    def _fetch(self, category, area):
        self.searched.append((category.key, area.key))
        return overpass.fetch_elements(category, area, opener=self._opener)  # the real request builder

    def page(self, path="/explore"):
        response = self.client.get(path)
        return response.status_code, htmllib.unescape(response.get_data(as_text=True))

    def discover(self, business_type, area=AREA, **extra):
        data = {"business_type": business_type, "area": area, **extra}
        response = self.client.post("/discover", data=data, follow_redirects=True)
        return response.status_code, htmllib.unescape(response.get_data(as_text=True))

    def saved(self):
        if not self.live_db.exists():
            return 0
        connection = sqlite3.connect(self.live_db)
        try:
            return connection.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]
        finally:
            connection.close()


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_the_form_has_a_labelled_business_type_input_with_suggestions_and_a_free_text_location(env):
    status, html = env.page()
    assert status == 200
    assert '<label for="business-type">Business name or type</label>' in html
    assert 'placeholder="e.g. Harbor Yoga, plumbing, coffee shops"' in html
    assert 'name="business_type"' in html and 'list="business-types"' in html and 'autocomplete="off"' in html
    assert '<datalist id="business-types">' in html
    for name in business_types.suggestions():
        assert f'<option value="{name}">' in html
    for label in LABELS:
        assert label in html
    # Stage 3 replaced the fixed area dropdown with a free-text location input.
    assert '<label for="location">Location</label>' in html
    assert 'name="location"' in html and 'placeholder="City, state, or region"' in html
    assert 'name="category"' not in html  # the old industry menu is gone from this page
    assert '<select id="area" name="area">' not in html  # the fixed area dropdown is gone


def test_nothing_on_the_page_claims_a_wider_search_area(env):
    _, html = env.page()
    assert "nationwide" not in html.lower() and "anywhere" not in html.lower()


def test_typing_into_the_page_contacts_no_service(env):
    # Suggestions are a static list in the page, so there is nothing to call while typing.
    status, html = env.page("/explore?business_type=Coffee%20sh&area=san-luis-obispo")
    assert status == 200
    assert env.searched == [] and env.queries == [] and env.saved() == 0
    for forbidden in ("xmlhttprequest", "fetch(", "nominatim", "groq", "overpass-api"):
        assert forbidden not in html.lower()


@pytest.mark.parametrize(
    "typed, key",
    [("Coffee shops", "cafe"), ("  gYm ", "fitness"), ("Fast food", "restaurant"), ("Retail stores", "retail"),
     ("Hair salons", "beauty"), ("Cafés", "cafe"), ("Restaurants & food service", "restaurant"),
     ("Beauty & personal care", "beauty")],
)
def test_a_valid_submission_searches_the_canonical_category(tmp_path, typed, key):
    env = Env(tmp_path)
    status, html = env.discover(typed)
    assert status == 200 and "The search did not complete" not in html
    assert env.searched == [(key, AREA)]
    assert len(env.queries) == 1


def test_a_successful_search_shows_results_and_how_the_typed_words_were_understood(env):
    status, html = env.discover("Coffee shops")
    assert status == 200 and "Test Café Alpha" in html and env.saved() == 4
    assert "Searched as Cafés for “Coffee shops”" in html
    assert 'value="Coffee shops"' in html  # what was typed stays in the box


def test_typing_the_menu_label_does_not_add_a_redundant_note(env):
    _, html = env.discover("Cafés")
    assert "Test Café Alpha" in html and "Searched as" not in html


@pytest.mark.parametrize("typed", ["Yoga studios", "yoga", "Pilates", "Bakery", "Locksmith"])
def test_a_type_outside_the_five_categories_is_searched_by_name_and_labelled_as_a_name_search(env, typed):
    # Before, these were refused. They are not categories, so they are NOT guessed into one: they are searched
    # as what they are, words in a listing's name, and the page says so.
    status, html = env.discover(typed)
    assert status == 200 and UNSUPPORTED not in html
    assert env.searched == [("name", AREA)]
    assert env.queries == [overpass.build_query(overpass.name_category(typed), AREAS[AREA])]
    assert typed not in env.queries[0]  # only the strict pattern is sent, never the typed words
    assert "No listing named" in html and "does not mean" in html  # the fixture has no such name: a calm empty state
    assert f'value="{typed}"' in html  # the typed text is kept for editing


@pytest.mark.parametrize("typed", ["ab", "!!", "  x  ", "x" * 90])
def test_text_with_too_little_to_search_is_refused_with_its_own_message_and_nothing_is_searched(env, typed):
    status, html = env.discover(typed)
    assert status == 200
    assert "Enter at least three letters or numbers" in html
    if len(typed) <= 80:  # what was typed stays in the box for editing (longer text is trimmed to 80 characters)
        assert f'value="{typed.strip()}"' in html
    for label in LABELS:  # the available categories are still offered
        assert label in html.split("Check the business type.")[1]
    assert env.searched == [] and env.queries == [] and env.saved() == 0
    assert 'aria-invalid="true"' in html and 'id="type-error"' in html
    assert "Try sample data" not in html  # the problem is the wording, not the live service
    assert "Newly saved" not in html


def test_yoga_studios_is_not_searched_as_fitness(env):
    _, html = env.discover("Yoga studios")
    assert ("fitness", AREA) not in env.searched  # never silently treated as the nearest category
    assert env.searched == [("name", AREA)] and "No listing named" in html


def test_an_empty_business_type_asks_for_one_and_searches_nothing(env):
    for blank in ("", "    "):
        status, html = env.discover(blank)
        assert status == 200 and "Enter a business type to search for." in html
        assert "Check the business type." in html
    assert env.searched == [] and env.saved() == 0


def test_an_unsupported_type_does_not_use_up_the_pause_between_live_searches(tmp_path):
    frozen = Env(tmp_path, clock=lambda: 100.0)  # time never moves
    frozen.discover("ab")  # too little to search: refused, so no search happened and no pause starts
    _, html = frozen.discover("Gyms")
    assert frozen.searched == [("fitness", AREA)] and "Please wait" not in html


def test_the_search_pause_still_applies_to_typed_searches(tmp_path):
    frozen = Env(tmp_path, clock=lambda: 100.0)
    frozen.discover("Gyms")
    _, html = frozen.discover("Restaurants")
    assert "Please wait" in html and len(frozen.searched) == 1
    assert 'value="Restaurants"' in html


def test_the_chosen_location_still_has_to_be_a_listed_area(env):
    status, html = env.discover("Gyms", area="mars")
    assert status == 200 and "Please choose a location and an industry" in html
    assert env.searched == [] and 'value="Gyms"' in html
    status, html = env.discover("Gyms", area=AREA)
    assert status == 200 and env.searched == [("fitness", AREA)]
    assert "San Luis Obispo, CA" in html


def test_punctuation_around_an_approved_name_cannot_change_the_query(env):
    status, _ = env.discover('restaurant"];')  # reads as "restaurant"; the symbols are discarded
    assert status == 200
    assert env.searched == [("restaurant", AREA)]
    assert env.queries == [overpass.build_query(CATEGORIES["restaurant"], AREAS[AREA])]


@pytest.mark.parametrize(
    "hostile",
    ['"];out;', "cafe\"]['name'];", "gym; DROP TABLE businesses", "restaurant\" or 1=1", "../../etc/passwd",
     'restaurant"];out;node(around:100000)["amenity"="bank"];'],
)
def test_hostile_text_cannot_change_the_query_whatever_is_searched(env, hostile):
    status, _ = env.discover(hostile)
    assert status == 200
    for query in env.queries:  # if it was searched at all (as a name), the request is the template plus a strict pattern
        body = query.split("(\n", 1)[1]
        assert body.count(";") == body.count("nwr[") + 2
        for line in body.splitlines():
            if "nwr[" in line:
                assert re.fullmatch(
                    r'  nwr\["name"~"(?:[a-z0-9]|\[[a-z0-9\u00c0-\u017f]+\]|\.\{1,3\})+",i\]\["[a-z]+"\]\([-0-9.,]+\);', line), line
        for forbidden in ('"];', "around:", "DROP", "etc/passwd", "1=1", "'name'"):
            assert forbidden not in query
    assert all(category == "name" or category in CATEGORIES for category, _ in env.searched)


def test_markup_typed_into_the_box_is_shown_back_escaped(env):
    response = env.client.post("/discover", data={"business_type": "<script>alert(1)</script>", "area": AREA},
                               follow_redirects=True)
    raw = response.get_data(as_text=True)
    assert "<script>alert(1)</script>" not in raw and "&lt;script&gt;alert(1)&lt;/script&gt;" in raw
    assert "<script>" not in "".join(env.queries) and "alert(1)" not in "".join(env.queries)  # markup never reaches the query


def test_the_request_sent_for_a_typed_search_is_exactly_the_approved_template(env):
    env.discover("Hair salons")
    assert env.queries == [overpass.build_query(CATEGORIES["beauty"], AREAS[AREA])]
    assert "Hair salons" not in env.queries[0]  # the words typed are not in the request


def test_when_both_fields_are_posted_only_the_typed_type_is_used(env):
    response = env.client.post("/discover", data={"business_type": "Gyms", "category": "cafe", "area": AREA})
    assert response.status_code == 302
    assert env.searched == [("fitness", AREA)]


def test_demo_mode_accepts_a_typed_type_without_any_request(env):
    status, html = env.discover("Hair salons", mode="demo")
    assert status == 200 and "(demo)" in html and "fictional" in html.lower()
    assert env.searched == [] and env.queries == []


def test_posting_a_category_key_directly_still_works_and_is_still_validated(env):
    ok = env.client.post("/discover", data={"category": "cafe", "area": AREA}, follow_redirects=True)
    assert ok.status_code == 200 and env.searched == [("cafe", AREA)]
    bad = env.client.post("/discover", data={"category": "yoga", "area": AREA}, follow_redirects=True)
    assert "Please choose a location and an industry" in bad.get_data(as_text=True)
    assert env.searched == [("cafe", AREA)]


def test_the_owner_flow_still_uses_its_own_industry_menu_and_search(env):
    status, html = env.page("/owner/not-found?name=Harbor&location=San+Luis+Obispo")
    assert status == 200 and '<select id="category" name="category">' in html
    assert 'name="business_type"' not in html
    response = env.client.post("/owner/find?name=Harbor&location=San+Luis+Obispo", data={"category": "fitness"})
    assert response.status_code == 302 and env.searched == [("fitness", AREA)]

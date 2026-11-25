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



def test_nothing_on_the_page_claims_a_wider_search_area(env):
    _, html = env.page()
    assert "nationwide" not in html.lower() and "anywhere" not in html.lower()




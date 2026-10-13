"""M5.2: business search is paused. It stays visible, says it is on the way, and can make no map or geocoding call.

Through the real Flask app; the map provider and the geocoder are spies that fail the test if used."""

from __future__ import annotations

import re

import pytest

from gambit.web import app as web_app
from gambit.web.app import create_app
from test_web_app import Env, block_network

PANEL = "Business search is on the way"


class Spy:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("a paused search used the map provider")


class GeocoderSpy:
    enabled = True

    def __getattr__(self, name):
        raise AssertionError(f"a paused search used the geocoder ({name})")


@pytest.fixture
def paused(tmp_path, monkeypatch):
    block_network(monkeypatch)
    fetch = Spy()
    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), fetch=fetch,
                     geocoder=GeocoderSpy(), search_paused=True)
    return app, fetch


def test_the_explore_page_shows_the_on_the_way_panel_instead_of_the_search_form(paused):
    app, fetch = paused
    html = app.test_client().get("/explore").get_data(as_text=True)
    assert PANEL in html and 'id="discover-form"' not in html
    assert re.search(r'<a class="btn[^"]*" href="/workspace">Upload a statement</a>', html)
    assert fetch.calls == 0


@pytest.mark.parametrize("form", [
    {"category": "cafe", "area": "san-luis-obispo"},
    {"business_type": "cafe", "location": "San Luis Obispo", "zip": "93401", "radius": "10"},
    {"business_type": "plumber", "area": "san-luis-obispo"},
])
def test_a_posted_search_runs_nothing_and_shows_the_panel(paused, form):
    app, fetch = paused
    client = app.test_client()
    response = client.post("/discover", data=form, headers={"Origin": "http://localhost"})
    html = response.get_data(as_text=True)
    assert response.status_code == 200 and PANEL in html
    assert fetch.calls == 0


def test_the_sidebar_marks_business_search_as_soon(paused):
    app, _ = paused
    html = app.test_client().get("/workspace").get_data(as_text=True)
    side = html.split('id="sidebar"', 1)[1].split("</aside>", 1)[0]
    assert re.search(r'<span class="nav-label">Find your business</span>\s*<span class="nav-tag">Soon</span>', side)


def test_search_still_works_when_not_paused(tmp_path, monkeypatch):
    block_network(monkeypatch)
    env = Env(tmp_path)  # the shared test app: search_paused defaults to False
    env.client.post("/discover", data={"category": "cafe", "area": "san-luis-obispo"})
    assert env.calls == 1
    assert PANEL not in env.page("/explore")[1]


def test_the_real_app_starts_with_search_paused(monkeypatch):
    seen = {}

    def fake_create_app(**kwargs):
        seen.update(kwargs)
        raise web_app.AuthConfigurationError("stop here")

    monkeypatch.setattr(web_app, "create_app", fake_create_app)
    assert web_app.main([]) == 2
    assert seen["search_paused"] is web_app.SEARCH_PAUSED is True

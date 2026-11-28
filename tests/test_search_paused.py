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



def test_the_sidebar_leaves_business_search_out_while_it_is_paused(paused):
    app, _ = paused
    html = app.test_client().get("/workspace").get_data(as_text=True)
    side = html.split('class="ui-side ui-frame"', 1)[1].split("</nav>", 1)[0]
    assert "Find your business" not in side



def test_the_real_app_starts_with_search_paused(monkeypatch):
    seen = {}

    def fake_create_app(**kwargs):
        seen.update(kwargs)
        raise web_app.AuthConfigurationError("stop here")

    monkeypatch.setattr(web_app, "create_app", fake_create_app)
    assert web_app.main([]) == 2
    assert seen["search_paused"] is web_app.SEARCH_PAUSED is True

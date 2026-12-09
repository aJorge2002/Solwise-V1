"""Smoke tests for the gambit. web app. Mocked API, temporary databases, no network."""

from __future__ import annotations

import itertools
import json
import re
import socket
import sqlite3
from pathlib import Path

import pytest

from gambit.db.connection import UnsafeDatabasePathError
from gambit.discovery.overpass import DiscoveryError
from gambit.web.app import create_app

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "overpass" / "cafes.json"
FORM = {"category": "cafe", "area": "san-luis-obispo"}


class Env:
    """An app wired to a mock API and temporary databases."""

    def __init__(self, tmp_path, elements=None, error=None, clock=None):
        self.elements = elements if elements is not None else json.loads(
            FIXTURE.read_text(encoding="utf-8")
        )["elements"]
        self.error = error
        self.calls = 0
        self.live_db = tmp_path / "live.db"
        self.demo_db = tmp_path / "demo.db"
        ticks = itertools.count(0, 60)  # each call is a minute later, so the pause never triggers
        self.app = create_app(
            db_path=str(self.live_db),
            demo_db_path=str(self.demo_db),
            fetch=self._fetch,
            clock=clock or (lambda: next(ticks)),
        )
        self.client = self.app.test_client()

    def _fetch(self, category, area):
        self.calls += 1
        if self.error:
            raise self.error
        return self.elements

    def page(self, path="/explore", **kwargs):
        response = self.client.get(path, **kwargs)
        return response.status_code, response.get_data(as_text=True)

    def discover(self, data=None, **kwargs):
        response = self.client.post("/discover", data=data or FORM, follow_redirects=True, **kwargs)
        return response.status_code, response.get_data(as_text=True)

    def count(self, database, table="businesses"):
        connection = sqlite3.connect(database)
        try:
            return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            connection.close()


def block_network(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


def stat(html, label):
    match = re.search(rf'<span class="stat-value">(\d+)</span><span class="stat-label">{label}</span>', html)
    assert match, f"no {label!r} statistic on the page"
    return int(match.group(1))



def test_about_page_explains_the_data_and_its_limits(env):
    status, html = env.page("/your-data")
    assert status == 200
    for expected in ("Open Database License", "OpenStreetMap contributors", "What happens to your files",
                     "Email addresses, phone numbers, street addresses and card numbers are removed"):
        assert expected in html


def test_static_style_and_friendly_404(env):
    status, css = env.page("/static/gambit.css")
    assert status == 200 and "#0b1f3a" in css
    status, html = env.page("/nowhere")
    assert status == 404 and "Page not found" in html



def test_the_database_cannot_be_placed_in_onedrive(tmp_path):
    with pytest.raises(UnsafeDatabasePathError):
        create_app(db_path=str(tmp_path / "OneDrive" / "gambit.db"))


# --- presentation: sections, filters, states, hidden internals ---


def section(html, name):
    """The part of the page between one section's id and the next."""
    start = html.index(f'id="{name}"')
    following = [html.find(f'id="{other}"', start + 1) for other in ("search", "statistics", "results")]
    ends = [position for position in following if position > start] + [html.find("</main>", start)]
    return html[start : min(position for position in ends if position > start)]




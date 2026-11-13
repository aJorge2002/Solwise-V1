"""The Research Business action in the web app: explicit POST only, saved reports, safe errors."""

from __future__ import annotations

import itertools
import json
import socket
import sqlite3

import pytest
from research_support import HOST, FakeModel, FakeNetwork, model_json

from gambit.research import groq, store
from gambit.research.groq import GroqError
from gambit.web.app import create_app

SECRET = "AIzaSy-TEST-KEY-do-not-use-0000000000"
FORM = {"category": "cafe", "area": "san-luis-obispo"}
ELEMENTS = [
    {"type": "node", "id": 9100001, "lat": 35.28, "lon": -120.66,
     "tags": {"amenity": "cafe", "name": "Harbor Yoga Studio", "website": f"https://{HOST}/studio"}},
    {"type": "node", "id": 9100002, "lat": 35.281, "lon": -120.661,
     "tags": {"amenity": "cafe", "name": "No Site Cafe"}},
]


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class Env:
    def __init__(self, tmp_path, model=None, environ=None, network=None):
        self.tmp_path = tmp_path
        self.network = network or FakeNetwork()
        self.model = model or FakeModel(model_json())
        self.clients_built = 0
        ticks = itertools.count(0, 60)

        def build_client(key):
            self.clients_built += 1
            return self.model

        self.app = create_app(
            db_path=str(tmp_path / "live.db"),
            demo_db_path=str(tmp_path / "demo.db"),
            fetch=lambda category, area: ELEMENTS,
            clock=lambda: next(ticks),
            research_dir=str(tmp_path / "research"),
            site_fetcher_factory=self.network.factory(),
            client_factory=build_client,
            environ={groq.API_KEY_VARIABLE: SECRET} if environ is None else environ,
        )
        self.client = self.app.test_client()
        self.client.post("/discover", data=FORM)

    def id_of(self, name):
        connection = sqlite3.connect(self.tmp_path / "live.db")
        try:
            return connection.execute("SELECT id FROM businesses WHERE name = ?", (name,)).fetchone()[0]
        finally:
            connection.close()

    @property
    def yoga(self):
        return self.id_of("Harbor Yoga Studio")

    def get(self, path, **kwargs):
        response = self.client.get(path, **kwargs)
        return response.status_code, response.get_data(as_text=True)

    def run(self, business_id=None, **kwargs):
        response = self.client.post(f"/research/{business_id or self.yoga}", follow_redirects=True, **kwargs)
        return response.status_code, response.get_data(as_text=True)



def test_discovery_alone_never_researches(tmp_path):
    env = Env(tmp_path)  # Env already ran a discovery search
    env.client.post("/discover", data=FORM)
    assert env.network.requests == [] and env.model.calls == []

"""Deep Research in the web app: signed-in owners only, CSRF-protected POST, owner-scoped reports.

BACKEND INTEGRATION tests: the real Flask routes, session store and agent run together; only
Supabase Auth, Groq and the network are fakes (fictional data, no network)."""

from __future__ import annotations

import itertools
import re
import socket

import pytest

from test_auth import AUTH_ENV, FakeAuthClient
from test_deep_research import ELEMENTS, EXPANDED_ON, KEY, FakeDeepModel, network
from gambit.web.app import create_app


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class Env:
    def __init__(self, tmp_path, *, auth=True, expanded=True, extra_env=None):
        self.model = FakeDeepModel()
        self.net = network()
        holder: dict = {}

        def auth_factory(cfg):
            holder.setdefault("client", FakeAuthClient(cfg))
            return holder["client"]

        self.holder = holder
        self.app = create_app(
            db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
            fetch=lambda category, area: ELEMENTS, clock=itertools.count(0, 60).__next__,
            research_dir=str(tmp_path / "research"), deep_research_dir=str(tmp_path / "deep_research"),
            site_fetcher_factory=self.net.factory(), client_factory=lambda key: self.model,
            auth_client_factory=auth_factory, ai_db_path=str(tmp_path / "ai.db"), books_db_path=str(tmp_path / "books.db"),
            environ={**(AUTH_ENV if auth else {}), **(EXPANDED_ON if expanded else KEY), **(extra_env or {})})
        self.app.testing = True
        # With accounts on, searching needs a signed-in user (see test_security_access).
        setup = self.signed_in("setup@test.co") if auth else self.app.test_client()
        setup.post("/discover", data={"category": "cafe", "area": "san-luis-obispo"})

    def signed_in(self, email):
        client = self.app.test_client()
        client.get("/login")
        with client.session_transaction() as sess:
            csrf = sess["csrf"]
        client.post("/signup", data={"csrf": csrf, "email": email, "password": "longenough"})
        self.holder["client"].confirm(email)
        client.post("/login", data={"csrf": csrf, "email": email, "password": "longenough"})
        return client

    @staticmethod
    def csrf(client):
        with client.session_transaction() as sess:
            return sess.get("csrf")

    def business_id(self, client):
        html = client.get("/deep-research").get_data(as_text=True)
        return re.search(r'<option value="([^"]+)"[^>]*>Harbor Yoga Studio', html).group(1)

    def start(self, client, question="What evidence describes demand for evening classes?", mode="expanded", **extra):
        data = {"csrf": self.csrf(client), "business_id": self.business_id(client), "question": question, **extra}
        if mode is not None:
            data["mode"] = mode  # the existing tests exercise the expanded flow; None omits the field
        return client.post("/deep-research", data=data)


def test_without_configured_accounts_deep_research_is_unavailable(tmp_path):
    env = Env(tmp_path, auth=False)
    client = env.app.test_client()
    assert client.get("/deep-research").status_code == 404
    assert client.post("/deep-research", data={"question": "x"}).status_code == 404
    assert env.model.search_calls == [] and env.model.calls == []


def test_a_visitor_who_is_not_signed_in_is_sent_to_log_in(tmp_path):
    env = Env(tmp_path)
    client = env.app.test_client()
    response = client.get("/deep-research")
    assert response.status_code == 302 and "/login" in response.headers["Location"]
    assert client.post("/deep-research", data={"question": "x"}).status_code in (302, 403)
    assert env.model.search_calls == []


def test_a_signed_in_owner_runs_research_and_sees_the_cited_report(tmp_path):
    env = Env(tmp_path)
    client = env.signed_in("owner@test.co")
    response = env.start(client)
    assert response.status_code == 302 and "/deep-research/" in response.headers["Location"]
    page = client.get(response.headers["Location"])
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and page.headers["Cache-Control"] == "no-store"
    assert "Verified observation" in html and "Requires human review" in html
    assert "https://harbornews.test/2026/studio-expands" in html and "Not established" in html
    assert len(env.model.search_calls) == 1 and len(env.model.calls) == 1


def test_another_user_can_neither_open_nor_list_the_report(tmp_path):
    env = Env(tmp_path)
    owner = env.signed_in("owner@test.co")
    location = env.start(owner).headers["Location"]
    other = env.signed_in("other@test.co")
    assert other.get(location).status_code == 404
    assert location.rsplit("/", 1)[1] not in other.get("/deep-research").get_data(as_text=True)
    assert location.rsplit("/", 1)[1] in owner.get("/deep-research").get_data(as_text=True)


def test_posts_need_a_valid_csrf_token_and_the_same_origin(tmp_path):
    env = Env(tmp_path)
    client = env.signed_in("owner@test.co")
    business_id = env.business_id(client)
    bad = client.post("/deep-research", data={"csrf": "wrong", "business_id": business_id, "question": "What evidence exists here?"})
    assert bad.status_code == 403
    cross = client.post("/deep-research", data={"csrf": env.csrf(client), "business_id": business_id,
                                                "question": "What evidence exists here?"},
                        headers={"Sec-Fetch-Site": "cross-site"})
    assert cross.status_code == 403 and env.model.search_calls == []


def test_viewing_pages_never_starts_research(tmp_path):
    env = Env(tmp_path)
    client = env.signed_in("owner@test.co")
    client.get("/deep-research")
    location = env.start(client).headers["Location"]
    calls = (len(env.model.search_calls), len(env.model.calls))
    client.get(location)
    client.get("/deep-research")
    assert (len(env.model.search_calls), len(env.model.calls)) == calls


def test_an_invalid_question_is_explained_without_research(tmp_path):
    env = Env(tmp_path)
    client = env.signed_in("owner@test.co")
    response = env.start(client, question="hi")
    assert response.status_code == 400 and "question" in response.get_data(as_text=True).lower()
    assert env.model.search_calls == []


def test_website_research_still_works_alongside_deep_research(tmp_path):
    env = Env(tmp_path)
    client = env.signed_in("owner@test.co")
    business_id = env.business_id(client)
    response = client.get(f"/research/{business_id}")
    assert response.status_code == 200

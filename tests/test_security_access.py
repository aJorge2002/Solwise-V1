"""Pre-launch security (P0): with accounts on, workspace pages and every route that can spend API
money need a verified user; saved website research is private to the account that ran it; and a
misconfigured account setup stops the app instead of silently opening everything.

MOCKED tests: real Flask routes, templates, session store and research workflow; Supabase Auth,
Groq, OpenStreetMap and websites are fakes (fictional data). Real sockets are blocked, so nothing
here can reach a paid service."""

from __future__ import annotations

import itertools
import socket
import sqlite3
from urllib.parse import parse_qs, urlsplit

import pytest
from research_support import FakeModel, FakeNetwork, model_json
from test_auth import AUTH_ENV, FakeAuthClient
from test_research_web import ELEMENTS, SECRET

from gambit.auth.config import load_auth_config
from gambit.auth.session_db import SQLiteSessionStore
from gambit.auth.sessions import DEFAULT_IDLE_TTL_SECONDS
from gambit.finance import companies as finance_companies
from gambit.web import app as web_app
from gambit.web import onboarding
from gambit.web.app import create_app

PUBLIC_PAGES = (
    "/", "/start", "/start?role=owner", "/for/owners", "/for/analysts", "/demo/apple", "/demo/apple?step=3",
    "/demo/apple/summary", "/demo/apple/dashboard", "/about", "/owner", "/login", "/signup",
)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class Env:
    """An app with accounts on. ``searches`` counts OpenStreetMap searches; ``model`` and ``network``
    count Groq requests and website fetches."""

    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.searches = 0
        self.model = FakeModel(model_json(), search="NONE")
        self.network = FakeNetwork()
        holder: dict = {}

        def fetch(category, area):
            self.searches += 1
            return ELEMENTS

        def auth_factory(cfg):
            holder.setdefault("client", FakeAuthClient(cfg))
            return holder["client"]

        self.holder = holder
        self.app = create_app(
            db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
            fetch=fetch, clock=itertools.count(0, 60).__next__,
            research_dir=str(tmp_path / "research"), deep_research_dir=str(tmp_path / "deep_research"),
            site_fetcher_factory=self.network.factory(), client_factory=lambda key: self.model,
            auth_client_factory=auth_factory, environ={**AUTH_ENV, "GROQ_API_KEY": SECRET},
        )
        self.app.testing = True

    def signed_in(self, email):
        client = self.app.test_client()
        client.get("/login")
        with client.session_transaction() as sess:
            csrf = sess["csrf"]
        client.post("/signup", data={"csrf": csrf, "email": email, "password": "longenough"})
        self.holder["client"].confirm(email)
        client.post("/login", data={"csrf": csrf, "email": email, "password": "longenough"})
        return client

    def saved(self):
        """Save the fictional businesses as a signed-in analyst; return Harbor Yoga Studio's id."""
        self.signed_in("setup@test.co").post("/discover", data={"category": "cafe", "area": "san-luis-obispo"})
        with sqlite3.connect(self.tmp_path / "live.db") as conn:
            return conn.execute("SELECT id FROM businesses WHERE name = 'Harbor Yoga Studio'").fetchone()[0]

    def spend(self):
        return self.searches, len(self.model.calls), len(self.model.search_calls), len(self.network.requests)


def login_next(response):
    assert response.status_code == 302
    parts = urlsplit(response.headers["Location"])
    assert parts.path == "/login"
    return parse_qs(parts.query)["next"][0]


# ---------------------------------------------------------------- private pages need a verified user


@pytest.mark.parametrize("path", [
    "/workspace", "/explore", "/businesses", "/companies", "/explore?mode=demo", "/businesses?mode=demo",
])
def test_signed_out_visitors_are_sent_to_sign_in_for_workspace_pages(tmp_path, path):
    env = Env(tmp_path)
    response = env.app.test_client().get(path)
    assert login_next(response) == path


def test_signed_out_visitors_cannot_open_a_company_research_or_website_page(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    company_id = next(iter(finance_companies.COMPANIES.values())).cik
    visitor = env.app.test_client()
    for path in (f"/companies/{company_id}", f"/research/{business_id}", f"/website/{business_id}"):
        assert login_next(visitor.get(path)) == path


class _Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def _end_by_expiry(env, analyst, clock):
    clock.now += DEFAULT_IDLE_TTL_SECONDS  # 12 hours without a request


def _end_by_destroy(env, analyst, clock):
    with analyst.session_transaction() as sess:
        sid = sess["sid"]
    assert env.app.extensions["gambit"].sessions.destroy(sid) is not None  # signed out in another tab or process


def _end_by_reset(env, analyst, clock):
    env.holder["client"].tokens["reset-token-synthetic"] = "alice@test.co"  # the one-time token from the reset email
    browser = env.app.test_client()
    browser.get("/reset-password")
    with browser.session_transaction() as sess:
        csrf = sess["csrf"]
    done = browser.post("/reset-password", data={"csrf": csrf, "access_token": "reset-token-synthetic",
                                                 "password": "a new long password"})
    assert done.status_code == 302


@pytest.mark.parametrize("end", [_end_by_expiry, _end_by_destroy, _end_by_reset], ids=["expired", "destroyed", "reset"])
def test_an_ended_session_is_treated_as_signed_out(tmp_path, end):
    """Rewritten for launch-gate D2 (was test_a_failed_identity_check_is_treated_as_signed_out): Supabase is no
    longer asked on every page, so the stored session decides. Whatever ended it, the next private page is sign-in."""
    env = Env(tmp_path)
    clock = _Clock()
    env.app.extensions["gambit"].sessions = SQLiteSessionStore(str(tmp_path / "sessions.db"), clock=clock)
    analyst = env.signed_in("alice@test.co")
    assert analyst.get("/workspace").status_code == 200
    end(env, analyst, clock)
    assert login_next(analyst.get("/workspace")) == "/workspace"


def test_signed_in_workspace_pages_work_and_are_never_cached(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    analyst = env.signed_in("alice@test.co")
    for path in ("/workspace", "/explore", "/businesses", "/companies", f"/research/{business_id}", f"/website/{business_id}"):
        response = analyst.get(path)
        assert response.status_code == 200, path
        assert response.headers["Cache-Control"] == "no-store", path


# ---------------------------------------------------------------- no paid or external call without a user


def test_a_signed_out_discover_post_searches_nothing_and_saves_nothing(tmp_path):
    env = Env(tmp_path)
    visitor = env.app.test_client()
    for form in (
        {"category": "cafe", "area": "san-luis-obispo"},
        {"business_type": "cafe", "area": "san-luis-obispo"},
        {"business_type": "cafe", "location": "San Luis Obispo"},
    ):
        assert login_next(visitor.post("/discover", data=form)) == "/explore"
    assert env.spend() == (0, 0, 0, 0)
    assert not (tmp_path / "live.db").exists() or sqlite3.connect(tmp_path / "live.db").execute(
        "SELECT COUNT(*) FROM businesses").fetchone()[0] == 0


def test_a_signed_out_research_post_calls_no_model_and_fetches_no_page(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    before = env.spend()
    response = env.app.test_client().post(f"/research/{business_id}", data={"search_again": "1"})
    assert login_next(response) == f"/research/{business_id}"
    assert env.spend() == before
    assert not (tmp_path / "research").exists()


def test_a_signed_out_website_check_fetches_nothing(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    before = env.spend()
    response = env.app.test_client().post(f"/website/{business_id}", data={"url": "https://example.test/", "attest": "1"})
    assert login_next(response) == f"/website/{business_id}"
    assert env.spend() == before


def test_a_signed_in_analyst_can_still_research(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    analyst = env.signed_in("alice@test.co")
    page = analyst.post(f"/research/{business_id}", follow_redirects=True).get_data(as_text=True)
    assert "Potential consulting opportunities" in page
    assert len(env.model.calls) == 1


# ---------------------------------------------------------------- website research is private to its owner


def test_one_analysts_research_report_is_invisible_to_another(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    alice.post(f"/research/{business_id}")

    page = bob.get(f"/research/{business_id}").get_data(as_text=True)  # before Alice reads her run notice
    assert "Potential consulting opportunities" not in page and "Not researched yet" in page
    assert "Research complete." not in page
    assert "View research" not in bob.get("/businesses").get_data(as_text=True)

    mine = alice.get(f"/research/{business_id}").get_data(as_text=True)
    assert "Research complete." in mine and "Potential consulting opportunities" in mine
    assert "View research" in alice.get("/businesses").get_data(as_text=True)


def test_the_public_owner_preview_never_shows_someone_elses_research(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    env.signed_in("alice@test.co").post(f"/research/{business_id}")
    query = {"name": "Harbor Yoga Studio", "location": "San Luis Obispo", "focus": onboarding.UNSURE}
    for viewer in (env.app.test_client(), env.signed_in("bob@test.co")):
        page = viewer.get(f"/owner/preview/{business_id}", query_string=query)
        html = page.get_data(as_text=True)
        assert page.status_code == 200 and "No research has been run for this business yet." in html
        assert "Read the full research report" not in html


def test_one_analysts_latest_search_results_are_not_shown_to_another(tmp_path):
    env = Env(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    alice.post("/discover", data={"category": "cafe", "area": "san-luis-obispo"})
    assert "Harbor Yoga Studio" in alice.get("/explore").get_data(as_text=True)
    assert "Harbor Yoga Studio" not in bob.get("/explore").get_data(as_text=True)


# ---------------------------------------------------------------- public pages stay public


@pytest.mark.parametrize("path", PUBLIC_PAGES)
def test_public_pages_still_open_signed_out_with_accounts_on(tmp_path, path):
    env = Env(tmp_path)
    assert env.app.test_client().get(path).status_code == 200


def test_the_owner_flow_still_works_signed_out(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    visitor = env.app.test_client()
    query = {"name": "Harbor Yoga Studio", "location": "San Luis Obispo"}
    assert visitor.get("/owner/find", query_string=query).status_code == 200
    assert visitor.get(f"/owner/confirm/{business_id}", query_string=query).status_code == 200
    assert visitor.get(f"/owner/goals/{business_id}", query_string=query).status_code == 200


# ---------------------------------------------------------------- account configuration fails closed


@pytest.mark.parametrize("broken", [
    {"GAMBIT_AUTH_ENABLED": "1"},
    {**AUTH_ENV, "SUPABASE_URL": "http://insecure.supabase.co"},
    {**AUTH_ENV, "SUPABASE_PUBLISHABLE_KEY": ""},
    {**AUTH_ENV, "GAMBIT_FLASK_SECRET_KEY": ""},
    {**AUTH_ENV, "GAMBIT_FLASK_SECRET_KEY": "short-secret"},
])
def test_accounts_requested_but_misconfigured_refuses_to_start(tmp_path, broken):
    with pytest.raises(web_app.AuthConfigurationError) as info:
        create_app(db_path=str(tmp_path / "l.db"), demo_db_path=str(tmp_path / "d.db"), environ=broken)
    for value in broken.values():  # the message names settings, never their values
        assert len(value) < 2 or value not in str(info.value)


def test_a_weak_session_secret_is_not_accepted():
    assert load_auth_config({**AUTH_ENV, "GAMBIT_FLASK_SECRET_KEY": "x" * 31}) is None
    assert load_auth_config({**AUTH_ENV, "GAMBIT_FLASK_SECRET_KEY": "x" * 32}) is not None


def test_the_started_app_reads_account_settings_from_the_real_environment(tmp_path, monkeypatch):
    for name, value in AUTH_ENV.items():
        monkeypatch.setenv(name, value)
    app = create_app(db_path=str(tmp_path / "l.db"), demo_db_path=str(tmp_path / "d.db"))
    assert app.extensions["gambit"].auth_on is True
    assert app.test_client().get("/workspace").status_code == 302


def test_run_py_exits_with_an_error_when_accounts_are_misconfigured(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GAMBIT_AUTH_ENABLED", "1")
    for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "GAMBIT_FLASK_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(web_app.Flask, "run", lambda *a, **k: pytest.fail("the server must not start"))
    assert web_app.main(["--db", str(tmp_path / "gambit.db")]) == 2
    assert "GAMBIT_AUTH_ENABLED" in capsys.readouterr().err


def test_without_accounts_the_local_single_person_app_is_unchanged(tmp_path):
    app = create_app(db_path=str(tmp_path / "l.db"), demo_db_path=str(tmp_path / "d.db"), environ={})
    client = app.test_client()
    for path in ("/workspace", "/explore", "/businesses", "/companies"):
        assert client.get(path).status_code == 200

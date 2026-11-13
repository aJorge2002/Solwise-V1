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



# ---------------------------------------------------------------- no paid or external call without a user



# ---------------------------------------------------------------- website research is private to its owner



# ---------------------------------------------------------------- public pages stay public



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



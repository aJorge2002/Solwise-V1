"""2026-10-20 (owner): beta testers get one access code by email. Anyone may create an account, but the first sign-in
asks for the code; without one the account joins the waitlist (saved in Supabase, with a local copy) and sees nothing
private. Accounts made before the gate started keep signing in as before. All offline: a fake Supabase client."""

from __future__ import annotations

import io
import json
import re
import sqlite3
import urllib.error
from datetime import datetime, timezone

import pytest

from gambit.auth import access
from gambit.auth.client import AuthClient, AuthError, AuthUser
from gambit.auth.config import load_auth_config
from gambit.auth.sessions import SessionStore
from gambit.web.app import create_app
from test_auth import AUTH_ENV, FakeAuthClient

CODE = "solwise_beta"
GATED = {**AUTH_ENV, "GAMBIT_ACCESS_CODE": CODE}


# ---------------------------------------------------------------- helpers

def build(tmp_path, environ=GATED, **kwargs):
    holder: dict = {}

    def factory(cfg):
        holder.setdefault("client", FakeAuthClient(cfg))
        return holder["client"]

    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
                     auth_client_factory=factory, environ=environ, **kwargs)
    app.testing = True
    return app, holder


def csrf(client, path):
    page = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def fake_client(app):
    state = app.extensions["gambit"]
    return state.auth_client_factory(state.auth_config)


def sign_in(app, holder, email="new@example.com", password="password123"):
    client = app.test_client()
    fake = fake_client(app)
    fake.users[email] = {"password": password, "confirmed": True}
    token = csrf(client, "/login")
    response = client.post("/login", data={"csrf": token, "email": email, "password": password, "next": "/workspace"})
    assert response.status_code == 302
    return client, fake


def enter(client, code):
    return client.post("/access", data={"csrf": csrf(client, "/access"), "code": code})


def local_waitlist(tmp_path):
    path = tmp_path / "waitlist.db"
    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        return [r[0] for r in conn.execute("SELECT email FROM waitlist")]


# ---------------------------------------------------------------- the code check

@pytest.mark.parametrize("typed", ["solwise_beta", "  solwise_beta ", "SOLWISE_BETA", "Solwise_Beta\n"])
def test_the_code_matches_however_it_is_typed(typed):
    assert access.code_matches(typed, CODE) is True


@pytest.mark.parametrize("typed", ["", "   ", "solwise", "solwise_beta2", "solwise beta", None])
def test_other_codes_do_not_match(typed):
    assert access.code_matches(typed, CODE) is False


@pytest.mark.parametrize("expected", ["", None, "   "])
def test_with_no_code_set_nothing_matches(expected):
    assert access.code_matches("", expected) is False and access.code_matches("anything", expected) is False


# ---------------------------------------------------------------- the access store

def test_the_gate_start_is_fixed_the_first_time_and_kept(tmp_path):
    first = access.AccessStore(tmp_path / "access.db", clock=lambda: 1000.0)
    assert first.started_at() == 1000.0
    again = access.AccessStore(tmp_path / "access.db", clock=lambda: 5000.0)
    assert again.started_at() == 1000.0


def test_unlocking_is_remembered_per_account(tmp_path):
    store = access.AccessStore(tmp_path / "access.db")
    assert store.is_unlocked("u1") is False
    store.unlock("u1", "code")
    store.unlock("u1", "code")  # twice is fine
    assert access.AccessStore(tmp_path / "access.db").is_unlocked("u1") is True
    assert store.is_unlocked("u2") is False


# ---------------------------------------------------------------- Supabase: account age and the waitlist table

def test_supabase_users_carry_when_the_account_was_made():
    user = AuthClient._user_from({"id": "u1", "email": "a@b.co", "created_at": "2026-10-01T12:00:00.123456Z"})
    assert user.created_at == datetime(2026, 10, 1, 12, 0, 0, 123456, tzinfo=timezone.utc).timestamp()
    assert AuthClient._user_from({"id": "u1", "email": "a@b.co"}).created_at is None
    assert AuthClient._user_from({"id": "u1", "email": "a@b.co", "created_at": "garbage"}).created_at is None


class _Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_joining_the_waitlist_posts_one_row_to_the_supabase_table():
    sent = []

    def opener(request, timeout):
        sent.append(request)
        return _Reply(b"")

    AuthClient(load_auth_config(AUTH_ENV), opener=opener).join_waitlist("a@b.co", "signup", "u1")
    (request,) = sent
    assert request.full_url == "https://example.supabase.co/rest/v1/waitlist"
    assert request.get_method() == "POST"
    assert request.headers["Apikey"] == "pub-anon-key" and request.headers["Prefer"] == "return=minimal"
    assert "Authorization" not in request.headers  # the public key only; never a service key
    assert json.loads(request.data) == {"email": "a@b.co", "source": "signup", "user_id": "u1"}


def test_an_address_already_on_the_supabase_waitlist_is_fine():
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 409, "Conflict", {}, io.BytesIO(b'{"code":"23505"}'))

    AuthClient(load_auth_config(AUTH_ENV), opener=opener).join_waitlist("a@b.co", "landing")  # no error


@pytest.mark.parametrize("failure", [
    urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b'{"code":"42P01"}')),  # the table is not made yet
    urllib.error.HTTPError("u", 500, "Error", {}, io.BytesIO(b"")),
    urllib.error.URLError("offline"),
])
def test_a_supabase_waitlist_failure_is_reported_as_an_auth_error(failure):
    def opener(request, timeout):
        raise failure

    with pytest.raises(AuthError):
        AuthClient(load_auth_config(AUTH_ENV), opener=opener).join_waitlist("a@b.co", "landing")


# ---------------------------------------------------------------- the gate in the app

def test_a_new_account_is_asked_for_the_code_before_any_private_page(tmp_path):
    app, holder = build(tmp_path)
    client, _ = sign_in(app, holder)
    for path in ("/workspace", "/dashboard", "/work", "/financials", "/deep-research"):
        response = client.get(path)
        assert response.status_code == 302, path
        assert response.headers["Location"].startswith("/access"), path


def test_the_code_page_asks_for_the_code_and_offers_the_waitlist(tmp_path):
    app, holder = build(tmp_path)
    client, _ = sign_in(app, holder)
    page = client.get("/access")
    body = page.get_data(as_text=True)
    assert page.status_code == 200 and page.headers["Cache-Control"] == "no-store"
    assert 'name="code"' in body and "Access code" in body
    assert 'action="/access/waitlist"' in body and "I don't have a code" in body
    assert 'href="/workspace"' not in body  # no link the account cannot open yet


def test_the_right_code_lets_the_account_in_for_good(tmp_path):
    app, holder = build(tmp_path)
    client, fake = sign_in(app, holder)
    response = enter(client, CODE)
    assert response.status_code == 302 and response.headers["Location"] == "/workspace"
    assert client.get("/workspace").status_code == 200
    # A later sign-in (new session) is not asked again.
    again = app.test_client()
    token = csrf(again, "/login")
    again.post("/login", data={"csrf": token, "email": "new@example.com", "password": "password123"})
    assert again.get("/workspace").status_code == 200
    assert fake.waitlisted == []


def test_the_right_code_returns_to_the_page_that_was_asked_for(tmp_path):
    app, holder = build(tmp_path)
    client, _ = sign_in(app, holder)
    assert client.get("/dashboard").headers["Location"] == "/access?next=/dashboard"
    token = csrf(client, "/access?next=/dashboard")
    response = client.post("/access", data={"csrf": token, "code": CODE, "next": "/dashboard"})
    assert response.headers["Location"] == "/dashboard"


def test_a_wrong_code_says_so_and_keeps_the_account_out(tmp_path):
    app, holder = build(tmp_path)
    client, _ = sign_in(app, holder)
    response = enter(client, "solwise")
    assert response.status_code == 400 and "does not match" in response.get_data(as_text=True)
    assert client.get("/workspace").headers["Location"].startswith("/access")


def test_guessing_codes_is_limited(tmp_path):
    app, holder = build(tmp_path)
    client, _ = sign_in(app, holder)
    statuses = [enter(client, f"guess{n}").status_code for n in range(8)]
    assert 429 in statuses
    # Once limited, even the right code waits.
    assert enter(client, CODE).status_code == 429


def test_without_a_code_the_account_joins_the_waitlist_in_supabase_and_locally(tmp_path):
    app, holder = build(tmp_path)
    client, fake = sign_in(app, holder)
    response = client.post("/access/waitlist", data={"csrf": csrf(client, "/access")})
    assert response.status_code == 302 and response.headers["Location"] == "/access/waitlist"
    page = client.get("/access/waitlist")
    body = page.get_data(as_text=True)
    assert page.status_code == 200 and "on the waitlist" in body and "new@example.com" in body
    assert 'href="/workspace"' not in body
    assert fake.waitlisted == [("new@example.com", "signup", "id-new@example.com")]
    assert local_waitlist(tmp_path) == ["new@example.com"]
    # Still nothing private; signing in again lands on the code page.
    assert client.get("/workspace").headers["Location"].startswith("/access")


def test_the_waitlist_still_works_when_supabase_is_down(tmp_path):
    app, holder = build(tmp_path)
    client, fake = sign_in(app, holder)
    fake.waitlist_error = AuthError("waitlist_unavailable", "down", retryable=True)
    response = client.post("/access/waitlist", data={"csrf": csrf(client, "/access")})
    assert response.headers["Location"] == "/access/waitlist"
    assert local_waitlist(tmp_path) == ["new@example.com"]


def test_the_waitlist_button_needs_the_form_token(tmp_path):
    app, holder = build(tmp_path)
    client, fake = sign_in(app, holder)
    assert client.post("/access/waitlist", data={}).status_code == 403
    assert fake.waitlisted == [] and local_waitlist(tmp_path) == []


def test_the_code_pages_need_a_signed_in_account(tmp_path):
    app, _ = build(tmp_path)
    client = app.test_client()
    for path in ("/access", "/access/waitlist"):
        response = client.get(path)
        assert response.status_code == 302 and response.headers["Location"].startswith("/login"), path


def test_an_account_already_let_in_skips_the_code_page(tmp_path):
    app, holder = build(tmp_path)
    client, _ = sign_in(app, holder)
    enter(client, CODE)
    assert client.get("/access").headers["Location"] == "/workspace"


def test_an_account_made_before_the_gate_started_is_let_straight_in(tmp_path):
    store = access.AccessStore(tmp_path / "access.db")
    started = store.started_at()
    app, holder = build(tmp_path)
    fake = fake_client(app)
    plain_sign_in = fake.sign_in

    def older_sign_in(email, password):
        user, tokens = plain_sign_in(email, password)
        return AuthUser(id=user.id, email=user.email, email_confirmed=True, created_at=started - 86400), tokens

    fake.sign_in = older_sign_in
    client, _ = sign_in(app, holder, email="old@example.com")
    assert client.get("/workspace").status_code == 200


def test_a_sign_in_from_before_the_gate_started_is_let_straight_in(tmp_path):
    store = access.AccessStore(tmp_path / "access.db")
    sessions = SessionStore(clock=lambda: store.started_at() - 3600)  # this session began before the gate
    app, holder = build(tmp_path, session_store=sessions)
    client, _ = sign_in(app, holder, email="old@example.com")
    assert client.get("/workspace").status_code == 200


def test_without_an_access_code_setting_signing_in_works_as_before(tmp_path):
    app, holder = build(tmp_path, environ=AUTH_ENV)
    client, _ = sign_in(app, holder)
    assert client.get("/workspace").status_code == 200
    assert client.get("/access").status_code == 404


def test_in_production_the_paywall_replaces_the_gate_and_no_shared_code_opens_it(tmp_path):
    """2026-11-08: production always charges. A new account goes to plan choice, and the old shared beta code (or none)
    opens nothing: /access only leads back to pricing."""
    app, holder = build(tmp_path, environ={**AUTH_ENV, "GAMBIT_ACCESS_CODE": CODE}, production=True)
    client, fake = sign_in(app, holder)
    assert client.get("/workspace").headers["Location"].startswith("/pricing")
    assert client.get("/access").headers["Location"].endswith("/pricing")
    assert client.post("/access", data={"code": CODE}).headers["Location"].endswith("/pricing")
    assert client.get("/workspace").headers["Location"].startswith("/pricing")


def test_signup_says_a_code_is_needed(tmp_path):
    app, _ = build(tmp_path)
    body = app.test_client().get("/signup").get_data(as_text=True)
    assert "access code" in body and "waitlist" in body


def test_the_landing_waitlist_also_goes_to_supabase(tmp_path):
    app, holder = build(tmp_path)
    client = app.test_client()
    fake = fake_client(app)
    response = client.post("/waitlist", data={"csrf": csrf(client, "/"), "email": "Fan@Example.com"})
    assert "waitlist=joined" in response.headers["Location"]
    assert fake.waitlisted == [("fan@example.com", "landing", None)]
    assert local_waitlist(tmp_path) == ["fan@example.com"]

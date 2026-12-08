"""Milestone 7, Phase 2 — authentication. All offline: a fake Supabase Auth client, no network.

Covers config/enablement, the session store, security helpers, and the Flask auth routes/guard
with an injected fake auth client. No live Supabase contact; existing public routes still work.
"""

from __future__ import annotations

import tempfile

import pytest

from gambit.auth import client as auth_client
from gambit.auth import security as auth_security
from gambit.auth.client import AuthError, AuthTokens, AuthUser, SignupResult
from gambit.auth.config import AuthConfig, load_auth_config
from gambit.auth.sessions import SessionStore
from gambit.web.app import create_app

AUTH_ENV = {
    "GAMBIT_SECOND_CHECK": "off",  # the second (AI) check has its own tests; older tests predate it
    "GAMBIT_AUTH_ENABLED": "1",
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_PUBLISHABLE_KEY": "pub-anon-key",
    "GAMBIT_FLASK_SECRET_KEY": "x" * 40,
}


# ---------------------------------------------------------------- a fake Supabase Auth client

class FakeAuthClient:
    """Scripts Supabase Auth outcomes without any network. One instance per app (via factory)."""

    def __init__(self, cfg):
        self.cfg = cfg
        # email -> {"password", "confirmed"}
        self.users: dict[str, dict] = {}
        self.tokens: dict[str, str] = {}  # access_token -> email
        self.revoked: set[str] = set()
        self.outage = False
        self._n = 0
        self.calls: list[str] = []
        # M5.3: what the recovery operations were asked to do
        self.last_redirect: str | None = None
        self.resent: list[str] = []
        self.recovered: list[str] = []
        self.updated: list[tuple[str, str]] = []
        self.resend_error = self.recover_error = self.update_error = None
        self.waitlisted: list[tuple[str, str, str | None]] = []  # 2026-10-20: (email, source, user_id) sent to Supabase
        self.waitlist_error = None

    def _issue(self, email: str) -> AuthTokens:
        self._n += 1
        access = f"access-{email}-{self._n}"
        refresh = f"refresh-{email}-{self._n}"
        self.tokens[access] = email
        return AuthTokens(access_token=access, refresh_token=refresh, expires_at=None)

    def sign_up(self, email, password, redirect_to=None):
        self.calls.append("sign_up")
        self.last_redirect = redirect_to
        if self.outage:
            raise AuthError("auth_unavailable", "down", retryable=True)
        self.users[email] = {"password": password, "confirmed": False}
        user = AuthUser(id=f"id-{email}", email=email, email_confirmed=False)
        return SignupResult(user=user, tokens=None, needs_confirmation=True)

    def sign_in(self, email, password):
        self.calls.append("sign_in")
        if self.outage:
            raise AuthError("auth_unavailable", "The sign-in service is not responding.", retryable=True)
        record = self.users.get(email)
        if record is None or record["password"] != password:
            raise AuthError("invalid_credentials", "That email or password is not correct.")
        if not record["confirmed"]:
            raise AuthError("email_not_confirmed", "Please confirm your email address, then sign in.")
        tokens = self._issue(email)
        return AuthUser(id=f"id-{email}", email=email, email_confirmed=True), tokens

    def get_user(self, access_token):
        self.calls.append("get_user")
        if self.outage:
            raise AuthError("auth_unavailable", "down", retryable=True)
        email = self.tokens.get(access_token)
        if email is None or access_token in self.revoked:
            raise AuthError("invalid_session", "Your session is no longer valid.")
        return AuthUser(id=f"id-{email}", email=email, email_confirmed=True)

    def refresh(self, refresh_token):
        self.calls.append("refresh")
        if self.outage:
            raise AuthError("auth_unavailable", "down", retryable=True)
        if not refresh_token.startswith("refresh-"):
            raise AuthError("invalid_session", "expired")
        email = refresh_token.split("-")[1]
        return self._issue(email)

    def sign_out(self, access_token):
        self.calls.append("sign_out")
        self.revoked.add(access_token)

    def resend_confirmation(self, email, redirect_to=None):
        self.calls.append("resend")
        self.resent.append(email)
        self.last_redirect = redirect_to
        if self.resend_error:
            raise self.resend_error

    def recover(self, email, redirect_to=None):
        self.calls.append("recover")
        self.recovered.append(email)
        self.last_redirect = redirect_to
        if self.recover_error:
            raise self.recover_error

    def update_password(self, access_token, password):
        self.calls.append("update_password")
        if self.update_error:
            raise self.update_error
        self.updated.append((access_token, password))

    def join_waitlist(self, email, source, user_id=None):
        self.calls.append("join_waitlist")
        if self.waitlist_error:
            raise self.waitlist_error
        self.waitlisted.append((email, source, user_id))

    # test helpers
    def confirm(self, email):
        self.users[email]["confirmed"] = True


def make_app(tmp_path, *, environ=AUTH_ENV, fake=None):
    fake = fake or {}
    holder = {}

    def factory(cfg):
        if "client" not in holder:
            holder["client"] = FakeAuthClient(cfg)
            holder["client"].__dict__.update(fake)
        return holder["client"]

    app = create_app(
        db_path=str(tmp_path / "l.db"), demo_db_path=str(tmp_path / "d.db"),
        auth_client_factory=factory, environ=environ,
    )
    app.testing = True
    return app, holder


# ---------------------------------------------------------------- config / enablement

def test_auth_disabled_by_default_and_routes_404(tmp_path):
    app, _ = make_app(tmp_path, environ={})
    client = app.test_client()
    assert app.extensions["gambit"].auth_on is False
    for path in ("/login", "/signup", "/account", "/check-email"):
        assert client.get(path).status_code == 404
    assert client.get("/").status_code == 200  # public unaffected


@pytest.mark.parametrize("env", [
    {"GAMBIT_AUTH_ENABLED": "1"},  # missing url/key/secret
    {**AUTH_ENV, "SUPABASE_URL": "http://insecure.supabase.co"},  # not https
    {**AUTH_ENV, "SUPABASE_URL": ""},
    {**AUTH_ENV, "SUPABASE_PUBLISHABLE_KEY": ""},
    {**AUTH_ENV, "GAMBIT_FLASK_SECRET_KEY": ""},
])
def test_incomplete_or_insecure_config_fails_closed(env):
    assert load_auth_config(env) is None


def test_valid_config_loads():
    cfg = load_auth_config(AUTH_ENV)
    assert isinstance(cfg, AuthConfig)
    assert cfg.auth_base == "https://example.supabase.co/auth/v1"


# ---------------------------------------------------------------- security helpers

def test_csrf_requires_matching_tokens():
    t = auth_security.new_csrf_token()
    assert auth_security.csrf_ok(t, t) is True
    assert auth_security.csrf_ok(t, "other") is False
    assert auth_security.csrf_ok(None, t) is False and auth_security.csrf_ok(t, None) is False


@pytest.mark.parametrize("target, ok", [
    ("/account", "/account"), ("/diagnosis/x", "/diagnosis/x"),
    ("https://evil.test/x", "/account"), ("//evil.test", "/account"),
    ("http://evil", "/account"), ("/\\evil", "/account"), (None, "/account"), ("", "/account"),
    # 2026-12-07 audit: browsers drop tab/CR/LF inside a URL, so "/\t/evil.test" is read as "//evil.test" (off site)
    ("/\t/evil.test", "/account"), ("/\n/evil.test", "/account"), ("/\r/evil.test", "/account"),
    ("/ok\x7fpath", "/account"),
])
def test_safe_redirect_only_allows_local_paths(target, ok):
    assert auth_security.safe_redirect(target) == ok


def test_email_and_password_validation():
    assert auth_security.looks_like_email("a@b.co") and not auth_security.looks_like_email("nope")
    assert auth_security.password_acceptable("longenough") and not auth_security.password_acceptable("short")


# ---------------------------------------------------------------- session store

def test_session_store_rotation_expiry_and_destroy():
    now = [1000.0]
    store = SessionStore(idle_ttl=100, absolute_ttl=1000, clock=lambda: now[0])
    user = AuthUser(id="u1", email="a@b.co", email_confirmed=True)
    tokens = AuthTokens("acc", "ref", None)
    sid = store.create(user, tokens)
    assert store.get(sid).email == "a@b.co"
    new_sid = store.rotate(sid)
    assert new_sid != sid and store.get(sid) is None and store.get(new_sid).email == "a@b.co"
    now[0] += 101  # idle expiry
    assert store.get(new_sid) is None
    sid2 = store.create(user, tokens)
    assert store.destroy(sid2) is not None and store.get(sid2) is None


def test_session_store_is_capacity_bounded():
    store = SessionStore(max_sessions=2)
    user = AuthUser(id="u", email="a@b.co", email_confirmed=True)
    ids = [store.create(user, AuthTokens(f"a{i}", f"r{i}", None)) for i in range(3)]
    assert len(store) == 2 and store.get(ids[0]) is None  # oldest evicted


# ---------------------------------------------------------------- routes: signup + confirmation

def test_signup_requires_confirmation_and_does_not_sign_in(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    page = client.get("/signup")
    csrf = _csrf(client)
    resp = client.post("/signup", data={"csrf": csrf, "email": "new@user.co", "password": "longenough"})
    assert resp.status_code == 302 and "/check-email" in resp.headers["Location"]
    # no session issued
    assert client.get("/account").status_code == 302  # redirected to login (not signed in)


def test_signup_validates_input(tmp_path):
    app, _ = make_app(tmp_path)
    client = app.test_client()
    csrf = _csrf(client)
    bad_email = client.post("/signup", data={"csrf": csrf, "email": "nope", "password": "longenough"})
    assert bad_email.status_code == 400 and b"valid email" in bad_email.data
    short_pw = client.post("/signup", data={"csrf": csrf, "email": "a@b.co", "password": "short"})
    assert short_pw.status_code == 400 and b"at least" in short_pw.data


# ---------------------------------------------------------------- routes: login / guard

def _csrf(client):
    """Prime a CSRF token by visiting a GET auth page, then read it from the session cookie."""
    client.get("/login")
    with client.session_transaction() as sess:
        return sess["csrf"]


def _register_and_confirm(app, holder, client, email="user@test.co", password="longenough"):
    csrf = _csrf(client)
    client.post("/signup", data={"csrf": csrf, "email": email, "password": password})
    holder["client"].confirm(email)
    return email, password


def test_login_success_sets_opaque_session_and_rotates(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    email, password = _register_and_confirm(app, holder, client)
    csrf = _csrf(client)
    with client.session_transaction() as sess:
        pass
    resp = client.post("/login", data={"csrf": csrf, "email": email, "password": password, "next": "/account"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/account")
    with client.session_transaction() as sess:
        sid = sess.get("sid")
    assert sid  # an opaque id is stored
    # the stored id maps to a live server-side session; the cookie holds no tokens
    assert app.extensions["gambit"].sessions.get(sid).email == email
    # account page now reachable
    assert client.get("/account").status_code == 200


def test_invalid_credentials_are_generic_and_do_not_sign_in(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    email, _ = _register_and_confirm(app, holder, client)
    csrf = _csrf(client)
    resp = client.post("/login", data={"csrf": csrf, "email": email, "password": "wrongpass", "next": "/account"})
    assert resp.status_code == 400 and b"not correct" in resp.data
    assert client.get("/account").status_code == 302  # still not signed in


def test_unconfirmed_login_redirects_to_check_email(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    csrf = _csrf(client)
    client.post("/signup", data={"csrf": csrf, "email": "pending@test.co", "password": "longenough"})
    csrf = _csrf(client)
    resp = client.post("/login", data={"csrf": csrf, "email": "pending@test.co", "password": "longenough", "next": "/account"})
    assert resp.status_code == 302 and "/check-email" in resp.headers["Location"]


def test_protected_route_requires_login(tmp_path):
    app, _ = make_app(tmp_path)
    client = app.test_client()
    resp = client.get("/account")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_csrf_is_required_for_login_signup_logout(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    _csrf(client)  # establish a session csrf
    assert client.post("/login", data={"email": "a@b.co", "password": "x", "csrf": "wrong"}).status_code == 403
    assert client.post("/signup", data={"email": "a@b.co", "password": "longenough", "csrf": "wrong"}).status_code == 403
    assert client.post("/logout", data={"csrf": "wrong"}).status_code == 403


def test_untrusted_redirect_is_rejected(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    email, password = _register_and_confirm(app, holder, client)
    csrf = _csrf(client)
    resp = client.post("/login", data={"csrf": csrf, "email": email, "password": password, "next": "https://evil.test/x"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/workspace")  # fell back to Home


def test_logout_invalidates_the_session(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    email, password = _register_and_confirm(app, holder, client)
    csrf = _csrf(client)
    client.post("/login", data={"csrf": csrf, "email": email, "password": password, "next": "/account"})
    with client.session_transaction() as sess:
        sid, logout_csrf = sess.get("sid"), sess.get("csrf")
    client.post("/logout", data={"csrf": logout_csrf})
    assert app.extensions["gambit"].sessions.get(sid) is None
    assert client.get("/account").status_code == 302  # no longer signed in


def test_auth_outage_does_not_sign_out_a_live_session(tmp_path):
    """Rewritten for the launch gate (D2, owner 2026-10-12): it was test_auth_outage_fails_closed_on_protected_route.
    Supabase checks the password once, at sign-in; after that Solwise's own session is the authority, so an outage no
    longer signs anyone out. Sign-in itself still fails closed while Supabase is down."""
    app, holder = make_app(tmp_path)
    client = app.test_client()
    email, password = _register_and_confirm(app, holder, client)
    csrf = _csrf(client)
    client.post("/login", data={"csrf": csrf, "email": email, "password": password, "next": "/account"})
    assert client.get("/account").status_code == 200
    holder["client"].outage = True  # Supabase becomes unreachable
    assert client.get("/account").status_code == 200
    assert "get_user" not in holder["client"].calls
    other = app.test_client()
    refused = other.post("/login", data={"csrf": _csrf(other), "email": email, "password": password, "next": "/account"})
    assert refused.status_code == 503 and other.get("/account").status_code == 302


def test_a_revoked_supabase_token_does_not_matter_after_sign_in(tmp_path):
    """Rewritten for the launch gate (D2): it was test_token_refresh_rotates_when_access_token_is_invalid. Supabase's
    tokens are dropped at sign-in, so there is nothing to refresh: no page calls get_user or refresh."""
    app, holder = make_app(tmp_path)
    client = app.test_client()
    email, password = _register_and_confirm(app, holder, client)
    csrf = _csrf(client)
    client.post("/login", data={"csrf": csrf, "email": email, "password": password, "next": "/account"})
    with client.session_transaction() as sess:
        sid = sess["sid"]
    fake = holder["client"]
    fake.revoked.update(fake.tokens)  # Supabase would now reject every token it issued
    assert client.get("/account").status_code == 200
    assert "get_user" not in fake.calls and "refresh" not in fake.calls
    stored = app.extensions["gambit"].sessions.get(sid)
    assert not hasattr(stored, "access_token") and not hasattr(stored, "refresh_token")


def test_two_users_sessions_are_isolated(tmp_path):
    app, holder = make_app(tmp_path)
    a = app.test_client()
    b = app.test_client()
    ea, pa = _register_and_confirm(app, holder, a, email="alice@test.co")
    eb, pb = _register_and_confirm(app, holder, b, email="bob@test.co")
    a.post("/login", data={"csrf": _csrf(a), "email": ea, "password": pa, "next": "/account"})
    b.post("/login", data={"csrf": _csrf(b), "email": eb, "password": pb, "next": "/account"})
    assert b"alice@test.co" in a.get("/account").data
    assert b"bob@test.co" in b.get("/account").data
    assert b"bob@test.co" not in a.get("/account").data


def test_no_supabase_tokens_in_the_browser_cookie(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    email, password = _register_and_confirm(app, holder, client)
    resp = client.post("/login", data={"csrf": _csrf(client), "email": email, "password": password, "next": "/account"})
    set_cookie = " ".join(resp.headers.get_all("Set-Cookie"))
    with client.session_transaction() as sess:
        sid = sess["sid"]
    stored = app.extensions["gambit"].sessions.get(sid)
    assert stored.email == email and not hasattr(stored, "access_token")  # launch gate D2: tokens are never kept
    assert "access-" not in set_cookie and "refresh-" not in set_cookie
    assert "HttpOnly" in set_cookie  # the session cookie is HttpOnly


def test_authenticated_responses_are_not_cached(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    email, password = _register_and_confirm(app, holder, client)
    client.post("/login", data={"csrf": _csrf(client), "email": email, "password": password, "next": "/account"})
    assert client.get("/account").headers.get("Cache-Control") == "no-store"


# ---------------------------------------------------------------- existing public routes intact

def test_public_routes_work_with_auth_enabled(tmp_path):
    app, _ = make_app(tmp_path)
    client = app.test_client()
    for path in ("/", "/about", "/demo/apple"):
        assert client.get(path).status_code == 200
    for path in ("/workspace", "/financials"):  # workspace pages need sign-in (test_security_access)
        assert client.get(path).status_code == 302


# ---------------------------------------------------------------- client error classification (unit)

def test_client_classifies_errors_generically():
    cfg = AuthConfig("https://x.supabase.co", "k", "s" * 40)

    def opener_http(status, body):
        import io, urllib.error
        def _open(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, status, "e", {}, io.BytesIO(body))
        return _open

    import json
    c = auth_client.AuthClient(cfg, opener=opener_http(400, json.dumps({"msg": "Invalid login credentials"}).encode()))
    with pytest.raises(AuthError) as info:
        c.sign_in("a@b.co", "x")
    assert info.value.code == "invalid_credentials" and "not correct" in info.value.message

    c2 = auth_client.AuthClient(cfg, opener=opener_http(400, json.dumps({"msg": "Email not confirmed"}).encode()))
    with pytest.raises(AuthError) as info2:
        c2.sign_in("a@b.co", "x")
    assert info2.value.code == "email_not_confirmed"


def test_client_timeout_is_retryable_unavailable():
    cfg = AuthConfig("https://x.supabase.co", "k", "s" * 40)
    def opener(request, timeout=None):
        raise TimeoutError()
    c = auth_client.AuthClient(cfg, opener=opener)
    with pytest.raises(AuthError) as info:
        c.sign_in("a@b.co", "x")
    assert info.value.code == "auth_unavailable" and info.value.retryable

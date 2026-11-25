"""M5.3: getting into an account when email or memory fails. Resend the confirmation email, links that come back to
the address the owner used (a tunnel included), a plain page for confirmed and expired links, and a password reset.

No answer reveals whether an email has an account. Tokens from Supabase arrive in the link's #fragment, which never
reaches the server's logs; the reset token is used once to set the new password and never stored."""

from __future__ import annotations

import re

import pytest
from test_auth import AUTH_ENV, FakeAuthClient

from gambit.auth.client import AuthClient, AuthError
from gambit.auth.config import load_auth_config
from gambit.web.app import create_app


def build(tmp_path, *, environ=None):
    fake = FakeAuthClient(None)

    def factory(cfg):
        fake.cfg = cfg
        return fake

    app = create_app(db_path=str(tmp_path / "l.db"), demo_db_path=str(tmp_path / "d.db"),
                     auth_client_factory=factory, environ=environ or AUTH_ENV)
    app.testing = True
    return app, fake


def csrf_of(client, path="/login"):
    client.get(path)
    with client.session_transaction() as sess:
        return sess["csrf"]


# ---------------------------------------------------------------- the real client sends the right requests


class Recorder:
    def __init__(self, reply=b"{}"):
        self.requests, self.reply = [], reply

    def __call__(self, request, timeout):
        self.requests.append(request)
        reply = self.reply

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n):
                return reply

        return Response()


def real_client(recorder):
    return AuthClient(load_auth_config(AUTH_ENV), opener=recorder)


def same_page(html: str) -> str:
    """A page with the parts that differ on every response by design (CSRF token, script nonce) taken out."""
    return re.sub(r'nonce="[^"]*"', "", re.sub(r'name="csrf" value="[^"]*"', "", html))


def test_sign_up_asks_supabase_to_send_the_owner_back_to_this_address():
    rec = Recorder(b'{"id": "u1", "email": "a@test.co"}')
    real_client(rec).sign_up("a@test.co", "longenough", redirect_to="https://x.trycloudflare.com/auth/confirmed")
    assert rec.requests[0].full_url.endswith("/auth/v1/signup?redirect_to=https%3A%2F%2Fx.trycloudflare.com%2Fauth%2Fconfirmed")


def test_resend_recover_and_update_password_requests():
    rec = Recorder()
    client = real_client(rec)
    client.resend_confirmation("a@test.co", redirect_to="http://127.0.0.1:5000/auth/confirmed")
    client.recover("a@test.co", redirect_to="http://127.0.0.1:5000/reset-password")
    client.update_password("tok-123", "a new long password")
    resend, recover, update = rec.requests
    assert "/auth/v1/resend?redirect_to=" in resend.full_url and b'"type": "signup"' in resend.data
    assert "/auth/v1/recover?redirect_to=" in recover.full_url and b'"email": "a@test.co"' in recover.data
    assert update.get_method() == "PUT" and update.full_url.endswith("/auth/v1/user")
    assert update.headers["Authorization"] == "Bearer tok-123" and b"a new long password" in update.data


# ---------------------------------------------------------------- confirmation links come back to the right place


def test_sign_up_sends_the_confirmation_back_to_the_address_in_use(tmp_path):
    app, fake = build(tmp_path)
    client = app.test_client()
    client.post("/signup", data={"csrf": csrf_of(client, "/signup"), "email": "a@test.co", "password": "longenough"})
    assert fake.last_redirect == "http://localhost/auth/confirmed"


def test_behind_a_tunnel_the_link_comes_back_to_the_tunnel(tmp_path):
    app, fake = build(tmp_path, environ={**AUTH_ENV, "GAMBIT_TRUST_PROXY": "1"})
    client = app.test_client()
    tunnel = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "x.trycloudflare.com", "Origin": "https://x.trycloudflare.com"}
    client.get("/signup", headers=tunnel)
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    client.post("/signup", data={"csrf": csrf, "email": "a@test.co", "password": "longenough"}, headers=tunnel)
    assert fake.last_redirect == "https://x.trycloudflare.com/auth/confirmed"


def test_the_confirmed_page_explains_both_outcomes_without_reading_the_token(tmp_path):
    app, _ = build(tmp_path)
    page = app.test_client().get("/auth/confirmed")
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and page.headers["Cache-Control"] == "no-store"
    assert "Your email is confirmed" in html and "That link has expired or was already used" in html
    assert 'href="/login"' in html and 'action="/check-email/resend"' in html


# ---------------------------------------------------------------- resend


def test_the_check_email_page_offers_a_resend(tmp_path):
    app, _ = build(tmp_path)
    html = app.test_client().get("/check-email?email=a@test.co").get_data(as_text=True)
    assert 'action="/check-email/resend"' in html and 'value="a@test.co"' in html and "Send the link again" in html


def test_resend_sends_a_new_link_and_never_says_whether_the_account_exists(tmp_path):
    app, fake = build(tmp_path)
    client = app.test_client()
    known = client.post("/check-email/resend", data={"csrf": csrf_of(client), "email": "a@test.co"})
    fake.resend_error = AuthError("invalid_input", "no such user")
    unknown = client.post("/check-email/resend", data={"csrf": csrf_of(client), "email": "b@test.co"})
    assert known.status_code == unknown.status_code == 302
    known_page = client.get(known.headers["Location"]).get_data(as_text=True).replace("a@test.co", "EMAIL")
    unknown_page = client.get(unknown.headers["Location"]).get_data(as_text=True).replace("b@test.co", "EMAIL")
    assert same_page(known_page) == same_page(unknown_page)
    assert fake.resent == ["a@test.co", "b@test.co"] and fake.last_redirect.endswith("/auth/confirmed")


def test_resend_is_throttled_and_needs_csrf_and_the_same_site(tmp_path):
    app, fake = build(tmp_path)
    client = app.test_client()
    assert client.post("/check-email/resend", data={"csrf": "x", "email": "a@test.co"}).status_code == 403
    assert client.post("/check-email/resend", data={"csrf": csrf_of(client), "email": "a@test.co"},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    for _ in range(10):
        client.post("/check-email/resend", data={"csrf": csrf_of(client), "email": "a@test.co"})
    assert len(fake.resent) <= 5  # the same throttle as sign-in: a few tries, then wait


def test_an_unconfirmed_sign_in_lands_on_the_page_with_the_resend_button(tmp_path):
    app, fake = build(tmp_path)
    client = app.test_client()
    client.post("/signup", data={"csrf": csrf_of(client, "/signup"), "email": "a@test.co", "password": "longenough"})
    response = client.post("/login", data={"csrf": csrf_of(client), "email": "a@test.co", "password": "longenough"})
    assert "/check-email" in response.headers["Location"]
    assert "Send the link again" in client.get(response.headers["Location"]).get_data(as_text=True)


# ---------------------------------------------------------------- forgot password


def test_the_login_page_links_to_forgot_password(tmp_path):
    app, _ = build(tmp_path)
    assert 'href="/forgot-password"' in app.test_client().get("/login").get_data(as_text=True)


def test_forgot_password_always_gives_the_same_answer(tmp_path):
    app, fake = build(tmp_path)
    client = app.test_client()
    first = client.post("/forgot-password", data={"csrf": csrf_of(client, "/forgot-password"), "email": "a@test.co"})
    fake.recover_error = AuthError("invalid_input", "no such user")
    second = client.post("/forgot-password", data={"csrf": csrf_of(client, "/forgot-password"), "email": "nobody@test.co"})
    assert first.status_code == second.status_code == 200
    assert "If that email has an account, we've sent a link to reset the password." in first.get_data(as_text=True)
    assert same_page(first.get_data(as_text=True)) == same_page(second.get_data(as_text=True))
    assert fake.recovered == ["a@test.co", "nobody@test.co"] and fake.last_redirect.endswith("/reset-password")


def test_reset_password_sets_the_new_password_with_the_links_token(tmp_path):
    app, fake = build(tmp_path)
    client = app.test_client()
    page = client.get("/reset-password").get_data(as_text=True)
    assert 'name="access_token"' in page and 'name="password"' in page
    done = client.post("/reset-password", data={"csrf": csrf_of(client, "/reset-password"), "access_token": "tok-1",
                                                "password": "a new long password"})
    assert done.status_code == 302 and "/login" in done.headers["Location"]
    assert fake.updated == [("tok-1", "a new long password")]
    with client.session_transaction() as sess:
        assert "tok-1" not in str(dict(sess))  # used once, never kept


@pytest.mark.parametrize("token, password, words", [
    ("", "a new long password", "That reset link is not valid"),
    ("tok-1", "short", "at least 8 characters"),
])
def test_reset_password_refuses_a_missing_token_or_a_short_password(tmp_path, token, password, words):
    app, fake = build(tmp_path)
    client = app.test_client()
    refused = client.post("/reset-password", data={"csrf": csrf_of(client, "/reset-password"), "access_token": token, "password": password})
    assert refused.status_code == 400 and words in refused.get_data(as_text=True) and fake.updated == []


def test_an_expired_reset_link_says_so(tmp_path):
    app, fake = build(tmp_path)
    client = app.test_client()
    fake.update_error = AuthError("invalid_session", "expired")
    refused = client.post("/reset-password", data={"csrf": csrf_of(client, "/reset-password"), "access_token": "tok-1",
                                                   "password": "a new long password"})
    assert refused.status_code == 400 and "expired" in refused.get_data(as_text=True)


def test_with_confirmation_off_a_new_account_goes_straight_to_sign_in(tmp_path):
    """Supabase's "Confirm email" switched off: the account is ready at once, so no "check your email" page."""
    from gambit.auth.client import AuthUser, SignupResult

    app, fake = build(tmp_path)
    fake.sign_up = lambda email, password, redirect_to=None: SignupResult(
        user=AuthUser(id=f"id-{email}", email=email, email_confirmed=True), tokens=None, needs_confirmation=False)
    client = app.test_client()
    done = client.post("/signup", data={"csrf": csrf_of(client, "/signup"), "email": "a@test.co", "password": "longenough"})
    assert done.status_code == 302 and "/login" in done.headers["Location"] and "check-email" not in done.headers["Location"]
    assert "Your account is ready. Sign in." in client.get(done.headers["Location"]).get_data(as_text=True)


"""Launch gate R1: a restart does not sign owners out (D1, D2).

"A restart" is a second ``create_app`` over the same files and the same secret key, given the first app's cookie.
After a Supabase-checked sign-in, Solwise's own session is the authority: no page asks Supabase again, so an outage
does not sign anyone out. Sign-out, a password reset or the limits end a session. Fake Supabase, synthetic accounts,
temporary files; no network."""

from __future__ import annotations

import io
import os
import sqlite3
import time
from email.utils import parsedate_to_datetime
from pathlib import Path

import pytest
from test_auth import AUTH_ENV, FakeAuthClient

from gambit.auth.session_db import SQLiteSessionStore
from gambit.auth.sessions import DEFAULT_ABSOLUTE_TTL_SECONDS, SessionStore
from gambit.web.app import create_app

PASSWORD = "longenough"


def build(tmp_path: Path, *, environ=None, session_store=None):
    """One Solwise process over ``tmp_path``. Each has its own fake Supabase, which knows nothing of earlier tokens."""
    fake = FakeAuthClient(None)

    def factory(cfg):
        fake.cfg = cfg
        return fake

    app = create_app(
        db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
        books_db_path=str(tmp_path / "books.db"), ai_db_path=str(tmp_path / "ai.db"),
        sales_db_path=str(tmp_path / "sales.db"), auth_client_factory=factory,
        environ=AUTH_ENV if environ is None else environ, session_store=session_store,
    )
    app.testing = True
    return app, fake


def csrf_of(client, path="/login"):
    client.get(path)
    with client.session_transaction() as sess:
        return sess["csrf"]


def sign_in(app, fake, email="alice@test.co"):
    fake.users[email] = {"password": PASSWORD, "confirmed": True}
    client = app.test_client()
    response = client.post("/login", data={"csrf": csrf_of(client), "email": email, "password": PASSWORD})
    assert response.status_code == 302, response.get_data(as_text=True)[:300]
    return client


def carry(client, app):
    """A browser that kept ``client``'s cookie, now talking to ``app``."""
    again = app.test_client()
    again.set_cookie("gambit_session", client.get_cookie("gambit_session").value)
    return again


def signed_in(client) -> bool:
    response = client.get("/workspace")
    if response.status_code == 302:
        assert "/login" in response.headers["Location"]
        return False
    assert response.status_code == 200
    return True


def logout(client):
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    return client.post("/logout", data={"csrf": csrf})


# ---------------------------------------------------------------- restart


def test_with_accounts_on_the_app_keeps_sessions_in_the_sessions_file(tmp_path):
    app, _ = build(tmp_path)
    store = app.extensions["gambit"].sessions
    assert isinstance(store, SQLiteSessionStore)
    assert store.path == Path(os.environ["GAMBIT_SESSIONS_DB_PATH"]).resolve()


def test_with_accounts_off_no_sessions_file_is_made(tmp_path):
    app, _ = build(tmp_path, environ={})
    assert isinstance(app.extensions["gambit"].sessions, SessionStore)
    app.test_client().get("/")
    assert not Path(os.environ["GAMBIT_SESSIONS_DB_PATH"]).exists()


def test_a_signed_in_owner_is_still_signed_in_after_a_restart(tmp_path):
    app1, fake1 = build(tmp_path)
    alice = sign_in(app1, fake1)
    app2, fake2 = build(tmp_path)
    assert signed_in(carry(alice, app2))
    assert fake2.calls == []  # the restarted process never asked Supabase


def test_signing_out_ends_the_session_for_the_next_process_too(tmp_path):
    app1, fake1 = build(tmp_path)
    alice = sign_in(app1, fake1)
    kept = alice.get_cookie("gambit_session").value
    assert logout(alice).status_code == 302
    app2, _ = build(tmp_path)
    old = app2.test_client()
    old.set_cookie("gambit_session", kept)
    assert not signed_in(old)


def test_a_password_reset_ends_every_session_of_that_account(tmp_path):
    app1, fake = build(tmp_path)
    alice = sign_in(app1, fake)
    alice_phone = sign_in(app1, fake)
    bob = sign_in(app1, fake, "bob@test.co")
    fake.tokens["reset-token-synthetic"] = "alice@test.co"  # the one-time token from the reset email
    browser = app1.test_client()
    done = browser.post("/reset-password", data={"csrf": csrf_of(browser, "/reset-password"),
                                                 "access_token": "reset-token-synthetic", "password": "a new long password"})
    assert done.status_code == 302 and "/login" in done.headers["Location"]
    assert not signed_in(alice) and not signed_in(alice_phone)
    assert signed_in(bob)
    app2, _ = build(tmp_path)
    assert not signed_in(carry(alice, app2)) and signed_in(carry(bob, app2))


def test_a_reset_still_succeeds_when_its_identity_check_fails(tmp_path):
    app, fake = build(tmp_path)
    alice = sign_in(app, fake)
    browser = app.test_client()
    done = browser.post("/reset-password", data={"csrf": csrf_of(browser, "/reset-password"),
                                                 "access_token": "unknown-token", "password": "a new long password"})
    assert done.status_code == 302 and "/login" in done.headers["Location"]
    assert signed_in(alice)  # its session ends at its limits instead


def test_a_supabase_outage_does_not_sign_a_live_session_out(tmp_path):
    app, fake = build(tmp_path)
    alice = sign_in(app, fake)
    fake.outage = True
    assert signed_in(alice)
    assert alice.get("/account").status_code == 200


def test_no_request_after_sign_in_asks_supabase(tmp_path):
    app, fake = build(tmp_path)
    alice = sign_in(app, fake)
    fake.calls.clear()
    for path in ("/workspace", "/account", "/financials", "/"):
        assert alice.get(path).status_code == 200, path
    assert logout(alice).status_code == 302
    assert fake.calls == []  # not get_user, refresh or sign_out


def test_the_sessions_file_holds_no_supabase_token(tmp_path):
    app, fake = build(tmp_path)
    sign_in(app, fake)
    path = Path(os.environ["GAMBIT_SESSIONS_DB_PATH"])
    data = b"".join(p.read_bytes() for p in path.parent.glob(path.name + "*"))
    assert b"access-" not in data and b"refresh-" not in data
    assert b"alice@test.co" in data  # the row is there


# ---------------------------------------------------------------- the browser cookie lives as long as the session


def test_the_session_cookie_lasts_seven_days_so_a_browser_restart_keeps_the_sign_in(tmp_path):
    app, fake = build(tmp_path)
    fake.users["alice@test.co"] = {"password": PASSWORD, "confirmed": True}
    client = app.test_client()
    before = time.time()
    response = client.post("/login", data={"csrf": csrf_of(client), "email": "alice@test.co", "password": PASSWORD})
    cookie = next(c for c in response.headers.get_all("Set-Cookie") if c.startswith("gambit_session="))
    expires = next(part.split("=", 1)[1] for part in cookie.split("; ") if part.lower().startswith("expires="))
    lifetime = parsedate_to_datetime(expires).timestamp() - before
    assert abs(lifetime - DEFAULT_ABSOLUTE_TTL_SECONDS) < 120, lifetime


def test_an_ordinary_page_does_not_resend_the_session_cookie(tmp_path):
    """SESSION_REFRESH_EACH_REQUEST is off: the 7-day cookie expiry counts from sign-in, and ordinary pages do not
    re-issue the cookie (a page that re-sent it would also push the expiry forward on every request)."""
    app, fake = build(tmp_path)
    alice = sign_in(app, fake)
    for path in ("/workspace", "/account", "/financials", "/"):
        response = alice.get(path)
        assert response.status_code == 200, path
        resent = [c for c in response.headers.get_all("Set-Cookie") if c.startswith("gambit_session=")]
        assert resent == [], path


def test_signing_out_does_not_leave_a_seven_day_cookie(tmp_path):
    app, fake = build(tmp_path)
    alice = sign_in(app, fake)
    response = logout(alice)
    cookies = [c for c in response.headers.get_all("Set-Cookie") if c.startswith("gambit_session=")]
    assert all("sid" not in c for c in cookies)
    with alice.session_transaction() as sess:
        assert "sid" not in sess and not sess.permanent


# ---------------------------------------------------------------- held uploads stay in memory (R1.8)

EXPORT = (Path(__file__).parent / "fixtures" / "books_import" / "accounting_export_single.csv").read_bytes()
MARKER = b"Zqxv Marker Bakery"  # synthetic, appears nowhere else


def test_a_held_upload_is_gone_after_a_restart_and_was_never_on_disk(tmp_path):
    data = EXPORT.replace(b"Sample Bakery LLC", MARKER)
    assert MARKER in data
    held_only = {**AUTH_ENV, "GAMBIT_AUTO_SAVE": "off"}   # a READY file would otherwise be saved straight away (zero-input)
    app1, fake = build(tmp_path, environ=held_only)
    alice = sign_in(app1, fake)
    form = {"csrf": csrf_of(alice, "/workspace"), "business_label": "Zqxv label", "unit_scale": "1",
            "file": (io.BytesIO(data), "pl.csv")}
    held = alice.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert held.status_code == 302 and "/financials/check/" in held.headers["Location"]
    check = held.headers["Location"].split("?")[0]
    assert alice.get(check).status_code == 200
    app2, _ = build(tmp_path, environ=held_only)
    gone = carry(alice, app2).get(check)
    page = gone.get_data(as_text=True)
    assert gone.status_code == 404
    assert "This check isn" in page and "Solwise was restarted" in page and "upload the file again" in page
    folders = {tmp_path, Path(os.environ["GAMBIT_SESSIONS_DB_PATH"]).parent}
    for folder in folders:
        for path in folder.rglob("*"):
            if path.is_file():
                content = path.read_bytes()
                assert MARKER not in content and b"Zqxv" not in content, path


# ---------------------------------------------------------------- the store failing


class BrokenStore(SessionStore):
    def __init__(self, *, broken_get=False, broken_create=False):
        super().__init__()
        self.broken_get, self.broken_create = broken_get, broken_create

    def get(self, sid):
        if self.broken_get:
            raise sqlite3.OperationalError("disk I/O error")
        return super().get(sid)

    def create(self, user, tokens=None):
        if self.broken_create:
            raise sqlite3.OperationalError("database is locked")
        return super().create(user, tokens)


def test_a_sessions_file_that_cannot_be_read_signs_the_request_out(tmp_path, caplog):
    store = BrokenStore()
    app, fake = build(tmp_path, session_store=store)
    alice = sign_in(app, fake)
    store.broken_get = True
    assert not signed_in(alice)
    assert "OperationalError" in caplog.text and "disk I/O error" not in caplog.text


def test_a_sessions_file_that_cannot_be_written_refuses_sign_in_plainly(tmp_path):
    app, fake = build(tmp_path, session_store=BrokenStore(broken_create=True))
    fake.users["alice@test.co"] = {"password": PASSWORD, "confirmed": True}
    client = app.test_client()
    response = client.post("/login", data={"csrf": csrf_of(client), "email": "alice@test.co", "password": PASSWORD})
    assert response.status_code == 503
    assert "Sign-in is not available right now" in response.get_data(as_text=True)
    with client.session_transaction() as sess:
        assert "sid" not in sess

"""Behind an HTTPS tunnel (for example Cloudflare Tunnel to a phone), the browser's Origin is https:// while the local
server sees http://. GAMBIT_TRUST_PROXY=1, set only when the app sits behind such a tunnel, makes the app trust the
tunnel's X-Forwarded-Proto/Host, so forms keep passing the same-site check, and marks the session cookie Secure.
Off by default: without it, forwarded headers are ignored."""

from __future__ import annotations

from test_auth import AUTH_ENV, FakeAuthClient

from gambit.web.app import create_app

TUNNEL = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "phone-test.trycloudflare.com",
          "Origin": "https://phone-test.trycloudflare.com"}


def app_for(tmp_path, *, trust: bool):
    environ = {**AUTH_ENV, **({"GAMBIT_TRUST_PROXY": "1"} if trust else {})}
    holder = {}

    def factory(cfg):
        holder.setdefault("client", FakeAuthClient(cfg))
        return holder["client"]

    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
                     books_db_path=str(tmp_path / "books.db"), ai_db_path=str(tmp_path / "ai.db"),
                     auth_client_factory=factory, environ=environ)
    app.testing = True
    return app


def login_post(app):
    client = app.test_client()
    client.get("/login", headers=TUNNEL)
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    return client.post("/login", data={"csrf": csrf, "email": "a@test.co", "password": "longenough"}, headers=TUNNEL)


def test_without_the_setting_a_tunnelled_form_is_refused_as_another_site(tmp_path):
    assert login_post(app_for(tmp_path, trust=False)).status_code == 403


def test_with_the_setting_a_tunnelled_form_passes_the_same_site_check(tmp_path):
    response = login_post(app_for(tmp_path, trust=True))
    assert response.status_code != 403  # it reaches sign-in (here: unknown account), not the cross-site refusal


def test_with_the_setting_the_session_cookie_is_https_only(tmp_path):
    assert app_for(tmp_path, trust=True).config["SESSION_COOKIE_SECURE"] is True
    assert app_for(tmp_path, trust=False).config.get("SESSION_COOKIE_SECURE") in (False, None)


def test_with_the_setting_another_site_is_still_refused(tmp_path):
    app = app_for(tmp_path, trust=True)
    client = app.test_client()
    client.get("/login", headers=TUNNEL)
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    evil = {**TUNNEL, "Origin": "https://evil.example"}
    assert client.post("/login", data={"csrf": csrf, "email": "a@test.co", "password": "x" * 10}, headers=evil).status_code == 403

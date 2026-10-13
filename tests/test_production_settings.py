"""Launch gate R1.5-R1.7 (D3): production mode.

Production is ``GAMBIT_ENV=production`` or the ``gambit.web.wsgi:app`` entry. It always sends the session cookie with
Secure, HttpOnly and SameSite=Lax, and refuses to start with accounts off (every private page would be open) or with
an unknown ``GAMBIT_ENV``. Locally the cookie is HttpOnly and SameSite=Lax, plus Secure behind a trusted proxy
(unchanged). Production requests use https://localhost so the test client sends Secure cookies back. Fake Supabase
settings only; no network."""

from __future__ import annotations

import importlib
import sys

import pytest
from test_auth import AUTH_ENV, FakeAuthClient
from test_trusted_proxy import TUNNEL

from gambit.web import app as web_app
from gambit.web.app import DeploymentConfigurationError, create_app

HTTPS = "https://localhost"


def build(tmp_path, environ, **kwargs):
    fake = FakeAuthClient(None)
    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
                     auth_client_factory=lambda cfg: fake, environ=environ, **kwargs)
    app.testing = True
    return app


def cookie_flags(app, base_url="http://localhost") -> set[str]:
    response = app.test_client().get("/login", base_url=base_url)
    cookie = next(c for c in response.headers.get_all("Set-Cookie") if c.startswith("gambit_session="))
    return {part.strip().lower() for part in cookie.split(";")[1:]}


@pytest.mark.parametrize("how", ["argument", "env"])
def test_production_always_sends_a_secure_httponly_lax_cookie(tmp_path, how):
    if how == "argument":
        app = build(tmp_path, AUTH_ENV, production=True)
    else:
        app = build(tmp_path, {**AUTH_ENV, "GAMBIT_ENV": "production"})
    flags = cookie_flags(app, HTTPS)
    assert {"secure", "httponly", "samesite=lax"} <= flags
    assert app.config["SESSION_COOKIE_SECURE"] is True


@pytest.mark.parametrize("value", [None, "", "local"])
def test_locally_the_cookie_is_httponly_and_lax_but_not_secure(tmp_path, value):
    environ = dict(AUTH_ENV) if value is None else {**AUTH_ENV, "GAMBIT_ENV": value}
    flags = cookie_flags(build(tmp_path, environ))
    assert {"httponly", "samesite=lax"} <= flags and "secure" not in flags


def test_locally_behind_a_trusted_proxy_the_cookie_is_secure(tmp_path):
    flags = cookie_flags(build(tmp_path, {**AUTH_ENV, "GAMBIT_TRUST_PROXY": "1"}), HTTPS)
    assert {"secure", "httponly", "samesite=lax"} <= flags


def test_production_still_ignores_forwarded_headers_without_the_proxy_setting(tmp_path):
    client = build(tmp_path, AUTH_ENV, production=True).test_client()
    client.get("/login", headers=TUNNEL, base_url=HTTPS)
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    refused = client.post("/login", data={"csrf": csrf, "email": "a@test.co", "password": "longenough"},
                          headers=TUNNEL, base_url=HTTPS)
    assert refused.status_code == 403


@pytest.mark.parametrize("how", ["argument", "env"])
def test_production_with_accounts_off_refuses_to_start(tmp_path, how):
    with pytest.raises(DeploymentConfigurationError):
        if how == "argument":
            build(tmp_path, {}, production=True)
        else:
            build(tmp_path, {"GAMBIT_ENV": "production"})


@pytest.mark.parametrize("value", ["staging", "Production", "prod", "dev"])
def test_an_unknown_gambit_env_refuses_to_start(tmp_path, value):
    with pytest.raises(DeploymentConfigurationError):
        build(tmp_path, {**AUTH_ENV, "GAMBIT_ENV": value})


def test_the_command_line_exits_with_code_2_on_a_deployment_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GAMBIT_ENV", "staging")
    monkeypatch.delenv("GAMBIT_AUTH_ENABLED", raising=False)  # never this machine's real settings
    assert web_app.main(["--db", str(tmp_path / "live.db")]) == 2
    assert "GAMBIT_ENV" in capsys.readouterr().err


def test_the_wsgi_entry_builds_a_production_app(tmp_path, monkeypatch):
    for name, value in AUTH_ENV.items():  # fake Supabase settings, never real ones
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("GAMBIT_DB_PATH", str(tmp_path / "live.db"))
    for name in ("GAMBIT_ENV", "GAMBIT_TRUST_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delitem(sys.modules, "gambit.web.wsgi", raising=False)
    try:
        wsgi = importlib.import_module("gambit.web.wsgi")
        state = wsgi.app.extensions["gambit"]
        assert state.auth_on and state.production and state.search_paused is web_app.SEARCH_PAUSED
        assert {"secure", "httponly", "samesite=lax"} <= cookie_flags(wsgi.app, HTTPS)
    finally:
        sys.modules.pop("gambit.web.wsgi", None)


def test_run_py_stays_local(tmp_path, monkeypatch):
    for name in ("GAMBIT_ENV", "GAMBIT_AUTH_ENABLED"):  # never this machine's real settings
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GAMBIT_SERVER", "dev")  # this test is about Flask's local host; Waitress is covered in test_production_server.py
    started = {}
    monkeypatch.setattr(web_app.Flask, "run", lambda self, **kw: started.update(kw, app=self))
    assert web_app.main(["--db", str(tmp_path / "live.db")]) == 0
    assert started["host"] == "127.0.0.1" and started["app"].extensions["gambit"].production is False

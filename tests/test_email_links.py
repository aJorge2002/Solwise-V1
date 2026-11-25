"""P0 (2026-10-15): a tester confirmed their email and the browser showed "Access to 127.0.0.1 was denied". Supabase's own auth
logs for the live project show every signup and verify resolving to http://127.0.0.1:5000: Supabase only follows a
redirect_to on its Redirect URLs allowlist (which held 127.0.0.1 and trycloudflare only) and otherwise falls back to its
Site URL (127.0.0.1). That half is a Supabase dashboard setting. This file covers Solwise's half: every emailed link uses the
canonical GAMBIT_PUBLIC_URL, and in production a link to this computer is never emailed."""

from __future__ import annotations

import re

import pytest
from test_auth import AUTH_ENV, make_app

from gambit.web.app import DeploymentConfigurationError, public_base_url

LIVE = {**AUTH_ENV, "GAMBIT_ENV": "production", "GAMBIT_TRUST_PROXY": "1"}


def signup_redirect(app, holder, base_url="http://127.0.0.1:5000", headers=None) -> str | None:
    client = app.test_client()
    page = client.get("/signup", base_url=base_url, headers=headers or {}).get_data(as_text=True)
    token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    r = client.post("/signup", base_url=base_url, headers=headers or {},
                    data={"csrf": token, "email": "new@test.co", "password": "longenough"})
    assert r.status_code == 302, r.get_data(as_text=True)[:300]
    return holder["client"].last_redirect


def test_the_canonical_public_address_is_used_whatever_address_the_request_came_in_on(tmp_path):
    app, holder = make_app(tmp_path, environ={**LIVE, "GAMBIT_PUBLIC_URL": "https://solwise.org/"})
    assert signup_redirect(app, holder) == "https://solwise.org/auth/confirmed"


def test_behind_the_tunnel_the_link_is_the_public_https_address(tmp_path):
    app, holder = make_app(tmp_path, environ=LIVE)
    link = signup_redirect(app, holder, base_url="http://solwise.org", headers={"X-Forwarded-Proto": "https"})
    assert link == "https://solwise.org/auth/confirmed"


def test_in_production_a_link_to_this_computer_is_never_emailed(tmp_path):
    app, holder = make_app(tmp_path, environ=LIVE)
    assert signup_redirect(app, holder, base_url="http://127.0.0.1:5000") is None    # Supabase's Site URL is used instead


def test_on_a_developer_computer_the_local_address_is_still_allowed(tmp_path):
    app, holder = make_app(tmp_path)
    assert signup_redirect(app, holder) == "http://127.0.0.1:5000/auth/confirmed"


def test_resend_and_password_reset_links_use_the_same_address(tmp_path):
    app, holder = make_app(tmp_path, environ={**LIVE, "GAMBIT_PUBLIC_URL": "https://solwise.org"})
    client = app.test_client()
    signup_redirect(app, holder)
    seen = []
    fake = holder["client"]
    fake.resend_confirmation = lambda email, redirect_to=None: seen.append(redirect_to)
    fake.recover = lambda email, redirect_to=None: seen.append(redirect_to)
    for page, action in (("/check-email", "/check-email/resend"), ("/forgot-password", "/forgot-password")):
        html = client.get(page, base_url="http://127.0.0.1:5000").get_data(as_text=True)
        token = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
        client.post(action, base_url="http://127.0.0.1:5000", data={"csrf": token, "email": "new@test.co"})
    assert seen == ["https://solwise.org/auth/confirmed", "https://solwise.org/reset-password"]


@pytest.mark.parametrize("value", ["http://solwise.org", "https://solwise.org/app", "ftp://solwise.org", "solwise.org",
                                   "https://user:pw@solwise.org", "https://solwise.org?x=1"])
def test_a_wrong_public_address_stops_the_app(value):
    with pytest.raises(DeploymentConfigurationError):
        public_base_url({"GAMBIT_PUBLIC_URL": value})


def test_public_address_forms():
    assert public_base_url({}) is None
    assert public_base_url({"GAMBIT_PUBLIC_URL": " https://Solwise.org/ "}) == "https://solwise.org"
    assert public_base_url({"GAMBIT_PUBLIC_URL": "http://127.0.0.1:5000"}) == "http://127.0.0.1:5000"


def test_production_refuses_this_computers_address_as_the_public_one(tmp_path):
    with pytest.raises(DeploymentConfigurationError):
        make_app(tmp_path, environ={**LIVE, "GAMBIT_PUBLIC_URL": "http://127.0.0.1:5000"})


def test_an_expired_or_used_link_says_to_try_signing_in_and_offers_a_new_link(tmp_path):
    app, _holder = make_app(tmp_path)
    page = app.test_client().get("/auth/confirmed").get_data(as_text=True)
    failed = page.split("data-link-failed", 1)[1]
    assert "expired or was already used" in failed and "your email is probably confirmed" in failed
    assert 'href="/login"' in failed and 'action="/check-email/resend"' in failed

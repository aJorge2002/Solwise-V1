"""Beta tester (2026-10-15, iPhone): "Something went wrong / Request blocked / That request did not come from this Solwise
page" when creating an account. Reproduced against solwise.org: a normal post passes; the exact page appears when the form
arrives WITHOUT the session cookie it was served with (the anonymous cookie was a browser-session cookie, which iPhone Safari
drops when it is closed in the background while the signup tab stays open; blocked cookies and in-app browsers do the same).

Fix: the token cookie is kept for the session lifetime, and a sign-up/sign-in form from Solwise itself with an expired token
is shown again (fresh token, plain reason, nothing sent to Supabase). Cross-site posts are still refused outright."""

from __future__ import annotations

import re

from test_auth import _csrf, make_app

SAFARI = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Version/17.5 Mobile Safari"}


def calls(holder) -> list[str]:
    """What reached the (fake) Supabase client; it is only built on first use."""
    return holder["client"].calls if "client" in holder else []


def token_in(page: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def test_a_normal_signup_still_creates_the_account(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    token = token_in(client.get("/signup").get_data(as_text=True))
    r = client.post("/signup", data={"csrf": token, "email": "new@test.co", "password": "longenough"},
                    headers={**SAFARI, "Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"})
    assert r.status_code == 302 and calls(holder) == ["sign_up"]


def test_the_token_cookie_outlives_the_browser_session(tmp_path):
    app, _holder = make_app(tmp_path)
    r = app.test_client().get("/signup")
    cookie = next(h for h in r.headers.getlist("Set-Cookie") if h.startswith("gambit_session="))
    assert "Expires=" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_a_form_whose_cookie_was_lost_comes_back_with_a_reason_and_works_on_the_second_press(tmp_path):
    app, holder = make_app(tmp_path)
    old_page = app.test_client().get("/signup").get_data(as_text=True)       # the tab that stayed open
    client = app.test_client()                                             # Safari came back without the cookie
    r = client.post("/signup", data={"csrf": token_in(old_page), "email": "new@test.co", "password": "longenough"},
                    headers={**SAFARI, "Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"})
    page = r.get_data(as_text=True)
    assert r.status_code == 403 and "Request blocked" not in page
    assert "did not keep Solwise&#39;s security cookie" in page and "Block All Cookies" in page
    assert 'value="new@test.co"' in page and "longenough" not in page       # email kept, password never echoed
    assert calls(holder) == []                                    # nothing reached Supabase
    again = client.post("/signup", data={"csrf": token_in(page), "email": "new@test.co", "password": "longenough"},
                        headers={**SAFARI, "Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"})
    assert again.status_code == 302 and calls(holder) == ["sign_up"]


def test_a_stale_token_with_the_cookie_present_says_the_page_was_open_a_while(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    _csrf(client)
    r = client.post("/login", data={"csrf": "stale", "email": "a@b.co", "password": "x"})
    page = r.get_data(as_text=True)
    assert r.status_code == 403 and "had been open for a while" in page and calls(holder) == []


def test_a_cross_site_signup_is_still_refused_outright(tmp_path):
    app, holder = make_app(tmp_path)
    client = app.test_client()
    token = token_in(client.get("/signup").get_data(as_text=True))
    for headers in ({"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
        r = client.post("/signup", data={"csrf": token, "email": "x@test.co", "password": "longenough"}, headers=headers)
        assert r.status_code == 403 and "This form could not be accepted" in r.get_data(as_text=True)
        assert 'name="password"' not in r.get_data(as_text=True)          # no form handed to another site
    assert calls(holder) == []


def test_other_forms_keep_their_plain_refusal_with_recovery_words(tmp_path):
    app, _holder = make_app(tmp_path)
    client = app.test_client()
    _csrf(client)
    r = client.post("/logout", data={"csrf": "wrong"})
    assert r.status_code == 403 and "reload the page and try again" in r.get_data(as_text=True)

"""2026-10-12 (owner): a waitlist on the landing page. Email only, stored on its own, once per address, with CSRF,
a hidden spam trap and a per-visitor limit. Never shown to anyone else."""

from __future__ import annotations

import sqlite3

import pytest
from test_financial_upload_web import FinEnv, text


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def join(client, email, **extra):
    page = text(client.get("/"))
    import re
    token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    return client.post("/waitlist", data={"csrf": token, "email": email, **extra})


def rows(env):
    path = env.tmp_path / "waitlist.db"
    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        return [r[0] for r in conn.execute("SELECT email FROM waitlist")]


def test_the_landing_page_has_the_waitlist_form(env):
    body = text(env.app.test_client().get("/"))
    assert 'action="/waitlist"' in body and 'type="email"' in body and "Join the waitlist" in body


def test_joining_stores_the_email_once_and_says_thanks(env):
    c = env.app.test_client()
    r = join(c, "  Owner@Example.com ")
    assert r.status_code == 302 and "waitlist=joined" in r.headers["Location"]
    assert "on the list" in text(c.get(r.headers["Location"]))
    join(c, "owner@example.com")
    assert rows(env) == ["owner@example.com"]


@pytest.mark.parametrize("email", ["", "not-an-email", "a@b", "x" * 300 + "@example.com", "a<script>@x.com"])
def test_a_bad_email_is_refused_and_nothing_is_stored(env, email):
    r = join(env.app.test_client(), email)
    assert r.status_code == 302 and "waitlist=invalid" in r.headers["Location"]
    assert rows(env) == []


def test_without_csrf_nothing_is_stored(env):
    assert env.app.test_client().post("/waitlist", data={"email": "a@example.com"}).status_code == 403
    assert rows(env) == []


def test_the_spam_trap_quietly_stores_nothing(env):
    r = join(env.app.test_client(), "bot@example.com", website="http://spam")
    assert r.status_code == 302 and rows(env) == []


def test_one_visitor_can_join_at_most_5_times_an_hour(env):
    c = env.app.test_client()
    for i in range(5):
        join(c, f"p{i}@example.com")
    r = join(c, "p9@example.com")
    assert "waitlist=later" in r.headers["Location"] and len(rows(env)) == 5


def test_the_privacy_page_mentions_the_waitlist(env):
    assert "waitlist" in text(env.app.test_client().get("/privacy")).lower()

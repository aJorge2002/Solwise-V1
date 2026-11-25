"""Where sign in lands (UI revamp phase 2, task 2.11; spec 8.10, preflight F16)."""

from __future__ import annotations

import logging

import pytest
from test_agency_web import AgencyEnv
from ui_helpers import forms

PASSWORD = "longenough"


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path)


def signed_up(env: AgencyEnv, email: str):
    """A browser with a confirmed account for email, not signed in yet."""
    client = env.app.test_client()
    client.get("/login")
    client.post("/signup", data={"csrf": env.csrf(client), "email": email, "password": PASSWORD})
    env.holder["client"].confirm(email)
    return client


def hidden_next(client, url: str = "/login") -> str:
    got = client.get(url)
    assert got.status_code == 200
    [form] = [f for f in forms(got.get_data(as_text=True), url) if "password" in f.names]
    return form.fields["next"][0] if "next" in form.fields else ""


def sign_in(env: AgencyEnv, client, email: str, next_url: str | None = None, password: str = PASSWORD):
    """GET /login, read the hidden next from the form, post it back with the password."""
    nxt = hidden_next(client, "/login" if next_url is None else f"/login?next={next_url}")
    return client.post("/login", data={"csrf": env.csrf(client), "email": email, "password": password, "next": nxt})


def owner_of(env: AgencyEnv, name: str, email: str):
    """An agency whose owner has signed in once (so the membership has a user id); returns (agency, actor)."""
    agency = env.svc.create_agency(name, email)
    boss = env.signed_in(email)
    return agency, env.owner_actor(boss, email)


def test_login_form_carries_no_next_unless_asked(env):
    client = signed_up(env, "a@x.com")
    assert hidden_next(client) == ""
    assert hidden_next(client, "/login?next=/agency/c/5/billing") == "/agency/c/5/billing"
    with client.session_transaction() as s:
        s["after_signup"] = "/plans"
    assert hidden_next(client) == "/plans"


CASES = [("several clients", "/agency"), ("one client", "/agency/c/{c}"), ("one active one archived", "/agency/c/{c}"),
         ("no clients", "/agency"), ("client login", "/app"), ("client then staff", "/agency"),
         ("staff then client", "/agency"), ("no agency", "/workspace")]


@pytest.mark.parametrize("case, expected", CASES)
def test_landing_after_sign_in(tmp_path, case, expected):
    env = AgencyEnv(tmp_path)
    email, c, staff_agency = "me@x.com", 0, None
    if case in ("several clients", "one client", "one active one archived", "no clients"):
        agency = env.svc.create_agency("Solwise Agency", email)
        client = signed_up(env, email)
        sign_in(env, client, email)   # claims the owner row
        actor = env.owner_actor(client, email)
        if case != "no clients":
            c = env.svc.create_client(actor, agency, name="Valley Plumbing")
        if case == "several clients":
            env.svc.create_client(actor, agency, name="Westside Dental")
        if case == "one active one archived":
            old = env.svc.create_client(actor, agency, name="Old Co")
            env.svc.archive_client(actor, agency, old, archived=True)
        client = env.app.test_client()   # a fresh browser for the sign in under test
    elif case == "no agency":
        client = signed_up(env, email)
    else:
        first, boss1 = owner_of(env, "First Agency", "boss1@x.com")
        second, boss2 = owner_of(env, "Second Agency", "boss2@x.com")
        c1 = env.svc.create_client(boss1, first, name="Valley Plumbing")
        c2 = env.svc.create_client(boss2, second, name="Westside Dental")
        env.svc.create_client(boss1, first, name="Bright Co")   # two clients each: the landing is Today
        env.svc.create_client(boss2, second, name="Zen Spa")
        if case == "client login":
            env.svc.invite_client_user(boss1, first, c1, email)
        elif case == "client then staff":
            env.svc.invite_client_user(boss1, first, c1, email)
            env.svc.add_member(second, email, "staff")
            staff_agency = second
        else:   # staff then client
            env.svc.add_member(first, email, "staff")
            env.svc.invite_client_user(boss2, second, c2, email)
            staff_agency = first
        client = signed_up(env, email)
    got = sign_in(env, client, email)
    assert got.status_code == 302 and got.headers["Location"].endswith(expected.format(c=c))
    if case == "client then staff":
        user_id = env.svc.store.connect().execute("SELECT user_id FROM members WHERE email = ?", (email,)).fetchone()[0]
        rows = env.svc.memberships_for(user_id, email, True)
        assert rows[0]["role"] == "client"   # precondition: the client membership comes first
    if staff_agency is not None:
        with client.session_transaction() as s:
            assert s["agency_id"] == staff_agency   # context() agrees on the next request
        assert client.get("/agency").status_code == 200


def test_asked_and_unsafe_next(env):
    agency, actor = owner_of(env, "Solwise Agency", "me@x.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    client = env.app.test_client()
    client.get("/login")
    got = sign_in(env, client, "me@x.com", "/agency/c/5/billing")
    assert got.headers["Location"].endswith("/agency/c/5/billing")
    for bad in ("//evil.example", "https://evil.test/x"):
        client = env.app.test_client()
        client.get("/login")
        got = client.post("/login", data={"csrf": env.csrf(client), "email": "me@x.com", "password": PASSWORD,
                                          "next": bad})
        assert got.status_code == 302 and got.headers["Location"].endswith(f"/agency/c/{c}")
        assert "evil" not in got.headers["Location"]


def test_landing_lookup_failure_falls_back(env, monkeypatch, caplog):
    owner_of(env, "Solwise Agency", "me@x.com")

    def boom(user):
        raise RuntimeError("lookup broke")
    monkeypatch.setitem(env.app.extensions, "agency_landing", boom)
    client = env.app.test_client()
    client.get("/login")
    with caplog.at_level(logging.ERROR):
        got = sign_in(env, client, "me@x.com")
    assert got.status_code == 302 and got.headers["Location"].endswith("/workspace")
    assert any(r.levelno == logging.ERROR and r.getMessage() == "Sign in landing lookup failed" for r in caplog.records)
    with client.session_transaction() as s:
        assert s.get("sid")   # sign in itself succeeded


def test_again_keeps_the_posted_next(env):
    client = signed_up(env, "me@x.com")
    for nxt in ("", "/agency/c/5/billing"):
        got = client.post("/login", data={"csrf": env.csrf(client), "email": "me@x.com", "password": "wrongwrong",
                                          "next": nxt})
        assert got.status_code == 400
        [form] = [f for f in forms(got.get_data(as_text=True), "/login") if "password" in f.names]
        assert form.fields.get("next", [""])[0] == nxt


def test_client_then_staff_with_a_deep_link_reaches_the_staff_agency(env):
    """Final review I1: with ?next the landing lookup does not run, so no session agency is set; context() must fall
    back to the first non-client membership, not the client login (which sent every /agency page to /app)."""
    first, boss1 = owner_of(env, "First Agency", "boss1@x.com")
    second, _boss2 = owner_of(env, "Second Agency", "boss2@x.com")
    c1 = env.svc.create_client(boss1, first, name="Valley Plumbing")
    env.svc.invite_client_user(boss1, first, c1, "me@x.com")
    env.svc.add_member(second, "me@x.com", "staff")
    client = signed_up(env, "me@x.com")
    got = sign_in(env, client, "me@x.com", "/agency")
    assert got.headers["Location"].endswith("/agency")
    with client.session_transaction() as s:
        assert "agency_id" not in s
    page = client.get("/agency")
    assert page.status_code == 200 and "Second Agency" in page.get_data(as_text=True)

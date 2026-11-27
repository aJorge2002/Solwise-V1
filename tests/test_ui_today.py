"""Today at /agency, and Find (UI revamp phase 2, task 2.9; spec 8.1)."""

from __future__ import annotations

import logging
import re

import pytest
import ui_support as ui
from flask import url_for
from test_agency_web import AgencyEnv
from test_messaging_web import approved_number, staff_client
from ui_helpers import (Node, card_of, find_main, forms, is_link, main_choices, parse, plain_text, rows_in,
                        text_links, visible_text)

from gambit.web.app import PRIVATE_ENDPOINTS


@pytest.fixture
def menv(tmp_path):
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(menv):
    agency = menv.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = menv.signed_in("owner@agency.com")
    actor = menv.owner_actor(owner, "owner@agency.com")
    valley = menv.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    bright = menv.svc.create_client(actor, agency, name="Bright Co", address="2 Oak St, Fresno, CA 93721")
    return owner, agency, actor, valley, bright


def u(env, endpoint, **values):
    with env.app.test_request_context():
        return url_for(endpoint, **values)


def get(client, url: str) -> str:
    got = client.get(url)
    assert got.status_code == 200, (url, got.status_code)
    return got.get_data(as_text=True)


def post(env, client, url: str, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def cls(node: Node, name: str) -> Node:
    return next(n for n in node.descendants() if name in n.classes)


def h1(html: str) -> str:
    return plain_text(next(n for n in find_main(parse(html)).descendants() if n.tag == "h1"))


def pill(node: Node) -> str:
    return plain_text(cls(node, "ui-pill"))


def title(row: Node) -> str:
    return plain_text(cls(row, "ui-row-title"))


def sub(row: Node) -> str:
    return plain_text(cls(row, "ui-row-sub"))


def button(row: Node) -> tuple[str, str]:
    node = next(n for n in row.descendants() if "ui-button" in n.classes)
    return plain_text(node), node.attrs["href"]


def shortcuts(row: Node) -> list[tuple[str, str]]:
    return [(plain_text(n), n.attrs["href"]) for n in row.descendants() if "ui-shortcut" in n.classes]


def main_words(row: Node) -> str:
    return plain_text(cls(row, "ui-client-main"))


def link(html: str, words: str) -> str:
    return next(n.attrs["href"] for n in find_main(parse(html)).descendants() if is_link(n) and plain_text(n) == words)


def labelled(html: str, name: str) -> str:
    field = next(n for n in find_main(parse(html)).descendants() if n.attrs.get("name") == name)
    label = next(n for n in find_main(parse(html)).descendants() if n.tag == "label" and n.attrs.get("for") == field.attrs["id"])
    return plain_text(label)


def app_store(env):
    """The store the web app reads through (not env.svc's own copy)."""
    return env.app.config["MESSAGING_RUNTIME"].crm.store


def client_rows(html: str) -> list[Node]:
    return rows_in(card_of(html, "Your clients"))


def two_unread(menv, world):
    """Valley Plumbing's text is newer than Bright Co's."""
    owner, agency, actor, valley, bright = world
    rt = menv.app.config["MESSAGING_RUNTIME"]
    ann = menv.svc.create_contact(actor, agency, bright, first_name="Ann", last_name="Ray", email="ann@ray.example")
    sam = menv.svc.create_contact(actor, agency, valley, first_name="Sam", last_name="Poe", email="sam@poe.example")
    old = ui.unread_text(menv.svc, rt.msg, agency, bright, ann, "Need a quote", at="2026-01-01T09:00:00+00:00")
    new = ui.unread_text(menv.svc, rt.msg, agency, valley, sam, "Leak in the kitchen", at="2026-01-02T09:00:00+00:00")
    return old, new


def test_today_shows_needs_you_find_clients_and_add(menv, world):
    owner, agency, actor, valley, bright = world
    old, _new = two_unread(menv, world)
    html = get(owner, "/agency")
    assert h1(html) == "Today" and pill(card_of(html, "Needs you")) == "2"
    first, second = rows_in(card_of(html, "Needs you"))
    assert sub(first).startswith("Bright Co: ") and sub(second).startswith("Valley Plumbing: ")
    assert button(first) == ("Answer", u(menv, "agency_conversation", client_id=bright, conversation_id=old) + "#reply")
    clients = client_rows(html)
    assert [main_words(c).split(" ")[0] for c in clients] == ["Bright", "Valley"]
    assert main_words(clients[0]).startswith("Bright Co ") and "1 waiting" in main_words(clients[0])
    assert re.search(r"\d+ set up steps? left", main_words(clients[0]))
    assert shortcuts(clients[0]) == [("Set up", u(menv, "agency_setup", client_id=bright)),
                                     ("Money", u(menv, "agency_billing", client_id=bright))]
    assert [b.attrs["href"] for b in find_main(parse(html)).descendants()
            if b.tag == "a" and plain_text(b) == "Add a client"] == ["/agency/clients/new"]
    assert text_links(html) == ["/agency?archived=1"]
    [find] = [f for f in forms(html) if f.action.endswith("/agency/find")]
    assert labelled(html, "q") == "Find a customer" and [b.words for b in find.buttons] == ["Find"]
    assert find.fields["csrf"]


def test_today_needs_all_and_more_link(menv, world):
    owner, agency, actor, valley, bright = world
    rt = menv.app.config["MESSAGING_RUNTIME"]
    for n in range(7):
        who = menv.svc.create_contact(actor, agency, valley, first_name=f"P{n}", last_name="Q", email=f"p{n}@q.example")
        ui.unread_text(menv.svc, rt.msg, agency, valley, who, f"Hi {n}")
    html = get(owner, "/agency")
    assert len(rows_in(card_of(html, "Needs you"))) == 5 and pill(card_of(html, "Needs you")) == "7"
    more = [n for n in find_main(parse(html)).descendants() if is_link(n) and plain_text(n) == "2 more need you"]
    assert [m.attrs["href"] for m in more] == ["/agency?needs=all"]
    html = get(owner, "/agency?needs=all")
    assert len(rows_in(card_of(html, "Needs you"))) == 7 and "more need" not in visible_text(html)
    assert len(rows_in(card_of(get(owner, "/agency?needs=x"), "Needs you"))) == 5


def test_today_rows_per_role_and_features(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    extra = {"GAMBIT_MESSAGING_MODE": "demo", "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()}
    env = AgencyEnv(tmp_path, extra_env=extra)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    rt = env.app.config["MESSAGING_RUNTIME"]
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@lee.example")
    ui.unread_text(env.svc, rt.msg, agency, c, ann, "Hello")
    ui.invoice(env.svc, agency, c, 1001, 24900, "sent", "2026-01-02")
    with env.svc.transaction() as conn:
        conn.execute("INSERT INTO approvals (agency_id, client_id, actor, action, payload, created_at) "
                     "VALUES (?, NULL, 'agent:1', 'contact.import', '{}', ?)", (agency, env.svc._now()))
    owner_rows = rows_in(card_of(get(owner, "/agency"), "Needs you"))
    [approval] = [r for r in owner_rows if title(r) == "Approval needed"]
    assert sub(approval) == "Waiting for you to decide"
    staff = staff_client(env, agency)
    html = get(staff, "/agency")
    [row] = client_rows(html)
    assert shortcuts(row) == []
    assert "set up step" not in main_words(row) and "Add a client" not in visible_text(html)
    assert "Approval needed" not in [title(r) for r in rows_in(card_of(html, "Needs you"))]
    assert "invoice" not in visible_text(html).lower()
    # messaging off: no waiting words, no conversation rows
    env.app.config["MESSAGING_RUNTIME"] = None
    html = get(owner, "/agency")
    [row] = client_rows(html)
    assert "waiting" not in main_words(row) and "All answered" not in main_words(row)
    assert not any("/conversations/" in button(r)[1] for r in rows_in(card_of(html, "Needs you")))
    # money off: no Money shortcut
    env.app.config["MESSAGING_RUNTIME"] = rt
    env.app.config["MONEY"] = None
    [row] = client_rows(get(owner, "/agency"))
    assert [w for w, _ in shortcuts(row)] == ["Set up"]


def test_today_with_zero_one_and_many_clients(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    extra = {"GAMBIT_MESSAGING_MODE": "demo", "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()}
    env = AgencyEnv(tmp_path, extra_env=extra)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    html = get(owner, "/agency")
    words = visible_text(html)
    assert "Add your first client." in words and "Nothing needs you right now." in words
    assert any(plain_text(n) == "Add a client" for n in find_main(parse(html)).descendants() if "ui-button" in n.classes)
    assert not [f for f in forms(html) if f.action.endswith("/agency/find")] and not client_rows(html)
    staff = staff_client(env, agency)
    assert "No clients yet. Ask an owner to add one." in visible_text(get(staff, "/agency"))
    env.svc.create_client(actor, agency, name="Only One")
    got = owner.get("/agency")
    assert got.status_code == 200
    assert [main_words(r).split(" ")[0:2] for r in client_rows(got.get_data(as_text=True))] == [["Only", "One"]]
    rt = env.app.config["MESSAGING_RUNTIME"]
    for n in range(59):
        env.svc.create_client(actor, agency, name=f"Shop {n:02d}")
    ids = [r[0] for r in env.svc.store.connect().execute("SELECT id FROM client_accounts WHERE agency_id = ?", (agency,))]
    for cid in ids:
        who = env.svc.create_contact(actor, agency, cid, first_name="Pat", last_name="Lee", email=f"pat{cid}@x.example")
        ui.unread_text(env.svc, rt.msg, agency, cid, who, "Hi")
    html, log = ui.count_statements(app_store(env), monkeypatch, lambda: get(owner, "/agency"))
    assert len(client_rows(html)) == 60 and len(rows_in(card_of(html, "Needs you"))) == 5
    assert "55 more need you" in visible_text(html)
    assert len(rows_in(card_of(get(owner, "/agency?needs=all"), "Needs you"))) == 60
    assert main_choices(html) <= 5 and len(text_links(html)) <= 2
    assert 0 < len(log) <= 560, len(log)


def test_today_archived_view(menv, world):
    owner, agency, actor, valley, bright = world
    rt = menv.app.config["MESSAGING_RUNTIME"]
    ann = menv.svc.create_contact(actor, agency, bright, first_name="Ann", last_name="Ray", email="ann@ray.example")
    ui.unread_text(menv.svc, rt.msg, agency, bright, ann, "Need a quote")
    menv.svc.archive_client(actor, agency, bright, archived=True)
    html = get(owner, "/agency")
    assert [main_words(r).split(" ")[0] for r in client_rows(html)] == ["Valley"]
    assert not rows_in(card_of(html, "Needs you")) and "Archived" not in visible_text(html)
    assert text_links(html) == ["/agency?archived=1"]
    html = get(owner, "/agency?archived=1")
    rows = client_rows(html)
    [gone] = [r for r in rows if main_words(r).startswith("Bright Co")]
    assert "Archived" in main_words(gone) and shortcuts(gone) == []
    assert shortcuts([r for r in rows if main_words(r).startswith("Valley")][0])
    assert text_links(html) == ["/agency"]
    assert any(is_link(n) and plain_text(n) == "Hide archived clients" for n in find_main(parse(html)).descendants())
    assert not rows_in(card_of(html, "Needs you"))   # an archived client's unread text is never a row


def test_today_choices_and_text_links(menv, world):
    owner, agency, actor, valley, bright = world
    two_unread(menv, world)
    html = get(owner, "/agency")
    assert main_choices(html) == 5 and len(text_links(html)) <= 2   # Stage 2: the Get started card is one choice
    staff = staff_client(menv, agency)
    html = get(staff, "/agency")
    assert main_choices(html) <= 4 and len(text_links(html)) <= 2


def find_rows(html: str) -> list[Node]:
    return rows_in(find_main(parse(html)))


def test_find_searches_every_visible_client_and_keeps_words_off_the_address(menv, world, caplog):
    owner, agency, actor, valley, bright = world
    ann_r = menv.svc.create_contact(actor, agency, bright, first_name="Ann", last_name="Ray", email="ar@x.example")
    ann_l = menv.svc.create_contact(actor, agency, valley, first_name="Ann", last_name="Lee", email="al@x.example")
    menv.svc.create_contact(actor, agency, valley, first_name="Bo", last_name="Fox", email="bo@x.example")
    with caplog.at_level(logging.DEBUG):
        got = post(menv, owner, "/agency/find", q="Ann")
        assert got.status_code == 302 and got.headers["Location"].endswith("/agency/find")
        assert "Ann" not in got.headers["Location"]
        response = owner.get("/agency/find")
    html = response.get_data(as_text=True)
    assert response.headers["Cache-Control"] == "no-store" and h1(html) == "Find a customer"
    assert [(title(r), sub(r)) for r in find_rows(html)] == [("Ann Ray", "Bright Co"), ("Ann Lee", "Valley Plumbing")]
    assert [button(r) for r in find_rows(html)] == [
        ("Open", u(menv, "agency_contact", client_id=bright, contact_id=ann_r)),
        ("Open", u(menv, "agency_contact", client_id=valley, contact_id=ann_l))]
    assert labelled(html, "q") == "Find a customer"
    assert [f.fields["q"] for f in forms(html) if "q" in f.names] == [["Ann"]]
    assert main_choices(html) == 2
    assert not any("Ann" in r.getMessage() for r in caplog.records)
    # limited staff see only their client
    staff = staff_client(menv, agency)
    menv.svc.limit_member(agency, "sam@agency.com", [valley])
    post(menv, staff, "/agency/find", q="Ann")
    assert [(title(r), sub(r)) for r in find_rows(get(staff, "/agency/find"))] == [("Ann Lee", "Valley Plumbing")]
    # too short or too long: the notice, and the kept words stay
    for bad in ("A", " A ", "x" * 201):
        got = post(menv, owner, "/agency/find", q=bad)
        assert got.status_code == 302 and got.headers["Location"].endswith("/agency/find")
        assert "Type at least 2 letters." in get(owner, "/agency/find")
    # no csrf: refused
    assert owner.post("/agency/find", data={"q": "Ann"}).status_code == 403
    assert "agency_find" in PRIVATE_ENDPOINTS
    assert menv.app.test_client().get("/agency/find").status_code == 302
    # a fresh session sees the form only
    fresh = menv.signed_in("owner@agency.com")
    html = get(fresh, "/agency/find")
    assert find_rows(html) == [] and [f for f in forms(html) if "q" in f.names]


def test_find_with_blank_words_never_lists_everyone(menv, world, monkeypatch):
    owner, agency, actor, valley, bright = world
    from gambit.crm import today
    calls = []
    real = today.find
    monkeypatch.setattr(today, "find", lambda *a, **k: calls.append(a) or real(*a, **k))
    html = get(owner, "/agency/find")
    assert not calls and find_rows(html) == []
    for blank in ("", "   "):
        post(menv, owner, "/agency/find", q=blank)
        html = get(owner, "/agency/find")
        assert not calls and find_rows(html) == []
    assert "Type at least 2 letters." in html


def test_find_page_empty_and_statement_budget(menv, world, monkeypatch):
    owner, agency, actor, valley, bright = world
    post(menv, owner, "/agency/find", q="Zzzz")
    html = get(owner, "/agency/find")
    assert find_rows(html) == [] and "No one found." in visible_text(html)
    for n in range(58):
        cid = menv.svc.create_client(actor, agency, name=f"Shop {n:02d}")
        menv.svc.create_contact(actor, agency, cid, first_name="Zed", last_name=f"N{n}", email=f"z{n}@x.example")
    post(menv, owner, "/agency/find", q="Zed")
    html, log = ui.count_statements(app_store(menv), monkeypatch, lambda: get(owner, "/agency/find"))
    assert len(find_rows(html)) == 20
    assert 0 < len(log) <= 110, len(log)


def test_today_archived_only_still_offers_the_archived_view(menv, world):
    owner, agency, actor, valley, bright = world
    menv.svc.archive_client(actor, agency, valley, archived=True)
    menv.svc.archive_client(actor, agency, bright, archived=True)
    html = get(owner, "/agency")
    assert not client_rows(html) and "Add your first client." in visible_text(html)
    assert text_links(html) == ["/agency?archived=1"]

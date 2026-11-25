"""The Set up page, and Add a client lands on it (UI revamp phase 2, task 2.5; spec 8.3)."""

from __future__ import annotations

import re
from contextlib import closing

import pytest
import ui_support as ui
from flask import url_for
from test_agency_web import AgencyEnv
from test_messaging_web import staff_client
from ui_helpers import Node, forms, main_choices, parse, plain_text, text_links, visible_text

from gambit.web.app import PRIVATE_ENDPOINTS


@pytest.fixture
def menv(tmp_path, monkeypatch):
    """Demo messaging: messaging, capture and money are on; both AI switches are on."""
    from cryptography.fernet import Fernet
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(menv):
    agency = menv.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = menv.signed_in("owner@agency.com")
    actor = menv.owner_actor(client, "owner@agency.com")
    c = menv.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    return client, agency, actor, c


def u(env, endpoint, **values):
    with env.app.test_request_context():
        return url_for(endpoint, **values)


def main_of(html: str) -> Node:
    return next(n for n in parse(html).descendants() if n.tag == "main")


def h1(html: str) -> str:
    return " ".join(plain_text(next(n for n in main_of(html).descendants() if n.tag == "h1")).split())


def steps_of(html: str) -> list[Node]:
    return [n for n in main_of(html).descendants() if "ui-step" in n.classes]


def step_words(html: str) -> list[str]:
    return [plain_text(next(x for x in s.descendants() if "ui-step-word" in x.classes)) for s in steps_of(html)]


def step_details(html: str) -> list[str]:
    return [plain_text(next(x for x in s.descendants() if "ui-step-detail" in x.classes)) for s in steps_of(html)]


def step_buttons(html: str) -> list[str]:
    return [plain_text(next(x for x in s.descendants() if "ui-button" in x.classes)) for s in steps_of(html)]


def step_hrefs(html: str) -> list[str]:
    return [next(x for x in s.descendants() if "ui-button" in x.classes).attrs["href"] for s in steps_of(html)]


def main_button(html: str) -> tuple[str, str]:
    """The page's main button: the one outside the step list."""
    main = main_of(html)
    inside = {id(x) for s in main.descendants() if "ui-step" in s.classes for x in s.descendants()}
    for n in main.descendants():
        if "ui-button" in n.classes and id(n) not in inside:
            return plain_text(n), n.attrs["href"]
    raise AssertionError("no main button")


def test_setup_page_lists_the_shown_steps_in_order(menv, world):
    owner, agency, _actor, c = world
    page = f"/agency/c/{c}/setup"
    html = owner.get(page).get_data(as_text=True)
    assert h1(html) == "Set up Valley Plumbing" and "0 of 7 done" in visible_text(html)
    assert step_words(html) == ["Phone number", "Email from your domain", "Online booking", "Website chat",
                                "Sol answers texts and chats", "AI agents", "Your brand"]
    assert step_buttons(html) == ["Set up"] * 7
    assert step_hrefs(html) == [
        u(menv, "agency_messaging", client_id=c), u(menv, "agency_messaging", client_id=c) + "#m-mail",
        u(menv, "agency_booking", client_id=c), u(menv, "agency_chat", client_id=c),
        u(menv, "agency_sol_replies", client_id=c), u(menv, "agency_ai_agents", client_id=c), u(menv, "agency_brand")]
    assert main_button(html) == ("Next: Phone number", u(menv, "agency_messaging", client_id=c))
    assert len(steps_of(html)) == len([li for li in main_of(html).descendants() if li.tag == "li"
                                       and any("ui-step" in x.classes for x in li.descendants())])   # each step is an <li>
    ui.verified_domain(menv.svc, agency, c)
    html = owner.get(page).get_data(as_text=True)
    assert "1 of 7 done" in visible_text(html) and step_buttons(html)[1] == "Open"
    assert main_button(html) == ("Next: Phone number", u(menv, "agency_messaging", client_id=c))


def test_setup_page_detail_lines(menv, world):
    owner, agency, _actor, c = world
    page = f"/agency/c/{c}/setup"
    html = owner.get(page).get_data(as_text=True)
    details = dict(zip(step_words(html), step_details(html)))
    assert details["Phone number"] == "Texting registration: Not started"
    assert details["Online booking"] == "Add a person and a booking type"
    with closing(menv.svc.store.connect()) as conn, conn:
        conn.execute("INSERT INTO email_domains (agency_id, client_id, domain, from_name, status, created_at) "
                     "VALUES (?, ?, 'valley.example', 'Valley', 'pending', 'now')", (agency, c))
        conn.execute("UPDATE client_accounts SET slug = '' WHERE id = ?", (c,))
        conn.execute("INSERT INTO calendar_people (agency_id, client_id, name, connect_token, active, created_at) "
                     "VALUES (?, ?, 'Sam', 't1', 1, 'now')", (agency, c))
        person = conn.execute("SELECT id FROM calendar_people").fetchone()[0]
        conn.execute("INSERT INTO booking_types (agency_id, client_id, slug, name, people, active, created_at) "
                     "VALUES (?, ?, 'visit', 'Visit', ?, 1, 'now')", (agency, c, f"[{person}]"))
    html = owner.get(page).get_data(as_text=True)
    details = dict(zip(step_words(html), step_details(html)))
    assert details["Email from your domain"] == "Add the records at your domain host"
    assert details["Online booking"] == "Choose a web address for booking"


def test_setup_page_all_done_goes_home(tmp_path, monkeypatch):
    env = AgencyEnv(tmp_path)
    for feature in ("MESSAGING_RUNTIME", "CAPTURE", "MONEY"):   # all off: only the brand step is left to show
        monkeypatch.setitem(env.app.config, feature, None)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    html = owner.get(f"/agency/c/{c}/setup").get_data(as_text=True)
    assert step_words(html) == ["Your brand"] and "0 of 1 done" in visible_text(html)
    assert main_button(html) == ("Next: Your brand", u(env, "agency_brand"))
    with closing(env.svc.store.connect()) as conn, conn:
        conn.execute("INSERT INTO agency_brand (agency_id, display_name, updated_at) VALUES (?, 'Solwise', 'now')",
                     (agency,))
    html = owner.get(f"/agency/c/{c}/setup").get_data(as_text=True)
    assert "1 of 1 done" in visible_text(html) and step_buttons(html) == ["Open"]
    assert main_button(html) == ("All set. Go home", u(env, "agency_client", client_id=c))


def test_setup_page_is_private_and_scoped(menv, world):
    owner, agency, actor, c = world
    page = f"/agency/c/{c}/setup"
    assert "agency_setup" in PRIVATE_ENDPOINTS
    response = owner.get(page)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    signed_out = menv.app.test_client().get(page)
    assert signed_out.status_code == 302 and "/login" in signed_out.headers["Location"]
    staff = staff_client(menv, agency)
    assert staff.get(page).status_code == 404
    other = menv.svc.create_agency("Other", "boss@other.com")
    boss_client = menv.signed_in("boss@other.com")
    boss = menv.owner_actor(boss_client, "boss@other.com")
    foreign = menv.svc.create_client(boss, other, name="Secret Co")
    seen = owner.get(f"/agency/c/{foreign}/setup")
    assert seen.status_code == 404 and "Secret Co" not in seen.get_data(as_text=True)
    assert owner.get("/agency/c/99999999999/setup").status_code == 404
    menv.svc.invite_client_user(actor, agency, c, "pat@valley.example")
    pat = menv.signed_in("pat@valley.example")
    sent = pat.get(page)
    assert sent.status_code == 302 and sent.headers["Location"].endswith("/app")
    menv.svc.archive_client(actor, agency, c, archived=True)   # ruling: an archived client's page still opens
    assert owner.get(page).status_code == 200


def test_setup_page_has_2_main_choices_and_no_text_links(menv, world):
    owner, _agency, _actor, c = world
    html = owner.get(f"/agency/c/{c}/setup").get_data(as_text=True)
    assert main_choices(html) == 2 and text_links(html) == []


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path)


@pytest.fixture
def signed_owner(env):
    env.svc.create_agency("Solwise Agency", "owner@agency.com")
    return env.signed_in("owner@agency.com")


def test_add_a_client_lands_on_set_up(env, signed_owner):
    owner = signed_owner
    page = owner.get("/agency/clients/new").get_data(as_text=True)
    assert h1(page) == "Add a client"
    # the old frame still draws an "Add reports" form until task 2.7 replaces it: read the page's own form
    assert [b.words for f in forms(page) if "name" in f.names for b in f.buttons] == ["Add"]
    assert main_choices(page) == 1
    got = post(env, owner, "/agency/clients/new", name="New Co", phase="prospect", timezone="America/Los_Angeles")
    new_id = int(re.search(r"/agency/c/(\d+)/setup$", got.headers["Location"]).group(1))
    assert got.status_code == 302 and got.headers["Location"].endswith(f"/agency/c/{new_id}/setup")
    assert owner.get(got.headers["Location"]).status_code == 200


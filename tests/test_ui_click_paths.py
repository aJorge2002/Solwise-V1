"""Click paths from the client Home (UI revamp phase 1, task 1.16; spec section 15). Each test walks real clicks from
Home with `ClickPath` and counts the presses. Demo messaging, fakes only."""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
import ui_support as ui
from flask import url_for
from test_agency_web import AgencyEnv
from test_ai_replies import FakeSdk, answer
from test_ai_replies_web import plug_in
from test_messaging_web import approved_number, texted_in
from ui_helpers import ClickPath, parse, plain_text, visible_text

from gambit.messaging import ai_replies


@pytest.fixture
def menv(tmp_path):
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(menv):
    agency = menv.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = menv.signed_in("owner@agency.com")
    actor = menv.owner_actor(client, "owner@agency.com")
    c = menv.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    return client, agency, actor, c, menv.app.config["MESSAGING_RUNTIME"]


def home_of(env, client, c) -> ClickPath:
    with env.app.test_request_context():
        home = url_for("agency_client", client_id=c)
    return ClickPath(client).start(home)


def rows(rt, sql, *args):
    with closing(rt.crm.store.connect()) as conn:
        return [tuple(r) for r in conn.execute(sql, args).fetchall()]


def now_utc():
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.mark.parametrize("start", ["home"])
def test_task1_plain_message_sol_and_agents_off(menv, world, monkeypatch, start):
    client, _agency, _actor, c, rt = world
    monkeypatch.delenv("GAMBIT_AI_REPLIES", raising=False)
    monkeypatch.delenv("GAMBIT_AI_AGENTS", raising=False)
    approved_number(world)
    conv = texted_in(world, body="Need a plumber today")
    walk = home_of(menv, client, c)
    assert "Need a plumber today" in walk.html
    first = next(n for n in parse(walk.html).descendants() if "ui-row" in n.classes)   # the first Needs you row
    assert "Need a plumber today" in plain_text(first)
    walk.link("Answer")
    assert walk.url == f"/agency/c/{c}/inbox/{conv}"
    walk.submit("Send text", body="On our way")
    assert walk.presses == 2 and walk.presses <= 3
    assert rows(rt, "SELECT m.body FROM outbox o JOIN messages m ON m.id = o.message_id WHERE o.kind = 'message'")         == [("On our way",)]


def test_task1_draft_from_home(menv, world, monkeypatch):
    client, agency, actor, c, rt = world
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    approved_number(world)
    ai_replies.set_settings(menv.svc, actor, agency, c, mode="suggest", texts=True, chat=True, knows="", tone="")
    plug_in(rt, FakeSdk(answer("Hi {first_name}, we can come Tuesday.")))
    conv = texted_in(world, body="Can you come this week?")
    ai_replies.run_due(rt.msg)
    walk = home_of(menv, client, c)
    walk.link("Check and send")
    assert walk.url == f"/agency/c/{c}/inbox/{conv}"
    assert 'id="draft"' in walk.html and 'id="reply"' in walk.html
    walk.submit("Send")
    assert walk.presses == 2 and walk.presses <= 3
    assert rows(rt, "SELECT status FROM ai_reply_jobs") == [("sent",)]


def test_task1_anchors_on_the_conversation_page(menv, world, monkeypatch):
    client, agency, actor, c, rt = world
    approved_number(world)
    conv = texted_in(world, body="Need a plumber")
    walk = home_of(menv, client, c)
    hrefs_ = [h for h in _hrefs(walk.html) if f"/inbox/{conv}" in h]
    assert hrefs_ == [f"/agency/c/{c}/inbox/{conv}#reply"]
    assert 'id="reply"' in walk.link("Answer").html
    ui.sol_suggestion(menv.svc, agency, c, conv)
    home = home_of(menv, client, c)
    assert [h for h in _hrefs(home.html) if f"/inbox/{conv}" in h] == [f"/agency/c/{c}/inbox/{conv}#draft"]
    assert 'id="draft"' in home.link("Check and send").html


def _hrefs(html):
    from ui_helpers import hrefs
    return hrefs(html, within="body")


def test_task1_agent_draft_from_home(menv, world, monkeypatch):
    client, agency, actor, c, rt = world
    approved_number(world)
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    draft = ui.agent_draft(menv.svc, rt.msg, actor, agency, c, ann, monkeypatch)
    walk = home_of(menv, client, c)
    walk.link("Check and send")
    walk.submit("Send")
    assert walk.presses == 2 and walk.presses <= 3
    assert rows(rt, "SELECT status FROM agent_jobs WHERE id = ?", draft["id"]) == [("sent",)]


def test_task2a_calendar_from_home(menv, world):
    client, agency, actor, c, _rt = world
    today_person = menv.svc.create_contact(actor, agency, c, first_name="Tess", last_name="Today", phone="+15595550102")
    tomorrow_person = menv.svc.create_contact(actor, agency, c, first_name="Tom", last_name="Tomorrow", phone="+15595550103")
    ui.appointment(menv.svc, agency, c, today_person, (now_utc() + timedelta(hours=1)).isoformat(timespec="seconds"))
    ui.appointment(menv.svc, agency, c, tomorrow_person, (now_utc() + timedelta(hours=25)).isoformat(timespec="seconds"))
    walk = home_of(menv, client, c).link("Calendar")
    assert walk.presses == 1 and walk.presses <= 3
    text = visible_text(walk.html)
    assert "Tess Today" in text and "Tom Tomorrow" in text


def test_task3a_add_customer_from_home(menv, world):
    client, _agency, _actor, c, rt = world
    walk = home_of(menv, client, c).link("Customers")
    walk.submit("Add", first_name="Dana", last_name="Reyes")
    assert walk.presses == 2 and walk.presses <= 3
    assert rows(rt, "SELECT first_name, last_name FROM contacts WHERE client_id = ?", c) == [("Dana", "Reyes")]


def test_task3b_find_customer_from_home(menv, world):
    client, _agency, actor, c, _rt = world
    for first, last in (("Dana", "Reyes"), ("Eli", "Stone")):
        menv.svc.create_contact(actor, world[1], c, first_name=first, last_name=last)
    walk = home_of(menv, client, c).link("Customers")
    walk.submit("Filter", q="Reyes")
    text = visible_text(walk.html)
    assert "Dana Reyes" in text and "Eli Stone" not in text
    walk.link("Dana Reyes")
    assert walk.presses == 3 and walk.presses <= 3
    assert "/contacts/" in walk.url and 'value="Dana"' in walk.html


def test_task5b_who_paid_from_home(menv, world):
    client, agency, _actor, c, _rt = world
    ui.invoice(menv.svc, agency, c, 1001, 24900, "paid", "2026-01-02")
    walk = home_of(menv, client, c).link("Money")
    assert walk.presses == 1 and walk.presses <= 3
    assert "Paid" in visible_text(walk.html)


def test_task6b_what_is_left_from_home(menv, world):
    client, _agency, _actor, c, _rt = world
    walk = home_of(menv, client, c)
    assert walk.presses == 0
    import re
    assert re.search(r"\d+ of \d+ done", visible_text(walk.html))


def test_task7_this_month_from_home(menv, world):
    client, _agency, _actor, c, _rt = world
    walk = home_of(menv, client, c)
    assert walk.presses == 0
    text = visible_text(walk.html)
    for word in ("This month", "Leads", "Booked", "Paid", "Reviews asked"):
        assert word in text

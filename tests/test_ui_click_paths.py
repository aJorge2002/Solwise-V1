"""Click paths from the client Home (UI revamp phase 1, task 1.16) and from Today (phase 2, task 2.13; spec section 15).
Each test walks real clicks with `ClickPath` and counts the presses. Demo messaging, fakes only. Phone counts equal
desktop: the same HTML, and the bottom bar is CSS only."""

from __future__ import annotations

import re
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
import ui_support as ui
from flask import url_for
from test_agency_web import AgencyEnv
from test_ai_replies import FakeSdk, answer
from test_ai_replies_web import plug_in
from test_messaging_web import approved_number, texted_in
from ui_helpers import ClickPath, card_of, find_main, parse, plain_text, rows_in, visible_text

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


def today_of(client) -> ClickPath:
    walk = ClickPath(client).start("/agency")
    assert walk.url == "/agency"   # two clients, so Today is not skipped (R2)
    return walk


def second_client(menv, world) -> int:
    """F19: the second client sorts after Valley Plumbing, so the first match is always Valley Plumbing's."""
    _client, agency, actor, _c, _rt = world
    return menv.svc.create_client(actor, agency, name="Westside Dental")


def send_word(html: str, where: str = "reply") -> str:
    """3a: the draft card and the reply form say "Send to <their name>"; the one button in that card."""
    from ui_helpers import forms, parse
    card = next(n for n in parse(html).descendants() if n.attrs.get("id") == where)
    words = [b.words for f in card.descendants() if f.tag == "form" for b in _buttons(f) if b.words.startswith("Send to ")]
    assert len(words) == 1, words
    return words[0]


def _buttons(node):
    from ui_helpers import form_of
    return form_of(node).buttons


def rows(rt, sql, *args):
    with closing(rt.crm.store.connect()) as conn:
        return [tuple(r) for r in conn.execute(sql, args).fetchall()]


def now_utc():
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.mark.parametrize("start", ["home", "today"])
def test_task1_plain_message_sol_and_agents_off(menv, world, monkeypatch, start):
    client, _agency, _actor, c, rt = world
    monkeypatch.delenv("GAMBIT_AI_REPLIES", raising=False)
    monkeypatch.delenv("GAMBIT_AI_AGENTS", raising=False)
    second_client(menv, world)
    approved_number(world)
    conv = texted_in(world, body="Need a plumber today")
    walk = home_of(menv, client, c) if start == "home" else today_of(client)
    assert "Need a plumber today" in walk.html
    first = rows_in(card_of(walk.html, "Needs you"))[0]
    assert "Need a plumber today" in plain_text(first)
    walk.link("Answer")
    assert walk.url == f"/agency/c/{c}/inbox/{conv}"
    walk.submit(send_word(walk.html), within="#reply", body="On our way")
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
    walk.submit(send_word(walk.html, "draft"), within="#draft")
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
    assert "Calendar" in text and "Book a time" in text   # 3b: the page's words (spec 8.7)


def test_task2b_book_a_time_from_home(menv, world):
    """3b (spec 8.7, 15): Home > Calendar > a time button, 2 presses, with a booking type and a free person."""
    from test_ui_calendar import bookable
    client, _agency, _actor, c, rt = world
    bookable(menv, world)
    walk = home_of(menv, client, c).link("Calendar")
    times = next(n for n in parse(walk.html).descendants() if "ui-times" in (n.attrs.get("class") or "").split())
    first = next(plain_text(b) for b in times.descendants() if b.tag == "button")
    walk.submit(first, name="Ann Lee", email="ann@x.example")
    assert walk.presses == 2 and walk.presses <= 3
    assert walk.url == f"/agency/c/{c}/appointments" and "Booked Ann Lee for " in walk.html
    assert rows(rt, "SELECT COUNT(*) FROM appointments WHERE client_id = ?", c) == [(1,)]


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


def test_task5a_send_an_invoice_from_home(menv, world):
    """3d (spec 15): Money tile > Send now > Yes, send: 3 presses."""
    client, agency, _actor, c, rt = world
    walk = home_of(menv, client, c).link("Money")
    walk.submit("Send now", title="Repair", to_email="ann@x.example", desc_1="Leak repair", qty_1="1", unit_1="249")
    assert "?confirm=send" in walk.url or "Yes, send" in walk.html
    walk.submit("Yes, send")
    assert walk.presses == 3 and walk.presses <= 3
    assert rows(rt, "SELECT status, to_email FROM invoices") == [("sent", "ann@x.example")]


def _ai_agents_step(walk, c):
    """The Set up page's AI agents step: "Set up" when no agent yet, else "Open" (3e: steps carry an id)."""
    words = "Open" if "Open" in plain_text(next(n for n in parse(walk.html).descendants()
                                                 if n.attrs.get("id") == "stepagents")) else "Set up"
    walk.link(words, within="#stepagents")
    assert walk.url == f"/agency/c/{c}/ai-agents"
    return walk


def test_task4a_make_an_agent_from_a_job_card(menv, world, monkeypatch):
    """3e (spec 15): Home > Set up > AI agents step > Start: 3 presses."""
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    client, agency, actor, c, rt = world
    walk = home_of(menv, client, c).link("Set up", within="frame")
    _ai_agents_step(walk, c)
    walk.submit("Start", within="#jobnew_leads")
    assert walk.presses == 3 and walk.presses <= 3
    assert rows(rt, "SELECT name, active FROM workflows WHERE client_id = ?", c) == [("Answer new leads", 1)]


def test_task4b_turn_an_agent_off(menv, world, monkeypatch):
    """3e (spec 15): Home > Set up > AI agents step > Turn off: 3 presses."""
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    client, agency, actor, c, rt = world
    from gambit.automations import agents
    agents.start_agent(menv.svc, actor, agency, c, "new_leads")
    walk = home_of(menv, client, c).link("Set up", within="frame")
    _ai_agents_step(walk, c)
    walk.submit("Turn off")
    assert walk.presses == 3 and walk.presses <= 3
    assert rows(rt, "SELECT active FROM workflows WHERE client_id = ?", c) == [(0,)]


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


# ---------------------------------------------------------------- phase 2 (task 2.13): from Today


def test_task1_draft_from_today(menv, world, monkeypatch):
    client, agency, actor, c, rt = world
    second_client(menv, world)
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    approved_number(world)
    ai_replies.set_settings(menv.svc, actor, agency, c, mode="suggest", texts=True, chat=True, knows="", tone="")
    plug_in(rt, FakeSdk(answer("Hi {first_name}, we can come Tuesday.")))
    conv = texted_in(world, body="Can you come this week?")
    ai_replies.run_due(rt.msg)
    walk = today_of(client).link("Check and send")
    assert walk.url == f"/agency/c/{c}/inbox/{conv}" and 'id="draft"' in walk.html
    walk.submit(send_word(walk.html, "draft"), within="#draft")
    assert walk.presses == 2 and walk.presses <= 3
    assert rows(rt, "SELECT status FROM ai_reply_jobs") == [("sent",)]


def test_task1_agent_draft_from_today(menv, world, monkeypatch):
    client, agency, actor, c, rt = world
    second_client(menv, world)
    approved_number(world)
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    draft = ui.agent_draft(menv.svc, rt.msg, actor, agency, c, ann, monkeypatch)
    walk = today_of(client).link("Check and send")
    walk.submit("Send")
    assert walk.presses == 2 and walk.presses <= 3
    assert rows(rt, "SELECT status FROM agent_jobs WHERE id = ?", draft["id"]) == [("sent",)]


def test_task2a_calendar_from_today(menv, world):
    client, agency, actor, c, _rt = world
    second_client(menv, world)
    tess = menv.svc.create_contact(actor, agency, c, first_name="Tess", last_name="Today", phone="+15595550102")
    ui.appointment(menv.svc, agency, c, tess, (now_utc() + timedelta(hours=1)).isoformat(timespec="seconds"))
    walk = today_of(client).link("Valley Plumbing")
    assert walk.url == f"/agency/c/{c}"
    walk.link("Calendar")
    assert walk.presses == 2 and walk.presses <= 3
    assert "Tess Today" in visible_text(walk.html)


def test_task3a_add_customer_from_today(menv, world):
    client, _agency, _actor, c, rt = world
    second_client(menv, world)
    walk = today_of(client).link("Valley Plumbing").link("Customers")
    walk.submit("Add", first_name="Ann")
    assert walk.presses == 3 and walk.presses <= 3
    assert rows(rt, "SELECT first_name FROM contacts WHERE client_id = ?", c) == [("Ann",)]


def test_task3b_find_customer_from_today(menv, world):
    client, agency, actor, c, _rt = world
    other = second_client(menv, world)
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee")
    menv.svc.create_contact(actor, agency, other, first_name="Bob", last_name="Lee")
    walk = today_of(client).submit("Find", q="Ann Lee")
    assert walk.url == "/agency/find"
    walk.link("Open")   # the one result
    assert walk.url == f"/agency/c/{c}/contacts/{ann}" and walk.presses == 2


def test_task5b_who_paid_from_today(menv, world):
    client, agency, _actor, c, _rt = world
    second_client(menv, world)
    ui.invoice(menv.svc, agency, c, 1001, 24900, "paid", "2026-01-02")
    walk = today_of(client).link("Money")
    assert walk.presses == 1 and walk.url == f"/agency/c/{c}/billing"
    paid = [r for r in parse(walk.html).descendants() if r.tag == "li" and "ui-row" in (r.attrs.get("class") or "")
            and "$249" in plain_text(r)]   # 3d: invoices are rows now
    assert len(paid) == 1 and "Paid" in plain_text(paid[0])


def test_task6a_new_client_from_today(menv, world):
    client, *_ = world
    second_client(menv, world)
    walk = today_of(client).link("Add a client")
    walk.submit("Add", name="New Co")
    assert walk.presses == 2 and walk.presses <= 3
    assert walk.url.endswith("/setup") and walk.url.startswith("/agency/c/")


def test_task6a_new_client_from_home(menv, world):
    client, _agency, _actor, c, _rt = world
    walk = home_of(menv, client, c).open("Valley Plumbing", within="frame").link("Add a client")
    walk.submit("Add", name="New Co")
    assert walk.presses == 3 and walk.presses <= 3
    assert walk.url.endswith("/setup") and walk.url != f"/agency/c/{c}/setup"


def test_task6b_what_is_left_from_today(menv, world):
    client, _agency, _actor, c, _rt = world
    second_client(menv, world)
    walk = today_of(client)
    assert walk.presses == 0
    row = next(n for n in parse(walk.html).descendants()
               if "ui-client-row" in n.classes and "Valley Plumbing" in plain_text(n))
    assert re.search(r"\d+ set up steps? left", plain_text(row))
    walk.link("Set up")
    assert walk.presses == 1 and walk.url == f"/agency/c/{c}/setup"
    assert [n for n in find_main(parse(walk.html)).descendants() if "ui-step" in n.classes]


def test_task6b_what_is_left_from_home_tab(menv, world):
    client, _agency, _actor, c, _rt = world
    walk = home_of(menv, client, c)
    assert walk.presses == 0
    assert re.search(r"\d+ of \d+ done", visible_text(walk.html))
    tab = next(n for n in parse(walk.html).descendants() if n.tag == "a" and "ui-tab" in n.classes
               and (n.attrs.get("aria-label") or plain_text(n)).startswith("Set up"))
    assert re.fullmatch(r"Set up, \d+ left", tab.attrs.get("aria-label") or plain_text(tab))


def test_task7_this_month_from_today(menv, world):
    client, _agency, _actor, c, _rt = world
    second_client(menv, world)
    walk = today_of(client).link("Valley Plumbing")
    assert walk.presses == 1 and walk.url == f"/agency/c/{c}"
    text = visible_text(walk.html)
    for word in ("This month", "Leads", "Booked", "Paid", "Reviews asked"):
        assert word in text

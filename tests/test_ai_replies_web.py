"""Sol answers texts and chats, the pages (2026-11-24): the owner's settings page per client, Sol's suggestions on the
conversation page (Send as written or edited, Dismiss), Sol's own messages marked as Sol's, and the app wiring the
worker's Claude client and AI ledger. Fakes only (demo messaging, a fake Claude SDK)."""

from __future__ import annotations

import re

import pytest
from test_agency_web import AgencyEnv, text
from test_ai_replies import ENV, FakeLedger, FakeSdk, answer
from test_messaging_web import approved_number, post, staff_client, texted_in

from gambit.messaging import ai_replies


@pytest.fixture
def env(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    rt = env.app.config["MESSAGING_RUNTIME"]
    return client, agency, actor, c, rt


def plug_in(rt, sdk):
    ledger = FakeLedger()
    ai_replies.configure(rt.msg, client=ai_replies.client_from_env(ENV, sdk=sdk), ledger=ledger, limits=object(),
                         capture=None)
    return ledger


def no_dashes(page: str) -> None:
    assert not re.search(r"\w — \w|\w – \w|\s-\s", page)


def test_settings_page_saves_and_shows_the_server_switch(env, world, monkeypatch):
    client, agency, actor, c, _rt = world
    page = text(client.get(f"/agency/c/{c}/sol-replies"))
    assert "Sol answers" in page and "Off" in page
    no_dashes(page)
    got = post(client, env, f"/agency/c/{c}/sol-replies", mode="suggest", texts="1", chat="1",
               knows="Drain cleaning $149. Fresno only.", tone="Warm and short.")
    assert got.status_code == 302
    saved = ai_replies.get_settings(env.svc, actor, agency, c)
    assert saved["mode"] == "suggest" and saved["texts"] == 1 and saved["chat"] == 1 and "Fresno" in saved["knows"]
    assert "Drain cleaning" in text(client.get(f"/agency/c/{c}/sol-replies"))
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "")
    assert "switched off on this server" in text(client.get(f"/agency/c/{c}/sol-replies"))


def test_settings_page_checks_what_it_is_given(env, world):
    client, agency, actor, c, _rt = world
    post(client, env, f"/agency/c/{c}/sol-replies", mode="loud", knows="", tone="")
    assert ai_replies.get_settings(env.svc, actor, agency, c)["mode"] == "off"


def test_staff_get_404_on_settings_and_posts_need_csrf(env, world):
    client, agency, actor, c, _rt = world
    sam = staff_client(env, agency)
    assert sam.get(f"/agency/c/{c}/sol-replies").status_code == 404
    assert post(sam, env, f"/agency/c/{c}/sol-replies", mode="answer").status_code == 404
    assert client.post(f"/agency/c/{c}/sol-replies", data={"mode": "answer"}).status_code in (400, 403)
    assert ai_replies.get_settings(env.svc, actor, agency, c)["mode"] == "off"


def test_nav_links_to_sol_answers_for_owners(env, world):
    client, _agency, _actor, c, _rt = world
    # R20 (UI revamp 2.7): the old menu is gone; the link lives on Client More
    assert f"/agency/c/{c}/sol-replies" in client.get(f"/agency/c/{c}/more").get_data(as_text=True)


def test_suggestion_shows_and_a_member_sends_it_edited(env, world):
    client, agency, actor, c, rt = world
    approved_number(world)
    ai_replies.set_settings(env.svc, actor, agency, c, mode="suggest", texts=True, chat=True, knows="Fresno only.", tone="")
    plug_in(rt, FakeSdk(answer("Hi {first_name}, we can come Tuesday.")))
    conv = texted_in(world, body="Can you come this week?")
    ai_replies.run_due(rt.msg)
    page = text(client.get(f"/agency/c/{c}/inbox/{conv}"))
    assert "Sol wrote this reply" in page and "we can come Tuesday" in page   # R20 (3a): was "Sol suggests"
    no_dashes(page)
    [job] = ai_replies.suggestions(env.svc, actor, agency, c, conv)
    got = post(client, env, f"/agency/c/{c}/inbox/{conv}/sol/{job['id']}", op="send", body="We can come Tuesday at 9.")
    assert got.status_code == 302
    with rt.crm.store.connect() as conn:
        assert conn.execute("SELECT body FROM messages WHERE direction = 'out'").fetchone()[0] == "We can come Tuesday at 9."
        assert conn.execute("SELECT status FROM ai_reply_jobs").fetchone()[0] == "sent"
    assert "Sol wrote this reply" not in text(client.get(f"/agency/c/{c}/inbox/{conv}"))


def test_a_member_dismisses_a_suggestion(env, world):
    client, agency, actor, c, rt = world
    approved_number(world)
    ai_replies.set_settings(env.svc, actor, agency, c, mode="suggest", texts=True, chat=True, knows="", tone="")
    plug_in(rt, FakeSdk())
    conv = texted_in(world)
    ai_replies.run_due(rt.msg)
    [job] = ai_replies.suggestions(env.svc, actor, agency, c, conv)
    assert post(client, env, f"/agency/c/{c}/inbox/{conv}/sol/{job['id']}", op="dismiss").status_code == 302
    assert ai_replies.suggestions(env.svc, actor, agency, c, conv) == []
    again = post(client, env, f"/agency/c/{c}/inbox/{conv}/sol/{job['id']}", op="dismiss")
    assert again.status_code == 302   # already handled: a plain notice, not an error page


def test_another_clients_suggestion_is_404(env, world):
    client, agency, actor, c, rt = world
    approved_number(world)
    ai_replies.set_settings(env.svc, actor, agency, c, mode="suggest", texts=True, chat=True, knows="", tone="")
    plug_in(rt, FakeSdk())
    conv = texted_in(world)
    ai_replies.run_due(rt.msg)
    [job] = ai_replies.suggestions(env.svc, actor, agency, c, conv)
    other = env.svc.create_client(actor, agency, name="Other Co", address="2 Main St, Fresno, CA 93721")
    assert post(client, env, f"/agency/c/{other}/inbox/{conv}/sol/{job['id']}", op="dismiss").status_code == 404


def test_sols_own_answers_are_marked_in_the_conversation(env, world):
    client, agency, actor, c, rt = world
    approved_number(world)
    ai_replies.set_settings(env.svc, actor, agency, c, mode="answer", texts=True, chat=True, knows="", tone="")
    plug_in(rt, FakeSdk(answer("Hi {first_name}, yes we can.")))
    conv = texted_in(world)
    ai_replies.run_due(rt.msg)
    page = text(client.get(f"/agency/c/{c}/inbox/{conv}"))
    assert "yes we can" in page and "sent by Sol" in page   # R20 (3a): was "Sent by Sol"


def test_the_app_wires_the_worker_to_claude_and_the_ledger(env):
    setup = getattr(env.app.config["MESSAGING_RUNTIME"].msg, "_ai_replies", None)
    assert setup is not None and setup.ledger is not None and setup.capture is not None

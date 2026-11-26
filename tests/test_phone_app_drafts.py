"""UI revamp phase 4 (spec 9.4): a client login decides its own business's waiting drafts from the phone app, with the
narrow `draft.decide` permission. Fakes only; no network."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest
from test_client_app import env, world  # noqa: F401  (fixtures)
from test_agency_web import text
from ui_support import agent_draft, conversation_of, sol_suggestion

from gambit.crm import access
from gambit.crm.access import AGENT_NEVER, ROLE_ACTIONS, Actor
from gambit.web.agency_routes import AGENT_CHOICES
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.messaging import ai_replies, drafts

SIX = {"message.read", "message.send", "appointment.update", "note.create", "contact.create", "contact.update"}
STAFF_TODAY = {"client.update", "client.set_phase", "checklist.update", "contact.create", "contact.update", "contact.archive",
               "contact.bulk_update", "contact.import", "tag.create", "tag.update", "tag.delete", "tag.assign", "field.create",
               "field.update", "field.delete", "field.set_value", "note.create", "consent.record", "template.apply",
               "activity.read", "message.send", "message.read", "appointment.update", "pipeline.update", "workflow.enroll"}


def test_6_snapshot_of_the_roles():
    assert set(ROLE_ACTIONS["client"]) == SIX | {"draft.decide"}
    assert set(ROLE_ACTIONS["staff"]) == STAFF_TODAY
    assert "draft.decide" in AGENT_NEVER and "draft.decide" not in AGENT_CHOICES


def test_11_agents_can_never_hold_draft_decide(tmp_path):
    from agency_support import Clock, make_service, setup_two_agencies
    svc = make_service(tmp_path, Clock())
    a, _b, owner, _ = setup_two_agencies(svc)
    with pytest.raises(Invalid):
        svc.register_agent(owner, a, name="x", purpose="", allowed_actions=["draft.decide"])
    bot = svc.register_agent(owner, a, name="y", purpose="", allowed_actions=["note.create"])
    with pytest.raises(Invalid):
        svc.update_agent(owner, a, bot, allowed_actions=["draft.decide"])


def pat_actor(env):
    with closing(env.svc.store.connect()) as conn:
        uid = conn.execute("SELECT user_id FROM members WHERE email = 'pat@valley.example'").fetchone()[0]
    return Actor.user(uid)


def set_mode(rt, client_id, mode):
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO ai_reply_settings (client_id, agency_id, mode, texts, chat, knows, tone, updated_at) "
                     "SELECT id, agency_id, ?, 1, 1, '', '', 'n' FROM client_accounts WHERE id = ? ON CONFLICT(client_id) "
                     "DO UPDATE SET mode = excluded.mode", (mode, client_id))


def contact_of(rt, conv):
    with closing(rt.crm.store.connect()) as conn:
        return conn.execute("SELECT contact_id FROM conversations WHERE id = ?", (conv,)).fetchone()[0]


def csrf(env, client):
    with client.session_transaction() as s:
        return s["csrf"]


def test_1_client_sends_its_own_sol_draft(env, world):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "suggest")
    from test_messaging_web import approved_number
    approved_number((None, agency, owner, c, rt))
    with rt.crm.transaction() as conn:   # Ann texted first, so a reply may go
        rt.msg.record_inbound(conn, agency_id=agency, client_id=c, contact_id=contact_of(rt, conv), channel="sms",
                              body="Are you free?", provider_id="SMann1", at=rt.msg.now())
    job = sol_suggestion(rt.crm, agency, c, conv, "Yes, we can come at 3.")
    pat.get(f"/app/c/{c}")
    response = pat.post(f"/app/c/{c}/drafts/sol/{job}", data={"csrf": csrf(env, pat), "op": "send", "body": "Yes, we can come at 3."})
    assert response.status_code == 302
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT status FROM ai_reply_jobs WHERE id = ?", (job,)).fetchone()[0] == "sent"


def test_4_sol_draft_in_answer_mode_is_404_and_unchanged(env, world):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "answer")
    job = sol_suggestion(rt.crm, agency, c, conv)
    pat.get(f"/app/c/{c}")
    assert pat.post(f"/app/c/{c}/drafts/sol/{job}", data={"csrf": csrf(env, pat), "op": "send", "body": "x"}).status_code == 404
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT status FROM ai_reply_jobs WHERE id = ?", (job,)).fetchone()[0] == "suggested"


def test_3_another_business_is_404(env, world):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, other, "suggest")
    bo = env.svc.create_contact(owner, agency, other, first_name="Bo", phone="559-555-0199")
    with rt.crm.transaction() as conn:
        oconv = rt.msg.conversation_for(conn, agency, other, bo)
    job = sol_suggestion(rt.crm, agency, other, oconv)
    pat.get(f"/app/c/{c}")
    assert pat.post(f"/app/c/{other}/drafts/sol/{job}", data={"csrf": csrf(env, pat), "op": "send", "body": "x"}).status_code == 404
    assert pat.post(f"/app/c/{c}/drafts/sol/{job}", data={"csrf": csrf(env, pat), "op": "send", "body": "x"}).status_code == 404


def test_2_and_12_client_skips_an_agent_draft_and_empty_body_is_refused(env, world, monkeypatch):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    draft = agent_draft(rt.crm, rt.msg, owner, agency, c, contact_of(rt, conv), monkeypatch)
    pat.get(f"/app/c/{c}")
    pat.post(f"/app/c/{c}/drafts/agent/{draft['id']}", data={"csrf": csrf(env, pat), "op": "send", "body": "  "})
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT status FROM agent_jobs WHERE id = ?", (draft["id"],)).fetchone()[0] == "draft"
        before = conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    assert "Write a message first." in text(pat.get(f"/app/c/{c}"))
    pat.post(f"/app/c/{c}/drafts/agent/{draft['id']}", data={"csrf": csrf(env, pat), "op": "skip"})
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT status FROM agent_jobs WHERE id = ?", (draft["id"],)).fetchone()[0] == "skipped"
        assert conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == before


def test_4b_agent_draft_whose_step_sends_by_itself_is_404(env, world, monkeypatch):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    draft = agent_draft(rt.crm, rt.msg, owner, agency, c, contact_of(rt, conv), monkeypatch)
    with rt.crm.transaction() as conn:
        conn.execute("UPDATE workflows SET active = 0 WHERE id = ?", (draft["workflow_id"],))
    pat.get(f"/app/c/{c}")
    assert pat.post(f"/app/c/{c}/drafts/agent/{draft['id']}", data={"csrf": csrf(env, pat), "op": "skip"}).status_code == 404


def test_5_without_draft_decide_the_service_refuses(env, world, monkeypatch):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "suggest")
    job = sol_suggestion(rt.crm, agency, c, conv)
    monkeypatch.setitem(access.ROLE_ACTIONS, "client", frozenset(SIX))
    with pytest.raises(Forbidden):
        ai_replies.send_suggestion(rt.msg, pat_actor(env), agency, c, job, "Hello there.")


def test_8_csrf_and_origin(env, world):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "suggest")
    job = sol_suggestion(rt.crm, agency, c, conv)
    assert pat.post(f"/app/c/{c}/drafts/sol/{job}", data={"op": "send", "body": "x"}).status_code in (400, 403)
    pat.get(f"/app/c/{c}")
    assert pat.post(f"/app/c/{c}/drafts/sol/{job}", data={"csrf": csrf(env, pat), "op": "send", "body": "x"},
                    headers={"Origin": "https://evil.example"}).status_code in (400, 403)


def test_for_app_lists_both_kinds_for_the_client(env, world, monkeypatch):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "suggest")
    sol_suggestion(rt.crm, agency, c, conv, "Yes, we do drains.")
    found = drafts.for_app(rt.crm, pat_actor(env), agency, c)
    assert [d["kind"] for d in found] == ["sol"] and found[0]["text"] == "Yes, we do drains." and found[0]["first_name"] == "Ann"


def test_home_shows_okay_to_send_new_messages_and_today(env, world):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "suggest")
    sol_suggestion(rt.crm, agency, c, conv, "Yes, we do drains.")
    html = text(pat.get(f"/app/c/{c}"))
    assert "Okay to send?" in html and "To Ann" in html and "Yes, we do drains." in html
    assert "New messages" in html and "Today" in html and "No jobs today." in html
    tabs = html.split('aria-label="App"', 1)[1]
    assert "Home" in tabs and "Messages" in tabs and "Jobs" in tabs
    inbox = text(pat.get(f"/app/c/{c}/inbox"))
    assert "Can you come today?" in inbox or "Ann" in inbox
    assert "phone_app.css" not in html and "ui.css" in html


def test_13_a_draft_sent_at_10_pm_says_when_it_goes_out():
    from gambit.web.client_app import _sent_words
    # 10 pm in Los Angeles is 06:00 UTC; the queue holds it until 8:00 am local (16:00 UTC)
    assert _sent_words("2026-11-27T16:00:00", "2026-11-27T06:00:00", "America/Los_Angeles") == \
        "Okay. It goes out at 8:00 am."
    assert _sent_words("2026-11-27T06:00:30", "2026-11-27T06:00:00", "America/Los_Angeles") == "Sent."
    assert _sent_words(None, "2026-11-27T06:00:00", "UTC") == "Sent."


def test_path_8_from_home_drafts_are_one_press_away(env, world):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "suggest")
    sol_suggestion(rt.crm, agency, c, conv, "Yes, we do drains.")
    html = text(pat.get(f"/app/c/{c}"))
    assert html.index("Okay to send?") < html.index('name="op" value="send"><span>Send</span>')   # 8b: Home, then Send
    assert html.index("New messages") < html.index("Today")   # 8a and 8c: on Home, no press


# ---- phase 4 review fixes (2026-11-26)
def test_review_i1_a_decided_draft_says_so_not_404(env, world):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "suggest")
    job = sol_suggestion(rt.crm, agency, c, conv)
    pat.get(f"/app/c/{c}")
    pat.post(f"/app/c/{c}/drafts/sol/{job}", data={"csrf": csrf(env, pat), "op": "skip"})
    again = pat.post(f"/app/c/{c}/drafts/sol/{job}", data={"csrf": csrf(env, pat), "op": "skip"})
    assert again.status_code == 302
    assert "This one was already sent or skipped." in text(pat.get(f"/app/c/{c}"))


def test_review_i2_the_time_uses_the_customers_zone():
    from gambit.web.client_app import _sent_words
    # a 212 (New York) customer of a Los Angeles business: held to 8:00 am New York = 13:00 UTC
    assert _sent_words("2026-11-27T13:00:00", "2026-11-27T04:00:00", "America/New_York") == "Okay. It goes out at 8:00 am."


def test_review_i3_dark_mode_ink_follows_the_accent():
    from gambit.web.client_app import _ink_for
    assert _ink_for("#1d4ed8") == "#ffffff" and _ink_for("#fde68a") == "#111827" and _ink_for("bad") == "#ffffff"


def test_review_m4_m5_today_uses_the_store_clock_and_survives_bad_times():
    from gambit.web.client_app import _local_day
    assert _local_day("America/Los_Angeles", "2026-11-27T06:00:00Z", now=None) == "2026-11-26"
    assert _local_day("America/Los_Angeles", "2026-11-26T22:00:00-08:00") == "2026-11-26"
    assert _local_day("America/Los_Angeles", "not a time") == ""
    assert _local_day("America/Los_Angeles", None, now="2026-11-27T06:00:00") == "2026-11-26"


def test_review_m6_m7_done_on_home_stays_home_and_the_conversation_shows_the_draft(env, world):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    set_mode(rt, c, "suggest")
    sol_suggestion(rt.crm, agency, c, conv, "Yes, we do drains.")
    html = text(pat.get(f"/app/c/{c}/inbox/{conv}"))
    assert "Okay to send?" in html and "Yes, we do drains." in html
    home = text(pat.get(f"/app/c/{c}"))
    assert 'name="back"' in home


def test_review_m7_an_agent_draft_sent_from_the_app_queues_once_and_says_when(env, world, monkeypatch):
    pat, agency, c, other, conv, owner = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    draft = agent_draft(rt.crm, rt.msg, owner, agency, c, contact_of(rt, conv), monkeypatch)
    pat.get(f"/app/c/{c}")
    pat.post(f"/app/c/{c}/drafts/agent/{draft['id']}", data={"csrf": csrf(env, pat), "op": "send"})   # no body: the stored text
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT status FROM agent_jobs WHERE id = ?", (draft["id"],)).fetchone()[0] == "sent"
        assert conn.execute("SELECT COUNT(*) FROM outbox WHERE idempotency_key LIKE 'wf:%'").fetchone()[0] == 1
    notice = text(pat.get(f"/app/c/{c}"))
    assert "Sent." in notice or "Okay. It goes out at" in notice

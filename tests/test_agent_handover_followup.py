"""When an agent hands a conversation to a person (owner, 2026-12-07: "both"): the customer gets a short holding reply
so they are not left in silence, and the team gets an email alert. Live: "send me the link to the site" was handed over
and the customer heard nothing."""

from __future__ import annotations

import json

from test_agent_skills import email_in, first_sent, listening, reply_turn, text_in  # noqa: F401
from test_agents import jobs, sent, w, written  # noqa: F401

from gambit.automations import agents

HOLD = "Thanks for your message. Someone from Valley Plumbing will get back to you shortly."


def notices(w):
    return [json.loads(r["payload"]) | {"key": r["idempotency_key"]} for r in
            w.rows("SELECT payload, idempotency_key FROM outbox WHERE kind = 'maintenance' AND channel = 'notify_email' "
                   "ORDER BY id")]


def holding(w):
    return [s for s in sent(w) if s["body"].startswith(HOLD)]


def summary_email(w, address="val@valleyplumbing.example"):
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO client_reporting (client_id, agency_id, summary_email, report_email, monthly, updated_at) "
                     "VALUES (?, ?, ?, '', 0, 'n')", (w.client, w.a, address))


def test_a_hand_over_sends_a_holding_text_on_the_channel_they_wrote(w):
    listening(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want the website link"))
    [hold] = holding(w)
    assert hold["channel"] == "sms" and "STOP" in hold["body"]   # a text keeps its opt out line


def test_a_hand_over_by_email_holds_by_email_in_their_thread(w):
    listening(w)
    w.sdk.replies.append(written(hand_over=True, hand_over_reason="They want the website link"))
    email_in(w, "Can you send the link to the site please?")
    agents.run_due(w.msg)
    [hold] = holding(w)
    assert hold["channel"] == "email" and hold["body"] == HOLD


def test_no_holding_reply_when_a_person_is_already_talking(w):
    _, contact = listening(w)
    text_in(w, "How much is it?")
    w.msg.queue(w.owner, w.a, w.client, contact, channel="sms", body="Hi Ann, Val here, I will call you.")
    agents.run_due(w.msg)
    assert jobs(w)[-1]["reason"] == "a person is talking with them"
    assert holding(w) == []


def test_no_holding_reply_from_an_approve_each_agent(w):
    first_sent(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want a refund"))
    assert holding(w) == []   # nothing goes out by itself from an agent a person approves


def test_no_holding_reply_or_alert_when_a_member_skips_the_reply(w):
    summary_email(w)
    first_sent(w)
    reply_turn(w, written(label="Interested"))
    [draft] = [j for j in jobs(w) if j["status"] == "draft"]
    agents.skip_draft(w.msg, w.owner, w.a, w.client, draft["id"])
    assert holding(w) == [] and notices(w) == []


def test_a_hand_over_alerts_the_team(w):
    summary_email(w)
    listening(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want the website link"))
    [alert] = notices(w)
    assert alert["to"] == "val@valleyplumbing.example"
    assert alert["subject"] == "Valley Plumbing: Ann Lee needs a person"
    assert "They want the website link" in alert["body"]
    conv = w.rows("SELECT id FROM conversations")[0]["id"]
    assert f"/agency/c/{w.client}/inbox/{conv}" in alert["body"]


def test_with_no_summary_email_the_agency_owner_is_alerted(w):
    listening(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want a refund"))
    owner = w.rows("SELECT email FROM members WHERE agency_id = ? AND role = 'owner' ORDER BY id", w.a)[0]["email"]
    assert [n["to"] for n in notices(w)] == [owner]


def test_an_approve_each_agent_still_alerts_the_team(w):
    summary_email(w)
    first_sent(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want a refund"))
    assert [n["to"] for n in notices(w)] == ["val@valleyplumbing.example"]

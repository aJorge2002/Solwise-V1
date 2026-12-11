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


# 2026-12-11 (owner): a text to the owner's own mobile when an agent hands over
def alert_numbers(w, phone="+18055550123", from_="+18885550100"):
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO agency_messaging (agency_id, updated_at) VALUES (?, 'n') ON CONFLICT(agency_id) DO NOTHING",
                     (w.a,))
        conn.execute("UPDATE agency_messaging SET alert_phone = ?, alert_from = ? WHERE agency_id = ?", (phone, from_, w.a))


def texts(w):
    return [dict(r) for r in w.rows("SELECT * FROM outbox WHERE kind = 'maintenance' AND channel = 'notify_text' ORDER BY id")]


def test_a_hand_over_texts_the_alert_phone_once(w):
    from gambit.messaging import notify
    alert_numbers(w)
    listening(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want a refund"))
    [row] = texts(w)
    payload = json.loads(row["payload"])
    conv = w.rows("SELECT id FROM conversations")[0]["id"]
    assert (payload["to"], payload["from"]) == ("+18055550123", "+18885550100")
    assert payload["body"].startswith("Solwise: Ann Lee (Valley Plumbing) needs a person.")
    assert f"/agency/c/{w.client}/inbox/{conv}" in payload["body"]
    assert "refund" not in payload["body"]   # the reason stays in the email, not on a lock screen
    with w.crm.transaction() as conn:   # asked again for the same job: still one text
        job = dict(conn.execute("SELECT * FROM agent_jobs WHERE status = 'skipped' ORDER BY id DESC").fetchone())
        notify.queue_text(conn, w.a, w.client, body="again", key=f"agent_handover:{job['id']}", now="2026-12-11 00:00:00")
    assert len(texts(w)) == 1
    with w.crm._reading() as conn:
        sid = notify.send_text(conn, row, w.msg)
    [call] = [c for c in w.msg.providers(w.a).twilio.calls if c[0] == "send_alert"]
    assert sid.startswith("SM") and call[1]["to"] == "+18055550123" and call[1]["from_"] == "+18885550100"
    assert w.rows("SELECT payload FROM outbox WHERE id = ?", row["id"])[0]["payload"] == "{}"


def test_no_text_without_both_numbers(w):
    alert_numbers(w, from_="")
    listening(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want a refund"))
    assert texts(w) == [] and len(notices(w)) == 1   # the email alert still goes


def test_a_text_registers_as_maintenance():
    from gambit.messaging import notify
    channels: dict = {}
    notify.register(channels)
    assert channels[notify.TEXT_CHANNEL] is notify.send_text


# 2026-12-11 (owner): or a free ntfy.sh push to the owner's phone
TOPIC = "solwise-test-topic-1234"


def alert_push(w, topic=TOPIC):
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO agency_messaging (agency_id, updated_at) VALUES (?, 'n') ON CONFLICT(agency_id) DO NOTHING",
                     (w.a,))
        conn.execute("UPDATE agency_messaging SET alert_push = ? WHERE agency_id = ?", (topic, w.a))


def pushes(w):
    return [dict(r) for r in w.rows("SELECT * FROM outbox WHERE kind = 'maintenance' AND channel = 'notify_push' ORDER BY id")]


def test_a_hand_over_pushes_to_the_topic_once_with_little_detail(w):
    from gambit.messaging import notify
    alert_push(w)
    listening(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want a refund"))
    [row] = pushes(w)
    payload = json.loads(row["payload"])
    conv = w.rows("SELECT id FROM conversations")[0]["id"]
    assert payload["topic"] == TOPIC
    assert payload["title"] == "Valley Plumbing: a person is needed"
    assert payload["body"] == "Ann needs a person. Tap to answer."   # first name only: no surname, phone or reason
    assert payload["link"].endswith(f"/agency/c/{w.client}/inbox/{conv}")
    with w.crm._reading() as conn:
        notify.send_push(conn, row, w.msg)
    [call] = [c for c in w.msg.providers(w.a).push.calls if c[0] == "send_push"]
    assert call[1]["topic"] == TOPIC and call[1]["link"] == payload["link"]
    assert w.rows("SELECT payload FROM outbox WHERE id = ?", row["id"])[0]["payload"] == "{}"
    assert texts(w) == []   # no Twilio numbers: no text queued


def test_no_push_without_a_topic(w):
    listening(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want a refund"))
    assert pushes(w) == []


def test_the_push_header_text_is_plain_ascii():
    from gambit.messaging.push import _ascii
    assert _ascii("Café Zoë: a person is needed") == "Caf Zo: a person is needed"
    assert _ascii("渋谷") == "Solwise"


def test_ntfy_is_an_allowed_host_and_registered():
    from gambit.messaging import http, notify
    assert http.host_allowed("ntfy.sh") and not http.host_allowed("evil.example")
    channels: dict = {}
    notify.register(channels)
    assert channels[notify.PUSH_CHANNEL] is notify.send_push

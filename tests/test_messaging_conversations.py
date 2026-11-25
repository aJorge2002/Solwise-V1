"""Conversations and queueing sends (project 2): consent at queue time, quiet hours for agents, status order."""

from __future__ import annotations

import pytest
from messaging_support import World

from gambit.crm.service import Invalid, NotFound, Queued


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_member_start_text_needs_opt_in(w):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with pytest.raises(Invalid) as err:
        w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Hi Ann")
    assert "opted in" in str(err.value)
    w.crm.record_consent(w.owner, w.a, w.client, ann, channel="sms", status="opted_in", source="form", evidence="Quote form")
    assert w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Hi Ann")


def test_reply_allowed_after_customer_texted(w):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with w.crm.transaction() as conn:
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=ann, channel="sms", body="Need a plumber",
                             provider_id="SMin1", at=w.clock())
    assert w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Sure, when?")


def test_email_start_allowed_for_unknown(w):
    w.ready_email()
    bo = w.contact(first_name="Bo", email="bo@x.com")
    assert w.msg.queue(w.owner, w.a, w.client, bo, channel="email", body="Hello", subject="Hi")


def test_channel_not_ready_refused(w):
    bo = w.contact(first_name="Bo", email="bo@x.com")
    with pytest.raises(Invalid) as err:
        w.msg.queue(w.owner, w.a, w.client, bo, channel="email", body="Hello", subject="Hi")
    assert "not verified" in str(err.value)


def test_member_reply_not_delayed_agent_reply_is(tmp_path):
    w = World(tmp_path, now="2026-11-24T06:00:00+00:00")   # 22:00 in Los Angeles
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with w.crm.transaction() as conn:
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=ann, channel="sms", body="Hi?",
                             provider_id="SMin1", at=w.clock())
    member_row = w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Hi!")
    bot = w.agent(["message.send"])
    agent_row = w.msg.queue(bot, w.a, w.client, ann, channel="sms", body="Hello from the bot")
    rows = {r["id"]: r for r in w.rows("SELECT id, send_after FROM outbox")}
    assert rows[member_row]["send_after"] == "2026-11-24T06:00:00"
    assert rows[agent_row]["send_after"] == "2026-11-24T16:00:00"


def test_agent_send_outside_24h_queued_for_approval(w):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    w.crm.record_consent(w.owner, w.a, w.client, ann, channel="sms", status="opted_in", source="form", evidence="Form")
    bot = w.agent(["message.send"])
    with pytest.raises(Queued):
        w.msg.queue(bot, w.a, w.client, ann, channel="sms", body="Special offer")


def test_status_never_moves_backwards_and_duplicate_ignored(w):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with w.crm.transaction() as conn:
        first = w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=ann, channel="sms", body="Hi",
                                     provider_id="SMdup", at=w.clock())
        again = w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=ann, channel="sms", body="Hi",
                                     provider_id="SMdup", at=w.clock())
    assert first == again and len(w.rows("SELECT id FROM messages WHERE direction = 'in'")) == 1
    queued = w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Reply")
    message_id = w.rows("SELECT message_id FROM outbox WHERE id = ?", queued)[0]["message_id"]
    with w.crm.transaction() as conn:
        conn.execute("UPDATE messages SET provider_id = 'SMout' WHERE id = ?", (message_id,))
        w.msg.update_status(conn, "SMout", "delivered", price_micro=8300)
        w.msg.update_status(conn, "SMout", "sent")
    row = w.rows("SELECT status, price_micro FROM messages WHERE id = ?", message_id)[0]
    assert row == {"status": "delivered", "price_micro": 8300}


def test_member_cannot_opt_in_after_stop(w):
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with w.crm.transaction() as conn:
        w.crm._write_consent(conn, "b", "twilio", w.a, w.client, ann, "sms", "opted_out", "stop", "STOP")
    with pytest.raises(Invalid):
        w.crm.record_consent(w.owner, w.a, w.client, ann, channel="sms", status="opted_in", source="phone", evidence="Said ok")


def test_other_agency_conversation_404(w):
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with w.crm.transaction() as conn:
        conv = w.msg.conversation_for(conn, w.a, w.client, ann)
    with pytest.raises(NotFound):
        w.msg.get_conversation(w.owner_b, w.b, w.client, conv)
    with pytest.raises(NotFound):
        w.msg.get_conversation(w.owner_b, w.a, w.client, conv)


def test_inbound_marks_unread_and_reading_clears(w):
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with w.crm.transaction() as conn:
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=ann, channel="sms", body="Hi",
                             provider_id="SM1", at=w.clock())
    assert w.msg.unread_clients(w.owner, w.a) == {w.client}
    [conv] = w.msg.list_conversations(w.owner, w.a, w.client)
    view = w.msg.get_conversation(w.owner, w.a, w.client, conv["id"])
    assert [m["body"] for m in view["items"]] == ["Hi"]
    assert w.msg.unread_clients(w.owner, w.a) == set()


def test_approved_agent_send_is_queued_with_its_text(w):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    w.crm.record_consent(w.owner, w.a, w.client, ann, channel="sms", status="opted_in", source="form", evidence="Form")
    bot = w.agent(["message.send"])
    with pytest.raises(Queued) as q:
        w.msg.queue(bot, w.a, w.client, ann, channel="sms", body="Your quote is ready")
    note = w.crm.decide_approval(w.owner, w.a, q.value.approval_id, approve=True)
    assert "queued" in note.lower()
    assert [r["body"] for r in w.rows("SELECT body FROM messages WHERE direction = 'out'")] == ["Your quote is ready"]


def _called(w, contact, at, sid):
    with w.crm.transaction() as conn:
        conv = w.msg.conversation_for(conn, w.a, w.client, contact)
        w.msg.touch_inbound(conn, conv, "call", at)
        conn.execute("INSERT INTO calls (agency_id, client_id, conversation_id, twilio_sid, from_number, to_number, "
                     "outcome, at) VALUES (?, ?, ?, ?, '+15595550101', '+15595550000', 'voicemail', ?)",
                     (w.a, w.client, conv, sid, at))


def test_member_may_text_a_caller_for_30_days_only(w):
    """Owner, 2026-11-22: members may text anyone who texted first, or who called in the last 30 days."""
    w.ready_sms()
    old = w.contact(first_name="Old", phone="559-555-0101")
    _called(w, old, "2026-10-23T17:00:00", "CAold")   # 31 days before the world's clock
    with pytest.raises(Invalid) as err:
        w.msg.queue(w.owner, w.a, w.client, old, channel="sms", body="Following up")
    assert "opted in" in str(err.value)
    recent = w.contact(first_name="New", phone="559-555-0102")
    _called(w, recent, "2026-10-25T18:00:00", "CAnew")   # 29 days before
    assert w.msg.queue(w.owner, w.a, w.client, recent, channel="sms", body="Following up")


def test_member_may_text_someone_who_texted_long_ago(w):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0103")
    with w.crm.transaction() as conn:
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=ann, channel="sms", body="Hi",
                             provider_id="SMold", at="2026-08-01T18:00:00")
    assert w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Still need help?")


def test_a_booking_or_form_counts_as_reaching_out(w):
    """Project 4/5: a customer who booked (within 30 days, for texts) or sent a form (for email) may get replies."""
    w.ready_sms()
    w.ready_email()
    ann = w.contact(first_name="Ann", phone="559-555-0104", email="ann@x.example")
    with w.crm.transaction() as conn:
        conv = w.msg.conversation_for(conn, w.a, w.client, ann)
        conn.execute("INSERT INTO appointments (agency_id, client_id, contact_id, title, start_utc, end_utc, manage_token, "
                     "created_at, updated_at) VALUES (?, ?, ?, 'Estimate', '2026-12-01T17:00:00', '2026-12-01T18:00:00', 't1', "
                     "'2026-11-23T17:00:00', 'now')", (w.a, w.client, ann))
        conn.execute("UPDATE conversations SET last_inbound_sms = '2026-11-23T17:00:00' WHERE id = ?", (conv,))
    assert w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="See you Tuesday")

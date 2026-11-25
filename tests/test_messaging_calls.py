"""Numbers and calls (project 2): buying, routing, missed calls to Retell, text-back rules, screening, recordings."""

from __future__ import annotations

import pytest
from messaging_support import World

from gambit.crm.service import Forbidden, Invalid, NotFound
from gambit.messaging import calls, numbers
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime

NUMBER = "+15595550000"
BUSINESS = "+15595559999"
RETELL = "+15595558888"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig.from_env({"GAMBIT_MESSAGING_MODE": "demo"}), world.crm, start_worker=False)
    world.msg = world.rt.msg
    world.twilio = world.rt.fake_twilio
    world.number_id = numbers.buy(world.rt, world.owner, world.a, world.client, NUMBER)
    numbers.update_routing(world.rt, world.owner, world.a, world.client, world.number_id, mode="forwarding",
                           business_phone="559-555-9999", ring_seconds=20, retell_number="559-555-8888",
                           textback="", recording=False, screening=True)
    return world


def voice(w, caller, **extra):
    return calls.handle_voice(w.rt, {"AccountSid": "ACfake", "CallSid": extra.pop("sid", "CA1"), "From": caller,
                                     "To": NUMBER, "CallStatus": "ringing", **extra})


def approve_sms(w):
    with w.crm.transaction() as conn:
        conn.execute("UPDATE messaging_accounts SET a2p_status = 'approved', messaging_service_sid = 'MGsvc' "
                     "WHERE client_id = ?", (w.client,))


def test_buy_sets_urls_and_fallback(w):
    [bought] = w.twilio.called("buy_number")
    assert bought["voice_url"].endswith("/hooks/twilio/voice") and bought["sms_url"].endswith("/hooks/twilio/sms")
    assert bought["voice_fallback_url"].startswith("https://twimlets.com/")
    assert w.twilio.called("create_subaccount")
    assert w.rows("SELECT kind, cost_micro FROM usage")[0] == {"kind": "number", "cost_micro": 1_150_000}


def test_retell_change_updates_fallback(w):
    [update] = w.twilio.called("update_number")
    assert "PhoneNumber=%2B15595558888" in update["voice_fallback_url"]


def test_forwarded_missed_call_goes_to_retell_and_logs(w):
    twiml = voice(w, "+15595550101")
    assert f"<Number>{RETELL}</Number>" in twiml
    [call] = w.rows("SELECT outcome, from_number, conversation_id FROM calls")
    assert call["outcome"] == "retell" and call["from_number"] == "+15595550101" and call["conversation_id"]
    assert w.rows("SELECT source FROM contacts WHERE phone = '+15595550101'")[0]["source"] == "inbound call"


def test_textback_queued_once_per_24h_when_approved(w):
    approve_sms(w)
    voice(w, "+15595550101", sid="CA1")
    voice(w, "+15595550101", sid="CA2")
    rows = w.rows("SELECT channel, automatic FROM outbox")
    assert rows == [{"channel": "sms", "automatic": 1}]
    body = w.rows("SELECT body FROM messages WHERE direction = 'out'")[0]["body"]
    assert "Valley Plumbing" in body and body.endswith("Reply STOP to opt out.")


def test_no_textback_when_not_approved_or_opted_out(w):
    voice(w, "+15595550101", sid="CA1")
    assert w.rows("SELECT id FROM outbox") == []
    approve_sms(w)
    contact = w.rows("SELECT id FROM contacts WHERE phone = '+15595550101'")[0]["id"]
    w.crm.record_consent(w.owner, w.a, w.client, contact, channel="sms", status="opted_out", source="phone",
                         evidence="Asked")
    w.clock.now = "2026-11-25T18:00:00+00:00"
    voice(w, "+15595550101", sid="CA3")
    assert w.rows("SELECT id FROM outbox") == []


def test_textback_queued_for_morning_in_quiet_hours(w):
    approve_sms(w)
    w.clock.now = "2026-11-24T06:30:00+00:00"   # 22:30 in Los Angeles
    voice(w, "+15595550101")
    assert w.rows("SELECT send_after FROM outbox")[0]["send_after"] == "2026-11-24T16:00:00"


def test_business_phone_calling_in_is_not_missed(w):
    approve_sms(w)
    twiml = voice(w, BUSINESS)
    assert RETELL in twiml
    assert w.rows("SELECT id FROM outbox") == [] and w.rows("SELECT id FROM contacts WHERE phone = ?", BUSINESS) == []


def test_anonymous_caller_no_contact_no_textback(w):
    approve_sms(w)
    before = len(w.rows("SELECT id FROM contacts"))
    for caller in ("anonymous", "", "+266696687"):
        assert RETELL in voice(w, caller, sid=f"CA-{caller}")
    assert len(w.rows("SELECT id FROM contacts")) == before and w.rows("SELECT id FROM outbox") == []
    assert {r["outcome"] for r in w.rows("SELECT outcome FROM calls")} == {"retell"}


def test_recording_on_adds_announcement(w):
    numbers.update_routing(w.rt, w.owner, w.a, w.client, w.number_id, mode="forwarding", business_phone=BUSINESS,
                           ring_seconds=20, retell_number=RETELL, textback="", recording=True, screening=True)
    twiml = voice(w, "+15595550101")
    assert "This call may be recorded" in twiml and 'record="record-from-answer"' in twiml


def test_no_retell_takes_voicemail(w):
    numbers.update_routing(w.rt, w.owner, w.a, w.client, w.number_id, mode="forwarding", business_phone=BUSINESS,
                           ring_seconds=20, retell_number="", textback="", recording=False, screening=True)
    twiml = voice(w, "+15595550101")
    assert "<Record" in twiml
    assert w.rows("SELECT outcome FROM calls")[0]["outcome"] == "voicemail"


def test_main_line_rings_business_with_screening_then_missed_path(w):
    numbers.update_routing(w.rt, w.owner, w.a, w.client, w.number_id, mode="main_line", business_phone=BUSINESS,
                           ring_seconds=25, retell_number=RETELL, textback="", recording=False, screening=True)
    twiml = voice(w, "+15595550101")
    assert 'timeout="25"' in twiml and f">{BUSINESS}</Number>" in twiml and "/hooks/twilio/voice/whisper" in twiml
    assert "press 1" in calls.handle_whisper(w.rt, {"CallSid": "CA1", "To": NUMBER}).lower()
    # nobody pressed 1 (their voicemail picked up): the missed path
    after = calls.handle_after(w.rt, {"AccountSid": "ACfake", "CallSid": "CA1", "To": NUMBER, "From": "+15595550101",
                                      "DialCallStatus": "completed"})
    assert RETELL in after and w.rows("SELECT outcome FROM calls")[0]["outcome"] == "retell"


def test_main_line_screened_answer_is_answered(w):
    numbers.update_routing(w.rt, w.owner, w.a, w.client, w.number_id, mode="main_line", business_phone=BUSINESS,
                           ring_seconds=20, retell_number=RETELL, textback="", recording=False, screening=True)
    voice(w, "+15595550101")
    assert calls.handle_screen(w.rt, {"AccountSid": "ACfake", "CallSid": "CA1", "To": NUMBER, "Digits": "1"}) == calls.EMPTY
    after = calls.handle_after(w.rt, {"AccountSid": "ACfake", "CallSid": "CA1", "To": NUMBER, "From": "+15595550101",
                                      "DialCallStatus": "completed"})
    assert after == calls.EMPTY and w.rows("SELECT outcome FROM calls")[0]["outcome"] == "answered"


def test_recording_proxy_404_for_other_client(w):
    voice(w, "+15595550101")
    call_id = w.rows("SELECT id FROM calls")[0]["id"]
    calls.handle_status(w.rt, {"AccountSid": "ACfake", "CallSid": "CA1", "RecordingSid": "RE1", "CallStatus": "completed", "CallDuration": "42"})
    assert calls.recording_bytes(w.rt, w.owner, w.a, w.client, call_id) == b"ID3fake-mp3"
    other = w.crm.create_client(w.owner, w.a, name="Other")
    with pytest.raises(NotFound):
        calls.recording_bytes(w.rt, w.owner, w.a, other, call_id)
    with pytest.raises(NotFound):
        calls.recording_bytes(w.rt, w.owner_b, w.b, w.client, call_id)


def test_staff_cannot_buy_or_release(w):
    staff = w.staff()
    with pytest.raises(Forbidden):
        numbers.buy(w.rt, staff, w.a, w.client, "+15595550001")
    with pytest.raises(Forbidden):
        numbers.release(w.rt, staff, w.a, w.client, w.number_id, confirm=NUMBER)


def test_release_needs_typed_number(w):
    with pytest.raises(Invalid):
        numbers.release(w.rt, w.owner, w.a, w.client, w.number_id, confirm="nope")
    numbers.release(w.rt, w.owner, w.a, w.client, w.number_id, confirm=NUMBER)
    assert w.twilio.called("release_number")
    assert "<Reject" in voice(w, "+15595550101", sid="CA9")


def test_forwarding_test_call(w):
    numbers.test_call(w.rt, w.owner, w.a, w.client, w.number_id)
    [placed] = w.twilio.called("place_test_call")
    assert placed["to"] == BUSINESS and placed["from_"] == NUMBER
    assert "Forwarding works" in voice(w, NUMBER, sid="CAtest")


def test_backfill_logs_calls_missed_while_down_without_late_textback(w):
    approve_sms(w)
    w.twilio.add_call(from_="+15595550177", to=NUMBER)
    calls.backfill_calls(w.msg, w.a, w.client, w.rt.providers(w.a, w.client), since=None)
    calls.backfill_calls(w.msg, w.a, w.client, w.rt.providers(w.a, w.client), since=None)   # twice: still one
    [row] = w.rows("SELECT from_number, conversation_id FROM calls")
    assert row["from_number"] == "+15595550177" and row["conversation_id"]
    assert w.rows("SELECT id FROM outbox") == []

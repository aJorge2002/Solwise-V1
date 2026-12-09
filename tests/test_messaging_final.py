"""Fixes from the final independent review of project 2 (F1 to F11): each test reproduces one finding."""

from __future__ import annotations

import io
import json
import urllib.error
from contextlib import closing
from email.message import EmailMessage

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.errors import Forbidden, NotFound
from gambit.integrations.http import ProviderError
from gambit.messaging import a2p, backfill, calls, email_inbound, numbers, porting, sms
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.twilio import TwilioApi
from gambit.messaging.worker import Worker

NUMBER = "+15595550000"
CALLER = "+15595550199"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.demo.invalid", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.twilio, world.aws = world.rt.msg, world.rt.fake_twilio, world.rt.fake_aws
    numbers.buy(world.rt, world.owner, world.a, world.client, NUMBER)
    with world.crm.transaction() as conn:
        conn.execute("UPDATE messaging_accounts SET a2p_status = 'approved', messaging_service_sid = 'MGsvc'")
    return world


def voice(w, sid="CA1", caller=CALLER, **extra):
    return calls.handle_voice(w.rt, {"AccountSid": w.twilio.sid, "CallSid": sid, "From": caller, "To": NUMBER, **extra})


# ---------------------------------------------------------------- F1 SES event destination uses eventType
def test_complaint_and_bounce_in_event_destination_shape_are_recorded(w):
    w.crm.update_client(w.owner, w.a, w.client, address="1 Main St, Fresno, CA 93721")
    bo = w.contact(first_name="Bo", email="bo@x.example")
    cy = w.contact(first_name="Cy", email="cy@x.example")
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO email_domains (agency_id, client_id, domain, status, created_at) "
                     "VALUES (?, ?, 'valley.example', 'verified', 'now')", (w.a, w.client))
        conv = w.msg.conversation_for(conn, w.a, w.client, bo)
        conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, provider_id, at) "
                     "VALUES (?, ?, ?, 'email', 'out', 'ses-1', 'now')", (w.a, w.client, conv))

    def event(kind, detail):
        return {"Type": "Notification", "MessageId": "e-" + kind, "TopicArn": "arn:aws:sns:us-west-2:1:solwise-events",
                "Message": json.dumps({"eventType": kind, "mail": {"source": "hello@valley.example", "messageId": "ses-1"},
                                       **detail})}
    w.crm.set_agency_messaging(w.a, w.rt.sealer, aws_account="1")   # 2026-12-08 (M2): the agency's own AWS account
    email_inbound.handle_event(w.rt, event("Complaint", {"complaint": {"complainedRecipients": [
        {"emailAddress": "bo@x.example"}]}}))
    email_inbound.handle_event(w.rt, event("Bounce", {"bounce": {"bounceType": "Permanent", "bouncedRecipients": [
        {"emailAddress": "cy@x.example"}]}}))
    assert w.crm.current_consent(w.owner, w.a, w.client, bo)["email"] == "opted_out"
    assert w.rows("SELECT address FROM undeliverable") == [{"address": "cy@x.example"}]
    assert cy


# ---------------------------------------------------------------- F2 a deleted caller stays deleted
def test_deleted_caller_is_not_recreated_by_backfill(w):
    voice(w)
    w.twilio.call_log["CA1"] = {"sid": "CA1", "from": CALLER, "to": NUMBER, "direction": "inbound"}
    contact = w.rows("SELECT id FROM contacts")[0]["id"]
    w.crm.delete_contact(w.owner, w.a, w.client, contact)
    backfill.run(w.msg)
    assert w.rows("SELECT id FROM contacts") == [] and w.rows("SELECT id FROM calls") == []
    Worker(w.crm.store, w.msg, holder="w1", backfill_every=10**9).tick()
    assert [c["sid"] for c in w.twilio.called("delete_call")] == ["CA1"]


def test_deleted_texter_is_not_recreated_by_backfill(w):
    sms.handle_inbound(w.rt, {"AccountSid": w.twilio.sid, "MessageSid": "SMin1", "From": CALLER, "To": NUMBER,
                              "Body": "Hi"})
    w.twilio.messages["SMin1"] = {"sid": "SMin1", "from": CALLER, "to": NUMBER, "body": "Hi", "direction": "inbound"}
    w.crm.delete_contact(w.owner, w.a, w.client, w.rows("SELECT id FROM contacts")[0]["id"])
    backfill.run(w.msg)
    assert w.rows("SELECT id FROM contacts") == [] and w.rows("SELECT id FROM messages") == []


# ---------------------------------------------------------------- F3 voicemail ends, recordings are linked
def test_voicemail_ends_after_recording_and_recordings_report_back(w):
    twiml = voice(w)
    assert "<Record" in twiml and 'action="http://localhost/hooks/twilio/voice/screen"' in twiml
    assert 'recordingStatusCallback="http://localhost/hooks/twilio/status"' in twiml and 'finishOnKey="#"' in twiml
    assert calls.handle_screen(w.rt, {"AccountSid": w.twilio.sid, "CallSid": "CA1", "Digits": "#"}).endswith(
        "<Hangup/></Response>")
    calls.handle_status(w.rt, {"AccountSid": w.twilio.sid, "CallSid": "CA1", "RecordingSid": "RE9",
                               "RecordingStatus": "completed"})
    assert w.rows("SELECT recording_sid, outcome FROM calls") == [{"recording_sid": "RE9", "outcome": "voicemail"}]


def test_recorded_dial_reports_its_recording(w):
    with w.crm.transaction() as conn:
        conn.execute("UPDATE phone_numbers SET retell_number = '+15595558888', recording = 1")
    assert 'recordingStatusCallback="http://localhost/hooks/twilio/status"' in voice(w)


def test_recording_callback_has_its_own_event_id():
    from gambit.web.hooks_routes import _event_id
    a = _event_id("status", {"CallSid": "CA1", "RecordingSid": "RE1", "RecordingStatus": "completed"})
    b = _event_id("status", {"CallSid": "CA1", "CallStatus": "completed"})
    assert a != b and "RE1" in a


# ---------------------------------------------------------------- F4 staff cannot release numbers
def test_staff_cannot_release_numbers_through_client_delete(w):
    staff = w.staff()
    with pytest.raises((Forbidden, NotFound)):
        numbers.delete_client(w.rt, staff, w.a, w.client, confirm_name="Valley Plumbing")
    assert not w.twilio.called("release_number")
    assert w.rows("SELECT status FROM phone_numbers")[0]["status"] == "active"


# ---------------------------------------------------------------- F5 only our own AWS account's topics
def test_sns_from_another_aws_account_is_refused(tmp_path):
    from flask import Flask

    import gambit.web.hooks_routes as hooks
    from gambit.messaging.events import EventStore
    world = World(tmp_path)
    handled = []
    app = Flask(__name__)
    hooks.register_hook_routes(app, deps=lambda: hooks.HookDeps(
        events=EventStore(world.crm.store), public_url="https://s.example", token_for=lambda s: None,
        fetch_cert=lambda u: b"", handle=lambda k, m: handled.append(k), sns_account_ok=lambda a: a == "123456789012"))
    original, hooks.sns_ok = hooks.sns_ok, (lambda message, fetch: True)
    try:
        client = app.test_client()
        note = {"Type": "Notification", "MessageId": "m1", "Message": "{}"}
        bad = client.post("/hooks/ses/events", data=json.dumps({**note, "TopicArn":
                                                                "arn:aws:sns:us-west-2:999999999999:solwise-events"}))
        good = client.post("/hooks/ses/events", data=json.dumps({**note, "MessageId": "m2", "TopicArn":
                                                                 "arn:aws:sns:us-west-2:123456789012:solwise-events"}))
    finally:
        hooks.sns_ok = original
    assert bad.status_code == 403 and good.status_code == 200 and handled == ["ses_events"]


def test_runtime_knows_the_agency_aws_account(w):
    w.crm.set_agency_messaging(w.a, w.rt.sealer, aws_account="123456789012")
    assert w.rt.sns_account_ok("123456789012") and not w.rt.sns_account_ok("999999999999")
    assert not w.rt.sns_account_ok("")


# ---------------------------------------------------------------- F6 email back-fill by the agency's bucket
def test_email_backfill_runs_for_agencies_without_twilio(tmp_path):
    world = World(tmp_path)
    rt = MessagingRuntime(MessagingConfig("demo", "reply.demo.invalid", None, Fernet.generate_key().decode(), None),
                          world.crm, start_worker=False)
    world.crm.set_agency_messaging(world.a, rt.sealer, bucket="inbound-mail")
    bo = world.contact(first_name="Bo", email="bo@x.example")
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"] = "bo@x.example", "someone@reply.demo.invalid", "Question"
    mail.set_content("Do you fix heaters?")
    rt.fake_aws.objects[("inbound-mail", "mail/1")] = mail.as_bytes()
    backfill.run(rt.msg)
    assert world.rows("SELECT body FROM messages") == [{"body": "Do you fix heaters?"}]
    assert bo


# ---------------------------------------------------------------- F7 texts from other countries are kept
def test_text_from_a_non_us_number_is_kept(w):
    sms.handle_inbound(w.rt, {"AccountSid": w.twilio.sid, "MessageSid": "SMuk", "From": "+447700900123", "To": NUMBER,
                              "Body": "Hello from London"})
    assert w.rows("SELECT body FROM messages") == [{"body": "Hello from London"}]
    assert w.rows("SELECT phone, phone_ok FROM contacts") == [{"phone": "+447700900123", "phone_ok": 0}]


# ---------------------------------------------------------------- F8 usage counts calls and registration
def test_call_minutes_count_toward_usage(w):
    with w.crm.transaction() as conn:
        conn.execute("UPDATE phone_numbers SET retell_number = '+15595558888'")
    voice(w)
    calls.handle_status(w.rt, {"AccountSid": w.twilio.sid, "CallSid": "CA1", "CallStatus": "completed",
                               "CallDuration": "90"})
    row = w.rows("SELECT quantity, cost_micro FROM usage WHERE kind = 'call'")[0]
    assert row == {"quantity": 2, "cost_micro": 2 * (calls.CALL_IN_MICRO + calls.CALL_OUT_MICRO)}
    assert w.rows("SELECT price_micro FROM calls")[0]["price_micro"] == row["cost_micro"]
    calls.handle_status(w.rt, {"AccountSid": w.twilio.sid, "CallSid": "CA1", "CallStatus": "completed",
                               "CallDuration": "90"})   # the same callback again: counted once
    assert w.rows("SELECT quantity FROM usage WHERE kind = 'call'")[0]["quantity"] == 2


def test_texting_registration_fee_counts_toward_usage(w):
    from test_messaging_sms import SOLE
    with w.crm.transaction() as conn:
        conn.execute("UPDATE messaging_accounts SET messaging_service_sid = '', a2p_status = 'not_started'")
    a2p.submit(w.rt, w.owner, w.a, w.client, SOLE)
    assert w.rows("SELECT kind, cost_micro FROM usage WHERE kind = 'a2p'") == [{"kind": "a2p",
                                                                               "cost_micro": a2p.REGISTRATION_MICRO["sole_proprietor"]}]


# ---------------------------------------------------------------- F9 a registration that failed halfway can be sent again
def test_registration_retry_reuses_the_messaging_service(w, monkeypatch):
    from test_messaging_sms import SOLE
    with w.crm.transaction() as conn:
        conn.execute("UPDATE messaging_accounts SET messaging_service_sid = '', a2p_status = 'not_started'")
    real = w.twilio.create_customer_profile
    tries = []

    def flaky(*args, **kwargs):
        tries.append(1)
        if len(tries) == 1:
            raise ProviderError("failed", 500)
        return real(*args, **kwargs)
    monkeypatch.setattr(w.twilio, "create_customer_profile", flaky)
    with pytest.raises(ProviderError):
        a2p.submit(w.rt, w.owner, w.a, w.client, SOLE)
    a2p.submit(w.rt, w.owner, w.a, w.client, SOLE)
    assert len(w.twilio.called("create_messaging_service")) == 1 and len(w.twilio.called("add_number_to_service")) == 1


# ---------------------------------------------------------------- F10 media follows Twilio's redirect, without credentials
class _Reply(io.BytesIO):
    status = 200

    def __init__(self, data, headers):
        super().__init__(data)
        self.headers = headers


def test_media_follows_one_redirect_to_storage_without_the_password():
    seen = []

    def opener(req, timeout):
        seen.append(req)
        if len(seen) == 1:
            raise urllib.error.HTTPError(req.full_url, 307, "moved",
                                         {"Location": "https://media.twiliocdn.com/AC1/abc"}, io.BytesIO(b""))
        return _Reply(b"\xff\xd8jpeg", {"Content-Type": "image/jpeg"})
    kind, data = TwilioApi(opener, "AC1", "tok").fetch_media("https://api.twilio.com/2010-04-01/Accounts/AC1/Media/ME1")
    assert (kind, data) == ("image/jpeg", b"\xff\xd8jpeg")
    assert seen[1].full_url == "https://media.twiliocdn.com/AC1/abc" and seen[1].get_header("Authorization") is None


def test_media_redirect_to_another_host_is_refused():
    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 302, "moved", {"Location": "https://evil.example/x"}, io.BytesIO(b""))
    with pytest.raises(ProviderError):
        TwilioApi(opener, "AC1", "tok").fetch_media("https://api.twilio.com/2010-04-01/Accounts/AC1/Media/ME1")


# ---------------------------------------------------------------- F11 a ported number joins the messaging service
def test_ported_number_joins_the_messaging_service(w):
    from test_messaging_delete_port import BILL, PORT
    port_id = porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=BILL)
    w.twilio.port_status, w.twilio.port_date = "Completed", "2026-12-01"
    assert porting.refresh(w.rt, w.a, w.client, port_id) == "completed"
    assert {"service_sid": "MGsvc", "number_sid": "PNported"} in w.twilio.called("add_number_to_service")
    with closing(w.crm.store.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM phone_numbers WHERE status = 'active'").fetchone()[0] == 2

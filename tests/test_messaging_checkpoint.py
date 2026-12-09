"""Fixes from the checkpoint review of project 2 (after Task 5): quiet hours at send time, never sending twice after an
uncertain failure, the STOP lock, queue starvation, webhook event retries, the finder outside the write lock, webhooks
tied to their account, webhook payload retention, back-fill limits, and three small ones."""

from __future__ import annotations

import io
import urllib.error

import pytest
from messaging_support import World

from gambit.crm.errors import Invalid
from gambit.integrations.http import ProviderError
from gambit.messaging import http, outbox
from gambit.messaging.worker import Worker


@pytest.fixture
def w(tmp_path, monkeypatch):
    world = World(tmp_path)
    world.ready_sms()
    world.ann = world.contact(first_name="Ann", phone="559-555-0101")
    world.crm.record_consent(world.owner, world.a, world.client, world.ann, channel="sms", status="opted_in",
                             source="form", evidence="Quote form")
    world.sent, world.fail = [], []

    def fake_sms(conn, row, msg):
        world.sent.append(row["id"])
        if world.fail:
            raise world.fail.pop(0)
        return f"SMout{row['id']}"
    monkeypatch.setitem(outbox.SENDERS, "sms", fake_sms)
    return world


def tick(w, at=None, name="w1"):
    if at:
        w.clock.now = at
    Worker(w.crm.store, w.msg, holder=name, backfill_every=10**9).tick()


def inbound(w, contact, sid="SMin"):
    with w.crm.transaction() as conn:
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=contact, channel="sms", body="?",
                             provider_id=sid, at=w.clock())


# ---------------------------------------------------------------- C1 quiet hours at send time
def test_agent_send_is_stored_as_automatic(w):
    inbound(w, w.ann)
    bot = w.agent(["message.send"])
    w.msg.queue(bot, w.a, w.client, w.ann, channel="sms", body="Reply")
    assert w.rows("SELECT automatic FROM outbox")[0]["automatic"] == 1


def test_automatic_row_due_late_waits_for_the_morning(w):
    w.clock.now = "2026-11-24T04:59:00+00:00"   # 20:59 in Los Angeles: inside the window
    inbound(w, w.ann)
    bot = w.agent(["message.send"])
    w.msg.queue(bot, w.a, w.client, w.ann, channel="sms", body="Reply")
    tick(w, "2026-11-24T05:01:00+00:00")   # 21:01: the worker got to it too late
    assert w.sent == []
    row = w.rows("SELECT status, send_after FROM outbox")[0]
    assert row == {"status": "queued", "send_after": "2026-11-24T16:00:00"}


def test_retry_of_an_automatic_send_respects_quiet_hours(w):
    w.clock.now = "2026-11-24T04:59:30+00:00"
    inbound(w, w.ann)
    w.msg.queue(w.agent(["message.send"]), w.a, w.client, w.ann, channel="sms", body="Reply")
    w.fail = [ProviderError("network")]
    tick(w)
    tick(w, "2026-11-24T05:00:31+00:00")   # the 1 minute retry lands after 21:00
    assert len(w.sent) == 1
    assert w.rows("SELECT status, send_after FROM outbox")[0] == {"status": "queued", "send_after": "2026-11-24T16:00:00"}


def test_member_typed_send_goes_at_night(w):
    w.clock.now = "2026-11-24T06:00:00+00:00"   # 22:00 in Los Angeles
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Typed now")
    tick(w)
    assert len(w.sent) == 1


# ---------------------------------------------------------------- C2 never send twice after an uncertain failure
@pytest.mark.parametrize("error", [ProviderError("timeout"), ProviderError("failed", 503)])
def test_uncertain_failure_is_not_retried_and_left_for_the_finder(w, monkeypatch, error):
    w.fail = [error]
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    tick(w)
    for at in ("2026-11-23T18:01:01+00:00", "2026-11-23T18:06:02+00:00"):
        tick(w, at)
    assert len(w.sent) == 1
    assert w.rows("SELECT status FROM outbox")[0]["status"] == "sending"
    monkeypatch.setitem(outbox.FINDERS, "sms", lambda conn, row, msg: "SMfound")
    tick(w, "2026-11-23T18:11:00+00:00")
    assert len(w.sent) == 1
    assert w.rows("SELECT status, provider_id FROM outbox")[0] == {"status": "sent", "provider_id": "SMfound"}


def test_client_error_fails_at_once(w):
    w.fail = [ProviderError("failed", 400)]
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    tick(w)
    tick(w, "2026-11-23T18:02:00+00:00")
    assert len(w.sent) == 1
    assert w.rows("SELECT status, attempts FROM outbox")[0] == {"status": "failed", "attempts": 1}


def test_refused_connection_or_rate_limit_is_retried(w):
    w.fail = [ProviderError("network"), ProviderError("rate", 429)]
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    tick(w)
    tick(w, "2026-11-23T18:01:01+00:00")
    tick(w, "2026-11-23T18:06:02+00:00")
    assert len(w.sent) == 3 and w.rows("SELECT status FROM outbox")[0]["status"] == "sent"


def test_connection_dropped_after_sending_counts_as_uncertain():
    def opener(req, timeout):
        raise ConnectionResetError("reset while reading the reply")
    with pytest.raises(ProviderError) as caught:
        http.request(opener, "POST", "https://api.twilio.com/x", form={"a": "b"})
    assert caught.value.code == "timeout"

    def server_error(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 502, "bad", {}, io.BytesIO(b""))
    with pytest.raises(ProviderError) as caught:
        http.request(server_error, "POST", "https://api.twilio.com/x", form={"a": "b"})
    assert caught.value.status == 502


# ---------------------------------------------------------------- C3 the STOP lock
def _stop(w, contact):
    with w.crm.transaction() as conn:
        w.crm._write_consent(conn, "b", "twilio", w.a, w.client, contact, "sms", "opted_out", "stop", "STOP")


def test_unknown_then_opted_in_after_stop_is_refused(w):
    bo = w.contact(first_name="Bo", phone="559-555-0102")
    _stop(w, bo)
    with w.crm.transaction() as conn:   # a row stored before 2026-11-23, when members could still set "unknown" after STOP
        w.crm._write_consent(conn, "b", "manual", w.a, w.client, bo, "sms", "unknown", "manual", "")
    with pytest.raises(Invalid):
        w.crm.record_consent(w.owner, w.a, w.client, bo, channel="sms", status="unknown", source="manual")
    with pytest.raises(Invalid):
        w.crm.record_consent(w.owner, w.a, w.client, bo, channel="sms", status="opted_in", source="phone",
                             evidence="Said ok")


def test_import_cannot_opt_in_after_stop(w):
    bo = w.contact(first_name="Bo", phone="559-555-0102", email="bo@x.com")
    _stop(w, bo)
    with w.crm.transaction() as conn:   # a row stored before 2026-11-23, when members could still set "unknown" after STOP
        w.crm._write_consent(conn, "b", "manual", w.a, w.client, bo, "sms", "unknown", "manual", "")
    data = "Email,SMS consent\r\nbo@x.com,yes\r\n".encode()
    w.crm.run_import(w.owner, w.a, w.client, data, None, overwrite=False, consent_confirmed=True, file_name="l.csv")
    assert w.crm.current_consent(w.owner, w.a, w.client, bo)["sms"] == "unknown"


def test_start_text_lifts_the_lock(w):
    bo = w.contact(first_name="Bo", phone="559-555-0102")
    _stop(w, bo)
    with w.crm.transaction() as conn:
        w.crm._write_consent(conn, "b", "twilio", w.a, w.client, bo, "sms", "opted_in", "start", "START")
    w.crm.record_consent(w.owner, w.a, w.client, bo, channel="sms", status="unknown", source="manual")
    w.crm.record_consent(w.owner, w.a, w.client, bo, channel="sms", status="opted_in", source="phone", evidence="Ok")
    assert w.crm.current_consent(w.owner, w.a, w.client, bo)["sms"] == "opted_in"


# ---------------------------------------------------------------- I1 rows without a sender do not block the queue
def test_rows_without_a_sender_do_not_starve_the_queue(w, monkeypatch):
    monkeypatch.delitem(outbox.SENDERS, "email", raising=False)
    w.ready_email()
    cy = w.contact(first_name="Cy", email="cy@x.com")
    for n in range(21):
        w.msg.queue(w.owner, w.a, w.client, cy, channel="email", body=f"Note {n}", subject="Hi")
    sms_row = w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    tick(w)
    assert w.sent == [sms_row]
    assert {r["status"] for r in w.rows("SELECT status FROM outbox WHERE channel = 'email'")} == {"queued"}


# ---------------------------------------------------------------- I2 webhook events in flight are not re-run
def _event_worker(w, ran):
    from gambit.messaging.events import EventStore
    events = EventStore(w.crm.store)
    worker = Worker(w.crm.store, w.msg, holder="w1", backfill_every=10**9, events=events,
                    retry_event=lambda e: ran.append(e["kind"]))
    return events, worker


def test_new_event_still_in_flight_is_left_alone(w):
    ran = []
    events, worker = _event_worker(w, ran)
    events.record("twilio", "sms:SM1", "sms", {"Body": "hi"})
    worker.tick()
    assert ran == []
    w.clock.now = "2026-11-23T18:03:00+00:00"
    worker.tick()
    assert ran == ["sms"]
    worker.tick()
    assert ran == ["sms"]


def test_voice_events_are_never_retried(w):
    ran = []
    events, worker = _event_worker(w, ran)
    for kind in ("voice", "voice_after", "whisper", "screen"):
        event = events.record("twilio", f"{kind}:CA1", kind, {})
        events.mark(event, "failed", "Boom")
    w.clock.now = "2026-11-23T18:05:00+00:00"
    worker.tick()
    assert ran == []


def test_a_claimed_event_is_not_handed_out_twice(w):
    from gambit.messaging.events import EventStore
    events = EventStore(w.crm.store)
    event = events.record("twilio", "sms:SM1", "sms", {})
    events.mark(event, "failed", "Boom")
    assert len(events.due_retries()) == 1
    assert events.due_retries() == []


# ---------------------------------------------------------------- I3 the finder runs outside the write lock
def test_finder_does_not_hold_the_write_lock(w, monkeypatch):
    import sqlite3
    row = w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    with w.crm.transaction() as conn:
        conn.execute("UPDATE outbox SET status = 'sending', claimed_at = '2026-11-23T17:40:00' WHERE id = ?", (row,))
    seen = []

    def finder(conn, r, msg):
        other = sqlite3.connect(w.crm.store.path, timeout=0.1, isolation_level=None)
        try:
            other.execute("BEGIN IMMEDIATE")
            other.execute("ROLLBACK")
            seen.append("free")
        except sqlite3.OperationalError:
            seen.append("locked")
        finally:
            other.close()
        return "SMfound"
    monkeypatch.setitem(outbox.FINDERS, "sms", finder)
    tick(w)
    assert seen == ["free"]
    assert w.rows("SELECT status, provider_id FROM outbox")[0] == {"status": "sent", "provider_id": "SMfound"}


# ---------------------------------------------------------------- I4 webhooks tied to the account that owns the number
@pytest.fixture
def rt_world(tmp_path):
    from cryptography.fernet import Fernet

    from gambit.messaging import numbers
    from gambit.messaging.config import MessagingConfig
    from gambit.messaging.runtime import MessagingRuntime
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.demo.invalid", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg = world.rt.msg
    numbers.buy(world.rt, world.owner, world.a, world.client, "+15595550000")
    return world


def test_text_signed_by_another_account_is_ignored(rt_world):
    from gambit.messaging import sms
    w = rt_world
    sms.handle_inbound(w.rt, {"AccountSid": "ACother", "MessageSid": "SM1", "From": "+15595550101",
                              "To": "+15595550000", "Body": "STOP"})
    assert w.rows("SELECT id FROM messages") == [] and w.rows("SELECT id FROM consents") == []


def test_call_signed_by_another_account_is_rejected(rt_world):
    from gambit.messaging import calls
    w = rt_world
    twiml = calls.handle_voice(w.rt, {"AccountSid": "ACother", "CallSid": "CA1", "From": "+15595550101",
                                      "To": "+15595550000"})
    assert "<Reject/>" in twiml and w.rows("SELECT id FROM calls") == []


def test_status_for_another_accounts_message_is_ignored(rt_world):
    from gambit.messaging import sms
    w = rt_world
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with w.crm.transaction() as conn:
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=ann, channel="sms", body="hi",
                             provider_id="SMx", at=w.clock())
        conn.execute("UPDATE messages SET direction = 'out', status = 'sent'")
    sms.handle_status(w.rt, {"AccountSid": "ACother", "MessageSid": "SMx", "MessageStatus": "failed"})
    assert w.rows("SELECT status FROM messages")[0]["status"] == "sent"
    sms.handle_status(w.rt, {"AccountSid": "ACfake", "MessageSid": "SMx", "MessageStatus": "delivered"})
    assert w.rows("SELECT status FROM messages")[0]["status"] == "delivered"


def test_live_ownership_is_by_subaccount_or_agency_main_account(tmp_path):
    from contextlib import closing

    from cryptography.fernet import Fernet

    from gambit.messaging.config import MessagingConfig
    from gambit.messaging.runtime import MessagingRuntime
    w = World(tmp_path)
    rt = MessagingRuntime(MessagingConfig("live", "reply.x", "https://s.example", Fernet.generate_key().decode(), None),
                          w.crm, start_worker=False)
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    w.crm.set_agency_messaging(w.a, rt.sealer, twilio_sid="ACmain", twilio_token="t")
    with closing(w.crm.store.connect()) as conn:
        conn.execute("INSERT INTO messaging_accounts (client_id, agency_id, subaccount_sid, updated_at) "
                     "VALUES (?, ?, 'ACone', 'now'), (?, ?, 'ACtwo', 'now')", (w.client, w.a, other, w.a))
    with w.crm._reading() as conn:
        assert rt.owns(conn, "ACone", w.client) and rt.owns(conn, "ACmain", w.client)
        assert not rt.owns(conn, "ACtwo", w.client) and not rt.owns(conn, "", w.client)


def test_sns_topic_must_match_the_route_before_anything_is_stored(tmp_path):
    import json

    from flask import Flask

    from gambit.messaging import verify
    from gambit.messaging.events import EventStore
    from gambit.web.hooks_routes import HookDeps, register_hook_routes
    w = World(tmp_path)
    events, handled = EventStore(w.crm.store), []
    app = Flask(__name__)
    register_hook_routes(app, deps=lambda: HookDeps(events=events, public_url="https://s.example", token_for=lambda s: None,
                                                    fetch_cert=lambda u: b"", handle=lambda k, m: handled.append(k),
                                                    sns_account_ok=lambda account: account == "1"))
    original = verify.sns_ok
    verify_ok = lambda message, fetch: True   # noqa: E731 - the signature itself is tested in test_messaging_verify
    import gambit.web.hooks_routes as hooks
    hooks.sns_ok = verify_ok
    try:
        client = app.test_client()
        note = {"Type": "Notification", "MessageId": "m1", "Message": "{}"}
        for topic, path in (("arn:aws:sns:us-west-2:1:solwise-events", "/hooks/ses/inbound"),
                            ("arn:aws:sns:us-west-2:1:attacker", "/hooks/ses/events")):
            assert client.post(path, data=json.dumps({**note, "TopicArn": topic})).status_code == 403
        assert w.rows("SELECT id FROM webhook_events") == [] and handled == []
        ok = client.post("/hooks/ses/events", data=json.dumps({**note, "TopicArn": "arn:aws:sns:us-west-2:1:solwise-events"}))
        assert ok.status_code == 200 and handled == ["ses_events"]
    finally:
        hooks.sns_ok = original


def test_bounce_must_name_a_message_we_sent(tmp_path):
    import json

    from cryptography.fernet import Fernet

    from gambit.messaging import email_inbound
    from gambit.messaging.config import MessagingConfig
    from gambit.messaging.runtime import MessagingRuntime
    w = World(tmp_path)
    w.ready_email()
    rt = MessagingRuntime(MessagingConfig("demo", "reply.x", None, Fernet.generate_key().decode(), None), w.crm,
                          start_worker=False)
    bo = w.contact(first_name="Bo", email="bo@customer.example")
    with w.crm.transaction() as conn:
        w.msg.conversation_for(conn, w.a, w.client, bo)
        conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, provider_id, "
                     "status, at) VALUES (?, ?, 1, 'email', 'out', 'Quote', 'ses-1', 'sent', 'now')", (w.a, w.client))

    def complaint(message_id):
        return {"Type": "Notification", "MessageId": "c-" + message_id, "TopicArn": "arn:aws:sns:us-west-2:1:solwise-events",
                "Message": json.dumps({"notificationType": "Complaint",
                                       "mail": {"source": "hello@valleyplumbing.example", "messageId": message_id},
                                       "complaint": {"complainedRecipients": [{"emailAddress": "bo@customer.example"}]}})}
    w.crm.set_agency_messaging(w.a, rt.sealer, aws_account="1")   # 2026-12-08 (M2): events must come from the agency's account
    email_inbound.handle_event(rt, complaint("forged"))
    assert w.crm.current_consent(w.owner, w.a, w.client, bo)["email"] == "unknown"
    email_inbound.handle_event(rt, complaint("ses-1"))
    assert w.crm.current_consent(w.owner, w.a, w.client, bo)["email"] == "opted_out"


# ---------------------------------------------------------------- I5 webhook payloads are not kept
def test_handled_event_keeps_no_payload(w):
    from gambit.messaging.events import EventStore
    events = EventStore(w.crm.store)
    event = events.record("twilio", "sms:SM1", "sms", {"Body": "my address is 1 Elm St"})
    events.mark(event, "done")
    assert w.rows("SELECT payload FROM webhook_events")[0]["payload"] == "{}"


def test_worker_purges_events_older_than_30_days(w):
    from gambit.messaging.events import EventStore
    events = EventStore(w.crm.store)
    w.clock.now = "2026-10-20T18:00:00+00:00"
    old = events.record("twilio", "sms:SMold", "sms", {"Body": "old"})
    events.mark(old, "failed", "Boom")
    w.clock.now = "2026-11-23T18:00:00+00:00"
    events.record("twilio", "sms:SMnew", "sms", {"Body": "new"})
    Worker(w.crm.store, w.msg, holder="w1", backfill_every=0, events=events, retry_event=lambda e: None).tick()
    assert [r["event_id"] for r in w.rows("SELECT event_id FROM webhook_events")] == ["sms:SMnew"]


# ---------------------------------------------------------------- I6 back-fill limits and a steady heartbeat
def test_backfill_leaves_messages_older_than_its_window(w):
    from gambit.messaging import backfill
    with w.crm.transaction() as conn:
        conv = w.msg.conversation_for(conn, w.a, w.client, w.ann)
        conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, provider_id, "
                     "status, at) VALUES (?, ?, ?, 'sms', 'out', 'Old', 'SMold', 'delivered', '2026-11-20T18:00:00')",
                     (w.a, w.client, conv))
    backfill.run(w.msg)
    assert w.twilio.called("get_message") == []


def test_heartbeat_beats_between_long_periodic_jobs(w, monkeypatch):
    from gambit.messaging import worker as worker_mod
    seen = []

    def slow(msg):
        w.clock.now = "2026-11-23T18:01:30+00:00"

    def look(msg):
        seen.append(w.rows("SELECT heartbeat_at FROM worker_lease")[0]["heartbeat_at"])
    monkeypatch.setattr(worker_mod, "PERIODIC", [slow, look])
    Worker(w.crm.store, w.msg, holder="w1", backfill_every=0).tick()
    assert seen == ["2026-11-23T18:01:30"]


def test_a_secret_that_cannot_be_opened_skips_only_that_client(w, monkeypatch):
    from gambit.messaging import backfill
    from gambit.messaging.secrets import SealError
    from gambit.messaging.service import Providers
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO messaging_accounts (client_id, agency_id, updated_at) VALUES (?, ?, 'now')", (other, w.a))
    seen = []

    def providers(agency_id, client_id=None):
        if client_id == w.client:
            raise SealError("A stored secret could not be opened with this key.")
        return Providers(w.twilio, w.aws)
    w.msg.providers = providers
    monkeypatch.setattr(backfill, "INBOUND", [lambda msg, agency_id, client_id, p, since: seen.append(client_id)])
    backfill.run(w.msg)
    assert seen == [other]


def test_heartbeat_beats_between_slow_sends(w, monkeypatch):
    seen = []

    def slow_sms(conn, row, msg):
        seen.append(w.rows("SELECT heartbeat_at FROM worker_lease")[0]["heartbeat_at"])
        w.clock.now = "2026-11-23T18:01:30+00:00"
        return f"SM{row['id']}"
    monkeypatch.setitem(outbox.SENDERS, "sms", slow_sms)
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="One")
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Two")
    tick(w)
    assert seen == ["2026-11-23T18:00:00", "2026-11-23T18:01:30"]


# ---------------------------------------------------------------- minors M3, M5, M7
def test_live_with_the_worker_off_says_why_health_will_fail(tmp_path, caplog):
    from cryptography.fernet import Fernet
    from test_messaging_runtime import make
    with caplog.at_level("WARNING"):
        make(tmp_path, GAMBIT_MESSAGING_MODE="live", GAMBIT_INTEGRATIONS_KEY=Fernet.generate_key().decode(),
             GAMBIT_SES_REPLY_DOMAIN="reply.example.com", GAMBIT_PUBLIC_URL="https://solwise.example",
             GAMBIT_MESSAGING_WORKER="off")
    assert any("GAMBIT_MESSAGING_WORKER" in r.getMessage() and "/healthz" in r.getMessage() for r in caplog.records)


def test_approving_a_send_while_messaging_is_off_says_so(w, monkeypatch):
    from gambit.crm import agents
    from gambit.crm.errors import Queued
    bot = w.agent(["message.send"])
    with pytest.raises(Queued) as queued:
        w.msg.queue(bot, w.a, w.client, w.ann, channel="sms", body="Start a chat")
    monkeypatch.delitem(agents.DISPATCH, "message.send")
    note = w.crm.decide_approval(w.owner, w.a, queued.value.approval_id, approve=True)
    assert "messaging is off" in note.lower()


def test_show_messaging_says_set_without_any_secret_characters(tmp_path, capsys, monkeypatch):
    from cryptography.fernet import Fernet

    from gambit.crm.admin import main as admin
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("MY_TOKEN", "tok-very-secret-9876")
    db = str(tmp_path / "crm.db")
    admin(["--db", db, "new-agency", "--name", "A", "--owner-email", "o@a.com"])
    admin(["--db", db, "set-messaging", "--agency", "1", "--twilio-token", "env:MY_TOKEN"])
    capsys.readouterr()
    admin(["--db", db, "show-messaging", "--agency", "1"])
    out = capsys.readouterr().out
    assert "9876" not in out
    assert [line.split()[1] for line in out.splitlines() if line.startswith("twilio_token")] == ["set"]
    assert [line.split()[1] for line in out.splitlines() if line.startswith("aws_secret")] == ["-"]

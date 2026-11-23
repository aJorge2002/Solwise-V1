"""Deletes and porting (project 2, Task 10): a deleted contact leaves nothing behind and Twilio is asked to delete their
messages and recordings; a deleted client's numbers are released; a number is ported in and becomes the main line."""

from __future__ import annotations

import io
from contextlib import closing

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.service import Invalid
from gambit.messaging import numbers, porting, sms
from gambit.messaging.config import MessagingConfig
from gambit.messaging.events import EventStore
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.worker import Worker

NUMBER = "+15595550000"
PORT = {"number": "559-555-4444", "carrier": "AT&T", "account_number": "ACCT-998877", "pin": "4321",
        "billing_name": "Valley Plumbing LLC", "street": "1 Main St", "city": "Fresno", "region": "CA",
        "postal_code": "93721", "authorized_name": "Val Lee", "authorized_email": "val@valley.example",
        "cell_phone": "559-555-9999"}
BILL = b"%PDF-1.4 fake bill"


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


def text_in(w, body, sid, caller="+15595550199"):
    sms.handle_inbound(w.rt, {"AccountSid": w.twilio.sid, "MessageSid": sid, "From": caller, "To": NUMBER, "Body": body})
    return w.rows("SELECT id FROM contacts WHERE phone = ?", caller)[0]["id"]


def tick(w):
    Worker(w.crm.store, w.msg, holder="w1", backfill_every=10**9).tick()


# ---------------------------------------------------------------- contact delete
def test_contact_delete_removes_messages_calls_outbox_and_asks_twilio(w):
    zelda = text_in(w, "Leak in the kitchen", "SMin1")
    w.msg.queue(w.owner, w.a, w.client, zelda, channel="sms", body="On our way")
    conv = w.rows("SELECT id FROM conversations")[0]["id"]
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO calls (agency_id, client_id, conversation_id, twilio_sid, from_number, outcome, "
                     "recording_sid, at) VALUES (?, ?, ?, 'CA1', '+15595550199', 'answered', 'RE1', 'now')",
                     (w.a, w.client, conv))
    w.crm.delete_contact(w.owner, w.a, w.client, zelda)
    assert w.rows("SELECT id FROM messages") == [] and w.rows("SELECT id FROM calls") == []
    assert w.rows("SELECT id FROM outbox WHERE kind = 'message'") == []
    tick(w)
    assert [c["sid"] for c in w.twilio.called("delete_message")] == ["SMin1"]
    assert [c["sid"] for c in w.twilio.called("delete_recording")] == ["RE1"]
    assert {r["status"] for r in w.rows("SELECT status FROM outbox WHERE kind = 'maintenance'")} == {"sent"}


def test_twilio_already_deleted_counts_as_done(w, monkeypatch):
    from gambit.integrations.http import ProviderError
    zelda = text_in(w, "Hi", "SMin1")
    w.crm.delete_contact(w.owner, w.a, w.client, zelda)

    def gone(sid):
        raise ProviderError("not_found", 404)
    monkeypatch.setattr(w.twilio, "delete_message", gone)
    tick(w)
    assert w.rows("SELECT status FROM outbox WHERE kind = 'maintenance'")[0]["status"] == "sent"


def test_delete_leaves_no_contact_text_in_crm_db(w):
    zelda = text_in(w, "Zelda here, my leak is back", "SMzelda")
    w.crm.update_contact(w.owner, w.a, w.client, zelda, first_name="Zelda", last_name="Quist", email="zq@x.example")
    EventStore(w.crm.store).record("twilio", "sms:SMfail", "sms", {"From": "+15595550199", "Body": "Quist again"})
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO unmatched_email (agency_id, s3_key, sender, subject, received_at) "
                     "VALUES (?, 'k9', 'zq@x.example', 'From Zelda', 'now')", (w.a,))
        conn.execute("INSERT INTO undeliverable (agency_id, channel, address, reason, at) "
                     "VALUES (?, 'email', 'zq@x.example', 'hard bounce', 'now')", (w.a,))
    w.crm.delete_contact(w.owner, w.a, w.client, zelda)
    with closing(w.crm.store.connect()) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for table in tables:
            for row in conn.execute(f"SELECT * FROM {table}"):
                text = " ".join(str(v) for v in tuple(row))
                for secret in ("Zelda", "Quist", "zq@x.example", "5595550199", "leak is back"):
                    assert secret not in text, (table, secret)


# ---------------------------------------------------------------- client delete
def test_client_delete_releases_numbers(w):
    with pytest.raises(Invalid):
        numbers.delete_client(w.rt, w.owner, w.a, w.client, confirm_name="Wrong Name")
    assert not w.twilio.called("release_number")
    numbers.delete_client(w.rt, w.owner, w.a, w.client, confirm_name="Valley Plumbing")
    assert len(w.twilio.called("release_number")) == 1
    assert w.rows("SELECT id FROM client_accounts") == []


def test_client_delete_stops_when_twilio_cannot_release(w, monkeypatch):
    from gambit.integrations.http import ProviderError

    def fail(sid):
        raise ProviderError("network")
    monkeypatch.setattr(w.twilio, "release_number", fail)
    with pytest.raises(Invalid):
        numbers.delete_client(w.rt, w.owner, w.a, w.client, confirm_name="Valley Plumbing")
    assert len(w.rows("SELECT id FROM client_accounts")) == 1


# ---------------------------------------------------------------- porting
def test_port_states_and_completion_switches_mode(w):
    port_id = porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=BILL)
    sent = w.twilio.called("create_port_in")[0]
    assert sent["phone_numbers"][0]["phone_number"] == "+15595554444" and w.twilio.called("upload_document")
    assert w.rows("SELECT status FROM port_requests")[0]["status"] == "submitted"
    for remote, date, expected in (("Waiting for Signature", "", "waiting_for_signature"),
                                   ("In Progress", "", "in_progress"),
                                   ("In Progress", "2026-12-01", "foc_set"),
                                   ("Completed", "2026-12-01", "completed")):
        w.twilio.port_status, w.twilio.port_date = remote, date
        assert porting.refresh(w.rt, w.a, w.client, port_id) == expected
    assert w.rows("SELECT foc_date FROM port_requests")[0]["foc_date"] == "2026-12-01"
    ported = w.rows("SELECT mode, business_phone, status FROM phone_numbers WHERE number = '+15595554444'")
    assert ported == [{"mode": "main_line", "business_phone": "+15595559999", "status": "active"}]


def test_port_rejected_keeps_the_reason(w):
    port_id = porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=BILL)
    w.twilio.port_status, w.twilio.port_reason = "Action Required", "PIN does not match"
    assert porting.refresh(w.rt, w.a, w.client, port_id) == "rejected"
    assert w.rows("SELECT reason FROM port_requests")[0]["reason"] == "PIN does not match"


def test_port_pin_sealed(w):
    porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=BILL)
    raw = w.crm.store.path.read_bytes()
    for secret in (b"ACCT-998877", b"4321", BILL):
        assert secret not in raw
    shown = porting.summary(w.rt, w.owner, w.a, w.client)
    assert shown[0]["pin"] == "set" and "998877" not in str(shown)


def test_port_needs_authorized_person_and_a_bill(w):
    with pytest.raises(Invalid):
        porting.submit(w.rt, w.owner, w.a, w.client, {**PORT, "authorized_email": ""}, bill=BILL)
    with pytest.raises(Invalid):
        porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=b"")
    with pytest.raises(Invalid):
        porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=b"not a pdf")
    staff = w.staff()
    from gambit.crm.service import Forbidden, NotFound
    with pytest.raises((Forbidden, NotFound)):
        porting.submit(w.rt, staff, w.a, w.client, PORT, bill=BILL)


def test_port_status_is_polled_by_the_worker(w):
    porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=BILL)
    w.twilio.port_status = "Waiting for Signature"
    porting.poll_all(w.msg, w.rt)
    assert w.rows("SELECT status FROM port_requests")[0]["status"] == "waiting_for_signature"


def test_port_bill_upload_reads_as_pdf():
    assert porting.looks_like_pdf(io.BytesIO(BILL).read()) and not porting.looks_like_pdf(b"<html>")

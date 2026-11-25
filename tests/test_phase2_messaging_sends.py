"""Phase 2 messaging fixes (2026-11-23): subjects never carry a line break, a key that cannot be opened fails the row
with a reason, a neutral message for a domain in use, quiet hours in the customer's own time zone, a failing
missed-call automation never breaks the call, and the unmatched email page."""

from __future__ import annotations

import logging
from email.message import EmailMessage
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.service import Invalid
from gambit.messaging import calls, email_domains, email_inbound, email_send, notify, numbers, outbox, rules
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.secrets import SealError
from gambit.messaging.worker import Worker

NUMBER = "+15595550000"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.solwise.example", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.aws, world.twilio = world.rt.msg, world.rt.fake_aws, world.rt.fake_twilio
    return world


def verified(w):
    email_domains.add(w.rt, w.owner, w.a, w.client, "valleyplumbing.example", "Valley Plumbing", "hello")
    w.aws.identities["valleyplumbing.example"] = "SUCCESS"
    email_domains.check(w.rt, w.owner, w.a, w.client)


# ---------------------------------------------------------------- 6. subjects and SealError
def test_phase2_subject_line_breaks_are_removed(w):
    verified(w)
    bo = w.contact(first_name="Bo", email="bo@customer.example")
    w.msg.queue(w.owner, w.a, w.client, bo, channel="email", body="Hello", subject="Quote\r\nBcc: evil@x.example")
    assert w.rows("SELECT subject FROM messages")[0]["subject"] == "Quote Bcc: evil@x.example"
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    assert w.rows("SELECT status FROM outbox")[0]["status"] == "sent"


def test_phase2_build_and_notice_never_raise_on_line_breaks(w):
    mail = email_send.build(from_name="V", from_address="hello@v.example", to="bo@c.example", subject="A\nB",
                            body="x", reply_to="r@v.example", business="V", postal_address="1 Main",
                            unsubscribe_url="https://v.example/u")
    assert mail["Subject"] == "A B"
    with w.crm.transaction() as conn:
        notify.queue_notice(conn, w.a, w.client, to="owner@v.example", subject="Call\nsummary", body="b", key="n1",
                            now=w.msg.now())
    assert "\n" not in w.rows("SELECT json_extract(payload, '$.subject') AS s FROM outbox")[0]["s"]


def test_phase2_seal_error_fails_the_row_with_a_reason(w, monkeypatch):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    w.crm.record_consent(w.owner, w.a, w.client, ann, channel="sms", status="opted_in", source="form", evidence="Form")

    def sealed_out(conn, row, msg):
        raise SealError("A stored secret could not be opened with this key.")
    monkeypatch.setitem(outbox.SENDERS, "sms", sealed_out)
    w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Hi")
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    row = w.rows("SELECT status, error FROM outbox")[0]
    assert row["status"] == "failed" and "key" in row["error"]
    assert w.rows("SELECT status FROM messages WHERE direction = 'out'")[0]["status"] == "failed"


# ---------------------------------------------------------------- 10. domains, imports, quiet hours
def test_phase2_domain_in_use_message_is_neutral(w):
    client_b = w.crm.create_client(w.owner_b, w.b, name="Bay Roofing")
    email_domains.add(w.rt, w.owner_b, w.b, client_b, "shared.example", "Bay", "hello")
    before = len(w.aws.called("create_identity"))
    with pytest.raises(Invalid) as err:
        email_domains.add(w.rt, w.owner, w.a, w.client, "shared.example", "Valley", "hello")
    assert "another client" not in str(err.value) and "-" not in str(err.value)
    assert len(w.aws.called("create_identity")) == before   # refused before Amazon is asked


def test_phase2_calls_imports_datetime_normally():
    source = Path(calls.__file__).read_text(encoding="utf-8")
    assert "__import__" not in source


@pytest.mark.parametrize("phone,zone", [("+12125550100", "America/New_York"), ("+13125550100", "America/Chicago"),
                                        ("+16025550100", "America/Phoenix"), ("+15595550100", "America/Los_Angeles"),
                                        ("+18085550100", "Pacific/Honolulu"), ("+19995550100", "America/Denver"),
                                        ("", "America/Denver")])
def test_phase2_zone_from_area_code(phone, zone):
    assert rules.zone_for(phone, "America/Denver") == zone


def test_phase2_quiet_hours_use_the_contacts_zone(w):
    w.ready_sms()
    ny = w.contact(first_name="Ny", phone="212-555-0100")
    la = w.contact(first_name="La", phone="559-555-0102")
    for c in (ny, la):
        w.crm.record_consent(w.owner, w.a, w.client, c, channel="sms", status="opted_in", source="form", evidence="Form")
    w.clock.now = "2026-11-24T03:30:00+00:00"   # 7:30 pm in Fresno, 10:30 pm in New York
    w.msg.queue(w.owner, w.a, w.client, ny, channel="sms", body="Hi", automatic=True)
    w.msg.queue(w.owner, w.a, w.client, la, channel="sms", body="Hi", automatic=True)
    after = {r["contact_id"]: r["send_after"] for r in w.rows("SELECT contact_id, send_after FROM outbox")}
    assert after[ny] == "2026-11-24T13:00:00"   # 8 am in New York
    assert after[la] == "2026-11-24T03:30:00"


def test_phase2_send_time_recheck_uses_the_contacts_zone(w, monkeypatch):
    w.ready_sms()
    ny = w.contact(first_name="Ny", phone="212-555-0100")
    w.crm.record_consent(w.owner, w.a, w.client, ny, channel="sms", status="opted_in", source="form", evidence="Form")
    w.msg.queue(w.owner, w.a, w.client, ny, channel="sms", body="Hi", automatic=True)   # 1 pm in New York: due now
    sent = []
    monkeypatch.setitem(outbox.SENDERS, "sms", lambda conn, row, msg: sent.append(row["id"]) or "SM1")
    w.clock.now = "2026-11-24T03:30:00+00:00"   # picked up late, at 10:30 pm in New York
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    assert sent == [] and w.rows("SELECT send_after FROM outbox")[0]["send_after"] == "2026-11-24T13:00:00"


# ---------------------------------------------------------------- 11. a failing missed-call automation
def test_phase2_missed_call_hook_failure_does_not_break_the_call(w, monkeypatch, caplog):
    numbers.buy(w.rt, w.owner, w.a, w.client, NUMBER)

    def broken(crm, client_id, contact_id):
        with crm.transaction() as conn:
            conn.execute("UPDATE contacts SET first_name = 'Half done' WHERE id = ?", (contact_id,))
        raise RuntimeError("automation broke")
    monkeypatch.setattr(calls, "MISSED_HOOKS", [broken])
    with caplog.at_level(logging.WARNING):
        twiml = calls.handle_voice(w.rt, {"AccountSid": "ACfake", "CallSid": "CA1", "From": "+15595550101", "To": NUMBER,
                                          "CallStatus": "ringing"})
    assert "<Record" in twiml or "<Dial" in twiml
    assert w.rows("SELECT outcome FROM calls")[0]["outcome"] in ("voicemail", "retell")
    assert w.rows("SELECT first_name FROM contacts WHERE phone = '+15595550101'")[0]["first_name"] != "Half done"
    assert any(r.levelno == logging.WARNING and "RuntimeError" in r.getMessage() for r in caplog.records)
    assert "+15595550101" not in caplog.text


# ---------------------------------------------------------------- 9. the unmatched email page
@pytest.fixture
def web(tmp_path):
    from test_agency_web import AgencyEnv
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    rt = env.app.config["MESSAGING_RUNTIME"]
    rt.crm.set_agency_messaging(agency, rt.sealer, bucket="solwise-inbound", aws_account="1")
    contact = env.svc.create_contact(actor, agency, c, first_name="Bo", email="bo@customer.example")
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"] = "stranger@x.example", "hello@v.example", "Question"
    mail.set_content("Can you come Tuesday?")
    rt.fake_aws.objects[("solwise-inbound", "mail/9")] = mail.as_bytes()
    email_inbound.process_object(rt, agency, "solwise-inbound", "mail/9", rt.fake_aws)
    uid = rt.crm.store.connect().execute("SELECT id FROM unmatched_email").fetchone()[0]
    return env, client, agency, c, contact, rt, uid


def test_phase2_unmatched_page_open_and_assign(web):
    env, client, agency, c, contact, rt, uid = web
    from test_agency_web import text
    health = text(client.get("/agency/health"))
    assert f"/agency/health/unmatched/{uid}" in health
    page = text(client.get(f"/agency/health/unmatched/{uid}"))
    assert "stranger@x.example" in page and "Tuesday" not in page   # nothing fetched on a plain visit
    opened = text(client.post(f"/agency/health/unmatched/{uid}", data={"csrf": env.csrf(client), "op": "open"}))
    assert "Tuesday" in opened
    done = client.post(f"/agency/health/unmatched/{uid}", data={"csrf": env.csrf(client), "op": "assign",
                                                               "client_id": str(c), "email": "bo@customer.example"})
    assert done.status_code == 302
    conn = rt.crm.store.connect()
    assert conn.execute("SELECT COUNT(*) FROM unmatched_email").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE direction = 'in'").fetchone()[0] == 1


def test_phase2_unmatched_page_owner_only_and_csrf(web):
    env, client, agency, c, contact, rt, uid = web
    assert client.post(f"/agency/health/unmatched/{uid}", data={"op": "open"}).status_code == 403
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.get(f"/agency/health/unmatched/{uid}").status_code == 404
    assert client.get("/agency/health/unmatched/99999").status_code == 404


# ---------------------------------------------------------------- 12. provider failures logged at WARNING, code only
def test_phase2_webhook_provider_failure_logged_as_warning_with_code(tmp_path, caplog):
    from flask import Flask

    from gambit.crm.store import CrmStore
    from gambit.integrations.http import ProviderError
    from gambit.messaging import verify
    from gambit.messaging.events import EventStore
    from gambit.web.hooks_routes import HookDeps, register_hook_routes

    def handle(kind, payload):
        raise ProviderError("denied", 403)
    deps = HookDeps(events=EventStore(CrmStore(tmp_path / "crm.db")), public_url="https://solwise.example",
                    token_for=lambda sid: "tok", fetch_cert=lambda url: b"", handle=handle)
    app = Flask(__name__)
    register_hook_routes(app, deps=lambda: deps)
    form = {"AccountSid": "AC1", "MessageSid": "SM1", "From": "+15595550101", "To": NUMBER, "Body": "secret words"}
    sig = verify.twilio_signature("https://solwise.example/hooks/twilio/sms", form, "tok")
    with caplog.at_level(logging.WARNING):
        app.test_client().post("/hooks/twilio/sms", data=form, headers={"X-Twilio-Signature": sig})
    [record] = [r for r in caplog.records if "handler failed" in r.getMessage()]
    assert record.levelno == logging.WARNING and "denied" in record.getMessage() and record.exc_info is None
    assert "+15595550101" not in caplog.text and "secret words" not in caplog.text


# ---------------------------------------------------------------- automation reminders re-checked at send time
START = "2026-11-25T17:00:00"


def reminder(w, status="booked", start=START):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    w.crm.record_consent(w.owner, w.a, w.client, ann, channel="sms", status="opted_in", source="form", evidence="Form")
    now = w.msg.now()
    with w.crm.transaction() as conn:
        appt = conn.execute("INSERT INTO appointments (agency_id, client_id, contact_id, title, start_utc, end_utc, status, "
                            "manage_token, created_at, updated_at) VALUES (?, ?, ?, 'Visit', ?, ?, ?, 'tok', ?, ?)",
                            (w.a, w.client, ann, start, "2026-11-25T18:00:00", status, now, now)).lastrowid
        flow = conn.execute("INSERT INTO workflows (agency_id, client_id, name, trigger, created_at, updated_at) "
                            "VALUES (?, ?, 'Reminders', 'booked', ?, ?)", (w.a, w.client, now, now)).lastrowid
        run = conn.execute("INSERT INTO workflow_runs (agency_id, client_id, workflow_id, contact_id, appointment_id, "
                           "next_at, started_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (w.a, w.client, flow, ann, appt, now, now)).lastrowid
    w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="See you tomorrow", automatic=True,
                idempotency_key=f"wf:{run}:2:sms:{START}")
    return appt


@pytest.mark.parametrize("change,reason", [("UPDATE appointments SET status = 'cancelled' WHERE id = ?", "cancelled"),
                                           ("UPDATE appointments SET start_utc = '2026-11-26T17:00:00' WHERE id = ?",
                                            "moved"),
                                           ("DELETE FROM appointments WHERE id = ?", "cancelled")])
def test_phase2_automation_reminder_dropped_when_appointment_changed(w, monkeypatch, change, reason):
    appt = reminder(w)
    with w.crm.transaction() as conn:   # an overnight change the automation did not catch
        conn.execute(change, (appt,))
    sent = []
    monkeypatch.setitem(outbox.SENDERS, "sms", lambda conn, row, msg: sent.append(row["id"]) or "SM1")
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    row = w.rows("SELECT status, error FROM outbox")[0]
    assert sent == [] and row["status"] == "cancelled" and reason in row["error"]


def test_phase2_automation_reminder_sent_when_appointment_unchanged(w, monkeypatch):
    reminder(w)
    sent = []
    monkeypatch.setitem(outbox.SENDERS, "sms", lambda conn, row, msg: sent.append(row["id"]) or "SM1")
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    assert len(sent) == 1


# ---------------------------------------------------------------- a suspended agency's queued sends are held
def test_phase2_suspended_agency_sends_are_held_not_failed(w, monkeypatch):
    """Review R1 (2026-11-23) changed this: suspending cancels what is queued (no old blast after the suspension lifts);
    a row already claimed by the worker at that moment is put back in the queue, never failed, and goes once lifted."""
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    w.crm.record_consent(w.owner, w.a, w.client, ann, channel="sms", status="opted_in", source="form", evidence="Form")
    w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Queued before")
    w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Being sent")
    sent = []
    monkeypatch.setitem(outbox.SENDERS, "sms", lambda conn, row, msg: sent.append(row["agency_id"]) or "SM1")
    with w.crm.transaction() as conn:   # the worker claimed the second one just before the suspension
        conn.execute("UPDATE outbox SET status = 'sending' WHERE id = (SELECT MAX(id) FROM outbox)")
    w.crm.suspend_agency(w.a, "unpaid")
    statuses = [r["status"] for r in w.rows("SELECT status FROM outbox ORDER BY id")]
    assert statuses == ["cancelled", "sending"]
    claimed = w.rows("SELECT * FROM outbox ORDER BY id")[1]
    outbox.send_one(w.msg, claimed)
    assert sent == [] and w.rows("SELECT status FROM outbox ORDER BY id")[1]["status"] == "queued"
    worker = Worker(w.crm.store, w.msg, backfill_every=10**9)
    worker.tick()
    assert sent == []
    w.crm.unsuspend_agency(w.a)
    worker.tick()
    assert sent == [w.a] and [r["status"] for r in w.rows("SELECT status FROM outbox ORDER BY id")] == ["cancelled", "sent"]

"""AI receptionist call data and results reports (project 6): Retell webhooks verified with the agency's key, calls kept
on the contact's conversation, summary emails to the business, and the results report for a period."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.errors import Forbidden, NotFound
from gambit.messaging import numbers
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.worker import Worker
from gambit.results import report, retell

NUMBER, RETELL = "+15595550000", "+15595558888"
KEY = "retell-test-key"


def signed(body: str, key: str = KEY, ts: int | None = None) -> str:
    stamp = str(ts if ts is not None else int(time.time() * 1000))
    return f"v={stamp},d={hmac.new(key.encode(), (body + stamp).encode(), hashlib.sha256).hexdigest()}"


def event(call_id="call_1", caller="+15595550199", summary="Wants a quote for a water heater.", kind="call_analyzed"):
    return {"event": kind, "call": {"call_id": call_id, "from_number": caller, "to_number": RETELL, "direction": "inbound",
                                    "start_timestamp": 1_795_000_000_000, "end_timestamp": 1_795_000_090_000,
                                    "transcript": "Agent: Hello\nUser: My heater leaks", "recording_url":
                                    "https://retell.example/rec.wav", "call_analysis": {"call_summary": summary,
                                                                                        "user_sentiment": "Positive",
                                                                                        "call_successful": True}}}


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.x", None, Fernet.generate_key().decode(), None), world.crm,
                                start_worker=False)
    world.msg = world.rt.msg
    numbers.buy(world.rt, world.owner, world.a, world.client, NUMBER)
    with world.crm.transaction() as conn:
        conn.execute("UPDATE phone_numbers SET retell_number = ?", (RETELL,))
    world.crm.set_agency_messaging(world.a, world.rt.sealer, sender_email="alerts@agency.example")
    retell.set_key(world.crm, world.rt.sealer, world.a, KEY)
    return world


# ---------------------------------------------------------------- Retell
def test_signature_checks():
    body = json.dumps(event())
    assert retell.signature_ok(body, signed(body), KEY)
    assert not retell.signature_ok(body, signed(body, "other"), KEY)
    assert not retell.signature_ok(body + " ", signed(body), KEY)
    assert not retell.signature_ok(body, signed(body, ts=int(time.time() * 1000) - 10 * 60 * 1000), KEY)


def test_analyzed_call_lands_on_the_contact_and_conversation(w):
    body = json.dumps(event())
    assert retell.handle(w.crm, w.rt.sealer, body, signed(body)) == "stored"
    row = w.rows("SELECT summary, duration, successful, transcript FROM ai_calls")[0]
    assert row["summary"].startswith("Wants a quote") and row["duration"] == 90 and row["successful"] == 1
    contact = w.rows("SELECT phone, source FROM contacts")[0]
    assert contact == {"phone": "+15595550199", "source": "AI receptionist"}
    conv = w.rows("SELECT id, unread FROM conversations")[0]
    items = w.msg.get_conversation(w.owner, w.a, w.client, conv["id"])["items"]
    assert [i["kind"] for i in items] == ["ai_call"]
    retell.handle(w.crm, w.rt.sealer, body, signed(body))   # sent again: one row
    assert len(w.rows("SELECT id FROM ai_calls")) == 1


def test_forged_or_unknown_events_are_refused(w):
    body = json.dumps(event())
    assert retell.handle(w.crm, w.rt.sealer, body, signed(body, "attacker")) == "refused"
    other = json.dumps({**event(call_id="call_2"), "call": {**event()["call"], "call_id": "call_2", "to_number": "+15550000000"}})
    assert retell.handle(w.crm, w.rt.sealer, other, signed(other)) == "unknown number"
    assert w.rows("SELECT id FROM ai_calls") == [] and w.rows("SELECT id FROM contacts") == []


def test_summary_email_goes_to_the_business(w):
    report.set_reporting(w.crm, w.owner, w.a, w.client, summary_email="owner@valley.example", report_email="",
                         monthly=False)
    body = json.dumps(event())
    retell.handle(w.crm, w.rt.sealer, body, signed(body))
    Worker(w.crm.store, w.msg, holder="w1", backfill_every=10**9).tick()
    raw = w.rt.fake_aws.sent[-1]
    assert raw["to"] == "owner@valley.example" and raw["from"] == "alerts@agency.example"
    assert b"Wants a quote" in raw["raw"]


# ---------------------------------------------------------------- results report
def test_report_counts_one_clients_activity(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO calls (agency_id, client_id, twilio_sid, outcome, at) VALUES (?, ?, 'CA1', 'retell', "
                     "'2026-11-23T17:00:00'), (?, ?, 'CA2', 'answered', '2026-11-23T18:00:00')", (w.a, w.client, w.a, w.client))
        conv = w.msg.conversation_for(conn, w.a, w.client, ann)
        conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, status, at) "
                     "VALUES (?, ?, ?, 'sms', 'out', 'Hi', 'delivered', '2026-11-23T18:30:00')", (w.a, w.client, conv))

    from gambit.automations import pipelines
    deal = pipelines.add_deal(w.crm, w.owner, w.a, w.client, contact_id=ann, title="Job", value="500")
    won = next(st for st in pipelines.board(w.crm, w.owner, w.a, w.client)["stages"] if st["kind"] == "won")
    pipelines.move_deal(w.crm, w.owner, w.a, w.client, deal, won["id"])
    body = json.dumps(event())
    retell.handle(w.crm, w.rt.sealer, body, signed(body))
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO calls (agency_id, client_id, twilio_sid, outcome, at) VALUES (?, ?, 'CA9', 'retell', "
                     "'2026-11-23T17:00:00')", (w.a, other))
    got = report.build(w.crm, w.owner, w.a, w.client, start="2026-11-01", end="2026-12-01")
    n = got["numbers"]
    assert n["calls"] == 2 and n["missed"] == 1 and n["ai_calls"] == 1 and n["texts_sent"] == 1
    assert n["deals_won"] == 1 and n["won_cents"] == 50000 and n["new_contacts"] >= 1
    assert "cost_micro" in got
    staff_view = report.build(w.crm, w.staff(), w.a, w.client, start="2026-11-01", end="2026-12-01")
    assert "cost_micro" not in staff_view
    with pytest.raises(NotFound):
        report.build(w.crm, w.owner_b, w.b, w.client, start="2026-11-01", end="2026-12-01")


def test_report_email_on_a_press_and_monthly(w):
    report.set_reporting(w.crm, w.owner, w.a, w.client, summary_email="", report_email="owner@valley.example", monthly=True)
    report.email_report(w.crm, w.owner, w.a, w.client, start="2026-11-01", end="2026-12-01", url=w.msg.url)
    w.clock.now = "2026-12-01T17:00:00+00:00"
    report.monthly(w.msg)
    report.monthly(w.msg)   # once a month only
    rows = w.rows("SELECT payload FROM outbox WHERE channel = 'notify_email' ORDER BY id")
    subjects = [json.loads(r["payload"])["subject"] for r in rows]
    assert len(subjects) == 2 and all("Valley Plumbing" in s for s in subjects)
    with pytest.raises(Forbidden):
        report.set_reporting(w.crm, w.staff(), w.a, w.client, summary_email="x@y.example", report_email="", monthly=False)

"""Rehearsal of one client's free week, end to end, before a real client sees it (2026-11-23, owner: "do all four").

One plumbing client on the agency's account, in the order the owner will run the real week: a missed call goes to the
AI receptionist and the caller gets a text back, the AI call lands on the contact, the caller books a free estimate,
a neighbour fills in the quote form, the job is finished and a review request goes out, the Day 7 results report is
built and emailed, and the first invoice is paid by card. Every outside service is a fake (Twilio, Amazon SES, Retell,
Stripe); the worker ticks between steps as it would every few seconds live."""

from __future__ import annotations

import json
from datetime import date

import pytest
from cryptography.fernet import Fernet
from messaging_support import World
from test_results import KEY, signed

from gambit.automations import engine, workflows
from gambit.capture import forms
from gambit.capture.booking import Capture
from gambit.messaging import calls, numbers
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.worker import Worker
from gambit.money import billing
from gambit.money.stripe import FakeAgencyStripe
from gambit.results import report, retell

NUMBER, RETELL = "+15595550000", "+15595558888"
CALLER = "+15595550199"
HOURS = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")}
QUOTE = [{"key": "name", "label": "Name", "required": True}, {"key": "email", "label": "Email", "required": True},
         {"key": "phone", "label": "Phone"}]


@pytest.fixture
def week(tmp_path):
    w = World(tmp_path, now="2026-11-30T18:00:00+00:00")   # Monday 10:00 in Los Angeles, day 1
    w.rt = MessagingRuntime(MessagingConfig("demo", "reply.x", None, Fernet.generate_key().decode(), None), w.crm,
                            start_worker=False)
    w.msg = w.rt.msg
    # Agency setup before the week (the runbook's "Day 0")
    w.crm.set_agency_messaging(w.a, w.rt.sealer, sender_email="alerts@agency.example")
    retell.set_key(w.crm, w.rt.sealer, w.a, KEY)
    w.stripe = FakeAgencyStripe()
    billing.set_stripe(w.crm, w.rt.sealer, w.a, key="sk_test_agency", webhook_secret="whsec_agency")
    number = numbers.buy(w.rt, w.owner, w.a, w.client, NUMBER)
    numbers.update_routing(w.rt, w.owner, w.a, w.client, number, mode="forwarding", business_phone="559-555-9999",
                           ring_seconds=20, retell_number="559-555-8888", textback="", recording=False, screening=True)
    with w.crm.transaction() as conn:   # texting registration approved by the carriers
        conn.execute("UPDATE messaging_accounts SET a2p_status = 'approved', messaging_service_sid = 'MGsvc' "
                     "WHERE client_id = ?", (w.client,))
    w.ready_email()
    w.cap = Capture(w.crm, msg=w.msg)
    w.slug = w.crm.get_client(w.owner, w.a, w.client)["slug"]
    pat = w.cap.add_person(w.owner, w.a, w.client, name="Pat", hours=HOURS)
    w.cap.add_type(w.owner, w.a, w.client, name="Free estimate", minutes=60, people=[pat])
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE)
    workflows.from_template(w.crm, w.owner, w.a, w.client, "quote_reply")
    workflows.set_review(w.crm, w.owner, w.a, w.client, link="https://g.page/r/valley/review", message="")
    workflows.from_template(w.crm, w.owner, w.a, w.client, "review_after_job")
    report.set_reporting(w.crm, w.owner, w.a, w.client, summary_email="owner@valley.example",
                         report_email="owner@valley.example", monthly=False)
    w.worker = Worker(w.crm.store, w.msg, holder="w1", backfill_every=10**9)
    return w


def tick(w):
    engine.run_due(w.msg)
    w.worker.tick()


def emails_to(w, address):
    return [m for m in w.rt.fake_aws.sent if m["to"] == address]


def test_one_clients_free_week_end_to_end(week):
    w = week

    # Day 1, 10:00: a customer calls, nobody picks up, the call goes to the AI receptionist and they get a text back.
    twiml = calls.handle_voice(w.rt, {"AccountSid": "ACfake", "CallSid": "CA1", "From": CALLER, "To": NUMBER,
                                      "CallStatus": "ringing"})
    assert f"<Number>{RETELL}</Number>" in twiml
    [call] = w.rows("SELECT outcome, from_number FROM calls")
    assert call == {"outcome": "retell", "from_number": CALLER}
    tick(w)
    [textback] = w.rows("SELECT m.body, o.status FROM outbox o JOIN messages m ON m.id = o.message_id "
                        "WHERE o.channel = 'sms'")
    assert "Valley Plumbing" in textback["body"] and textback["body"].endswith("Reply STOP to opt out.")
    assert textback["status"] == "sent"

    # The AI call's notes reach the contact, and the business gets the summary by email.
    body = json.dumps({"event": "call_analyzed", "call": {
        "call_id": "call_1", "from_number": CALLER, "to_number": RETELL, "direction": "inbound",
        "start_timestamp": 1_795_000_000_000, "end_timestamp": 1_795_000_090_000, "transcript": "User: my heater leaks",
        "recording_url": "https://retell.example/rec.wav",
        "call_analysis": {"call_summary": "Water heater leaking, wants an estimate.", "user_sentiment": "Positive",
                          "call_successful": True}}})
    assert retell.handle(w.crm, w.rt.sealer, body, signed(body)) == "stored"
    tick(w)
    assert any(b"Water heater leaking" in m["raw"] for m in emails_to(w, "owner@valley.example"))
    assert len(w.rows("SELECT id FROM contacts WHERE phone = ?", CALLER)) == 1   # one person, not two

    # Day 1, afternoon: the caller books a free estimate on the booking page for Wednesday.
    start = w.cap.free_times(w.slug, "free-estimate", start=date(2026, 12, 2), days=1)["2026-12-02"][0]["start"]
    w.cap.book(w.slug, "free-estimate", start, name="Ann Lee", phone="559-555-0199", email="ann@x.example")
    tick(w)
    assert len(w.rows("SELECT id FROM contacts WHERE phone = ?", CALLER)) == 1   # the booking found the caller
    assert emails_to(w, "ann@x.example"), "the booking confirmation reached Ann"

    # Day 2: a neighbour fills in the quote form and the automation answers at once.
    w.clock.now = "2026-12-01T18:00:00+00:00"
    forms.submit(w.cap, w.slug, "quote", {"name": "Bo Diaz", "email": "bo@x.example"}, sms_ok=False)
    tick(w)
    assert any(b"Hi Bo" in m["raw"] for m in emails_to(w, "bo@x.example"))

    # Day 3: the estimate is done and marked completed; two hours later the review request goes out.
    w.clock.now = "2026-12-02T19:00:00+00:00"
    appt = w.rows("SELECT id FROM appointments")[0]["id"]
    w.cap.set_status(w.owner, w.a, w.client, appt, "completed")
    tick(w)
    w.clock.now = "2026-12-02T22:00:00+00:00"
    tick(w)
    review = [r["body"] for r in w.rows("SELECT m.body FROM outbox o JOIN messages m ON m.id = o.message_id "
                                        "WHERE o.status = 'sent' ORDER BY o.id")]
    assert any("https://g.page/r/valley/review" in b for b in review)

    # Day 7: the results report counts the week and is emailed to the business.
    w.clock.now = "2026-12-06T18:00:00+00:00"
    got = report.build(w.crm, w.owner, w.a, w.client, start="2026-11-30", end="2026-12-07")
    n = got["numbers"]
    assert n["calls"] == 1 and n["missed"] == 1 and n["ai_calls"] == 1
    assert n["texts_sent"] >= 1 and n["new_contacts"] >= 2
    report.email_report(w.crm, w.owner, w.a, w.client, start="2026-11-30", end="2026-12-07", url=w.msg.url)
    tick(w)
    assert any(b"Valley Plumbing" in m["raw"] for m in emails_to(w, "owner@valley.example")[1:])

    # Day 7: the first invoice goes out and is paid by card on the agency's own Stripe.
    inv = billing.create_invoice(w.crm, w.owner, w.a, w.client, title="First month", to_email="owner@valley.example",
                                 due_date="2026-12-15",
                                 lines=[{"description": "Missed call text back and booking", "quantity": 1, "unit": "497"}])
    billing.send_invoice(w.crm, w.owner, w.a, w.client, inv, url=w.msg.url)
    paid_link = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)
    billing.start_checkout(w.crm, w.rt.sealer, w.stripe, paid_link["pay_token"], base="https://solwise.example")
    session = w.stripe.sessions[-1]
    event = {"type": "checkout.session.completed", "data": {"object": {
        "id": session["id"], "mode": "payment", "payment_status": "paid", "amount_total": paid_link["total_cents"],
        "metadata": session["metadata"]}}}
    assert billing.handle_webhook(w.crm, w.rt.sealer, w.stripe, w.a, json.dumps(event).encode(), "ok") == "paid"
    assert billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["status"] == "paid"
    assert w.rows("SELECT amount_cents FROM payments") == [{"amount_cents": 49700}]

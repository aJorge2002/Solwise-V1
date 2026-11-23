"""Fixes from the independent review of projects 4 to 8 (C1, I2 to I8): each test reproduces one finding."""

from __future__ import annotations

import json
from datetime import date

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.automations import engine, workflows
from gambit.capture import chat, forms
from gambit.capture.booking import Capture
from gambit.crm.errors import NotFound
from gambit.messaging.secrets import Sealer
from gambit.money import billing
from gambit.money.stripe import AgencyStripe, FakeAgencyStripe, SignatureError

HOURS = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")}
QUOTE = [{"key": "name", "label": "Name", "required": True}, {"key": "email", "label": "Email", "required": True},
         {"key": "phone", "label": "Phone"}]


class LaxStripe(FakeAgencyStripe):
    """Accepts any signature (as a library would with an empty secret)."""

    def parse_event(self, secret, payload, signature):
        return json.loads(payload)


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")
    world.ready_sms()
    world.ready_email()
    world.cap = Capture(world.crm, msg=world.msg)
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    world.sealer = Sealer(Fernet.generate_key().decode())
    return world


def sent(w):
    return [dict(r) for r in w.rows("SELECT m.body FROM outbox o JOIN messages m ON m.id = o.message_id ORDER BY o.id")]


# ---------------------------------------------------------------- C1 forged Stripe events
def test_no_webhook_secret_means_every_event_is_refused(w):
    billing.set_stripe(w.crm, w.sealer, w.a, key="sk_test", webhook_secret="")
    inv = billing.create_invoice(w.crm, w.owner, w.a, w.client, title="X", to_email="o@v.example", due_date="",
                                 lines=[{"description": "Setup", "quantity": 1, "unit": "100"}])
    billing.send_invoice(w.crm, w.owner, w.a, w.client, inv, url=lambda p: p)
    token = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["pay_token"]
    forged = {"type": "checkout.session.completed", "data": {"object": {"id": "cs_forged", "mode": "payment",
              "payment_status": "paid", "amount_total": 1, "metadata": {"invoice": token}}}}
    assert billing.handle_webhook(w.crm, w.sealer, LaxStripe(), w.a, json.dumps(forged).encode(), "x") == "refused"
    assert billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["status"] == "sent"
    with pytest.raises(SignatureError):
        AgencyStripe().parse_event("", b"{}", "t=1,v1=abc")


def test_a_paid_event_must_be_our_session_and_the_full_amount(w):
    billing.set_stripe(w.crm, w.sealer, w.a, key="sk_test", webhook_secret="whsec")
    inv = billing.create_invoice(w.crm, w.owner, w.a, w.client, title="X", to_email="o@v.example", due_date="",
                                 lines=[{"description": "Setup", "quantity": 1, "unit": "100"}])
    billing.send_invoice(w.crm, w.owner, w.a, w.client, inv, url=lambda p: p)
    token = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["pay_token"]
    stripe = FakeAgencyStripe()
    billing.start_checkout(w.crm, w.sealer, stripe, token, base="https://s.example")
    session = stripe.sessions[-1]["id"]
    for sid, amount in (("cs_other", 10000), (session, 1)):
        event = {"type": "checkout.session.completed", "data": {"object": {"id": sid, "mode": "payment",
                 "payment_status": "paid", "amount_total": amount, "metadata": {"invoice": token}}}}
        assert billing.handle_webhook(w.crm, w.sealer, stripe, w.a, json.dumps(event).encode(), "ok") == "ignored"
    assert billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["status"] == "sent"


# ---------------------------------------------------------------- I2 opt in only for the number typed
def test_form_opt_in_never_lands_on_a_different_stored_phone(w):
    john = w.contact(first_name="John", email="john@x.example", phone="559-555-0111")
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE, sms_text="Text me. Reply STOP to opt out.")
    forms.submit(w.cap, w.slug, "quote", {"name": "John", "email": "john@x.example", "phone": "559-555-0999"}, sms_ok=True)
    assert w.crm.current_consent(w.owner, w.a, w.client, john)["sms"] == "unknown"
    assert w.rows("SELECT last_inbound_sms FROM conversations")[0]["last_inbound_sms"] == ""


# ---------------------------------------------------------------- I3 / I4 reminders follow the appointment
def _booking(w):
    pat = w.cap.add_person(w.owner, w.a, w.client, name="Pat", hours=HOURS)
    w.cap.add_type(w.owner, w.a, w.client, name="Free estimate", minutes=60, people=[pat])
    workflows.from_template(w.crm, w.owner, w.a, w.client, "reminders")


def _first(w, day):
    return w.cap.free_times(w.slug, "free-estimate", start=date.fromisoformat(day), days=1)[day][0]["start"]


def test_cancel_then_rebook_gets_reminders_again(w):
    _booking(w)
    first = w.cap.book(w.slug, "free-estimate", _first(w, "2026-12-02"), name="Ann", phone="559-555-0101", email="a@x.example")
    engine.run_due(w.msg)
    w.cap.cancel_by_token(first["token"])
    second = w.cap.book(w.slug, "free-estimate", _first(w, "2026-12-03"), name="Ann", phone="559-555-0101",
                        email="a@x.example")
    runs = w.rows("SELECT appointment_id, status FROM workflow_runs ORDER BY id")
    assert runs[0]["status"] == "stopped" and {"appointment_id": second["id"], "status": "active"} in runs


def test_a_moved_appointment_is_reminded_at_its_new_time(w):
    _booking(w)
    booked = w.cap.book(w.slug, "free-estimate", _first(w, "2026-12-02"), name="Ann", phone="559-555-0101",
                        email="a@x.example")
    engine.run_due(w.msg)
    w.cap.reschedule_by_token(booked["token"], _first(w, "2026-12-09"))
    before = len(sent(w))
    w.clock.now = "2026-12-01T17:00:00+00:00"   # the old reminder time
    engine.run_due(w.msg)
    assert len(sent(w)) == before
    w.clock.now = "2026-12-08T16:30:00+00:00"   # 24 hours before the new time
    engine.run_due(w.msg)
    assert len(sent(w)) == before + 1 and "Dec 9" in sent(w)[-1]["body"] and "tomorrow at Wed" not in sent(w)[-1]["body"]


# ---------------------------------------------------------------- I5 a chat visitor cannot take over a customer
def test_chat_details_matching_a_customer_do_not_merge(w):
    chat.set_chat(w.cap, w.owner, w.a, w.client, on=True, greeting="")
    john = w.contact(first_name="John", email="john@x.example")
    token, _ = chat.visitor_send(w.cap, w.slug, None, "What time is my appointment?")
    chat.visitor_details(w.cap, w.slug, token, name="John", email="john@x.example", phone="")
    convs = w.rows("SELECT contact_id FROM conversations")
    assert {"contact_id": john} not in convs
    visitor = w.rows("SELECT id, email FROM contacts WHERE id <> ?", john)[0]
    assert visitor["email"] == ""
    notes = w.rows("SELECT body FROM notes WHERE contact_id = ?", visitor["id"])
    assert notes and "john@x.example" in notes[0]["body"]


# ---------------------------------------------------------------- I6 the booking page says what really happens
def test_booking_page_wording(w):
    from pathlib import Path
    page = (Path(__file__).parents[1] / "src/gambit/web/templates/capture/booking.html").read_text(encoding="utf-8")
    assert "only about this booking" not in page and "may follow up" in page


# ---------------------------------------------------------------- I7 no call summary left after a contact delete
def test_contact_delete_removes_queued_business_notices_about_them(w):
    from gambit.messaging import notify
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    with w.crm.transaction() as conn:
        notify.queue_notice(conn, w.a, w.client, to="owner@valley.example", subject="Call from +15595550101",
                            body="Summary: Ann's heater", key="ai_call:1", now="2026-11-27T18:00:00", contact_id=ann)
    w.crm.delete_contact(w.owner, w.a, w.client, ann)
    assert all("5595550101" not in r["payload"] and "heater" not in r["payload"] for r in w.rows("SELECT payload FROM outbox"))


# ---------------------------------------------------------------- I8 a finished job cannot be cancelled by the old link
def test_customer_cannot_cancel_a_finished_or_past_appointment(w):
    _booking(w)
    booked = w.cap.book(w.slug, "free-estimate", _first(w, "2026-11-30"), name="Ann", phone="559-555-0101", email="")
    w.cap.set_status(w.owner, w.a, w.client, booked["id"], "completed")
    with pytest.raises(NotFound):
        w.cap.cancel_by_token(booked["token"])
    assert w.rows("SELECT status FROM appointments")[0]["status"] == "completed"

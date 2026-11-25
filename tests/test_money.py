"""Money (project 7): invoices with lines and rebilled usage, sending, paying by card through the agency's own Stripe
(fake), retainers, webhooks verified per agency, and the agency's money overview."""

from __future__ import annotations

import json

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.messaging.numbers import add_usage
from gambit.messaging.secrets import Sealer
from gambit.money import billing
from gambit.money.stripe import FakeAgencyStripe

LINES = [{"description": "Website and booking setup", "quantity": 1, "unit": "1,500"},
         {"description": "Missed call text back", "quantity": 2, "unit": "49.50"}]


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.sealer = Sealer(Fernet.generate_key().decode())
    world.stripe = FakeAgencyStripe()
    billing.set_stripe(world.crm, world.sealer, world.a, key="sk_test_agency", webhook_secret="whsec_agency", markup=20)
    world.crm.set_agency_messaging(world.a, world.sealer, sender_email="billing@agency.example")
    return world


def make(w, **extra):
    return billing.create_invoice(w.crm, w.owner, w.a, w.client, title="Setup", to_email="owner@valley.example",
                                  due_date="2026-12-15", lines=LINES, **extra)


def test_invoice_totals_numbers_and_isolation(w):
    inv = make(w)
    got = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)
    assert got["number"] == 1001 and got["total_cents"] == 150000 + 9900 and got["status"] == "draft"
    assert make(w) and billing.get_invoice(w.crm, w.owner, w.a, w.client, make(w))["number"] == 1003
    with pytest.raises(NotFound):
        billing.get_invoice(w.crm, w.owner_b, w.b, w.client, inv)
    with pytest.raises(Forbidden):
        make_staff = billing.create_invoice(w.crm, w.staff(), w.a, w.client, title="X", to_email="a@b.example",
                                            due_date="", lines=LINES)
        assert make_staff is None
    with pytest.raises(Invalid):
        billing.create_invoice(w.crm, w.owner, w.a, w.client, title="X", to_email="a@b.example", due_date="",
                               lines=[{"description": "", "quantity": 1, "unit": "5"}])


def test_usage_is_rebilled_with_the_markup(w):
    with w.crm.transaction() as conn:
        add_usage(conn, w.a, w.client, "2026-11", "sms_out", 24_600, quantity=2)
        add_usage(conn, w.a, w.client, "2026-11", "number", 1_150_000)
    inv = billing.create_invoice(w.crm, w.owner, w.a, w.client, title="November", to_email="o@v.example", due_date="",
                                 lines=[])
    billing.add_usage_lines(w.crm, w.owner, w.a, w.client, inv, month="2026-11")
    got = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)
    assert [l["description"] for l in got["lines"]] == ["Phone numbers (2026-11)", "Texts sent (2026-11)"]
    assert got["total_cents"] == round(1.1746 * 120)   # $1.1746 of usage plus 20 percent, in cents


def test_send_then_pay_by_card_through_stripe(w):
    inv = make(w)
    billing.send_invoice(w.crm, w.owner, w.a, w.client, inv, url=lambda p: "https://solwise.example" + p)
    got = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)
    assert got["status"] == "sent"
    notice = json.loads(w.rows("SELECT payload FROM outbox WHERE channel = 'notify_email'")[0]["payload"])
    assert notice["to"] == "owner@valley.example" and f"/pay/{got['pay_token']}" in notice["body"]
    public = billing.invoice_for_token(w.crm, got["pay_token"])
    assert public["client_name"] == "Valley Plumbing" and public["total_cents"] == got["total_cents"]
    url = billing.start_checkout(w.crm, w.sealer, w.stripe, got["pay_token"], base="https://solwise.example")
    call = w.stripe.sessions[-1]
    assert url.startswith("https://checkout.stripe.example/") and call["key"] == "sk_test_agency"
    assert call["amount_cents"] == got["total_cents"] and call["mode"] == "payment"
    event = {"type": "checkout.session.completed", "data": {"object": {"id": call["id"], "mode": "payment",
             "payment_status": "paid", "amount_total": got["total_cents"], "metadata": call["metadata"]}}}
    assert billing.handle_webhook(w.crm, w.sealer, w.stripe, w.a, json.dumps(event).encode(), "bad") == "refused"
    assert billing.handle_webhook(w.crm, w.sealer, w.stripe, w.a, json.dumps(event).encode(), "ok") == "paid"
    assert billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["status"] == "paid"
    billing.handle_webhook(w.crm, w.sealer, w.stripe, w.a, json.dumps(event).encode(), "ok")   # again: one payment
    assert len(w.rows("SELECT id FROM payments")) == 1


def test_another_agencys_webhook_cannot_pay_this_invoice(w):
    inv = make(w)
    billing.send_invoice(w.crm, w.owner, w.a, w.client, inv, url=lambda p: p)
    token = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["pay_token"]
    billing.set_stripe(w.crm, w.sealer, w.b, key="sk_test_b", webhook_secret="whsec_b", markup=0)
    event = {"type": "checkout.session.completed", "data": {"object": {"id": "cs_x", "mode": "payment", "payment_status":
             "paid", "amount_total": 1, "metadata": {"invoice": token, "agency": str(w.a)}}}}
    assert billing.handle_webhook(w.crm, w.sealer, w.stripe, w.b, json.dumps(event).encode(), "ok") == "ignored"
    assert billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["status"] == "sent"


def test_draft_or_void_invoices_cannot_be_paid_and_mark_paid_by_hand(w):
    inv = make(w)
    token = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["pay_token"]
    with pytest.raises(NotFound):
        billing.start_checkout(w.crm, w.sealer, w.stripe, token, base="https://s.example")
    billing.send_invoice(w.crm, w.owner, w.a, w.client, inv, url=lambda p: p)
    billing.mark_paid(w.crm, w.owner, w.a, w.client, inv, how="check")
    got = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)
    assert got["status"] == "paid" and got["paid_how"] == "check"
    other = make(w)
    billing.void_invoice(w.crm, w.owner, w.a, w.client, other)
    assert billing.get_invoice(w.crm, w.owner, w.a, w.client, other)["status"] == "void"


def test_retainer_subscription_payments_and_cancel(w):
    ret = billing.create_retainer(w.crm, w.owner, w.a, w.client, name="Monthly care", monthly="497")
    token = w.rows("SELECT pay_token FROM retainers")[0]["pay_token"]
    billing.start_retainer_checkout(w.crm, w.sealer, w.stripe, token, base="https://s.example")
    call = w.stripe.sessions[-1]
    assert call["mode"] == "subscription" and call["amount_cents"] == 49700
    done = {"type": "checkout.session.completed", "data": {"object": {"id": call["id"], "mode": "subscription",
            "subscription": "sub_1", "metadata": call["metadata"]}}}
    billing.handle_webhook(w.crm, w.sealer, w.stripe, w.a, json.dumps(done).encode(), "ok")
    paid = {"type": "invoice.paid", "data": {"object": {"id": "in_1", "subscription": "sub_1", "amount_paid": 49700}}}
    billing.handle_webhook(w.crm, w.sealer, w.stripe, w.a, json.dumps(paid).encode(), "ok")
    over = billing.overview(w.crm, w.owner, w.a)
    assert over["mrr_cents"] == 49700 and over["paid_month_cents"] >= 49700
    gone = {"type": "customer.subscription.deleted", "data": {"object": {"id": "sub_1"}}}
    billing.handle_webhook(w.crm, w.sealer, w.stripe, w.a, json.dumps(gone).encode(), "ok")
    assert w.rows("SELECT status FROM retainers")[0]["status"] == "cancelled"
    assert billing.overview(w.crm, w.owner, w.a)["mrr_cents"] == 0 and ret


def test_overview_shows_what_is_owed(w):
    inv = make(w)
    billing.send_invoice(w.crm, w.owner, w.a, w.client, inv, url=lambda p: p)
    over = billing.overview(w.crm, w.owner, w.a)
    assert over["owed_cents"] == 159900 and over["clients"][0]["owed_cents"] == 159900
    with pytest.raises(Forbidden):
        billing.overview(w.crm, w.staff(), w.a)


def test_set_stripe_keeps_keys_sealed(w):
    raw = w.crm.store.path.read_bytes()
    assert b"sk_test_agency" not in raw and b"whsec_agency" not in raw

"""Phase 2 fixes in money (2026-11-23), checked against Stripe's current API: retainer payments found under the invoice's
new ``parent`` field (API 2025-03-31.basil) as well as the old ``subscription`` field, webhook signatures checked
without the old ``stripe.error`` module, and bank payments that finish later (async checkout events) recorded."""

from __future__ import annotations

import json

import pytest
import stripe as stripe_lib
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.messaging.secrets import Sealer
from gambit.money import billing
from gambit.money.stripe import AgencyStripe, FakeAgencyStripe, SignatureError


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.sealer = Sealer(Fernet.generate_key().decode())
    world.stripe = FakeAgencyStripe()
    billing.set_stripe(world.crm, world.sealer, world.a, key="sk_test_agency", webhook_secret="whsec_agency")
    world.crm.set_agency_messaging(world.a, world.sealer, sender_email="billing@agency.example")
    return world


def hook(w, event) -> str:
    return billing.handle_webhook(w.crm, w.sealer, w.stripe, w.a, json.dumps(event).encode(), "ok")


def active_retainer(w) -> int:
    ret = billing.create_retainer(w.crm, w.owner, w.a, w.client, name="Monthly care", monthly="497")
    token = w.rows("SELECT pay_token FROM retainers WHERE id = ?", ret)[0]["pay_token"]
    hook(w, {"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_1", "mode": "subscription", "subscription": "sub_1", "metadata": {"retainer": token}}}})
    return ret


@pytest.mark.parametrize("invoice", [
    {"id": "in_new", "amount_paid": 49700,
     "parent": {"type": "subscription_details", "subscription_details": {"subscription": "sub_1"}}},   # basil and later
    {"id": "in_old", "amount_paid": 49700, "subscription": "sub_1"},                                  # older API versions
])
def test_retainer_payment_is_recorded_from_either_invoice_shape(w, invoice):
    ret = active_retainer(w)
    assert hook(w, {"type": "invoice.paid", "data": {"object": invoice}}) == "recorded"
    assert w.rows("SELECT retainer_id, amount_cents FROM payments") == [{"retainer_id": ret, "amount_cents": 49700}]


def test_webhook_signature_check_does_not_need_the_old_error_module(monkeypatch):
    monkeypatch.delattr(stripe_lib, "error", raising=False)   # removed in later stripe-python versions
    with pytest.raises(SignatureError):
        AgencyStripe().parse_event("whsec_test", b'{"type": "x"}', "t=1,v1=bad")


def sent_invoice(w) -> dict:
    inv = billing.create_invoice(w.crm, w.owner, w.a, w.client, title="Setup", to_email="owner@valley.example",
                                 due_date="", lines=[{"description": "Setup", "quantity": 1, "unit": "100"}])
    billing.send_invoice(w.crm, w.owner, w.a, w.client, inv, url=lambda p: p)
    token = billing.get_invoice(w.crm, w.owner, w.a, w.client, inv)["pay_token"]
    billing.start_checkout(w.crm, w.sealer, w.stripe, token, base="https://solwise.example")
    return {"id": inv, "token": token, "session": w.stripe.sessions[-1]["id"]}


def session(found: dict, status: str) -> dict:
    return {"id": found["session"], "mode": "payment", "payment_status": status, "amount_total": 10000,
            "metadata": {"invoice": found["token"]}}


def test_bank_payment_that_finishes_later_is_recorded(w):
    found = sent_invoice(w)
    assert hook(w, {"type": "checkout.session.completed", "data": {"object": session(found, "unpaid")}}) == "ignored"
    assert w.rows("SELECT status FROM invoices")[0]["status"] == "sent"
    assert hook(w, {"type": "checkout.session.async_payment_succeeded",
                    "data": {"object": session(found, "paid")}}) == "paid"
    assert w.rows("SELECT status, paid_how FROM invoices")[0] == {"status": "paid", "paid_how": "card"}
    assert len(w.rows("SELECT id FROM payments")) == 1


def test_bank_payment_that_fails_later_leaves_the_invoice_open(w):
    found = sent_invoice(w)
    hook(w, {"type": "checkout.session.completed", "data": {"object": session(found, "unpaid")}})
    assert hook(w, {"type": "checkout.session.async_payment_failed",
                    "data": {"object": session(found, "unpaid")}}) == "failed"
    assert w.rows("SELECT status FROM invoices")[0]["status"] == "sent"
    assert w.rows("SELECT id FROM payments") == []
    assert billing.invoice_for_token(w.crm, found["token"])["status"] == "sent"   # the customer can try again

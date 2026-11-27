"""Keep billing.db in step with Stripe. Webhook payloads only say *which* subscription changed: its current state is
always read back from Stripe before anything is stored, so a retried, duplicated or out-of-order event can only ever
write today's truth. A success URL alone never grants access."""

from __future__ import annotations

import logging
import threading
from typing import Any

from gambit.billing import agency_tiers
from gambit.billing.entitlement import subscription_grants_access
from gambit.billing.store import BillingStore, Subscription

log = logging.getLogger(__name__)
_RECONCILE_LOCK = threading.Lock()  # one process (Waitress): reconciles run one at a time, so a slower read never lands last

HANDLED = frozenset({
    "checkout.session.completed",
    "customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted",
    "customer.subscription.paused", "customer.subscription.resumed",
    "invoice.paid", "invoice.payment_failed",
})


def _period(sub: dict[str, Any]) -> tuple[float, float]:
    """The current billing period. From Stripe API 2025-03-31 it lives on the subscription item; older versions kept
    it on the subscription itself."""
    items = ((sub.get("items") or {}).get("data") or [])
    for item in items:
        if item.get("current_period_start") and item.get("current_period_end"):
            return float(item["current_period_start"]), float(item["current_period_end"])
    return float(sub.get("current_period_start") or 0), float(sub.get("current_period_end") or 0)


def _price_id(sub: dict[str, Any]) -> str | None:
    items = ((sub.get("items") or {}).get("data") or [])
    if len(items) != 1:
        return None  # one plan per subscription; anything else is not one of ours
    return ((items[0].get("price") or {}).get("id")) or None


def _id(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("id")
    return str(value) if value else None


def invoice_subscription(invoice: dict[str, Any]) -> str | None:
    parent = ((invoice.get("parent") or {}).get("subscription_details") or {})
    return _id(parent.get("subscription")) or _id(invoice.get("subscription"))


def reconcile(store: BillingStore, gateway: Any, subscription_id: str) -> Subscription | None:
    """Read the subscription from Stripe and store it for the account that owns its customer. Returns what was stored,
    or None when the customer is not one Solwise created (nothing is stored then)."""
    with _RECONCILE_LOCK:
        return _reconcile(store, gateway, subscription_id)


def _reconcile(store: BillingStore, gateway: Any, subscription_id: str) -> Subscription | None:
    sub = gateway.get_subscription(subscription_id)
    customer_id = _id(sub.get("customer"))
    user_id = store.user_for_customer(customer_id) if customer_id else None
    if user_id is None:
        log.warning("Stripe subscription for an unknown customer was ignored")
        return None
    status = str(sub.get("status") or "")
    start, end = _period(sub)
    plan_id = gateway.config.plan_for_price(_price_id(sub))
    if status in ("active", "trialing"):
        paid_through = end
    elif status == "past_due":
        paid_through = start   # the renewal was not paid: access runs only to the end of the interval already paid
    else:
        paid_through = 0.0
    record = Subscription(user_id, str(sub["id"]), customer_id or "", plan_id, status, start, end, paid_through,
                          bool(sub.get("cancel_at_period_end")), 0.0)
    if plan_id is None:
        log.error("Stripe subscription uses a Price that is not one of the plans; it grants no access")
    if agency_tiers.get(plan_id) is not None:
        store.mark_trial_used(user_id)   # one trial per account, ever (marked here, so an abandoned checkout keeps it)
    if store.apply_subscription(record, grants_access=lambda s: subscription_grants_access(s, store.clock())):
        if subscription_grants_access(record, store.clock()):
            store.record("subscription_activated", user_id, plan_id=plan_id or "")
    return record


def handle_event(store: BillingStore, gateway: Any, event: dict[str, Any]) -> str:
    """Apply one verified Stripe event. Returns "duplicate", "ignored" or "handled"; raises on anything that should make
    Stripe deliver it again (the event is then not marked done)."""
    event_id, event_type = str(event.get("id") or ""), str(event.get("type") or "")
    if not event_id:
        return "ignored"
    if store.event_seen(event_id):
        return "duplicate"
    obj = ((event.get("data") or {}).get("object") or {})
    subscription_id: str | None = None
    if event_type == "checkout.session.completed":
        if obj.get("mode") == "subscription":
            user_id, customer_id = str(obj.get("client_reference_id") or ""), _id(obj.get("customer"))
            if not user_id or not customer_id or store.customer_id(user_id) != customer_id:
                log.warning("A completed checkout did not match the account's Stripe customer; ignored")
            else:
                subscription_id = _id(obj.get("subscription"))
    elif event_type.startswith("customer.subscription."):
        subscription_id = _id(obj.get("id"))
    elif event_type.startswith("invoice."):
        subscription_id = invoice_subscription(obj)
    if event_type in HANDLED and subscription_id:
        reconcile(store, gateway, subscription_id)
        outcome = "handled"
    else:
        outcome = "ignored"
    store.event_done(event_id, event_type)
    return outcome

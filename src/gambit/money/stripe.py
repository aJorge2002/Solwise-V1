"""The agency's own Stripe account (project 7), through Stripe's official library with the agency's key per call (Solwise's
own subscription billing in ``billing/gateway.py`` uses Solwise's key and is separate). Customers pay on Stripe's hosted
checkout; card details never reach Solwise. The fake records sessions and accepts the signature "ok".

A checkout is created with an idempotency key, so pressing Pay again (or two tabs) gets the same Stripe session back
instead of a second one; a second subscription for one retainer is cancelled at Stripe."""

from __future__ import annotations

import json
from typing import Any


class SignatureError(Exception):
    """The webhook was not signed with this agency's secret."""


class AgencyStripe:
    def create_checkout(self, key: str, *, mode: str, amount_cents: int, name: str, success_url: str, cancel_url: str,
                        metadata: dict[str, str], idempotency_key: str = "") -> dict[str, str]:
        import stripe
        price: dict[str, Any] = {"currency": "usd", "unit_amount": int(amount_cents), "product_data": {"name": name[:200]}}
        if mode == "subscription":
            price["recurring"] = {"interval": "month"}
        session = stripe.checkout.Session.create(
            api_key=key, mode=mode, line_items=[{"price_data": price, "quantity": 1}], success_url=success_url,
            cancel_url=cancel_url, metadata=metadata,
            **({"subscription_data": {"metadata": metadata}} if mode == "subscription" else {}),
            **({"idempotency_key": idempotency_key} if idempotency_key else {}))
        return {"id": str(session["id"]), "url": str(session["url"])}

    def cancel_subscription(self, key: str, subscription_id: str) -> None:
        import stripe
        stripe.Subscription.cancel(subscription_id, api_key=key)

    def refund_invoice(self, key: str, invoice_id: str) -> dict[str, Any]:
        """Refund every paid payment of one invoice: ``{"refunded": cents, "failed": [payment ids]}`` (0 and [] when
        nothing was paid yet). Since API version 2025-03-31.basil an invoice's payments are listed as InvoicePayments,
        not ``invoice.payment_intent``. One failed refund does not stop the others."""
        import stripe
        refunded, failed = 0, []
        for paid in stripe.InvoicePayment.list(invoice=invoice_id, status="paid", api_key=key).auto_paging_iter():
            payment = paid.get("payment") or {}
            kind = str(payment.get("type") or "")   # "payment_intent", or "charge" for older payments
            target = payment.get(kind) if kind in ("payment_intent", "charge") else None
            target = target.get("id") if isinstance(target, dict) else target
            if not target:
                continue
            try:
                stripe.Refund.create(**{kind: str(target)}, api_key=key, idempotency_key=f"duplicate-refund-{target}")
            except Exception:   # noqa: BLE001 - e.g. already refunded; the caller tells the member which one
                failed.append(str(target))
                continue
            refunded += int(paid.get("amount_paid") or 0)
        return {"refunded": refunded, "failed": failed}

    def parse_event(self, secret: str, payload: bytes, signature: str) -> dict[str, Any]:
        if not secret:   # an empty secret would let anyone sign
            raise SignatureError()
        import stripe
        try:
            event = stripe.Webhook.construct_event(payload, signature, secret)
        except (ValueError, stripe.SignatureVerificationError):   # top level name: stripe.error is gone in later versions
            raise SignatureError() from None
        return json.loads(json.dumps(event, default=lambda o: o.to_dict() if hasattr(o, "to_dict") else str(o)))


class FakeAgencyStripe:
    def __init__(self) -> None:
        self.sessions: list[dict[str, Any]] = []
        self.cancelled: list[str] = []
        self.refunded: list[str] = []
        self.refund_error: Exception | None = None
        self.refund_result: dict[str, Any] = {"refunded": 49700, "failed": []}
        self._by_key: dict[str, dict[str, str]] = {}

    def create_checkout(self, key: str, *, mode: str, amount_cents: int, name: str, success_url: str, cancel_url: str,
                        metadata: dict[str, str], idempotency_key: str = "") -> dict[str, str]:
        if idempotency_key and idempotency_key in self._by_key:   # like Stripe: the same request, the same session
            return self._by_key[idempotency_key]
        sid = f"cs_test_{len(self.sessions) + 1}"
        self.sessions.append({"id": sid, "key": key, "mode": mode, "amount_cents": amount_cents, "name": name,
                              "success_url": success_url, "cancel_url": cancel_url, "metadata": dict(metadata)})
        found = {"id": sid, "url": f"https://checkout.stripe.example/{sid}"}
        if idempotency_key:
            self._by_key[idempotency_key] = found
        return found

    def cancel_subscription(self, key: str, subscription_id: str) -> None:
        self.cancelled.append(subscription_id)

    def refund_invoice(self, key: str, invoice_id: str) -> dict[str, Any]:
        if self.refund_error is not None:
            raise self.refund_error
        self.refunded.append(invoice_id)
        return dict(self.refund_result)

    def parse_event(self, secret: str, payload: bytes, signature: str) -> dict[str, Any]:
        if signature != "ok" or not secret:
            raise SignatureError()
        return json.loads(payload)

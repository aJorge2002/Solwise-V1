"""The agency's own Stripe account (project 7), through Stripe's official library with the agency's key per call (Solwise's
own subscription billing in ``billing/gateway.py`` uses Solwise's key and is separate). Customers pay on Stripe's hosted
checkout; card details never reach Solwise. The fake records sessions and accepts the signature "ok"."""

from __future__ import annotations

import json
from typing import Any


class SignatureError(Exception):
    """The webhook was not signed with this agency's secret."""


class AgencyStripe:
    def create_checkout(self, key: str, *, mode: str, amount_cents: int, name: str, success_url: str, cancel_url: str,
                        metadata: dict[str, str]) -> dict[str, str]:
        import stripe
        price: dict[str, Any] = {"currency": "usd", "unit_amount": int(amount_cents), "product_data": {"name": name[:200]}}
        if mode == "subscription":
            price["recurring"] = {"interval": "month"}
        session = stripe.checkout.Session.create(
            api_key=key, mode=mode, line_items=[{"price_data": price, "quantity": 1}], success_url=success_url,
            cancel_url=cancel_url, metadata=metadata,
            **({"subscription_data": {"metadata": metadata}} if mode == "subscription" else {}))
        return {"id": str(session["id"]), "url": str(session["url"])}

    def parse_event(self, secret: str, payload: bytes, signature: str) -> dict[str, Any]:
        if not secret:   # an empty secret would let anyone sign
            raise SignatureError()
        import stripe
        try:
            event = stripe.Webhook.construct_event(payload, signature, secret)
        except (ValueError, stripe.error.SignatureVerificationError):
            raise SignatureError() from None
        return json.loads(json.dumps(event, default=lambda o: o.to_dict() if hasattr(o, "to_dict") else str(o)))


class FakeAgencyStripe:
    def __init__(self) -> None:
        self.sessions: list[dict[str, Any]] = []

    def create_checkout(self, key: str, *, mode: str, amount_cents: int, name: str, success_url: str, cancel_url: str,
                        metadata: dict[str, str]) -> dict[str, str]:
        sid = f"cs_test_{len(self.sessions) + 1}"
        self.sessions.append({"id": sid, "key": key, "mode": mode, "amount_cents": amount_cents, "name": name,
                              "success_url": success_url, "cancel_url": cancel_url, "metadata": dict(metadata)})
        return {"id": sid, "url": f"https://checkout.stripe.example/{sid}"}

    def parse_event(self, secret: str, payload: bytes, signature: str) -> dict[str, Any]:
        if signature != "ok" or not secret:
            raise SignatureError()
        return json.loads(payload)

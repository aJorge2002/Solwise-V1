"""The only code that talks to Stripe (official ``stripe`` SDK). Card details never reach Solwise: checkout and the
billing portal are Stripe-hosted pages.

Settings come from the environment; secret values are never logged or sent to the browser. A missing or half-set
setting closes checkout (``config_from_env`` returns the names that are missing) without stopping the rest of the app.
Every method returns plain dicts so tests can stand in a fake gateway."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from gambit.billing import agency_tiers, plans

log = logging.getLogger(__name__)

SECRET_KEY_VAR = "STRIPE_SECRET_KEY"
WEBHOOK_SECRET_VAR = "STRIPE_WEBHOOK_SECRET"
PRICE_CHECK_SECONDS = 600


@dataclass(frozen=True)
class StripeConfig:
    secret_key: str = field(repr=False)
    webhook_secret: str = field(repr=False)
    prices: Mapping[str, str]          # plan id -> monthly Stripe Price id
    base_url: str                      # GAMBIT_PUBLIC_URL, where Stripe sends the owner back
    yearly: Mapping[str, str] = field(default_factory=dict)   # plan id -> yearly Price id (all three, or none)
    tier_prices: Mapping[str, str] = field(default_factory=dict)   # agency tier id -> monthly Price id (set ones only)
    legacy: Mapping[str, str] = field(default_factory=dict)   # retired plans' Price id -> their old plan id (recognised only)

    @property
    def live(self) -> bool:
        return self.secret_key.startswith(("sk_live_", "rk_live_"))

    @property
    def monthly_open(self) -> bool:
        """Every plan's monthly Price is set: checkout can open (2026-12-21: without it the webhook still syncs)."""
        return all(self.prices.get(plan.id) for plan in plans.PLANS)

    @property
    def yearly_open(self) -> bool:
        return all(self.yearly.get(plan.id) for plan in plans.PLANS)

    def price_for(self, plan_id: str, interval: str) -> str | None:
        return (self.yearly if interval == plans.YEAR else self.prices).get(plan_id) or None

    def plan_for_price(self, price_id: str | None) -> str | None:
        for table in (self.prices, self.yearly, self.tier_prices):
            found = next((plan_id for plan_id, price in table.items() if price and price == price_id), None)
            if found:
                return found
        return self.legacy.get(price_id) if price_id else None   # 2026-12-21: a subscription still on a retired plan


def config_from_env(environ: Mapping[str, str], base_url: str | None) -> tuple[StripeConfig | None, list[str]]:
    """(config, missing names). Without the Stripe keys or the public URL there is no config at all (None). With them,
    a config is made even when a plan's monthly Price is missing (2026-12-21, review of the one plan change): checkout
    stays closed (``monthly_open``) but the webhook keeps syncing existing subscriptions, so deploying before the new
    Price is set never stops renewals or cancellations reaching billing.db. The yearly Price is optional."""
    def value(name: str) -> str:
        return str(environ.get(name, "") or "").strip()

    missing = [name for name in (SECRET_KEY_VAR, WEBHOOK_SECRET_VAR) if not value(name)]
    if not base_url:
        missing.append("GAMBIT_PUBLIC_URL")
    if missing:
        return None, missing + [plan.price_env for plan in plans.PLANS if not value(plan.price_env)]
    missing = [plan.price_env for plan in plans.PLANS if not value(plan.price_env)]
    yearly = {plan.id: value(plan.yearly_env) for plan in plans.PLANS}
    if not all(yearly.values()):
        if any(yearly.values()):
            log.warning("Only some STRIPE_PRICE_*_YEARLY are set; yearly checkout stays closed until all are")
        yearly = {}
    return StripeConfig(value(SECRET_KEY_VAR), value(WEBHOOK_SECRET_VAR),
                        {plan.id: value(plan.price_env) for plan in plans.PLANS}, str(base_url), yearly,
                        {t.id: value(t.price_env) for t in agency_tiers.TIERS if value(t.price_env)},
                        {value(env): old for env, old in plans.LEGACY_PRICE_ENVS.items() if value(env)}), missing


class SignatureError(Exception):
    """The webhook body was not signed by Stripe with our secret (or is too old)."""


def plain(obj: Any) -> Any:
    """A Stripe object as nested plain dicts and lists (Stripe objects are dict subclasses)."""
    if isinstance(obj, dict):
        return {key: plain(value) for key, value in obj.items()}
    if isinstance(obj, list):
        return [plain(value) for value in obj]
    return obj


class StripeGateway:
    def __init__(self, config: StripeConfig, client: Any = None) -> None:
        import stripe  # imported here so pages that never touch billing do not need it loaded

        self.config = config
        self._stripe = stripe
        self.client = client or stripe.StripeClient(config.secret_key)
        self._price_checked: dict[str, float] = {}
        self._lock = threading.Lock()

    # ----------------------------------------------------------- prices

    def price_ok(self, plan: plans.Plan, interval: str = plans.MONTH) -> bool:
        """The configured Price for ``plan`` and ``interval`` is active, USD, the plan's exact amount for that interval and
        billed every one month or year. Checked against Stripe at most every 10 minutes; any mismatch closes that checkout."""
        price_id = self.config.price_for(plan.id, interval) or ""
        if not price_id:
            return False
        with self._lock:
            if time.monotonic() - self._price_checked.get(price_id, -PRICE_CHECK_SECONDS * 2) < PRICE_CHECK_SECONDS:
                return True
        try:
            price = plain(self.client.v1.prices.retrieve(price_id))
        except Exception as error:  # noqa: BLE001 - any Stripe failure closes checkout for this plan
            log.error("Stripe Price for %s could not be read (%s)", plan.id, type(error).__name__)
            return False
        recurring = price.get("recurring") or {}
        ok = (price.get("active") is True and price.get("currency") == plans.CURRENCY
              and price.get("unit_amount") == plan.cents(interval) and recurring.get("interval") == interval
              and int(recurring.get("interval_count") or 1) == 1)
        if ok:
            with self._lock:
                self._price_checked[price_id] = time.monotonic()
        else:
            log.error("Stripe Price for %s (%s) does not match the plan (USD %s cents)", plan.id, interval, plan.cents(interval))
        return ok

    # --------------------------------------------------------- customers

    def create_customer(self, user_id: str, email: str) -> str:
        customer = plain(self.client.v1.customers.create(
            params={"email": email, "metadata": {"solwise_user_id": user_id}},
            options={"idempotency_key": f"solwise-customer-{user_id}"}))
        return str(customer["id"])

    # ---------------------------------------------------------- checkout

    def create_checkout(self, *, user_id: str, customer_id: str, plan: plans.Plan, nonce: str, cancel_query: str,
                        interval: str = plans.MONTH) -> dict[str, Any]:
        base = self.config.base_url
        session = plain(self.client.v1.checkout.sessions.create(
            params={
                "mode": "subscription",
                "customer": customer_id,
                "client_reference_id": user_id,
                "line_items": [{"price": self.config.price_for(plan.id, interval), "quantity": 1}],
                "payment_method_types": ["card"],   # cards and card wallets only: no delayed payment methods at launch
                "metadata": {"solwise_user_id": user_id, "plan_id": plan.id, "interval": interval},
                "subscription_data": {"metadata": {"solwise_user_id": user_id, "plan_id": plan.id, "interval": interval}},
                "success_url": f"{base}/billing/return?session_id={{CHECKOUT_SESSION_ID}}",
                "cancel_url": f"{base}/pricing?{cancel_query}" if cancel_query else f"{base}/pricing?checkout=canceled",
            },
            options={"idempotency_key": f"solwise-checkout-{nonce}"}))
        return {"id": session["id"], "url": session["url"], "expires_at": float(session.get("expires_at") or 0)}

    def create_tier_checkout(self, *, user_id: str, customer_id: str, tier: agency_tiers.Tier, nonce: str,
                             trial_days: int, interval: str = plans.MONTH) -> dict[str, Any]:
        """An agency tier (2026-11-27): a card always collected, a free trial only when ``trial_days``. Monthly, or
        yearly (2026-12-21) when the plan's yearly Price is set."""
        base = self.config.base_url
        meta = {"solwise_user_id": user_id, "plan_id": tier.id, "interval": interval}
        price = (self.config.price_for(tier.id, plans.YEAR) if interval == plans.YEAR
                 else self.config.tier_prices[tier.id])
        session = plain(self.client.v1.checkout.sessions.create(
            params={
                "mode": "subscription",
                "customer": customer_id,
                "client_reference_id": user_id,
                "line_items": [{"price": price, "quantity": 1}],
                "payment_method_types": ["card"],
                "payment_method_collection": "always",
                "metadata": meta,
                "subscription_data": {"metadata": meta, **({"trial_period_days": trial_days} if trial_days else {})},
                "success_url": f"{base}/billing/return?session_id={{CHECKOUT_SESSION_ID}}",
                "cancel_url": f"{base}/agency/tiers?checkout=canceled",
            },
            options={"idempotency_key": f"solwise-tier-checkout-{nonce}"}))
        return {"id": session["id"], "url": session["url"], "expires_at": float(session.get("expires_at") or 0)}

    def get_checkout(self, session_id: str) -> dict[str, Any]:
        return plain(self.client.v1.checkout.sessions.retrieve(session_id))

    def get_subscription(self, subscription_id: str) -> dict[str, Any]:
        return plain(self.client.v1.subscriptions.retrieve(subscription_id))

    # ------------------------------------------------------------ portal

    def create_portal(self, customer_id: str) -> str:
        session = plain(self.client.v1.billing_portal.sessions.create(
            params={"customer": customer_id, "return_url": f"{self.config.base_url}/billing"}))
        return str(session["url"])

    # ----------------------------------------------------------- webhook

    def parse_event(self, payload: bytes, signature: str) -> dict[str, Any]:
        try:
            event = self._stripe.Webhook.construct_event(payload, signature, self.config.webhook_secret)
        except (ValueError, self._stripe.SignatureVerificationError) as error:
            raise SignatureError(type(error).__name__) from None
        return plain(event)

"""Agency tiers (plan 2026-11-27): the agency's own plan page and buying a tier through Stripe Checkout with a 14 day
trial (one per account, ever) and a card collected up front. Only the agency's owner buys; billing is per account, so
the tier belongs to the owner's account and follows it into the agency they own.

Without the paywall (local, tests) there is no billing and the page says plans are not on sale here."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

from flask import g, redirect, request, url_for

from gambit.billing import agency_tiers, entitlement
from gambit.crm.errors import NotFound
from gambit.web.agency_routes import AgencyPages

log = logging.getLogger(__name__)
ENDPOINTS = ("agency_tiers", "agency_checkout")


def tier_cards(billing: Any, environ: Mapping[str, str]) -> list[dict[str, Any]]:
    on_sale = billing is not None and billing.config is not None
    return [{"tier": t, "price": agency_tiers.price_label(t), "buyable": on_sale and agency_tiers.buyable(t, environ)}
            for t in agency_tiers.TIERS]


def register_agency_tier_pages(app: Any, *, pages: AgencyPages, billing: Callable[[], Any],
                               environ: Mapping[str, str]) -> None:

    @app.get("/agency/tiers", endpoint="agency_tiers")
    @pages.guarded
    def agency_tiers_page() -> Any:
        _actor, _agency_id, row, _rows = pages.context()
        found = billing()
        sub = found.store.subscription(g.user.id) if found is not None else None
        current = None
        if sub is not None and agency_tiers.get(sub.plan_id) and entitlement.subscription_grants_access(sub, time.time()):
            from gambit.web.billing_routes import _when
            current = {"tier": agency_tiers.get(sub.plan_id), "status": sub.status, "ends_label": _when(sub.period_end)}
        return pages.render("tiers.html", cards=tier_cards(found, environ), current=current,
                            is_owner=row["role"] == "owner", on_sale=found is not None and found.config is not None,
                            trial=found is not None and not found.store.trial_used(g.user.id),
                            trial_days=agency_tiers.TRIAL_DAYS)

    @app.post("/agency/plans/<tier_id>/checkout", endpoint="agency_checkout")
    @pages.guarded
    def agency_checkout(tier_id: str) -> Any:
        _actor, _agency_id, row, _rows = pages.context()
        tier = agency_tiers.get(tier_id)
        if tier is None or row["role"] != "owner":
            raise NotFound()   # only the agency's owner buys; anyone else simply finds nothing here
        found = billing()
        back = url_for("agency_tiers")
        if found is None or found.config is None or not agency_tiers.buyable(tier, environ) \
                or not found.config.tier_prices.get(tier.id):
            pages.notice(f"{tier.name} opens soon. Nothing was charged.")
            return redirect(back)
        user = g.user
        sub = found.store.subscription(user.id)
        if sub is not None and (entitlement.subscription_grants_access(sub, time.time())
                                or sub.status in entitlement.RECOVERY_STATUSES):
            return redirect(url_for("billing_home"))   # one subscription per account: change it there, never buy a second
        gateway = found.gateway()
        action, current = found.store.claim_checkout(user.id, f"tier:{tier.id}")
        if action == "reuse" and current and current.url:
            return redirect(current.url, 303)
        if action == "wait":
            for _ in range(20):   # a double click: the first request is making the checkout right now
                time.sleep(0.25)
                current = found.store.checkout(user.id)
                if current and current.url:
                    return redirect(current.url, 303)
            return redirect(back)
        assert current is not None
        try:
            customer = found.store.customer_id(user.id)
            if customer is None:
                customer = found.store.save_customer(user.id, gateway.create_customer(user.id, user.email))
            trial = 0 if found.store.trial_used(user.id) else agency_tiers.TRIAL_DAYS
            made = gateway.create_tier_checkout(user_id=user.id, customer_id=customer, tier=tier, nonce=current.nonce,
                                                trial_days=trial)
        except Exception as error:  # noqa: BLE001 - any Stripe failure: nothing charged, the owner may try again
            log.error("Stripe tier checkout could not start (%s)", type(error).__name__)
            found.store.drop_checkout(user.id, current.nonce)
            pages.notice("Checkout could not start. Nothing was charged. Please try again.")
            return redirect(back)
        found.store.finish_checkout(user.id, current.nonce, made["id"], made["url"], made["expires_at"])
        found.store.record("checkout_started", user.id, plan_id=tier.id)
        return redirect(made["url"], 303)

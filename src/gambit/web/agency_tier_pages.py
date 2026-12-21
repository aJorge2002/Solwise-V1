"""Agency tiers (plan 2026-11-27): the agency's own plan page and buying a tier through Stripe Checkout with a 3 day
trial (one per account, ever) and a card collected up front. Only the agency's owner buys; billing is per account, so
the tier belongs to the owner's account and follows it into the agency they own.

Without the paywall (local, tests) there is no billing and the page says plans are not on sale here."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from typing import Any

from flask import g, redirect, request, session, url_for

from gambit.billing import agency_tiers, entitlement
from gambit.crm.errors import NotFound
from gambit.web.agency_routes import AgencyPages

log = logging.getLogger(__name__)
ENDPOINTS = ("agency_tiers", "agency_checkout")


def tier_cards(billing: Any, environ: Mapping[str, str]) -> list[dict[str, Any]]:
    on_sale = billing is not None and billing.config is not None
    return [{"tier": t, "price": agency_tiers.price_label(t), "buyable": on_sale and agency_tiers.buyable(t, environ)}
            for t in agency_tiers.TIERS]


def _clients(n: int) -> str:
    return f"{n} client" if n == 1 else f"{n} clients"


def room_message(tier: agency_tiers.Tier) -> str:
    """Why a new client was refused, and which plan has more room."""
    message = f"Your {tier.name} plan has room for {_clients(tier.clients)}."
    bigger = next((t for t in agency_tiers.TIERS if t.clients > tier.clients), None)
    return f"{message} {bigger.name} has room for {bigger.clients}." if bigger else message


def lead_refusal(tier: agency_tiers.Tier | None, *, used: int, wanted: int, today: date) -> str | None:
    """None when a search for ``wanted`` more leads fits this month's allowance; else the plain refusal."""
    if tier is None:
        return "Choose a plan for your agency to find leads."
    if used + wanted <= tier.leads_per_month:
        return None
    first = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    left = max(0, tier.leads_per_month - used)
    ask = f"Ask for {left} or fewer, or wait" if left else "Wait"
    return (f"Your {tier.name} plan finds about {tier.leads_per_month:,} leads a month and {used:,} are used. "
            f"{ask} until {first:%B} {first.day}.")


def research_left(tier: agency_tiers.Tier | None, *, spent: int, wanted: int, today: date) -> tuple[int, str | None]:
    """(the paid research budget a search may use, the refusal when none is left) under the plan's monthly cap."""
    if tier is None or wanted <= 0 or tier.research_micro_per_month <= 0:
        return wanted, None
    left = max(0, tier.research_micro_per_month - spent)
    if left <= 0:
        first = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        return 0, (f"Your {tier.name} plan's paid research for this month (about {tier.research_leads} leads) is used. "
                   f"Run a free search, or wait until {first:%B} {first.day}.")
    return min(wanted, left), None


def account_tier(store: Any, user_id: str, now: float | None = None) -> agency_tiers.Tier | None:
    """The tier one account holds: its subscription when that is a tier and grants access now, else its active grant."""
    moment = time.time() if now is None else now
    sub = store.subscription(user_id)
    if sub is not None and agency_tiers.get(sub.plan_id) and entitlement.subscription_grants_access(sub, moment):
        return agency_tiers.get(sub.plan_id)
    grant = store.active_grant(user_id, moment, plan_ids=agency_tiers.GRANT_IDS)   # tier grants only (review I1), old tiers included
    return agency_tiers.get(grant.plan_id) if grant is not None else None


def first_owned(crm: Any, user_id: str) -> int | None:
    """The one agency a holder's tier covers: the first (lowest id) agency they own."""
    with closing(crm.store.connect()) as conn:
        return conn.execute("SELECT MIN(agency_id) FROM members WHERE user_id = ? AND role = 'owner'", (user_id,)).fetchone()[0]


def tier_for_member(store: Any, crm: Any, user_id: str) -> bool:
    """Whether any agency this account works in (staff, admin or owner, never a client seat) has a tier. No request
    needed: a lead search's thread asks this through the AI ledger (review C1)."""
    with closing(crm.store.connect()) as conn:
        agencies = [r[0] for r in conn.execute(
            "SELECT DISTINCT agency_id FROM members WHERE user_id = ? AND role <> 'client'", (user_id,))]
    return any(tier_for(store, crm, a) is not None for a in agencies)


def tier_for(store: Any, crm: Any, agency_id: int) -> agency_tiers.Tier | None:
    """The tier an agency has: the best tier held by one of its owners, counted only for the first agency that owner
    owns (one subscription covers one agency). A staff, admin or client seat never brings a tier with it."""
    with closing(crm.store.connect()) as conn:
        owners = [r[0] for r in conn.execute(
            "SELECT user_id FROM members WHERE agency_id = ? AND role = 'owner' AND user_id <> ''", (agency_id,))]
        best: agency_tiers.Tier | None = None
        for uid in owners:
            first = conn.execute("SELECT MIN(agency_id) FROM members WHERE user_id = ? AND role = 'owner'", (uid,)).fetchone()[0]
            if first != agency_id:
                continue
            found = account_tier(store, uid)
            if found is not None and (best is None or found.price_cents > best.price_cents):
                best = found
    return best


def register_agency_tier_pages(app: Any, *, pages: AgencyPages, billing: Callable[[], Any],
                               environ: Mapping[str, str], service: Callable[[], Any]) -> None:

    def stopping(endpoint: str) -> bool:
        """A post that only stops, opts out, archives or deletes (review I4). Restoring an archived client is not one;
        turning an automation off is, turning one on is not."""
        if endpoint in agency_tiers.FREE_POSTS:
            return request.form.get("archived", "1") == "1" if endpoint.endswith("_archive") else True
        op = request.form.get("op", "")
        if (endpoint, op) in agency_tiers.FREE_OPS:
            return True
        if endpoint == "agency_automation" and op == "toggle":
            from gambit.automations import workflows
            actor, agency_id, _row, _rows = pages.context()
            args = request.view_args or {}
            try:
                flow = workflows.get_workflow(service(), actor, agency_id, int(args["client_id"]), int(args["workflow_id"]))
            except Exception:   # noqa: BLE001 - not found or not theirs: the page answers that itself
                return False
            return bool(flow["active"])
        return False

    def gate(endpoint: str | None, method: str) -> Any:
        """None lets the page through. No plan: reading stays open, making new work goes to the plan page. A plan
        without this feature: the page names the plan that opens it."""
        found = billing()
        if found is None or endpoint is None or endpoint in agency_tiers.ALWAYS_OPEN:
            return None
        if method == "POST" and stopping(endpoint):
            return None   # review I4: stopping, opting out, archiving and deleting never wait for a plan
        feature = agency_tiers.FEATURE_OF.get(endpoint)
        if feature is None:
            return None
        if method == "POST":   # review I5: a few posts on "clients" pages turn on an Agency feature
            feature = agency_tiers.op_feature(endpoint, request.form) or feature
        _actor, agency_id, _row, _rows = pages.context()
        cache = g.setdefault("agency_tier", {})
        if agency_id not in cache:
            cache[agency_id] = tier_for(found.store, service(), agency_id)
        tier = cache[agency_id]
        if tier is None:
            if method == "GET":
                return None
            pages.notice("Choose a plan for your agency to keep going. Everything saved stays here.")
            return redirect(url_for("agency_tiers"))
        if agency_tiers.opens(tier, feature):
            return None
        reason = f"{agency_tiers.lowest_tier_with(feature).name} opens {agency_tiers.FEATURES[feature]}."
        if method != "GET":
            pages.notice(reason)
            return redirect(url_for("agency_tiers"))
        response = pages.render("locked.html", reason=reason, tier=tier)
        response.status_code = 403
        return response

    app.extensions["agency_tier_gate"] = gate
    if billing() is not None:   # review C1: the AI ledger asks this outside a request, from a lead search's thread
        billing().tier_member = lambda user_id: tier_for_member(billing().store, service(), user_id)

    def tier_of(agency_id: int) -> agency_tiers.Tier | None:
        found = billing()
        cache = g.setdefault("agency_tier", {})
        if agency_id not in cache:
            cache[agency_id] = tier_for(found.store, service(), agency_id) if found is not None else None
        return cache[agency_id]

    def client_room(agency_id: int) -> tuple[int, str] | None:
        if billing() is None:
            return None
        tier = tier_of(agency_id)
        if tier is None:
            return 0, "Choose a plan for your agency to add clients."
        return tier.clients, room_message(tier)

    def staff_rows(user: Any) -> list[dict[str, Any]]:
        return [r for r in pages.memberships(user) if r["role"] != "client"] if user is not None else []

    def current_agency(user: Any) -> int | None:
        rows = staff_rows(user)
        if not rows:
            return None
        chosen = session.get("agency_id")
        return next((r["agency_id"] for r in rows if r["agency_id"] == chosen), rows[0]["agency_id"])

    def lead_check(owner_id: str, wanted: int, store: Any) -> str | None:
        """Before a search starts: the plan's monthly leads, counted across the agency's members."""
        if billing() is None:
            return None
        agency_id = current_agency(g.get("user"))
        if agency_id is None:
            return None   # not in an agency: the owner report plans decide, as before
        tier = tier_of(agency_id)
        today = datetime.now(timezone.utc).date()
        used = 0
        if tier is not None:
            with closing(service().store.connect()) as conn:
                members = [r[0] for r in conn.execute(
                    "SELECT user_id FROM members WHERE agency_id = ? AND role <> 'client' AND user_id <> ''", (agency_id,))]
            used = store.leads_since(members, today.replace(day=1).isoformat())
        return lead_refusal(tier, used=used, wanted=wanted, today=today)

    def research_check(owner_id: str, wanted: int, store: Any) -> tuple[int, str | None]:
        """Before a paid search starts (2026-12-21): what is left of the plan's monthly paid research, across the agency."""
        if billing() is None or wanted <= 0:
            return wanted, None
        agency_id = current_agency(g.get("user"))
        if agency_id is None:
            return wanted, None
        tier = tier_of(agency_id)
        today = datetime.now(timezone.utc).date()
        with closing(service().store.connect()) as conn:
            members = [r[0] for r in conn.execute(
                "SELECT user_id FROM members WHERE agency_id = ? AND role <> 'client' AND user_id <> ''", (agency_id,))]
        spent = store.research_spend_since(members or [owner_id], today.replace(day=1).isoformat())
        return research_left(tier, spent=spent, wanted=wanted, today=today)

    def tier_pass(user: Any) -> bool:
        """Lead searches follow the agency's plan: any agency plan opens them for its members."""
        return any(tier_of(r["agency_id"]) is not None for r in staff_rows(user))

    def locked_tier(endpoint: str) -> str | None:
        """For menus: the plan that opens this page when the agency's plan does not (no plan at all: None, reading
        stays open)."""
        feature = agency_tiers.FEATURE_OF.get(endpoint)
        if billing() is None or feature is None or g.get("user") is None:
            return None
        agency_id = current_agency(g.user)
        tier = tier_of(agency_id) if agency_id is not None else None
        if tier is None or agency_tiers.opens(tier, feature):
            return None
        return agency_tiers.lowest_tier_with(feature).name

    def feature_open(agency_id: int, feature: str) -> bool:
        """Review I5: whether the agency's plan opens a feature (always, without the paywall)."""
        return billing() is None or agency_tiers.opens(tier_of(agency_id), feature)

    app.extensions["agency_feature_open"] = feature_open
    app.extensions["agency_locked_tier"] = locked_tier
    app.extensions["agency_client_room"] = client_room
    app.extensions["agency_lead_check"] = lead_check
    app.extensions["agency_research_check"] = research_check
    app.extensions["agency_tier_pass"] = tier_pass

    @app.get("/agency/tiers", endpoint="agency_tiers")
    @pages.guarded
    def agency_tiers_page() -> Any:
        if g.get("user") is not None and not pages.memberships(g.user):
            return redirect(url_for("agency"))   # not in an agency yet: start one first, then choose its plan
        _actor, agency_id, row, _rows = pages.context()
        found = billing()
        current = None
        tier = tier_of(agency_id)   # review I2, M7: the agency's own tier, whoever holds it (subscription or grant)
        if tier is not None:
            current = {"tier": tier, "status": "", "ends_label": ""}
        sub = found.store.subscription(g.user.id) if found is not None else None
        subscribed = bool(sub is not None and agency_tiers.get(sub.plan_id)
                          and entitlement.subscription_grants_access(sub, time.time()))
        if subscribed and tier is not None and agency_tiers.get(sub.plan_id) is tier:   # an old plan id is the one plan
            from gambit.web.billing_routes import _when
            current.update(status=sub.status, ends_label=_when(sub.period_end))
        from gambit.billing import plans
        yearly_open = bool(found is not None and found.config is not None and found.config.yearly_open)
        return pages.render("tiers.html", cards=tier_cards(found, environ), current=current, plan=plans.SOLWISE,
                            yearly_open=yearly_open, picked=plans.YEAR if request.args.get("billing") == plans.YEAR
                            and yearly_open else plans.MONTH,
                            is_owner=row["role"] == "owner", on_sale=found is not None and found.config is not None,
                            trial=found is not None and not found.store.trial_used(g.user.id),
                            trial_days=agency_tiers.TRIAL_DAYS, subscribed=subscribed)

    @app.post("/agency/plans/<tier_id>/checkout", endpoint="agency_checkout")
    @pages.guarded
    def agency_checkout(tier_id: str) -> Any:
        _actor, agency_id, row, _rows = pages.context()
        tier = agency_tiers.get(tier_id)
        if tier is None or row["role"] != "owner":
            raise NotFound()   # only the agency's owner buys; anyone else simply finds nothing here
        found = billing()
        back = url_for("agency_tiers")
        first = first_owned(service(), g.user.id)
        if first is not None and first != agency_id:   # review I2: one subscription covers the first agency owned
            with closing(service().store.connect()) as conn:
                name = conn.execute("SELECT name FROM agencies WHERE id = ?", (first,)).fetchone()[0]
            pages.notice(f"Your plan covers {name}, the first agency you own. Switch to {name} to choose its plan. "
                         "Nothing was charged.")
            return redirect(back)
        if found is None or found.config is None or not agency_tiers.buyable(tier, environ) \
                or not found.config.tier_prices.get(tier.id):
            pages.notice(f"{tier.name} opens soon. Nothing was charged.")
            return redirect(back)
        user = g.user
        sub = found.store.subscription(user.id)
        if sub is not None and (entitlement.subscription_grants_access(sub, time.time())
                                or sub.status in entitlement.RECOVERY_STATUSES):
            # one subscription per account: change it in billing management, never buy a second (review I6)
            if agency_tiers.get(sub.plan_id) is None:
                return redirect(url_for("billing_home"))   # an owner report plan: that page manages it
            pages.notice("You already have a plan. To switch plans, write to us (the address is on the Help page); to stop, press "
                         "Manage or cancel plan.")
            return redirect(back)
        gateway = found.gateway()
        from gambit.billing import plans
        interval = plans.YEAR if request.form.get("interval") == plans.YEAR and found.config.yearly_open else plans.MONTH
        plan = plans.get(tier.id)
        if plan is not None and not gateway.price_ok(plan, interval):   # 2026-12-21: never charge a Price that differs
            pages.notice(f"{tier.name} opens soon. Nothing was charged.")
            return redirect(back)
        action, current = found.store.claim_checkout(user.id, f"tier:{tier.id}:{interval}")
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
                                                trial_days=trial, interval=interval)
        except Exception as error:  # noqa: BLE001 - any Stripe failure: nothing charged, the owner may try again
            log.error("Stripe tier checkout could not start (%s)", type(error).__name__)
            found.store.drop_checkout(user.id, current.nonce)
            pages.notice("Checkout could not start. Nothing was charged. Please try again.")
            return redirect(back)
        found.store.finish_checkout(user.id, current.nonce, made["id"], made["url"], made["expires_at"])
        found.store.record("checkout_started", user.id, plan_id=tier.id)
        return redirect(made["url"], 303)

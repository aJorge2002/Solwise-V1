"""Paywall, Stripe checkout, test access codes and the setup questionnaire (launch 2026-11-08).

The paywall is a server rule, not a page: ``Billing.gate`` runs before every private route. Signed-in accounts without a
subscription or test grant can still read and delete their own saved work, manage billing and see their setup preview;
anything that makes new work (a report, an AI reply, a plan) needs access. Usage allowances are counted here too:
analyses per request that saves a report, AI replies through ``MeteredLedger``, active plans through the workspace store.

Checkout fails closed: without every Stripe setting the pricing page says checkout is not open, and paid routes stay
locked (test grants still work)."""

from __future__ import annotations

import logging
import secrets
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from flask import Flask, abort, current_app, g, has_request_context, jsonify, make_response, redirect, render_template, request, session, url_for

from gambit.web.agency_routes import ENDPOINTS as AGENCY_ENDPOINTS
from gambit.web.messaging_routes import ENDPOINTS as MESSAGING_PAGE_ENDPOINTS
from gambit.web.capture_pages import ENDPOINTS as CAPTURE_PAGE_ENDPOINTS
from gambit.web.automation_pages import ENDPOINTS as AUTOMATION_PAGE_ENDPOINTS
from gambit.web.account_template_pages import ENDPOINTS as ACCOUNT_TEMPLATE_ENDPOINTS
from gambit.web.results_pages import ENDPOINTS as RESULTS_PAGE_ENDPOINTS
from gambit.web.money_pages import ENDPOINTS as MONEY_PAGE_ENDPOINTS
from gambit.web.client_app import ENDPOINTS as CLIENT_APP_ENDPOINTS
from gambit.billing import entitlement, plans
from gambit.billing.entitlement import Entitlement
from gambit.billing.gateway import SignatureError, StripeConfig, StripeGateway
from gambit.billing.store import BillingStore, RedeemError
from gambit.billing.sync import handle_event, reconcile
from gambit.insights.ledger import AiLedger, BudgetExceeded

log = logging.getLogger(__name__)

PACIFIC = ZoneInfo("America/Los_Angeles")
BETA_GRACE_DAYS = 30  # owner, 2026-11-08: accounts let in by the beta code get 30 days of Growth-level access
UNLIMITED = 10**12

# Signed in, but never behind the paywall: billing itself, the account page's own actions and reading the setup.
EXEMPT_ENDPOINTS = frozenset({
    "billing_home", "billing_checkout", "billing_portal", "billing_return", "billing_status", "billing_redeem",
})
ENDPOINTS = EXEMPT_ENDPOINTS
# 2026-11-22 (owner): the Agency area is the agency's own workspace, open to its members without a plan.
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(AGENCY_ENDPOINTS)  # private (sign-in, no-store) like every workspace route
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(MESSAGING_PAGE_ENDPOINTS)   # project 2: the Agency area's messaging pages
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(CAPTURE_PAGE_ENDPOINTS)   # project 4: booking, forms, chat setup
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(AUTOMATION_PAGE_ENDPOINTS)   # project 5: pipeline, automations
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(ACCOUNT_TEMPLATE_ENDPOINTS)   # 2026-11-24: account templates
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(RESULTS_PAGE_ENDPOINTS)   # project 6: results report
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(MONEY_PAGE_ENDPOINTS)   # project 7: billing, money
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(CLIENT_APP_ENDPOINTS)   # project 8: the phone app
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(("agency_tiers", "agency_checkout"))   # 2026-11-27: agency tiers
# 2026-11-27: brand, plans and rebilling follow the agency tier gate (Agency Pro), not the owner report plans
EXEMPT_ENDPOINTS = EXEMPT_ENDPOINTS | frozenset(("agency_brand", "agency_plans", "agency_rebilling"))
# Private POSTs that only remove, clear or step back: allowed without access, so saved work stays the owner's to manage.
FREE_POSTS = frozenset({
    "account_delete_data", "financial_delete", "financial_balance_delete", "financial_document_delete", "sales_delete",
    "sales_delete_names", "financial_chat_clear", "sol_clear", "upload_summary_dismiss", "financial_check_cancel",
    "work_plan_delete", "work_task_delete", "work_idea_delete", "work_event_delete", "work_conversation_delete",
    "work_archive", "work_disconnect", "work_event_google_remove",
})


def _only_removes(endpoint: str) -> bool:
    """Discover's forms share an address between keeping and removing: the removing ones stay free (2026-12-23)."""
    return endpoint.startswith("work_discover") and request.form.get("op") in ("unsave", "off", "drop")


# POSTs that can finish and save a new report: each request that saves at least one counts as one analysis.
ANALYSIS_POSTS = frozenset({
    "financials_upload", "financial_check_answers", "financial_check_analyse", "financial_check_sheet", "financial_check_kind",
    "financial_check_columns", "financial_check_review", "financial_check_review_decide", "financial_batch_review",
    "financial_check_pdf_read",
})
# Ledger purposes that are an assistant reply the owner asked for (parsing help during an upload is not one).
REPLY_PURPOSES = frozenset({
    "financial_chat", "financial_interpretation", "sol_question", "sol_step", "workspace_chat", "deep_research_analysis",
})

# --------------------------------------------------------------------------- metered AI ledger


class MeteredLedger(AiLedger):
    """The AI ledger with plan allowances on top. One request that gets an assistant reply counts once, however many
    model calls it took; a request whose call failed releases its hold. With a plan in force the beta lifetime caps
    (GAMBIT_AI_USER_TOTAL_USD / _CREDITS) give way to the plan's allowance; the daily per-account and app-wide dollar
    limits still apply as abuse protection."""

    def __init__(self, path: Any, *, billing: Billing) -> None:
        super().__init__(path)
        self._billing = billing

    def reserve(self, owner_id: str, *, limits: Any, purpose: str, **kwargs: Any) -> int:  # type: ignore[override]
        ent = self._billing.entitlement_for(owner_id)
        tier_member = self._billing.tier_member   # review C1 (2026-11-27): lead searches follow the agency's plan
        if ent.active or (purpose.startswith("outreach_") and tier_member is not None and tier_member(owner_id)):
            limits = replace(limits, user_total_micro=UNLIMITED, user_credits=UNLIMITED)
        reservation = super().reserve(owner_id, limits=limits, purpose=purpose, **kwargs)
        if purpose in REPLY_PURPOSES:
            try:
                self._billing.hold_reply(owner_id, ent)
            except BudgetExceeded:
                super().fail(reservation, error_code="plan_limit")
                raise
            self._billing.track_call(reservation)
        return reservation

    def settle(self, reservation_id: int, **kwargs: Any) -> None:  # type: ignore[override]
        super().settle(reservation_id, **kwargs)
        self._billing.call_ended(reservation_id, ok=True)

    def fail(self, reservation_id: int, **kwargs: Any) -> None:  # type: ignore[override]
        super().fail(reservation_id, **kwargs)
        self._billing.call_ended(reservation_id, ok=False)


# --------------------------------------------------------------------------- the paywall


def _when(ts: float | None) -> str:
    if not ts:
        return ""
    moment = datetime.fromtimestamp(ts, PACIFIC)
    return f"{moment:%B} {moment.day}, {moment.year}"


class Billing:
    def __init__(self, store: BillingStore, config: StripeConfig | None, missing: list[str], *,
                 gateway_factory: Callable[[StripeConfig], Any] | None = None) -> None:
        self.store = store
        self.config = config
        self.missing = missing
        self._gateway_factory = gateway_factory or StripeGateway
        self._gateway: Any = None
        self._lock = threading.Lock()
        self._calls: dict[int, None] = {}
        self.redeem_throttle: Any = None  # set by register_billing_routes
        self.tier_member: Callable[[str], bool] | None = None  # set by register_agency_tier_pages (review C1)

    @property
    def sales_open(self) -> bool:
        return self.config is not None and self.config.monthly_open

    def gateway(self) -> Any:
        if self.config is None:
            return None
        with self._lock:
            if self._gateway is None:
                self._gateway = self._gateway_factory(self.config)
            return self._gateway

    # ------------------------------------------------------------- entitlement

    def entitlement_for(self, user_id: str) -> Entitlement:
        """Once per request (the paywall, the ledger and the page all ask)."""
        cache = g.setdefault("billing_ent", {}) if _in_request() else {}
        if user_id not in cache:
            cache[user_id] = entitlement.resolve(self.store, user_id)
        return cache[user_id]

    def forget_cached(self, user_id: str) -> None:
        if _in_request():
            g.setdefault("billing_ent", {}).pop(user_id, None)

    def beta_grace(self, user_id: str, eligible: bool) -> None:
        """Accounts the beta code let in get one Growth-level grant ending 30 days after the paywall first ran here."""
        if not eligible:
            return
        ends = self.store.fixed_time("paywall_started_at") + BETA_GRACE_DAYS * 86400
        if self.store.add_grant(user_id, plans.SOLWISE.id, source="beta", ends_at=ends, only_once=True) is not None:
            self.forget_cached(user_id)

    # ------------------------------------------------------------------ the gate

    def gate(self, user: Any, endpoint: str, back: str) -> Any:
        """Run before a private route for a signed-in account: None lets it through, anything else is the response.
        Reading saved work stays open to an account that ever had access; making new work needs access now."""
        if endpoint in EXEMPT_ENDPOINTS:
            return None
        if endpoint.startswith(("work_outreach", "work_discover")):   # 2026-11-27: lead searches also open with the agency's plan (Discover too, 2026-12-23)
            tier_pass = current_app.extensions.get("agency_tier_pass")
            if tier_pass is not None and tier_pass(user):
                return None
        ent = self.entitlement_for(user.id)
        if ent.active:
            if request.method == "POST" and endpoint in ANALYSIS_POSTS and self.hold_analysis(user.id) is None:
                return self._blocked("analyses", back, ent)
            return None
        if request.method == "POST":
            return None if endpoint in FREE_POSTS or _only_removes(endpoint) else self._blocked(ent.reason, back, ent)
        return None if ent.ever else self._blocked(ent.reason, back, ent)

    def _blocked(self, reason: str, back: str, ent: Entitlement) -> Any:
        wants_json = (request.is_json or request.accept_mimetypes.best == "application/json"
                      or request.headers.get("Sec-Fetch-Mode") in ("cors", "same-origin", "no-cors"))   # a script's fetch
        if reason == "analyses":
            message = (f"You have finished this period's {ent.limit('analysis')} analyses on {ent.plan.name if ent.plan else 'your plan'}. "
                       f"They renew on {_when(ent.resets_at)}. Your saved reports stay open, and nothing was charged.")
        elif reason == "payment_recovery":
            message = "Your last payment did not go through. Update your payment method in Billing to keep going."
        else:
            message = "Choose a plan (or enter an access code) to make new reports and ask the assistant."
        if wants_json:
            # ``text``/``state`` let Sol's panel show the message as its answer; ``message`` is what the Workspace shows
            return jsonify({"ok": False, "error": reason, "message": message, "text": message, "state": "limit",
                            "url": url_for("billing_home" if reason != "plan_required" else "plans")}), 402
        if reason in ("analyses", "payment_recovery"):
            session["billing_notice"] = message
            return redirect(url_for("billing_home"))
        return redirect(url_for("plans", reason=reason, next=back))

    # ------------------------------------------------------------------ usage

    def hold_reply(self, owner_id: str, ent: Entitlement) -> None:
        """Hold this request's one reply; raises BudgetExceeded("plan_required"/"plan_replies") when there is no room."""
        if not ent.active or ent.period is None:
            raise BudgetExceeded("plan_required")
        op = _request_op("reply")
        if not self.store.reserve(owner_id, ent.period, "reply", op, ent.limit("reply")):
            raise BudgetExceeded("plan_replies")
        if _in_request():
            g.billing_reply = {"owner": owner_id, "op": op, "failed": g.get("billing_reply", {}).get("failed", False),
                               "settled": g.get("billing_reply", {}).get("settled", False)}
        else:  # outside a request (scripts): count when the call settles
            self._pending_outside = (owner_id, op)

    def track_call(self, reservation: int) -> None:
        with self._lock:
            self._calls[reservation] = None

    def call_ended(self, reservation: int, *, ok: bool) -> None:
        with self._lock:
            if self._calls.pop(reservation, False) is False:
                return
        if _in_request() and g.get("billing_reply"):
            g.billing_reply["settled" if ok else "failed"] = True
            return
        pending = getattr(self, "_pending_outside", None)
        if pending:
            owner, op = pending
            (self.store.complete if ok else self.store.release)(owner, "reply", op)
            self._pending_outside = None

    def hold_analysis(self, owner_id: str) -> str | None:
        """Before a request that may save a report: a hold, or None when this period's analyses are used up."""
        ent = self.entitlement_for(owner_id)
        if not ent.active or ent.period is None:
            return None
        op = _request_op("analysis")
        if not self.store.reserve(owner_id, ent.period, "analysis", op, ent.limit("analysis")):
            return None
        g.billing_analysis = {"owner": owner_id, "op": op, "saved": False}
        return op

    def finish_request(self) -> None:
        """After every request: count what completed and release what did not."""
        hold = g.pop("billing_analysis", None)
        if hold:
            (self.store.complete if hold["saved"] else self.store.release)(hold["owner"], "analysis", hold["op"])
            if hold["saved"]:
                self.store.record("first_report_completed", hold["owner"])
        reply = g.pop("billing_reply", None)
        if reply:
            done = reply.get("settled") and not reply.get("failed")
            (self.store.complete if done else self.store.release)(reply["owner"], "reply", reply["op"])

    def plan_cap(self, owner_id: str) -> int | None:
        """Most saved, unarchived plans this account may hold (None: no cap applies)."""
        ent = self.entitlement_for(owner_id)
        return ent.plan.active_plans if ent.active and ent.plan else 0

    def view(self, user_id: str) -> dict[str, Any]:
        """Everything the billing page and the in-app banner show."""
        ent = self.entitlement_for(user_id)
        analysis = entitlement.usage(self.store, user_id, ent, "analysis")
        reply = entitlement.usage(self.store, user_id, ent, "reply")
        sub = self.store.subscription(user_id)
        return {
            "ent": ent, "plan": ent.plan, "analysis": analysis, "reply": reply,
            "resets": _when(ent.resets_at), "period_end": _when(ent.period_end or ent.resets_at),
            "sub": sub, "sub_plan": plans.get(sub.plan_id) if sub else None,
            "has_customer": self.store.customer_id(user_id) is not None,
        }


def _in_request() -> bool:
    return has_request_context()


def _request_op(kind: str) -> str:
    """One operation id per request (so a multi-call answer or a retried step is one use); a fresh one outside a request."""
    if not _in_request():
        return f"{kind}:{secrets.token_hex(12)}"
    if "billing_request_id" not in g:
        g.billing_request_id = secrets.token_hex(12)
    return f"{kind}:{g.billing_request_id}"


def analysis_saved() -> None:
    """Called where a new report is saved: the request's held analysis is now a completed one."""
    if _in_request() and g.get("billing_analysis"):
        g.billing_analysis["saved"] = True


# --------------------------------------------------------------------------- routes


def register_billing_routes(app: Flask, *, billing: Billing | None, current_user: Callable[[], Any],
                            ensure_csrf: Callable[[], str], check_csrf: Callable[[], None],
                            same_origin: Callable[[], None], no_store: Callable[[Any], Any], throttle: Any,
                            auth_on: Callable[[], bool]) -> None:
    if billing is not None:
        billing.redeem_throttle = throttle

    def brief_info() -> dict[str, Any] | None:
        lookup = current_app.extensions.get("brief_lookup")
        return lookup() if lookup else None

    def query(**extra: str) -> str:
        return urllib.parse.urlencode({k: v for k, v in extra.items() if v})

    @app.get("/pricing", endpoint="plans")
    def pricing_page() -> Any:
        from gambit.web.brief_routes import suggested_plan   # one rule for the suggestion, shared with the brief page
        info = brief_info() if auth_on() or billing is None else None
        answers = (info or {}).get("answers") or {}
        suggested, badge = suggested_plan(answers)
        chosen = plans.get(request.args.get("plan"))
        interval = plans.YEAR if request.args.get("billing") == plans.YEAR else plans.MONTH
        user = current_user() if auth_on() else None
        yearly_open = billing is not None and billing.config is not None and billing.config.yearly_open
        tier_prices = billing.config.tier_prices if billing is not None and billing.config is not None else {}
        common = {"page": "plans", "plans": plans.PLANS, "agency_tiers": plans.AGENCY_TIERS, "agency_note": plans.AGENCY_USAGE_NOTE, "chosen": chosen, "suggested": suggested, "badge": badge,
                  "interval": interval, "yearly_open": yearly_open, "saving": plans.YEARLY_SAVING,
                  "goal": (info or {}).get("goal") or "", "has_brief": bool((info or {}).get("brief")),
                  "every": plans.EVERY_PLAN, "rules": plans.USAGE_RULES, "recommended": plans.RECOMMENDED,
                  "query_for": lambda p: url_for("plans", plan=p.id),
                  "tier_open": {t.id: bool(tier_prices.get(t.id)) for t in plans.AGENCY_TIERS},
                  "tier_href": url_for("agency_tiers") if user is not None and "agency_tiers" in current_app.view_functions
                  else url_for("signup", next="/agency")}
        if billing is None:   # the local single-person app (no accounts): the page still states the prices
            return render_template("plans.html", user=None, view=None, sales_open=False, paywall=False, reason="",
                                   notice="", login_url="", signup_url="", **common)
        view = billing.view(user.id) if user is not None else None
        if user is not None:
            ensure_csrf()
            if view and not view["ent"].active:
                billing.store.record("paywall_viewed", user.id)
            if chosen is not None:
                billing.store.record("plan_selected", user.id, plan_id=chosen.id)
        reason = request.args.get("reason", "")
        notices = {
            "canceled": "Checkout was closed before paying, so nothing was charged. Your brief is saved; pick a plan when you are ready.",
            "unavailable": "Checkout could not start just now, and nothing was charged. Please try again in a minute.",
        }
        if request.args.get("checkout") == "canceled" and user is not None:
            billing.store.record("checkout_abandoned", user.id, plan_id=chosen.id if chosen else "")
        response = make_response(render_template(
            "plans.html", user=user, view=view, sales_open=billing.sales_open, paywall=True,
            reason=reason if reason in ("plan_required", "payment_recovery") else "",
            notice=notices.get(request.args.get("checkout", ""), ""), login_url=url_for("login", next=request.full_path.rstrip("?")),
            redeem_error=session.pop("redeem_error", ""), signup_url=url_for("signup", next=request.full_path.rstrip("?")), **common))
        return no_store(response) if user is not None else response

    if billing is None:
        return

    # ---------------------------------------------------------------- checkout

    @app.post("/billing/checkout", endpoint="billing_checkout")
    def billing_checkout() -> Any:
        same_origin()
        check_csrf()
        user = g.user
        plan = plans.get(request.form.get("plan"))
        interval = request.form.get("interval") or plans.MONTH
        if plan is None or interval not in plans.INTERVALS:
            abort(400)
        back = url_for("plans") + "?" + query(plan=plan.id, billing=interval, checkout="unavailable")
        ent = billing.entitlement_for(user.id)
        sub = billing.store.subscription(user.id)
        if ent.kind == "paid" or (sub is not None and (sub.status in entitlement.RECOVERY_STATUSES
                                                    or entitlement.subscription_grants_access(sub, time.time()))):
            return redirect(url_for("billing_home"))   # one subscription per account: manage it, never buy a second
        gateway = billing.gateway()
        if gateway is None or not gateway.price_ok(plan, interval):
            return redirect(back)
        action, current = billing.store.claim_checkout(user.id, f"{plan.id}:{interval}")
        if action == "reuse" and current and current.url:
            return redirect(current.url, 303)
        if action == "wait":
            for _ in range(20):   # a double click: the first request is creating the session right now
                time.sleep(0.25)
                current = billing.store.checkout(user.id)
                if current and current.url:
                    return redirect(current.url, 303)
            return redirect(back)
        assert current is not None
        try:
            customer = billing.store.customer_id(user.id)
            if customer is None:
                customer = billing.store.save_customer(user.id, gateway.create_customer(user.id, user.email))
            made = gateway.create_checkout(user_id=user.id, customer_id=customer, plan=plan, nonce=current.nonce,
                                           cancel_query=query(plan=plan.id, billing=interval, checkout="canceled"),
                                           interval=interval)
        except Exception as error:  # noqa: BLE001 - any Stripe failure: nothing charged, the owner may try again
            log.error("Stripe checkout could not start (%s)", type(error).__name__)
            billing.store.drop_checkout(user.id, current.nonce)
            return redirect(back)
        billing.store.finish_checkout(user.id, current.nonce, made["id"], made["url"], made["expires_at"])
        billing.store.record("checkout_started", user.id, plan_id=plan.id)
        return redirect(made["url"], 303)

    @app.get("/billing/return", endpoint="billing_return")
    def billing_return() -> Any:
        """Stripe sends the owner back here. The session must be this account's own; access comes only from the
        subscription's state at Stripe, read on the server."""
        user = g.user
        session_id = (request.args.get("session_id") or "")[:200]
        gateway = billing.gateway()
        if gateway is None or not session_id.startswith("cs_"):
            abort(404)
        try:
            checkout = gateway.get_checkout(session_id)
        except Exception as error:  # noqa: BLE001
            log.warning("A returned checkout could not be read (%s)", type(error).__name__)
            abort(404)
        customer = checkout.get("customer")
        customer = customer.get("id") if isinstance(customer, dict) else customer
        if checkout.get("client_reference_id") != user.id or not customer or customer != billing.store.customer_id(user.id):
            abort(404)
        subscription = checkout.get("subscription")
        subscription = subscription.get("id") if isinstance(subscription, dict) else subscription
        if checkout.get("status") == "complete" and subscription:
            try:
                reconcile(billing.store, gateway, str(subscription))
            except Exception as error:  # noqa: BLE001 - the webhook will bring it in; the page keeps checking
                log.warning("Reconciling a returned checkout failed (%s)", type(error).__name__)
            billing.store.drop_checkout(user.id)
            billing.forget_cached(user.id)
        return no_store(make_response(render_template(
            "billing_return.html", page="account", view=billing.view(user.id), paid=checkout.get("status") == "complete",
            next_url=url_for("first_task_page"), next_label="Start your first task")))

    @app.get("/billing/status", endpoint="billing_status")
    def billing_status() -> Any:
        ent = billing.entitlement_for(g.user.id)
        return no_store(jsonify({"active": ent.active, "kind": ent.kind, "plan": ent.plan.id if ent.plan else None,
                                 "reason": ent.reason}))

    @app.get("/billing", endpoint="billing_home")
    def billing_home() -> Any:
        ensure_csrf()
        user = g.user
        return no_store(make_response(render_template(
            "billing.html", page="account", view=billing.view(user.id), rules=plans.USAGE_RULES, plans=plans.PLANS,
            sales_open=billing.sales_open, next_url=url_for("first_task_page"), next_label="Your first task", notice=session.pop("billing_notice", ""))))

    @app.post("/billing/portal", endpoint="billing_portal")
    def billing_portal() -> Any:
        same_origin()
        check_csrf()
        customer = billing.store.customer_id(g.user.id)
        gateway = billing.gateway()
        if customer is None or gateway is None:
            session["billing_notice"] = "Billing management is not available for this account yet."
            return redirect(url_for("billing_home"))
        try:
            return redirect(gateway.create_portal(customer), 303)
        except Exception as error:  # noqa: BLE001
            log.error("Stripe billing portal could not open (%s)", type(error).__name__)
            session["billing_notice"] = "Billing management could not open just now. Please try again in a minute."
            return redirect(url_for("billing_home"))

    # ------------------------------------------------------------- access code

    @app.post("/billing/redeem", endpoint="billing_redeem")
    def billing_redeem() -> Any:
        same_origin()
        check_csrf()
        user = g.user
        back = url_for("plans")
        key = "redeem:" + user.id
        if throttle.blocked(key):
            session["redeem_error"] = "Too many tries. Please wait an hour and try again."
            return redirect(back + "#access-code")
        if not user.email_confirmed:
            session["redeem_error"] = "Confirm your email address first, then enter the code."
            return redirect(back + "#access-code")
        if billing.entitlement_for(user.id).kind == "paid":
            session["redeem_error"] = "Your subscription already gives you full access, so the code was not used."
            return redirect(back + "#access-code")
        try:
            grant = billing.store.redeem((request.form.get("code") or "")[:80], user_id=user.id, email=user.email)
        except RedeemError as error:
            throttle.record(key)
            session["redeem_error"] = {
                "already_testing": "You already have test access. It was not extended.",
                "already_redeemed": "You have already used this code. It cannot restart or extend test access.",
            }.get(error.code, "That code is not valid for this account. Check it, or ask whoever sent it.")
            return redirect(back + "#access-code")
        throttle.reset(key)
        billing.forget_cached(user.id)
        billing.store.record("test_access_started", user.id, plan_id=grant.plan_id, tester=True)
        billing.store.record("tester_grant_activated", user.id, plan_id=grant.plan_id, tester=True)
        session["billing_notice"] = f"Test access is on until {_when(grant.ends_at)}."
        return redirect(url_for("first_task_page"))

    # ----------------------------------------------------------------- webhook

    @app.post("/billing/webhook", endpoint="billing_webhook")
    def billing_webhook() -> Any:
        """Stripe's server calls this; it carries no session or CSRF token, so the signature on the untouched body is the
        only proof. Unsigned, badly signed or stale bodies are refused; an error makes Stripe deliver again."""
        gateway = billing.gateway()
        if gateway is None:
            return jsonify({"error": "billing_not_configured"}), 503
        payload = request.get_data(cache=False)
        try:
            event = gateway.parse_event(payload, request.headers.get("Stripe-Signature", ""))
        except SignatureError:
            return jsonify({"error": "bad_signature"}), 400
        try:
            outcome = handle_event(billing.store, gateway, event)
        except Exception as error:  # noqa: BLE001 - not marked done, so Stripe retries
            log.error("A Stripe event could not be handled (%s, %s)", str(event.get("type", ""))[:60], type(error).__name__)
            return jsonify({"error": "retry"}), 500
        return jsonify({"ok": True, "outcome": outcome})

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

from flask import Flask, abort, g, has_request_context, jsonify, make_response, redirect, render_template, request, session, url_for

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
ENDPOINTS = EXEMPT_ENDPOINTS  # private (sign-in, no-store) like every workspace route
# Private POSTs that only remove, clear or step back: allowed without access, so saved work stays the owner's to manage.
FREE_POSTS = frozenset({
    "account_delete_data", "financial_delete", "financial_balance_delete", "financial_document_delete", "sales_delete",
    "sales_delete_names", "financial_chat_clear", "sol_clear", "upload_summary_dismiss", "financial_check_cancel",
    "work_plan_delete", "work_task_delete", "work_idea_delete", "work_event_delete", "work_conversation_delete",
    "work_archive", "work_disconnect", "work_event_google_remove",
})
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

# --------------------------------------------------------------------------- questionnaire

QUESTIONS: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    ("b", "What kind of business are you running?", (
        ("services", "Services"), ("retail", "Retail or ecommerce"), ("food", "Food and hospitality"), ("other", "Something else"))),
    ("h", "What would you like help with first?", (
        ("profit", "Understanding profit"), ("sales", "Understanding sales"), ("next", "Deciding what to do next"),
        ("decision", "Organizing a business decision"))),
    ("i", "What do you already have?", (
        ("spreadsheet", "A spreadsheet or export"), ("report", "A report"), ("notes", "Notes and questions"),
        ("scratch", "Starting from scratch"))),
    ("f", "How often would you use a business check-in?", (
        ("monthly", "Monthly"), ("weekly", "Weekly"), ("several", "Several times a week"))),
)
HINTS = {
    "spreadsheet": "CSV or Excel from your bookkeeping, POS or online store",
    "report": "A profit and loss, balance sheet or sales report (CSV, Excel or a PDF with selectable text)",
    "notes": "Questions you want answered or a decision you are weighing",
    "scratch": "No files yet: start from a question or a sample",
}
ANSWER_KEYS = tuple(q[0] for q in QUESTIONS)


def clean_answers(source: Any) -> dict[str, str]:
    """Only known answers to known questions; anything else is dropped, never echoed."""
    out: dict[str, str] = {}
    for key, _q, options in QUESTIONS:
        value = source.get(key) if source is not None else None
        if isinstance(value, str) and value in {o[0] for o in options}:
            out[key] = value
    return out


def label(key: str, value: str) -> str:
    for k, _q, options in QUESTIONS:
        if k == key:
            return dict(options).get(value, "")
    return ""


FIRST_STEPS = {
    # (help, have) -> (headline, first action, where it goes, button)
    "profit": ("See where your profit goes", "Add your profit and loss (CSV, Excel or a PDF with selectable text). Solwise checks every total, then shows profit, margin and what changed between periods."),
    "sales": ("See what is driving your sales", "Add a sales or order export. Solwise shows sales by month, top items and customers, and how much came from price, volume and mix."),
    "next": ("Turn your numbers into a next step", "Add your latest profit and loss or sales export, then ask the assistant what to look at first. It answers from your own figures and can turn the answer into a plan."),
    "decision": ("Lay a decision out before you make it", "Start a plan from a ready-made kit (hire, new product, price change and more): money in and out, payback and what has to be true, with tasks and check-ins."),
}


def first_step(answers: dict[str, str]) -> dict[str, str]:
    goal = answers.get("h", "profit")
    have = answers.get("i", "spreadsheet")
    headline, action = FIRST_STEPS.get(goal, FIRST_STEPS["profit"])
    if have in ("notes", "scratch") and goal != "decision":
        action = ("No files needed to begin: ask the assistant your first question, or walk through the sample below. "
                  "When you have an export from your bookkeeping or store, add it and the answers use your own figures.")
    return {"headline": headline, "action": action}


def first_task(answers: dict[str, str]) -> tuple[str, str]:
    """(endpoint, button) for the first real task after access starts, matching the setup answers."""
    goal, have = answers.get("h"), answers.get("i")
    if goal == "decision":
        return "work_build_kits", "Start your first plan"
    if have in ("notes", "scratch"):
        return "work_chat", "Ask your first question"
    return "workspace", "Add your first report"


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
        if ent.active:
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

    @property
    def sales_open(self) -> bool:
        return self.config is not None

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
        if self.store.add_grant(user_id, plans.GROWTH.id, source="beta", ends_at=ends, only_once=True) is not None:
            self.forget_cached(user_id)

    # ------------------------------------------------------------------ the gate

    def gate(self, user: Any, endpoint: str, back: str) -> Any:
        """Run before a private route for a signed-in account: None lets it through, anything else is the response.
        Reading saved work stays open to an account that ever had access; making new work needs access now."""
        if endpoint in EXEMPT_ENDPOINTS:
            return None
        ent = self.entitlement_for(user.id)
        if ent.active:
            if request.method == "POST" and endpoint in ANALYSIS_POSTS and self.hold_analysis(user.id) is None:
                return self._blocked("analyses", back, ent)
            return None
        if request.method == "POST":
            return None if endpoint in FREE_POSTS else self._blocked(ent.reason, back, ent)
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
            "resets": _when(ent.resets_at), "sub": sub, "sub_plan": plans.get(sub.plan_id) if sub else None,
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

    def anon_subject() -> str:
        if "anon" not in session:
            session["anon"] = secrets.token_hex(12)
        return "a:" + session["anon"]

    def setup_from_request() -> dict[str, str]:
        answers = clean_answers(request.args)
        if not answers:
            answers = clean_answers(session.get("setup") or {})
        return answers

    def keep_setup(answers: dict[str, str], plan_id: str | None) -> None:
        """Anonymous answers live in the signed session cookie (they survive sign-in); a signed-in account's go to
        billing.db, validated, never as access."""
        if answers:
            session["setup"] = answers
        user = current_user() if auth_on() else None
        if user is not None and billing is not None and (answers or plan_id):
            saved = billing.store.setup(user.id)
            billing.store.save_setup(user.id, answers or (saved[0] if saved else {}), plan_id)

    def saved_setup(user_id: str) -> dict[str, str]:
        if billing is None:
            return {}
        saved = billing.store.setup(user_id)
        return clean_answers(saved[0]) if saved else {}

    def query(answers: dict[str, str], **extra: str) -> str:
        return urllib.parse.urlencode({**answers, **{k: v for k, v in extra.items() if v}})

    # ----------------------------------------------------------- questionnaire

    @app.get("/get-started", endpoint="onboarding_quiz")
    def onboarding_quiz() -> Any:
        """Four quick questions, one per screen; the answers ride in the address so Back and refresh keep them."""
        user = current_user() if auth_on() else None
        if user is not None and billing is not None and billing.entitlement_for(user.id).active:
            return redirect(url_for("workspace"))   # a returning customer never repeats the setup
        answers = clean_answers(request.args)
        if billing is not None and not answers:
            billing.store.record("onboarding_started", anon_subject())
        step = next((n for n, (key, _q, _o) in enumerate(QUESTIONS) if key not in answers), None)
        if step is None:
            return redirect(url_for("onboarding_preview") + "?" + query(answers))
        key, question, options = QUESTIONS[step]
        before = {k: v for k, v in answers.items() if ANSWER_KEYS.index(k) < step}
        back = (url_for("onboarding_quiz") + "?" + query({k: v for k, v in before.items() if ANSWER_KEYS.index(k) < step - 1})
                if step else url_for("home"))
        choices = [{"value": value, "label": text, "hint": HINTS.get(value, ""),
                    "href": url_for("onboarding_quiz") + "?" + query({**before, key: value})} for value, text in options]
        said = [label(k, v) for k, v in before.items()]
        return render_template("get_started.html", page="get_started", step=step + 1, total=len(QUESTIONS), question=question,
                               choices=choices, back=back, said=said, suggested=plans.GROWTH)

    @app.get("/get-started/preview", endpoint="onboarding_preview")
    def onboarding_preview() -> Any:
        answers = clean_answers(request.args) or clean_answers(session.get("setup") or {})
        if len(answers) < len(QUESTIONS):
            return redirect(url_for("onboarding_quiz") + "?" + query(answers))
        keep_setup(answers, None)
        if billing is not None:
            subject = anon_subject()
            billing.store.record("onboarding_completed", subject)
            billing.store.record("preview_viewed", subject)
        suggested = plans.get(plans.suggested_for(answers.get("f"))) or plans.GROWTH
        user = current_user() if auth_on() else None
        pricing_url = url_for("plans") + "?" + query(answers, plan=suggested.id)
        if user is not None or not auth_on():
            continue_url = pricing_url
        else:
            continue_url = url_for("signup") + "?" + urllib.parse.urlencode({"next": url_for("plans") + "?" + query(answers, plan=suggested.id)})
        return render_template("get_started_preview.html", page="get_started", answers=answers,
                               said=[label(k, v) for k, v in answers.items()], step_info=first_step(answers),
                               suggested=suggested, continue_url=continue_url, pricing_url=pricing_url,
                               login_url=url_for("login", next=url_for("plans") + "?" + query(answers, plan=suggested.id)),
                               signed_in=user is not None, sample=answers.get("h") == "sales" and "sales" or "profit",
                               restart_url=url_for("onboarding_quiz"))

    # ----------------------------------------------------------------- pricing

    @app.get("/pricing", endpoint="plans")
    def pricing_page() -> Any:
        answers = setup_from_request()
        chosen = plans.get(request.args.get("plan"))
        user = current_user() if auth_on() else None
        if billing is None:   # the local single-person app (no accounts): the page still states the prices
            return render_template("plans.html", page="pricing", plans=plans.PLANS, chosen=chosen, answers=answers, user=None,
                                   view=None, sales_open=False, paywall=False, reason="", every=plans.EVERY_PLAN,
                                   rules=plans.USAGE_RULES, recommended=plans.RECOMMENDED, notice="", login_url="",
                                   query_for=lambda p: "")
        keep_setup(answers, chosen.id if chosen else None)
        view = billing.view(user.id) if user is not None else None
        if user is not None:
            ensure_csrf()
            if view and not view["ent"].active:
                billing.store.record("paywall_viewed", user.id)
            if chosen is not None:
                billing.store.record("plan_selected", user.id, plan_id=chosen.id)
        reason = request.args.get("reason", "")
        notices = {
            "canceled": "Checkout was closed before paying, so nothing was charged. Your setup is saved; pick a plan when you are ready.",
            "unavailable": "Checkout could not start just now, and nothing was charged. Please try again in a minute.",
        }
        notice = notices.get(request.args.get("checkout", ""), "")
        login_url = url_for("login", next=request.full_path.rstrip("?"))

        def query_for(plan: plans.Plan) -> str:
            return url_for("plans") + "?" + query(answers, plan=plan.id)

        response = make_response(render_template(
            "plans.html", page="pricing", plans=plans.PLANS, chosen=chosen, answers=answers, user=user, view=view,
            sales_open=billing.sales_open, paywall=True, reason=reason if reason in ("plan_required", "payment_recovery", "analyses") else "",
            every=plans.EVERY_PLAN, rules=plans.USAGE_RULES, recommended=plans.RECOMMENDED, notice=notice, login_url=login_url,
            query_for=query_for, redeem_error=session.pop("redeem_error", ""), signup_url=url_for("signup", next=request.full_path.rstrip("?"))))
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
        if plan is None:
            abort(400)
        answers = clean_answers(request.form) or saved_setup(user.id)
        back = url_for("plans") + "?" + query(answers, plan=plan.id, checkout="unavailable")
        ent = billing.entitlement_for(user.id)
        sub = billing.store.subscription(user.id)
        if ent.kind == "paid" or (sub is not None and sub.status in entitlement.RECOVERY_STATUSES):
            return redirect(url_for("billing_home"))   # one subscription per account: manage it, never buy a second
        gateway = billing.gateway()
        if gateway is None or not gateway.price_ok(plan):
            return redirect(back)
        billing.store.save_setup(user.id, answers, plan.id)
        action, current = billing.store.claim_checkout(user.id, plan.id)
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
                                           cancel_query=query(answers, plan=plan.id, checkout="canceled"))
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
        endpoint, button = first_task(saved_setup(user.id))
        return no_store(make_response(render_template(
            "billing_return.html", page="account", view=billing.view(user.id), paid=checkout.get("status") == "complete",
            next_url=url_for(endpoint), next_label=button)))

    @app.get("/billing/status", endpoint="billing_status")
    def billing_status() -> Any:
        ent = billing.entitlement_for(g.user.id)
        return no_store(jsonify({"active": ent.active, "kind": ent.kind, "plan": ent.plan.id if ent.plan else None,
                                 "reason": ent.reason}))

    @app.get("/billing", endpoint="billing_home")
    def billing_home() -> Any:
        ensure_csrf()
        user = g.user
        endpoint, button = first_task(saved_setup(user.id))
        return no_store(make_response(render_template(
            "billing.html", page="account", view=billing.view(user.id), rules=plans.USAGE_RULES, plans=plans.PLANS,
            sales_open=billing.sales_open, next_url=url_for(endpoint), next_label=button, notice=session.pop("billing_notice", ""))))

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
        back = url_for("plans") + "?" + query(saved_setup(user.id))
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
        session["billing_notice"] = f"Test access is on until {_when(grant.ends_at)}."
        return redirect(url_for("billing_home"))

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

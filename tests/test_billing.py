"""Launch 2026-11-08 (one plan since 2026-12-21): the plan, the server-side paywall, Stripe checkout and webhooks, test access codes and
plan allowances. Real Flask routes and SQLite; a fake Stripe gateway (no network); real Stripe signature checks."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
import time

import pytest
from test_financial_upload_web import FinEnv, text

from gambit.billing import entitlement, plans
from gambit.billing.admin import main as admin_main
from gambit.billing.gateway import SignatureError, StripeConfig, StripeGateway, config_from_env
from gambit.billing.store import RESERVATION_SECONDS, BillingStore, RedeemError, Subscription, code_hash, new_code
from gambit.billing.sync import handle_event, reconcile
from gambit.insights.ledger import BudgetExceeded, Limits
from gambit.workspace.store import PlanCapReached, WorkspaceStore

PRICES = {"solwise": "price_solwise"}   # 2026-12-21: one plan
YEARLY = {"solwise": "price_solwise_y"}
STRIPE_ENV = {"STRIPE_SECRET_KEY": "sk_test_x", "STRIPE_WEBHOOK_SECRET": "whsec_test", "GAMBIT_PUBLIC_URL": "http://127.0.0.1:5000",
              **{p.price_env: PRICES[p.id] for p in plans.PLANS}, **{p.yearly_env: YEARLY[p.id] for p in plans.PLANS}}
NOW = 1_800_000_000.0


class Clock:
    def __init__(self, now: float = NOW) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeGateway:
    """Stands in for StripeGateway: the same methods, plain dicts, every call recorded."""

    def __init__(self, config: StripeConfig) -> None:
        self.config = config
        self.calls: list[tuple] = []
        self.subscriptions: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.price_good = True
        self.fail_checkout = False

    def price_ok(self, plan, interval="month"):
        return self.price_good

    def create_customer(self, user_id, email):
        self.calls.append(("customer", user_id))
        return "cus_" + hashlib.sha256(user_id.encode()).hexdigest()[:10]

    def create_checkout(self, *, user_id, customer_id, plan, nonce, cancel_query, interval="month"):
        self.calls.append(("checkout", user_id, plan.id, nonce, interval))
        if self.fail_checkout:
            raise RuntimeError("stripe down")
        sid = f"cs_test_{len(self.sessions) + 1}"
        self.sessions[sid] = {"id": sid, "client_reference_id": user_id, "customer": customer_id, "status": "open",
                              "subscription": None, "mode": "subscription"}
        return {"id": sid, "url": f"https://checkout.stripe.test/{sid}", "expires_at": time.time() + 3600}

    def get_checkout(self, session_id):
        return self.sessions[session_id]

    def get_subscription(self, subscription_id):
        self.calls.append(("get_subscription", subscription_id))
        return self.subscriptions[subscription_id]

    def create_portal(self, customer_id):
        self.calls.append(("portal", customer_id))
        return "https://billing.stripe.test/p"

    def parse_event(self, payload, signature):
        if signature != "good":
            raise SignatureError("bad")
        return json.loads(payload)


def stripe_sub(sub_id, customer, *, status="active", price="price_solwise", start=NOW - 10, end=NOW + 30 * 86400, cancel=False):
    return {"id": sub_id, "customer": customer, "status": status, "cancel_at_period_end": cancel,
            "items": {"data": [{"price": {"id": price}, "current_period_start": start, "current_period_end": end}]}}


def config() -> StripeConfig:
    made, missing = config_from_env(STRIPE_ENV, STRIPE_ENV["GAMBIT_PUBLIC_URL"])
    assert made is not None and not missing
    return made


@pytest.fixture
def store(tmp_path):
    return BillingStore(tmp_path / "billing.db", clock=Clock())


# ============================================================== plans: one source of truth

def test_one_plan_is_4999_a_month_in_usd_cents():
    """2026-12-21 (owner): one plan, $49.99 a month or $419.88 a year (30% off)."""
    assert [(p.id, p.price_cents) for p in plans.PLANS] == [("solwise", 4999)]
    assert [p.price_label for p in plans.PLANS] == ["$49.99"]
    assert [(p.yearly_label, p.yearly_monthly_label) for p in plans.PLANS] == [("$419.88", "$34.99")]
    assert all(0.295 <= 1 - p.yearly_cents / (p.price_cents * 12) <= 0.305 for p in plans.PLANS)   # 30% off
    assert [(p.analyses, p.ai_replies, p.active_plans) for p in plans.PLANS] == [(20, 300, 5)]
    assert plans.get("enterprise") is None and plans.get(None) is None and plans.get(["growth"]) is None
    assert plans.get("growth") is plans.SOLWISE   # a retired plan's subscription or grant is the one plan


def test_checkout_is_closed_until_every_stripe_setting_is_present():
    made, missing = config_from_env({**STRIPE_ENV, "STRIPE_PRICE_SOLWISE_MONTHLY": ""}, "https://solwise.org")
    # 2026-12-21: no plan Price closes checkout but keeps a config, so the webhook still syncs subscriptions
    assert made is not None and not made.monthly_open and missing == ["STRIPE_PRICE_SOLWISE_MONTHLY"]
    assert made.price_for("solwise", "month") is None and made.plan_for_price("") is None
    made, missing = config_from_env({**STRIPE_ENV, "STRIPE_WEBHOOK_SECRET": ""}, "https://solwise.org")
    assert made is None and missing == ["STRIPE_WEBHOOK_SECRET"]
    made, missing = config_from_env(STRIPE_ENV, None)
    assert made is None and missing == ["GAMBIT_PUBLIC_URL"]
    assert "sk_test_x" not in repr(config())   # secrets never appear in a repr or log line


# ============================================================== access codes

def test_codes_are_stored_only_as_hashes(store, tmp_path):
    code = new_code()
    assert re.fullmatch(r"[A-Z2-9]{4}(-[A-Z2-9]{4}){4}", code)
    store.create_code(code, plan_id="solwise", emails=["t@example.com"])
    raw = (tmp_path / "billing.db").read_bytes()
    assert code.encode() not in raw and code.replace("-", "").encode() not in raw
    assert code_hash(code) == code_hash(code.lower().replace("-", " "))


def test_a_valid_code_gives_seven_days_of_growth_test_access(store):
    code = new_code()
    store.create_code(code, plan_id="solwise", emails=["T@Example.com"])
    grant = store.redeem(code, user_id="u1", email="t@example.com")
    assert grant.plan_id == "solwise" and grant.ends_at - grant.starts_at == 7 * 86400
    ent = entitlement.resolve(store, "u1")
    assert ent.kind == "tester" and ent.active and ent.plan is plans.SOLWISE and ent.status == "test"


@pytest.mark.parametrize("case", ["invalid", "expired", "revoked", "wrong_account", "already_redeemed", "used_up"])
def test_bad_codes_are_refused(store, case):
    code = new_code()
    made = store.create_code(code, plan_id="solwise", emails=["t@example.com", "u@example.com"])
    if case == "expired":
        store.clock.now += 25 * 3600
    if case == "revoked":
        store.revoke_code(made.id)
    if case == "already_redeemed":
        store.redeem(code, user_id="u1", email="t@example.com")
    if case == "used_up":
        store.redeem(code, user_id="u2", email="u@example.com")
    with pytest.raises(RedeemError) as raised:
        store.redeem("WRONG-CODE" if case == "invalid" else code, user_id="u1",
                     email="x@example.com" if case == "wrong_account" else "t@example.com")
    assert raised.value.code == case


def test_reusing_a_code_never_extends_or_restarts_access(store):
    code = new_code()
    store.create_code(code, plan_id="solwise", emails=["t@example.com"], max_redemptions=5)
    first = store.redeem(code, user_id="u1", email="t@example.com")
    store.clock.now += 3 * 86400
    with pytest.raises(RedeemError):
        store.redeem(code, user_id="u1", email="t@example.com")
    assert store.active_grant("u1").ends_at == first.ends_at


def test_simultaneous_redemptions_cannot_exceed_the_limit(store):
    code = new_code()
    emails = [f"t{i}@example.com" for i in range(12)]
    store.create_code(code, plan_id="solwise", emails=emails, max_redemptions=3)
    results: list[str] = []

    def go(i):
        try:
            store.redeem(code, user_id=f"u{i}", email=emails[i])
            results.append("ok")
        except RedeemError as error:
            results.append(error.code)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 3 and results.count("used_up") == 9


def test_a_grant_ends_on_time_and_can_be_revoked(store):
    code = new_code()
    made = store.create_code(code, plan_id="solwise", emails=["t@example.com"])
    store.redeem(code, user_id="u1", email="t@example.com")
    store.revoke_code(made.id, with_grants=True)
    assert entitlement.resolve(store, "u1").kind == "none"
    grant = store.add_grant("u2", "solwise", source="admin", days=1)
    store.clock.now += 86400 + 1
    ent = entitlement.resolve(store, "u2")
    assert ent.kind == "none" and ent.ever is True and grant is not None


# ============================================================== entitlement from Stripe state

def sub_row(status="active", plan_id="solwise", paid_through=NOW + 100, sub_id="sub_1", user="u1"):
    return Subscription(user, sub_id, "cus_1", plan_id, status, NOW - 10, NOW + 100, paid_through, False, 0.0)


@pytest.mark.parametrize("status,active", [("active", True), ("past_due", True), ("incomplete", False),
                                           ("incomplete_expired", False), ("unpaid", False), ("canceled", False),
                                           ("paused", False)])
def test_only_paying_statuses_grant_access(store, status, active):
    store.apply_subscription(sub_row(status), grants_access=lambda s: False)
    assert entitlement.resolve(store, "u1").active is active


def test_past_due_keeps_only_the_interval_already_paid(store):
    store.apply_subscription(sub_row("past_due", paid_through=NOW - 1), grants_access=lambda s: False)
    ent = entitlement.resolve(store, "u1")
    assert ent.kind == "none" and ent.reason == "payment_recovery"


def test_an_unknown_price_grants_nothing(store):
    store.apply_subscription(sub_row(plan_id=None), grants_access=lambda s: False)
    assert entitlement.resolve(store, "u1").kind == "none"


def test_a_real_subscription_wins_over_a_test_grant(store):
    store.add_grant("u1", "solwise", source="admin", days=5)
    store.apply_subscription(sub_row(plan_id="solwise"), grants_access=lambda s: False)
    ent = entitlement.resolve(store, "u1")
    assert ent.kind == "paid" and ent.plan is plans.SOLWISE


def test_a_stale_event_about_an_older_subscription_cannot_revoke_the_current_one(store):
    grants = lambda s: entitlement.subscription_grants_access(s, store.clock())   # noqa: E731
    store.apply_subscription(sub_row(sub_id="sub_new"), grants_access=grants)
    assert store.apply_subscription(sub_row("canceled", sub_id="sub_old", paid_through=0), grants_access=grants) is False
    assert store.subscription("u1").stripe_subscription_id == "sub_new"


# ============================================================== usage allowances

def test_parallel_requests_cannot_overspend_an_allowance(store):
    wins: list[bool] = []
    threads = [threading.Thread(target=lambda i=i: wins.append(store.reserve("u1", "p1", "analysis", f"op{i}", 5)))
               for i in range(25)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert wins.count(True) == 5 and store.used("u1", "p1", "analysis") == 5


def test_a_retry_with_the_same_operation_counts_once_and_failures_release(store):
    assert store.reserve("u1", "p1", "reply", "op", 2) and store.reserve("u1", "p1", "reply", "op", 2)
    store.complete("u1", "reply", "op")
    assert store.used("u1", "p1", "reply") == 1
    assert store.reserve("u1", "p1", "reply", "op2", 2)
    store.release("u1", "reply", "op2")
    assert store.used("u1", "p1", "reply") == 1
    store.reserve("u1", "p1", "reply", "op3", 2)
    store.clock.now += RESERVATION_SECONDS + 1   # a hold nobody finished stops counting
    assert store.used("u1", "p1", "reply") == 1


def test_usage_is_per_owner_and_per_billing_period(store):
    store.reserve("u1", "s:sub_1:100", "analysis", "a", 5)
    store.complete("u1", "analysis", "a")
    assert store.used("u2", "s:sub_1:100", "analysis") == 0
    assert store.used("u1", "s:sub_1:200", "analysis") == 0   # the next period starts fresh; no rollover


def test_plan_switch_or_webhook_replay_does_not_reset_usage(store):
    store.apply_subscription(sub_row(plan_id="solwise"), grants_access=lambda s: False)
    period = entitlement.resolve(store, "u1").period
    store.reserve("u1", period, "analysis", "a", 20)
    store.complete("u1", "analysis", "a")
    store.apply_subscription(sub_row(plan_id="solwise"), grants_access=lambda s: False)   # same period start
    ent = entitlement.resolve(store, "u1")
    assert ent.period == period and entitlement.usage(store, "u1", ent, "analysis").used == 1


def test_the_plan_cap_counts_unarchived_plans(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspace.db")
    ws.plan_cap = lambda owner: 1
    first, _ = ws.create_plan("u1", "k1", title="One")
    with pytest.raises(PlanCapReached):
        ws.create_plan("u1", "k2", title="Two")
    ws.update_plan("u1", first["id"], status="archived")
    second, _ = ws.create_plan("u1", "k3", title="Two")
    with pytest.raises(PlanCapReached):          # bringing the archived one back would make two
        ws.update_plan("u1", first["id"], status="active")
    assert ws.plan("u1", first["id"])["status"] == "archived" and second["title"] == "Two"


def test_the_funnel_counts_each_step_once_per_subject_and_keeps_testers_apart(store):
    assert store.record("checkout_started", "u1", plan_id="solwise") is True
    assert store.record("checkout_started", "u1", plan_id="solwise") is False
    store.record("subscription_activated", "u1", plan_id="solwise")
    store.record("test_access_started", "u2", plan_id="solwise", tester=True)
    assert store.funnel_counts() == {"checkout_started": 1, "subscription_activated": 1}


# ============================================================== Stripe sync

def test_reconcile_stores_stripes_current_state_not_the_payload(store):
    gateway = FakeGateway(config())
    store.save_customer("u1", "cus_1")
    gateway.subscriptions["sub_1"] = stripe_sub("sub_1", "cus_1", price="price_solwise")
    event = {"id": "evt_1", "type": "customer.subscription.updated",
             "data": {"object": {"id": "sub_1", "status": "active", "items": {"data": [{"price": {"id": "price_solwise"}}]}}}}
    assert handle_event(store, gateway, event) == "handled"
    assert store.subscription("u1").plan_id == "solwise"
    assert handle_event(store, gateway, event) == "duplicate"
    assert [c for c in gateway.calls if c[0] == "get_subscription"] == [("get_subscription", "sub_1")]


def test_a_failed_renewal_payment_pauses_access(store):
    gateway = FakeGateway(config())
    store.save_customer("u1", "cus_1")
    gateway.subscriptions["sub_1"] = stripe_sub("sub_1", "cus_1")
    reconcile(store, gateway, "sub_1")
    assert entitlement.resolve(store, "u1").kind == "paid"
    gateway.subscriptions["sub_1"] = stripe_sub("sub_1", "cus_1", status="past_due", start=NOW - 5)
    handle_event(store, gateway, {"id": "evt_2", "type": "invoice.payment_failed",
                                  "data": {"object": {"parent": {"subscription_details": {"subscription": "sub_1"}}}}})
    ent = entitlement.resolve(store, "u1")
    assert ent.kind == "none" and ent.reason == "payment_recovery"


def test_cancellation_at_period_end_keeps_access_until_then(store):
    gateway = FakeGateway(config())
    store.save_customer("u1", "cus_1")
    gateway.subscriptions["sub_1"] = stripe_sub("sub_1", "cus_1", cancel=True, end=NOW + 86400)
    reconcile(store, gateway, "sub_1")
    ent = entitlement.resolve(store, "u1")
    assert ent.kind == "paid" and ent.cancel_at_period_end
    gateway.subscriptions["sub_1"] = stripe_sub("sub_1", "cus_1", status="canceled", end=NOW + 86400)
    reconcile(store, gateway, "sub_1")
    assert entitlement.resolve(store, "u1").kind == "none"


def test_a_checkout_for_another_accounts_customer_is_ignored(store):
    gateway = FakeGateway(config())
    store.save_customer("u1", "cus_1")
    store.save_customer("u2", "cus_2")
    gateway.subscriptions["sub_9"] = stripe_sub("sub_9", "cus_2")
    event = {"id": "evt_3", "type": "checkout.session.completed",
             "data": {"object": {"mode": "subscription", "client_reference_id": "u1", "customer": "cus_2", "subscription": "sub_9"}}}
    assert handle_event(store, gateway, event) == "ignored"
    assert store.subscription("u1") is None


def test_an_unknown_customer_is_never_given_access(store):
    gateway = FakeGateway(config())
    gateway.subscriptions["sub_x"] = stripe_sub("sub_x", "cus_stranger")
    assert reconcile(store, gateway, "sub_x") is None


def test_real_stripe_signatures_are_checked():
    gateway = StripeGateway(config(), client=object())
    body = json.dumps({"id": "evt_1", "object": "event", "type": "invoice.paid", "data": {"object": {}}}).encode()
    stamp = int(time.time())
    good = hmac.new(b"whsec_test", f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    assert gateway.parse_event(body, f"t={stamp},v1={good}")["id"] == "evt_1"
    for signature in ("", f"t={stamp},v1={'0' * 64}", f"t={stamp - 3600},v1={good}"):
        with pytest.raises(SignatureError):
            gateway.parse_event(body, signature)
    with pytest.raises(SignatureError):
        gateway.parse_event(body + b" ", f"t={stamp},v1={good}")   # the body must be untouched


# ============================================================== the web: paywall, checkout, codes

@pytest.fixture
def paid_env(tmp_path):
    holder: dict = {}

    def factory(cfg):
        holder["gateway"] = FakeGateway(cfg)
        return holder["gateway"]

    env = FinEnv(tmp_path, extra_env={"GAMBIT_PAYWALL": "1", **STRIPE_ENV})
    env.app.extensions["gambit"].billing._gateway_factory = factory
    env.gateway = lambda: env.app.extensions["gambit"].billing.gateway()
    env.billing = env.app.extensions["gambit"].billing
    return env


def make_paid(env, email, plan_price="price_solwise"):
    user = f"id-{email}"
    customer = env.billing.store.save_customer(user, "cus_" + user)
    env.gateway().subscriptions["sub_" + user] = stripe_sub("sub_" + user, customer, price=plan_price,
                                                            start=time.time() - 10, end=time.time() + 30 * 86400)
    reconcile(env.billing.store, env.gateway(), "sub_" + user)


def test_signed_in_without_a_plan_goes_to_plan_choice(paid_env):
    client = paid_env.signed_in("new@test.co")
    response = client.get("/workspace")
    assert response.status_code == 302 and "/pricing?reason=plan_required" in response.headers["Location"]
    page = text(client.get(response.headers["Location"]))
    for price in ("$49.99", "$34.99", "$419.88 billed yearly"):
        assert price in page
    for gone in ("$9.99", "$14.99", "$24.99", "$97", "$197", "Agency Pro"):
        assert gone not in page
    assert "One plan with everything Solwise does" in page and "Have an access code?" in page


def test_paid_routes_refuse_without_access_also_as_json(paid_env):
    client = paid_env.signed_in("new@test.co")
    csrf = paid_env.csrf(client)
    response = client.post("/financials/upload", data={"csrf": csrf})
    assert response.status_code == 302 and "/pricing" in response.headers["Location"]
    response = client.post("/work/chat/send", data={"csrf": csrf, "text": "hi"}, headers={"Accept": "application/json"})
    assert response.status_code == 402 and response.get_json()["error"] == "plan_required"


def test_signed_out_visitors_see_prices_without_the_quiz(paid_env):
    page = text(paid_env.app.test_client().get("/pricing?plan=solwise"))
    assert "$49.99" in page and "/signup?next=" in page and "Continue with" not in page


def test_checkout_maps_the_plan_on_the_server_and_a_double_click_reuses_it(paid_env):
    client = paid_env.signed_in("buyer@test.co")
    csrf = paid_env.csrf(client)
    first = client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise", "price": "price_evil", "amount": "1"})
    second = client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise"})
    assert first.status_code == 303 and first.headers["Location"] == second.headers["Location"]
    checkouts = [c for c in paid_env.gateway().calls if c[0] == "checkout"]
    assert len(checkouts) == 1 and checkouts[0][2] == "solwise"
    assert client.post("/billing/checkout", data={"csrf": csrf, "plan": "platinum"}).status_code == 400
    assert client.post("/billing/checkout", data={"plan": "solwise"}).status_code in (400, 403)   # no CSRF token


def test_yearly_checkout_uses_the_yearly_price_and_is_a_separate_click(paid_env):
    client = paid_env.signed_in("yearly@test.co")
    csrf = paid_env.csrf(client)
    assert client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise", "interval": "year"}).status_code == 303
    assert client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise", "interval": "month"}).status_code == 303
    intervals = [c[4] for c in paid_env.gateway().calls if c[0] == "checkout"]
    assert intervals == ["year", "month"]
    assert client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise", "interval": "week"}).status_code == 400
    assert config().price_for("solwise", "year") == "price_solwise_y" and config().plan_for_price("price_solwise_y") == "solwise"


def test_yearly_checkout_stays_closed_until_all_three_yearly_prices_exist():
    made, _ = config_from_env({**STRIPE_ENV, "STRIPE_PRICE_SOLWISE_YEARLY": ""}, "https://solwise.org")
    assert made is not None and not made.yearly_open and made.price_for("solwise", "year") is None


def test_a_yearly_plan_renews_its_allowance_every_month(store):
    year = 365 * 86400
    store.apply_subscription(Subscription("u1", "sub_y", "cus_1", "solwise", "active", NOW, NOW + year, NOW + year, False, 0.0),
                             grants_access=lambda s: False)
    first = entitlement.resolve(store, "u1", now=NOW + 5 * 86400)
    later = entitlement.resolve(store, "u1", now=NOW + 40 * 86400)
    assert first.interval == "year" and first.period != later.period and first.period_end == NOW + year
    assert 27 * 86400 < first.resets_at - NOW < 32 * 86400
    store.reserve("u1", first.period, "analysis", "a", 5)
    store.complete("u1", "analysis", "a")
    assert entitlement.usage(store, "u1", later, "analysis").used == 0   # a new month: a fresh 5


def test_a_stripe_failure_charges_nothing_and_can_be_retried(paid_env):
    client = paid_env.signed_in("buyer@test.co")
    csrf = paid_env.csrf(client)
    paid_env.gateway().fail_checkout = True
    response = client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise"})
    assert "checkout=unavailable" in response.headers["Location"]
    paid_env.gateway().fail_checkout = False
    assert client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise"}).status_code == 303


def test_a_success_url_alone_never_unlocks(paid_env):
    client = paid_env.signed_in("buyer@test.co")
    client.post("/billing/checkout", data={"csrf": paid_env.csrf(client), "plan": "solwise"})
    page = text(client.get("/billing/return?session_id=cs_test_1"))   # checkout not completed at Stripe
    assert "Confirming your subscription" in page
    assert client.get("/workspace").status_code == 302
    other = paid_env.signed_in("thief@test.co")
    assert other.get("/billing/return?session_id=cs_test_1").status_code == 404   # someone else's session
    assert other.get("/billing/return?session_id=cs_forged").status_code == 404


def test_purchase_then_access_then_no_second_subscription(paid_env):
    client = paid_env.signed_in("buyer@test.co")
    csrf = paid_env.csrf(client)
    client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise"})
    session = paid_env.gateway().sessions["cs_test_1"]
    customer = session["customer"]
    paid_env.gateway().subscriptions["sub_1"] = stripe_sub("sub_1", customer, start=time.time() - 5, end=time.time() + 30 * 86400)
    session.update(status="complete", subscription="sub_1")
    page = text(client.get("/billing/return?session_id=cs_test_1"))
    assert "all set on Solwise" in page
    assert client.get("/workspace").status_code == 200
    again = client.post("/billing/checkout", data={"csrf": csrf, "plan": "solwise"})
    assert again.status_code == 302 and again.headers["Location"].endswith("/billing")
    assert len([c for c in paid_env.gateway().calls if c[0] == "checkout"]) == 1
    billing = text(client.get("/billing"))
    assert "<strong>20</strong> of 20 left" in billing and "<strong>300</strong> of 300 left" in billing


def test_the_webhook_needs_a_valid_signature_and_ignores_replays(paid_env):
    client = paid_env.app.test_client()
    paid_env.billing.store.save_customer("id-a@test.co", "cus_a")
    paid_env.gateway().subscriptions["sub_a"] = stripe_sub("sub_a", "cus_a", start=time.time() - 5, end=time.time() + 86400)
    body = json.dumps({"id": "evt_9", "type": "customer.subscription.created", "data": {"object": {"id": "sub_a"}}})
    assert client.post("/billing/webhook", data=body, headers={"Stripe-Signature": "bad"}).status_code == 400
    assert paid_env.billing.store.subscription("id-a@test.co") is None
    assert client.post("/billing/webhook", data=body, headers={"Stripe-Signature": "good"}).get_json()["outcome"] == "handled"
    assert client.post("/billing/webhook", data=body, headers={"Stripe-Signature": "good"}).get_json()["outcome"] == "duplicate"


def test_a_webhook_that_fails_is_not_marked_done_so_stripe_retries(paid_env):
    client = paid_env.app.test_client()
    paid_env.billing.store.save_customer("id-a@test.co", "cus_a")
    body = json.dumps({"id": "evt_10", "type": "customer.subscription.updated", "data": {"object": {"id": "sub_missing"}}})
    assert client.post("/billing/webhook", data=body, headers={"Stripe-Signature": "good"}).status_code == 500
    assert paid_env.billing.store.event_seen("evt_10") is False


def test_an_access_code_unlocks_only_for_its_own_verified_tester(paid_env):
    code = new_code()
    paid_env.billing.store.create_code(code, plan_id="solwise", emails=["tester@test.co"])
    stranger = paid_env.signed_in("stranger@test.co")
    stranger.post("/billing/redeem", data={"csrf": paid_env.csrf(stranger), "code": code})
    assert stranger.get("/workspace").status_code == 302
    tester = paid_env.signed_in("tester@test.co")
    response = tester.post("/billing/redeem", data={"csrf": paid_env.csrf(tester), "code": code})
    assert response.headers["Location"].endswith("/start-here")
    assert tester.get("/workspace").status_code == 200
    assert "Test access" in text(tester.get("/billing"))
    assert paid_env.billing.store.subscription("id-tester@test.co") is None   # never a paying subscriber


def test_code_guessing_is_rate_limited(paid_env):
    client = paid_env.signed_in("guess@test.co")
    for _ in range(6):
        client.post("/billing/redeem", data={"csrf": paid_env.csrf(client), "code": "AAAA-BBBB-CCCC-DDDD-EEEE"})
    page = text(client.get("/pricing"))
    assert "Too many tries" in page


def test_after_access_ends_saved_work_stays_readable_but_new_work_is_locked(paid_env):
    client = paid_env.signed_in("former@test.co")
    paid_env.billing.store.add_grant("id-former@test.co", "solwise", source="admin", days=1)
    report = paid_env.upload(client)
    assert "/financials/reports/" in report.headers.get("Location", ""), text(report)[:300]
    paid_env.billing.store.clock = lambda: time.time() + 2 * 86400
    assert client.get("/workspace").status_code == 200
    assert "No active plan" in text(client.get("/workspace"))
    response = client.post("/financials/upload", data={"csrf": paid_env.csrf(client)})
    assert "/pricing" in response.headers["Location"]


def test_completed_analyses_are_counted_and_the_limit_is_enforced(paid_env):
    client = paid_env.signed_in("counter@test.co")
    paid_env.billing.store.add_grant("id-counter@test.co", "solwise", source="admin", days=5)
    assert "/financials/reports/" in paid_env.upload(client).headers.get("Location", "")
    ent = entitlement.resolve(paid_env.billing.store, "id-counter@test.co")
    assert entitlement.usage(paid_env.billing.store, "id-counter@test.co", ent, "analysis").used == 1
    paid_env.upload(client)   # the same file again: the saved report is shown, not a new analysis
    assert entitlement.usage(paid_env.billing.store, "id-counter@test.co", ent, "analysis").used == 1
    for n in range(plans.SOLWISE.analyses - 1):
        paid_env.billing.store.reserve("id-counter@test.co", ent.period, "analysis", f"x{n}", plans.SOLWISE.analyses)
        paid_env.billing.store.complete("id-counter@test.co", "analysis", f"x{n}")
    response = client.post("/financials/upload", data={"csrf": paid_env.csrf(client)})
    assert response.status_code == 302 and response.headers["Location"].endswith("/billing")
    assert "20 analyses on Solwise" in text(client.get("/billing"))


def test_ai_replies_count_once_per_answered_request(paid_env):
    app = paid_env.app
    billing = paid_env.billing
    billing.store.add_grant("u9", "solwise", source="admin", days=5)
    ledger = app.extensions["gambit"]  # the ledger is built lazily by the app
    from gambit.web.billing_routes import MeteredLedger
    metered = MeteredLedger(paid_env.tmp_path / "ai_meter.db", billing=billing)
    limits = Limits(10**9, 10**9, 10**6, 10**12, 10**12)

    def ask(purposes, fail_last=False):
        with app.test_request_context("/x", method="POST"):
            ids = [metered.reserve("u9", provider="groq", model="m", purpose=p, max_cost_micro=10, limits=limits, credits=0)
                   for p in purposes]
            for n, rid in enumerate(ids):
                if fail_last and n == len(ids) - 1:
                    metered.fail(rid, error_code="x")
                else:
                    metered.settle(rid, input_tokens=1, output_tokens=1, tokens_reported=True, cost_micro=1)
            billing.finish_request()

    ent = entitlement.resolve(billing.store, "u9")
    ask(["sol_question", "sol_step"])                    # one question, two model calls
    ask(["financial_chat"], fail_last=True)              # failed: not counted
    ask(["sales_column_suggestion"])                     # parsing help: not an assistant reply
    assert entitlement.usage(billing.store, "u9", ent, "reply").used == 1 and ledger is not None
    for n in range(plans.SOLWISE.ai_replies - 1):
        billing.store.reserve("u9", ent.period, "reply", f"pad{n}", plans.SOLWISE.ai_replies)
    with app.test_request_context("/x", method="POST"):
        with pytest.raises(BudgetExceeded) as raised:
            metered.reserve("u9", provider="groq", model="m", purpose="workspace_chat", max_cost_micro=10, limits=limits)
    assert raised.value.scope == "plan_replies"


def test_beta_accounts_get_one_thirty_day_growth_grant(paid_env, tmp_path):
    state = paid_env.app.extensions["gambit"]
    from gambit.auth.access import AccessStore
    state.access_store = AccessStore(tmp_path / "access.db")
    state.access_store.started_at()
    state.access_store.unlock("id-beta@test.co", "code")
    client = paid_env.signed_in("beta@test.co")
    assert client.get("/workspace").status_code == 200
    grant = paid_env.billing.store.active_grant("id-beta@test.co")
    started = paid_env.billing.store.fixed_time("paywall_started_at")
    assert grant.source == "beta" and grant.plan_id == "solwise" and abs(grant.ends_at - (started + 30 * 86400)) < 1
    assert paid_env.signed_in("brandnew@test.co").get("/workspace").status_code == 302


def test_the_old_shared_beta_code_page_leads_to_plan_choice(paid_env):
    client = paid_env.signed_in("new@test.co")
    response = client.get("/access")
    assert response.status_code == 302 and response.headers["Location"].endswith("/pricing")


def test_billing_pages_never_sit_behind_the_paywall(paid_env):
    client = paid_env.signed_in("new@test.co")
    assert client.get("/billing").status_code == 200
    assert client.get("/billing/status").get_json() == {"active": False, "kind": "none", "plan": None, "reason": "plan_required"}


def test_checkout_stays_closed_without_stripe_settings_and_paid_routes_stay_locked(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_PAYWALL": "1"})
    client = env.signed_in("new@test.co")
    page = text(client.get("/pricing"))
    assert "The plan is opening soon" in page and "Opening soon" in page
    response = client.post("/billing/checkout", data={"csrf": env.csrf(client), "plan": "solwise"})
    assert "checkout=unavailable" in response.headers["Location"]
    assert client.get("/workspace").status_code == 302
    assert env.app.test_client().post("/billing/webhook", data="{}").status_code == 503


def test_without_the_paywall_the_app_is_unchanged(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("free@test.co")
    assert client.get("/workspace").status_code == 200
    assert env.app.extensions["gambit"].billing is None
    assert "$49.99" in text(env.app.test_client().get("/pricing"))


# ============================================================== returning customers

def test_a_paying_customer_never_repeats_the_setup(paid_env):
    client = paid_env.signed_in("payer@test.co")
    make_paid(paid_env, "payer@test.co")
    response = client.get("/get-started")
    assert response.status_code == 302 and response.headers["Location"].endswith("/workspace")


def test_the_admin_command_prints_a_code_once_and_never_lists_it(tmp_path, capsys):
    db = str(tmp_path / "admin_billing.db")
    admin_main(["--db", db, "new-code", "--email", "t@example.com", "--note", "Sam"])
    code = re.search(r"Code \d+: (\S+)", capsys.readouterr().out).group(1)
    admin_main(["--db", db, "list-codes"])
    listing = capsys.readouterr().out
    assert code not in listing and "t@example.com" in listing and "open" in listing
    BillingStore(db).redeem(code, user_id="u1", email="t@example.com")


def test_a_paying_owner_gets_a_report_from_a_real_excel_sample(paid_env):
    """The customer path on a supported file: a monthly P&L workbook (synthetic) becomes a saved report, counted once."""
    from pathlib import Path
    workbook = (Path(__file__).parent.parent / "samples" / "bakery_pl_monthly_2025_synthetic.xlsx").read_bytes()
    client = paid_env.signed_in("excel@test.co")
    make_paid(paid_env, "excel@test.co", plan_price="price_solwise")
    response = paid_env.upload(client, data=workbook, name="bakery.xlsx", label="Sample Bakery")
    location = response.headers.get("Location", "")
    assert "/financials/reports/" in location, text(response)[:400]
    assert client.get(location).status_code == 200
    ent = entitlement.resolve(paid_env.billing.store, "id-excel@test.co")
    assert ent.plan is plans.SOLWISE and entitlement.usage(paid_env.billing.store, "id-excel@test.co", ent, "analysis").used == 1

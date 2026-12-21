"""Agency tiers (plan 2026-11-27, Task 2; one plan since 2026-12-21): buying it with a 3 day trial, once per account. Fake Stripe only."""

from __future__ import annotations

import json
import time

import pytest
from test_agency_web import AgencyEnv
from test_billing import STRIPE_ENV, FakeGateway, stripe_sub

from gambit.billing import agency_tiers
from gambit.billing.store import BillingStore
from gambit.billing.sync import reconcile

# 2026-12-21: the one plan (same Price as the owner plan), plus retired plans' Prices, still recognised for live subscriptions
TIER_ENV = {"STRIPE_PRICE_SOLWISE_MONTHLY": "price_solwise", "STRIPE_PRICE_GROWTH_MONTHLY": "price_growth",
            "STRIPE_PRICE_LEADS_MONTHLY": "price_leads", "STRIPE_PRICE_AGENCY_MONTHLY": "price_agency",
            "STRIPE_PRICE_AGENCY_PRO_MONTHLY": "price_agency_pro"}


class TierGateway(FakeGateway):
    def create_tier_checkout(self, *, user_id, customer_id, tier, nonce, trial_days, interval="month"):
        price = self.config.price_for(tier.id, "year") if interval == "year" else self.config.tier_prices[tier.id]
        params = {"mode": "subscription", "customer": customer_id, "client_reference_id": user_id,
                  "line_items": [{"price": price, "quantity": 1}], "interval": interval,
                  "payment_method_collection": "always",
                  "metadata": {"solwise_user_id": user_id, "plan_id": tier.id},
                  "subscription_data": {"metadata": {"solwise_user_id": user_id, "plan_id": tier.id},
                                        **({"trial_period_days": trial_days} if trial_days else {})}}
        self.calls.append(("tier_checkout", user_id, tier.id, params))
        sid = f"cs_test_{len(self.sessions) + 1}"
        self.sessions[sid] = {"id": sid, "client_reference_id": user_id, "customer": customer_id, "status": "open",
                              "subscription": None, "mode": "subscription"}
        return {"id": sid, "url": f"https://checkout.stripe.test/{sid}", "expires_at": time.time() + 3600}


def tier_env(tmp_path, extra=None):
    from cryptography.fernet import Fernet
    holder: dict = {}

    def factory(cfg):
        holder.setdefault("gateway", TierGateway(cfg))
        return holder["gateway"]

    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_PAYWALL": "1", "GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode(),
                                         **STRIPE_ENV, **TIER_ENV, **(extra or {})})
    env.billing = env.app.extensions["gambit"].billing
    env.billing._gateway_factory = factory
    env.gateway = lambda: env.billing.gateway()
    return env


def user_id(env, email):
    row = env.svc.store.connect().execute("SELECT user_id FROM members WHERE email = ?", (email,)).fetchone()
    return row[0]


def owner_of_new_agency(env, email="owner@bright.example"):
    agency = env.svc.create_agency("Bright", email)
    client = env.signed_in(email)
    client.get("/agency")
    return client, agency, user_id(env, email)


def buy(env, client, tier_id="solwise", interval="month"):
    return client.post(f"/agency/plans/{tier_id}/checkout", data={"csrf": env.csrf(client), "interval": interval})


def tier_calls(env):
    return [c for c in env.gateway().calls if c[0] == "tier_checkout"]


@pytest.fixture
def env(tmp_path):
    return tier_env(tmp_path)


def test_first_checkout_has_a_3_day_trial_and_asks_for_a_card(env):
    client, _agency, uid = owner_of_new_agency(env)
    response = buy(env, client)
    assert response.status_code == 303 and response.headers["Location"].startswith("https://checkout.stripe.test/")
    [(_, who, tier_id, params)] = tier_calls(env)
    assert who == uid and tier_id == "solwise"
    assert params["subscription_data"]["trial_period_days"] == 3   # 2026-12-09 (owner): 3 day trial
    assert params["payment_method_collection"] == "always"
    assert params["metadata"]["plan_id"] == "solwise"
    assert params["line_items"][0]["price"] == "price_solwise"


def test_yearly_checkout_uses_the_yearly_price_with_the_trial(env):
    client, _agency, _uid = owner_of_new_agency(env)
    response = buy(env, client, interval="year")
    assert response.status_code == 303
    [(_, _who, _tier, params)] = tier_calls(env)
    assert params["interval"] == "year" and params["line_items"][0]["price"] == "price_solwise_y"
    assert params["subscription_data"]["trial_period_days"] == 3


def test_a_price_that_differs_from_the_plan_is_never_charged(env):
    client, _agency, _uid = owner_of_new_agency(env)
    env.gateway().price_good = False
    response = buy(env, client)
    assert response.status_code == 302 and "/agency/tiers" in response.headers["Location"] and tier_calls(env) == []


def test_a_double_click_reuses_the_open_checkout(env):
    client, _agency, _uid = owner_of_new_agency(env)
    first, second = buy(env, client), buy(env, client)
    assert first.headers["Location"] == second.headers["Location"] and len(tier_calls(env)) == 1


def test_second_checkout_has_no_trial(env):
    client, _agency, uid = owner_of_new_agency(env)
    env.billing.store.mark_trial_used(uid)
    buy(env, client, "leads")
    [(_, _who, _tier, params)] = tier_calls(env)
    assert "trial_period_days" not in params["subscription_data"]


def test_cancel_and_restart_gives_no_second_trial(env):
    client, _agency, uid = owner_of_new_agency(env)
    buy(env, client)
    customer = env.billing.store.customer_id(uid)
    env.gateway().subscriptions["sub_t"] = stripe_sub("sub_t", customer, status="trialing", price="price_solwise",
                                                      start=time.time() - 5, end=time.time() + 14 * 86400)
    reconcile(env.billing.store, env.gateway(), "sub_t")
    assert env.billing.store.trial_used(uid)
    env.gateway().subscriptions["sub_t"]["status"] = "canceled"
    reconcile(env.billing.store, env.gateway(), "sub_t")
    env.billing.store.drop_checkout(uid)
    buy(env, client)
    assert "trial_period_days" not in tier_calls(env)[-1][3]["subscription_data"]


def test_an_abandoned_checkout_keeps_the_trial(env):
    client, _agency, uid = owner_of_new_agency(env)
    buy(env, client)
    assert not env.billing.store.trial_used(uid)


@pytest.mark.parametrize("role", ["admin", "staff", "client"])
def test_only_the_agency_owner_can_buy(env, role):
    agency = env.svc.create_agency("Bright", "owner@bright.example")
    env.svc.add_member(agency, f"{role}@bright.example", role)
    client = env.signed_in(f"{role}@bright.example")
    client.get("/agency")
    response = buy(env, client)
    assert response.status_code in (302, 404)
    if response.status_code == 302:
        assert "checkout.stripe" not in response.headers["Location"]
    assert tier_calls(env) == []


def test_a_signed_out_visitor_cannot_buy(env):
    client = env.app.test_client()
    client.get("/login")
    response = client.post("/agency/plans/agency/checkout", data={"csrf": env.csrf(client)})
    assert response.status_code in (302, 404) and tier_calls(env) == []


def test_unknown_tier_is_not_found(env):
    client, _agency, _uid = owner_of_new_agency(env)
    assert buy(env, client, "platinum").status_code == 404
    assert buy(env, client, "growth").status_code == 404


def test_unbuyable_tier_is_refused(tmp_path):
    env = tier_env(tmp_path, {"STRIPE_PRICE_SOLWISE_MONTHLY": ""})
    client, _agency, _uid = owner_of_new_agency(env)
    response = buy(env, client)
    assert response.status_code == 302 and "/agency/tiers" in response.headers["Location"]
    assert not env.billing.sales_open and tier_calls(env) == []   # no plan Price: checkout is closed
    page = client.get("/agency/tiers").get_data(as_text=True)
    assert "opens soon" in page


def test_no_second_subscription_while_one_grants_access(env):
    client, _agency, uid = owner_of_new_agency(env)
    customer = env.billing.store.save_customer(uid, "cus_x")
    env.gateway().subscriptions["sub_g"] = stripe_sub("sub_g", customer, price="price_growth",
                                                      start=time.time() - 5, end=time.time() + 30 * 86400)
    reconcile(env.billing.store, env.gateway(), "sub_g")
    response = buy(env, client)
    assert response.status_code == 302 and response.headers["Location"].endswith("/billing")
    assert tier_calls(env) == []


def test_an_owner_plan_checkout_cannot_replace_an_agency_subscription(env):
    client, _agency, uid = owner_of_new_agency(env)
    customer = env.billing.store.save_customer(uid, "cus_y")
    env.gateway().subscriptions["sub_a"] = stripe_sub("sub_a", customer, status="trialing", price="price_agency",
                                                      start=time.time() - 5, end=time.time() + 14 * 86400)
    reconcile(env.billing.store, env.gateway(), "sub_a")
    response = client.post("/billing/checkout", data={"csrf": env.csrf(client), "plan": "growth"})
    assert response.status_code == 302 and response.headers["Location"].endswith("/billing")
    assert [c for c in env.gateway().calls if c[0] == "checkout"] == []


def test_webhook_trialing_agency_sub_is_recorded(env):
    client, _agency, uid = owner_of_new_agency(env)
    env.billing.store.save_customer(uid, "cus_w")
    env.gateway().subscriptions["sub_w"] = stripe_sub("sub_w", "cus_w", status="trialing", price="price_agency_pro",
                                                      start=time.time() - 5, end=time.time() + 14 * 86400)
    body = json.dumps({"id": "evt_t1", "type": "customer.subscription.created", "data": {"object": {"id": "sub_w"}}})
    hook = env.app.test_client().post("/billing/webhook", data=body, headers={"Stripe-Signature": "good"})
    assert hook.get_json()["outcome"] == "handled"
    sub = env.billing.store.subscription(uid)
    assert sub.status == "trialing" and sub.plan_id == "agency_pro"
    assert env.billing.store.trial_used(uid)


def test_an_old_agency_subscription_is_the_one_plan_and_opens_the_reports_too(tmp_path):
    from gambit.billing import entitlement
    store = BillingStore(tmp_path / "billing.db")
    from gambit.billing.store import Subscription
    now = time.time()
    store.apply_subscription(Subscription("u1", "sub_1", "cus_1", "agency", "active", now - 5, now + 86400, now + 86400,
                                          False, 0.0), grants_access=lambda s: True)
    ent = entitlement.resolve(store, "u1")
    from gambit.billing import plans
    assert ent.active and ent.plan is plans.SOLWISE   # 2026-12-21: one plan opens everything
    assert entitlement.subscription_grants_access(store.subscription("u1"), now)
    assert agency_tiers.get(store.subscription("u1").plan_id).name == "Solwise"


def test_without_the_plan_price_the_webhook_still_syncs_an_old_subscription(tmp_path):
    """Review of the one plan change (2026-12-21): deploying before STRIPE_PRICE_SOLWISE_MONTHLY is set must not stop
    Stripe events reaching billing.db for customers on the retired Prices."""
    env = tier_env(tmp_path, {"STRIPE_PRICE_SOLWISE_MONTHLY": ""})
    assert not env.billing.sales_open
    client, _agency, uid = owner_of_new_agency(env)
    env.billing.store.save_customer(uid, "cus_old")
    env.gateway().subscriptions["sub_old"] = stripe_sub("sub_old", "cus_old", status="canceled", price="price_agency_pro",
                                                        start=time.time() - 5, end=time.time() + 30 * 86400)
    body = json.dumps({"id": "evt_old", "type": "customer.subscription.deleted", "data": {"object": {"id": "sub_old"}}})
    hook = env.app.test_client().post("/billing/webhook", data=body, headers={"Stripe-Signature": "good"})
    assert hook.status_code == 200 and hook.get_json()["outcome"] == "handled"
    sub = env.billing.store.subscription(uid)
    assert sub.plan_id == "agency_pro" and sub.status == "canceled"
    assert "Start 3 day free trial" not in client.get("/agency/tiers").get_data(as_text=True)

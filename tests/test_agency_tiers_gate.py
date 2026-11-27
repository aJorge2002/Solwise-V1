"""Agency tiers (plan 2026-11-27, Task 3): which tier an agency has, and the gate on agency pages.

Review focus: the owner is never locked out (grant works without Stripe), a tier never carries from one agency to
another, client logins keep their phone app, saved work stays readable."""

from __future__ import annotations

import time

import pytest
from test_agency_tiers_checkout import owner_of_new_agency, tier_env, user_id
from test_billing import stripe_sub

from gambit.billing.admin import main as admin_main
from gambit.billing.sync import reconcile
from gambit.crm.access import Actor


def give(env, uid, tier_id, status="active", sub_id=None):
    sub_id = sub_id or f"sub_{uid}"
    customer = env.billing.store.customer_id(uid) or env.billing.store.save_customer(uid, f"cus_{uid}")
    price = {"leads": "price_leads", "agency": "price_agency", "agency_pro": "price_agency_pro"}[tier_id]
    env.gateway().subscriptions[sub_id] = stripe_sub(sub_id, customer, status=status, price=price,
                                                     start=time.time() - 5, end=time.time() + 30 * 86400)
    reconcile(env.billing.store, env.gateway(), sub_id)


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


@pytest.fixture
def env(tmp_path):
    return tier_env(tmp_path)


def test_no_plan_shows_choose_a_plan_but_keeps_reading(env):
    client, agency, uid = owner_of_new_agency(env)
    env.svc.create_client(Actor.user(uid), agency, name="Valley Plumbing")
    assert client.get("/agency").status_code == 200
    first = env.svc.visible_clients(Actor.user(uid), agency)[0]["id"]
    assert client.get(f"/agency/c/{first}/contacts").status_code == 200
    response = post(env, client, "/agency/clients/new", name="Second Co")
    assert response.status_code == 302 and "/agency/tiers" in response.headers["Location"]
    with client.session_transaction() as sess:
        assert "Choose a plan for your agency" in sess.get("agency_notice", "")
    names = [c["name"] for c in env.svc.visible_clients(Actor.user(uid), agency)]
    assert names == ["Valley Plumbing"]


def test_leads_tier_locks_agents_and_names_agency(env):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "leads")
    page = client.get("/agency/money")
    body = page.get_data(as_text=True)
    assert page.status_code == 403
    assert "Agency opens payments." in body and "/agency/tiers" in body


def test_leads_tier_refuses_a_locked_post_and_says_which_plan(env):
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "leads")
    response = post(env, client, "/agency/brand", op="save")
    assert response.status_code == 302 and "/agency/tiers" in response.headers["Location"]
    with client.session_transaction() as sess:
        assert "Agency Pro opens your brand." in sess.get("agency_notice", "")


def test_agency_pro_opens_everything(env):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "agency_pro")
    for url in ("/agency/templates", "/agency/brand", "/agency/activity", "/agency/approvals", "/agency/money"):
        assert client.get(url).status_code == 200, url


def test_owner_grant_opens_everything_without_stripe(tmp_path, capsys):
    env = tier_env(tmp_path, {"STRIPE_SECRET_KEY": "", "STRIPE_PRICE_AGENCY_PRO_MONTHLY": ""})
    assert env.billing.config is None   # Stripe is not set up at all
    client, _agency, uid = owner_of_new_agency(env)
    admin_main(["--db", str(env.billing.store.path), "grant", "--user-id", uid, "--plan", "agency_pro", "--forever"])
    assert "agency_pro" in capsys.readouterr().out
    for url in ("/agency/templates", "/agency/brand", "/agency/activity", "/agency/money"):
        assert client.get(url).status_code == 200, url
    assert post(env, client, "/agency/clients/new", name="Second Co").status_code == 302
    with client.session_transaction() as sess:
        assert "Choose a plan" not in sess.get("agency_notice", "")


def test_staff_tier_from_another_agency_does_not_carry_over(env):
    paid = env.svc.create_agency("Paid Co", "boss@paid.example")
    boss = env.signed_in("boss@paid.example")
    boss.get("/agency")
    give(env, user_id(env, "boss@paid.example"), "agency_pro")
    env.svc.add_member(paid, "pat@two.example", "staff")
    mine = env.svc.create_agency("Pat's Own", "pat@two.example")
    pat = env.signed_in("pat@two.example")
    pat.get("/agency")
    post(env, pat, "/agency/switch", agency_id=str(mine))
    assert pat.get("/agency/activity").status_code == 200   # no plan at all: reading stays open
    response = post(env, pat, "/agency/clients/new", name="Free Ride")
    assert response.status_code == 302 and "/agency/tiers" in response.headers["Location"]


def test_one_subscription_covers_one_agency(env):
    client, first, uid = owner_of_new_agency(env)
    give(env, uid, "agency_pro")
    second = env.svc.create_agency("Second", "owner@bright.example")
    client.get("/agency")
    post(env, client, "/agency/switch", agency_id=str(second))
    response = post(env, client, "/agency/clients/new", name="Another")
    assert response.status_code == 302 and "/agency/tiers" in response.headers["Location"]
    post(env, client, "/agency/switch", agency_id=str(first))
    assert client.get("/agency/brand").status_code == 200


def test_client_login_phone_app_works_when_lapsed(env):
    agency = env.svc.create_agency("Bright", "owner@bright.example")
    owner = env.signed_in("owner@bright.example")
    owner.get("/agency")
    actor = Actor.user(user_id(env, "owner@bright.example"))
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    env.svc.add_member(agency, "biz@valley.example", "client")
    biz = env.signed_in("biz@valley.example")
    response = biz.get("/app")
    assert response.status_code in (200, 302)
    if response.status_code == 302:
        assert "/agency/tiers" not in response.headers["Location"] and "/pricing" not in response.headers["Location"]
    assert c


def test_trialing_counts_as_active(env):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "agency", status="trialing")
    assert client.get("/agency/money").status_code == 200


def test_past_due_keeps_access_until_stripe_cancels(env):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "agency")
    sub_id = f"sub_{uid}"
    env.gateway().subscriptions[sub_id]["status"] = "past_due"
    env.gateway().subscriptions[sub_id]["items"]["data"][0]["current_period_start"] = time.time() + 3600
    reconcile(env.billing.store, env.gateway(), sub_id)
    assert client.get("/agency/money").status_code == 200
    env.gateway().subscriptions[sub_id]["status"] = "canceled"
    reconcile(env.billing.store, env.gateway(), sub_id)
    assert post(env, client, "/agency/clients/new", name="Late").headers["Location"].endswith("/agency/tiers")


def test_plan_page_and_start_stay_open_without_a_plan(env):
    client, _agency, _uid = owner_of_new_agency(env)
    page = client.get("/agency/tiers")
    assert page.status_code == 200 and "Start 14 day free trial" in page.get_data(as_text=True)


def test_without_the_paywall_nothing_is_gated(tmp_path):
    from test_agency_web import AgencyEnv
    env = AgencyEnv(tmp_path)
    env.svc.create_agency("Bright", "owner@bright.example")
    client = env.signed_in("owner@bright.example")
    client.get("/agency")
    assert client.get("/agency/activity").status_code == 200
    assert client.get("/agency/templates").status_code == 200

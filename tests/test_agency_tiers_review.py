"""Agency tiers review fixes (2026-11-27): one failing test per Critical and Important finding.

C1 lead searches keep the beta AI caps for tier payers; I1 a second grant hides the first; I2 paying on a second owned
agency; I3 restoring archived clients beats the limit; I4 a lapsed agency cannot stop or honor an opt out; I5 Agency
features open on Leads through pages mapped to "clients"; I6 Change plan ends on a page that says no plan."""

from __future__ import annotations

import time

import pytest
from test_agency_tiers_checkout import buy, owner_of_new_agency, tier_calls, tier_env, user_id
from test_agency_tiers_gate import give, post

from gambit.billing import entitlement
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid
from gambit.insights.ledger import BudgetExceeded, Limits
from gambit.outreach import runs


@pytest.fixture
def env(tmp_path):
    return tier_env(tmp_path)


def test_c1_a_tier_payer_is_not_held_to_the_beta_ai_caps_on_lead_searches(env, tmp_path):
    from gambit.web.billing_routes import MeteredLedger
    _client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "agency")
    ledger = MeteredLedger(tmp_path / "metered.db", billing=env.billing)   # outside a request, as a run's thread is
    small = Limits(user_daily_micro=50_000_000, user_total_micro=1_000_000, user_credits=1, app_daily_micro=50_000_000,
                   app_monthly_micro=500_000_000)

    def ask(owner):
        return ledger.reserve(owner, provider="anthropic", model="m", purpose=runs.PURPOSE_BRIEF,
                              max_cost_micro=2_000_000, limits=small)
    assert ask(uid)
    with pytest.raises(BudgetExceeded):   # someone with no plan keeps the beta cap
        ask("nobody")


def test_i1_an_owner_plan_grant_and_a_tier_grant_both_count(env):
    from gambit.web.agency_tier_pages import account_tier
    _client, _agency, uid = owner_of_new_agency(env)
    env.billing.store.add_grant(uid, "growth", source="admin", days=30)
    env.billing.store.add_grant(uid, "agency_pro", source="admin", ends_at=4102444800)
    assert entitlement.resolve(env.billing.store, uid).active
    assert account_tier(env.billing.store, uid).id == "solwise"   # 2026-12-21: an old Agency Pro grant is the one plan


def test_i1_a_later_owner_plan_grant_does_not_hide_the_tier(env):
    from gambit.web.agency_tier_pages import account_tier
    _client, _agency, uid = owner_of_new_agency(env)
    env.billing.store.add_grant(uid, "agency", source="admin", days=10)
    env.billing.store.add_grant(uid, "growth", source="admin", days=60)
    assert account_tier(env.billing.store, uid).id == "solwise"
    env.billing.store.add_grant("solo", "growth", source="admin", days=60)
    assert account_tier(env.billing.store, "solo") is None   # an old owner report plan never opens the agency part


def test_i2_checkout_from_a_second_owned_agency_is_refused_and_names_the_first(env):
    client, first, uid = owner_of_new_agency(env)
    second = env.svc.create_agency("Second Shop", "owner@bright.example")
    client.get("/agency")
    post(env, client, "/agency/switch", agency_id=str(second))
    response = buy(env, client, "agency")
    assert response.status_code == 302 and "/agency/tiers" in response.headers["Location"]
    with client.session_transaction() as sess:
        assert "Bright" in sess.get("agency_notice", "")
    assert tier_calls(env) == []


def test_i2_plan_page_shows_the_agencys_tier_from_the_owner_grant(env):
    client, _agency, uid = owner_of_new_agency(env)
    env.billing.store.add_grant(uid, "agency_pro", source="admin", ends_at=4102444800)
    body = client.get("/agency/tiers").get_data(as_text=True)
    assert "no plan yet" not in body and "<strong>Solwise</strong>" in body


def test_i3_restoring_an_archived_client_respects_the_limit(env):
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "solwise")
    actor = Actor.user(uid)
    a = env.svc.create_client(actor, agency, name="Alpha")
    env.svc.archive_client(actor, agency, a)
    for name in ("Beta", "Gamma", "Delta"):
        post(env, client, "/agency/clients/new", name=name)
    assert len(env.svc.visible_clients(actor, agency)) == 3
    with client.session_transaction() as sess:
        sess.pop("agency_notice", None)
    response = post(env, client, f"/agency/c/{a}/archive", archived="0", restore="1")
    with client.session_transaction() as sess:
        notice = sess.get("agency_notice", "")
    assert "room for 3 clients" in notice, (response.status_code, notice)
    assert len(env.svc.visible_clients(actor, agency)) == 3


def test_i4_a_lapsed_agency_can_still_stop_and_record_an_opt_out(env):
    client, agency, uid = owner_of_new_agency(env)
    actor = Actor.user(uid)
    cid = env.svc.create_client(actor, agency, name="Valley Plumbing")
    contact = env.svc.create_contact(actor, agency, cid, first_name="Ann", email="ann@example.com")
    response = post(env, client, f"/agency/c/{cid}/contacts/{contact}/consent", channel="email", status="opted_out")
    assert "/agency/tiers" not in response.headers.get("Location", "")
    response = post(env, client, f"/agency/c/{cid}/archive", archived="1")
    assert "/agency/tiers" not in response.headers.get("Location", "")


def test_i5_an_old_leads_subscription_can_turn_on_the_ai_receptionist(env):
    """2026-12-21 (owner): one plan opens everything, so the old Leads lock is gone."""
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "leads")
    cid = env.svc.create_client(Actor.user(uid), agency, name="Valley Plumbing")
    response = post(env, client, f"/agency/c/{cid}/messaging", op="routing", number_id="1", mode="retell")
    assert "/agency/tiers" not in response.headers.get("Location", "")


def test_i5_without_a_plan_the_ai_receptionist_still_waits_for_one(env):
    client, agency, uid = owner_of_new_agency(env)
    cid = env.svc.create_client(Actor.user(uid), agency, name="Valley Plumbing")
    response = post(env, client, f"/agency/c/{cid}/messaging", op="routing", number_id="1", mode="retell")
    assert response.status_code == 302 and "/agency/tiers" in response.headers["Location"]


def test_i5_the_plan_opens_payments_for_won(env):
    _client, agency, uid = owner_of_new_agency(env)
    with env.app.test_request_context():
        assert env.app.extensions["agency_feature_open"](agency, "money") is False   # no plan yet
    give(env, uid, "leads")
    with env.app.test_request_context():
        opened = env.app.extensions["agency_feature_open"]
        assert opened(agency, "money") is True and opened(agency, "leads") is True


def test_i6_a_subscriber_changes_plan_through_billing_management(env):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "agency", status="trialing")
    body = client.get("/agency/tiers").get_data(as_text=True)
    assert "Manage or cancel plan" in body and "/billing/portal" in body
    assert "During the free trial you won't be charged" in body
    response = buy(env, client, "agency_pro")
    assert response.status_code == 302 and response.headers["Location"].endswith("/agency/tiers")
    with client.session_transaction() as sess:
        assert "Manage or cancel plan" in sess.get("agency_notice", "")


def test_the_sample_client_takes_no_place_in_the_plan(env):
    from gambit.crm import onboarding
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "solwise")
    onboarding.add_sample(env.svc, agency)
    assert env.svc.active_client_count(agency) == 0
    post(env, client, "/agency/clients/new", name="Real One")
    assert [c["name"] for c in env.svc.visible_clients(Actor.user(uid), agency) if "Sample" not in c["name"]] == ["Real One"]


def test_a_lapsed_agency_can_still_remove_the_sample_and_hide_get_started(env):
    from gambit.crm import onboarding
    client, agency, _uid = owner_of_new_agency(env)
    onboarding.add_sample(env.svc, agency)
    assert "/agency/tiers" not in post(env, client, "/agency/sample/remove").headers.get("Location", "")
    assert onboarding.sample_id(env.svc, agency) is None
    assert "/agency/tiers" not in post(env, client, "/agency/get-started/dismiss").headers.get("Location", "")

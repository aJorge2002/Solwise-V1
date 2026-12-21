"""Agency tiers (plan 2026-11-27, Task 5): locked menu items, the pricing cards, the home note and the plan page."""

from __future__ import annotations

import re

import pytest
from test_agency_tiers_checkout import owner_of_new_agency, tier_env
from test_agency_tiers_gate import give

DASHES = re.compile("[‐-―−]| - ")


def visible(html):
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", html)


@pytest.fixture
def env(tmp_path):
    return tier_env(tmp_path)


@pytest.mark.parametrize("tier_id", ["solwise", "leads"])
def test_open_menu_items_keep_their_links(env, tier_id):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, tier_id)
    page = client.get("/agency/more").get_data(as_text=True)
    assert "plan)" not in page and 'href="/agency/templates"' in page and 'href="/agency/brand"' in page


def test_pricing_page_shows_one_plan_monthly_and_yearly(env):
    page = env.app.test_client().get("/pricing").get_data(as_text=True)
    assert "One plan with everything Solwise does" in page
    assert page.count('class="ob-plan ') == 1 and "$49.99" in page and "$419.88 billed yearly" in page
    assert page.count("Start 3 day free trial") == 2   # monthly and yearly buttons, one shown at a time
    for gone in ("Agency Pro", "$97", "$197", "$9.99", "$24.99", 'id="owner-plans"'):
        assert gone not in page


def test_pricing_page_says_opening_soon_without_the_plan_price(tmp_path):
    env = tier_env(tmp_path, {"STRIPE_PRICE_SOLWISE_MONTHLY": ""})
    page = env.app.test_client().get("/pricing").get_data(as_text=True)
    assert "Start 3 day free trial" not in page and "Opening soon" in page


def test_home_note_no_longer_says_open_soon_when_buyable(env):
    page = env.app.test_client().get("/").get_data(as_text=True)
    assert "It opens soon" not in page and "One plan, $49.99 a month. It starts with a 3 day free trial." in page
    assert "$9.99" not in page and "from $49 a month" not in page


@pytest.mark.parametrize("tier_id", ["solwise", "agency"])
def test_plan_page_shows_trial_end_and_limits(env, tier_id):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, tier_id, status="trialing")
    page = client.get("/agency/tiers").get_data(as_text=True)
    assert "free trial until" in page and "Room for 3 clients" in page and "Your plan" in page
    assert "Solwise" in page and "Agency Pro" not in page
    assert "Manage or cancel plan" in page and "/billing/portal" in page   # review I6


def test_plan_page_offers_monthly_and_yearly_to_the_owner(env):
    client, _agency, _uid = owner_of_new_agency(env)
    page = client.get("/agency/tiers").get_data(as_text=True)
    assert "$49.99 a month" in page and "$419.88 a year" in page
    assert page.count('name="interval"') == 2


def test_a_member_outside_any_agency_is_sent_to_start_one(env):
    client = env.signed_in("nobody@solo.example")
    response = client.get("/agency/tiers")
    assert response.status_code == 302 and response.headers["Location"].endswith("/agency")


@pytest.mark.parametrize("url", ["/agency/tiers", "/agency/money"])
def test_no_dashes_on_new_pages(env, url):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "solwise")
    text = visible(client.get(url).get_data(as_text=True))
    assert not DASHES.search(text), DASHES.search(text)

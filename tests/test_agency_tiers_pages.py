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


def test_locked_menu_items_name_their_tier(env):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "leads")
    page = client.get("/agency/more").get_data(as_text=True)
    assert 'href="/agency/templates"' not in page and 'href="/agency/brand"' not in page
    assert "(Agency Pro plan)" in page
    assert 'href="/agency/tiers"' in page


def test_open_menu_items_keep_their_links(env):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "agency_pro")
    page = client.get("/agency/more").get_data(as_text=True)
    assert "plan)" not in page


def test_pricing_page_cards_are_buyable_when_prices_are_set(env):
    page = env.app.test_client().get("/pricing").get_data(as_text=True)
    assert page.count("Start 3 day free trial") == 3


def test_pricing_page_leads_with_agency_plans_and_separates_owner_plans(env):
    page = env.app.test_client().get("/pricing").get_data(as_text=True)
    assert "Plans for agencies that find, win and run local clients" in page
    assert "Plans for your own business numbers" in page
    assert page.index('id="agency-plans"') < page.index('id="owner-plans"')


def test_pricing_page_says_opening_soon_without_tier_prices(tmp_path):
    env = tier_env(tmp_path, {"STRIPE_PRICE_LEADS_MONTHLY": "", "STRIPE_PRICE_AGENCY_MONTHLY": "",
                              "STRIPE_PRICE_AGENCY_PRO_MONTHLY": ""})
    page = env.app.test_client().get("/pricing").get_data(as_text=True)
    assert "Start 3 day free trial" not in page and "Opening soon" in page


def test_home_note_no_longer_says_open_soon_when_buyable(env):
    page = env.app.test_client().get("/").get_data(as_text=True)
    assert "Agency plans open soon" not in page and "Agency plans start with a 3 day free trial." in page


def test_plan_page_shows_trial_end_and_limits(env):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "agency", status="trialing")
    page = client.get("/agency/tiers").get_data(as_text=True)
    assert "free trial until" in page and "Room for 3 clients" in page and "Your plan" in page
    assert "Manage or cancel plan" in page and "/billing/portal" in page   # review I6


def test_a_member_outside_any_agency_is_sent_to_start_one(env):
    client = env.signed_in("nobody@solo.example")
    response = client.get("/agency/tiers")
    assert response.status_code == 302 and response.headers["Location"].endswith("/agency")


@pytest.mark.parametrize("url", ["/agency/tiers", "/agency/money"])
def test_no_dashes_on_new_pages(env, url):
    client, _agency, uid = owner_of_new_agency(env)
    give(env, uid, "leads")
    text = visible(client.get(url).get_data(as_text=True))
    assert not DASHES.search(text), DASHES.search(text)

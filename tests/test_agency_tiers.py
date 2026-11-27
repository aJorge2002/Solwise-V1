"""Agency tiers (plan 2026-11-27, Task 1): the tier data and the endpoint to feature map."""

from __future__ import annotations

from gambit.billing import agency_tiers as at
from gambit.billing import plans


def test_three_tiers_prices_and_limits():
    assert [t.id for t in at.TIERS] == ["leads", "agency", "agency_pro"]
    assert [t.price_cents for t in at.TIERS] == [4900, 9700, 19700]
    assert [t.clients for t in at.TIERS] == [1, 3, 10]
    assert [t.leads_per_month for t in at.TIERS] == [100, 300, 1000]
    assert [t.price_env for t in at.TIERS] == ["STRIPE_PRICE_LEADS_MONTHLY", "STRIPE_PRICE_AGENCY_MONTHLY",
                                               "STRIPE_PRICE_AGENCY_PRO_MONTHLY"]


def test_each_tier_opens_the_ones_below():
    leads, agency, pro = at.TIERS
    assert leads.features < agency.features < pro.features
    assert {"leads", "won"} <= leads.features
    assert {"ai_answering", "agents", "booking", "forms", "chat", "money", "results", "phone_app"} <= agency.features
    assert not {"agents", "money"} & leads.features
    assert {"brand", "domain", "rebilling", "templates", "team", "approvals", "activity"} <= pro.features
    assert not {"brand", "rebilling", "templates"} & agency.features
    for tier in at.TIERS:
        assert tier.features <= set(at.FEATURES)


def test_every_agency_endpoint_has_a_feature_or_is_always_open():
    from gambit.web import (account_template_pages, agency_routes, automation_pages, brand_pages, capture_pages,
                            messaging_routes, money_pages, resale_pages, results_pages)
    names = set()
    for mod in (agency_routes, messaging_routes, capture_pages, automation_pages, account_template_pages,
                results_pages, money_pages, brand_pages, resale_pages):
        names |= set(mod.ENDPOINTS)
    missing = sorted(n for n in names if n not in at.FEATURE_OF and n not in at.ALWAYS_OPEN)
    assert missing == []
    assert not set(at.FEATURE_OF) & at.ALWAYS_OPEN
    assert set(at.FEATURE_OF.values()) <= set(at.FEATURES)


def test_feature_map_spot_checks():
    assert at.FEATURE_OF["agency_agents_hub"] == "agents"
    assert at.FEATURE_OF["agency_brand"] == "brand"
    assert at.FEATURE_OF["agency_billing"] == "money"
    assert at.FEATURE_OF["agency_report"] == "results"
    assert {"agency", "agency_switch", "agency_start", "agency_more"} <= at.ALWAYS_OPEN


def test_lowest_tier_and_opens():
    assert at.lowest_tier_with("leads").id == "leads"
    assert at.lowest_tier_with("agents").id == "agency"
    assert at.lowest_tier_with("brand").id == "agency_pro"
    assert at.opens(at.get("agency"), "agents")
    assert not at.opens(at.get("leads"), "agents")
    assert not at.opens(None, "leads")


def test_get_only_known_ids():
    assert at.get("agency") is at.BY_ID["agency"]
    assert at.get("growth") is None
    assert at.get(None) is None
    assert at.get(3) is None


def test_unset_price_env_is_not_buyable():
    tier = at.get("agency")
    assert not at.buyable(tier, {})
    assert not at.buyable(tier, {"STRIPE_PRICE_AGENCY_MONTHLY": "  "})
    assert at.buyable(tier, {"STRIPE_PRICE_AGENCY_MONTHLY": "price_123"})


def test_pricing_rows_still_come_from_plans():
    assert [t.id for t in plans.AGENCY_TIERS] == [t.id for t in at.TIERS]
    assert [t.price_cents for t in plans.AGENCY_TIERS] == [t.price_cents for t in at.TIERS]

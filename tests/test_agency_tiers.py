"""Agency tiers (plan 2026-11-27, Task 1): the tier data and the endpoint to feature map."""

from __future__ import annotations

from gambit.billing import agency_tiers as at
from gambit.billing import plans


def test_one_plan_price_and_caps():
    """2026-12-21 (owner): one $49.99 plan with every feature, capped so it keeps a margin."""
    assert [t.id for t in at.TIERS] == ["solwise"]
    (tier,) = at.TIERS
    assert (tier.price_cents, tier.clients, tier.leads_per_month, tier.research_leads) == (4999, 3, 250, 50)
    assert tier.research_micro_per_month == 4_500_000
    assert tier.price_env == "STRIPE_PRICE_SOLWISE_MONTHLY"
    assert at.price_label(tier) == "$49.99"
    assert set(at.FEATURES) == tier.features


def test_old_tier_ids_are_the_one_plan():
    for old in ("leads", "agency", "agency_pro"):
        assert at.get(old) is at.SOLWISE and plans.get(old) is plans.SOLWISE
    assert at.get("starter") is None and plans.get("starter") is plans.SOLWISE   # old report plans: reports only
    assert at.get("nope") is None and at.get(None) is None


def test_owner_plan_and_tier_share_the_id_and_price():
    assert [p.id for p in plans.PLANS] == ["solwise"]
    assert (plans.SOLWISE.price_cents, plans.SOLWISE.yearly_cents) == (4999, 41988)
    assert plans.SOLWISE.yearly_monthly_label == "$34.99" and plans.SOLWISE.price_env == at.SOLWISE.price_env
    assert [t.price_label for t in plans.AGENCY_TIERS] == ["$49.99"]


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
    for feature in ("leads", "agents", "brand"):
        assert at.lowest_tier_with(feature).id == "solwise"
    assert at.opens(at.get("solwise"), "agents") and at.opens(at.get("leads"), "brand")
    assert not at.opens(None, "leads")


def test_get_only_known_ids():
    assert at.get("solwise") is at.BY_ID["solwise"]
    assert at.get("growth") is None
    assert at.get(None) is None
    assert at.get(3) is None


def test_unset_price_env_is_not_buyable():
    tier = at.get("solwise")
    assert not at.buyable(tier, {})
    assert not at.buyable(tier, {"STRIPE_PRICE_SOLWISE_MONTHLY": "  "})
    assert at.buyable(tier, {"STRIPE_PRICE_SOLWISE_MONTHLY": "price_123"})


def test_pricing_rows_still_come_from_plans():
    assert [t.id for t in plans.AGENCY_TIERS] == [t.id for t in at.TIERS]
    assert [t.price_cents for t in plans.AGENCY_TIERS] == [t.price_cents for t in at.TIERS]

"""Agency tiers (owner, 2026-11-26; plan docs/superpowers/plans/2026-11-27-agency-tiers.md): what each agency plan costs,
how many clients and leads it allows, which features it opens, and which agency page belongs to which feature.

Pure data, no I/O. Prices are integer cents in USD, billed monthly. The Stripe Price id comes only from the tier's
environment variable; a tier whose variable is unset is not buyable ("Opening soon")."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Tier:
    id: str
    name: str
    price_cents: int
    price_env: str
    clients: int
    leads_per_month: int
    features: frozenset[str]


# Feature key to the plain name a locked notice uses ("Agency opens AI agents.").
FEATURES: dict[str, str] = {
    "clients": "clients and customers",
    "leads": "lead searches",
    "won": "making a lead a client",
    "ai_answering": "AI answering",
    "agents": "AI agents",
    "booking": "booking",
    "forms": "forms",
    "chat": "website chat",
    "money": "payments",
    "results": "results reports",
    "phone_app": "the owner's phone app",
    "brand": "your brand",
    "domain": "your own domain",
    "rebilling": "rebilling",
    "templates": "client templates",
    "team": "team roles",
    "approvals": "approvals",
    "activity": "the activity record",
}

_LEADS = frozenset({"clients", "leads", "won"})
_AGENCY = _LEADS | {"ai_answering", "agents", "booking", "forms", "chat", "money", "results", "phone_app"}
_PRO = _AGENCY | {"brand", "domain", "rebilling", "templates", "team", "approvals", "activity"}

LEADS = Tier("leads", "Leads", 4900, "STRIPE_PRICE_LEADS_MONTHLY", 1, 100, _LEADS)
AGENCY = Tier("agency", "Agency", 9700, "STRIPE_PRICE_AGENCY_MONTHLY", 3, 300, frozenset(_AGENCY))
AGENCY_PRO = Tier("agency_pro", "Agency Pro", 19700, "STRIPE_PRICE_AGENCY_PRO_MONTHLY", 10, 1000, frozenset(_PRO))

TIERS: tuple[Tier, ...] = (LEADS, AGENCY, AGENCY_PRO)
BY_ID: dict[str, Tier] = {t.id: t for t in TIERS}
TRIAL_DAYS = 3   # 2026-12-09 (owner): 3 day free trial (was 14)

# Pages any member reaches whatever the plan, also without one: the agency's front door, moving between agencies,
# starting an agency, the menus, search, and buying a plan (members must always be able to read their work and pay).
ALWAYS_OPEN: frozenset[str] = frozenset({
    "agency", "agency_switch", "agency_start", "agency_more", "agency_client_more", "agency_find",
    "agency_tiers", "agency_checkout",
    "agency_get_started_dismiss", "agency_sample", "agency_sample_remove",   # Stage 2 first run: free, no new work
    "agency_search",   # Stage 3 find anything: read only, scoped by the member's principal
})

_MAP: dict[str, tuple[str, ...]] = {
    "clients": (
        "agency_client_new", "agency_client", "agency_client_about", "agency_client_phase", "agency_checklist_item",
        "agency_checklist_add", "agency_client_archive", "agency_client_delete", "agency_contacts",
        "agency_contact_new", "agency_contact", "agency_contact_note", "agency_contact_consent",
        "agency_contact_archive", "agency_contact_delete", "agency_import", "agency_import_confirm", "agency_export",
        "agency_settings", "agency_setup", "agency_messaging", "agency_inbox", "agency_conversation",
        "agency_answer", "agency_conversation_assign",   # Stage 5 one inbox
        "agency_message_media", "agency_calls", "agency_call_recording", "agency_client_usage", "agency_usage",
        "agency_health", "agency_unmatched_email", "agency_message_stop", "agency_appointments", "agency_appointment",
        "agency_book", "agency_pipeline",
    ),
    "ai_answering": ("agency_sol_replies", "agency_sol_suggestion", "agency_sol_learn"),
    "agents": ("agency_agents", "agency_ai_agents", "agency_agents_hub", "agency_agent_page", "agency_outreach_start", "agency_outreach", "agency_agent_new", "agency_agent_edit",
               "agency_automations", "agency_automation", "agency_email_list"),
    "booking": ("agency_booking",),
    "forms": ("agency_forms",),
    "chat": ("agency_chat",),
    "money": ("agency_billing", "agency_invoice", "agency_money"),
    "results": ("agency_report", "agency_results", "agency_results_send"),
    "brand": ("agency_brand",),
    "rebilling": ("agency_plans", "agency_rebilling"),
    "templates": ("agency_templates", "agency_template_edit", "agency_account_templates",
                  "agency_client_account_template"),
    "approvals": ("agency_approvals",),
    "activity": ("agency_activity",),
}
FEATURE_OF: dict[str, str] = {endpoint: feature for feature, names in _MAP.items() for endpoint in names}

# Review I4 (2026-11-27): posts that only stop, opt out, archive or delete pass whatever the plan, so a lapsed or
# downgraded agency can always switch things off and honor a STOP. (An archive post that restores is not one.)
FREE_POSTS: frozenset[str] = frozenset({
    "agency_message_stop", "agency_contact_consent", "agency_client_archive", "agency_client_delete",
    "agency_contact_archive", "agency_contact_delete",
})
FREE_OPS: frozenset[tuple[str, str]] = frozenset({("agency_ai_agents", "off"), ("agency_email_list", "stop")})


def op_feature(endpoint: str, form: Mapping[str, str]) -> str | None:
    """Review I5: the feature a post on a "clients" page really turns on, when it is more than clients."""
    op = form.get("op", "")
    if endpoint == "agency_messaging" and op == "routing" and (form.get("mode") == "retell" or form.get("textback")):
        return "ai_answering"   # the AI receptionist and missed call text back
    if endpoint == "agency_client" and op == "invite_app":
        return "phone_app"
    return None


def get(tier_id: object) -> Tier | None:
    """The tier for a known id, else None (anything from a form, a URL or Stripe metadata goes through here)."""
    return BY_ID.get(tier_id) if isinstance(tier_id, str) else None


def opens(tier: Tier | None, feature: str) -> bool:
    return tier is not None and feature in tier.features


def lowest_tier_with(feature: str) -> Tier:
    for tier in TIERS:
        if feature in tier.features:
            return tier
    raise KeyError(feature)


def buyable(tier: Tier, environ: Mapping[str, str]) -> bool:
    """A tier can be bought only when its Stripe Price id is set."""
    return bool(str(environ.get(tier.price_env) or "").strip())


def price_label(tier: Tier) -> str:
    return f"${tier.price_cents // 100}"

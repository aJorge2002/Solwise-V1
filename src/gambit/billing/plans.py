"""The plan (launch 2026-11-08 with three; one since 2026-12-21): the one source of truth for the pricing cards, server entitlements, the usage page
and the Stripe Price each plan checks out with.

Pure data, no I/O. Prices are integer cents in USD. Each plan is billed monthly, or yearly at about 30% off (owner,
2026-11-08: the yearly price is the monthly price x 0.7, rounded to a per-month figure ending in 9, times 12). Allowances
are per month on both: a yearly plan's allowance renews every month of its year. The allowances are starting figures
chosen at launch, not measured demand (see docs/launch-2026-11-08.md for the cost check behind them)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Plan:
    id: str                 # stable internal id; never shown as a price or trusted from the browser
    name: str
    price_cents: int        # USD, per month when billed monthly
    yearly_cents: int       # USD, per year when billed yearly
    analyses: int           # completed report generations per billing period
    ai_replies: int         # completed assistant replies per billing period
    active_plans: int       # saved action plans that are not archived, at any one time
    promise: str            # the card's one-line promise
    for_whom: str
    price_env: str          # environment variable holding this plan's monthly Stripe Price id
    yearly_env: str = ""    # and its yearly one

    @property
    def price_label(self) -> str:
        return money(self.price_cents)

    @property
    def yearly_label(self) -> str:
        return money(self.yearly_cents)

    @property
    def yearly_monthly_label(self) -> str:
        """The yearly price per month, as the pricing card shows it in small print."""
        return money(self.yearly_cents // 12)

    def cents(self, interval: str) -> int:
        return self.yearly_cents if interval == YEAR else self.price_cents


def money(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"


# 2026-12-21 (owner: "only one 49.99 plan", caps approved): one plan, Solwise, $49.99 a month or $419.88 a year
# ($34.99 a month, the 30% off rule above). It opens everything: these are its owner report allowances, and the same id
# is its agency tier (agency_tiers.SOLWISE), so one subscription covers both. Allowances keep a margin at this price.
SOLWISE = Plan("solwise", "Solwise", 4999, 41988, 20, 300, 5,
               "Find, win and run local clients, and understand your own numbers.",
               "For agencies and consultants who serve local businesses.",
               "STRIPE_PRICE_SOLWISE_MONTHLY", "STRIPE_PRICE_SOLWISE_YEARLY")

PLANS: tuple[Plan, ...] = (SOLWISE,)
BY_ID: dict[str, Plan] = {plan.id: plan for plan in PLANS}
# Plans no longer sold. Anyone still subscribed to one, or holding a grant for one, keeps access as the one plan.
# The agency ones (leads, agency, agency_pro) also open every agency feature (agency_tiers.LEGACY).
LEGACY: dict[str, Plan] = {old: SOLWISE for old in ("starter", "growth", "operator", "leads", "agency", "agency_pro")}
GRANT_IDS: tuple[str, ...] = (*BY_ID, *LEGACY)   # every id a stored grant may carry that counts as this plan
# Stripe Price variables of the retired plans: still read, so a live subscription on an old Price is still recognised.
LEGACY_PRICE_ENVS: dict[str, str] = {
    "STRIPE_PRICE_STARTER_MONTHLY": "starter", "STRIPE_PRICE_STARTER_YEARLY": "starter",
    "STRIPE_PRICE_GROWTH_MONTHLY": "growth", "STRIPE_PRICE_GROWTH_YEARLY": "growth",
    "STRIPE_PRICE_OPERATOR_MONTHLY": "operator", "STRIPE_PRICE_OPERATOR_YEARLY": "operator",
    "STRIPE_PRICE_LEADS_MONTHLY": "leads", "STRIPE_PRICE_AGENCY_MONTHLY": "agency",
    "STRIPE_PRICE_AGENCY_PRO_MONTHLY": "agency_pro",
}
RECOMMENDED = SOLWISE.id
CURRENCY = "usd"
MONTH, YEAR = "month", "year"
INTERVALS = (MONTH, YEAR)
YEARLY_SAVING = "Save 30%"

# What every plan includes. Each line is something the app does today (checked in the launch audit); nothing here is a
# promise of a feature that is not built.
EVERY_PLAN = (
    "Reports from your P&L, sales, balance sheet, cash-flow and aging files (CSV, Excel or text PDF)",
    "Plain answers about your own reports, with the figures they used",
    "Action plans with tasks, steps and a calendar",
    "Your data stays private to your account, and you can download or delete it",
)

# How usage is counted, shown on the usage page and under the pricing cards.
USAGE_RULES = (
    "An analysis is one report Solwise finishes and saves. Uploading, re-checking, viewing or downloading a report does not count, and neither does a failed attempt.",
    "An AI reply is one answer the assistant finishes, in report chat, Sol, the Workspace or an AI plan review. Editing tasks, viewing saved work and exports never count.",
    "Active plans are saved plans that are not archived. Archived plans stay readable.",
    "Allowances renew every month, on yearly plans too. Unused allowance does not roll over, and there is never an automatic overage charge.",
)


def get(plan_id: object) -> Plan | None:
    """The plan for a known id, else None (anything from a form or query string goes through here)."""
    if not isinstance(plan_id, str):
        return None
    return BY_ID.get(plan_id) or LEGACY.get(plan_id)


def suggested_for(frequency: str | None) -> str:
    """The plan the questionnaire suggests. There is one plan now, whatever the answer."""
    return SOLWISE.id


# The one plan's pricing card (2026-12-21). AgencyTier keeps the shape the pricing pages already render.
@dataclass(frozen=True, slots=True)
class AgencyTier:
    id: str
    name: str
    price_cents: int
    clients: str
    for_whom: str
    rows: tuple[str, ...]

    @property
    def price_label(self) -> str:
        return money(self.price_cents)


from gambit.billing import agency_tiers as _tiers  # noqa: E402  (prices and limits live there; these are the card rows)

AGENCY_TIERS: tuple[AgencyTier, ...] = (
    AgencyTier(_tiers.SOLWISE.id, _tiers.SOLWISE.name, _tiers.SOLWISE.price_cents,
               f"Up to {_tiers.SOLWISE.clients} clients", "Everything Solwise does, in one plan.",
               (f"About {_tiers.SOLWISE.leads_per_month} leads a month, with paid research for about "
                f"{_tiers.SOLWISE.research_leads} of them",
                "An email, a call opener and a text per lead; follow ups and sending from your Gmail",
                "AI answering, AI agents, booking, forms, website chat and the owner's phone app",
                "Payments, rebilling, results reports, your brand and domain, team roles and approvals",
                f"Reports on your own numbers: {SOLWISE.analyses} analyses and {SOLWISE.ai_replies} AI replies a month")),
)
AGENCY_USAGE_NOTE = "Phone, text and AI usage billed as used. Calls and texts need a Twilio account."

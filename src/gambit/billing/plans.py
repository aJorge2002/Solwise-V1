"""The three plans (launch 2026-11-08): the one source of truth for the pricing cards, server entitlements, the usage page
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


STARTER = Plan("starter", "Starter", 999, 8388, 5, 100, 1,
               "Understand your numbers and choose your next step.",
               "For an owner reviewing how the business is doing now and then.",
               "STRIPE_PRICE_STARTER_MONTHLY", "STRIPE_PRICE_STARTER_YEARLY")
GROWTH = Plan("growth", "Growth", 1499, 12588, 20, 300, 5,
              "Turn regular reviews into a plan you can follow.",
              "For an owner running a weekly review and following through.",
              "STRIPE_PRICE_GROWTH_MONTHLY", "STRIPE_PRICE_GROWTH_YEARLY")
OPERATOR = Plan("operator", "Operator", 2499, 20988, 60, 800, 20,
                "Keep more of your business moving in one place.",
                "For an owner making frequent decisions across several priorities.",
                "STRIPE_PRICE_OPERATOR_MONTHLY", "STRIPE_PRICE_OPERATOR_YEARLY")

PLANS: tuple[Plan, ...] = (STARTER, GROWTH, OPERATOR)
BY_ID: dict[str, Plan] = {plan.id: plan for plan in PLANS}
RECOMMENDED = GROWTH.id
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
    return BY_ID.get(plan_id) if isinstance(plan_id, str) else None


def suggested_for(frequency: str | None) -> str:
    """The plan the questionnaire suggests for how often the owner wants a check-in. Only a suggestion."""
    return {"monthly": STARTER.id, "weekly": GROWTH.id, "several": OPERATOR.id}.get(frequency or "", GROWTH.id)


# Agency tiers (owner, 2026-11-26): priced against the market; shown on the pricing page as opening soon. Not buyable
# yet: no Stripe Price, no entitlement, no gate (docs/handoff/2026-11-27-agency-tiers-prompt.md). Lead counts are
# starting figures, to be set from real per search costs.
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
        return f"${self.price_cents // 100}"


from gambit.billing import agency_tiers as _tiers  # noqa: E402  (prices and limits live there; these are the card rows)

AGENCY_TIERS: tuple[AgencyTier, ...] = (
    AgencyTier("leads", "Leads", _tiers.LEADS.price_cents, "1 client", "For finding and winning your first clients.",
               ("About 100 leads a month with research briefs and sources", "An email, a call opener and a text per lead",
                "Follow ups and sending from your Gmail", "Won, make them a client")),
    AgencyTier("agency", "Agency", _tiers.AGENCY.price_cents,"Up to 3 clients", "For running clients day to day.",
               ("Everything in Leads, about 300 leads a month", "AI answering: replies, missed call text back, AI receptionist",
                "AI agents, booking, forms and website chat", "Payments, results reports and the owner's phone app")),
    AgencyTier("agency_pro", "Agency Pro", _tiers.AGENCY_PRO.price_cents,"Up to 10 clients", "For a growing agency with a team.",
               ("Everything in Agency, about 1,000 leads a month", "Your brand and your own domain",
                "Rebilling with your markup, client templates", "Team roles, approvals and an activity record")),
)
AGENCY_USAGE_NOTE = "Phone, text and AI usage billed as used. Calls and texts need a Twilio account."

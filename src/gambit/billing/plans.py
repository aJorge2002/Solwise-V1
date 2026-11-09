"""The three monthly plans (launch 2026-11-08): the one source of truth for the pricing cards, server entitlements, the
usage page and the Stripe Price each plan checks out with.

Pure data, no I/O. Prices are integer cents in USD; every plan is billed monthly. The allowances are starting figures
chosen at launch, not measured demand (see docs/launch-2026-11-08.md for the cost check behind them)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Plan:
    id: str                 # stable internal id; never shown as a price or trusted from the browser
    name: str
    price_cents: int        # USD, per month
    analyses: int           # completed report generations per billing period
    ai_replies: int         # completed assistant replies per billing period
    active_plans: int       # saved action plans that are not archived, at any one time
    promise: str            # the card's one-line promise
    for_whom: str
    price_env: str          # environment variable holding this plan's Stripe Price id

    @property
    def price_label(self) -> str:
        return f"${self.price_cents // 100}.{self.price_cents % 100:02d}"


STARTER = Plan("starter", "Starter", 999, 5, 100, 1,
               "Understand your numbers and choose your next step.",
               "For an owner reviewing how the business is doing now and then.",
               "STRIPE_PRICE_STARTER_MONTHLY")
GROWTH = Plan("growth", "Growth", 1499, 20, 300, 5,
              "Turn regular reviews into a plan you can follow.",
              "For an owner running a weekly review and following through.",
              "STRIPE_PRICE_GROWTH_MONTHLY")
OPERATOR = Plan("operator", "Operator", 2999, 60, 800, 20,
                "Keep more of your business moving in one place.",
                "For an owner making frequent decisions across several priorities.",
                "STRIPE_PRICE_OPERATOR_MONTHLY")

PLANS: tuple[Plan, ...] = (STARTER, GROWTH, OPERATOR)
BY_ID: dict[str, Plan] = {plan.id: plan for plan in PLANS}
RECOMMENDED = GROWTH.id
CURRENCY = "usd"
INTERVAL = "month"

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
    "Allowances reset at the start of each billing period. Unused allowance does not roll over, and there is never an automatic overage charge.",
)


def get(plan_id: object) -> Plan | None:
    """The plan for a known id, else None (anything from a form or query string goes through here)."""
    return BY_ID.get(plan_id) if isinstance(plan_id, str) else None


def suggested_for(frequency: str | None) -> str:
    """The plan the questionnaire suggests for how often the owner wants a check-in. Only a suggestion."""
    return {"monthly": STARTER.id, "weekly": GROWTH.id, "several": OPERATOR.id}.get(frequency or "", GROWTH.id)

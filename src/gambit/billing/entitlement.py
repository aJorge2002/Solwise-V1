"""Who may do paid work right now, and against which allowance: the one server-side answer every private route, AI call
and saved plan asks. Derived only from billing.db (Stripe state written by the webhook, grants written by the server);
nothing the browser sends can change it.

Paid access and test access are separate: a grant never makes an account a paying subscriber, and a real subscription
always wins over a grant."""

from __future__ import annotations

from dataclasses import dataclass

from gambit.billing import plans
from gambit.billing.store import BillingStore, Subscription

# Stripe statuses that can still carry access. past_due keeps only the interval already paid for (``paid_through``).
# No access for incomplete, incomplete_expired, unpaid, canceled or paused.
GRANTING_STATUSES = frozenset({"active", "trialing", "past_due"})
RECOVERY_STATUSES = frozenset({"past_due", "unpaid", "incomplete"})
KINDS = ("analysis", "reply")


def subscription_grants_access(sub: Subscription, now: float | None = None) -> bool:
    if sub.status not in GRANTING_STATUSES or plans.get(sub.plan_id) is None:
        return False
    return now is None or now < sub.paid_through


@dataclass(frozen=True, slots=True)
class Entitlement:
    kind: str                      # "paid", "tester" or "none"
    plan: plans.Plan | None
    period: str | None             # usage period key: one subscription billing period, or one grant's window
    resets_at: float | None        # when this allowance renews (paid) or ends (tester)
    status: str = ""               # Stripe status for paid; "test" for a grant
    reason: str = ""               # for "none": "plan_required" or "payment_recovery"
    cancel_at_period_end: bool = False
    grant_source: str = ""         # "code", "beta" or "admin" for a tester
    ever: bool = False             # had a subscription or grant before (keeps reading saved work)

    @property
    def active(self) -> bool:
        return self.kind in ("paid", "tester") and self.plan is not None and self.period is not None

    def limit(self, kind: str) -> int:
        if self.plan is None:
            return 0
        return self.plan.analyses if kind == "analysis" else self.plan.ai_replies


def resolve(store: BillingStore, user_id: str, now: float | None = None) -> Entitlement:
    moment = store.clock() if now is None else now
    sub = store.subscription(user_id)
    if sub is not None and subscription_grants_access(sub, moment):
        return Entitlement("paid", plans.get(sub.plan_id), f"s:{sub.stripe_subscription_id}:{int(sub.period_start)}",
                           sub.period_end, sub.status, cancel_at_period_end=sub.cancel_at_period_end, ever=True)
    grant = store.active_grant(user_id, moment)
    if grant is not None and plans.get(grant.plan_id) is not None:
        return Entitlement("tester", plans.get(grant.plan_id), f"g:{grant.id}", grant.ends_at, "test",
                           grant_source=grant.source, ever=True)
    reason = "payment_recovery" if sub is not None and sub.status in RECOVERY_STATUSES else "plan_required"
    return Entitlement("none", None, None, None, sub.status if sub else "", reason, ever=store.has_history(user_id))


@dataclass(frozen=True, slots=True)
class Usage:
    used: int
    limit: int

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


def usage(store: BillingStore, user_id: str, ent: Entitlement, kind: str) -> Usage:
    if not ent.active or ent.period is None:
        return Usage(0, 0)
    return Usage(store.used(user_id, ent.period, kind), ent.limit(kind))

"""Owner commands for test access (no admin pages): make, list and revoke access codes and grants.

On the server:  sudo docker compose exec app python -m gambit.billing.admin new-code --email tester@example.com
On the PC:      python -m gambit.billing.admin list-codes

A new code is printed once and never stored or logged in readable form: only its hash is kept. Send it to the tester
yourself. Defaults: Growth-level allowances for 7 days, one redemption, the code itself expires after 24 hours, and only
the email addresses given may redeem it."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from gambit.billing import agency_tiers, plans

FOREVER = 4102444800.0   # 2100-01-01: a grant that does not end (an admin grant; later dates break Windows clocks)
from gambit.billing.store import BillingStore, new_code


def _when(ts: float | None) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if ts else "-"


# 2026-11-10: the owner's journey, in order. Visitors are counted once each (homepage and start by a hashed address,
# questions and brief by brief draft, the rest by account), so step-to-step shares are approximate.
JOURNEY = (
    ("home_viewed", "Homepage visit"),
    ("onboarding_started", "Started the questions"),
    ("question_answered:q1", "Answered question 1"),
    ("question_answered:q2", "Answered question 2"),
    ("question_answered:q3", "Answered question 3"),
    ("question_answered:q4", "Answered question 4"),
    ("preview_viewed", "Saw the brief"),
    ("signup_completed", "Created an account"),
    ("first_upload", "First upload"),
    ("first_report_completed", "First saved report"),
    ("subscription_activated", "Paid"),
)


def funnel_lines(counts: dict[str, int]) -> list[str]:
    """The journey in order with each step's share of the step before, then any other recorded steps."""
    lines, before = [], None
    for name, label in JOURNEY:
        count = counts.get(name, 0)
        share = f"{count / before:.0%} of previous" if before else ""
        lines.append(f"{label:<24} {count:>6}  {share}")
        before = count
    others = sorted(k for k in counts if k not in dict(JOURNEY))
    if others:
        lines.append("Other steps:")
        lines.extend(f"  {name:<30} {counts[name]:>6}" for name in others)
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.billing.admin", description=__doc__.splitlines()[0])
    parser.add_argument("--db", help="billing.db path (default: beside gambit.db, or GAMBIT_BILLING_DB_PATH)")
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new-code", help="make a test access code and print it once")
    new.add_argument("--email", action="append", required=True, help="tester email allowed to redeem (repeatable)")
    new.add_argument("--plan", default=plans.SOLWISE.id, choices=sorted(plans.BY_ID))
    new.add_argument("--days", type=int, default=7, help="length of the test access (1-90, default 7)")
    new.add_argument("--uses", type=int, default=1, help="how many accounts may redeem it (default 1)")
    new.add_argument("--valid-hours", type=float, default=24, help="hours before the unused code expires (default 24)")
    new.add_argument("--note", default="", help="a reminder for you, e.g. who it is for")

    sub.add_parser("list-codes", help="codes made so far (never the codes themselves)")
    revoke = sub.add_parser("revoke-code", help="stop a code from being redeemed")
    revoke.add_argument("code_id", type=int)
    revoke.add_argument("--with-grants", action="store_true", help="also end the test access it already gave")

    grant = sub.add_parser("grant", help="give one account test access directly (e.g. your own)")
    grant.add_argument("--user-id", required=True, help="the account id (Supabase user id)")
    grant.add_argument("--days", type=float)
    grant.add_argument("--forever", action="store_true", help="no end (the Solwise owner's own agency)")
    grant.add_argument("--plan", default=plans.SOLWISE.id, choices=sorted({*plans.BY_ID, *agency_tiers.BY_ID}))
    grant.add_argument("--email", default="")
    grants = sub.add_parser("list-grants", help="test and beta grants")
    grants.add_argument("--user-id")
    end = sub.add_parser("revoke-grant", help="end one grant now")
    end.add_argument("grant_id", type=int)
    sub.add_parser("funnel", help="paid-funnel step counts (test access excluded)")

    args = parser.parse_args(argv)
    store = BillingStore(args.db) if args.db else BillingStore()

    if args.command == "new-code":
        if not 1 <= args.days <= 90 or not 1 <= args.uses <= 100 or not 0 < args.valid_hours <= 24 * 30:
            parser.error("--days 1-90, --uses 1-100, --valid-hours up to 720")
        code = new_code()
        made = store.create_code(code, plan_id=args.plan, emails=args.email, grant_days=args.days,
                                 max_redemptions=args.uses, valid_hours=args.valid_hours, note=args.note)
        print(f"Code {made.id}: {code}")
        print(f"  {plans.BY_ID[made.plan_id].name} allowances for {made.grant_days} days; {made.max_redemptions} use(s); "
              f"redeem by {_when(made.expires_at)}; only for: {', '.join(made.emails)}")
        print("  This is the only time the code is shown. Send it to the tester yourself.")
    elif args.command == "list-codes":
        for c in store.codes():
            state = "revoked" if c.revoked_at else ("expired" if c.expires_at < store.clock() else "open")
            print(f"{c.id:>4}  {state:<8} {c.plan_id:<9} {c.grant_days}d  used {c.redemptions}/{c.max_redemptions}  "
                  f"until {_when(c.expires_at)}  {', '.join(c.emails)}  {c.note}")
    elif args.command == "revoke-code":
        print("Revoked." if store.revoke_code(args.code_id, with_grants=args.with_grants) else "No open code with that id.")
    elif args.command == "grant":
        if args.forever == (args.days is not None):
            parser.error("give --days or --forever (one of them)")
        made = store.add_grant(args.user_id, args.plan, source="admin", days=args.days, email=args.email,
                               ends_at=FOREVER if args.forever else None)
        print(f"Grant {made.id}: {made.plan_id} until {_when(made.ends_at)}" if made else "Nothing granted (days must be positive).")
    elif args.command == "list-grants":
        for gr in store.grants(user_id=args.user_id):
            state = "revoked" if gr.revoked_at else ("ended" if gr.ends_at <= store.clock() else "active")
            print(f"{gr.id:>4}  {state:<7} {gr.source:<5} {gr.plan_id:<9} {_when(gr.starts_at)} -> {_when(gr.ends_at)}  "
                  f"{gr.user_id}  {gr.email}")
    elif args.command == "revoke-grant":
        print("Ended." if store.revoke_grant(args.grant_id) else "No active grant with that id.")
    elif args.command == "funnel":
        for line in funnel_lines(store.funnel_counts()):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

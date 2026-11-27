# Continue: agency tiers (Leads $49, Agency $97, Agency Pro $197)

Paste this into a new Claude Code session in `C:\Users\ajorg\Solwise V4` after the weekly usage resets (2026-12-01).

---

Read `CLAUDE.md`, `docs/brain/00 Overview.md`, `01 Architecture Rules.md`, the top of `03 Status.md` and the 2026-11-26
pricing line in `02 Decisions.md` first. Work in a git worktree on a new branch from `origin/main`. Stop and write a
continuation prompt like this one if weekly usage reaches 95% (`mcp__ccd_session_mgmt__get_usage`).

**Done 2026-11-26:** the Stripe prices exist (live, monthly USD) and are on the server: `STRIPE_PRICE_LEADS_MONTHLY=price_1UgIRU0TrEsoRZK0hWQpdWYj` ($49), `STRIPE_PRICE_AGENCY_MONTHLY=price_1UgISA0TrEsoRZK0XkKZMKuu` ($97), `STRIPE_PRICE_AGENCY_PRO_MONTHLY=price_1UgISp0TrEsoRZK0Ja2c8fUQ` ($197). Products: Solwise Leads, Solwise Agency, Solwise Agency Pro.

**Goal:** add three agency plans to billing, with feature gates, without breaking anyone who already pays.

**Decided by the owner (2026-11-26):**
- Leads, $49 a month: lead finder (about 100 leads a month), research briefs, drafted email, call opener and text,
  follow ups, Gmail sending, won to client, 1 client.
- Agency, $97 a month: up to 3 clients, about 300 leads a month, AI answering (Sol answers, missed call text back, AI
  receptionist), AI agents, booking, forms, chat, money (Stripe), results reports, phone app.
- Agency Pro, $197 a month: up to 10 clients, about 1,000 leads a month, brand and custom domain, rebilling with markup,
  client and account templates, team roles, approvals, activity.
- Phone, text and AI usage billed on top on every agency tier (rebilling exists). Owner plans Starter, Growth and
  Operator ($9.99, $14.99, $24.99) stay for the owner's own reports. Optional founding offer: 50% off for 3 months for
  the first 10 agencies (a Stripe coupon, not a code change).
- Lead allowances are starting figures: set the final ones from real per search costs on the run page and the 30 a day
  Google listings cap.

**Today's code (read before changing):**
- `src/gambit/billing/plans.py`: `Plan` dataclass, `PLANS`, `price_env` per plan, `EVERY_PLAN`, `USAGE_RULES`.
- `src/gambit/web/billing_routes.py`: `gate()` (around line 172) lets any active plan through; checkout, webhook,
  entitlements, `EXEMPT_ENDPOINTS`, `ANALYSIS_POSTS`.
- `src/gambit/web/ui_nav.py`: `top_bar`, `sidebar`, `_AGENCY_MORE`, `_CLIENT_MORE` (where gated items would hide).
- `src/gambit/web/templates/plans.html` (pricing page) and `opening.html` (home page note: "Agency plans open soon;
  until then any Solwise plan opens every feature above").

**Build, test first (full plan with `superpowers:writing-plans`, owner approves before code):**
1. Agency plans as data in `plans.py` (kind owner or agency, client limit, lead allowance, the features each opens),
   Stripe Price ids from new env vars `STRIPE_PRICE_LEADS_MONTHLY`, `STRIPE_PRICE_AGENCY_MONTHLY`,
   `STRIPE_PRICE_AGENCY_PRO_MONTHLY` (a plan whose env var is unset is shown as opening soon and cannot be bought).
2. One pure function: which agency features a member's entitlement opens; the gate and the menus both use it. A locked
   item shows the tier that opens it, never a dead link.
3. Client limit on Add a client and Won, make them a client; lead allowance on starting a search (count leads found).
4. Existing subscribers: decide with the owner before building. Recommended: anyone active before the release keeps
   every feature until their next renewal, then moves to the matching tier.
5. Pricing page: agency section with the three cards; home page note updated when the plans are buyable.
6. Release gate: full suite with the shard runner, one review (billing is high risk: ask it to look for lockouts and
   free access), fix, suite again, owner OK, then merge, backup, deploy, health check, status and decision lines.

**Owner steps before this can go live:** create the three monthly prices in Stripe (test mode first), then add the three
env vars to `/opt/solwise/deploy/.env` on the server.

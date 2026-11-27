# Morning report (2026-11-28, overnight run of 2026-11-27)

**Short version:** the run started with the weekly limit already at 92% (stop line 95%). Stage 1 (agency tiers) Tasks 1
to 5 are built, tested and pushed on `feat/agency-tiers-build`. The review, the fix pass and the PR are not done. Stages
2 to 11 were not started. Nothing was merged or deployed, and the server was not touched.

## Stage by stage

| Stage | State |
|---|---|
| 1 Agency tiers | Built, not reviewed. Branch `feat/agency-tiers-build` at `21dc785`, pushed to `origin` and `backup`. No PR yet. |
| 2 to 11 | Not started (usage limit). |

Full suite on the branch: 7094 passed, 1 failed, 1 skipped. The one failure is
`tests/test_ui_calendar.py::test_calendar_groups_today_tomorrow_later`. It fails on `main` too: it uses times after the
last bookable hour, so it fails every evening (the same kind of test was fixed in PR #46). It does not come from this work.

## What Stage 1 built (commits on the branch)

- `f829474` Tier data: Leads $49 (1 client, 100 leads), Agency $97 (3, 300), Agency Pro $197 (10, 1,000); every agency
  page mapped to a feature or marked always open (a test fails if a new page has neither).
- `e2101dd` Buying: `POST /agency/plans/<tier>/checkout` (owner of the agency only), Stripe Checkout with a 14 day trial
  and a card always asked for. One trial per account, ever: marked when Stripe's webhook records the subscription, so an
  abandoned checkout keeps it. New page `/agency/tiers` ("Your plan").
- `3d7457b` The gate: the agency's tier comes from its owner's subscription or grant. No plan: reading stays open, new
  work goes to the plan page. A plan without a feature: the page says which plan opens it (403 page, never a dead link).
  Owner grant: `python -m gambit.billing.admin grant --user-id <id> --plan agency_pro --forever`.
- `ec1752d` Limits: Add a client and Won follow the plan's client count (archived clients do not count; a downgrade
  keeps every client readable and blocks new ones). A lead search is refused before it starts when it would pass the
  month's leads, with the count and the reset date.
- `21dc785` Menus mark locked items "(Agency Pro plan)" and link to the plan page; the pricing page cards say "Start 14
  day free trial" when the price is set (else "Opening soon"); the home page note changes with it.

## Rulings I made (check these in the review)

1. **No billing.db migration.** The plan's `owner` grant source would need one (the table only allows code, beta,
   admin). The forever grant is an `admin` grant ending 2100-01-01 (later dates break Windows clocks). The trial mark is
   a row in the existing `meta` table.
2. **One subscription covers one agency:** a tier counts only for the first agency its holder owns (lowest id). Stops
   one payment opening several agencies. A staff, admin or client seat never brings a tier.
3. **No plan at all:** every page still reads (saved work stays visible); every POST goes to the plan page. A plan that
   lacks a feature locks that feature's pages for reading too (403 with the plan that opens it).
4. **Without the paywall** (local, tests) nothing is gated, as with the owner plans.
5. **Lead searches** used to need an owner report plan (Growth and so on). Now any agency plan also opens them. Leads
   are counted across all the agency's members, as businesses saved and not skipped this calendar month (UTC).
6. **Brand, Plans (resale) and Rebilling** were behind the owner report paywall (not exempt). They now follow the tier
   gate (Agency Pro) instead.
7. **An agency subscription opens no owner report plan**, and an owner plan checkout is refused while an agency
   subscription grants access (one subscription per account; it would have replaced the agency one).
8. Answer, Calendar, Customers and Deals are open on every tier (feature "clients"); Email a list goes with AI agents
   (Agency).

## Not checked

Signed in on the server, a real Stripe checkout or webhook, a real phone, any live service. No screenshots were taken
(the run stopped before the review).

## Owner's to do list

1. **Stage 1 review and release, with you awake.** Next session: review (lockouts and free access), fix pass, suite,
   PR. Then you decide on merge and deploy. After deploy, on the server: the grant command above with your own user id
   (find it with `python -m gambit.billing.admin list-grants` or the Supabase dashboard), then open your agency pages.
2. Confirm rulings 2, 3 and 5 above (they change what a customer gets for the money).
3. Continue the run: paste `docs/handoff/2026-11-28-overnight-continue.md` once the weekly limit resets
   (2026-12-01 about 04:00 Pacific).
4. Already on your list: Maps "Finish account setup" for the restricted Places key; Meta app review and Google Business
   Profile API access for automatic posting; Google Ads developer token.
5. Fix or move the evening calendar test (test only).

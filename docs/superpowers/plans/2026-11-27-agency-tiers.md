# Agency Tiers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the three agency plans (Leads $49, Agency $97, Agency Pro $197 a month) buyable with a 14 day trial, and
make each agency's features, client count and monthly leads follow its plan, without locking out the owner or anyone
mid-task.

**Architecture:** One new pure module, `src/gambit/billing/agency_tiers.py`, holds the tiers, what each opens and the
endpoint to feature map. The agency's tier comes from its owner's subscription or grant (billing is per account today:
one subscription per user). One function, `tier_for(...)`, answers "which tier does this agency have"; the agency gate,
the menus, the client limit and the lead allowance all ask it. Checkout reuses the existing Stripe flow with a 14 day
trial and a card collected up front.

**Tech Stack:** Python 3.13, Flask 3.1, SQLite, Stripe (existing `billing/gateway.py`), pytest with fakes.

**Spec:** `docs/handoff/2026-11-27-agency-tiers-prompt.md` (owner decisions 2026-11-26) and the pricing line in
`docs/brain/02 Decisions.md` (2026-11-26).

## Owner decisions (2026-11-26)
- Tiers: Leads $49 (1 client, about 100 leads a month), Agency $97 (3 clients, about 300), Agency Pro $197 (10 clients,
  about 1,000). Features per tier exactly as `plans.AGENCY_TIERS` rows say today.
- New agencies: **14 day free trial with a card** (owner, 2026-11-26). Stripe Checkout with `trial_period_days=14` and
  `payment_method_collection="always"`; one trial per account, ever.
- Existing subscribers: none (server checked 2026-11-26: 0 subscriptions, 1 agency, the owner's). No grandfathering.
- The owner's own agency: a permanent `owner` grant on the owner's account for Agency Pro (recommended default; the owner
  did not answer, so confirm when reviewing this plan).
- Owner plans (Starter, Growth, Operator) stay for the owner's own reports and open no agency features.
- Phone, text and AI usage stay billed on top through the existing rebilling (no change).

## Global Constraints
- Price ids come only from `STRIPE_PRICE_LEADS_MONTHLY`, `STRIPE_PRICE_AGENCY_MONTHLY`, `STRIPE_PRICE_AGENCY_PRO_MONTHLY`.
  A tier whose env var is unset shows "Opening soon" and cannot be bought.
- No new dependency. Keep every route, endpoint name and permission; new endpoints join their module's `ENDPOINTS`.
- Tests in pytest with fakes only; never run app code outside pytest. No live Stripe calls.
- Copy: plain words, no dashes of any kind, US English, USD. A locked item names the tier that opens it, never a dead
  link.
- Never take away saved data: a lapsed agency can still read everything; it cannot make new work.

## Review Focus
1. **Lockout of the owner:** the owner's grant must open everything even if Stripe is down or unset. Test: owner with grant
   and no Stripe config reaches every agency page (Task 3).
2. **Free access by a second agency:** a user who is staff in agency A (paid) and owner of agency B (unpaid) must not
   carry A's tier into B. Test: B's pages are locked (Task 3).
3. **Client logins and the phone app keep working** whatever the tier (the business owner is not the buyer). Test: a
   client login on a lapsed agency still opens `/app` (Task 3).
4. **Trial abuse:** cancel and restart must not give a second trial. Test: second checkout has no trial (Task 2).
5. **Downgrade over limits:** Agency Pro with 7 clients moving to Agency (3) keeps all 7 readable, blocks adding an 8th
   (any new one) until under 3, and says so. Test (Task 4).

---

### Task 1: Tier data and the one question

**Files:**
- Create: `src/gambit/billing/agency_tiers.py`
- Modify: `src/gambit/billing/plans.py` (AGENCY_TIERS rows read from the new module; `get()` unchanged for owner plans)
- Test: `tests/test_agency_tiers.py`

**Interfaces:**
- Produces: `Tier(id: str, name: str, price_cents: int, price_env: str, clients: int, leads_per_month: int,
  features: frozenset[str])`; `TIERS: tuple[Tier, ...]`; `BY_ID: dict[str, Tier]`; `get(tier_id: object) -> Tier | None`;
  `FEATURES: dict[str, str]` (feature key to plain name); `FEATURE_OF: dict[str, str]` (endpoint to feature key);
  `lowest_tier_with(feature: str) -> Tier`; `opens(tier: Tier | None, feature: str) -> bool`;
  `buyable(tier: Tier, environ) -> bool`.
- Feature keys: Leads = `leads`, `won`; Agency adds `ai_answering`, `agents`, `booking`, `forms`, `chat`, `money`,
  `results`, `phone_app`; Agency Pro adds `brand`, `domain`, `rebilling`, `templates`, `team`, `approvals`, `activity`.
- Limits: leads 1 client / 100 leads; agency 3 / 300; agency_pro 10 / 1000.

- [ ] **Step 1: Write the failing tests** `test_three_tiers_prices_and_limits` (4900/9700/19700; 1/3/10; 100/300/1000),
  `test_each_tier_opens_the_ones_below` (features are strict supersets), `test_every_agency_endpoint_has_a_feature_or_is_always_open`
  (every name in `agency_routes.ENDPOINTS`, messaging, capture, automation, templates, results, money page endpoints is in
  `FEATURE_OF` or in `ALWAYS_OPEN`), `test_unset_price_env_is_not_buyable`.
- [ ] **Step 2: Run** `python -m pytest tests/test_agency_tiers.py -q -p no:cacheprovider`; expect import failure.
- [ ] **Step 3: Implement** the module (pure data plus the small functions above). `ALWAYS_OPEN`: Today, client Home,
  About, Customers, Answer, Calendar, More, Agency plans and billing pages, start, switch (members must always be able
  to read their own work and to pay).
- [ ] **Step 4: Run** the tests; PASS. Run `tests/test_plans*.py` too; PASS.
- [ ] **Step 5: Commit** `feat: agency tier data and feature map`.

### Task 2: Buying a tier (checkout, trial, webhook)

**Files:**
- Modify: `src/gambit/billing/gateway.py:134-160` (`create_checkout` accepts a `Tier` and `trial_days: int`)
- Modify: `src/gambit/billing/sync.py` (subscription `plan_id` may be a tier id)
- Modify: `src/gambit/billing/store.py` (record `trial_used` per account)
- Modify: `src/gambit/web/billing_routes.py` (new POST `agency_checkout`, in `ENDPOINTS`)
- Test: `tests/test_agency_tiers_checkout.py`

**Interfaces:**
- Consumes: `agency_tiers.get`, `agency_tiers.buyable`.
- Produces: `BillingStore.trial_used(user_id) -> bool`, `BillingStore.mark_trial_used(user_id) -> None`;
  route `POST /agency/plans/<tier_id>/checkout` endpoint `agency_checkout` (owner of the agency only).

- [ ] **Step 1: Failing tests:** `test_first_checkout_has_a_14_day_trial_and_asks_for_a_card` (fake gateway receives
  `subscription_data.trial_period_days == 14`, `payment_method_collection == "always"`, metadata `plan_id == "agency"`),
  `test_second_checkout_has_no_trial`, `test_only_the_agency_owner_can_buy` (admin, staff, client get 404),
  `test_unbuyable_tier_is_refused` (env unset: notice, no gateway call), `test_webhook_trialing_agency_sub_is_recorded`
  (status `trialing`, plan `agency`).
- [ ] **Step 2: Run;** FAIL.
- [ ] **Step 3: Implement.** Owner plans keep their checkout unchanged. A tier checkout marks the trial used when the
  webhook records the subscription (not at the press, so an abandoned checkout keeps the trial).
- [ ] **Step 4: Run** these plus `tests/test_billing*.py`; PASS.
- [ ] **Step 5: Commit** `feat: buy an agency tier with a 14 day trial`.

### Task 3: Which tier an agency has, and the gate

**Files:**
- Modify: `src/gambit/billing/agency_tiers.py` (add `tier_for`)
- Modify: `src/gambit/web/agency_routes.py` (`guarded` asks the gate; `context()` unchanged)
- Modify: `src/gambit/web/billing_routes.py` (owner grant source `owner`)
- Create: `src/gambit/web/templates/agency/locked.html`
- Test: `tests/test_agency_tiers_gate.py`

**Interfaces:**
- Consumes: Task 1 data; `entitlement.resolve(store, user_id)`.
- Produces: `tier_for(store, crm, agency_id: int) -> Tier | None` (the agency owner's active subscription or grant whose
  plan id is a tier id; `None` otherwise); `locked_reason(tier, endpoint) -> str | None`
  ("Agency opens AI agents." style copy, or "Choose a plan for your agency to keep going.").

- [ ] **Step 1: Failing tests:** `test_no_plan_shows_choose_a_plan_but_keeps_reading` (GET Customers 200, POST new client
  refused with the plan notice), `test_leads_tier_locks_agents_and_names_agency` (GET agents hub shows "Agency opens AI
  agents" and a link to the plans page), `test_agency_pro_opens_everything`, `test_owner_grant_opens_everything_without_stripe`,
  `test_staff_tier_from_another_agency_does_not_carry_over` (Review Focus 2), `test_client_login_phone_app_works_when_lapsed`
  (Review Focus 3), `test_trialing_counts_as_active`, `test_past_due_keeps_access_until_stripe_cancels`.
- [ ] **Step 2: Run;** FAIL.
- [ ] **Step 3: Implement.** Gate order inside `guarded`: endpoint in `ALWAYS_OPEN` or GET of a read page passes; else
  `tier_for` is None gives the choose a plan response (POST: notice and redirect back; GET: `locked.html`); else feature
  not opened gives `locked.html` naming `lowest_tier_with(feature)`. Grant the owner with
  the existing `python -m gambit.billing.admin grant --user-id <id> --plan agency_pro --forever` (extend `admin.py`: `--plan`
  choices include tier ids; new `--forever` sets no end and source `owner`).
- [ ] **Step 4: Run** these plus `tests/test_agency_web.py tests/test_ui_*.py`; PASS.
- [ ] **Step 5: Commit** `feat: agency features follow the agency's tier`.

### Task 4: Client limit and lead allowance

**Files:**
- Modify: `src/gambit/crm/service.py:575` (`create_client` takes `max_clients: int | None`)
- Modify: `src/gambit/web/agency_routes.py` (Add a client passes the tier's limit)
- Modify: `src/gambit/web/outreach_routes.py` (Won and starting a search check the tier)
- Modify: `src/gambit/outreach/runs.py` (count leads found this calendar month per agency)
- Test: `tests/test_agency_tiers_limits.py`

**Interfaces:**
- Consumes: `tier_for`.
- Produces: `runs.leads_this_month(store, owner_id: str, month: str) -> int`;
  `CrmService.active_client_count(agency_id: int) -> int` (archived clients do not count).

- [ ] **Step 1: Failing tests:** `test_leads_tier_allows_one_client` (second Add refused: "Your Leads plan has room for 1
  client. Agency has room for 3."), `test_won_respects_the_client_limit`, `test_archiving_frees_a_place`,
  `test_downgrade_keeps_clients_and_blocks_new_ones` (Review Focus 5), `test_search_stops_at_the_monthly_leads`
  (Leads: a search that would pass 100 is refused before it starts, with the count and the reset date),
  `test_leads_reset_on_the_first_of_the_month`.
- [ ] **Step 2: Run;** FAIL.
- [ ] **Step 3: Implement.** Count leads found (rows saved), not searches. The owner grant has the Agency Pro limits.
- [ ] **Step 4: Run** these plus `tests/test_outreach*.py tests/test_one_product.py`; PASS.
- [ ] **Step 5: Commit** `feat: client limit and monthly leads per tier`.

### Task 5: Menus, pricing page and home note

**Files:**
- Modify: `src/gambit/web/ui_nav.py` (`top_bar`, `sidebar`, `_AGENCY_MORE`, `_CLIENT_MORE` mark locked items)
- Create: `src/gambit/web/templates/agency/plans_agency.html` (the agency's plan page: current tier, trial end, three
  cards, Start 14 day trial / Change plan)
- Modify: `src/gambit/web/templates/plans.html`, `src/gambit/web/templates/opening.html`
- Test: `tests/test_agency_tiers_pages.py`

- [ ] **Step 1: Failing tests:** `test_locked_menu_items_name_their_tier` (no href to a locked page; text "Agency"),
  `test_pricing_page_cards_are_buyable_when_prices_are_set` ("Start 14 day free trial"; with env unset "Opening soon"),
  `test_home_note_no_longer_says_open_soon_when_buyable`, `test_plan_page_shows_trial_end_and_limits`, `no_dashes` on
  every new page.
- [ ] **Step 2: Run;** FAIL.
- [ ] **Step 3: Implement** with `ui.css` classes only (no new CSS unless a test needs it; budget 30 KB).
- [ ] **Step 4: Run** these plus `tests/test_ui_*.py tests/test_white_label*.py`; PASS.
- [ ] **Step 5: Commit** `feat: agency plan page, pricing cards and locked menu items`.

### Task 6: Release

- [ ] **Step 1:** Full suite with the shard runner; all pass.
- [ ] **Step 2:** One fresh review on the most capable model, told to hunt lockouts and free access; fix Critical and
  Important test first; suite again.
- [ ] **Step 3:** Owner OK, then PR, merge, server backup, deploy, health check; run the owner grant command on the
  server; check the owner's agency pages open; status and decision lines.

# Dashboard tab: implementation plan (refresh of Tasks 10-14, 2026-10-16)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Takeover:** live progress and the NEXT step are in `.agents/tasks/dashboard-tab/progress.md`. Update it after every step.

**Goal:** One tabbed dashboard at `/dashboard` replaces the six-areas page, so a signed-in owner gets from Home to a finding with the least thinking.

**Architecture:** The same verified `build_areas` view model, shown a new way. Findings are ranked by the engine's own amount (`insights/areas.py`); a pure tab model (`insights/dashboard.py`); an inline-SVG line chart (`web/charts.py`); one route and template (`web/areas_page.py`, `templates/dashboard.html`). The overview's money tiles reuse Home's tile builders (`web/home_glance.py`), so Home and the dashboard never word the same figure two ways.

**Tech Stack:** Python 3.13, Flask 3.1.3, Jinja, vanilla JS, pytest, Node's test runner. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-10-13-sol-everywhere-and-dashboard-design.md`, section 4 (owner decision D1). This plan replaces Tasks 10-14 of `docs/superpowers/plans/2026-10-13-sol-everywhere-and-dashboard.md`; where a step says "as in the old plan", copy that code from the old plan file.

## The owner's workflow (what this builds)

1. Sign in, land on **Home**: "Your business at a glance" and six area tiles. Each area tile now opens its own dashboard tab.
2. **Dashboard, Overview**: blue "You're looking at…" callout, money tiles (same as Home) plus "Waiting for a file", then the single largest finding, then "What to upload next".
3. **Next: Revenue → Marketing → Customers → Efficiency → Busy times → Pricing**: each tab is one callout, one chart or a few figures, that area's findings (largest first), and Back/Next arrows. A tab with no file shows the exact file to upload instead of an empty chart.
4. At any point: change which reports are used from the folded "Using: …" line; ask **Sol**, whose chips already follow the tab (`sol_chips.BY_TAB`); open the full pricing or retention page from its tab.
5. Old links (`/areas`, bookmarks, Home buttons) land on the dashboard with the same choices.

## What changed since the old plan (already done, do not redo)

- Sol is on every page; `sol_routes` maps `/dashboard` and `/areas` to page kind `dashboard`; `sol.js` sends `?tab=`; chips per tab exist. Only `sol_routes.py:64` still points at `areas`.
- The privacy page already says what Sol sends and keeps (old Task 13 steps 1-3 are done).
- New since 2026-10-13: Home's "at a glance" tiles (`home_glance.py`), the polish layer at the end of `static/guided.css`, crumbs and "Back to your sales overview" on `areas.html`, `report=` carried on pricing/retention links, stock, balance sheet and cash-flow reports (none of them is one of the six areas).

## Deviations from the spec (owner to confirm)

1. **Overview money tiles reuse Home's tiles** (net sales with monthly bars, net revenue with gross margin and change) instead of a separate "net profit with margin" tile, for the picked report and sales file. One wording everywhere. "Waiting for a file" is added.
2. **One chart: net revenue by period, on the Revenue tab.** No bar chart (no tab needs one yet). Same as the old plan.
3. **Balance sheet, cash flow and stock are not dashboard tabs.** They are not among the six areas; they stay on Home and "My files and reports". A later step can add them.
4. ~~The word-guide fold is dropped~~ Reversed in build: the fold stays at the foot of every tab (V1 2A tests require it).
5. **"Unlock" cards say what a file unlocks in words, not dollars** (no file can size a prize before it exists).

## Global Constraints

- Evidence or nothing: no invented, estimated or silently resolved figure; a missing amount is never shown as zero.
- No binary floats and no `/` operator in `src/gambit/insights/*.py` (`tests/test_insights_no_float_money.py`); divide with `getcontext().divide(a, b)`. `web/` is not under that guard (the chart may use floats for pixel positions only).
- New routes go in `PRIVATE_ENDPOINTS` (`web/app.py`); private responses send `Cache-Control: no-store`; every read is scoped to the signed-in owner; another owner's or a missing id is the same plain 404.
- Do not touch `books`, `books_store`, `books_import`, the engine or any store. No schema change.
- Sentence case, no ampersands in copy, no "please", no "!".
- Do not rename Gambit to Solwise in code. No paid AI call; nothing here calls Groq.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Do not push. **Owner memory: wait for the owner's yes before each commit** (ask once per task, or batch at the end if they say so).
- Tests run with `python -m pytest -q -p no:cacheprovider` (full suite takes about 10 minutes; run it in the background). Baseline on 8b6bd49: **4,964 passed, 1 skipped**; Node 10.

## Review Focus

1. A report with one period, or a blocked report: every tab renders, no `0`, `None`, `NaN` or `Decimal(`; no chart from one point. (Task 3 `test_a_single_period_report_degrades_without_zeros`)
2. Another owner's report or sales id in `?report=` / `?sales=` on any tab: 404, same as missing. (Task 3 `test_a_foreign_pick_is_a_404_on_every_tab`)
3. A crafted `?tab=` (`../x`, `<script>`, 500 characters): 404, nothing echoed. (Task 3 `test_an_unknown_tab_is_a_404`)
4. Sales-only owner (no P&L): Overview shows the sales tile and waiting tile, no P&L tile, and the top finding comes from sales. (Task 3 `test_a_sales_only_owner_gets_a_full_overview`)
5. Tab links and Back/Next keep `report` and `sales` choices; `/areas?…` keeps them through the redirect. (Task 3 `test_tab_links_keep_the_chosen_files`, `test_areas_redirects_to_the_dashboard_keeping_the_choices`)

---

### Task 1: Rank findings by measured amount

**Files:**
- Modify: `src/gambit/insights/areas.py`
- Create: `tests/test_dashboard_view.py`

**Interfaces:**
- Produces: `Finding.amount: Decimal | None = None` (last field); `areas._impact_amount(report, impact) -> Decimal | None`; `areas._rank(findings: list[Finding]) -> list[Finding]`; `AreasView.all_findings: tuple[Finding, ...] = ()` (every finding, ranked). `AreasView.findings` stays the top `MAX_FINDINGS` (3) of the ranked list.

- [ ] **Step 1: Write the failing tests** — the three tests of old Task 10 Step 1, unchanged (`test_findings_with_a_measured_amount_come_first_largest_first_and_the_rest_keep_their_order`, `test_a_built_view_ranks_pattern_findings_by_their_engine_amount`, `test_the_amount_is_the_engines_own_money_figure_never_an_estimate`).
- [ ] **Step 2: Run** `python -m pytest tests/test_dashboard_view.py -q` → FAIL (`Finding` takes no `amount`).
- [ ] **Step 3: Implement** as in old Task 10 Step 3. The impact dict still carries `metric_id` (`viewmodel._impact`), so `_impact_amount` reads it unchanged. Sales findings carry no amount, so no cross-currency comparison happens.
- [ ] **Step 4: Run** `python -m pytest tests/test_dashboard_view.py tests/test_areas.py tests/test_areas_web.py tests/test_insights_no_float_money.py -q` → pass. Update an existing assertion only where it is about finding order.
- [ ] **Step 5: Commit** (after the owner's yes): `feat: rank findings by the engine's own measured amount, largest first`

---

### Task 2: Tab model, revenue series and the line chart

**Files:**
- Create: `src/gambit/insights/dashboard.py`, `src/gambit/web/charts.py`, `tests/test_charts.py`
- Modify: `tests/test_dashboard_view.py`

**Interfaces:**
- Consumes: `AreasView`, `Area.status` from Task 1.
- Produces in `dashboard.py`: `Tab(key, label, area_key, guide)` frozen dataclass; `TABS` (keys `overview, revenue, marketing, customers, efficiency, busy, pricing`; area keys `None, revenue, marketing, customer_retention, operational_efficiency, demand_forecasting, pricing`; guide texts as in the old plan); `tab_for(raw: str | None) -> Tab | None`; `tab_for_area(area_key: str) -> Tab`; `neighbours(tab) -> tuple[Tab | None, Tab | None]`; `waiting_tile(view: AreasView) -> dict[str, Any]` (same dict shape as `home_glance` tiles: `kind="waiting"`, `label="Waiting for a file"`, `value="N of 6"`, `note`, `url=""`, `bars=[]`, `tone=""`); `revenue_series(report) -> list[tuple[str, Decimal, str]]`. In `charts.py`: `line_chart(points, *, title) -> Markup`.

- [ ] **Step 1: Write the failing tests.** Append to `tests/test_dashboard_view.py`: old Task 11's `test_the_tabs_are_seven_in_the_agreed_order_and_each_area_has_one`, `test_tab_lookup_and_neighbours`, `test_the_revenue_series_is_one_point_per_analysed_period_with_exact_money_text`, plus:

```python
def test_every_area_has_its_tab():
    assert [dashboard.tab_for_area(k).area_key for k in areas.AREA_ORDER] == list(areas.AREA_ORDER)


def test_the_waiting_tile_counts_areas_that_need_a_file():
    empty = build_areas(None, None, None, [], "USD", None)
    tile = dashboard.waiting_tile(empty)
    assert tile["label"] == "Waiting for a file" and tile["value"] == "6 of 6" and tile["kind"] == "waiting"
    full = build_areas(owner_report(COFFEE), "rep1", None, [], "USD", None)
    assert dashboard.waiting_tile(full)["value"].endswith(" of 6") and dashboard.waiting_tile(full)["value"] != "6 of 6"
```

`tests/test_charts.py`: the four tests of old Task 11, unchanged.

- [ ] **Step 2: Run** `python -m pytest tests/test_dashboard_view.py tests/test_charts.py -q` → FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement `dashboard.py`** from old Task 11 Step 3, minus `Tile`, `_report_tiles` and `overview_tiles` (Home's builders replace them), plus `tab_for_area` (lookup by `area_key`, `KeyError` for an unknown key) and `waiting_tile` (note: first three waiting area titles joined by ", " plus " and more" when over three; "Every area has a file behind it" when none).
- [ ] **Step 4: Implement `charts.py`** exactly as old Task 11 Step 4.
- [ ] **Step 5: Run** `python -m pytest tests/test_dashboard_view.py tests/test_charts.py tests/test_insights_no_float_money.py -q` → pass.
- [ ] **Step 6: Commit** (after the owner's yes): `feat: dashboard tab model, revenue series and an inline-SVG line chart`

---

### Task 3: The dashboard page; `/areas` redirects

**Files:**
- Rename (`git mv`): `templates/areas.html` → `templates/dashboard.html`; `tests/test_areas_web.py` → `tests/test_dashboard_web.py`
- Modify: `src/gambit/web/areas_page.py`, `src/gambit/web/app.py` (`PRIVATE_ENDPOINTS`; pass `sales_overview`-style helpers to the route if needed), `src/gambit/web/sol_routes.py:64`, `src/gambit/web/home_page.py:111-112`, `src/gambit/web/auto_save.py:152`, templates `base, workspace, financial_report, document_report, sales_overview, pricing, retention`
- Create: `src/gambit/web/static/dashboard.css`, `src/gambit/web/static/dashboard.js`, `tests/js/dashboard.test.cjs`

**Interfaces:**
- Consumes: Tasks 1-2; `load_owner_data`, `latest_crm`; `home_glance.sales_tile`, `home_glance.pl_tiles`.
- Produces: endpoint `dashboard` at `GET /dashboard?tab=&report=&sales=`; endpoint `areas` at `GET /areas` now a 302 to `/dashboard` with the same query string (signed out still goes to sign in). Both in `PRIVATE_ENDPOINTS`. Template context: `tabs, tab, prev_tab, next_tab, tab_url(key), tiles, top, area, area_findings, chart, series, crm` plus the existing `v, reports, uploads, chosen_report, chosen_upload, report_arg, sales_arg`.

- [ ] **Step 1: Move the files; write the failing tests.** In `tests/test_dashboard_web.py` change page URLs `/areas` → `/dashboard` (keep `/areas/retention`, `/areas/pricing`), "Top findings" → "Top finding", drop assertions on removed copy ("The six areas"), keep every ownership, status-code and `no-store` assertion. Add old Task 12's `words`, `url_of`, `test_areas_redirects_to_the_dashboard_keeping_the_choices`, `test_every_tab_renders_with_its_guide_and_arrows`, `test_an_unknown_tab_is_a_404`, `test_the_overview_shows_tiles_and_the_biggest_finding_first`, `test_the_revenue_tab_draws_the_chart_with_a_text_alternative`, `test_an_area_with_no_file_invites_the_upload_instead_of_an_empty_chart`, `test_a_single_period_report_degrades_without_zeros`, and these:

```python
def test_an_unknown_tab_is_a_404_and_never_echoed(env):
    alice = env.signed_in("alice@test.co")
    for bad in ("nope", "../x", "<script>", "a" * 500):
        page = alice.get("/dashboard", query_string={"tab": bad})
        assert page.status_code == 404 and "<script>" not in text(page)


def test_a_foreign_pick_is_a_404_on_every_tab(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    bobs = env.report_id(env.upload(bob, DECLINING))
    for key in KEYS:
        assert alice.get(url_of(key) + ("&" if "?" in url_of(key) else "?") + f"report={bobs}").status_code == 404, key


def test_tab_links_keep_the_chosen_files(env):
    alice = env.signed_in("alice@test.co")
    rid = env.report_id(env.upload(alice, DECLINING))
    html = text(alice.get(f"/dashboard?tab=revenue&report={rid}&sales=none"))
    assert f"tab=marketing&amp;report={rid}&amp;sales=none" in html  # the Next arrow and the tab strip


def test_a_sales_only_owner_gets_a_full_overview(env):
    alice = env.signed_in("alice@test.co")
    add_sales(env, alice)
    body = words(alice.get("/dashboard"))
    assert "Net sales" in body and "Waiting for a file" in body and "Net revenue" not in body and "Top finding" in body


def test_home_area_tiles_open_their_tab(env):
    html = text(env.signed_in("alice@test.co").get("/workspace"))
    assert "/dashboard?tab=customers" in html and "/dashboard?tab=pricing" in html
```

(Old Task 12's `test_the_old_sidebar_link_now_says_dashboard` also stays.) If `test_tab_links_keep_the_chosen_files`'s parameter order differs because `url_for` sorts keys, assert each of `tab=marketing`, `report={rid}`, `sales=none` on the Next link instead.

- [ ] **Step 2: Run** `python -m pytest tests/test_dashboard_web.py -q` → FAIL (404 on `/dashboard`).
- [ ] **Step 3: Routes.** In `areas_page.py`, the `areas` route becomes the redirect and a `dashboard` route is added, as in old Task 12 Step 3, with one change: `tiles` on the Overview are built from the picked files with `home_glance.sales_tile` (from `build_overview(data.upload, data.lines)` totals and months, as `home_glance.collect` does) and `home_glance.pl_tiles(d["kpis"], d["latest_period"], url)` where `d = build_dashboard(data.report, notable_patterns(data.report))` (the same call `app.py` passes to `home_glance.collect`, so pass that callable into `register_areas_routes` rather than importing it twice), then `dash.waiting_tile(view)`; a tile whose source fails is skipped and logged by exception type only, as Home does. Add `"dashboard"` to `PRIVATE_ENDPOINTS`. Point `sol_routes.py:64` at `url_for("dashboard")`.
- [ ] **Step 4: Template.** In the moved `dashboard.html`: title `Dashboard &middot; Solwise`; crumbs label "Dashboard"; keep the "Back to your sales overview" line; add `dashboard.css` to `head_extra`; replace the content block with old Task 12 Step 4's block, keeping today's `report=report_arg or None` on the pricing and retention buttons and today's CRM tile markup (with `tile-note`). Tiles render with Home's tile markup (copy the `.glance-grid` block from `workspace.html:24-40`, styled by the polish layer in `guided.css`), so they look the same on both pages. Drop the word-guide fold.
- [ ] **Step 5: CSS and JS.** `dashboard.css`, `dashboard.js`, `tests/js/dashboard.test.cjs` as in old Task 12 Step 5, minus the `.dash-tile*` rules (Home's tile styles are reused).
- [ ] **Step 6: Point the app at the dashboard.** Sidebar (`base.html`): label "Dashboard", `url_for('dashboard')`, current when `page in ('dashboard', 'areas')`. `workspace.html`: heading "Your dashboard", each area tile links to `url_for('dashboard', tab=dashboard_tab(a.key))` (pass a `dashboard_tab` helper into the template from `app.py`, built on `tab_for_area`). `home_page.py`: button "Open your dashboard", `link("dashboard")`. `financial_report.html`: path card "Your dashboard". `sales_overview.html`, `document_report.html`: "See your dashboard". `pricing.html`, `retention.html`: crumbs and back links say "Dashboard" and use `url_for('dashboard', …)` with the same arguments. `auto_save.py:152`: "Your dashboard uses the newest upload." Then `grep -rn "six areas" src tests` and update visible copy and the tests that quote it.
- [ ] **Step 7: Run** `python -m pytest tests/test_dashboard_web.py tests/test_dashboard_view.py tests/test_areas.py tests/test_home_page.py tests/test_home_glance.py tests/test_sol_web.py tests/test_sol_widget_pages.py tests/test_guided_pages.py tests/test_dashboard_upload.py tests/test_crm_web.py -q` and `node --test tests/js/*.cjs` → all pass.
- [ ] **Step 8: Commit** (after the owner's yes): `feat: tabbed dashboard replaces the six-areas page; /areas redirects`

---

### Task 4: Brain notes

**Files:** `docs/brain/00 Overview.md`, `docs/brain/02 Decisions.md`, `docs/brain/03 Status.md`

- [ ] **Step 1:** `00 Overview.md`, web routes: `Dashboard: /dashboard?tab=overview|revenue|marketing|customers|efficiency|busy|pricing&report=&sales= (web/areas_page.py, insights/dashboard.py, web/charts.py); /areas redirects.`
- [ ] **Step 2:** `02 Decisions.md`: one dated entry (2026-10-16 or the build date) for the dashboard replacing the six areas, with the five deviations above and why (least thinking to a finding; one wording of a figure across Home and the dashboard).
- [ ] **Step 3:** `03 Status.md`: new CURRENT line and section, under 10 lines (what was built, verified numbers, what is not done).
- [ ] **Step 4: Commit** with Task 3 or on its own, after the owner's yes.

---

### Task 5: Verification

- [ ] **Step 1: Full suites.** `python -m pytest -q -p no:cacheprovider` (background) and `node --test tests/js/*.cjs`. Expected: 4,964 + new tests passed, 1 skipped; Node 11. State exact numbers.
- [ ] **Step 2: Mutations (each must fail a test; restore with `git checkout -- <file>`):** (1) `dashboard.tab_for` returns `TABS[0]` for unknown keys; (2) `areas._rank` returns its input unsorted; (3) `_pick` returns `owned[0]` when `raw` is set; (4) the dashboard route drops `Cache-Control: no-store`; (5) `tab_url` drops `report`. A survivor means a missing test: add it.
- [ ] **Step 3: Browser pass** on a throwaway server built like `FinEnv` (fake sign-in, temporary stores, DECLINING plus the Square sales file), started from the scratchpad, not the project: every tab at **1280 and 375 px, light and dark**; Back/Next and arrow keys; chart and its figures table; "Using:" fold changes files; Home area tile opens its tab; Sol launcher does not cover the Next button; no horizontal scroll; touch targets at least 44 px; console clean. One screenshot per breakpoint as proof.
- [ ] **Step 4: Report** what passed and what was not run; do not push; offer "wrap up".

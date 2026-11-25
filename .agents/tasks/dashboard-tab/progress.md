# Dashboard tab: live progress (takeover file)

**Anyone taking over (Claude, a subagent, Codex): read this whole file first, then do the NEXT line. Nothing else.**

- Plan: `docs/superpowers/plans/2026-10-16-dashboard-tab.md` (Tasks 1-5). Old plan it refers to for copied code: `docs/superpowers/plans/2026-10-13-sol-everywhere-and-dashboard.md` (Tasks 10-14).
- Branch: `feat/sol-everywhere-dashboard`. Base commit: `8b6bd49`. Baseline: 4,964 passed + 1 skipped (pytest, ~10 min); Node 10.
- Owner rules: **never commit or push without the owner's yes** (finished work stays uncommitted in the tree); end every reply with a short checklist; no paid AI call; plain-English copy.
- How to resume a half-done step: run `git status` and `git diff`; compare with the step's checkboxes in the plan; the test command in that step tells you whether it is done.

## How to update this file (every agent, every step)
After each plan step: tick it below, change NEXT, add one line to the log (date, who, what, test result). Update BEFORE starting the next step, so a cut-off at any second loses at most one step.

## NEXT
2026-10-16 evening: re-review fixes pushed as 9bcd171; solwise.org on 9bcd171. Next is the owner's pick (stock browser pass; new tabs).

Nothing. Review fixes 1-3 committed (see git log). Findings 4-7 left on purpose (owner). Pushed 17ffe4f to both Solwise-V2 (backup, tracked) and Solwise-V1 (origin). solwise.org restarted on 17ffe4f (owner said yes); app runs in a Terminal-panel tab.

## Steps
- [x] T1 rank findings (steps 1-4; step 5 commit waits for the owner)
- [x] T2 tab model, revenue series, line chart (steps 1-5)
- [x] T3 dashboard page, redirect, links, CSS/JS (steps 1-7)
- [x] T4 brain notes
- [x] T5 verification (full suite, Node, mutations, browser pass)

## Log
- 2026-10-16 · Claude (Opus 5.5) · plan written, baseline confirmed 4,964 + 1 skip · no code changed yet.
- 2026-10-16 · Claude · Ruling: this file is the ledger (not the hidden `.superpowers/sdd` one) so Codex can see it; commits wait for the owner, so each task's work stays uncommitted.
- 2026-10-16 · Claude · T1 done (uncommitted): `areas.py` Finding.amount, _impact_amount, _rank, AreasView.all_findings; new `tests/test_dashboard_view.py`. 27 passed (dashboard_view, areas, areas_web, no_float). UK ranks 31047 > 15646 > 8969 > 790 > none.
- 2026-10-16 · Claude · T2 done (uncommitted): new `insights/dashboard.py` (TABS, tab_for, tab_for_area, neighbours, waiting_tile, revenue_series), `web/charts.py` line_chart, `tests/test_charts.py`. 15 passed incl. no-float guard.
- 2026-10-16 · Claude · T3 steps 1-2: files moved with git mv; `tests/test_dashboard_web.py` rewritten for tabs + 11 new tests; 17 fail, as expected before the route exists. Ruling: Home's area keys differ (`retention`, `demand`), so `home_page.py` builds each tile's `/dashboard?tab=` link instead of a template helper; cost if wrong: one moved mapping.
- 2026-10-16 · Claude · T3 steps 3-6 done: route + redirect (`areas_page.py`, `overview_tiles`), `dashboard.html`, `dashboard.css/js`, `tests/js/dashboard.test.cjs`, links in base/workspace/report/sales/doc/pricing/retention, `home_page.py` DASHBOARD_TABS, `auto_save.py` copy, `sol_routes.py`. test_dashboard_web 18/18, dashboard_view 8/8, Node 16/16 (run as `node --test tests/js/*.cjs`). Ruling: single-period test ignores the pickers' own `None` option (false positive).
- 2026-10-16 · Claude · T4 steps 1-2 done early (while the suite ran): `00 Overview.md` dashboard route line, `02 Decisions.md` entry. Step 3 (`03 Status.md`) waits for the final numbers.
- 2026-10-16 · Claude · Full suite 1st run: 4,966 passed, 21 failed, all old tests fetching `/areas` or quoting 'six areas'. Pointed them at `/dashboard` (tabs where content moved). Ruling: KEPT the word-guide fold on the dashboard (V1 2A requirement; reverses plan deviation 4). Ruling: guided-page test's 'What this page is' box is replaced by the tab callout. Bug fixed: word guide was built from top-3 findings only; area tabs show more, so `areas.py` now builds it from every finding (glossary test now checks every tab). 166 affected tests pass.
- 2026-10-16 · Claude · Browser pass (throwaway server `scratchpad/dash_server.py`, launch entry `dashboard-check`, login via `/_devlogin`): 375 light + 1280 light/dark; no sideways scroll; tabs 50px, tiles OK, console clean, ArrowRight moves tab focus, chart + figures table show. Fixed: dashboard did not load `home.css` (tiles unstyled) + guard test; step buttons 40px -> 44px; chart capped at 240px tall. Still to do: mutations (after the suite finishes; never mutate while it runs), then `03 Status.md`.
- 2026-10-16 · Claude · Full suite 2nd run: 4,987 passed + 1 skip. Mutations (in-memory restore, `scratchpad/mutate.py`): 5/6 caught; survivor 'dashboard drops no-store' is equivalent (app.py after_request sets no-store on private pages). `03 Status.md` updated. Ruling: no independent reviewer run, to save the owner's usage; offered instead. ALL PLAN TASKS DONE, uncommitted.
- 2026-10-16 · Claude · Owner said yes: committed 08f557a (one commit, not pushed).
- 2026-10-16 · Claude · Review of 08f557a (inline, high effort), 7 findings, NO code changed: (1) `/areas?_method=PUT` -> BuildError 500 (redirect splats query into url_for; reproduced); (2) word guide lists terms from all tabs under 'terms on this page'; (3) Overview 'What to upload next' lost its Upload button; (4-5) Overview recomputes patterns and sales overview; (6) `_impact_amount` linear scan vs `pl.idx.metrics`; (7) `home_page.DASHBOARD_TABS` duplicates the tab mapping.
- 2026-10-16 · Claude · Fixes 1-3, tests first (all 3 failed, now pass): /areas redirect keeps only tab/report/sales; per-tab word guide (`dashboard.tab_glossary`); Upload button in the overview's 'What to upload next'. `test_v1_glossary` helper now allows a tab with no glossary word (dashboard as a whole must have some). 57 related tests pass.
- 2026-10-16 · Claude · Full suite 4,990 passed + 1 skip; Node 16/16. Committed fixes 1-3.
- 2026-10-16 · Claude · Restarted solwise.org on 17ffe4f: stopped old `python run.py` (pid 48664); a detached window did not survive the tool, so started `run_with_signin.ps1` (-ExecutionPolicy Bypass, production env) in a Terminal-panel tab. Live checks: home 200, /dashboard -> login, dashboard.css 200. Site was down ~2 min. Tunnel untouched.
- 2026-10-17 · Claude · Columns fix (owner: debug, 120b, commit, push): unfamiliar headings now tried as sales so AI runs; column model gpt-oss-120b at 2x price. 2 new tests (failed first), 1 cost test updated.
- 2026-10-17 · Claude · solwise.org was down (530); restarted on 4dd858d (owner said yes): app in Terminal tab "Solwise app", tunnel in "Solwise tunnel". Live: home 200, /dashboard -> login 302, dashboard.css 200.
- 2026-10-17 · Claude · Outside test files (`samples/external_test/`: Spanish POS, marketplace payouts, German till). Before: 1 of 3 read; causes: fee/payout squeezed into gross/refund, lone gross with no amount, Groq per-minute limit, decimal commas. After: 2 auto-saved (60 rows = file total 683.80), payouts pre-filled for one confirm (no sum can check it). 8 new tests (failed first). Full suite 5,001 + 1 skip; Node 16/16. Not committed.
- 2026-10-17 · Claude · Owner said yes: committed fc22da7, pushed to Solwise-V2 and Solwise-V1, restarted solwise.org on fc22da7 (app tab "Solwise app", tunnel untouched). Live: home 200, /dashboard 302, css 200.
- 2026-10-17 · Claude · Owner's real file (marketplace order history, 231 rows): AI right, but stopped on a check page ('3 steps left'). Now unproved-but-clean AI readings are saved with 'Keep this reading'. Real run: saved, 190 read / 41 canceled left out, $6,343.46 = hand total. All 3 outside files now auto-save. Full suite 5,002 + 1 skip; Node 16/16. Not committed.
- 2026-10-17 · Claude · Owner said yes: committed 20ea331, pushed to both remotes, restarted solwise.org on 20ea331 (tab "Solwise app"). Live: home 200, /dashboard 302, css 200.
- 2026-10-17 · Claude · Automatic AI second check on auto-save (`auto_save.run`). 3 new tests (2 failed first). Real run on owner's order history: 'Checked by Python and by AI; no concerns.' (20b, ~2.8k tokens). Privacy/help wording updated. Full suite 5,005 + 1 skip; Node 16/16. Not committed.
- 2026-10-17 · Claude · Owner said yes: committed bdaaeea, pushed to both remotes, restarted solwise.org on bdaaeea (tab "Solwise app"). Live: home 200, /dashboard 302, css 200.
- 2026-10-17 · Claude · Live report showed $7,450.22 (canceled counted): AI left out 'Order status'. Fix: `with_status` + status in core columns; 3 tests (failed first). 3 real runs: 190 read / 41 left out each, AI check no concerns. Full suite 5,008 + 1 skip; Node 16/16. Not committed. Owner's live $7,450.22 report needs re-upload or delete.
- 2026-10-17 · Claude · Owner said yes: committed 5aef8bc, pushed to both remotes, restarted solwise.org on 5aef8bc (tab "Solwise app"). Live: home 200, /dashboard 302, css 200.

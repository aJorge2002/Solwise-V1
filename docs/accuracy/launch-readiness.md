# Launch readiness (accuracy milestone, 2026-10-13)

**Question:** what must pass before inviting users?
**Revision:** branch `feat/sol-everywhere-dashboard` at `99709cb` plus this milestone's **uncommitted** changes (nothing
committed, pushed or deployed). Runtime: Python 3.13.15, Node 24.20.0.
**Evidence levels:** *builder* = run by the agent that made the change; *verifier* = run by a separate agent (see the
end); *source* = read in the code, not executed; *untested* = no evidence this session.

## Numbers

| Run | Before (99709cb + 1 uncommitted test) | After this milestone |
|---|---|---|
| Python suite | 4,110 passed, 1 skipped | 4,189 passed, 1 skipped (builder, final run) |
| Node (`tests/js/public.test.cjs`) | 10 passed | 10 passed |
| Accuracy benchmark | did not exist | 31 cases, 122 hand-keyed figures, all pass (`results.md`) |
| Mutation checks on this milestone's fixes | — | 22 of 22 caught |

The benchmark is finite: passing it shows these 31 cases are right, not that every file will be.

## Trust defects: status against the current revision

| # | Defect | Input → before | Status |
|---|---|---|---|
| D1 | Cumulative price drift called "unchanged" (S005, audit 4) | five 4% rises (100.00 → 121.67) → "price has not changed in 6 months" | **Fixed** (builder; test plus mutation) |
| D2 | "1% more adds no cost" (audit 5) | the note claimed no costs at all | **Fixed**: the assumption is now stated |
| D3 | AI concerns that were all rejected became "Agrees with Python" (S003, audit 7) | reply `concerns` citing an id never sent → done, no concerns | **Fixed**: new `incomplete` state; checkable concerns kept; never labelled as agreement; saved as Python check |
| D4 | A suggested follow-up re-added the sales file after an opt-out (audit 1) | untick sales, click the follow-up → sales figures sent | **Fixed**: the choice is remembered per report, the follow-up carries it, and a missing field is never a yes |
| D5 | A correct number tied to the wrong metric, period, direction or sign in chat (audit 6) | "Operating profit was £312,807.00" citing net revenue → kept | **Fixed for report chat** with word rules (`chat.bound`); still membership-only in Sol (D12) |
| D6 | Privacy and check promises the code does not keep (audit 2, 3, 8) | "No AI is used on balance sheets", "never a text cell", "two independent checks", "deleted after 15 minutes" (idle) | **Fixed**: wording corrected; an idle-server sweeper now deletes expired uploads; tests list the stale phrases |
| D7 | Sales file with a Currency column mixing USD and EUR | net sales 45.00 (the euro row counted as dollars) | **Fixed (found by the benchmark)**: refused, and a single stated currency is read |
| D8 | Refund rows written as positive amounts were added to sales | net 72.00 instead of 36.00 | **Fixed (benchmark)**: Solwise now asks whether to take them off |
| D9 | Balance sheet that doesn't balance still showed ratios and verdicts | equity 1 short → "Current ratio 4.55, Above 1.0: assets cover bills" | **Fixed (benchmark)**: totals shown as read, nothing worked out; the check page now leads with the problem |
| D10 | PDF: AI swapping two years on one line was accepted | Payroll 2025 read as 20,000 → operating profit 25,000 (true 15,000) | **Fixed (benchmark)**: the amount must sit under its column; unknown order means dropped |
| D11 | Saved review status and coverage lost for profit and loss and sales | the "Checked by Python and by AI" label is stored only for balance sheets | **Open; owner decision**: needs new storage (a schema change) |
| D12 | Sol's checker checks number membership only | source: `insights/sol_check.py` | **Open (source only)**: apply `chat.bound`-style binding before Sol shows figures |
| D13 | `/help` Sol "Ask the AI" always fails on this branch | POST `/sol/ask` → 403 `consent_needed`; no consent control on the page | **Open (reproduced)**: plan Task 9 (widget) |
| D14 | Volume/mix depends on how quantities are counted (S006) | pieces vs cartons → volume 18 / mix 82 vs 100 / 0 | **Open (methodology)**: disclose, or combine volume and mix; owner decision |
| D15 | Held-upload memory cap can be bypassed by workbook updates (audit probe) | source plus audit probe | **Untested this session** |

## Launch table

| Area | Status | Evidence | Pilot blocker? |
|---|---|---|---|
| Numerical correctness, supported files | **PASS** (builder) | benchmark 31/31 after 4 product fixes; independent keys; display checked on the page | — |
| Import ambiguity handled visibly | **PASS** (builder) | asks: units, currency, categories, periods, dash, kind, date order, positive refunds, columns; blocks: mixed currency, subtotal mismatch, unit conflict | — |
| Chat claims | **PARTIAL** | binding rules plus tests plus browser (wrong-metric sentence removed); free-text meaning is not proven; Sol not yet bound (D12) | Yes, if Sol ships |
| Saved provenance | **FAIL** | D11 | Yes: owners see "Python check only" after an AI check ran |
| Cross-owner isolation | **PASS** (builder, suite) | `test_books_isolation`, `test_security_access`, chat and balance 404 tests; not probed live | — |
| Privacy statements | **PASS** (builder) | stale phrases removed and tested; typed questions and masked rows disclosed | — |
| Live sign-in (Supabase) | **UNTESTED** | no live run this session | Yes |
| Real AI provider (Groq) | **UNTESTED** | fake models only; the 3-request probe awaits the owner's yes; free plan ≈1 request/min (decision 2026-10-12) | Yes: plan upgrade plus probe |
| Spending limits | **PASS in tests** | ledger reserve/settle tests; real prices unverified (`GAMBIT_AI_PRICE_*` third-party figures) | Verify against the first invoice |
| Persistent server startup | **UNTESTED** | `scripts/run_live.ps1` exists; one process required (memory state) | Yes: rehearse a restart |
| Monitoring and health | **FAIL** | no health route (`/healthz` 404); logs only to the console | Yes: a minimal health check and error log |
| Backup and restore | **FAIL** (none) | no procedure for the 7 SQLite stores | Yes: synthetic backup/restore rehearsal |
| Deletion | **PARTIAL** | per-report deletion tested; account-wide purge by request only, no runbook | Yes: runbook plus synthetic rehearsal |
| Rollback | **FAIL** | the milestone is uncommitted; no deploy/rollback procedure | Yes: commit, tag, snapshot (owner) |
| Desktop/mobile critical flow | **PASS** (builder, browser) | upload → check → AI check → save → reopen → chat at 1280 and 375; no page overflow; synthetic DBs | — |

## What must pass before inviting users (recommended gate)

1. The owner approves and commits this milestone; an independent verifier re-runs the suites and the benchmark on that
   commit.
2. D11 (saved check status): the owner chooses the storage; then build it test first.
3. The real-provider smoke under an approved ceiling, including the 3-request Groq probe, and a paid Groq plan for more
   than one user at a time.
4. A live sign-in check on the deployed process, plus a restart rehearsal (held uploads lost on restart, as stated).
5. Operations minimum: a health route, a persistent error log without financial content, a backup/restore and deletion
   rehearsal with synthetic data, and a rollback procedure.
6. Sol: either keep the widget guide-only and remove "Ask the AI" until Task 9, or finish Task 9 with D12 binding.
7. Pilot: a few invited owners with exports, and their first results independently re-checked by hand.

**Recommendation:** the numerical core is ready for a small invited pilot **after gates 1-5**. Gate 6 can be met by
hiding the Sol AI button. More dashboard features should wait.

## 2026-10-14 continuation: current local status

This addendum supersedes the chat, Sol and intake rows above for the uncommitted checkout on base `bd9c064`. The older numbers and launch recommendation describe the prior accuracy milestone. No new live deployment occurred.

| Area | Current evidence | Launch status |
|---|---|---|
| Follow-up calculations | Shared reference-bound Decimal calculations now produce sums, changes, averages and ratios/percentages with formulas and cited source figures. Same-period/currency, missing amount, overlap and denominator guards have regressions; 9 targeted mutations caught. | **Local pass, live model untested** |
| Chat claims and Sol | Report chat and Sol now check metric, period, direction, sign and currency binding. One Sol widget is in both public and private page bases; explicit AI consent and source working passed synthetic browser checks at 1280 and 375. Word-based semantic checks have known limits. | **Local pass, live model untested** |
| Independent checks | Python 3.13: 4,293 passed, 1 skipped after the transaction-list refusal review; Node: 14/14 and benchmark: 32/32 tests covering the earlier 31 cases and 122 keyed figures from the prior chat/Sol verification; `git diff --check` clean. The current review did not rerun browser, Node, benchmark or mutation checks because this slice changed only deterministic Python upload classification and route guards. | **Pass for these local tests** |
| Import accuracy on common exports | The latest offline [21-export intake survey](intake-survey.md) still saves 10/21 without help. Failed/declined payments and explicit refunds are repaired; unfamiliar sales headings receive owner-confirmed deterministic suggestions. High-confidence expense, PayPal and bank transaction lists are now refused clearly instead of entering P&L category questions. Weakly labeled transaction lists may still reach the checker by design. Empty saved P&Ls and balance-sheet interpretation remain open. | **Block invited pilot until empty reports are prevented and the remaining saved-report errors are repaired** |

The current pilot gate is to resolve the remaining intake failures with independent keys and actual upload/save/reopen checks, then complete D11 saved provenance, live auth/provider/spending checks and the operations minimum above. The 12-period P&L limit and volume/mix unit policy also need a clear pilot decision. A finite passing benchmark does not establish 100% correctness for unfamiliar files.

- Auto-save gate (2026-10-16): auto-save is verified on synthetic files only (benchmark 31/31 both modes); run the owner's real exports through it and the live Groq suggestion before inviting anyone.

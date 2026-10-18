# Status (update on "wrap up")

> **LATEST (2026-10-18, night): always-on hosting prepared (side session, branch `feat/always-on-hosting` from 4a1e916, uncommitted).** Owner approved AWS Lightsail 1 GB Oregon. Added `Dockerfile`, `deploy/` (compose, tunnel config, env.example, backup cron), `/healthz`, `gambit.backup`, privacy wording, guide `docs/deploy-lightsail.md`. Suite 5,116 passed + 1 skip. Image not built here (no Docker on the PC); /healthz and backup checked on real Waitress. Next: owner commits, then follows the guide (server, tunnel solwise-aws, rehearsal on test.solwise.org, switch).

> **LATEST (2026-10-18, later): landing page revamp.** `/` is now a dark editorial page (framed monochrome photo hero, mono labels, blue highlighter, stage band, numbered file list, honest labels, waitlist with giant wordmark). New `static/landing.css`, scoped to `body.pub-landing`; hero/nav stay dark, the rest follows the theme. Two landing tests updated for the new headline and classes. Checked 1440/375, light and dark. Committed; not pushed.
> **LATEST (2026-10-17, late): canceled orders no longer depend on the AI** (status column found from its values). Suite 5,008 + 1 skip. Committed 5aef8bc, pushed to both remotes, solwise.org restarted on 5aef8bc; the owner's $7,450.22 report is wrong and should be replaced.
> **LATEST (2026-10-17, night): AI second check now automatic on auto-save** (report says 'Checked by Python and by AI'; a concern stops the save). Suite 5,005 + 1 skip. Committed bdaaeea, pushed to both remotes; solwise.org restarted on bdaaeea.
> **LATEST (2026-10-17, evening): unchecked AI column readings now saved with 'Keep this reading'** (owner's order history: 190 sales, $6,343.46, no typing; all 3 outside files auto-save). Suite 5,002 + 1 skip. Committed 20ea331, pushed to both remotes; solwise.org restarted on 20ea331.
> **LATEST (2026-10-17, later): AI column auto-fill hardened with 3 outside files** (`samples/external_test/`): 2 saved with no input, the payouts file pre-filled for one confirm. Fixes: core-of-answer retry, prompt (fees/payouts, any language, lone total = amount), small-model fallback when busy, decimal commas. Suite 5,001 + 1 skip. Committed fc22da7, pushed to both remotes; solwise.org restarted on fc22da7.
> **LATEST (2026-10-17): "columns still do not work" fixed.** A sales file whose headings name nothing known was read as a P&L, so the AI column suggestion never ran; now dated rows with an amount are tried as sales (`sales_flow.looks_like_sales_rows`). Column suggestion moved to Groq `gpt-oss-120b` (real run: odd-headings sample saved, ledger row settled). solwise.org was down (530); restarted on 4dd858d (app and tunnel in Terminal-panel tabs).
> **LATEST (2026-10-16 evening): dashboard re-review fixes committed and pushed (9bcd171, Solwise-V2 and Solwise-V1); full suite 4,992 passed + 1 skip, Node 16/16; solwise.org live on 9bcd171 (app in Terminal tab on port 5000, tunnel in another; both stop if the desktop app closes; `scripts/run_live.ps1` needs `-ExecutionPolicy Bypass`; an unrelated `python app.py` sits on port 8000). Owner confirmed the real Groq run of the automatic column suggestion works. Re-review fixed 6 of 7 (the 7th, private helper imports, matches areas.py). Next: stock browser pass at 375/1280; balance sheet, cash flow and stock tabs; owner OK on the `02 Decisions.md` deviations.**
> **CURRENT (read this first), 2026-10-16:** branch `feat/sol-everywhere-dashboard`; latest commits: zero-input import (`197a378`, `76d6f9f`), post-login UI polish (`c646852`), stock report (`9187e40`), then a code clean-up. Nothing is pushed; solwise.org still runs `d2e8409`. Full suite 4,964 passed + 1 skip; Node 10; accuracy benchmark 31/31 with auto-save off and on. Next: owner reviews and pushes; restart solwise.org; real Groq run of the automatic column suggestion; browser pass of the stock pages. Sections below are newest first; their commit notes are as of when each was written.
## Dashboard tab (2026-10-16, Claude; plan `docs/superpowers/plans/2026-10-16-dashboard-tab.md`; committed 08f557a)
- `/dashboard`: 7 tabs (Overview, Revenue, Marketing, Customers, Efficiency, Busy times, Pricing), "You're looking at" callout, Back/Next, arrow keys; overview = Home's tiles + "Waiting for a file" + the largest finding; revenue line chart with a figures table; word guide on every tab. `/areas` redirects; sidebar, Home area tiles (open their tab) and all links now say Dashboard.
- Findings ranked by the engine's own amount; word guide now built from every finding (was top 3).
- Verified: full suite 4,987 passed + 1 skip; Node 16/16 (`node --test tests/js/*.cjs`); mutations 5/6 caught (survivor equivalent: app-wide no-store); browser 375 light, 1280 light/dark, no sideways scroll, console clean.
- Not done: push; no independent reviewer yet; balance sheet, cash flow and stock are not tabs; the deviations in `02 Decisions.md` need the owner's OK.
## Stock report (2026-10-16, Claude side session; design `.kiro/specs/solwise-stock-report/design.md`, owner approved A-D; committed 9187e40)
- Built: `crm_import/stock.py` (reader + analysis), kind `stock` in `documents.db` v3 / `sources.db` v2 (in-place upgrade), flow in `docs_flow`, auto-save, strip assumptions (repeated lines, two-way dates, currency), second check facts + cross-check, privacy and /files text. Tests: `test_stock.py`, `test_stock_storage.py`, `test_stock_web.py`.
- Real file (isolated store) saves with no question: value 177,015.20 (16 of 20 lines), 1 below reorder, 1 negative, 6 stale counts, 3 two-way dates unknown, repeat counted once, total row is #VALUE!. Full suite 4,962 passed + 1 skip; reader mutations 12/12 caught.
- Not done: browser pass at 375/1280; cell comments in the workbook (e.g. "recounted 61") are not read; stock not on `/areas`.

## Post-login UI polish for the MVP (2026-10-16, Claude; owner: "make the post-login process beautiful", for a VC pitch)
- Home: a new account sees one drop zone beside a 3-step "how it works"; a returning one sees "Your business at a glance" first (`web/home_glance.py`: net sales with monthly bars, net revenue + gross margin, equity, open pipeline; each links to its report, read from saved reports only, a failing source is skipped). Files list with kind badges and readable titles ("Profit and loss · saved 12 Oct 2026"), six areas with icons, help as a footer.
- Upload card is a drop zone (`_upload_card.html`, `gambit.js` data-dropzone): dropping or choosing files sends them when auto-save is on; limits and business name folded away.
- Sales overview: totals as a figure grid (net sales first), ranked months/items/customers with bars. P&L report: the Summary figures come first, "Not available" tiles muted, method note under them.
- Round 2 (same day): one shared polish layer at the end of `static/guided.css` (tiles with a top accent and numbers sized to the tile, findings, question panels, six-areas figures as label over value); sales check page asks its questions straight under the status card, done steps folded, privacy note folded; "1 row has a negative amount" grammar; areas page no longer says "Unnamed business".
- Verified: full suite 4,964 passed + 1 skip; Node 10; browser 1280/375, light and dark (Home, check, P&L, sales, balance, pipeline, cash flow, six areas), isolated stores. Committed c646852.

## Real-file pass: HubSpot, Targets, Sales Orders, Stock (2026-10-16, Claude; owner's 4 real files, run in isolated stores only)
- Cause of the "Python is correct but nothing happens" loop: with a Groq key the save was blocked until the AI check ran, and no button saved without it. Now the AI check is optional ("Python check only"). Check pages no longer say to run it first.
- HubSpot deals and the Targets workbook now save with no question (currency shown as a changeable assumption). Sales Orders asks one question (13 negative rows, no refund marker); `27-Feb-26` dates now read (14 rows left out -> 2: month-first `07/29/2026` in a day-first file, listed). The "Pivot (old)" sheet is no longer a second file.
- Stock Report: now reads (see the Stock report section above).
- Verified: full suite 4,919 passed + 1 skip; Node 10; benchmark 31/31 auto off and on. Not verified: real Groq run, solwise.org (still d2e8409), a month-first date in a mostly day-first file. All uncommitted.

## Zero-input import (2026-10-16, Claude; spec `.kiro/specs/solwise-zero-input-import/`; Tasks 1-13, Codex-assisted; committed 197a378 and 76d6f9f)
- Built: proof of a column matching, sales defaults, `auto_read`, `sources.db` (`sources_store.py`), auto-save (`web/auto_save.py`), "How we read your file" strip + change-and-recalculate (`web/source_routes.py`, `_read_strip.html`), batch/multi-sheet upload, one question card (overlap, rival amounts).
- Verified: full suite 4,901 passed + 1 skip; Node 10; benchmark 31/31 auto-save off and on (17 cases straight to a report); mutations 5/5 (`auto_on`, open concerns, contact blanking, any-value change, confirm card); all 7 owner files land on a report with no extra tap, both keyed files show 81,557.95; browser 1280/375 on a balance sheet (units change recalculates to 80,000,000).
- Fixed on review: 404 page crashed in the new context processor; "N things to confirm" count and plural; refused amount change left a held upload.
- Not verified: live Groq run of the automatic suggestion; solwise.org not restarted; summary-sheet cross-check deferred; a hand-saved balance sheet has no source row.
- Next: owner reviews and commits; then D11 and the ops minimum.

## Messy sales + P&L import repair (2026-10-15, Codex work from the OneDrive copy, committed d2e8409, pushed to Solwise-V2)
- Shopify orders grouped so a repeated order total is counted once; refunds/cancellations/currency conflicts handled explicitly; Q3 totals only from complete months; contra-revenue and margins no longer inherit revenue; new cleaned-data view (`web/cleaned_data.py`).
- Verified in this checkout (Claude): full suite 4,646 passed + 1 skip, Node 10, mutations 5/5 (`tests/probe_beta_ingestion_mutations.py`).
- Real routes, 12 owner/sample files vs the commit before: Shopify sample now saves (was blocked); the other 11 unchanged (5 save, 6 ask real questions: file kind, date order, negatives). solwise.org already runs d2e8409 (started 17:22, static files match this checkout).
- Open: original 655-order Shopify/Cedar export is not on this PC, so Codex's NO-GO stands. S045 units decision still needs the owner.
- Next: owner supplies the Cedar export + expected totals; test it through the real routes.

## Beta blockers fixed and live (2026-10-15, Claude; commits b890ae0, c154c38, 018e122, bfbc7fe on Solwise-V2)
- Done: check-page UX (required questions + why, back to upload, replace file); signup "Request blocked" (token cookie now lasts; expired forms shown again); Back-to-report breadcrumbs + clearer report choices; email links use GAMBIT_PUBLIC_URL; CSP + security headers.
- Supabase (owner): Site URL https://solwise.org, Redirect URLs added, Gmail SMTP, email limit 30/h. Signup -> email -> confirm -> sign in verified live 22:19 UTC.
- Virus notification: investigated, not from Solwise (no push/SW code, live = repo); owner confirmed it was not real.
- Half done: Cloudflare dashboard checks; testers with old 127.0.0.1 links should sign in or resend; guest uploads not built (owner decision).
- Risk: live app runs only while its PowerShell window is open (one died on its own today). Next: owner's phone tests of upload/report on solwise.org.

## Sales recognition fix (2026-10-15, Claude; owner's live test file, committed 0e89db0, pushed to Solwise-V2)
- Ordinary e-commerce export (1,513 rows) now reads with no questions: currency marks stripped from headings ("Net Sales ($)"), Refunds/Net Revenue/Customer ID known, Product wins over SKU; no false "N rows have no amount" when the amount column is just unmatched.
- New: two headings for one money/date/status role -> one question offering only those columns; a row identical to an earlier row is asked about (once/each). Check page: "What Solwise reads" list, column table + preview folded, Sol static at page end on phones.
- Verified: 4,567 passed + 1 skip, Node 10, mutations 10/10, browser 375/1280 end to end ($81,557.95 matches independent key). solwise.org restarted on it.
- Half done: owner's phone test on the live site (results pending). Stray branch on Solwise-V1 to delete (harmless). SKU not stored (needs schema).
- Next: owner's live test results, then fix anything found.

## Accuracy milestone (2026-10-13, Claude; owner request via BUSINESS-THREAD S019; now in git)
- Independent benchmark: `tests/accuracy_cases.py` (hand keys, no gambit import) + `tests/test_accuracy_benchmark.py` drive 31 synthetic cases through the real routes (upload, answers, save, reopen, restart, chat, PDF). Run `python scripts/accuracy_benchmark.py`; results in `docs/accuracy/results.md`. 31/31, 122 keyed figures.
- Fixed (test-first, mutations 22/22 caught): pricing "unchanged" after cumulative drift; 1%-more cost claim; rejected AI concerns shown as agreement (new `incomplete`); follow-up re-adding sales after opt-out; chat numbers bound to metric/period/direction/sign (`chat.bound`); stale privacy/check promises + idle-server upload sweeper; found by benchmark: sales mixed-currency column added up, positive refunds added to sales, unbalanced balance sheet still showing ratios/verdicts, PDF year swap accepted.
- Builder results: full suite 4,189 passed, 1 skipped; Node 10; browser 1280/375 with synthetic DBs (upload -> check -> AI check -> save -> chat; unbalanced balance sheet). Verifier agent: see 04 Agent Community.
- Open: D11 saved check status for P&L/sales (needs storage, owner); Sol checker still membership-only; /help "Ask the AI" always 403 consent_needed (Task 9); live auth/Groq, health, backup/restore, deletion runbook, rollback untested. Gates: `docs/accuracy/launch-readiness.md`.
- Next: owner reviews and commits; then D11 decision, Groq probe, ops minimum before inviting anyone.

## Help & FAQ + Sol the helper (2026-10-13, Claude; owner asked for it)
- `/help`: FAQ (16 questions) + word guide (the glossary rewritten in simple, friendly words, grouped), searchable. Sol, a floating sun-face widget on /help and /areas (`_sol_widget.html`, `sol.js`, `sol.css`): free answers from the fixed guide via `/help/search` (`insights/help_content.py`, no AI, no credit); an optional "Ask the AI (uses 1 credit)" button posts to `/help/ask` (`insights/help_bot.py`, signed-in only, guide-only, numbers checked, purpose `help_bot`). The six-areas word list is now a folded section linking to Help.
- Also today: info pages (/files, /about, /privacy, /help) use the app layout with the sidebar when signed in; static CSS/JS links carry a version so browsers never keep old styles; the check-page 500 on a live server (second-check switch read a None environment) is fixed; Waitress needs `waitress_options` to trust the tunnel headers.
- Verified: full suite 3,997 passed + 1 skip, Node 10, mutations on help search/bot 6 of 6 caught. NOT verified: Sol in a real browser (screenshots time out here; `sol.js` has no JS unit test), real Groq run of the help bot.
- Git: first commit `520b5e4` is on GitHub (aJorge2002/Solwise-V1); everything after it was uncommitted at the time (all in git now).

## Home page, step 2 of 2 (2026-10-13, Claude)
- `/financials` is now **My files and reports**: one list of every file and report (held files first), a "What this page is / What to do next" box (`_guide.html` macro), no second upload form (it stays only for a business-linked page or a refused upload). The six-areas page has the same box; "Dashboard" wording became "Home"; the About page no longer says it is not deployed. Suite 3,974 passed.
- Lost on purpose: the old list's "for <business>" label on a report (business linking is paused). Not done: mutation checks and a screenshot pass for step 2; guide boxes on the check and report pages (they already have steppers and next-step cards).

## Home page + navigation, step 1 of 2 (2026-10-13, Claude; owner approved the design)
- `/workspace` is now **Home** and is where sign-in lands (login default was /account): progress steps (Upload, Check, Save, Explore), one "Your next step" card, upload box, one "Your files" list (held files first, then every saved report kind, readable titles), six-area tiles with what unlocks each, a help box. View-model `web/home_page.py` (pure), `HeldUploads.pending(owner)`, `static/home.css`. Sidebar: Home, My files and reports, Your six areas, What can I upload?, Data & attribution; "Find your business" hidden while paused (no "Soon" tag).
- Step 2 DONE the same day (below). Old note: `/financials` had its own upload form and old list (turn it into "My files and reports"), a "what this page is" line and next-step button on the other pages, the stale About text ("not deployed publicly"), plain-language notes on the six-areas page. Not yet put live; not committed.
- Found: my demo launchers wrote fake-owner rows into the real `balance.db`/`documents.db` in the app-data folder (owner `id-tester@test.co`); deleted them. Set GAMBIT_BALANCE_DB_PATH / GAMBIT_DOCUMENTS_DB_PATH in launchers.

## Waitress + live restart (2026-10-13, Claude; owner said yes)
- `python run.py` now serves with Waitress (8 threads, 127.0.0.1, 64 MB body cap); `GAMBIT_SERVER=dev` or a missing Waitress falls back to Flask's dev server. `waitress==3.0.2` in pyproject. solwise.org restarted on the new code (all of today's work incl. wide cash flow); it runs as a background task of the session, so use `scripts/run_live.ps1` in its own window for a lasting setup. Suite 3,962 passed.

## Harbor sample files + real-AI fixes (2026-10-13, Claude)
- Learned from the owner's 3 Fictional Harbor files (copied to `tests/fixtures/harbor/`). New **cash flow** document type (`crm_import/cashflow.py`, kind `cashflow` in documents.db, schema v2 with an in-place upgrade): opening + movements vs closing per month, month-to-month chain, blank = unknown, other currency left out, per-row units applied and said, duplicate row counted once, bad month (2026-13) left out. Two-layer check, report page with a card per month.
- Balance sheet with a Type column and no headings: placed from subtotal rows, Type column and plain names (disclosed, checked vs the sheet's totals) so 13 questions became 1 (units). P&L: "dollars/thousands" unit words read, payment-processing fees are an operating expense, repeated row errors are grouped into one line.
- Real Groq runs (about 10 requests): Groq's free plan refuses requests over ~3,500 tokens, so the AI view is now trimmed to fit (`Facts.fitted`, limit 3,400) and the AI is told what it cannot see, the date order chosen and what Python recalculates. All 6 owner files now run; remaining AI concern is a real one (targets Rep 6: sheet's 0.03 vs 0.5319).
- Not done: 2 unexplained 404s in the first real run (not reproducible); solwise.org not restarted; saved P&L/sales "checked by" label still has no storage.

## CRM pipeline + targets/commission documents (2026-10-13, Claude; owner approved: own pages beside sales, staff names kept for the owner only with notes dropped and [Rep n] for the AI, new `documents.db`)
- Two new document types, detected by headings (`crm_import/detect.py`): HubSpot-style deals export and a targets/commission sheet (xlsx 2nd sheet = accelerator tiers). Pure readers+analysis in `src/gambit/crm_import/`, flow `web/docs_flow.py`, store `documents_store.py` (`GAMBIT_DOCUMENTS_DB_PATH`), check page `check_docs.html`, report `document_report.html`, cards on `/areas` and the dashboard. Never added to sales or profit.
- Rules kept: blank/"tbc" amount = unknown, "0" = zero, "25k" read as 25,000 and disclosed, a date readable two ways is unknown until the owner picks an order, probability "1" unknown, owner spellings merged only when unambiguous (disclosed). Targets: Notes and Start date columns never read; the sheet's own percentages, commission, adjustments and team total row are re-calculated and differences flagged (real file: team target 550,000 short; 3 stated -450 adjustments not in commission).
- Both get the two-layer check (`review/crm.py`: facts masked to [Rep n] / [deal] [company] [owner]; independent cross-checks). Mutations: 11 of 12 caught (the 12th is an equivalent mutant: double guard). Real files run end to end: all four (targets, sales orders, HubSpot, messy P&L) reach a saved report. Full suite 3,92x passed + 1 skip; Node 10.
- NOT done: real Groq run (D-D), solwise.org restart, the saved P&L/sales reports still have no place for the "checked by" label. The owner's real files are NOT in the repo (synthetic fixtures in `tests/crm_support.py` mirror their mess).
## Two-layer check + multi-file upload (2026-10-13, Claude; design `.kiro/specs/solwise-two-layer-check/design.md`, D-A to D-C approved)
- Every P&L, sales and balance sheet file (incl. PDFs after they are read) is checked twice: layer 1 Python (importers/engines + an independent cross-check in `review/crosscheck.py`) and layer 2 AI (`review/ai_review.py`, 1 credit per file, masked source rows, concerns only from a closed list with ids that were sent, numbers checked). Any open concern blocks saving until the owner decides ("Python is right") or fixes and re-runs; a changed file/answer makes the AI check stale. AI off or failed -> save as "Python check only".
- Up to 5 files per upload (40 MB total); one batch page `/financials/batch/<id>` with both checks per file and one tick for the batch; an identical file twice in a batch is flagged. Each file is saved on its own.
- Server switch `GAMBIT_SECOND_CHECK=off` (default on); tests that predate the layer have it off via `AUTH_ENV`. Mutations M1-M12 caught. Full suite 3,87x passed + 1 skip; Node 10.
- NOT done / limits: the "Checked by Python and by AI" label is stored only on balance sheet reports; saved P&L and sales reports have no place for it without new storage (needs the owner's go). No real Groq run (D-D). Large sales files send a sample to the AI (Python checks every row).
## PDF upload + accepted-files page (2026-10-13, Claude; design `.kiro/specs/solwise-pdf-upload/design.md`, D-P1 to D-P3 approved)
- Text PDFs of a P&L or balance sheet: upload -> masked text shown ("Check what will be sent") -> tick -> ONE metered Groq request (2 credits) proposes rows -> code keeps a row only if label (whole words) and amount (whole figure) are on the cited page/line -> rebuilt CSV goes through the existing P&L / balance pipelines -> check page banner shows page/line per figure. `src/gambit/pdf_import/`, `web/pdf_flow.py`, dependency `pypdf==6.20.1`. Sales PDFs, scans, encrypted, >20 pages, >10 MB refused.
- Public `/files` page lists accepted documents, formats, limits and what is refused; linked from the upload card and every refusal.
- Mutations M1-M8 all caught (one real gap found and closed: a missing figure must stay blank, test added). Bug found by tests: an amount of "1" matched inside "100,000"; now whole-figure matching. Full suite 3,82x passed.
- NOT done: real Groq run on a PDF (D-P4, needs the owner's yes; fake model only so far), OCR for scans, solwise.org restart. Real PDFs from real software may extract in a different line order than the hand-built test PDFs.
## Guided upload G1-G4 + upload fixes (2026-10-13, Claude; plan `.kiro/specs/solwise-guided-upload/plan.md`)
- G1: sales check page shows "Before you can analyse, in this order" (`web/check_steps.py`); the button note names the real next step. G2: every refused upload lists "What you can do". `.tsv` accepted; `.txt`/no extension stay refused (upload hardening tests). Empty "Save answers" now says so (was a silent reload loop).
- G4 (BS-2): balance sheets upload -> `/financials/check/<id>` (balance page) -> saved report `/financials/balance/<id>` (`web/balance_flow.py`, `balance_store.py` = `balance.db`, `GAMBIT_BALANCE_DB_PATH`); simplified storage (one write-once JSON table, owner-scoped), not the 7-table design. Browser 1280/375: Xero fixture matches the owner's key.
- G3: "Ask for help" (`insights/upload_help.py`): fact sheet only (headings, counts, fixed step text), closed list of next steps, numbers checked, 1 credit. Tested with a fake model; NOT run against real Groq (needs the owner's yes). Mutation checks for G1-G4 not run. Full suite 3,756 passed + 1 skip; Node 10. solwise.org not restarted.
## Balance sheet BS-1: pure engine + importer (2026-10-13, Claude; spec + plan in `.kiro/specs/solwise-balance-sheet/`)
- `src/gambit/balance/` (model, reader, engine, findings, api): reads the owner's 3 fixtures (Xero-, QuickBooks-, Sage-style, `tests/fixtures/balance_sheet/`) and reproduces every figure in the owner's key exactly; offline, no AI, `books*` untouched.
- Rules proven by tests: blank = unknown (Sage Sep other current assets), never solved from the equation; printed totals checked not trusted; memo/page/repeated-header rows excluded and listed; carry-forward row collapsed (both sources kept); restricted cash separate; unbalanced by 1 cent blocks.
- 42 new tests (`test_balance_reader/engine/api.py`); mutations M1-M9 all caught. Found by the fixtures: the shared grid guessed a comma delimiter for the Sage file (fallback added in `balance/reader.py`, `books_import` unchanged).
- NOT done (BS-2, needs the owner's go): `balance.db`, upload kind on the check page, report page, glossary, privacy line, browser pass. Fixtures are simulated, not genuine vendor exports.
- Chat (D4) still unverified; see below.

## D4 grounded AI chat about one report (2026-10-12; Kiro stopped mid-build, Claude takes over; spec `.kiro/specs/solwise-ai-chat/`, all 13 decisions approved)
- VERIFIED 2026-10-13 (Claude), fake model only: full suite 3,710 passed + 1 skip, Node 10; browser pass at 1280 and 375 (scripted fake model, temp DBs, fake sign-in): starters exact, answer with "Possible reason, not proven", Figures used, uncertainty, next step; fake 429 shows "busy ... Nothing was charged" with the typed question kept; injection question gets exactly "I can only answer from this report."; Clear conversation works; no page overflow. Mutations M1-M7 are in `.agents/tasks/solwise-ai-chat/progress.md` (the agent's own record; not re-run by Claude).
- Bug found and fixed: at 375 px the "Figures used" table broke words letter by letter (`overflow-wrap: anywhere` inherited); now scrolls sideways (`tests/test_chat_figures_layout.py`). Minor, not fixed: two disclosure toggles are 39 px tall (< 44 px).
- Still NOT done: real Groq run (task 19, needs the owner's yes; free plan ~1 request/min), solwise.org restart so the chat shows, keyboard-only check.
- Intended design: "Ask about this report" panel under the Summary on `/financials/reports/<id>` (plain form, post, redirect, get; 3 starters from the findings; one consent tick per conversation; no new JavaScript).
- Code picks the figures per question (`insights/chat.py`, <= 3,400 estimated input tokens, 2,000 output); sentences that do not match what they cite are dropped; refusal is fixed text ("I can only answer from this report.").
- One ledger reservation per message (`financial_chat`, 1 credit, shared 20-credit allowance); HTTP 429 -> "busy, try again in a minute", never retried; 20/hour, 60/day, one at a time (`web/chat_limits.py`).
- `chat.db` (`insights/chat_store.py`, `GAMBIT_CHAT_DB_PATH`): last 20 messages per report, owner-only, deleted with the report or "Clear conversation"; identical repeat = saved answer. Privacy page text added.
- Real Groq run (task 19): not run, script not found, needs the owner's yes. solwise.org not restarted.

## V1 foundation 2A (2026-10-12, Kiro)
- Every report finding (and `/areas` P&L finding) shows finding / evidence / business impact / next action / uncertainty; money impact only from an existing engine metric, else "not known from this file"; next actions are checks.
- Fixed plain-English glossary (`insights/glossary.py`, 27 terms): tap/click/keyboard `<details>` + hover, "What these words mean" list on the report and `/areas`.
- Evidence names the owner's cells (`cell B2`, "row N of your file", "your line id X", declared zeros) via the new read-only `BooksService.line_sources` (owner-approved); no `csv:row` on report or `/areas`.
- Owner fixtures end to end through the real routes; headless Edge at 1280 and 375, no overflow. Mutations M1-M6 caught. Readiness: `.kiro/specs/solwise-v1-foundation/readiness.md`.
- solwise.org needs a restart to pick this up (not done).
- Privacy page live at solwise.org/privacy (2026-10-12). Still open before inviting testers: Waitress, Groq plan; D1-D4 await decisions.

## Upload intelligence + UX fix (2026-10-12)
- Owner's 7 UK files: management accounts (3 questions, £, real AI explanation $0.0005) and sales orders (2 answers, £) analyse; the other 5 are refused by name. Fixtures `tests/fixtures/books/owner/uk_*`. Open: Groq free plan ~1 explanation/min; findings' evidence still shows converted-file row refs.
- Monthly coffee table (`tests/fixtures/books/owner/coffee_monthly_pl.csv`): was rejected; now 1 question (units), 12 months, revenue $639,190, costs $517,368, net profit $121,822, no false mismatches; report says "12 months, January to December 2025".
- Owner's clean P&L: 2 questions (units, calendar years) instead of 15, reconciles exactly. Messy copy: 2 questions, duplicates and unknown lines settled from the totals, FY25 operating figures Not available (blank cell).
- Check page redesigned (status, one question at a time, plain problems, technical details folded); report opens with "Your financial report is ready". Fixtures `tests/fixtures/books/owner/`; tests `test_books_import_owner_statements.py` (35), `test_owner_statements_web.py` (4).
- solwise.org live from this PC through the named Cloudflare tunnel (`scripts/run_live.ps1`); Waitress and the privacy page still awaiting the owner's yes.

## M8 six-area page + launch gate A/B (2026-10-12, Claude took over from Kiro)
- `/areas`: top findings + six cards (Ready / Partly / Needs a file) from the latest P&L and sales upload; links from the sidebar, dashboard, report and sales overview. 19 tests, 4 mutations caught; browser 375 and 1280, no overflow.
- Launch gate A (sessions survive restarts, production cookies) and B (upload limit, paid routes closed while paused, isolation tests) done. Skipped by the owner: Delete my data. Moved to right before beta: privacy page, hosting prep.
- M9.1 Retention done: `/areas/retention` (status, who to contact first, new vs returning by month, monthly groups); spec `.kiro/specs/solwise-retention-pricing/design.md`. 15 tests, 5 mutations caught; browser 375 with a synthetic 6-month cafe.
- M9.2 Pricing done: `/areas/pricing` (ideas worth testing, why sales changed, price changes and what followed, price history, discounts, 1% arithmetic). 18 tests, 6 mutations caught; browser 375. Sample: `samples/cafe_sales_6_months_synthetic.csv`.
- Next: owner user testing (bugs fixed as found), then privacy page + hosting prep right before the beta.

## Importer: owner's own P&L file (2026-10-12)
- Fiscal-year headings with an end date, descriptive constant columns and a Unit column now read; the owner's file reaches the report (2 category questions: marketing and G&A expense).
- Next: launch-gate fixes (Kiro prompt), then M8.

## M11 Excel uploads + real AI tests (2026-10-12)
- .xlsx P&L and sales files (standard library reader; first readable sheet, owner can pick another); macros, .xls, .ods refused.
- Real Groq column suggestion, 3 runs, $0.00053 total: unsure / 10 of 10 right / 7 of 9 (wrong amount caught by the checks, address dropped).
- Fixed after run 1: partial suggestions offered (marked not sure); the AI is told what each field means.

## M6 Sales import + M5.3 sign-in polish (2026-10-12)
- Sales CSVs (Square, Toast, QuickBooks sales reports recognised; any other matched by hand or with an AI suggestion) -> sales check page -> sales.db -> sales overview; delete names or the upload.
- Customer names kept (deletable), contacts never stored, no text cell ever sent to AI; overlaps asked, duplicates recognised.
- Sign-in: resend confirmation, links return to the address in use, confirmed/expired page, forgot/reset password.
- Done by the owner 2026-10-12: Supabase Redirect URLs added (`http://127.0.0.1:5000/**`, `https://*.trycloudflare.com/**`); "Confirm email" back on.
- Not done: Clover/Xero layouts (no real samples), real Groq column suggestion, sales label not stored.

## M5.2 Effortless upload from the dashboard (2026-10-11, accepted by the owner)
- Dashboard -> Check your data -> report, file attached once (held in memory, 15 min, owner only). Units, questions and line changes on one page; answers can be changed; engine refusals shown on the check page with the owner's own cell refs.
- Search paused ("Soon"); sidebar Dashboard / Your analyses / Find your business / Data / Account; home buttons "Upload your statement"; home photos restored (owner's request).
- Old one-step and re-attach tests rewritten for the held flow (clarification, security, M3.2D); 4 bugs found and fixed with tests (see progress.md). Mutations M1-M6 caught.
- 3,048 Python passed + 1 opt-in skip; Node 10. Browser (fake sign-in, synthetic files) at 1280 and 375: full flow incl. an engine refusal fixed on the page.
- Next: owner review of M5.2, then M6 sales import (`.kiro/specs/solwise-sales-import/plan.md`, tasks 1-8 first).

## M5.1 Solwise declutter and rebrand (2026-10-11, done by Kiro, accepted by the owner)
- Visible brand is Solwise (templates and user-facing Python strings); code, env vars, data folder, asset and storage names keep `gambit`.
- Analyst, Apple, questionnaire, owner-flow, company and deep-search pages are unlinked, not removed; they still work by address.
- Text-first home page (owner's headline, one button, a sample finding); sidebar trimmed to the one flow.
- Guard tests: `tests/test_solwise_declutter.py` (35). Full suite 2,958 passed + 1 skip; Node 10 (verified independently).
- Waived by the owner: the M5.1 mutation table and browser pass (M5.2 changes the same pages and runs its own).
- Spec: `.kiro/specs/solwise-declutter/`. Kiro's gate review: `.agents/tasks/solwise-declutter-m5-1/review.md`.

**Date:** 2026-10-11. **Checkpoint:** M1.1-M1.4 (name, ZIP/radius, service categories, ranking/suggestions) committed locally as `cf4459e` on `feat/v1-integration`, not pushed (its commit message says 328 new tests; the correct number is 344). **Branch:** `feat/v1-integration` (worktree `gambit-v1-integration`), merge `015bf59` = Phase 2B (`40034fb`) + Phase 3 engine and `books_store` (`6afac3b`). Not pushed. The old branch `feat/ui-redesign` is at `40034fb`.

## Earlier: M2.2B business financial workspace (2026-10-11, written uncommitted, now in git with M2.2A on top of 8bd165e; 2,301 Python passed + 1 opt-in skip; 10 Node tests)
- Workflow: search -> select -> research page -> "Financial analysis" panel (accounts on, real businesses only) -> `GET /financials?business_id=` -> existing strict-CSV upload (hidden `business_id`) -> that owner's workspace linked by `business_ref` (found, or created once on upload) -> existing dashboard, with links back to the business page and research page. No new routes, tables or migration; calculations untouched.
- `business_id` is untrusted: shape-checked, looked up in the LIVE gambit.db, sample/demo rows refused; unknown/malformed = plain 404 and nothing is created. Only the signed-in owner's workspace is ever selected (a forged `business_id`, `workspace_id` or `owner_id` cannot reach anyone else's). Viewing a page never creates a workspace; the first upload does (same as the old default workspace). Standalone `/financials` is unchanged, but its upload now uses the first UNLINKED workspace (it used `workspaces[0]`, which could have become a business workspace); old standalone reports are never auto-attached; the all-analyses list tags business-linked ones; deleting a business report returns to that business.
- Copy states that choosing a business does not show you own it or give access to its private records.
- 33 new tests (`tests/test_business_financials_web.py`): two accounts same business, two businesses one account, forgery, unknown ids, refresh/restart, concurrent uploads (6 simultaneous, one workspace), engine figures equal to standalone. Browser run (fake auth, synthetic data): $104,000.00 net revenue, 30.00% net margin; Bob sees none of Alice's.
- Remaining M2 gaps: no per-business link on the `/businesses` list (entry is the research page only); linking an existing standalone report to a business is not possible by design; no combined research+finance view (M4); flexible CSV import (Kiro's `books_import`) is M3; AI explanation on a business report unchanged and untested here with a real provider.

## Earlier: M2.2A books.db v1 -> v2 migration (2026-10-11, written uncommitted, now in git on top of 8bd165e; 2,268 Python passed + 1 opt-in skip; 10 Node tests)
- `workspaces.business_ref` (nullable) links a financial workspace to a saved business id; `UNIQUE (owner_id, business_ref) WHERE NOT NULL` (one workspace per owner and business; two owners may link the same business); a trigger makes the link permanent. Storage only: NO UI, routes or uploads changed. No new table.
- v1 file -> v2 is automatic on first open: one `BEGIN IMMEDIATE` transaction (version bump inside it; version re-read under the lock), additive, nothing rewritten. A failed step or a mid-upgrade crash leaves the v1 file exactly as it was; a non-v1 file is refused untouched. `schema_v1.sql` stays frozen; `schema_v2.sql` makes fresh files; a test proves migrated == fresh.
- ONE-WAY and no hidden backup (a backup would keep deleted financial data alive): copy `books.db` before first running this version on real data. No real books.db exists on this machine yet (checked; not opened), so the first run creates a fresh v2 file.
- API: `BooksService.find_workspace_for_business(owner, biz_id)` (never creates), `workspace_for_business(owner, biz_id, name)` (get-or-create, safe under concurrent requests); `create_workspace(..., business_ref=None)`; `WorkspaceRecord.business_ref`. The store does NOT check the business exists (gambit.db is another file): M2.2B's web layer must.
- Only existing test changed: `test_books_store.py` pinned `user_version == 1` and 9 triggers; now 2 and 10. 40 new tests in `tests/test_books_migration_v2.py` (synthetic v1 files from the frozen schema with real engine data).
- Next (not started): M2.2B business financial workspace (`/financials?business_id=`, upload into the linked workspace, link from the research page).

## Earlier: M1.6 end-to-end public research verification (2026-10-11, written uncommitted, now in git with M1.5A; 2,228 Python passed + 1 opt-in skip; 10 Node tests)
- Result: PASS for the local V1 checkpoint (mocked providers + scratch-server browser runs). No product code changed; no blocker needed a fix. `tests/test_m1_6_end_to_end.py` (13 tests) covers name, category and ZIP/radius journeys -> choose the right lookalike -> research -> report -> reopen (also after an app restart), failures, and account isolation.
- Traceability is asserted per claim: every observed signal and hypothesis names a page that was read, every quote is on that page, each hypothesis states what is unverified, unknowns include what was not read, and the page says "Preliminary. Not verified." A quote that is not on the page is dropped and never shown.
- Browser (fake providers): name search lists both lookalikes with their own streets; research page is read-only until the click; failure pages say why and show nothing invented; ZIP search lists 0.8/2.5/4.0 mi nearest-first and drops the 40-mile gym; signed-out visitors go to sign-in; Bob sees "Not researched yet" for Alice's report.
- NOT VERIFIED: any real provider (live Overpass, Nominatim ZIP, real Groq, real websites, real Supabase). A real Groq acceptance run needs an approved ceiling.
- RELEASE BLOCKERS for PUBLIC launch (not for local V1): website research has no per-person spend cap (M1.5B); website/discovery caches and the business DB are shared across accounts; token prices and search fee unverified.
- Deferred UX: the search form remembers the last search so typed text appends; a name search then a category search of the same business flags a pending "industry differs" review item (Gym vs Fitness facility).

## Earlier: M1.5A Deep Research cost tracking + security audit (2026-10-11, written uncommitted, now in git on top of c155bcb; 2,210 Python passed + 1 opt-in skip; 10 Node tests)
- Deep Research (both modes) now records every Groq request in the EXISTING `AiLedger` via `insights/metering.py` `RunMeter` (reserve -> settle/fail). No new table, no migration, ledger contract unchanged. One row per provider request, owned by the session account, with `report_id` = the saved report.
- Actual tokens when the provider reports them; otherwise the reserved estimate with `tokens_reported=0`. timeout/network/malformed/interrupted keep the reserved cost (unknown is never 0); provider-rejected (auth etc.) costs 0. One credit per investigation, returned on failure. Search requests add a fee ESTIMATE (`GAMBIT_AI_SEARCH_TOOL_USD`, default $0.005, purpose `deep_research_search+tool_fee_estimated`).
- Behaviour change: Deep Research now ENFORCES the ledger limits (default $0.10/day per person); a limit gives a failed report with stop reason `ai_budget:<scope>` and no provider call.
- UNVERIFIED: token prices (default 75,000/300,000 micro-USD per Mtok) and the search fee come from third-party figures; a search summary quoted gpt-oss-20b at $0.10/$0.50 per Mtok. Check Groq's invoice and set `GAMBIT_AI_PRICE_*` / `GAMBIT_AI_SEARCH_TOOL_USD`.
- `tests/conftest.py` now points the AI and books databases at temp paths for every test. Not metered: website research `/research/<id>` (up to 2 Groq requests, global lock only), and its website/discovery caches are shared across accounts.
- Paid-call safety check (2026-10-11): `tests/test_paid_endpoints_closed.py` proves signed-out visitors cause no Groq call or ledger row from any POST route, accounts-off refuses Deep Research, no key = no paid call, and any new POST route must be gated or reviewed. M1.5B is PAUSED (website research stays unmetered; the local app binds 127.0.0.1 only).
- Next: meter website research (needs a user id passed through `workflow.run_business_research`) and per-account website/discovery caches (needs approval).

## Earlier: M1.4 ranking, de-duplication and suggestions (2026-10-11, committed in cf4459e together with M1.1-M1.3; 2,186 Python passed + 1 opt-in skip; 10 Node tests)
- New `discovery/ranking.py` (provider-independent, works on normalized record dicts) and `discovery/suggestions.py`; `service.run_discovery` now: dedupe -> place against the ZIP circle -> rank -> cap (live only). No scores, ratings or ML.
- Ranking: NAME search = five plain tiers (exact / starts with / contains in order / all words any order / only inside other words), then distance (unknown last), then name, then source id; each row says its tier. SERVICE/CATEGORY search = every returned listing is an equal verified-tag match; ordered by distance, else name, then source id. Same input always gives the same order (shuffle-tested). City-only category results are now alphabetical instead of provider order (3 old tests updated).
- De-duplication: ONLY the same provider listing (same external_id) repeated is collapsed, keeping the most complete copy; the page says "N repeated provider listings were shown once". Same name, same address, or branches are never merged. Rows with no address show "Map position lat, lon" plus their own OSM link so they can be told apart.
- Suggestions on an empty search: did-you-mean service (only from `business_types._HEAD_WORDS`: head word, prefix or 1-2 letter typo; ambiguous words like painter/mechanic/vet are offered, never auto-searched), spelling, larger radius (button, never automatic), another ZIP/city or ZIP+radius, OSM coverage caveat. Buttons start a new explicit search and keep the person's ZIP/radius. Outages, invalid location and unsupported text keep their own messages and get NO suggestions.
- Incomplete results: any live search that gets exactly the provider limit (10, or 60 for a circle) now warns the list may be incomplete; wording no longer says "nearest": "Showing 10 of the 15 listings the provider returned within 10 miles".
- Verified: 76 new tests; real-browser run on fake providers (exact match first though farthest, repeated listing shown once, three same-name cafes distinguishable, full-reply warning, typo -> Search Plumbing button -> results, larger-radius offered not applied (provider search count unchanged), outage shown as outage). NOT verified live.
- Future Google: ranking/dedupe key off source id + name + position only; a Google place_id would slot in as `external_id`. No Google code added.
- Limits / human-review backlog: tier wording and the head-word list need a human pass; no ranking by anything except name tier and distance (OSM has no ratings); 10-listing cap means ordering applies to what the provider returned only; "Possible duplicate" badge from ingestion still appears on same-name branches (kept separate); research spend still outside the AI ledger.

## Earlier: M1.3 service search (committed in cf4459e)
- 12 service categories added after the original 5 (`overpass.CATEGORIES`, `business_types._ALIASES`; `Category.service=True`). Found by what a business is MAPPED as, whatever its name; the page states the tag(s) ("Matched by the OpenStreetMap tag craft=plumber"). Words not on the table stay a labelled name search ("not one of Gambit's mapped services ... not a service search").
- Tags (OSM wiki page exists for each; Taginfo uses on 2026-10-11): plumbing craft=plumber 12,268 | electrical craft=electrician 14,852 | roofing craft=roofer 6,051 | hvac craft=hvac 12,662 | auto repair shop=car_repair 295,494 | cleaning craft=cleaning 4,767 (wiki: buildings/windows) | landscaping craft=gardener 7,570 | accounting office=accountant 18,846 | painting craft=painter 6,476 | dentists amenity=dentist 161,417 + healthcare=dentist 128,426 | veterinarians amenity=veterinary 65,629 | law offices office=lawyer 55,050. Hair salons were already in `beauty` (shop=hairdresser).
- Deliberately NOT mapped: shop=plumbing (158 uses, no wiki page: supplies shops), shop=dry_cleaning / shop=laundry (a different business), craft=landscaper/office=landscaping (<=41 uses), craft=heating_engineer, pest control and locksmiths (few uses, two competing tags), office=tax_advisor (separate from accountants), carpenters. Words left unmapped because ambiguous: cleaner(s), mechanic, garage, painter, painting, vet, contractor, handyman, lawyer-adjacent "legal" alone.
- Results are re-checked against the category's own tags (like name search), so a careless provider cannot add wrong kinds of business. Fixtures that returned cafes for a fitness/restaurant search were corrected; "exactly five categories" tests now pin the original five and require the rest to be marked services.
- Keys `house_painting` and `law_office` (not `painting`/`legal`) so each key is itself an unambiguous word.
- Sample mode has no fictional trades: it says so instead of blaming OpenStreetMap.
- Verified: ~110 new tests, real-browser run on fake providers (plumber found with no "plumb" in its name, supplies shop excluded, unmapped-word fallback, ZIP + 5 miles, research hand-off, sample mode). NOT verified: live Overpass behaviour for these tags in a given city, and human review of the synonym list.
- Limits / human-review backlog: coverage is whatever OSM mappers added (trades are often unnamed in OSM and unnamed listings are never shown); US coverage of each tag is not measured, only global use; the synonym list needs a human pass (e.g. "air conditioning", "attorney"); craft=cleaning mixes building and window cleaning; no ranking beyond distance; research spend still outside the AI ledger.

## Earlier: M1.2 ZIP + radius search (committed in cf4459e)
- Search form takes an optional ZIP and a 5/10/25/50-mile radius (default 10). ZIP replaces the city. `geocoding.Geocoder.resolve_zip` (Nominatim `postalcode=` + `countrycodes=us`, cached, throttled, same opt-in flag `GAMBIT_ENABLE_GEOCODING=1`), `overpass.area_around/nearest_within/haversine_miles`, `service.run_discovery` (distance filter AFTER the name/tag filter, nearest 10 shown), `web/app.py search_by_zip`, `index.html`.
- Query is still a bounding box (fast, proven); real distance filtering and ordering happen in code. Radius queries ask for 60 listings; if the provider returns 60 the page says the list may be incomplete. Listings without a position are never shown.
- States kept apart: invalid ZIP / radius (no lookup, no search), ZIP not found or ambiguous (never substituted), lookup switched off, location service failure (`location_service_error`, distinct from Overpass failures that use the same code words), none in radius (button: "Try a larger radius" one step at a time, never silent), provider down. Sample mode refuses ZIP honestly (no coordinates).
- Verified: 92 new tests (mocked geocoder + provider), real-browser run on fake providers: ZIP 93401 at 10/25/50 miles, invalid and unknown ZIP, empty -> larger radius -> found -> select -> research page with no spend. LIVE check by the founder (2026-10-10 21:32 local, geocoder flag on): ZIP 92592 (Temecula) resolved via Nominatim and Overpass returned 29 listings within 10 miles, nearest 10 shown with distances (0.5-4.5 mi). Most OpenStreetMap listings there have no address.
- Limits: ZIP search is OFF unless the geocoder flag is set (no bundled ZIP data); coverage is OpenStreetMap only; no ranking beyond distance; services still only by name or the 5 categories; research spend still not in the AI ledger.

## Earlier: M1.1 name search (committed in cf4459e)
- Gap: typing a business name, or any type outside the 5 categories, was refused ("doesn't support this business type"). Now any text with 3-60 letters/digits that is not a category is a NAME search of OpenStreetMap in the chosen area (`overpass.clean_name_query/name_category`, `service.run_discovery(name_category=)`, both search paths in `web/app.py`, `index.html`). Categories still win; too-little text is refused before any search or geocoding.
- Safety: typed text becomes only `[a-z0-9]`, accent classes and `.{1,3}`; the query is the fixed template; results are re-checked (name matches AND a business tag), so a careless provider cannot add streets.
- States kept distinct: found / ambiguous (candidates told apart by address + OSM link, same-name flagged) / no listing ("does not mean it doesn't exist") / text too short / unknown city / provider down.
- Old tests that asserted "refuse non-categories" were rewritten to the new contract (safety properties kept: hostile text cannot alter the query; invalid text refused before geocoding and without using the search pause).
- Still missing for M1: ZIP + radius (needs geocoder with postalcode + `around:`; geocoder is off by default), service-to-tag mapping (e.g. plumber -> craft=plumber), ranking, searching beyond the 10-result cap, provider coverage (OSM only; Google Places not approved), research spend not yet in the AI ledger.

## Earlier: financial upload -> verified analysis -> AI explanation (2026-10-10, local commits only, not pushed; 1,821 passed + 1 opt-in skip; 10 Node tests)
- Built (details in `05 Financial Analysis.md`): `/financials` upload page, dashboard (KPIs, SVG charts, ranked findings with evidence, missing-data warnings), saved history, deletion; `gambit.insights` (cost ledger `ai_usage.db`, rule-based patterns, evidence-checked AI interpretation, view model, guarded smoke command). Engine and books_store unchanged.
- Verified in a real browser with fake auth + fake Groq (scratchpad launcher): upload -> report -> AI items with citations, disguised-xlsx refused, consent enforced, grounding rejection shown, cross-account 404, 375 px layout. Delete and restart persistence are pytest-only.
- M1 slice (search result -> Research link) committed with it; its failing test is fixed (visible text checked; ids allowed only in `/research/<id>` hrefs).
- NOT done / launch blockers: real Supabase sign-in pass; real-provider smoke test (needs your ceiling: `python -m gambit.insights.smoke --max-usd X --approve-spend`); XLSX; originals are not stored (no encryption at rest yet); in-memory sessions (one process, lost on restart); no `Secure` cookie flag; AI price defaults unverified against Groq; qualitative AI claims unchecked; no admin cost UI; deployment (WSGI server, HTTPS, persistent volume for books.db/ai_usage.db, secrets) not started.

## Earlier: M1 search -> select -> research slice (now committed)
## Earlier: P0 security remediation (committed in 5cbc595; 1,323 passed at the time)
- With accounts on, `PRIVATE_ENDPOINTS` in `web/app.py` (workspace, explore, discover, businesses, companies, research, website) need a Supabase-verified user via `before_request`; signed-out -> login with `next`, no search/fetch/model call; responses `no-store`.
- Website research is per account (`research/accounts/<sha256(user id)[:32]>/`); the public owner preview shows only the viewer's own report; latest search and run notices keyed by (viewer, ...). Pre-accounts reports stay unseen with accounts on.
- Auth config now reads the real environment (before, `run.py` could never turn accounts on); `GAMBIT_AUTH_ENABLED` with bad/missing settings or a secret under 32 chars stops startup (`AuthConfigurationError`, exit 2).
- Tests: new `tests/test_security_access.py` (39); 4 tests updated that assumed signed-out access. Local mode (accounts off) unchanged, browser-checked.
- Still open (not P0 code): in-memory sessions (single process), no `Secure` cookie flag, no CSRF token on discover/research/website forms (same-origin + SameSite=Lax only), shared business DB and website/discovery files across accounts, public `POST /owner/find` (free OSM search). Real Supabase pass still not done.
- Next: founder review; then real signed-in browser pass with Supabase configured.

## Earlier: Phase 2B redesign (now in git; 1,268 passed + 1 opt-in skip; 10 Node tests)
- DONE + browser-checked: public layout everywhere public (no sidebar): `/`, `/start`, `/for/owners`, `/for/analysts`, `/demo/apple*`, `/about`, `/owner*`, sign-in pages, errors. Home = "Get started" + "Explore Apple" + live Apple question card; no auto-redirect ("Welcome back" line from `gambit.visitor`).
- DONE: `/start` questionnaire (`web/welcome.py`, plain links, Back/Skip, works without JS); Apple Historical Financial Demo, 5 steps (`web/apple_story.py`, `?step=&guess=`), summary, dashboard; `apple.css`. `/analyst` -> `/for/analysts`.
- Apple data: `finance/data/apple_fy2024_fy2025.json` + `finance/apple_example.py`, read from both 10-K PDFs (Apple IR) and cross-checked; re-verify with `GAMBIT_APPLE_10K_DIR=<dir with fy2024-10k.pdf, fy2025-10k.pdf>`.
- QA: no horizontal overflow at 320/375/390/768/1024/1440 on 19 public pages; keyboard flow, blocked storage, phone menu Escape, dark mode checked in the browser pane.
- NOT DONE: workspace/report redesign (old slices 7-8), fake-auth screenshots, owner-flow inner restyle. Roadmap: `04 Roadmap.md`.
- P0 pre-launch blockers: FIXED 2026-10-10 (see Latest above). Still do not deploy: see the open items there.
- Photography pass (2026-10-10, awaiting founder review): 3 Pexels photos, self-hosted WebP in `static/img/` (home hero, home "people" section, `/for/*` heroes); sources/licences in `phase2b-photography-sources.md`; tests `test_photography.py`. Apple pages, questionnaire and workspace stay photo-free.
- Unused, pending approval to delete: `templates/home.html`, `templates/analyst.html`.

## Earlier milestone: V1 core workflow, P0 + P1 (2026-10-10, done; committed in 5cbc595)
- Workflow: Saved businesses -> "Ask a question" -> (login if needed) -> preselected business -> Deep Research (source-first) -> evidence-backed report -> "Your reports" list -> reopen or "Ask another question about this business".
- Changed: `web/app.py` (`GET /deep-research?business_id=` preselects; login `next` keeps it; unexpected POST errors -> logged, generic 503, lock released), `businesses.html` (link, only when `auth_on` and the row is eligible), `deep_research_report.html` (ask-again link). New `tests/test_core_workflow.py` (14 tests).
- Tests: 1,125 -> **1,139 passed**, 0 failed. These are mocked Flask integration tests (fake Supabase, model and network); no real browser or real sign-in test.
- Auth limit: Supabase is not configured on this machine, so `/deep-research` returns 404 locally (by design). Real use needs `GAMBIT_AUTH_ENABLED`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `GAMBIT_FLASK_SECRET_KEY`.
- (Fixed 2026-10-10) older `/research/<id>` reports are now per account when accounts are on.
- Phase 2B (not started, needs approval): real-auth browser test; saved-investigation counts on `/businesses`; owner-scoping old website research; report delete/rename; paging past 50 reports / 100 businesses.
- Next recommended: configure Supabase and do one real signed-in browser pass of the workflow.

## Earlier today (reported by other sessions, not re-verified here)
- Source-first live run (17:32 UTC) found claims overstating quotes; `deep_research/claim_checks.py` wired into `analysis.validate` (`unverified_interpretation` label). Later hardening tests added: `test_claim_support`, `test_heldout_claims`, `test_quote_first_output`, `test_source_first_hardening`, fixtures `tests/fixtures/deep_research/`. Reported as live-tested afterwards.
- Also uncommitted from before: UI redesign (`base.html`, `home.html`, `gambit.css`, `gambit.js`, company templates); finance `workspace.py`/`demo.py` (SEC client/store removed); auth client and Groq module changes.

## Not yet done
- Commit the uncommitted work in logical pieces (needs approval). (Done since: all in git.)
- Research-quality classification split and SmartMatch remain unstarted.

# Handoff: Solwise (code name in the repository: Gambit)

> **UPDATE 2026-10-13 (Claude): D4 chat is now verified with a fake model** (tests plus browser at 1280 and 375; see `docs/brain/03 Status.md`). Not yet run against real Groq or restarted on solwise.org. **Balance sheet BS-1 (pure engine + importer) is also done**: `src/gambit/balance/`, spec and plan in `.kiro/specs/solwise-balance-sheet/`; BS-2 (storage, upload kind, report page) waits for the owner. The note below is the older state.
>
> **HANDOFF TO CLAUDE (2026-10-12, about 23:00, from Kiro): D4 grounded AI chat is part-built and NOT verified.** Start from the section "D4 report chat: where Kiro stopped" just below, then `.kiro/specs/solwise-ai-chat/` (requirements.md, design.md, tasks.md). The older notes below still apply.

## D4 report chat: where Kiro stopped (2026-10-12)
- Spec written by Kiro in `.kiro/specs/solwise-ai-chat/` after a matching baseline (3,570 passed, 1 skipped; Node 10). The owner approved all 13 decisions exactly as recommended (list at the end of design.md), including the new storage `chat.db` (last 20 messages per report, owner-only, deleted with the report, on the privacy page), the plain form panel with no new JavaScript, the shared 20-credit allowance, one consent tick per conversation and saved answers for identical repeat questions.
- Build: one Kiro agent implemented tasks.md in order; the owner stopped it on purpose at about 23:00, before it reported and before the separate verification step ran. Kiro has no test results from it, and no task in tasks.md is ticked. The files on disk are the only record.
- New files (written 22:08 to 22:49): `src/gambit/insights/chat.py`, `src/gambit/insights/chat_store.py`, `src/gambit/web/chat_limits.py`, `src/gambit/web/templates/_chat_panel.html`, `tests/chat_support.py`, `tests/test_chat_validate.py`, `test_chat_starters.py`, `test_chat_input.py`, `test_chat_store.py`, `test_chat_ask.py`, `test_chat_limits.py`, `test_chat_web.py`.
- Changed files: `web/financials.py` (POST `/financials/reports/<id>/chat` = `financial_chat`, POST `.../chat/clear` = `financial_chat_clear`, chat state in `render_report`), `web/app.py` (both in `PRIVATE_ENDPOINTS` and `_RETURN_AFTER_LOGIN`), `templates/financial_report.html` (panel included after the Summary, "Ask about this report" link), `static/financials.css` (`.fin-chat-*`), `templates/privacy.html` (storage line and what Groq receives), `tests/conftest.py` (`GAMBIT_CHAT_DB_PATH`), `tests/test_paid_endpoints_closed.py` (both routes in the signed-out forms), `tests/test_privacy_page.py`, and the notes `docs/brain/00 Overview.md`, `02 Decisions.md`, `03 Status.md`, `.kiro/specs/solwise-v1-foundation/readiness.md`.
- Treat as unverified: the agent's notes (03 Status, readiness.md) said "mutations M1-M7 caught" and "built and tested"; Kiro saw no evidence of either. `chat.py` and `chat_store.py` were the last files written, so they may be mid-edit. Not found: the task 19 real-AI script.
- Next, in order: run `python -m pytest -q` then `node --test tests/js/public.test.cjs`; go through tasks.md 0 to 18, ticking each and fixing what is broken; mutations M1-M7 (task 15); browser pass at 1280 and 375 with the fake model (task 17); correct the notes to the true state; final report (task 20); stop.
- Task 19 (real Groq, at most 3 calls, key from the Windows user environment, never printed) needs a fresh, explicit owner yes. The owner's "yes" to the spec did not cover it.
- Not done: no real Groq calls, solwise.org not restarted (needed before the chat shows there), no git (none in this folder).

> **Current state (2026-10-11):** M5.1 and M5.2 are done on top of the M4.3 copy described below; the visible brand is Solwise; Supabase and Groq are connected on the owner's computer. **What to do next, in order, is in `.kiro/specs/solwise-roadmap/kiro-handoff.md`.** The background, rules and pitfalls below still apply.

Read this file first, then `docs/brain/00 Overview.md`, `01 Architecture Rules.md`, `02 Decisions.md` and `03 Status.md`.

This folder is a clean copy of the committed project at commit `8528aaa0d579cb9584126a53ef5dd29beeeb95f4`
(M4.3, branch `feat/m3-csv-integration`). It has no `.git` directory, no databases, no secrets and no local files. The
product is still named **Gambit** everywhere in the code, templates and notes. The name Solwise is only this folder's
name; **no rename has been done** (it was explicitly out of scope for every milestone so far). Do not rename without
the owner's go-ahead.

## What it is
A local Flask app (Python 3.13, Flask 3.1.3, SQLite, standard library first) for **evidence-based business discovery
and financial diagnosis**.

1. Find real local businesses (OpenStreetMap), research their public websites with cited quotes (Groq, one click).
2. A signed-in owner uploads a profit-and-loss CSV for a business. A deterministic engine calculates verified figures.
3. A read-only **business diagnosis** page sets the private financial report beside the public research, states what
   the evidence supports, what is uncertain, what is missing and what to do next.

Core promise: **evidence or nothing.** No invented, estimated or silently filled-in figures. A missing amount is never
treated as zero. Public research is never presented as the cause of a financial result.

## Run and test
```powershell
python -m pip install flask==3.1.3 pytest==9.1.1
python run.py                       # http://127.0.0.1:5000, local only
python -m pytest -q                 # expect 2,927 passed, 1 skipped
node --test tests/js/public.test.cjs   # expect 10 passed
```
The skipped test is the opt-in Apple 10-K check (needs `GAMBIT_APPLE_10K_DIR` and `pdftotext`).
Accounts are off unless `GAMBIT_AUTH_ENABLED` and Supabase settings are present (`auth/config.py`). Financial and
diagnosis pages need accounts on. Tests use a fake auth client, mocked research providers and temporary databases, and
block the network. Environment: `GROQ_API_KEY` (never commit or print it), `GAMBIT_DB_PATH`, `GAMBIT_BOOKS_DB_PATH`,
`GAMBIT_AI_DB_PATH`.

## Map of the code (`src/gambit/`)
| Package | Job |
|---|---|
| `books`, `books_import` | Financial engine (CSV to verified metrics, no web/AI) and the flexible importer (units, clarification questions). **Do not change without approval.** |
| `books_store` | Owner-scoped SQLite store `books.db` (v2: `workspaces.business_ref`). Schema changes need approval. |
| `insights` | `patterns.py` (rule-based findings), `viewmodel.py` (dashboard data, units disclosure, known figures), `diagnosis.py` (unified diagnosis), `recommendations.py` (revenue-decline recommendation), `ledger.py`/`metering.py`/`interpret.py` (AI cost ledger and evidence-checked AI explanation). |
| `research` | Website research and Deep Research. Saved per account. |
| `web` | Flask app (`app.py`), `financials.py` (`/financials*`), `diagnosis.py` (`/diagnosis/<business_id>`), templates, static. |
| `discovery`, `finance`, `auth`, `db`, `ingest`, `diagnostics` | Business search, public-company demo, Supabase sign-in, shared DB, ingestion, offline HTML checks. |

## Milestones completed (each committed locally, none pushed)
| Milestone | Commit | Summary |
|---|---|---|
| M3.2A to M3.2D | up to `7b0e291` | Flexible CSV import with explicit units, clarification questions, upload security suite, end-to-end checks, mobile layout fixes. |
| M4.1 | `0b83e16` | Unified business diagnosis (read-only): findings from the existing rules with numbers, formulas, periods and source rows; research shown as cited, preliminary context; research source disclosed as "not recorded"; tied saved reports are not silently ranked. |
| (test fix) | `29dcf7a` | Stabilised a flaky token-tampering test (it flipped a base64 padding bit). |
| M4.2 | `b3c0f87` | Actionable recommendation for ONE finding, declining net revenue: observed facts (cited to metric ids and rows), possible explanations labelled "not proven", unknowns, a specific investigation, how to measure success, no invented target. |
| M4.3 | `8528aaa` | Reporting units shown from the saved report (or "not recorded", never inferred); explicit owner-scoped choice between tied reports (`?report=<id>`, not stored); known figures listed for partial statements. |

## Key rules (the owner enforces these; keep them)
- Evidence or nothing. Quotes must appear word for word on the cited page. Public research cannot establish a cause.
- User-click only for paid or network calls. GET and refresh never call a model or fetch a site.
- Pure core, I/O at the edge. Tests inject providers and never touch the network.
- Private by default when accounts are on: new routes go in `PRIVATE_ENDPOINTS` (`web/app.py`); every read is scoped to
  the signed-in owner; another owner's or another business's record is a plain 404; POSTs need CSRF and same origin;
  private pages send `no-store`.
- Paid AI calls go through the ledger (reserve worst case, one request, no retry). Never send an uploaded file.
- **Stop and ask** before: database migrations or new storage, financial-engine redesign, authentication architecture,
  new external providers or paid calls, new AI agents, dependencies, and anything that risks another agent's work.
- Do not commit, merge, push, deploy or create a snapshot without the owner's explicit approval.

## How the owner works (follow the same loop)
1. The owner sends a milestone prompt with objective, steps, restrictions and a stop condition.
2. Write the failing tests first (TDD), implement, mutation-check the key behaviours, verify in a real browser at
   desktop (1280) and mobile (375), run focused tests then the full Python and JS suites sequentially, review the diff
   (`git diff --check`, secrets scan).
3. Report exact files, results, limitations and git status, then **stop**. Commit and snapshot only after approval.
4. Standing rule: fix reproducible in-scope bugs and add a regression test for each, without asking.
5. Snapshots: after an approved commit, create an independent `git clone --no-hardlinks` of the shared repo into
   `C:\Users\ajorg\<greek name>`, detached at the exact SHA. Used so far: alpha, beta, gamma, delta, epsilon, zeta, eta.
   Next name: `theta`. Never overwrite or modify a snapshot. Never snapshot uncommitted work.
6. Test data is synthetic only. Never use real customer data or the owner's real databases.

## Open items (recorded, not implemented; do not start without a prompt)
1. Original as-written amounts, and whether units were owner-selected or file-declared, are not retained (needs a schema change).
2. The tied-report choice is URL-only and not persistent.
3. A partial statement's known figures show at most six source rows each (`MAX_KNOWN_SOURCES` in `insights/viewmodel.py`)
   without saying so. Disclose truncation before claiming exhaustive evidence.
4. Research-provider provenance is not recorded in saved reports.
5. Recommendations cover declining revenue only; the "supported corrective action" branch is unreachable because a P&L
   cannot establish a cause (it would need monthly, product, customer, price and volume data Gambit does not hold).
6. Not verified live: OpenStreetMap/Overpass, Nominatim, real Groq, real websites, real Supabase sign-in.
7. Before any public launch: per-person spend cap for website research, shared business DB and caches across accounts,
   in-memory sessions, no `Secure` cookie flag, no upload rate limiting, unverified token prices and search fee.
8. Minor: the "needs answers" clarification page returns HTTP 422 (a browser logs it as a console error); AI consent
   wording could mention that expense-category names are sent.

## Pitfalls we hit (save yourself the time)
- Reports saved within the same second have no reliable order: the store keeps a second-resolution time and a random id.
  Tests that need an order must patch `utc_now_text` in both `books_store.service` and `books_store.sqlite_repository`.
- Template changes are cached by a running dev server; restart it. Static CSS is served fresh.
- The built-in browser's screenshots can time out; read the page text or measure the DOM instead.
- Windows: Python files may use CRLF. Preserve line endings when patching. Avoid huge shell heredocs; write a script file.
- An explicit `0.00` row in an upload is a stated value and may be shown; a missing row is unknown and must never be shown as zero.

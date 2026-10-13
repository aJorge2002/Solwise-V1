# Solwise handoff to Kiro: from M5.2 to the end of the roadmap

> **Update 2026-10-12 (later):** M11 (Excel uploads) is **done** too; 3,266 Python tests pass. Next: the launch-gate fixes
> (section 5), then M8 and M9.1-9.2.
>
> **Update 2026-10-12:** M6 (sales import) and M5.3 (sign-in polish) are **done** (see `docs/brain/03 Status.md` and
> `.agents/tasks/solwise-sales-import-m6/progress.md`); 3,235 Python tests pass. **Next on the beta path: M11 Excel
> uploads** (section 4), then the launch-gate fixes, M8 and M9.1-9.2. Baseline for the next milestone: 3,235 passed, 1 skipped; Node 10.

> **How to use this prompt.** Read all of it before doing anything. It replaces the "what is next" parts of
> `HANDOFF.md` (whose background, rules and pitfalls still apply). Work **one milestone at a time**, in the order of
> section 4. Every milestone ends with a report and a **stop**: wait for the owner before starting the next one.
> Where a milestone has no approved spec yet, your first deliverable is the spec, not code.

---

## 0. Read first, in this order

1. `HANDOFF.md`: what the product is, the owner's working loop, key rules, open items, pitfalls.
2. `docs/brain/00 Overview.md`, `01 Architecture Rules.md`, `02 Decisions.md`, `03 Status.md`.
3. `.agents/tasks/solwise-upload-m5-2/progress.md`: what M5.2 changed and the bugs found on the way.
4. For M6: `.kiro/specs/solwise-sales-import/design.md` (approved) and `plan.md` (approved).

Do not re-explore the codebase for facts already in those notes.

---

## 1. Where the project is (2026-10-11)

| Area | State |
|---|---|
| Code | M4.3 `8528aaa` + M5.1 declutter + **M5.2 dashboard upload (done, awaiting the owner's review)**. No git in this folder: no commits. |
| Tests | `python -m pytest -q`: **3,052 passed, 1 skipped** (opt-in Apple 10-K check). `node --test tests/js/public.test.cjs`: **10 passed**. |
| Brand | Visible name Solwise; code, env vars, data folder and storage keep `gambit`. Do not rename internals. |
| Upload flow | Dashboard (`/workspace`) -> POST `/financials/upload` (file held in memory, owner only, 15 min, `web/held_uploads.py`) -> `/financials/check/<id>` (units, questions, line changes, answers changeable; `web/check_view.py`) -> "Looks right, analyse" -> report. Profit-and-loss CSV only. |
| Business search | **Paused** (`SEARCH_PAUSED = True` in `web/app.py`), shown with a "Soon" tag. Returns with Google Places (M7). |
| Home page | Phase 2B look (photos, sample-finding card, confidence labels) with Solwise wording (owner's request). |
| Supabase (sign-in) | **Connected** on the owner's computer: user-level env vars `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` (anon), `GAMBIT_FLASK_SECRET_KEY`, `GAMBIT_AUTH_ENABLED=1`, saved by `scripts/connect_supabase.ps1`. Site URL in Supabase: `http://127.0.0.1:5000`. **Not yet proven end to end:** the owner's first real sign-up failed with "email or password is not correct" (most likely an earlier sign-up with another password); they were told to delete the user in Supabase and sign up again. Confirm this works before M6's browser pass. |
| Groq (AI) | **Connected and verified**: `GROQ_API_KEY` set; one real smoke request succeeded ($0.000475 of an approved $0.05). Prices checked on Groq's own model page: gpt-oss-20b $0.075 in / $0.30 out per million tokens (`insights/ledger.py`). In that run the evidence checks **rejected 4 of 6** AI statements: worth improving in M10. The browser-search fee is still unverified. |
| Phone testing | `scripts/run_for_phone.ps1` starts Solwise behind a free Cloudflare quick tunnel (`cloudflared` installed) with `GAMBIT_TRUST_PROXY=1` (opt-in: trusts X-Forwarded-Proto/Host, makes the session cookie Secure; `tests/test_trusted_proxy.py`). The address changes each run. For the owner only; not for sharing. |
| Run locally | `scripts/run_with_signin.ps1` (reads the saved settings; no restart needed), or `python run.py` (sign-in off unless the env vars are present). |

---

## 2. How the owner works (keep doing exactly this)

- **Milestone loop:** spec -> owner approves -> tests first (TDD) -> implement -> mutation checks on the key behaviours
  -> real browser at **1280 and 375** wide (fake sign-in launcher, synthetic files) -> full Python and JS suites,
  sequentially -> secrets scan -> report (files, results, mutation table, limitations, deviations) -> **stop**.
- **Single passes.** No background loops, no polling scripts, no automatic reviewer-coder iterations.
- **Standing rule:** fix reproducible in-scope bugs without asking, each with a regression test, and list them.
- **Test data is synthetic only.** Never real customer data, never the owner's real databases.
- **Honesty in the report:** say when a test was written after its code, when the spec's expectation was wrong, and
  what was not verified live.
- **Progress ledger:** one line per task in `.agents/tasks/<milestone>/progress.md` (tests run, result, mutations).
- **Notes:** at the end of each milestone update `docs/brain/03 Status.md` (under 10 lines) and add every decision to
  `02 Decisions.md` with the date and why.

**Stop and ask the owner before:** database migrations or new storage; changing the financial engine (`books`), the
P&L importer (`books_import`) or `books_store`; authentication architecture; new external providers or paid calls;
new AI agents; new dependencies; deploying, committing or creating a snapshot; anything that risks another agent's work.
Approving a milestone's spec approves the items that spec names, and nothing else.

**Never:** enter or print secrets (keys, passwords, tokens); store emails, phone numbers, addresses or card digits from
uploads; send any text cell of an uploaded file to AI; treat a blank as zero; make a paid or network call on GET or
refresh.

---

## 3. Before starting M6: baseline

1. `python -m pytest -q` -> 3,052 passed, 1 skipped. `node --test tests/js/public.test.cjs` -> 10 passed. If not, stop.
2. Ask the owner whether M5.2 is accepted. If they report problems, fix those first (same loop).
3. Confirm real sign-in works (section 1). If it still fails, see M5.3.

---

## 4. The sequence, to the end of the workflow

The owner's goal: an owner uploads their business's files and gets evidence-based help in **six areas**: Customer
Retention, Revenue, Marketing, Operational Efficiency, Demand Forecasting, Pricing. A P&L supports about 2.5 of them;
sales data supports all six. Agreed order (2026-10-11): **M6 sales import -> six-area page -> per-area analyses -> AI
help**, PDFs last; Google Places designed first among the Google work. **Excel (.xlsx) uploads are in the private
beta** (owner, 2026-10-11), so M11 moves up to right after M6.

**Path to a private beta** (3-5 real owners the owner knows, with their permission):
M6 sales import -> M11 Excel -> M5.3 sign-in polish -> launch-gate fixes (section 5) -> M8 six-area page -> M9.1
Retention and M9.2 Pricing -> hosting (needs approval). Beta uploads: P&L and sales files as CSV **or Excel**; any
other sales CSV/Excel through manual column matching or the AI suggestion. Not in beta: PDFs, bank statements, other
currencies. After beta: M7 Google Places, the other M9 analyses, M10 AI help, public launch.

```mermaid
flowchart LR
    M6[M6 Sales import<br/>spec + plan approved] --> M11[M11 Excel files<br/>in beta]
    M11 --> M53[M5.3 sign-in polish]
    M53 --> G[Launch-gate fixes]
    G --> M8[M8 Six-area page]
    M8 --> M9[M9.1 Retention + M9.2 Pricing]
    M9 --> B[Private beta<br/>hosting approved]
    B --> M7[M7 Google Places<br/>search returns]
    M7 --> M10[M10 AI help layer<br/>+ other M9 analyses]
    M10 --> M12[M12 Google Business Profile<br/>after Google approval]
    M12 --> M13[M13 PDFs]
    M13 --> L[Launch gate]
```

The owner may reorder; ask at each stop. Each row below says what exists, what you deliver first, and what needs approval.

### M5.3 Sign-in polish (only if the owner's real sign-in still fails, or they ask)
- **Why:** the first real Supabase sign-in failed; Solwise has no "Forgot password" page, so a mistyped password
  needs the Supabase dashboard.
- **Deliver first:** a short spec: a "Forgot password" page using Supabase's recover endpoint and a "set a new
  password" page; resend-confirmation; a configurable public URL (for example `GAMBIT_PUBLIC_URL`) so confirmation and
  reset links can point at the tunnel address. Keep the generic "email or password is not correct" wording (it must not
  reveal whether an email exists).
- **Approval needed:** yes (authentication flow).

### M6 Sales file import (NEXT; spec and plan approved)
- **Spec:** `.kiro/specs/solwise-sales-import/design.md`. **Plan:** `.kiro/specs/solwise-sales-import/plan.md` (12
  tasks, test code included). Execute the plan task by task; tasks 1-8 are pure and independent of the web layer.
- **Approved within it:** new storage `sales.db`; the AI column suggestion (owner click only, hard-to-read files only,
  through `AiLedger`, no text cell ever sent); 20 MB sales files; customer names kept (deletable, never to AI).
- **Owner input awaited:** real export files (Square, Toast, Clover, QuickBooks, Xero). Copy only their headings and
  layout into synthetic fixtures (plan Task 4, Step 6). Clover and Xero layouts are not in the plan until samples arrive.
- **Review focus (from the plan):** Flask's request limit vs 20 MB files; dates with times; two-digit years (ask);
  negative amounts without a refund marker (ask); QuickBooks group-row customers.
- **Done when:** plan Task 12 (full suites, browser pass, docs, report).

### M7 Google Places (business search returns)
- **Why:** search is paused; OpenStreetMap coverage is thin (many listings have no address). The code was built so a
  Google `place_id` slots in as `external_id` (ranking and de-duplication key off source id + name + position).
- **Deliver first:** a spec. Research before designing, from Google's own pages, and cite them: current Places API
  (New) prices and free allowance per SKU (Text Search, Nearby Search, Place Details, Autocomplete), field masks, and
  the **storage terms**. As understood on 2026-10-11 (verify): only `place_id` may be stored indefinitely; other
  content has strict caching limits. That **conflicts with how saved businesses work today** (name, address and
  position stored in `gambit.db`), so the spec must say what is stored, what is re-fetched (paid) and how the page
  shows freshness.
- **Design points to cover:** per-person and app-wide spend caps through the existing ledger (searches are paid);
  user-click only; attribution required by Google's terms; field masks to the minimum; keep OSM as a fallback or
  retire it (owner decides); unpause search (`SEARCH_PAUSED`); the business link stays "choosing a business does not
  prove you own it".
- **Owner actions:** a Google Cloud project with billing, the Places API (New) enabled, an API key restricted to that
  API (the owner sets it as an env var, for example `GOOGLE_PLACES_API_KEY`; never in chat or files).
- **Approval needed:** yes (new provider, paid calls, storage change).

### M8 Six-area results page
- **Deliver first:** a spec. For each area (Retention, Revenue, Marketing, Operational Efficiency, Demand Forecasting,
  Pricing): what the data held for this business can show (P&L and/or sales), what it cannot, and exactly which file
  would answer it. Results lead with the top findings; the six-area coverage grid sits below (owner decision M5.2 D5).
- **Also decide:** citing the ORIGINAL file's rows on the P&L report needs books.db v3 (original-row lineage, HANDOFF
  open item 1): a migration, so it needs approval.
- **Approval needed:** yes (spec; migration if included).

### M9 Per-area analyses (one sub-milestone each, each with its own spec)
Fixed calculations first, every figure with its formula and source rows, a cut-short evidence list says so:
- **M9.1 Retention:** repeat rate, cohorts by first-purchase month, lapsed customers (by name, deletable) - detail sales only.
- **M9.2 Pricing:** price / volume / mix decomposition between periods, discount depth - needs item, quantity, price.
- **M9.3 Demand:** units by month and item; a seasonal baseline and a simple forecast only with enough history
  (state the minimum, for example 12-24 months); forecasts labelled as forecasts with their method.
- **M9.4 Marketing:** marketing spend and its share of revenue (P&L); new customers per month and by channel (sales,
  if a channel column exists). Never claim that spend caused sales.
- **M9.5 Operational efficiency:** cost lines as a share of revenue, which grew faster than revenue, orders per period.
- **Revenue** is already covered by the P&L report and M4.2's declining-revenue recommendation.
- **Approval needed:** each spec.

### M10 AI help layer
- **Goal:** AI proposes plain-language advice per area; deterministic checks verify every number and reference
  against the computed figures; anything unverified stays labelled as a hypothesis; never sent names or file text.
- **Start from:** `insights/interpret.py` (evidence-checked explanation, ledger, consent). Investigate why 4 of 6
  statements were rejected in the real smoke test before adding more AI.
- **Approval needed:** yes (new AI agent, paid calls).

### M11 Excel files (.xlsx), right after M6 (in the private beta)
- **Deliver first:** a spec. Reading xlsx needs a dependency (for example openpyxl) or a careful standard-library
  reader (xlsx is zipped XML); either way: no formulas evaluated, no macros, size and cell limits, same refusals as CSV.
- **Scope:** both upload kinds (P&L and sales) accept .xlsx: the first sheet by default, the owner picks another sheet
  on the check page; the workbook is turned into the same grid the CSV readers use, so every layout, question and check
  works unchanged. Refuse .xlsm/.xls with a clear message.
- **Approval needed:** yes (dependency or reader design).

### M12 Google Business Profile API (after Google approves access)
- **Owner action now:** apply to Google for Business Profile API access (approval can take days to weeks).
- **Deliver first:** a spec: Google sign-in (OAuth) for an owner to connect their own verified listing; the scopes;
  encrypted, deletable token storage; what is read (reviews, profile views, calls, direction requests, website clicks)
  and which areas it feeds (Marketing, Demand); refresh and revocation.
- **Approval needed:** yes (authentication, new storage, new provider).

### M13 PDFs and scanned reports (last)
- Sending file content to AI is a **rule change** and needs a masking rule first (names, contacts). Spec first.

---

## 5. Launch gate (before anyone but the owner uses Solwise, or before any deploy)

From `HANDOFF.md` open item 7 and later findings. None of these is done yet, except where marked:
- Secure session cookie: done **only** behind the tunnel (`GAMBIT_TRUST_PROXY=1`); a real deploy needs it always.
- Sessions and held uploads live in memory: one process only; a restart signs everyone out and drops checks.
- No upload rate limit per account.
- Shared business database and website/discovery caches across accounts.
- Website research has no per-person spend cap (M1.5B paused).
- Forgot-password flow (M5.3).
- A production server (WSGI, for example gunicorn: a new dependency), HTTPS, a persistent disk for `gambit.db`,
  `books.db`, `ai_usage.db` and (after M6) `sales.db`, secrets in the host's settings, and the Supabase Site URL set to
  the real address. Netlify cannot host this app (static and short functions only); Render or Fly.io with a disk can.
- Deploying needs the owner's explicit approval.

---

## 6. Report at the end of each milestone

Files created and changed; test counts (new, full Python suite, Node); the mutation table with the test that caught
each; the browser run (widths, what was clicked, what was measured); bugs found and fixed (with their regression
tests); deviations from the spec and why; what was not verified live; the updated `03 Status.md` lines. Then stop.

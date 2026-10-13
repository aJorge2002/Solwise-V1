# Roadmap (statuses: Implemented, Verified, In progress, Planned, Blocked, Not yet authorized)

"Verified" means automated tests plus a real-browser check this phase. "Implemented" means tested
but not fully browser-checked. Nothing here is committed or deployed (see [[03 Status]]).

## Public site (Phase 2B)
| Item | Status | Notes |
|---|---|---|
| Public layout: top nav + footer, no sidebar (`_public_base.html`) | Verified | Home, /start, /for/*, Apple pages, /about, /owner flow, sign-in pages, errors. |
| Home `/`: one headline, "Get started" + "Explore Apple", live Apple question card | Verified | No auto-redirect; returning visitors see "Welcome back. Continue as ..." |
| Welcome questionnaire `/start` (2 questions + recommendation) | Verified | Plain links (works without JS), Back/Skip, keyboard, blocked storage. |
| Owner and analyst pages `/for/owners`, `/for/analysts` (`?goal=`) | Verified | Unbuilt features labelled Planned / Coming soon. `/analyst` redirects here. |
| Apple Historical Financial Demo `/demo/apple` (5 steps) | Verified | Answer, visual, why, "How do we know?" with page-cited sources. |
| Apple summary and dashboard | Verified | `/demo/apple/summary`, `/demo/apple/dashboard`. |
| Apple fixture checked against both Form 10-K PDFs | Verified | `finance/data/apple_fy2024_fy2025.json`; re-check: set `GAMBIT_APPLE_10K_DIR`. |
| Self-hosted Inter, tokens, light/dark, "Sample data" label | Verified | Slice 1. |
| Owner flow pages restyled for the public look | Planned | They now use the public layout but keep their older inner styling. |

## Workspace (signed in)
| Item | Status | Notes |
|---|---|---|
| Workspace overview `/workspace` with sidebar | Implemented | |
| Workspace and research/report redesign (old slices 7-8) | Planned | Not started this phase. |
| Real signed-in browser pass (Supabase configured) | Not yet authorized | Needs Supabase config; signed-in views are covered by mocked tests only. |
| Fake-auth screenshot launcher (approved, scratchpad only) | Planned | Not built this phase. |
| Business-name search (OpenStreetMap) | Verified | 2026-10-11, mocked provider + real-browser pass. Name only: ZIP, radius and service-to-tag mapping are Planned. |
| ZIP + radius search (5/10/25/50 miles) | Verified | 2026-10-11, mocked providers + real-browser pass. Needs `GAMBIT_ENABLE_GEOCODING=1`; live Nominatim/Overpass not verified. |
| Service search (12 mapped categories, e.g. plumber) | Verified | 2026-10-11, mocked providers + real-browser pass; live behaviour per city and the synonym list need human review. |
| Search ranking, de-duplication, empty-result suggestions | Verified | 2026-10-11, mocked providers + real-browser pass. Live OSM behaviour and wording need human review. |
| Financial upload, dashboard, saved reports `/financials` | Verified | Mocked auth/AI plus a real-browser pass; see `05 Financial Analysis.md`. CSV only. |
| AI explanation with evidence checks and cost ledger | Implemented | Fake provider only; real smoke test awaits an approved ceiling. |
| Deep Research cost tracking in the AI ledger (M1.5A) | Implemented | 2026-10-11, mocked provider only. Prices and search fee UNVERIFIED. Website research still unmetered. |
| End-to-end public research journey (M1.6) | Verified | 2026-10-11, mocked providers + scratch-server browser runs. Live providers unverified; public-launch blockers listed in Status. |
| Business-to-financial workspace link, storage only (M2.2A) | Implemented | 2026-10-11; books.db v2, synthetic-database tests. No UI yet (M2.2B). |
| Business financial workspace: research page -> financials for that business (M2.2B) | Implemented | 2026-10-11; mocked auth/AI, synthetic CSVs, browser run on fake accounts. Not on the `/businesses` list yet. |
| XLSX upload | Planned | No tested parser yet; users export CSV. |
| Original-file storage and encryption at rest | Not yet authorized | Needs a books.db migration. Originals are not kept today. |

## Pre-launch security (P0)
| Item | Status | Notes |
|---|---|---|
| `POST /research/<id>` and `POST /discover` need sign-in (paid API spend) | Implemented | 2026-10-10; `test_security_access.py`. Mocked Supabase only. |
| Old `/research/<id>` reports owner-scoped | Implemented | Per-account folder with accounts on; owner preview shows only your own. |
| Workspace routes need sign-in when accounts are on | Implemented | `PRIVATE_ENDPOINTS` gate; bad auth config stops startup. |
| Public deployment | Blocked | Needs real Supabase pass, shared session store, `Secure` cookie, CSRF tokens on workspace forms, per-account business data (schema change). |

## Later
| Item | Status | Notes |
|---|---|---|
| Phase 3 financial engine and store (merged in 6afac3b) | Verified | In this branch. Kiro's flexible CSV importer (`books_import`) is still uncommitted in `gambit-phase3` and NOT integrated. |
| Private figures / document upload for owners | Not yet authorized | Shown as Planned on `/for/owners`. |
| Live company financial data | Not yet authorized | No source connected. |
| Explore Gambits, SmartMatch | Planned | |
| Payments, analyst marketplace | Not yet authorized | |
| Delete unused `templates/home.html`, `templates/analyst.html` | Not yet authorized | Unused since Phase 2B; kept pending approval. |

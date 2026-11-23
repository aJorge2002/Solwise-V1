# Gambit overview (Solwise V3)

Local Flask app that helps independent consultants find prospective clients and research them with sources. Python 3.13, Flask 3.1.3, SQLite, stdlib-heavy (no new deps without reason). Run with `python run.py` (port 5000, `--port` to change); tests with `python -m pytest -q`.

## Modules (`src/gambit/`)
| Package | Job |
|---|---|
| `db` | SQLite connection and schema. DB at `%LOCALAPPDATA%\Gambit\gambit.db` (`GAMBIT_DB_PATH` overrides; never inside OneDrive). |
| `ingest` | JSON ingestion with conflict review. |
| `discovery` | OpenStreetMap/Overpass business search, geocoding, business types, fictional demo data. |
| `diagnostics` | Offline HTML page diagnostics. |
| `research` | One-click website research: find site, verify identity, read up to 3 pages, Groq analysis, quote validation. Reports saved under `%LOCALAPPDATA%\Gambit\research\`. |
| `research/deep_research` | Evidence-linked investigation of a saved company plus a question. Default `source_first`: own website, up to 3 pages, one Groq request; `expanded` (max 2 rounds) only with `GAMBIT_DEEP_RESEARCH_EXPANDED=1`. Claims checked by `claim_checks`. Owner-scoped reports. Entry point `agent.run_deep_research`. |
| `finance` | Public-company workspace. Deterministic rules over company-facts JSON. No live data source; demo companies only. `apple_example.py` + `data/apple_fy2024_fy2025.json`: verified Apple 10-K figures for the public demo. |
| `books`, `books_store`, `insights` | Financial engine (CSV -> verified metrics and findings, no web/AI), its owner-scoped SQLite store (`books.db`), and the AI layer (cost ledger `ai_usage.db`, patterns, evidence-checked interpretation, report chat `insights/chat.py` with its store `chat.db`, `insights/chat_store.py`). Routes: `web/financials.py` (`/financials*`, signed-in only). See `05 Financial Analysis.md`. |
| `classify`, `crm_import/aging` | (2026-10-19) One content-based document classifier for every path; receivables/payables aging reports (kinds `receivables`/`payables` in `documents.db` v4). |
| `crm_import/stock` | Stock reports (SKU, quantity on hand, cost, reorder point, last count): stated-figures-only value, reorder, allocation, stale-count and repeat checks; saved in `documents.db` as kind `stock`; separate from sales and profit. |
| `sources_store`, `assumptions`, `sales_import/proof`, `web/auto_save`, `web/source_routes` | Zero-input import: `sources.db` (`GAMBIT_SOURCES_DB_PATH`) keeps each saved report's contact-blanked cells, options and assumptions; assumptions record defaults; auto-save after upload (`GAMBIT_AUTO_SAVE`); the strip's two routes `POST /financials/source/<kind>/<report_id>/change` and `/check`. |
| `pdf_import/positions`, `tables`, `document`, `ocr` | (2026-10-19) PDFs read offline: true text positions, statements split into sections, each routed through `classify`; validated by its own arithmetic before it may save alone; optional Tesseract OCR (`GAMBIT_TESSERACT_CMD`, `GAMBIT_OCR=off`). See `docs/accuracy/ingestion-hardening.md`. |
| `auth` | Optional Supabase Auth (GoTrue) email/password. Off unless `GAMBIT_AUTH_ENABLED`. Opaque server-side sessions, HttpOnly cookie. |
| `outreach` | (2026-11-21) Outreach tab: buyer kinds, qualification with evidence, drafting (offline or OpenAI), copy/send checks, render with CAN-SPAM block, sending (test outbox or Gmail), store `outreach.db` (`GAMBIT_OUTREACH_DB_PATH`). Routes `web/outreach_routes.py` (`/work/outreach*`, public `/u/<token>`). |
| `crm` | (2026-11-22, project 1 of replacing GoHighLevel) Agencies, members (roles, client limits), AI agents with allowed actions, client accounts with the 5-phase checklist, contacts (tags, custom fields, notes, consent history), templates, CSV import/export, activity log, agent approvals. One service layer (`crm/service.py`) for pages, the admin command and agents. Store `crm.db` (`GAMBIT_CRM_DB_PATH`). Routes `web/agency_routes.py` (`/agency*`, members only). Admin `python -m gambit.crm.admin`. |
| `messaging` | (2026-11-22, project 2) Email and phone service per client account: Twilio numbers (one sub-account per client), call routing to the business then the Retell receptionist, missed-call text-back, A2P texting registration, two-way texts, email from the client's domain through Amazon SES with replies via S3/SNS, number porting. Send queue `outbox` + one worker thread (lease in `crm.db`), back-fill after downtime, alerts. Small signed clients (`twilio.py`, `aws.py`, `sigv4.py`, `http.py`), fakes for tests and demo (`fakes.py`). Data in `crm.db` v2. Off unless `GAMBIT_MESSAGING_MODE`. Routes `web/messaging_routes.py` (inbox, calls, setup, usage, health) and public `web/hooks_routes.py`. |
| `web` | Flask app (`app.py`), onboarding, templates, `static/gambit.css`, `static/gambit.js`. |

## Web routes (`web/app.py`)
Analyst: `/explore`, `/discover`, `/businesses`, `/research/<id>`, `/website/<id>`, `/analyst`, `/companies`, `/companies/<id>`, `/deep-research` (`?business_id=` preselects), `/deep-research/<report_id>`. Deep Research needs sign-in (404 when accounts are off).
V1 core workflow: `/businesses` "Ask a question" -> `/deep-research?business_id=` -> POST -> `/deep-research/<report_id>` -> "Your reports" / ask again (see [[03 Status]]).
Dashboard (2026-10-16): `/dashboard?tab=overview|revenue|marketing|customers|efficiency|busy|pricing&report=&sales=` (`web/areas_page.py`, tabs in `insights/dashboard.py`, chart `web/charts.py`); `/areas` redirects; Home's area tiles open their tab.
Upload (M5.2): `/workspace` (Home, upload card) -> POST `/financials/upload` (held in memory, `web/held_uploads.py`) -> `/financials/check/<upload_id>` (+ `/answers`, `/analyse`, `/cancel`; view model `web/check_view.py`) -> `/financials/reports/<id>`.
Report chat (D4): POST `/financials/reports/<id>/chat` (`financial_chat`, one question, redirect to `#chat-latest`) and POST `/financials/reports/<id>/chat/clear` (`financial_chat_clear`); limits in `web/chat_limits.py`.
Owner flow: `/owner`, `/owner/find`, `/owner/confirm/<id>`, `/owner/goals/<id>`, `/owner/preview/<id>`, `/owner/not-found`.
Workspace map (2026-10-20): `/work` (tab Map, `web/work_map.py`); task smaller steps POST `/work/tasks/<id>/steps` (`tasks.checklist`, workspace.db v3).
Plan Builder (2026-10-20): `/work/plans/build` (kits) -> `/work/plans/<id>/build` (blocks, live ROI; POST saves; `/tasks`, `/reviews`, `/start`, `/checkin`, `/close`, `/duplicate`) and `/work/plans/compare`; engine `workspace/plan_model.py`, kits `workspace/plan_kits.py`, routes `web/plan_builder.py`, models in `workspace.db` v2 `plan_models`.
Account: `/signup`, `/login`, `/logout`, `/check-email`, `/account`. Other: `/`, `/about`, `/workspace`.
Agency messaging (2026-11-22): `/agency/c/<client>/inbox` (+ `/<conversation>`, `/media/<message>/<n>`), `/calls` (+ `/<call>/recording`), `/messaging` (setup checklist, owner/admin), `/usage`; `/agency/usage`, `/agency/health` (owner/admin). Public signed webhooks: `/hooks/twilio/voice` (+ `/after`, `/whisper`, `/screen`), `/hooks/twilio/status`, `/hooks/twilio/sms`, `/hooks/ses/inbound`, `/hooks/ses/events`; email unsubscribe `/u/e/<token>`.
Public (top nav, no sidebar; `_public_base.html`): `/`, `/start` (welcome questions), `/for/owners`, `/for/analysts`, `/demo/apple` (`?step=1-5&guess=`), `/demo/apple/summary`, `/demo/apple/dashboard`, `/about`, owner flow, sign-in pages.

## Environment
`GROQ_API_KEY` (user env var; never saved, printed or committed), `GAMBIT_DB_PATH`, `GAMBIT_CHAT_DB_PATH` (report chat store `chat.db`, default beside the other databases), `GAMBIT_AUTH_ENABLED` (+ Supabase config in `auth/config.py`). Messaging: `GAMBIT_MESSAGING_MODE` (`demo` or `live`; unset = off), `GAMBIT_SES_REPLY_DOMAIN`, `GAMBIT_PUBLIC_URL`, `GAMBIT_INTEGRATIONS_KEY` (seals Twilio/AWS secrets), `GAMBIT_MESSAGING_WORKER` (`off` in live stops the worker; `on` in demo starts it); Twilio and AWS keys are per agency via `python -m gambit.crm.admin set-messaging`.

Server (from 2026-10-18): AWS Lightsail via Docker (`Dockerfile`, `deploy/`), data in `/srv/solwise/data` (`LOCALAPPDATA=/data`), public `/healthz`, nightly `python -m gambit.backup`; steps in `docs/deploy-lightsail.md`.

See [[01 Architecture Rules]], [[02 Decisions]], [[03 Status]].

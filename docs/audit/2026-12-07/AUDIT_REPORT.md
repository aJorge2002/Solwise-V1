# Solwise backend audit (2026-12-07)

Audited: `origin/main` at `25c2829` in a clean worktree (`C:\Users\ajorg\Solwise-audit`). The handoff says that commit is
live; **that was not confirmed on the server** (the read-only SSH check was refused by this session's permission settings).
Fixes: branch `audit/2026-12-07-fixes` (worktree `C:\Users\ajorg\Solwise-audit-fixes`), **not committed, pushed or
deployed**. The uncommitted shared sending domain work in `C:\Users\ajorg\Solwise V4` was not touched. File:line
references point at `25c2829`.

Companion documents: [COST_AUDIT.md](COST_AUDIT.md), [VERIFICATION_AND_OPERATIONS.md](VERIFICATION_AND_OPERATIONS.md).

## 1. Overall condition

A carefully built, heavily tested single-server product: 345 source files (~81k lines), 419 test files, **7,403 tests
passing at baseline with 0 failures**. The security posture is better than typical for its stage: object-level checks
exist on every id-taking route reviewed, webhooks verify signatures before storing, CSRF and security headers are
everywhere, outbound fetching is SSRF-hardened, and paid AI goes through a reserve-then-settle ledger.

The weak points are the edges where something fails halfway: a background thread that dies, a provider call that succeeds
and a database write that doesn't, a recovery check that matches the wrong record. Others: operational visibility (no
logging configuration, no request correlation, a health check that can't see failing jobs), and cost controls that are
sound per user but **not app-wide for Google Places**, with **live cap values unknown**.

Everything was verified with automated tests and provider fakes. **No live workflow was exercised and no live data was
read in this audit**, so the "live" column of the matrix below is from the owner's own release notes, not from this audit.

## 2. Architecture (as found)

- **Runtime:** Python 3.13, Flask 3.1.3, Waitress (one process, 8 threads), `anthropic` 2.13.0, `stripe` 12.5.1,
  `cryptography`, `pypdf`. Pinned in `pyproject.toml` and the `Dockerfile` (a test checks they match). No lockfile
  for transitive dependencies (the image installs pinned top-level packages only).
- **Data:** about 19 SQLite files under `/data/Gambit` (`crm.db` v18 holds agencies, clients, contacts, messages, outbox,
  automations, invoices; plus `outreach.db`, `ai_usage.db`, `books.db`, `chat.db`, `reports.db` and others). Each store
  runs its own forward-only migrations at open.
- **Background work:** one messaging worker thread (lease row in `crm.db`, 15 s tick) runs the outbox, automations, AI
  replies, agents, webhook retries and periodic back-fills; outreach runs and detail lookups run in daemon threads;
  host cron runs the nightly backup, `ops_check`, the encrypted off-site export and the weekly places build.
- **Edge:** a Cloudflare tunnel (pinned image digest) to `127.0.0.1:5000`; no inbound ports except SSH.
- **Auth:** Supabase (GoTrue) email/password, opaque server-side sessions, HttpOnly/SameSite=Lax/Secure cookies;
  Google sign-in. Tenancy: agencies → members (owner/admin/member/client) → clients; one `CrmService` with an actor for
  every CRM read/write.
- **AI:** Claude (outreach, Sol replies, agents, describe), Groq gpt-oss (financial features), optional OpenAI. Model ids
  and prices come only from the environment; `deploy/set-claude.sh` writes `claude-sonnet-5-5` at $2/$10.
- **Integrations:** Twilio and Amazon SES/SNS/S3 per agency, Retell (webhook in), Stripe (platform billing + each agency's
  own Stripe), Google Calendar/Gmail OAuth, Calendly (read only), Google Places, OpenStreetMap/Overpass and a self-built
  places database.
- **CI/CD:** no CI configuration in the repository (`.github/` absent). Deploys are manual (`docs/deploy-lightsail.md`).

## 3. Feature matrix

Status key: **VT** = verified working by automated tests with provider fakes (this audit ran them); **Live (owner)** =
the owner's release notes say it was seen working on solwise.org (not re-checked here); **Unverified** = no evidence either
way; **Off** = present in code but switched off / not configured according to the notes.

| Feature | Entry point | Backend path | Dependencies | Verification | Status | Issue |
|---|---|---|---|---|---|---|
| Sign up / in / out, sessions | `/signup`, `/login`, `/logout` | `web/app.py`, `auth/` | Supabase | `test_auth.py` | VT; Live (owner) | Open redirect via tab in `next=` (**fixed**, F1) |
| Access gate | `/access` | `web/app.py:1207` | — | `test_auth.py` | VT | same redirect |
| Agency CRM (clients, contacts, tags, notes, consent, CSV) | `/agency*` | `crm/service.py` | `crm.db` | CRM test files | VT | None found |
| Inbox, texts, email, calls | `/agency/c/<id>/inbox` etc. | `messaging/` | Twilio, SES per agency | messaging test files | VT; email Live (owner 2026-12-08); texts not live (no number) | F3, F4 (**fixed**), F9, F10 |
| Outbox and worker | worker thread | `messaging/outbox.py`, `worker.py` | `crm.db` | `test_messaging_outbox.py` | VT | F5 (**fixed**) |
| Automations, pipelines, deals | `/agency/c/<id>/automations` | `automations/` | worker | automation tests | VT | — |
| AI agents (keep the conversation going) | automation AI step, inbound replies | `automations/agents.py` | Claude | `test_agents.py`, `test_agent_skills.py` | VT; Live (owner, email, 2026-12-08) | F11 (cap counts only written messages) |
| Sol replies (texts, chat) | inbound | `messaging/ai_replies.py` | Claude | `test_ai_replies.py` | VT; live state unknown | — |
| Outreach (find, research, draft, send via Gmail) | `/work/outreach*` | `outreach/runs.py` | Claude, Places, OSM, Gmail | outreach tests | VT; Live (owner) | F2 (**fixed**); Places app-wide cap (**fixed**) |
| Free client report (signed out) | `POST /report` | `leadreport/` | places DB / Overpass | report tests | VT; live depends on places DB | Public Overpass refuses automation (owner note) |
| Booking, forms, website chat | `/b/*`, `/f/*`, `/w/*` | `capture/` | Google Calendar | capture tests | VT | Chat rate limit is per `remote_addr`, in memory (not checked behind the tunnel) |
| Invoices, card payments, retainers | `/pay/*`, `/hooks/stripe/<agency>` | `money/` | agency Stripe | money tests | VT | — |
| Platform billing and tiers | `/billing*`, `/billing/webhook` | `billing/`, `web/billing_routes.py` | Stripe | billing tests | VT; webhook active (owner) | Usage-count failure is swallowed (F12) |
| Retell AI receptionist results | `/hooks/retell` | `results/` | Retell | results tests | VT | Not live (no Twilio number) |
| Monthly client reports | `/agency/results` | `results/` | SES | tests | VT | — |
| Financial uploads, insights, report chat | `/financials*` | `books*`, `insights/` | Groq | many tests | VT | — |
| Deep research / research | `/deep-research*` | `research/` | Groq, safe fetcher | tests | VT | `research/service.run_research` and `discover_website` are not ledgered, and **no caller was found** (Groq, browser search); kept, see 6 |
| Workspace, plans | `/work*` | `workspace/` | — | tests | VT | — |
| Client phone app | `/app` | `web/client_app.py` | — | tests | VT | — |
| Backups, ops check, off-site export | cron | `backup.py`, `ops_check.py`, `deploy/*.sh` | S3 | `test_backup*`, ops tests | VT; nightly runs reported in notes | **No restore drill from S3 recorded** |
| Calendar OAuth (Google, Calendly) | `/connect/*` | `integrations/` | Google | tests | VT | OAuth settings not added on the server (CLAUDE.md) → **Off** |
| Texts, calls, A2P | — | `messaging/` | Twilio | tests | VT | **Off**: no client has a number or A2P approval |

Business analytics checks (the finance and books engines): the brain notes and tests show deliberate handling. Values
are "stated figures only", missing values are flagged instead of becoming zero, and AI explanations are evidence-checked.
This audit did not re-derive those engines and found no new defect there.

## 4. Findings by severity

No P0 (data exposure, unauthorized access, data loss or uncontrolled spend) was found in the reviewed paths.

| ID | Sev | Finding | Evidence | Status |
|---|---|---|---|---|
| F1 | P2 | **Open redirect**: `safe_redirect` allowed control characters, so `next=/%09/evil.test` passed. Browsers drop the tab and go to `//evil.test` after sign-in (`/access`, `/login`, `/signup`) | `auth/security.py:45-57`; reproduced: `safe_redirect("/\t/evil.test")` returned it unchanged; Werkzeug emits it as `Location` | **Fixed** + 4 test cases (`tests/test_auth.py`) |
| F2 | P2 | **Crashed outreach run locks the owner out**: sender, area and known-business lookups and the final save ran outside the run's try; an error killed the thread with the run left `running`, and `create_run` refuses while one runs. Only a restart cleared it | `outreach/runs.py:297-333,722`, `outreach/store.py:308` | **Fixed** (wrapper always sets a final status) + 2 tests reproducing both cases |
| F3 | P2 | **Sent email recorded as failed**: after SES accepted an email, the usage/subject write could raise (e.g. `database is locked` after 15 s). The row stayed `sending` with no provider id and, with no email finder, was failed as "uncertain" 10 minutes later. Results: a delivered email shown as failed, a likely duplicate on resend, bounces unmatched. Same pattern for texts | `messaging/email_send.py:92-98`, `sms.py:111-115`, `outbox.py:268-319` | **Fixed** (bookkeeping failure is logged, not fatal) + test |
| F4 | P2 | **SMS recovery can mark an unsent text as sent**: Twilio's `DateSent>` filter is by day, and the finder matched on recipient and body only. An identical reminder sent that morning "proved" the stuck one went out | `messaging/sms.py:119-129`, `twilio.py:120` | **Fixed** (skip texts created before the claim, and SIDs already stored) + 3 tests |
| F5 | P2 | **Healthy worker reported dead**: the heartbeat beat only before outbox rows and periodic jobs. A few slow Claude calls in AI replies or agents could pass the 2-minute limit, so `/healthz` returned 503 and every agency got a "worker stopped" alert | `messaging/worker.py:71-75`, `runtime.py:56`, `public_routes.py:31-32` | **Fixed** (beat between tick jobs) + test |
| F6 | P2 | **No logging configuration**: INFO lines were dropped and warnings had no time or source; many handlers log only the exception type | no `basicConfig` anywhere; `web/app.py:1748` | **Partly fixed**: timestamped, leveled logging set up at start (`GAMBIT_LOG_LEVEL`) + 3 tests. Still open: request ids, tracebacks on handlers that log only the type |
| F7 | P1 (cost) | **Google Places had no app-wide cap**: 30 requests per owner per day at about $35 per 1,000 (Enterprise fields) with nothing for the server as a whole | `outreach/places.py:24-27,77-79` | **Fixed**: `GAMBIT_GOOGLE_PLACES_APP_DAILY` (default 150) + 2 tests |
| F8 | P3 | **SES/SNS hooks pick the agency from the message body**: any agency with a registered AWS account can publish a signed message naming another agency's bucket/key or SES message id | `web/hooks_routes.py:109`, `messaging/email_inbound.py:144-180` | **Open, needs a decision**: interacts with the shared sending domain work in `Solwise V4`. Fix = require the topic's account to equal the matched agency's `aws_account_id` |
| F9 | P3 | Email "sending" rows can't be checked with SES, so recovery fails them blindly; the outbox docstring overstates recovery | `outbox.py:2-3,304` | Open (smaller after F3) |
| F10 | P3 | A webhook retry can run twice if the handler succeeds but `mark("done")` fails; inbound texts are protected by a unique provider id, status/call handlers may not be | `worker.py:78-82` | Open |
| F11 | P2 (cost) | The agent daily cap counts only rows with a written body: paid calls that end in hand over, no contact or a failed check are not counted | `automations/agents.py:730-733` | Open |
| F12 | P3 | Billing usage failure swallowed (only the type logged); suspension check fails open | `web/app.py:559-565`, `web/agency_routes.py:480-488` | Open |
| F13 | P3 | Unbounded reads: one conversation loads every message, call and form; `engine.run_due` slices in Python | `messaging/service.py:276-291`, `automations/engine.py:43-48` | Open |
| F14 | P3 | The main `live` DB and `outreach.db` run without WAL (outreach is written by background threads and requests); some stores have no explicit timeout | `db/connection.py:72`, `outreach/store.py:245` | Open |
| F15 | P3 | No `Strict-Transport-Security` header from the app | grep | Open; check whether Cloudflare adds it before changing |
| F16 | P3 | `/healthz` returns OK while every tick job fails, and cannot see dead outreach threads | `public_routes.py` | Open |
| F17 | P3 | Claude SDK `max_retries=1` contradicts the "no retries" rule and can bill a timed-out call twice | `outreach/claude_client.py:86`, `insights/ledger.py:15` | **Owner decision** |

Checked and found sound (so they need not be re-checked): conversation, message, media, deal, stage, form, booking,
invoice and approval ids are scoped to client and agency; owner scoping in workspace, outreach and financials; Twilio
HMAC per account plus ownership; SNS certificate and signature; Retell HMAC with a 5-minute window; Stripe
`construct_event` and dedupe; CSRF on every POST (public routes use signed tokens); CSP with nonces, XFO, nosniff, no-store;
SSRF guards (resolved-IP checks, port 80/443, pinned connections, redirect re-checks); no `|safe` on user data; no PII
in logger calls; atomic outbox claims, idempotency keys, unique provider ids; booking re-checked inside `BEGIN IMMEDIATE`;
the AI ledger reserve is atomic.

## 5. Changes made (branch `audit/2026-12-07-fixes`, uncommitted)

| File | Change |
|---|---|
| `src/gambit/auth/security.py` | refuse control characters in redirect targets (F1) |
| `src/gambit/outreach/runs.py` | `execute` wraps the run so it always ends with a final status (F2) |
| `src/gambit/messaging/email_send.py`, `sms.py` | a failed bookkeeping write after the provider accepted no longer leaves the row `sending` (F3) |
| `src/gambit/messaging/sms.py` | finder skips texts created before the claim and SIDs already stored (F4) |
| `src/gambit/messaging/worker.py` | beat between tick jobs (F5) |
| `src/gambit/web/app.py` | `configure_logging()` at start (F6) |
| `src/gambit/outreach/places.py`, `store.py` | server-wide daily Places cap (F7) |
| `deploy/env.example` | documents `GAMBIT_GOOGLE_PLACES_APP_DAILY`, `GAMBIT_LOG_LEVEL` |
| tests | 16 new tests in `test_auth.py`, `test_outreach_runs.py`, `test_messaging_email.py`, `test_messaging_outbox.py`, `test_outreach_pro_places.py`, new `test_logging_setup.py` |

No schema changes, no new dependencies, no changes to live data.

## 6. Not removed

`research/service.run_research` and `research/discovery.discover_website` (Groq with browser search, not ledgered) have no
caller found in `src/gambit/web` or `scripts`, but other code and tests import them, and the brain notes describe
one-click research as a feature. They were left in place. Before deleting, confirm no route, admin command or external
script uses them.

## 7. Decisions and access needed from the owner

1. **Read-only production access**, to confirm the deployed commit, the live AI caps, models and prices (names and
   numbers only), and ledger and Places aggregates (queries in COST_AUDIT §6). Without it, all costs stay estimates.
2. **F8**: decide how inbound-email and SES-event routing should tie to the signing AWS account once the shared sending
   domain lands.
3. **F17**: keep the SDK retry (more resilient, possible double charge) or set `max_retries=0` (matches the documented rule).
4. **Places app cap default** (150 a day, about $5 a day at most): keep, raise or lower.
5. **Model for Sol replies and agents**: if cost matters, run a small quality comparison of Haiku 5.5 against Sonnet 5.5
   on redacted real conversations before switching (approve a bounded paid eval first).
6. Commit, PR and deploy of the fixes: waiting for your OK, per the project rules.

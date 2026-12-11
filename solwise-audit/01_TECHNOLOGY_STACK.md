# 01 — Technology stack inventory

Audit date 2026-12-07 (US Pacific; server clock already 2026-12-08 UTC). Read-only. Code base: `main` at the PR #95 merge
(`docs/release-94` worktree), the same code that is deployed. Labels: **V** = VERIFIED, **E** = ESTIMATED, **I** = INFERRED,
**U** = UNKNOWN.

## 1. Summary of the 15 questions

| # | Question | Answer | Label |
|---|---|---|---|
| 1 | Languages | Python 3.13 (345 modules, 81,476 lines in `src/`), Jinja2 HTML templates, vanilla JS/CSS, SQL (SQLite), shell (deploy) | V |
| 2 | Frameworks | Flask 3.1.3 (server-rendered pages, no SPA), Waitress 3.0.2 WSGI server | V |
| 3 | Hosting | One AWS Lightsail 2 GB instance (us-west-2, 2 vCPU, $12/month plan), Docker Compose with 2 containers (`app`, Cloudflare `tunnel`) | V |
| 4 | Database | 19 SQLite files under `/data/Gambit` (8.6 MB in total on 2026-12-08), one per store; forward-only migrations at open | V |
| 5 | Auth | Supabase Auth (email + Google sign-in) behind `GAMBIT_AUTH_ENABLED=1`; server-side sessions in `sessions.db`; CSRF and `safe_redirect` in `auth/security.py` | V |
| 6 | Cloud services | AWS Lightsail, S3 (off-site encrypted backup), SES/SNS (per-agency keys), Cloudflare tunnel + DNS | V |
| 7 | External APIs | Anthropic, Groq, OpenAI (configured, idle), Google Places, Stripe, Twilio, Supabase, Google/Calendly OAuth, OSM Overpass/Nominatim, Retell webhooks — see `03` | V |
| 8 | AI providers | Anthropic Claude Sonnet 5.5 (primary paid), Groq gpt-oss-20b/120b (cheap tasks), OpenAI gpt-5.4-mini (configured, not selected). No Bedrock, Azure, Gemini, NIM, Hugging Face, local models, embeddings | V |
| 9 | Orchestration | None (no LangChain/LiteLLM). Hand-written clients: Anthropic SDK 2.13.0 for Claude; stdlib `urllib` for Groq/OpenAI | V |
| 10 | Agent workflows | Outreach run pipeline (thread), automation "agents" (worker tick), AI replies (worker tick), Sol helper (≤3-call Groq tool loop) — see `05` | V |
| 11 | Background processing | In-process daemon threads: messaging worker (5 s tick, 60 s lease, watchdog), outreach run threads; host cron for backup/export/places | V |
| 12 | Storage/retrieval | SQLite + JSON folders; local OSM places DB (`/data/places/places.sqlite`, weekly Geofabrik rebuild). No vector store, no embeddings, no cache server | V |
| 13 | Observability | Python logging to container stdout (timestamped since PR #94), `/healthz` with worker heartbeat, email error alerts, `ops_check` after backup. No APM, no metrics, no external uptime probe, no CloudWatch | V |
| 14 | Deployment | Manual: `git archive` or `git pull` → `docker compose up -d --build`; backup first. No CI (`.github/` absent) | V |
| 15 | Monetization | Stripe subscriptions (Starter/Growth/Operator legacy SKUs + Leads $49 / Agency $97 / Agency Pro $197 monthly per notes), grants/codes, per-agency Stripe resale with 0–300 % markup; AI ledger with per-user and per-app dollar caps | V (code) / V (0 live subscriptions) |

## 2. Component inventory

| Component | Purpose | Status | Key dependencies | Paths |
|---|---|---|---|---|
| Web app | All pages and JSON routes | Live | Flask, Waitress | `src/gambit/web/` (app.py 1,793 lines) |
| Auth | Sign-in, sessions, CSRF, beta access codes | Live | Supabase | `src/gambit/auth/` |
| Billing | SaaS plans, Stripe checkout and webhooks (event-id dedupe table), grants and codes | Live, 0 paying subscriptions | stripe 12.5.1 | `src/gambit/billing/` |
| Financial analytics | Upload books/sales/PDF, P&L, balance sheet, AI interpretation and chat | Live (original product) | Groq, pypdf, Tesseract | `src/gambit/insights/`, `pdf_import/`, `books_store/`, `sales_import/` |
| Agency CRM | Agencies, clients, contacts, inbox, templates, approvals, invoices | Live (1 agency, 3 clients, 1 contact) | — | `src/gambit/crm/` |
| Messaging | SMS/email send and receive, outbox, worker | Live (`GAMBIT_MESSAGING_MODE=live`) | Twilio, SES/SNS per agency | `src/gambit/messaging/` |
| Automations + agents | Rules engine; AI agent steps (`GAMBIT_AI_AGENTS` set) | Live, low use (7 agent calls in Dec) | Claude | `src/gambit/automations/` |
| AI replies (Sol) | Answers inbound customer SMS/web chat | Enabled, no calls recorded | Claude | `src/gambit/messaging/ai_replies.py` |
| Outreach | Lead discovery, research briefs, drafts, follow-ups | Live (the main paid-AI consumer) | Claude, Places, OSM, site fetch | `src/gambit/outreach/` |
| Free client report | Public lead report | Live | OSM, site fetch | `src/gambit/leadreport/` |
| Onboarding brief | Anonymous questionnaire → AI brief | Live | Groq | `src/gambit/brief/` |
| Money / resale | Agency invoices, retainers, AI/messaging rebilling | Live (code) | Stripe per agency | `src/gambit/money/` |
| Backups | Nightly SQLite backup + integrity check, encrypted S3 export | Live | cryptography, rclone | `src/gambit/backup.py`, `deploy/*.cron` |
| Website research / discovery / deep research | Groq browser search | **Dormant** (no route) | Groq | `src/gambit/research/` |
| `src/agents/` | Markdown task specs only | **Not code** | — | `src/agents/` |

## 3. Intended capabilities vs reality

| Intended capability | Reality | Label |
|---|---|---|
| AI business consulting | Workspace advisor chat + Sol helper (Groq 20b) | V — partial |
| Financial / operational analytics | Implemented (uploads, P&L, balance, interpretation) | V — functional |
| Business data interpretation | Implemented (Groq) | V — functional |
| Lead generation | Implemented (OSM + Places + Claude web search) | V — functional |
| Prospect research and enrichment | Implemented (Claude briefs, details lookup) | V — functional, the cost driver |
| Sales automation | Automations + agents | V — functional, early |
| Email drafting and outreach | Implemented; drafts approved by a human; 0 rows in `sends` | V — functional, unproven in production |
| Marketing campaign management | Follow-up sequences only; no campaign module | I — partial |
| Website creation and curation | **Not implemented** (no generator found) | V — absent |
| CRM and pipeline | Implemented | V — functional |
| Business intelligence | Reports and dashboards from SQLite | V — functional |
| Autonomous agents | Bounded automation agents (reply turns 0–3, listen 1–7 days) | V — semi-autonomous |
| Strategic recommendations | Chat only | I — partial |
| Business process automation | Automations engine | V — functional |

## 4. Duplication, unused parts, complexity

| Finding | Evidence | Label |
|---|---|---|
| Two outreach LLM providers maintained (Claude and OpenAI); OpenAI key and prices are still configured in production but not selected since Nov | env names in live container; `outreach/config.py:84-125`; ledger: 8 OpenAI calls, all Nov | V |
| Three web-search paths: Claude `web_search`, OpenAI `web_search`, Groq `browser_search` (dormant) | `claude_client.py`, `openai_client.py`, `research/discovery.py` | V |
| Dormant research modules imported for folders only; `insights/metering.py` `RunMeter` unused | `web/app.py:81-86` | V |
| Legacy SaaS SKUs (Starter/Growth/Operator monthly+yearly) still configured beside agency tiers | env names only | V |
| No unused Python dependencies (6 runtime packages, all imported) | `pyproject.toml` | V |
| Complexity is moderate for a solo founder: 19 SQLite files, ~2,000-line modules (`crm/service.py`, `web/app.py`, `web/financials.py`) | file sizes | V |
| Git: 409 commits from 2026-10-13 to 2026-12-07; tests 401 files (~75k lines; 7,418 passing on 2026-12-07) | `git log`; earlier audit run | V |

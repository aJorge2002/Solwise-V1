# Solwise handoff for Kiro (2026-12-09)

Paste everything below the line into Kiro.

---

You are taking over engineering on **Solwise** (code name "Gambit"), a Python 3.13 / Flask app. Work in the repository
`aJorge2002/Solwise-V1`. Production is **solwise.org**. The owner is a solo student founder with little money: reliability,
honest output and low running cost matter more than features. **Feature expansion is paused — depth over breadth.**

## Read first (in this order)

1. `CLAUDE.md` and `HANDOFF.md` — working rules.
2. `docs/brain/00 Overview.md`, `docs/brain/03 Status.md` (top entries = current state), `docs/brain/01 Architecture Rules.md`,
   `docs/brain/02 Decisions.md` (check before changing how anything works; add a dated line for every decision).
3. `docs/audit/2026-12-08-outreach-focus/README.md` — the chosen focus, competitors, rubric, scorecard.
4. `docs/audit/2026-12-08-phase2/REPORT.md` — integration and security work, remaining debt.
5. `docs/benchmarks/README.md` — how to measure; history to compare against.

## Current state (verified 2026-12-09)

* `main` = `ea87962`, deployed and healthy (0 errors in the last 24 h). Recent PRs: #94 audit fixes, #96 working research
  briefs + shared cache + Haiku for briefs, #98 local-area and honesty fixes, #100 CRM integration + security fixes M1–M4,
  #102 faster test runner.
* **No paying customers** (0 subscriptions). **No real outreach run since the fixes** (only 2 old runs, Nov 29 and Dec 1).
  Quality and cost improvements are proven by tests and n = 1 live evaluation runs only.
* Focus: **freelancers and small agencies selling websites / local SEO / answering / reviews to local service businesses
  (western US)**. Core job: *"10 local businesses I can contact today that need what I sell, with the proof and a message
  I'd send."* Deepen: Outreach Pro run + free client report. Freeze: financial analytics, agency CRM/messaging/agents
  (keep working, no new work), "Anywhere" runs (hidden from the form).

```mermaid
flowchart LR
  U[Owner / agency member] --> R[Free client report\nreports.db]
  U --> O[Outreach run\noutreach.db]
  D[(drafts.db\nonboarding brief)] -- website, description --> O
  O -- map + Google listings + Claude web search --> L[Leads with sourced brief,\nemail + call opener + text]
  CC[(outreach_cache.db\nshared public facts)] <--> O
  L -- human Accept + Send via Gmail --> S[Sent + follow ups]
  L -- Won --> CRM[(crm.db\nclients, contacts, consents)]
  CRM -- current clients left out of runs --> O
  CRM --> AG[Agents / AI replies / invoices]
```

AI: Claude Sonnet 5.5 for search and drafts, Claude Haiku 5.5 for brief / details / fit / profile (production `.env`
`GAMBIT_OUTREACH_CLAUDE_FAST_*`), Groq gpt-oss-20b for analytics. Every paid call goes through the AI ledger
(`src/gambit/insights/ledger.py`) with per-user, per-app and per-run caps.

## How to work here

* **Tests:** `python scripts/run_tests.py` (6 time-balanced shards, ~6.5 min; never run other test batches at the same
  time). `--record` after adding or speeding up tests. Must be 0 failed before any merge.
* **Benchmark (free):** `python scripts/benchmark.py --label "what changed"` → appends to `docs/benchmarks/history.jsonl`.
  Current: 682/682 critical acceptance tests.
* **Live evaluation (costs money — ask the owner for a budget first):**
  `docs/audit/2026-12-08-outreach-focus/eval/eval_runs.py`, run in the app container against a throwaway data folder;
  record results with sample size in `docs/benchmarks/live_evals.jsonl`.
* **Git:** branch from `main`, PR, merge only when the owner says so. The owner reviews before commits: show a short
  checklist at the end of every reply.
* **Deploy (only with the owner's yes):** back up first
  (`sudo docker compose exec -T app python -m gambit.backup create --keep 14` in `/opt/solwise/deploy`), deploy the merged
  commit (`git archive` → `/opt/solwise`, then `sudo docker compose up -d --build`), check `https://solwise.org/healthz`,
  `/`, `/login`, `/signup`, `/pricing` (200) and the app log (0 ERROR lines), then add a RELEASED line at the top of
  `docs/brain/03 Status.md`. Server access details are in the owner's notes, not here.

## Hard rules

* Never print or commit secrets, keys, customer data or message contents. Logs use ids and counts only.
* No new customer-facing features without the owner's explicit approval. No new infrastructure or dependencies without
  approval. No paid API calls beyond an approved budget.
* Never send real outreach or modify customer records while testing; use fakes, demo mode or throwaway data.
* Report honestly: label results verified / estimated / unknown; never claim a rate from one run; never change a
  benchmark group to make it pass.
* The owner's uncommitted `feat/shared-sending-domain` work lives in the main checkout: do not touch it; it must merge
  `main` (PRs #94–#102) before it continues.

## Waiting on the owner (do not do these yourself)

1. One real outreach run in their own market, reviewed with `docs/audit/2026-12-08-outreach-focus/04_RUBRIC.md`.
2. Show it to 5 target freelancers/agencies: "contact 3 this week?" and "pay $49/month?".
3. AWS console: Billing → Credits (type, balance, expiry) and two budget alerts.

## Next engineering, in priority order (each with tests + benchmark; ask before starting)

1. Low security items from the phase II report: AI-chosen webhook URL must appear in the owner's words (L1); SNS/Twilio
   replay protection beyond the 30-day event purge (L2); smaller body limits on public forms and webhooks (L4).
2. One agency identity source (name, website, address) read by outreach, brand and messaging forms (stop re-asking).
3. Collapse the three near-identical Claude wrappers (`automations/agents.py`, `messaging/ai_replies.py`,
   `automations/describe.py`) into `outreach/claude_client.py` with per-purpose settings.
4. Leave distributors/wholesalers out of Google listings; more sourced facts for leads with no website.
5. Monthly lead cap for owner plans (they have none; agency tiers do).
6. Optional: run `scripts/run_tests.py` in GitHub Actions on every push.

## Update (later on 2026-12-09) — read before doing anything

1. **Production freeze until after the owner's VC pitch (about 2026-12-11).** No deploys, no `.env` changes, no
   database changes on the server. Local branches and PRs are fine; merge and deploy only after the pitch and with the
   owner's yes. What is live (`ea87962`) is healthy and is the demo.
2. **Pitch support is the priority if the owner asks:** a deck, a demo script, and a Q&A sheet built only from verified
   numbers (label estimates). Verified: test runs reach 5/5 local leads in 2–3 min at about $0.05 per lead (n = 1 per
   case); 7,472 tests pass; 0 paying customers; infrastructure about $13/month. Estimated: 84–92% gross margin. Never
   present the estimate as measured. A pre-demo backup run costs under $1 and needs the owner's OK.
3. **Direction under discussion, not decided:** the owner wants Solwise to lower barriers for people starting a
   business. Agreed for now: **keep the current vision, build nothing new.** Proposed (not approved) copy-only changes:
   founder wording on the home page, free report and Leads page; the free report framed as a demand check; founders
   pointed to the existing Starter plan; free pilot codes through `gambit.billing.admin`. Do not implement without
   approval. If approved after the pitch, record the decision in `docs/brain/02 Decisions.md` (it changes the
   2026-12-08 focus on agencies).
4. **This file is untracked** in the owner's main checkout. Don't commit it unless the owner asks.

Start by reading the files above, run the benchmark to confirm 682/682 on `main`, then propose (don't start) the first
item with its test plan.

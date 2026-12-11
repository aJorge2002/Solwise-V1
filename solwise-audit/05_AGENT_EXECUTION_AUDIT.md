# 05 — AI agent execution audit

System prompts are proprietary and are **not reproduced**; only their inputs are described.

## 1. Agent / workflow table

| Workflow | Objective | Trigger | Input | Output | Tools | Model | Max iterations / calls | Max tokens | Timeout | Retry | Budget | Human approval | Termination | Label |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Outreach run** (`outreach/runs.py`) | Find, research, qualify and draft for local leads | User clicks Run → thread `outreach-run-<id>` | Trades, places, sender profile | Prospects, evidence, drafts | Claude web search, OSM, Places, site fetch (3 pages/site) | Sonnet 5.5 | Search rounds 4 (Pro 8); briefs per candidate; 1 repair per draft | per call 3k–6k out | Wall 1,200 s (Pro 1,800 s); 90 s per call | SDK 1 retry; run marked failed on crash (PR #94) | **Run cap** `max($3 cfg, min(leads × $0.30, $6))` reserved through the ledger | **Yes**: drafts must be approved before any send | Budget, wall time, user stop, done | V |
| **Details later** (`runs.py:257`) | Fill missing phone/address | Run or Approve click | Lead name/site | Phone, address | Claude web search ×3 | Sonnet 5.5 | 1 call per lead | 3k | 90 s | SDK 1 | Ledger reserve (60k assumed in) | n/a | One call | V |
| **Automation agent** (`automations/agents.py`) | AI step inside an automation (reply to a lead, listen, hand over) | Form, appointment, inbound message → job parked → worker tick | Last 6 messages | Message to contact or hand-over | none (no tools) | Sonnet 5.5 (fallback model var) | Reply turns 0–3; listen 1–7 days; **200 written messages per client per day** | 1,500 → 3,000 | 90 s; tick ≤ 5 jobs / 20 s | SDK 1 | Ledger owner `agency:<id>`; cost rebilled to the client | Configurable per agent; hand-over to a human | Turns exhausted, listen window ends, hand-over, cap | V |
| **AI replies (Sol)** (`messaging/ai_replies.py`) | Answer inbound SMS / web chat | Inbound webhook → job → worker tick | Last 12 messages (redacted) + ≤ 4,000 chars "what Sol knows" | Reply message | none | Sonnet 5.5 (fallback var) | **6 answers per conversation per 24 h** | 1,000 → 3,000 | 90 s; tick ≤ 5 jobs / 20 s | SDK 1 | Ledger `ai_reply`, rebilled | No per-message approval (I: sends automatically when enabled) | Cap, hand-over | V (caps) / I (auto-send) |
| **Automation builder** (`automations/describe.py`) | Build an automation from text | User POST | Description | Automation JSON | none | Sonnet 5.5 | 1 call; 20 per agency per day | 3,000 | 90 s | SDK 1 | Ledger | User saves the result | One call | V |
| **Sol helper** (`insights/sol.py`) | Answer app questions with figures | User question | Question + figures | Answer | Figures, arithmetic, 1 business search (OSM), guide | Groq 20b | **≤ 3 model calls** | 1,500 per call | 60 s | none | Ledger; 30 questions/user/day | n/a | MAX_CALLS | V |
| Financial chat / interpretation / PDF read / second check / workspace / onboarding | Single-shot analytics | Click / upload / anonymous form | Metrics, masked text | JSON | none | Groq 20b (120b for column mapping) | 1 call (+1 fallback for 120b → 20b on 429) | 500–8,000 | 12–60 s | none | Ledger caps; daily per-user counts | n/a | One call | V |

State/memory: everything is in SQLite (runs, prospects, evidence, drafts, conversations, agent jobs, worker lease). There
is no long-term vector memory. Security restrictions: site fetches pin public IPs, honour robots.txt, 1 MB/page, 3
redirects; agents have no tools, so prompt injection from an inbound message can only shape the reply text (I).

## 2. Cost-risk checklist

| Risk | Present? | Evidence | Label |
|---|---|---|---|
| Infinite / repetitive loops | No — all loops have hard counts (search rounds, turns, MAX_CALLS) | code caps | V |
| Duplicate tool calls / repeated searches | **Partly** — no cache of candidate searches or briefs between runs of the same area/trade | `runs.py` | V |
| Unnecessary model invocations | **Yes** — briefs are written for candidates before fit is known (Dec run: 30 found, 24 briefs ≈ $2.88, 1 draft) | ledger + runs table | V |
| Unbounded context | No — every call has character caps; briefs average 44k input tokens (search results) | ledger | V |
| Reprocessing whole documents | PDF read up to 24k chars once per click; interpretations cached | code | V |
| Excessive reasoning | Effort low on most calls; thinking tokens are inside output counts (brief avg ~1k output) | ledger | V |
| Multiple agents doing identical work | No | — | V |
| Uncontrolled parallelism | One run per owner at a time (`RunActive`); worker 5 jobs/tick | code | V |
| Expensive fallback chains | Anthropic server-side fallback (same price class); no cross-provider chains | code | V |
| Excess retries | **SDK `max_retries=1`** on Claude: a timed-out-but-billed call can be billed twice and recorded once | `claude_client.py:86` | V (code) / U (frequency) |
| Background agents with no output | Agent cap counts only messages written (`agents.py:730`); calls ending in hand-over are not counted toward the 200 cap (ledger dollars still bound them) | code | V |
| Embeddings / cache invalidation / duplicate cron | No embeddings; cron jobs unique | deploy/*.cron | V |

**Every paid workflow has a financial ceiling** via the ledger (per-user daily $3, app daily $10, app monthly $50 as
configured live) plus the per-run cap. (V — live env values read 2026-12-08.) The **$50/month app cap** is the effective
hard stop today: it would block all paid AI after ~16 Pro runs in a month.

## 3. Fan-out of one user action

| Action | Model calls | External requests | DB writes | Jobs |
|---|---|---|---|---|
| One Pro outreach run (observed Dec) | ≈ 4–8 search + ~24 brief + up to N draft (+ repair) + fit/details | ≈ 70 Claude web searches, up to 30 Places requests/owner/day, ≤ 3 page fetches per site | ~hundreds (prospects, evidence, events, ledger) | 1 thread (+ details thread) |
| One inbound SMS with AI replies on | 1 | 0 (send via agency Twilio) | ~5 | 1 worker job |
| One automation agent turn | 1 | 0–1 send | ~5 | 1 worker job |
| One Sol question | ≤ 3 Groq | ≤ 1 OSM query | ~2 | 0 |

## 4. Execution diagrams

```mermaid
flowchart TD
  U[User clicks Run] --> R{Ledger reserve run cap}
  R -- over cap --> X[Refuse]
  R --> S[Search rounds 4 or 8: Claude + web_search x6]
  S --> P[Places Text Search per trade x place, 30/owner/day, 150/app/day]
  P --> C[Candidates merged with OSM]
  C --> B[Brief per candidate: Claude + web_search x3  ~$0.12]
  B --> F[Fit judgement / site fetch]
  F -->|qualified| D[Draft email + repair: Claude ~$0.01]
  F -->|not qualified| H[Held/skipped]
  D --> A[Human approves] --> O[Outbox -> agency SES/Twilio]
  B -. budget or wall time reached .-> E[Run stopped, drafts kept]
```

```mermaid
flowchart LR
  I[Inbound SMS/email/form] --> W[Webhook stores message] --> J[Job queued]
  J --> T[Worker tick every 5 s, max 5 jobs/20 s]
  T --> G{Caps: 6/conv/24h replies, 200/client/day agent, ledger $}
  G -- blocked --> HO[Hand over / skip]
  G --> M[Claude Sonnet 5.5, no tools, effort low]
  M --> L[Ledger settle + rebill to client] --> SND[Outbox send via agency keys]
```

```mermaid
flowchart LR
  Q[User question / upload] --> CAP{Per-user daily counts + ledger} --> GQ[Groq gpt-oss-20b, <=3 calls with tools]
  GQ --> CACHE[(ai_interpretations / chat cache)] --> ANS[Answer]
```

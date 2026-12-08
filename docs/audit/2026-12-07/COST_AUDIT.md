# Cost audit (2026-12-07)

Scope: `origin/main` at `25c2829` (what the handoff says is live), plus the fixes on branch `audit/2026-12-07-fixes`.
Evidence classes used throughout: **A** = billing records, **B** = measured per-workflow usage, **C** = estimate from
stated assumptions, **D** = unknown, needs access.

**Headline: there is no A and no B in this audit.** The live AI ledger (`/data/Gambit/ai_usage.db`), the server `.env`
(which sets the real models, prices and caps) and the provider consoles (Anthropic, Google Cloud, AWS, Twilio) were not
read: a read-only SSH check was refused by this session's permission settings, and no billing exports were supplied.
Every dollar figure below is C (or a published list price). Section 6 lists exactly what would turn C into A/B.

## 1. Who pays for what

| Provider | Paid by | Key | Evidence |
|---|---|---|---|
| Anthropic Claude (outreach, Sol replies, agents, describe) | **Solwise** | server-wide `ANTHROPIC_API_KEY` | `automations/agents.py:45`, `messaging/ai_replies.py`, `deploy/set-claude.sh:18` |
| Groq (financial chat, Sol, interpret, uploads, briefs) | **Solwise** | server-wide `GROQ_API_KEY` | `research/groq.py:32-34`, `insights/ledger.py:41-47` |
| OpenAI (outreach alternative) | Solwise if set; `deploy/env.example` does not set it | `GAMBIT_OUTREACH_OPENAI_*` | `outreach/config.py:19-23` |
| Google Places (New) Text Search | **Solwise** | server-wide `GAMBIT_GOOGLE_PLACES_KEY` | `outreach/places.py:22-27` |
| Twilio (numbers, SMS, calls) | **Each agency's own Twilio account** (sub-account per client) | sealed per agency | `messaging/runtime.py:137-149` |
| Amazon SES / SNS / S3 (client email) | **Each agency's own AWS account** | sealed per agency | `messaging/runtime.py:148-149`. Note: the uncommitted shared sending domain work in `Solwise V4` would move some of this onto Solwise's own AWS account |
| Retell | Agency (webhook in only, no outbound calls from Solwise) | per agency | `results/retell.py` |
| Stripe | Fees on revenue; agencies' own Stripe for their clients | `STRIPE_SECRET_KEY` / per agency | `billing/`, `money/` |
| Infrastructure | **Solwise** | AWS Lightsail, Cloudflare tunnel, S3 off-site bucket | `deploy/compose.yml`, `03 Status.md` |

Agencies can resell AI and messaging usage to their own clients with a 0-300% markup (`money/resale.py:4-6`); AI calls
are added to the client's monthly usage (`messaging/ai_replies.py:315-321`). That income goes to the agency, not Solwise.

## 2. Prices used (official pages, checked 2026-12-07)

| Item | Price | Source |
|---|---|---|
| Claude Sonnet 5.5 (`claude-sonnet-5-5`, set by `deploy/set-claude.sh:18`) | $2 / $10 per MTok in/out | Anthropic model table (Claude API reference, cached 2026-11-03); same figures in `set-claude.sh` |
| Claude Haiku 5.5 (not used; comparison only) | $0.10 / $0.50 per MTok (up to 100K-token prompts) | same |
| Claude web search | $10 per 1,000 searches + tokens; failed searches not billed | https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool |
| Google Places Text Search Enterprise (the app's field mask asks for phone, website, rating) | $35 per 1,000, 1,000 free a month | https://developers.google.com/maps/billing-and-pricing/pricing (the page lists SKUs; the field-to-SKU mapping is on per-SKU pages and was **not** confirmed) |
| Google Places Text Search Pro | $32 per 1,000, 5,000 free a month | same |
| Twilio US long-code SMS | $0.0083 per segment out and in, plus carrier fees $0.0025-$0.005 | https://www.twilio.com/en-us/sms/pricing/us |
| Amazon SES | $0.10 per 1,000 out; inbound $0.10 per 1,000 + $0.09 per 1,000 chunks | https://aws.amazon.com/ses/pricing/ |
| Lightsail 2 GB instance | $12 a month; snapshots $0.05 per GB-month | https://aws.amazon.com/lightsail/pricing/ |
| Groq gpt-oss-20b / 120b | **Unverified**: groq.com/pricing showed no prices when fetched. Code assumes $0.075 / $0.30 per MTok (20b, "checked 2026-10-11", `insights/ledger.py:41-47`) and 2x that for 120b | — |

The code's own unit costs match these pages: SMS out 12,300 micro-dollars = $0.0083 plus about $0.004 carrier
(`messaging/sms.py:24`), email $0.0001 (`messaging/email_send.py:19`), number $1.15 a month (`messaging/numbers.py:16`, not
confirmed on the page).

## 3. Every billable call path (Solwise-paid)

| Provider | Feature | Trigger | Calls per trigger | Output cap | Retries | Ledger | Caps |
|---|---|---|---|---|---|---|---|
| Claude | Outreach search | user Run (daemon thread) | 1 per round; 8 rounds on Pro, else 4; web search `max_uses` 6 | 6,000 | SDK `max_retries=1` | yes, worst case reserved | run cap `max(GAMBIT_OUTREACH_RUN_MAX_USD, min(leads × $0.30, $6))`, `set-claude.sh` sets $3; one running run per owner |
| Claude | Research brief (Pro) | per candidate passing the free screen | 1; `max_uses` 3 | 5,000 | same | yes | run cap |
| Claude | Details lookup | per lead and on Approve | 1; `max_uses` 3 | 3,000 | same | yes | run cap; **Approve uses a fresh meter** |
| Claude | Draft write + 1 repair | per lead, and Approve | ≤ 2 | 4,000 | same | yes | run cap |
| Claude | Sol replies (texts, chat) | inbound message → worker | 1 per job | 3,000 | same | yes (`agency:<id>`) | 6 answers per conversation per 24 h (DB) |
| Claude | Agents | automation AI step + inbound reply turns | 1 per job, ≤ 3 reply turns per run | 3,000 | same | yes | 200 **written** messages per client per day (DB) |
| Claude | Describe an automation | user press | 1 | 3,000 | same | yes | 20 a day, **in memory** |
| Groq | Financial chat, Sol (≤ 3 calls), interpret, upload help, review, advisor, brief, PDF read | user press | 1-3 | 500-8,000 | none | yes, with credits | per-hour/day chat limits in memory + persisted ledger $ caps |
| Google Places | Outreach listings | during a run | one per (place × trade word) | 20 results | none | **no** | 30 per owner per day (persisted); **after this audit also 150 a day for the whole server** |

The ledger (`insights/ledger.py`) reserves the worst case inside `BEGIN IMMEDIATE` before each call and settles after, so
concurrent requests cannot both pass a dollar cap. Its default caps (`ledger.py:110-124`) are $0.10 per user per day,
$1 per user in total, $2 per day and $20 per month for the whole app; paid plans lift the per-user total and credits
(`web/billing_routes.py:95-99`), never the app's daily/monthly dollars. **The live values are unknown (D)**: if the
defaults are still in force, the whole app's AI spend is capped at $20 a month and one outreach search ($0.36 worst
case) is already over the per-user $0.10 daily cap.

## 4. Per-workflow cost (C: estimates from code limits and list prices)

| Workflow | Worst case per unit (code limits) | Assumed typical (C) | Basis |
|---|---|---|---|
| Outreach search round | 120k in × $2 + 6k out × $10 + 6 searches × $0.01 = **$0.36** | $0.13 (30k in, 3k out, 4 searches) | `runs.py:55`, `claude_client.py:28-32` |
| Research brief | 60k × $2 + 5k × $10 + 3 × $0.01 = **$0.20** | $0.08 | `claude_client.py:29,34` |
| Draft write | ~$0.04 + repair | $0.03 | `claude_client.py:31` |
| Whole outreach run | **$3** (run cap as configured; up to $6 raised cap) | **$1.00** | `runs.py:60-61,99` |
| Sol reply / agent turn | 3,000 out × $10 + ~5k in × $2 ≈ **$0.04** | $0.016 (4k in, 800 out incl. thinking) | `ai_replies.py`, `agents.py` |
| Places request | $0.035 (Enterprise) after 1,000 free a month app-wide | same | price page |
| Groq financial question | ~$0.002 (3.4k in, 2k out at code prices) | $0.001 | `groq.py`, `ledger.py:46-47` |

The cost of a *successful* result (a sent lead email, a delivered agent reply) cannot be computed without the ledger:
failed and truncated calls are settled as failed (`ledger.py`), but how often that happens is D.

## 5. Monthly scenarios (C)

Workload per active agency member per month (assumptions, not measurements):

| Profile | Outreach runs | AI messages (Sol + agents) | Places requests | Groq questions |
|---|---|---|---|---|
| Light | 2 | 50 | 16 | 10 |
| Typical | 4 | 300 | 32 | 20 |
| Heavy | 12 (each at the $3 cap) | 1,500 (each at the $0.04 worst case) | 96 | 50 |

Formulas: Claude = runs × run cost + messages × message cost. Places = max(0, app requests − 1,000) × $0.035.
Fixed = Lightsail $12 + snapshots (about 35 GB × $0.05 = $1.75, size not measured) + S3 off-site (< $0.10) ≈ **$14**.

| Users (all Typical) | Claude | Places | Groq | Fixed | **Total / month** | Per user |
|---|---|---|---|---|---|---|
| 10 | 10 × (4 × $1 + 300 × $0.016) = $88 | 320 req, within free 1,000 = $0 | $0.20 | $14 | **≈ $102** | $10.20 |
| 100 | $880 | 3,200 req → $77 | $2 | $14 | **≈ $973** | $9.73 |
| 1,000 | $8,800 | capped at 150/day = 4,500 req → $122 (the cap means many runs get no Google listings) | $20 | $14 + **unknown scale-up** | **≈ $8,960 + infra** | $8.96 |

Heavy-user sensitivity (100 users, 10 of them Heavy): 90 × $8.80 + 10 × ($36 + $60 + $3.36) ≈ **$1,800** per month, almost
double the all-Typical figure. One Heavy user costs about 11× a Typical one; the per-run cap and the ledger's daily dollar
caps are what bound them.

**1,000 users is not supported by the current design without changes (C, not measured):** one Waitress process with 8
threads on a 2 GB Lightsail instance, SQLite files, and one messaging worker thread that runs at most 5 AI jobs per tick.
No load test was run.

**Credits vs ongoing:** the only credit seen in the notes is Google Cloud's $300 free-trial credit (`03 Status.md`,
2026-11-26); its expiry date is unknown (D). No Anthropic, AWS or Twilio credits are recorded. All figures above are gross,
with no credits applied.

**Contribution margin (C):** live prices are Leads $49, Agency $97, Agency Pro $197 a month (`03 Status.md`). A Typical
Agency member costs about $10 a month in Solwise-paid AI and Places spend, plus Stripe's fee on $97 (not checked on
Stripe's page in this audit). A Heavy member costs about $99 before infrastructure, which exceeds the Agency price.
Agencies can mark up AI to their clients, but that income is theirs. No real subscription counts were available.

## 6. What would make this A/B (needs access)

1. Read-only aggregate from the live ledger, one row per purpose and model, no owner ids:
   `SELECT provider, model, purpose, status, COUNT(*), SUM(input_tokens), SUM(output_tokens), SUM(cost_micro) FROM ai_usage WHERE created_at >= date('now','-30 day') GROUP BY 1,2,3,4;`
2. The live values of `GAMBIT_AI_*_USD`, `GAMBIT_AI_USER_CREDITS`, `GAMBIT_OUTREACH_RUN_MAX_USD`, the `*_CLAUDE_MODEL` and
   `*_PRICE_*` variables (names and numbers only, no keys).
3. Invoices or usage exports for the last two months: Anthropic Console, Google Cloud billing (Places SKU lines), AWS
   (Lightsail, snapshots, S3), Groq.
4. `SELECT day, SUM(count) FROM places_usage GROUP BY day` from `outreach.db`.

## 7. Savings: implemented and remaining

| # | Change | Status | Expected effect | Confidence | Quality impact |
|---|---|---|---|---|---|
| 1 | Server-wide daily cap for Google Places (`GAMBIT_GOOGLE_PLACES_APP_DAILY`, default 150) | **Done** on `audit/2026-12-07-fixes`, with tests | Worst case was uncapped across owners: 30 × $0.035 = $1.05 per owner per day, so 100 owners ≈ $3,150 a month. Now at most ≈ $5.25 a day / $157 a month | High (a code limit) | Once the server reaches 150 for the day, later runs find no Google listings that day and fall back to the map and web search |
| 2 | Agent cap counts only messages written (`agents.py:730`): paid calls that end in hand over, no contact or a failed check are not counted | Open (P2) | Bounds runaway agent spend by number of calls, not only by ledger dollars | Medium | None |
| 3 | SDK `max_retries=1` on every Claude call (`claude_client.py:86`) while the ledger and architecture rules say "no retries": a timeout after billing can be billed twice and recorded once | **Owner decision** | Up to 2× on timed-out calls; frequency unknown (D) | Medium | Setting 0 makes transient failures surface to users |
| 4 | Sol replies and agents fall back to the outreach model (Sonnet 5.5) with adaptive thinking. Haiku 5.5 is 20× cheaper per token | **Needs an eval first** | ≈ $4.50 a month per Typical user (C) | Low until measured | Unknown: compare reply quality on real (redacted) conversations before switching |
| 5 | Pro briefs run per candidate, not per lead; candidates without a site always get one (`runs.py:542`) | Open | Up to $0.20 per wasted brief | Medium | Changing the order could lose leads; needs a decision |
| 6 | OpenAI web search fees are recorded as $0 (`config.py:101-102`) | Open, not live (OpenAI not configured per env.example) | Accurate accounting only | High | None |
| 7 | Inbound auto-replies (out of office) wake a listening agent; no `Auto-Submitted` check (`email_inbound.py:130`) | Open | Bounded at 3 reply turns per run | High | Also avoids replying to robots |

No provider or model was changed. Nothing paid was run during this audit.

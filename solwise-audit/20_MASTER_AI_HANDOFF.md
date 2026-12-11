# Solwise — Master AI handoff (self-contained)

Audit date 2026-12-07 (US Pacific). Read-only audit of the code (409 commits, 2026-10-13 → 2026-12-07), the live server
(read-only, aggregate-only queries), and official provider pages. Labels: **V** VERIFIED, **E** ESTIMATED, **I** INFERRED,
**U** UNKNOWN. No secrets, customer records or prompt texts are included. Detailed reports `00`–`19` sit beside this file.

## 1. What Solwise does today
A server-rendered Flask app (internal name "Gambit") for small agencies and owner-operators (V):
* **Financial analytics** (original product): upload books, sales CSVs and PDF statements; P&L/balance reports; AI
  explanations and chat (Groq gpt-oss-20b).
* **Agency CRM + messaging**: clients, contacts, inbox over SMS/email (each agency's own Twilio and AWS SES keys),
  automations with bounded AI "agents" and AI auto-replies (Claude Sonnet 5.5).
* **Outreach / lead generation**: finds local businesses (OpenStreetMap, Google Places, Claude web search), writes a
  research brief per lead and a draft email; a human approves before anything is sent.
* Billing: Stripe subscriptions; agencies can resell AI/messaging to their clients with a 0–300 % markup.

## 2. What it intends to become
An all-in-one AI operating platform for small businesses (consulting, analytics, leads, outreach, CRM, automation,
agents, websites, campaigns). **Not implemented:** website creation, campaign management beyond follow-up sequences,
standalone strategy generator (V).

## 3. Deployment architecture (V)
One AWS Lightsail 2 GB instance (us-west-2, $12/month), Docker Compose: `app` (Python 3.13, Flask 3.1.3, Waitress 1 process
× 8 threads, in-process messaging worker and outreach threads) + Cloudflare tunnel. 19 SQLite files (8.6 MB). Supabase auth.
Nightly backup + encrypted S3 off-site export; Lightsail daily snapshots. No CI, no metrics, no external uptime probe.
Host on 2026-12-08: load 0.03–0.07, 550 MB RAM used, 51 GB disk free.

```mermaid
flowchart LR
  U[Users / webhooks] --> CF[Cloudflare tunnel] --> APP[Lightsail: Flask + worker + SQLite]
  APP -->|Sonnet 5.5 + web search| ANT[Anthropic API]
  APP -->|gpt-oss-20b/120b| GROQ[Groq]
  APP --> GP[Google Places]
  APP --> SUP[Supabase] & STR[Stripe]
  APP -->|agency keys| TW[Twilio] & SES[Agency SES]
  APP --> S3[S3 backups]
```

## 4. AI provider inventory (V)
| Provider | Model | Used for | Calls / spend Oct 1–Dec 8 |
|---|---|---|---|
| Anthropic (direct API, SDK 2.13.0) | `claude-sonnet-5-5` ($2/$10 per MTok; web search $10/1k) | Outreach search, research briefs, details, drafts, fit, profile; automation agents; AI replies; automation builder | ~155 calls, **$11.43** |
| Groq | `openai/gpt-oss-20b` (hard-coded), `gpt-oss-120b` (column mapping) | Financial interpretation/chat, Sol helper (≤3-call tool loop), PDF read, upload checks, onboarding brief | ~200 calls, $0.04 |
| OpenAI | `gpt-5.4-mini` | Alternate outreach provider — configured in production but unused since Nov | 8 calls, $0.09 |
| Bedrock, Azure, Gemini, NIM, HF, OpenRouter, Mistral, Together, Fireworks, Cohere, local, embeddings | — | **Not used** | — |

Settings: no streaming; prompt caching off on purpose; Claude adaptive thinking, effort low (medium for writing);
Anthropic server-side fallback beta; SDK `max_retries=1`; 90 s timeouts; structured JSON. All calls reserve worst-case cost
in a central ledger with live caps $3/user/day, $10/app/day, **$50/app/month**, and a $3 per-run cap.

## 5. External API inventory (V)
Solwise pays: Anthropic, Groq, OpenAI (idle), Google Places Text Search (Enterprise field mask; 19 requests ever, inside
1,000 free/month), Stripe fees, Lightsail, S3, Supabase (free, I), Cloudflare (free, I). Agencies pay: Twilio, SES/SNS,
their own Stripe, Retell. Free: OSM Overpass/Nominatim/Geofabrik, Google/Calendly OAuth, Tesseract.

## 6. Known operating expenses (V where stated)
| Item | Period | Amount | Label |
|---|---|---|---|
| AI (ledger at list prices) | Oct 2026 | $0.03 | V |
| AI | Nov 2026 | $8.59 (Anthropic $8.50) | V |
| AI | Dec 1–8 2026 | $2.93 | V |
| Lightsail plan | monthly | $12.00 | V |
| Snapshots + S3 | monthly | ≈ $0.5–2 | E |
| Google Places | to date | $0 (free tier) | V usage / U bill |
| Provider invoices, AWS bill, credits applied | — | **UNKNOWN** | U |

## 7. Estimates and assumptions
Gross ≈ **$22/month** (Nov: $13 AWS + $8.6 AI) (E). Customer scenarios assume ARPU $97.80 (illustrative 40/40/20 mix of
$49/$97/$197), Base customer = 4 runs + 300 AI messages + 32 Places requests per month, High = 12 runs + 1,500 messages;
blend 90/10 → **$11.24 AI/API per customer** (E). Stripe 2.9 % + $0.30.

## 8. Primary cost drivers (V)
1. **Research briefs: 77 % of all AI spend** ($8.85 / 73 calls = $0.121 each; ~44k input tokens of search results + ~2.3
   web searches). Written for most candidates *before* fit is known: the Dec Pro run found 30, briefed 24 ($2.88),
   drafted 1.
2. Candidate search rounds 14 % ($0.123 each). 3. Details lookups 4 % ($0.109 each).
**95 % of Claude spend requires the web search tool.**

## 9–10. Monthly out-of-pocket vs gross consumption
Gross ≈ $22 (E). Out-of-pocket ≈ $9 (AI) if AWS credits cover Lightsail, else ≈ $22 (E/U).

## 11–12. Credits and restrictions (verified 2026-12-07 on official pages)
| Credit | Status | Covers | Excludes / caveats | Expiry |
|---|---|---|---|---|
| AWS $10,000 | Held (balance/type **U**) | If Activate: S3, Bedrock incl. **Claude on Bedrock** ("Bedrock 3P model spend"); Lightsail likely (U) | Generic promo credits exclude Marketplace; Anthropic 1P API not covered; can't pass to end customers; **Bedrock has no Claude web search** | Activate usually 1–2 years (actual **U**) |
| Azure (potential $5,000) | Not applied; $200 on join, $5k after verification | Azure-sold models (Azure OpenAI), Azure compute | **Claude in Foundry excluded** | U |
| Modal (potential $5,000) | Startup tier needs partner-VC or > $1M raised → likely ineligible | GPU compute | — | 1 year; free $30/month Starter |
| NVIDIA Inception | Accepted (per founder) | DLI course codes, partner offers (amounts unpublished) | No direct inference credits | — |
| Anthropic for Startups | **Closed** | — | — | — |
| Anthropic Student Builder | Exists; amount U | Anthropic API (would cover the search workload) | — | U |

## 13. Pricing and monetization (V)
Live tiers Leads $49, Agency $97, Agency Pro $197 per month + legacy SKUs; grants/codes; ledger-based AI caps; resale
markup for agencies. **0 paying subscriptions, MRR $0**; 3 active grants; 1 agency, 3 clients. Outreach runs are not
limited per plan.

## 14–15. Feature economics and most expensive workflows
| Feature | Cost / execution | Label |
|---|---|---|
| Pro outreach run | $1.10 and $2.90 (n = 2); cap $3 | V |
| Research brief | $0.121 | V |
| Search round | $0.123 | V |
| Details lookup | $0.109 | V |
| Draft email | $0.010 | V |
| Drafted lead, all outreach spend | $0.265 blended | V |
| Agent turn | $0.0053 | V |
| Groq analytics call | $0.0001–0.0006 | V |
Margin per customer (Base): Leads 81 %, Agency 89 %, Pro 93 %; **Leads at High usage ≈ 0 %** (E).

## 16. Highest-priority technical problems
1. Briefs before qualification (largest avoidable spend). 2. No per-plan outreach quotas (negative-margin heavy users).
3. AWS credit terms and spend alerts unknown. 4. $50/month app cap will silently stop paid AI once customers arrive.
5. Idle OpenAI secret in production. 6. Ledger underprices Groq ~2×. 7. SDK retry can double-bill (F17).
8. Single box + SQLite + no CI/monitoring (fine now, limits growth).

## 17. Recommended model substitutions (all after an eval, `10` §4)
* Agents / AI replies / automation builder: Sonnet 5.5 → **Haiku 5.5** ($0.10/$0.50) on **Bedrock** (credit-paid).
* Drafts, fit, profile: Sonnet 5.5 → Sonnet 5.5 on Bedrock first (same quality, credits); Haiku if eval passes.
* Briefs: keep 1P (needs web search); test Haiku 5.5 (est. $0.121 → ~$0.03).
* Groq analytics: keep, or Bedrock gpt-oss-20b ($0.07/$0.30) if credits apply.
* Open-weight self-hosting (Modal): **no** — breaks even only above ~2.5–7 B tokens/month (E).

## 18. Recommended API substitutions
* Details: Claude web search → Google Place Details (free tiers).
* Places Text Search: Enterprise → Pro field mask when volume grows.
* Remove OpenAI from production.

## 19. Recommended infrastructure changes
Keep Lightsail. Add AWS Budgets + anomaly detection, external uptime probe, HSTS at Cloudflare, CI. Add an in-app
`ModelRouter` (Anthropic vs AnthropicBedrock per purpose) on top of the existing ledger — no LiteLLM, no new service.
Postgres/multi-instance only past ~300 active customers or measured contention.

## 20. Expected savings (E)
| Scenario | Current cost/mo | Optimized | Cash with AWS credits (optimized) |
|---|---|---|---|
| Today (0 customers) | ≈ $22 | ≈ $16 | ≈ $3–16 |
| 10 customers | $158 | $84 | $60 |
| 50 | $755 | $362 | $298 |
| 100 | $1,537 | $717 | $597 |
| 1,000 | $15,681 | $8,030 | $6,830 |

## 21. Security risks
High: no confirmed AWS spend alerts / credit visibility. Medium: idle OpenAI key in prod; Groq underpriced in ledger; no
plan quotas; $50 app cap with no alert; SDK retry double-billing; agent cap counts only written messages. Low: unattended
AI replies (capped), anonymous Groq onboarding (≤ $0.18/day), prompt injection via lead sites/inbound messages (no tools,
drafts approved), SES/SNS agency routing (F8), no HSTS, healthz blind spots, no CI, no restore drill. F1–F7 from the
earlier audit fixed and deployed 2026-12-08.

## 22. Implementation priorities
P0: read AWS credits + budgets (R1–R2); fit-before-brief (R7); per-plan quotas before first customer (R9).
P1: remove OpenAI (R3); app-cap alert (R5); Places Details (R8); Bedrock router (R13); eval harness (R14) → Haiku (R15).
P2+: Groq prices, HSTS/uptime, caching, CI, F11/F17.

## 23. Information still unavailable
AWS credit type/balance/expiry and bills; provider invoices (Anthropic, Google, Groq); IAM scope; Supabase/Cloudflare plans;
real customer usage mix; production latency; Haiku/open-weight quality on Solwise tasks; Claude-Platform-on-AWS credit
eligibility. Exact steps: `15_MISSING_INFORMATION.md`.

## 24. Decisions requiring founder approval
1. Bedrock routing (adds `boto3` dependency; requires credit verification).
2. Spend ≈ $5–15 on a model eval.
3. Per-plan outreach quotas and top-up prices.
4. Fit-before-brief behaviour change (fewer researched leads per run).
5. F17: SDK retries 0 or recorded.
6. Removing the OpenAI configuration.
7. Applying to Anthropic Student Builder / Microsoft for Startups / AWS questions (no application submitted).
8. Raising the $50/month app AI cap as revenue arrives.

## 25. References
Code: `src/gambit/outreach/claude_client.py:75-232`, `outreach/runs.py:60-99,157,199,246,376,542,568`,
`insights/ledger.py:46-47,110-125`, `research/groq.py:32,367-493`, `sales_import/ai_suggest.py:22`,
`automations/agents.py:180,730`, `messaging/ai_replies.py:256`, `outreach/places.py`, `messaging/runtime.py:137-149`,
`billing/store.py`, `deploy/`. Docs: aws.amazon.com/activate/terms; aws.amazon.com/awscredits;
docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-anthropic-claude-messages-tool-use.html;
learn.microsoft.com/en-us/startups/build/getting-started/foundry-model-sponsorship-coverage; modal.com/pricing;
modal.com/startups; claude.com/programs/startups; platform.claude.com/docs/en/about-claude/pricing;
console.groq.com/docs/models; developers.google.com/maps/billing-and-pricing/pricing; nvidia.com/en-us/startups.

## Final assessment (0–10)
| Dimension | Score | Evidence |
|---|---|---|
| Software architecture | 6 | Clear modular monolith, per-store schemas, central AI ledger; but 1,700–1,800-line modules, 19 SQLite files, in-process worker |
| AI engineering | 6 | Worst-case cost reservation, structured outputs, caps on every loop, deliberate effort settings; but no evals, Sonnet everywhere in outreach, brief-before-fit, retry/ledger mismatch |
| Cost efficiency | 6 | Absolute spend tiny (~$22/month) and well capped; 77 % of AI $ on briefs mostly not converted; credits largely unusable as wired |
| Scalability | 3 | Single box, SQLite, one process; no load test |
| Production readiness | 5 | 7,418 passing tests, backups, health checks, fixed P2 bugs; no CI, no monitoring, manual deploys |
| Security | 7 | Sealed per-agency keys, CSRF, SSRF-safe fetch, rate limits, Stripe event dedupe; open low/medium items above |
| Reliability | 5 | Recovery logic for outbox and runs; single instance, no restore drill, healthz blind spots |
| Commercial viability | 4 | Broad, working product with high theoretical margins, but **0 paying customers** |
| Financial sustainability | 6 | Burn ≈ $9–22/month; break-even at 1 customer vs infra; no revenue yet |
| Technical defensibility | 3 | Mostly orchestration of third-party models and public data; integration breadth and agency workflow are the moat |
| Enterprise readiness | 2 | No SSO, audit export, SLA, multi-region, or compliance posture |

## Answers to the 13 questions
1. **Costing the most:** Claude Sonnet 5.5 research briefs with web search (77 % of AI spend), then Lightsail ($12/month).
2. **Unnecessary:** briefs for candidates that never qualify; Claude web search for phone/address; the idle OpenAI config.
3. **Covered by existing credits:** Lightsail (likely) and S3 now; Claude *without* web search if routed via Bedrock and the
   credit is Activate-type — ≈ 5 % of today's Claude spend, most of future agent/reply spend.
4. **Programs to pursue:** verify the AWS credit; Anthropic Student Builder; NVIDIA Inception portal offers; Microsoft for
   Startups only with a proven Azure-OpenAI workload; skip Modal startup tier (use the free $30/month).
5. **Replaceable models:** agents/replies/builder → Haiku 5.5; drafts → Bedrock Sonnet then possibly Haiku; Groq tasks
   already cheap. Briefs need an eval before any downgrade.
6. **APIs to consolidate/replace:** Claude details search → Places Details; drop OpenAI; optionally Groq → Bedrock gpt-oss.
7. **Retain AWS?** Yes. Lightsail is cheap, idle-headroom is large, and Bedrock is the only credit route for Claude.
8. **Azure and Modal:** not for production. Modal free tier for evals; Azure only if an Azure-sold model wins an eval.
9. **Next architecture:** same Lightsail monolith + in-app model router (Bedrock for tool-free Claude calls, 1P API for
   web-search calls) + fit-before-brief + caches + budgets/monitoring.
10. **Before scaling:** paying customers and per-plan quotas; spend alerts; CI and uptime monitoring; later Postgres and a
    second instance.
11. **Highest-return technical improvement:** fit-before-brief (largest share of spend, ~1–2 days).
12. **Highest-return financial improvement:** per-plan outreach quotas with paid top-ups, launched with the first paying
    customer (protects the 80–93 % margin); a close second is confirming the AWS credit terms so they are not left to expire.
13. **Do first:** open AWS Billing → Credits and Budgets (15 minutes, free), then ship quotas + fit-before-brief and sign the
    first paying agency.

## Final metrics table
| Metric | Current | Optimized estimate | Evidence / confidence |
|---|---|---|---|
| Monthly AI inference cost | $8.59 (Nov 2026 ledger) | ≈ $3 at today's usage | V ledger / E |
| Monthly external API cost | ≈ $0 (Places in free tier; Groq/OpenAI < $0.10) | ≈ $0 | V usage; bill U |
| Monthly infrastructure cost | ≈ $13 (Lightsail $12 + snapshots/S3) | ≈ $13 | V plan / E extras |
| Monthly total operating cost | ≈ $22 | ≈ $16 | E |
| Monthly out-of-pocket cost | ≈ $9–22 (depends on Lightsail credit coverage) | ≈ $3–16 | U/E |
| Average cost per customer | UNKNOWN (0 paying); modeled $11.24 AI/API | modeled $3.81 | E |
| Average revenue per customer | UNKNOWN (0 paying); illustrative $97.80 | $97.80 | E (list prices V) |
| Gross margin | UNKNOWN (no revenue); modeled 84 % | modeled 92 % | E |
| Remaining AWS credits | UNKNOWN (user-stated $10,000) | — | U |
| Available Azure credits | $0 (potential $200 → $5,000) | use only if needed | V program |
| Available Modal credits | $0 (startup tier likely ineligible; $30/month free tier) | $30/month free | V program |
| Estimated credit runway | AWS: expiry-bound (1–2 yr); ~97 % would expire unused at current routing | With Bedrock routing: Expected growth uses ~$1k/yr; Aggressive exhausts ~month 24 | E |

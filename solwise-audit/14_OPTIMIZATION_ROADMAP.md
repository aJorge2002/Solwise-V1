# 14 — Cost optimization roadmap

Nothing here was implemented during the audit. Ordered by expected savings ÷ effort. "Customer" = paying customer at
the Base/High mix of `06`.

## Immediate (0–48 hours) — no architecture change

| # | Action | Evidence | Problem | Financial impact | Quality impact | Effort | Risk | Dependencies | Verify | Rollback | Priority |
|---|---|---|---|---|---|---|---|---|---|---|---|
| R1 | Read AWS Billing → Credits; record type, balance, expiry, Bedrock/Lightsail eligibility | `04` §7 | $10k with unknown terms | Decides $0–$10k of usable value | none | 10 min | none | console login | screenshot in notes | — | **P0** |
| R2 | Create 2 AWS Budgets ($25/month cost incl. credits; actual-cash alert) + Cost Anomaly Detection | S1 | No spend alerts | Prevents surprises | none | 15 min | none | R1 | test alert email | delete budget | **P0** |
| R3 | Remove OpenAI key/model/prices from production `.env`; revoke the key | S2 | Idle live secret | $0 (risk) | none | 10 min | low | deploy | `/healthz`, outreach smoke | restore env line | P1 |
| R4 | Set `GAMBIT_AI_PRICE_INPUT/OUTPUT_USD_PER_MTOK` to Groq's current $0.17/$0.36 | S3 | Caps under-measure | accuracy | none | 5 min | none | — | ledger rows | revert env | P2 |
| R5 | Add an alert when the app hits 80 % of `GAMBIT_AI_APP_MONTHLY_USD` ($50) | S5 | Silent paid-feature outage | avoids lost revenue | none | 1–2 h | low | — | test with low cap | revert | P1 |
| R6 | Enable HSTS at Cloudflare; add an external uptime probe on `/healthz` (free tier of any monitor) | F15, F16 | Silent outage / downgrade | — | none | 30 min | low | — | probe history | disable | P2 |

## Short term (3–14 days)

| # | Action | Evidence | Financial impact (E) | Quality | Effort | Risk | Verify | Rollback | Priority |
|---|---|---|---|---|---|---|---|---|---|
| R7 | **Fit/qualify before brief**: brief only candidates that pass the cheap fit step (site text + Places/OSM data + rules or Groq) | Dec run: 24 briefs, 1 draft; briefs 77 % of spend | −50–80 % of brief spend ≈ −$3–5 per Base customer/month; Pro run $2.90 → ≈ $0.80 | Same for kept leads; some borderline leads lose research | 1–2 days | Medium (fewer leads) | compare drafts/run and $/draft in ledger for 2 weeks | config switch | **P0** |
| R8 | Phone/address via **Places Details** instead of Claude web search | `outreach_details` $0.109/call | −$0.10 per lookup | Better (structured) | 0.5 day | low | ledger | switch | P1 |
| R9 | **Per-plan outreach quotas** + top-ups using the ledger | S4 | Removes negative-margin heavy users (up to ~$45/customer/month) | none | 1–2 days | low | plan tests | quota=∞ | **P0 before first paying customer** |
| R10 | Cache candidate-search results per area+trade for 14 days | no cache today | −30–60 % on repeat runs | staleness | 1 day | low | hit rate | TTL 0 | P2 |
| R11 | Count every paid agent call toward the 200/day cap (F11); decide F17 retries (set `max_retries=0` or record retries) | `agents.py:730`, `claude_client.py:86` | bounds unattended spend | none | 0.5 day | low | tests | revert | P2 |
| R12 | Places field mask → Pro (drop rating/review count if not needed) | Enterprise $35, 1,000 free vs Pro $32, 5,000 free | ≈ $0 now; ≈ −$1/customer above 30 customers | loses rating badge | 1 h | low | billing SKU | revert mask | P3 |

## Medium term (15–60 days)

| # | Action | Financial impact (E) | Effort | Dependencies | Priority |
|---|---|---|---|---|---|
| R13 | **ModelRouter + Bedrock** for drafts, fit, profile, agents, AI replies, builder (same Sonnet 5.5; 1P fallback) | Moves ≈ $2.7/customer/month (and all future agent/reply growth) to credits | 2–3 days + `boto3` dependency approval | R1 confirms Activate-type credit | P1 |
| R14 | **Model eval harness** (redacted set, rubric, LLM judge) — `10` §4 | Enables R15; eval cost ≈ $5–15 | 2–3 days | founder approval of spend | P1 |
| R15 | Haiku 5.5 for agents/replies/drafts and (if it passes) briefs | Agents −90 %; briefs $0.12 → ≈ $0.03 | 1 day after eval | R14 | P1 |
| R16 | Groq → Bedrock gpt-oss-20b (only if credits apply) | cents today; consolidation | 0.5 day | R13 | P3 |
| R17 | CI (GitHub Actions, sharded pytest) | avoids regressions | 0.5 day | — | P2 |

## Long term (60–180 days)

| # | Action | When it is justified |
|---|---|---|
| R18 | Split web search from synthesis so briefs run on Bedrock (search API or AgentCore web search) | ≥ 25 paying customers and Activate credits with > 12 months left |
| R19 | Move SQLite → Postgres (Lightsail managed DB or RDS) and run 2 app replicas | measured contention, or > ~300 active customers |
| R20 | Proprietary/fine-tuned models, self-hosted inference | only above ~2–5 B tokens/month (`10`) — not foreseeable |
| R21 | Enterprise features (SSO, audit logs, data residency) | first enterprise prospect |

Expected combined effect (E): AI/API cost per customer **$11.24 → ≈ $3.81** (−66 %), gross margin **84 % → 92 %** at the
illustrative ARPU; out-of-pocket at 50 customers **$755 → ≈ $298/month** with Bedrock credits.

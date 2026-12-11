# 03 — External API inventory

Machine-readable table with every field the brief asked for: `17_API_INVENTORY.csv`. Prices checked 2026-12-07 on official
pages unless marked.

## 1. Who pays for what (VERIFIED from code)

| Paid by Solwise (server-wide keys) | Paid by each agency (sealed per-agency keys, `messaging/runtime.py:137-149`) | Free |
|---|---|---|
| Anthropic, Groq, OpenAI (idle), Google Places, Stripe fees on SaaS plans, Lightsail, S3, Supabase (free tier, I), Cloudflare (free, I) | Twilio SMS/numbers/A2P, AWS SES/SNS, agency Stripe (resale), Retell | OSM Overpass, Nominatim, Geofabrik extract, Google/Calendly OAuth, Tesseract |

Because messaging runs on agency-owned accounts, **Solwise's own variable cost is almost entirely AI + Google Places.**

## 2. Summary table

| Provider / API | Feature | Usage observed | Cost now / month | Free tier | Credit eligibility | Alternatives | Difficulty | Risk if removed | Label |
|---|---|---|---|---|---|---|---|---|---|
| Anthropic Messages + web search | Outreach, agents, replies | 147 calls Nov–Dec 7 | ~$8.50 (Nov) | none | Not AWS/Azure/Modal on the 1P API | Bedrock (non-search), Claude Platform on AWS | Low / High | High | V (ledger) |
| Groq | Analytics, Sol, uploads, onboarding | ~200 calls lifetime | < $0.05 | none | none | Bedrock gpt-oss-20b ($0.07/$0.30, credit-eligible if AWS credits apply) | Low | Low | V |
| OpenAI Responses | Idle outreach alternative | 0 since Nov | $0 | — | Azure only if moved to Azure OpenAI | Remove | Low | None | V |
| Google Places Text Search (Enterprise mask) | Pro listings | 19 requests lifetime | $0 | 1,000 / month | Not covered by Google Cloud startup credits | Pro mask ($32, 5,000 free) | Low | Medium | V |
| Stripe | SaaS billing | 0 subscriptions | $0 | — | — | — | High | High | V |
| Twilio / SES / SNS | Agency messaging | 3 emails in Dec (crm usage) | $0 to Solwise | — | n/a (agency pays) | — | High | High | V |
| Supabase | Auth | U | $0 (I) | free tier | none found | keep | High | Critical | I |
| Cloudflare | Tunnel, DNS | — | $0 (I) | free | unclear | keep | High | Critical | I |
| OSM / Nominatim / Geofabrik | Candidates, geocoding, local DB | U | $0 | fair use | — | already self-hosted DB | — | Medium | V |

## 3. Unnecessary or repeated calls (Phase III question)

| Pattern | Finding | Label |
|---|---|---|
| Page loads / dashboard refresh | No AI or paid API on GET routes was found; AI runs only on POST/click, run threads, or worker jobs | I (code review by search, not exhaustive tracing) |
| Agents revisiting data | Each Pro run briefs candidates independently; no cache of briefs or candidate lists between runs of the same area/trade | V (`runs.py`) |
| Background repetition | Worker PERIODIC jobs (every 900 s) call **Twilio** (agency-paid) for backfill, A2P and port polling; no Solwise-paid API in periodic jobs | V |
| Details lookup | Uses Claude web search ($0.11) for data Places Details returns deterministically | V |
| Interpretation cache | `ai_interpretations` caches P&L explanations; identical chat questions cached | V |
| Onboarding brief | Anonymous visitors can trigger Groq (capped 300/day/server, 12/IP/hour) — cost negligible | V |

## 4. Consolidation

1. **Remove the OpenAI path from production config** (unset `OPENAI_API_KEY` and `GAMBIT_OUTREACH_OPENAI_*`): one fewer live
   secret, one fewer provider to keep in sync. Code can stay. (V that it is idle.)
2. **One cheap-model provider**: Groq today. If AWS credits are confirmed to apply, Bedrock gpt-oss-20b is cheaper
   ($0.07/$0.30 vs $0.17/$0.36) and credit-covered; it would also be the same provider as Bedrock Claude. (E)
3. **Places vs Claude web search for contact details**: use Places Details for phone/address and keep Claude for narrative
   research only. (E)

## 5. What general credits cannot cover (VERIFIED terms)

| Service | AWS credits | Azure credits | Modal credits |
|---|---|---|---|
| Anthropic 1P API (incl. web search) | No | No | No |
| Claude on Bedrock (no web search) | **Yes** for Activate credits ("Bedrock 3P model spend"); generic promo credits exclude Marketplace | — | — |
| Claude in Azure Foundry | — | **No** (Anthropic excluded) | — |
| Groq, OpenAI 1P, Google Places, Stripe, Twilio, Supabase, Cloudflare | No | No | No |
| Lightsail | Likely, **UNVERIFIED** | — | — |
| S3 | Yes (Activate page) | — | — |

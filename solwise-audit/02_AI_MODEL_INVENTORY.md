# 02 — AI model inventory

Full per-call-site table: `16_MODEL_INVENTORY.csv`. Observed figures come from a read-only, aggregate-only query of the
live AI cost ledger (`ai_usage.db`, run 2026-12-08 06:4x UTC, no owner ids read). Ledger costs are computed **at the prices
configured in the app**, not from provider invoices (invoices: UNKNOWN).

## 1. Providers found

| Provider | Model id | How chosen | Endpoint / auth | Routing | Status | Label |
|---|---|---|---|---|---|---|
| Anthropic | `claude-sonnet-5-5` | env `GAMBIT_OUTREACH_CLAUDE_MODEL`; replies/agents/automation-builder fall back to it | `api.anthropic.com` via `anthropic==2.13.0` `beta.messages.create`; server API key | Direct (not Bedrock) | Live | V |
| Groq | `openai/gpt-oss-20b` (hard-coded, `research/groq.py:32`) | code | `api.groq.com/openai/v1/chat/completions` (urllib); server key | Direct | Live | V |
| Groq | `openai/gpt-oss-120b` (hard-coded, `sales_import/ai_suggest.py:22`) | code; falls back to 20b on 429 | same | Direct | Live | V |
| OpenAI | `gpt-5.4-mini` | env `GAMBIT_OUTREACH_OPENAI_MODEL`; used only if `GAMBIT_OUTREACH_AI=openai` | `api.openai.com/v1/responses` (urllib); server key | Direct | Configured, idle since Nov | V |
| Bedrock, Azure OpenAI/Foundry, Gemini/Vertex, NVIDIA NIM, Hugging Face, OpenRouter, Mistral, DeepSeek, Together, Fireworks, Cohere, local | — | — | — | — | **Not used anywhere** | V |
| Embeddings | — | — | — | — | **None** | V |

Common Claude settings (`outreach/claude_client.py:75-232`): betas `server-side-fallback-2026-07-01` with
`fallbacks: "default"`; adaptive thinking, display summarized; `effort` medium for writing, low otherwise; **no streaming**;
**prompt caching deliberately off** (`:99`); timeout 90 s; **SDK `max_retries=1`** (`:86`) although the ledger and the
architecture rules assume one request; structured JSON output with a 3,000-token floor. Server tool
`web_search_20260209` (max_uses 6 for candidate search, 3 for briefs and details).

Groq settings: temperature 0.2, `reasoning_effort: low`, strict `json_schema`, no retries, 60 s timeout (12 s for the
anonymous onboarding brief), 1 MB reply cap.

## 2. Observed usage, 2026-10-01 → 2026-12-08 (VERIFIED, ledger)

| Month | Anthropic | Groq | OpenAI | Total |
|---|---|---|---|---|
| 2026-10 | $0 | $0.029 | $0 | **$0.03** |
| 2026-11 | $8.495 | $0.007 | $0.085 | **$8.59** |
| 2026-12 (1–8) | $2.934 | $0.001 | $0 | **$2.93** |
| **All time** | **$11.43** | **$0.037** | **$0.085** | **$11.55** |

Distinct AI users by month: Oct 6, Nov 12, Dec 2. Failed calls: 16 (6 `failed`, 6 `quota`, 3 `rejected` codes).

| Purpose | Model | Settled calls | Avg input tokens | Total $ | Avg $/call | Share of all AI $ |
|---|---|---|---|---|---|---|
| outreach_brief | Sonnet 5.5 | 73 | 44,308 | 8.85 | **0.121** | **77 %** |
| outreach_search | Sonnet 5.5 | 13 (+1 failed) | 32,098 | 1.60 | 0.123 | 14 % |
| outreach_draft | Sonnet 5.5 | 43 | 1,750 | 0.44 | 0.010 | 4 % |
| outreach_details | Sonnet 5.5 | 4 | 37,096 | 0.44 | 0.109 | 4 % |
| outreach_profile / fit | Sonnet 5.5 | 7 | ~2,600 | 0.07 | 0.009–0.011 | <1 % |
| ai_agent | Sonnet 5.5 | 7 | 1,988 | 0.037 | 0.0053 | <1 % |
| All Groq purposes (12) | gpt-oss-20b/120b | ~150 | 450–4,500 | 0.037 | 0.0001–0.0006 | <1 % |
| OpenAI outreach | gpt-5.4-mini | 8 | — | 0.085 | 0.011 | <1 % |

**Web-search-dependent Claude calls (brief + search + details) are $10.89 of $11.43 Claude spend = 95 %.** This
matters for Bedrock: Bedrock does not support Claude's web search tool (see `04`).

Cross-check (E): brief tokens at $2/$10 = 3,234,545 × 2 + 72,069 × 10 = $7.19; ledger $8.85 → ≈ $1.66 in search fees ≈
166 searches ≈ 2.3 per brief. Consistent with `max_uses` 3.

## 3. Pricing accuracy of the ledger

| Item | Configured in app | Official price (2026-12-07) | Effect | Label |
|---|---|---|---|---|
| Claude Sonnet 5.5 | $2 / $10 | $2 / $10 (Anthropic; Bedrock global same, regional +10 %) | Correct | V |
| Claude web search | $10 / 1,000 (env set) | $10 / 1,000 | Correct | V |
| Groq gpt-oss-20b | default $0.075 / $0.30 (`ledger.py:46-47`) | **$0.17 / $0.36** (console.groq.com/docs/models) | Ledger under-records Groq by ~2× | V |
| Groq gpt-oss-120b | 2× default = $0.15 / $0.60 | **$0.33 / $0.71** | Under-records ~2× | V |
| OpenAI gpt-5.4-mini | $0.75 / $4.50 (env) | not re-checked | U | U |

Dollar impact is negligible today (Groq < $0.10 lifetime) but caps are enforced on understated numbers.

## 4. Where an expensive model does work a cheaper method could do

| Task | Today | Cheaper option | Accuracy / latency / integration notes | Recommendation | Label |
|---|---|---|---|---|---|
| Research brief per candidate (77 % of spend) | Sonnet 5.5 + 3 searches, run for most candidates before fit is known | (a) Run a cheap fit/qualification step **first** (OSM/Places data + site text + rules or Groq) and brief only qualified leads; (b) Haiku 5.5 for the brief ($0.10/$0.50 ≤100K prompt) | (a) pure logic change, no quality loss on kept leads; (b) Haiku 5.5 lacks dynamic-filter web search (`_20260209` not listed for Haiku; basic `_20250305` instead) — quality must be evaluated | (a) now, (b) after eval | E |
| Find missing phone/address | Sonnet + 3 web searches ($0.109) | Google Place Details Essentials/Pro (10k/5k free a month) or the Places row already fetched | Deterministic, faster, cited source | Replace | E |
| Candidate search rounds | Sonnet + 6 searches | Local OSM DB + Places first; Claude search only to fill gaps; cache per area+trade | Lower recall for trades OSM misses | Reorder + cache | E |
| Email draft / fit / profile / automation builder | Sonnet 5.5 | Haiku 5.5 or Bedrock Sonnet (credit-eligible) | Writing quality is product-visible: eval first | Bedrock first (same model), Haiku after eval | E |
| Agent turns / AI replies | Sonnet 5.5, effort low | Haiku 5.5 or Bedrock | Tool-free, short context → good Haiku candidate | Eval, then switch | E |
| Groq analytics tasks | gpt-oss-20b | Already cheapest class; deterministic Python already computes metrics; AI only narrates | — | Keep | V |
| Sales column mapping | gpt-oss-120b | Header-name heuristics first (Python), AI only on unknown columns | Already partly heuristic — U how often AI is needed | Minor | I |
| Embeddings / vector search | none | none needed today | — | — | V |

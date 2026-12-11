# 10 — Open-weight model feasibility

Research only; no model was downloaded or deployed. Sources: Hugging Face model cards, modal.com/pricing, provider
pricing pages, AWS price list API (us-west-2, published 2026-12-03/04). VRAM figures are weights-only arithmetic (E).

## 1. Candidates

| Model (HF id) | Params total/active | License (commercial) | Context | VRAM bf16 / 4-bit | Tools / JSON | Fit for Solwise | Label |
|---|---|---|---|---|---|---|---|
| openai/gpt-oss-20b | 21B / 3.6B MoE | Apache 2.0 ✔ | 131k | ships MXFP4, "runs within 16 GB" | native function calling, structured outputs | Already used via Groq for analytics | V |
| openai/gpt-oss-120b | 117B / 5.1B | Apache 2.0 ✔ | 131k | one 80 GB GPU | yes | Drafting / agents candidate | V |
| Qwen/Qwen3-8B | 8.2B | Apache 2.0 ✔ | 32k (131k YaRN) | ~16 GB / ~5 GB | yes; thinking switchable | JSON extraction, classification | V |
| Qwen/Qwen3-30B-A3B-Instruct-2507 | 30.5B / 3.3B | Apache 2.0 ✔ | 262k | ~61 GB / ~17 GB | yes | Drafting, agent replies | V |
| mistralai/Mistral-Small-3.2-24B-Instruct-2506 | 24B | Apache 2.0 ✔ | U (~128k) | ~55 GB / ~14 GB | yes | Drafting | V / U ctx |
| google/gemma-3-27b-it | 27B | Gemma Terms (prohibited-use policy flows down) | 128k | ~54 GB / ~15 GB | not on card | Drafting | V |
| meta-llama/Llama-3.1-8B-Instruct | 8B | Llama license ✔ with "Built with Llama" + AUP | 128k | ~16 GB / ~5 GB | yes | Classification | V |
| nvidia/NVIDIA-Nemotron-Nano-9B-v2 | 9B | NVIDIA Open Model License, "ready for commercial use" | 128k | runs on A10G 24 GB | yes | JSON tasks; Inception-aligned | V |
| deepseek-ai/DeepSeek-V3.2 | 685B | MIT | — | multi-GPU | yes | Not practical | V |

## 2. Cost comparison

| Option | Price | At Solwise volume today (~10–50 M tokens/month, E) | Label |
|---|---|---|---|
| Groq gpt-oss-20b | $0.17 / $0.36 per MTok | ~$2–$11/month | V price |
| Bedrock gpt-oss-20b (us-west-2) | $0.07 / $0.30; batch $0.035 / $0.15 | ~$1–$6/month, **credit-eligible** | V price |
| Bedrock Nemotron Nano 2 / Nano 3 30B | $0.06 / $0.23–0.24 | similar | V price |
| Bedrock Claude Haiku 5.5 | $0.10 / $0.50 global | similar, frontier-family quality | V price |
| Modal L4 24 GB, always on | $0.000206/s → **$541/month** | 50–250× today's spend | V price |
| Modal L40S, always on | $1,453/month | — | V price |
| Modal L4, scale-to-zero | ~$0.015–$0.04 per cold wake (12–120 s load + 60 s idle) ≈ 30–70 API calls of Groq 20b | worse than API at sporadic traffic | E |

Break-even (E): blended Groq 20b ≈ $0.22 per MTok (3:1 input:output). An always-on L4 breaks even at ≈ 2.5 B tokens/month
(~950 tok/s sustained 24/7 — likely beyond an L4's real throughput); an L40S at ≈ 6.7 B tokens/month, more than it can
produce (~4.3 B at the MLPerf 1,642 tok/s). **Self-hosting does not pay below several billion tokens a month.** Hidden costs
excluded above: engineering time, monitoring, model updates, GPU idle, egress.

## 3. Which tasks need frontier models

| Task | Needs frontier? | Reason | Label |
|---|---|---|---|
| Research brief with live web search | Yes (or Haiku-class with search) | Tool use over noisy web pages; factual citations | I |
| Outreach email (customer-visible) | Probably mid/frontier | Tone and accuracy matter; eval decides | I |
| Agent replies to customers | Mid tier likely enough | Short context, no tools | I |
| Financial narration, classification, column mapping, onboarding brief | No | Already on gpt-oss-20b at fractions of a cent | V |

## 4. Evaluation methodology (before any substitution)

1. Build a **frozen, redacted** set from the ledger/DB: 40 briefs (inputs = saved evidence), 60 drafts, 60 agent/reply
   conversations, 30 analytics prompts. Strip names, emails, phones.
2. Score with a rubric (factual accuracy against evidence, required fields present/valid JSON, tone, length, refusal/hand-
   over correctness) using two human spot-checks + an LLM judge (Sonnet 5.5) blinded to the model.
3. Candidates per task: Sonnet 5.5 (baseline), Haiku 5.5, Bedrock gpt-oss-120b, Qwen3-30B-A3B (Bedrock or Modal $30/month
   free tier), Nemotron Nano 3 (Bedrock).
4. Pass bar: ≥ 95 % of baseline rubric score, 100 % valid JSON, p95 latency ≤ 1.5× baseline. Cost of the eval: ≈ $5–$15
   of API spend (needs founder approval).
5. Ship behind the routing table with the old model as fallback; compare ledger cost and user edits for 2 weeks.

**Conclusion:** use open-weight models only through per-token APIs (Groq or Bedrock), never self-hosted, until volume is
three orders of magnitude higher. Modal's free $30/month is enough for the eval.

# 09 — Proposed architecture

Principle: **stay on AWS Lightsail**; add the smallest possible routing layer inside the existing `ClaudeClient` and
ledger instead of a new gateway service. No multi-cloud for its own sake.

## 1. Gateway decision

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **Extend the existing in-app clients** (one `ModelRouter` choosing `Anthropic()` vs `AnthropicBedrock()` per purpose, reading a small routing table from env) | Same SDK already pinned (`anthropic==2.13.0`; Bedrock client is part of the SDK, extra `boto3` dependency needs approval); ledger already does per-user/per-app/per-run budgets, token tracking, caps | Small amount of custom code | **Recommended** |
| LiteLLM (proxy or library) | Many providers, budgets, fallbacks out of the box | New dependency/service to run on a 2 GB box; duplicates the ledger; loses Anthropic-specific features (server-side fallback beta, web search parameters, adaptive thinking) behind a lowest-common-denominator API | Not now |
| Bedrock as the single gateway for everything | Credits, IAM, one bill | No web search; Groq-class models would move too (fine), but search workloads can't | Partial only |
| Claude Platform on AWS | Full Anthropic API parity incl. web search, AWS billing | Credit eligibility for Marketplace UNKNOWN beyond "Bedrock 3P Model Spend" | Revisit after AWS confirms |

Trade-off of adding any gateway: one more failure point and abstraction to maintain for a solo founder. Today's two
providers and ~20 call sites do not justify a separate service. (E)

## 2. Proposed routing table (to be validated by evals, not implemented in this audit)

| Purpose | Now | Proposed | Why | Label |
|---|---|---|---|---|
| outreach_brief | Sonnet 5.5, 1P, every candidate | **Fit filter first**; brief on 1P only for qualified leads; evaluate Haiku 5.5 | 77 % of spend; web search needs 1P | E |
| outreach_search | Sonnet 5.5, 1P | Local OSM + Places first, Claude search to fill gaps; cache per area+trade 14 days | Repeat-run savings | E |
| outreach_details | Sonnet 5.5 + search | Places Details (Essentials/Pro free tiers) | Deterministic | E |
| outreach_draft / fit / profile | Sonnet 5.5, 1P | **Sonnet 5.5 on Bedrock** (credit-paid) | Same model, credits | I |
| ai_agent / ai_reply / automation_build | Sonnet 5.5, 1P | **Bedrock**; then Haiku 5.5 on Bedrock if eval passes | Credits + 20× cheaper | E |
| Groq analytics tasks | Groq 20b | Keep Groq **or** Bedrock gpt-oss-20b if credits confirmed ($0.07/$0.30, credit-paid) | Cheaper + credit | E |
| OpenAI | configured, idle | Remove from production env | Fewer secrets | V |

Circuit breaker / fallback: if Bedrock errors or throttles, fall back to the 1P API for the same model (cash), recorded
in the ledger with `provider=bedrock|claude`. Prompt caching: keep off for briefs (inputs are unique search results);
consider caching the static system prompt for agents/replies only if call volume grows (U benefit at today's volume).

## 3. Proposed diagram

```mermaid
flowchart TB
  CF[Cloudflare tunnel] --> APP
  subgraph LS[AWS Lightsail 2 GB - unchanged]
    APP[Flask app + worker]
    subgraph GW[In-app ModelRouter + existing AI ledger]
      RTAB[Routing table per purpose<br/>env-configured]
      BUD[Budgets: per user / per run / per app<br/>+ per-plan run quotas]
      CB[Fallback: Bedrock -> Anthropic 1P]
    end
    APP --> GW
    DB[(SQLite)]
    CACHE[(Candidate + brief cache<br/>SQLite, 14-day TTL)]
    APP --> DB
    GW --> CACHE
  end
  GW -->|drafts, fit, profile, agents, replies, builder<br/>AWS-credit eligible*| BR[Amazon Bedrock<br/>Claude Sonnet/Haiku 5.5, us-west-2]
  GW -->|briefs + search for QUALIFIED leads only<br/>cash| ANT[Anthropic API + web search]
  GW -->|analytics| CHEAP[Groq gpt-oss-20b<br/>or Bedrock gpt-oss-20b*]
  APP --> GPD[Google Places Text Search Pro mask + Place Details]
  APP --> OSM[(Local OSM DB)]
  EVAL[Offline eval harness<br/>Modal $30/mo free tier or Bedrock batch] -.scores.-> RTAB
  MON[External uptime probe + AWS Budgets alerts] -.-> APP
```

\* only if Billing → Credits shows the credit applies to Bedrock / Bedrock 3P model spend.

## 4. What is explicitly **not** proposed

* No migration off Lightsail, no Kubernetes, no RDS until SQLite or a single box is a measured limit.
* No Azure or Modal production workloads (see `10`, `13`).
* No self-hosted models.

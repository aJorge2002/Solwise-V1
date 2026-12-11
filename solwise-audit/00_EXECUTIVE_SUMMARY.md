# 00 — Executive summary

**Solwise comprehensive technical, financial and AI infrastructure audit. Read-only. 2026-12-07.**

## The short version
* **Solwise is cheap to run today: about $22 a month** (E). That is AWS Lightsail at about $13 (E) plus about $8.6 of AI in November (V, from the ledger).
* **Total AI spend since October is $11.55** (V).
* **It has 0 paying customers** (V: no Stripe subscriptions).
* **Revenue is the problem, not cost.** At the listed prices, modeled gross margin is 84 % today and 92 % after the fixes below (E).
* **77 % of all AI spend goes to Claude Sonnet 5.5 "research briefs"** (V). These are written for most candidate leads *before* the app checks whether a lead fits. In the December Pro run, 24 briefs ($2.88) produced 1 draft.
* **95 % of Claude spend uses Claude's web search tool** (V). Amazon Bedrock does not support that tool (V, AWS docs). So the $10,000 AWS credit can pay only for the small, tool-free share: drafts, agents and AI replies. That only works if the credit is an Activate credit. Generic promo credits exclude Marketplace, and Claude on Bedrock is billed through Marketplace.
* **Under today's setup, about 97 % of the AWS credit would expire unused** (E). Credit type, balance and expiry are UNKNOWN because AWS access had expired during the audit.
* **Azure won't pay for Claude** (V: Microsoft excludes Anthropic models from startup credits). **Modal's startup credits need VC funding** (V). Self-hosting open-weight models only pays above billions of tokens a month (E). Neither belongs in production now.

## What to do (detailed in `14_OPTIMIZATION_ROADMAP.md`)
1. **Today, 15 minutes, free:** In the AWS console, open Billing → Credits and record the credit's type, balance, expiry and applicable products. Then create 2 AWS Budgets and turn on Cost Anomaly Detection.
2. **Before the first paying customer:** add per-plan outreach quotas with paid top-ups. A heavy user on the $49 plan costs about $47 in AI (E).
3. **This week:** check fit *before* writing a brief, which cuts brief spend by an estimated 50–80 % (E). Look up phone and address with Places Details instead of Claude web search. Remove the idle OpenAI key from production.
4. **Within 2–8 weeks:** add an in-app model router that sends tool-free Claude calls to Bedrock, where the credit can pay for them. Run a small eval (about $5–15, needs approval), then move agents and replies to Haiku 5.5.
5. Keep AWS Lightsail. Add no new clouds and no gateway service.

## Scores (0–10)
Architecture 6 · AI engineering 6 · Cost efficiency 6 · Scalability 3 · Production readiness 5 · Security 7 · Reliability 5 ·
Commercial viability 4 · Financial sustainability 6 · Technical defensibility 3 · Enterprise readiness 2.
Reasons and the answers to the 13 questions are in `20_MASTER_AI_HANDOFF.md`.

## Key numbers
| Metric | Value | Label |
|---|---|---|
| AI spend Oct / Nov / Dec 1–8 | $0.03 / $8.59 / $2.93 | V |
| Cost per research brief / search round / draft / agent turn | $0.121 / $0.123 / $0.010 / $0.0053 | V |
| Pro outreach run (n = 2) | $1.10, $2.90 | V |
| Live AI caps | $3 per user per day, $10 per app per day, $50 per app per month; $3 per run | V |
| Google Places requests, all time | 19 (inside the free tier) | V |
| Paying subscriptions / MRR | 0 / $0 | V |
| Modeled AI+API per customer, now → optimized | $11.24 → $3.81 | E |
| Out-of-pocket at 50 customers, now → optimized with credits | $755 → $298 per month | E |

## Evidence and limits
Evidence came from:
* code inspection of 22 AI call sites and about 20 external services;
* one read-only, aggregate-only query against the live databases;
* read-only host stats;
* official pricing and program pages, checked 2026-12-07.

Not available:
* AWS billing and credits (expired credentials; no Cost Explorer API used);
* provider invoices;
* a real customer usage mix.

No code, config or cloud resource was changed. No paid AI call was made. Nothing was applied for.

## Reports
`00`–`15` and `20` are Markdown; `16`–`19` are CSV. All are in `solwise-audit\`.

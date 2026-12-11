# 13 — Credit runway (separate per provider; balances are not interchangeable)

Growth scenarios (E): **Conservative** 0 → 10 paying customers over 12 months; **Expected** 0 → 50; **Aggressive** 0 → 200
(linear ramps; averages 5 / 25 / 100 customers in year 1).

## 1. AWS — $10,000 (user-stated)

| Field | Value | Label |
|---|---|---|
| Verified balance | **UNKNOWN** (billing not readable; see `04` §7) | U |
| Activation status | Active on the account (per founder) | I |
| Expiration | UNKNOWN; Activate credits usually 1–2 years | V (typical) / U (actual) |
| Eligible | S3 (V); Lightsail (likely, UNVERIFIED); **Claude and other 3P models on Bedrock if Activate** (V terms) | V/U |
| Excluded | Anthropic 1P API, Groq, Google, Stripe, Twilio, Supabase, Cloudflare; Marketplace beyond Bedrock 3P spend; anything passed to end customers | V |
| Monthly consumption today | ≈ $13 (Lightsail + snapshots + S3) | E |
| Out-of-pocket today | ≈ $8.6 AI (Anthropic, not credit-eligible) + $0–13 AWS | E |

Consumption by scenario (year-1 totals, E):

| Architecture | Conservative | Expected | Aggressive | Exhaustion date | Unused-credit risk (24-month expiry) |
|---|---|---|---|---|---|
| A. As-is (only infra on credits) | $170 | $170 | $240 | > 50 years at this rate | **~97 % expires unused** |
| B. Bedrock for non-search Claude (agents, replies, drafts, builder) | $330 | $990 | $3,450 | Aggressive: ~month 24 (200 customers × $2.73 + $14 ≈ $560/month in year 2) | High (Conservative/Expected) |
| C. B + search split off so briefs' tokens run on Bedrock (≈ 80 % of AI eligible) | $700 | $2,900 | $11,000 | Aggressive: ~month 11; Expected: ~month 27 | Low–Medium |

Recommendation: do **B** now (low effort, same model), decide on **C** only when the Expected path is real (≥ 25 paying
customers), and only after confirming the credit is Activate-type and its expiry date. Never activate new AWS credits
(e.g. via Atlas) while the current ones are unused.

## 2. Azure — potential $5,000

| Field | Value | Label |
|---|---|---|
| Balance | $0 today; $200 on joining, up to $5,000 after business verification | V (program) |
| Activation | Not applied | V |
| Expiration | UNVERIFIED | U |
| Eligible | Azure-sold models (Azure OpenAI "Direct from Azure"), Azure compute | V |
| Excluded | **Claude in Foundry**, Hugging Face and other third-party / Marketplace models | V |
| Expected consumption | **$0** — Solwise has no Azure workload and the paid workload (Claude + web search) is excluded | E |
| Unused-credit risk | High if activated now | E |

When to activate: only if an eval shows an Azure OpenAI model (e.g. a mini/nano class) beats Haiku 5.5/Bedrock for drafting
or agent replies at lower cost. Otherwise skip — Azure would add a second cloud for little benefit.

## 3. Modal — potential $5,000

| Field | Value | Label |
|---|---|---|
| Balance | $0; Startup program requires partner-VC funding or > $1M raised → **likely ineligible** | V (terms) |
| Free tier | $30/month on Starter, no application | V |
| Expiration | Startup credits one-time, 1 year | V |
| Eligible | All Modal compute (GPU/CPU) | V |
| Expected consumption | $0–$30/month during eval months only | E |
| Unused-credit risk | Very high if a $5k grant were obtained: no production GPU workload exists and self-hosting doesn't pay at this volume (`10`) | E |

When to activate: never for production now. Use the free $30/month for the open-weight eval in `10` §4. Re-check only if
monthly LLM volume exceeds ~2–5 billion tokens or a fine-tuned model is needed.

## 4. Activation sequence

1. Now: read AWS Billing → Credits (type, expiry, Bedrock eligibility). Create 2 AWS Budgets.
2. Week 1–2: Bedrock for non-search Claude (if eligible), behind a switch with 1P fallback.
3. When an eval needs GPUs: Modal free tier.
4. Only with a proven Azure-OpenAI workload: Microsoft for Startups.
5. Ask Anthropic about Student Builder credits (the only credit that pays for the search-heavy 1P workload).

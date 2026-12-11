# 12 — Revenue and profitability analysis

## 1. Monetization as implemented (VERIFIED from code and live config names)

| Item | State | Label |
|---|---|---|
| Plans | Agency tiers Leads **$49**, Agency **$97**, Agency Pro **$197** per month (prices from `03 Status.md`; Stripe price ids configured live); legacy Starter/Growth/Operator monthly+yearly SKUs also configured | V (config) / V (notes for amounts) |
| Payment | Stripe Checkout + webhooks, event de-duplication | V |
| Trials / grants | Admin grants and redeemable codes (1–90 days); beta access code gate | V |
| AI allowances | Ledger per-user daily $ (live $3), per-user total, credits; `MeteredLedger` lifts per-user totals for paid plans; reply allowance counts chat-type purposes | V |
| Usage-based billing | Agencies can rebill AI and messaging to **their** clients with 0–300 % markup (`money/resale.py`); Solwise itself bills flat subscriptions only | V |
| Customer-level usage tracking | Yes (ledger per owner, `crm.usage` per client/month) | V |
| Unlimited-usage liability | Outreach runs are not counted per plan; only $ caps and the per-run cap bound them | V |
| **Current customers / revenue** | **0 active Stripe subscriptions**; 3 active grants (2 admin, 1 code); 1 agency, 3 clients in CRM. **MRR = $0** | V |
| Current monthly cost | ≈ $13 AWS (E) + ≈ $8.6 AI (Nov, V ledger) ≈ **$22/month gross** | E |

## 2. Scenario assumptions (E)

* ARPU **$97.80** = illustrative mix 40 % Leads, 40 % Agency, 20 % Agency Pro (no real mix exists).
* AI/API per customer: **current** blended $11.24 (90 % Base, 10 % High, `06`); **optimized** $3.81 (fit-before-brief,
  Places Details, Haiku/Bedrock for agents after eval).
* Places: $35/1,000 above 1,000 free (current); Pro mask $32 above 5,000 free (optimized). Groq $0.02/customer.
* Stripe 2.9 % + $0.30 per charge (not re-verified).
* Fixed infra: $14 (≤ 50), $20 (100), $80 (500, bigger Lightsail + managed DB), $200 (1,000), $2,000 (10,000 — needs
  re-architecture, very uncertain).
* Credit-eligible spend (AWS, if the credit is Activate and covers Lightsail): infra + Bedrock-routed Claude ≈ $2.73 per
  customer (current mix) / $1.00 (optimized).
* Excludes founder salary, support, marketing, taxes, chargebacks.

## 3. Scenarios — current cost structure

| Paying customers | MRR | Fixed infra | Variable AI | Variable external API | Payment processing | Gross profit | Gross margin | Contribution margin | Credit consumption / mo | Cash expense with credits | Cash expense after credits |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 10 | $978 | $14 | $112 | $0 | $31 | $820 | 83.8 % | $834 | $41 | $117 | $158 |
| 50 | $4,890 | $14 | $562 | $22 | $157 | $4,135 | 84.6 % | $4,149 | $150 | $604 | $755 |
| 100 | $9,780 | $20 | $1,124 | $79 | $314 | $8,243 | 84.3 % | $8,263 | $293 | $1,244 | $1,537 |
| 500 | $48,900 | $80 | $5,620 | $535 | $1,568 | $41,097 | 84.0 % | $41,177 | $1,445 | $6,358 | $7,803 |
| 1,000 | $97,800 | $200 | $11,240 | $1,105 | $3,136 | $82,119 | 84.0 % | $82,319 | $2,930 | $12,751 | $15,681 |
| 10,000 | $978,000 | $2,000 | $112,400 | $11,365 | $31,362 | $820,873 | 83.9 % | $822,873 | $29,300 | $127,827 | $157,127 |

## 4. Scenarios — optimized (E, after roadmap items R1–R8 in `14`)

| Customers | MRR | Total cost (no credits) | Gross margin | Credit consumption / mo | Cash with credits |
|---|---|---|---|---|---|
| 10 | $978 | $84 | 91.4 % | $24 | $60 |
| 50 | $4,890 | $362 | 92.6 % | $64 | $298 |
| 100 | $9,780 | $717 | 92.7 % | $120 | $597 |
| 500 | $48,900 | $3,915 | 92.0 % | $580 | $3,335 |
| 1,000 | $97,800 | $8,030 | 91.8 % | $1,200 | $6,830 |
| 10,000 | $978,000 | $81,742 | 91.6 % | $12,000 | $69,742 |

## 5. Break-even

* Against infrastructure only: **1 paying customer** (contribution ≈ $83 vs ≈ $14–22 fixed). (E)
* Against a notional $2,000/month founder cost: **≈ 25 customers** current, **≈ 23** optimized. (E)
* The binding risk is **per-customer heavy usage on the $49 plan** (≈ $47 AI at High) — not average margin.

## 6. Pricing recommendation

* **Hybrid**: keep flat subscriptions (they show 84–93 % gross margin) **plus included quotas** for the expensive actions —
  e.g. Leads: 2 outreach runs/month; Agency: 6; Agency Pro: 15 — and paid top-ups (e.g. $5 per extra run, ≈ 3× the
  measured $1.10–$2.90 cost). Exact numbers are illustrative; the ledger already has the data to enforce them.
* Meter separately: Pro research briefs, Google listing lookups beyond quota, AI replies/agents (already rebillable to
  agencies' clients).
* Do not price on credits: credits cover at most infra + the Bedrock-routable share and expire.

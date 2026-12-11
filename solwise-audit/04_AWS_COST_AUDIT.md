# 04 — AWS infrastructure and billing audit

## 1. Access achieved

| Source | Result | Label |
|---|---|---|
| AWS API (read-only, via the AWS MCP tool) | **Failed: credentials expired.** No local AWS CLI. No billing, credit, budget or Cost Explorer data was read. Cost Explorer was deliberately not used ($0.01 per request) | V |
| Host (SSH, read-only commands) | Instance, containers, disk, memory, cron | V |
| Project notes | Lightsail plan, snapshots, S3 bucket and lifecycle | V (documents) |

## 2. AWS services used or referenced

| Service | Used? | Detail | Evidence | Label |
|---|---|---|---|---|
| Lightsail | **Yes** | 1 instance `solwise-2gb`, us-west-2, 2 vCPU, 1.9 GB RAM, 58 GB disk (6.3 GB used), $12/month plan, daily auto snapshots, up 9 days, load avg 0.03–0.07, 550 MB RAM used, app container 62 MB | host checks 2026-12-08 | V |
| S3 | **Yes** | `solwise-offsite-backups`, encrypted nightly export, 90-day lifecycle; data set 8.6 MB | notes + `deploy/export-offsite.sh` | V |
| SES v2 / SNS | Yes, **on agency-owned keys** | not Solwise's bill | `messaging/aws.py` | V |
| EC2, Lambda, ECS, EKS, Fargate, RDS, DynamoDB, CloudFront, API Gateway, **Bedrock**, SageMaker, Cognito, CloudWatch, Route 53, Secrets Manager, Amplify, NAT, ELB, OpenSearch, ElastiCache | **No reference in code or deploy files** | DNS is Cloudflare; no VPC resources besides Lightsail's | repo search | V (code) / U (account may hold leftovers) |

## 3. Monthly consumption (gross → credits → cash)

| Line | Gross / month | Basis | Label |
|---|---|---|---|
| Lightsail 2 GB | $12.00 | plan price | V |
| Lightsail auto snapshots | ~$0.50–$2.00 | incremental snapshots of a 6.3 GB-used disk × $0.05/GB-month; size not measured | E |
| S3 backups | < $0.05 | ~90 × <10 MB × $0.023/GB | E |
| Data transfer | ~$0 | Lightsail includes transfer allowance; Cloudflare tunnel egress tiny | I |
| **AWS gross** | **≈ $12.5–$14** | | E |
| Promotional credit deductions | **UNKNOWN** | billing not readable | U |
| AWS cash out of pocket | **$0 if credits cover Lightsail, else ≈ $13** | Lightsail credit eligibility UNVERIFIED | U |
| After credits expire | ≈ $13 / month at today's load | | E |

Idle/waste found on host: none material (CPU idle, 51 GB free). The instance is oversized for current load but it is
already the cheapest sensible plan. Logging: `local` driver 3 × 10 MB, no CloudWatch → no logging cost. (V)

## 4. Credit terms (VERIFIED 2026-12-07)

* **AWS Activate terms** (aws.amazon.com/activate/terms, updated 2026-01-22): "AWS Marketplace is an Eligible Service solely
  when incurring Bedrock 3P Model Spend" → **Claude on Amazon Bedrock is payable with Activate credits.** Credits are for
  Solwise's own use and "cannot be passed on to any end customers".
* **Generic AWS promotional credit terms** (aws.amazon.com/awscredits, updated 2026-09-24) exclude AWS Marketplace. If the
  $10,000 is a non-Activate promotional credit, **Claude-on-Bedrock may not be covered.**
* Activate Founders tops out at $5,000; Portfolio needs a provider org ID. A $10,000 balance therefore suggests Portfolio
  (perhaps via NVIDIA Inception) or another credit type — **verify** in Billing → Credits ("Applicable products", "Expiration").
* Activate credits "usually expire within 1–2 years".

## 5. Can Claude move to Bedrock and be paid by credits?

| Claude workload | Needs server web search? | Bedrock possible? | Share of Claude $ (observed) | Label |
|---|---|---|---|---|
| Brief, candidate search, details | **Yes** (`web_search_20260209`) | **Not as-is**: "The Anthropic web_search server tool is not supported on Amazon Bedrock" (AWS docs) | 95 % | V |
| Draft, write-again, fit, profile, agent turns, AI replies, automation builder | No | **Yes**, same SDK (`anthropic[bedrock]` / `AnthropicBedrock`) with `anthropic.`-prefixed model ids; the `server-side-fallback` beta and some betas may not be available — must be tested | 5 % now; grows with agent/reply use | V (docs) / I (feature parity) |

Options for the search-dependent 95 %:
1. **Keep on the Anthropic API** (cash) and cut its cost (fit-before-brief, Haiku eval, Places Details). Cheapest in effort.
2. **Split search from synthesis:** do searches with a separate search API or AWS AgentCore Gateway's web-search tool, then
   send results to Claude on Bedrock (credit-paid). Medium–high effort; search fees remain cash unless the search tool is
   itself credit-eligible (U).
3. **Claude Platform on AWS** (Anthropic-operated, full API parity incl. web search, billed through AWS Marketplace): whether
   Activate credits apply is **UNKNOWN** — Activate's Marketplace exception names only "Bedrock 3P Model Spend". Ask AWS
   support before relying on it.

## 6. Budgets, alerts, anomaly detection

**UNKNOWN** (could not read the account). Recommended, free: two AWS Budgets (cost budget $25/month with 80 %/100 %
alerts; a credits-included "actual cost" budget to catch cash charges), and Cost Anomaly Detection (free).

## 7. How to obtain the missing billing data safely (founder, in the console, no cost)

1. Billing and Cost Management → **Credits**: note each credit's name, remaining balance, expiration date and
   "Applicable products" (look for Amazon Bedrock / AWS Marketplace / Lightsail). Screenshot without the account id.
2. Billing → **Bills** for Oct, Nov, Dec: per-service totals, and the "Credits" line vs "Total".
3. Billing → **Budgets**: list existing budgets/alerts (creating two cost budgets is free).
4. Optional: Cost Explorer UI in the console (viewing in the console is free; only the API is charged).
5. If credentials for the audit tool are wanted, use a **read-only** role (`ReadOnlyAccess` + `AWSBillingReadOnlyAccess`);
   do not widen any existing role.

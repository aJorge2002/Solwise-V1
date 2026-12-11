# 15 — Missing information and how to obtain it safely

| # | Missing item | Why it matters | How to get it (no cost, no privilege change) | Owner |
|---|---|---|---|---|
| 1 | AWS credit type, remaining balance, expiry, applicable products | Decides Bedrock routing and runway | Console → Billing and Cost Management → Credits. Note "Applicable products" (Amazon Bedrock / AWS Marketplace / Lightsail) | Founder |
| 2 | AWS bills Oct–Dec by service, credits applied, cash charged | Exact gross vs cash | Console → Billing → Bills (per month). Cost Explorer **console** view is free; avoid the API ($0.01/request) | Founder |
| 3 | Existing AWS budgets/alerts/anomaly monitors | Spend protection | Console → Budgets; Cost Anomaly Detection | Founder |
| 4 | IAM scope of the server's S3 backup credential and any other IAM users | Least privilege | Console → IAM → Users/Roles → attached policies (read only) | Founder |
| 5 | Anthropic invoices Nov–Dec | Confirm ledger ≈ invoice; detect SDK-retry double billing (F17) | console.anthropic.com → Billing → Invoices / Usage export | Founder |
| 6 | Google Cloud billing for Places (SKU lines), and whether the $300 trial credit is still live | Places cost after free tier | Google Cloud console → Billing → Reports filtered to Places API | Founder |
| 7 | Groq and OpenAI usage pages | Confirm cents-level spend; then revoke OpenAI key | Provider consoles | Founder |
| 8 | Supabase plan and MAU; Cloudflare plan; domain renewal cost | Fixed costs | Provider dashboards | Founder |
| 9 | NVIDIA Inception member-portal offers (partner credits, Activate Portfolio provider id) | Possible extra AWS credits | Inception portal | Founder |
| 10 | Anthropic Student Builder credit amount/eligibility | Only credit for the 1P search workload | Form at anthropic.com/contact-sales/for-student-builders (submit only with founder approval) | Founder |
| 11 | Microsoft for Startups credit expiry | Runway | Microsoft for Startups portal after sign-up | Founder |
| 12 | Real plan mix and usage per paying customer | Replaces illustrative ARPU and usage profiles | Ledger + billing.db after first customers (aggregate query like the one used here) | Engineering |
| 13 | Production latency (AI first-token/completion), error rates, queue delays | Capacity and UX | Add timing to ledger rows; external probe | Engineering |
| 14 | Snapshot storage size | ±$2/month | Lightsail console → Snapshots | Founder |
| 15 | Dependency vulnerability scan | Security | `pip-audit` locally (needs approval to install) | Engineering |
| 16 | Model quality of Haiku 5.5 / open-weight candidates on Solwise tasks | Substitution safety | Eval in `10` §4 (≈ $5–15, needs approval) | Engineering |
| 17 | Whether Claude Platform on AWS (Marketplace) charges are covered by Activate credits | Would let briefs (web search) run on credits with no code change beyond the client | AWS Support case / Activate team question | Founder |

Audit limitations: AWS API access failed (expired credentials); no paid calls were made; message-table monthly counts
failed (schema has no `created_at` there) and were not retried; telemetry was aggregate-only.

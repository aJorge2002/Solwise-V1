# 07 — Startup credit opportunities

Verified 2026-12-07 from official pages (URLs in `19_CREDIT_OPPORTUNITIES.csv`). Nothing was applied for. Founder context:
self-funded US student, accepted into NVIDIA Inception (per founder), AWS account holding $10,000 of credits (balance and
type UNVERIFIED).

## 1. The key facts that decide everything

1. **Solwise's cash AI spend is ~95 % Claude-with-web-search on Anthropic's own API** (V). No AWS, Azure or Modal credit pays
   for Anthropic's first-party API.
2. **AWS Activate credits can pay for Claude on Amazon Bedrock** (V, Activate terms 2026-01-22) — but **Bedrock has no Claude
   web search tool** (V, AWS docs). Generic AWS promotional credits exclude Marketplace (V), so the credit type matters.
3. **Azure startup credits do not cover Claude in Foundry** ("Models billed by third-party providers (including Anthropic)…
   are not eligible", Microsoft Learn, 2026-10-22) (V). They cover Azure-sold models (Azure OpenAI).
4. **Modal startup credits require partner-VC funding or > $1M raised** (V) — a self-funded founder is likely ineligible.
   Modal's free Starter plan gives $30/month (V).
5. **Anthropic's startup program is closed** to new applicants (V). A Student Builder credit form exists (amount U).
6. Google for Startups credits **exclude Google Maps Platform** (Places) (V).

## 2. Prioritized shortlist (by expected out-of-pocket savings ÷ effort)

| Rank | Action / program | Why | Expected 12-month cash saved | Effort | Label |
|---|---|---|---|---|---|
| 1 | **Verify the existing $10k AWS credit** (type, expiry, applicable products) | Decides whether Bedrock routing is worth doing at all | enables #2 | 10 min | V (need) |
| 2 | **Route non-search Claude calls to Bedrock** (drafts, agents, AI replies, builder, profile, fit) | Credit-covered if Activate; same model | ~5 % of today's Claude spend; **most of future agent/reply spend** (E: $1.6/customer/month at Base) | 1–3 days + eval | E |
| 3 | **Anthropic Student Builder credits** (anthropic.com/contact-sales/for-student-builders) | Only program that pays for the search-heavy workload on the 1P API | UNKNOWN (amount not published) | Low | U |
| 4 | **NVIDIA Inception partner offers** (member portal) | Already accepted; check the portal for AWS Activate Portfolio provider status and partner credits | UNKNOWN | Low | I |
| 5 | AWS Activate (only if the existing credit is **not** Activate) | Founders tier $1k–$5k | 0–5,000 | Low | V |
| 6 | Microsoft for Startups (Azure) | $200 now, $5k after verification; useful only if an Azure-OpenAI model is adopted for a workload | 0–300 realistic | Medium | V |
| 7 | GitHub Student Developer Pack | Small perks ($25 Stripe fee credit, $100 Azure) | ~$125 | Trivial | V |
| 8 | Modal Starter ($30/month free) | Enough for open-weight evals; no application | evaluation only | Trivial | V |
| — | Modal Startups / Academics | Likely ineligible / research-only terms unclear | 0 | Medium | V / U |
| — | Google Cloud Start ($2k) | Doesn't cover Places; Solwise uses no GCP compute | 0 | Low | V |
| — | Cloudflare (≤$10k), Together (≤$15k), Runpod ($1k), Groq partner | Cover services Solwise doesn't pay for, or need funding | ~0 | — | V |
| — | Twilio | No standing startup credits; Twilio is agency-paid anyway | 0 | — | V |

Not researched to the official-page level (UNVERIFIED, listed so they are not invented): Exa, Tavily, Firecrawl, Brave,
Serper, Apollo, Hunter, Supabase, Neon, MongoDB, Pinecone, Qdrant, Weaviate, Upstash, Vercel, Resend, Sentry, Oracle,
DigitalOcean, IBM, OpenAI, Fireworks, Mistral, Cohere, OpenRouter, Hugging Face. Of these, only a **search API**
(relevant if search is split off Claude for Bedrock) and **Sentry** (error tracking) would matter to Solwise.

## 3. Does NVIDIA membership help?

| Benefit | Value to Solwise | Label |
|---|---|---|
| DLI codes (20 per year per founder's note; Inception page: "codes for free self-paced courses") | Training only, not compute | V |
| Partner cloud credits | Amounts not published; check the member portal | U |
| Activate Portfolio via Inception | Plausible route to a larger AWS package; not confirmed on an official page | U |
| Preferred GPU pricing | Irrelevant until there is a GPU workload | V |

## 4. Combining restrictions

* AWS: one Activate package per company; credits cannot be passed to end customers (agencies' clients). (V)
* Azure: Anthropic and Marketplace models excluded. (V)
* Modal startup credits are one-time, 1-year. (V)
* Anthropic startup credits cannot be used on AWS/GCP/Azure. (V)

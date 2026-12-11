# 06 — Feature-level unit economics

Full table: `18_FEATURE_COSTS.csv`. Measured unit costs come from the live ledger (V); usage per customer is an assumption
(E) because there are **no paying customers yet** (V: 0 Stripe subscriptions; 3 admin/code grants).

## 1. Cost model and fixed costs

Total workflow cost = LLM input + LLM output + search fees + external API + compute + DB + storage + network + retries.
Compute/DB/storage/network are shared fixed costs (Lightsail + snapshots + S3 ≈ **$14/month**, E) and are allocated
separately; per-execution compute is effectively $0 at current load (CPU idle). Retries: the ledger records one settled
row per logical call; an SDK retry after a server-side bill would be under-recorded (U frequency), so no retry uplift is
added — noted as a risk, not double-counted.

## 2. Unit costs (measured where possible)

| Feature | Cost per execution | Basis | Primary driver | Label |
|---|---|---|---|---|
| Research one lead (brief) | **$0.121** | 73 calls | 44k input tokens of search results + ~2.3 searches | V |
| One candidate-search round | $0.123 | 13 calls | 32k input + searches | V |
| Draft one outreach email | **$0.010** | 43 calls | output tokens | V |
| One drafted lead, all outreach spend included | **$0.265** | $11.38 / 43 drafts | briefs on non-qualifying candidates | V (blended; includes the founder's testing) |
| One Pro outreach run | **$1.10 and $2.90** (the only two runs in the table) | runs.cost_micro | briefs ≈ 99 % of the Dec run | V (n = 2) |
| Research 100 businesses | ≈ $13.70 | 100 × $0.121 + 13 rounds × $0.123 | briefs | E |
| Generate one *qualified* lead | $0.27 (blended) to $2.90 (Dec run: 1 draft) | above | fit after brief | V range |
| Agent turn | $0.0053 | 7 calls | thinking + output | V |
| AI reply | $0.005–$0.04 | agent proxy; worst case from caps | output | E |
| P&L interpretation | $0.0004 (cached thereafter) | 7 calls | — | V |
| Financial document (PDF) read | $0.0005 | 2 calls | — | V |
| Google listing request | $0 inside 1,000/month; then $0.035 | 19 requests | Enterprise field mask | V |
| Website creation | not implemented | — | — | V |

Cached vs uncached: P&L interpretations and identical chat questions are cached (repeat cost $0). Outreach has **no**
cache: re-running the same area/trade repays the full brief cost. (V)

## 3. Per-customer monthly cost (scenarios, E)

| Profile | Runs | AI msgs (agents+replies) | Places req | Claude $ | Places $ | Groq $ | **Total AI/API** |
|---|---|---|---|---|---|---|---|
| Low | 2 × $1.10 | 50 × $0.0053 | 16 | $2.47 | $0 | $0.01 | **$2.48** |
| Base | 4 × $1.50 | 300 × $0.0053 | 32 | $7.59 | $0 until ~31 customers, then $1.12 | $0.02 | **$7.61** |
| High | 12 × $3.00 (cap) | 1,500 × $0.0053 | 96 | $43.95 | $3.36 | $0.05 | **$47.36** |

Blended (90 % Base, 10 % High) ≈ **$11.24/customer/month** AI + Places-free; this is the figure used in `12`.
(Earlier audit used $0.016/message and $1.00/run; the live data lowers the per-message figure and raises the per-run one.)

## 4. Gross margin at current list prices (E, per customer, Base profile, before fixed costs)

Stripe fee assumed 2.9 % + $0.30 (standard US card pricing; not re-verified).

| Plan | Price | Stripe fee | AI/API (Base) | Contribution | Margin |
|---|---|---|---|---|---|
| Leads | $49 | $1.72 | $7.61 | $39.67 | 81 % |
| Agency | $97 | $3.11 | $7.61 | $86.28 | 89 % |
| Agency Pro | $197 | $6.01 | $7.61 | $183.38 | 93 % |
| Leads, High profile | $49 | $1.72 | $47.36 | **–$0.08** | **≈ 0 %** |

**Liability:** a High-usage customer on the $49 plan is break-even or loss-making. Outreach runs should be metered per
plan (e.g. runs or briefs per month) — the ledger already records everything needed.

## 5. Optimization levers by feature

| Feature | Lever | Expected effect | Quality risk | Label |
|---|---|---|---|---|
| Briefs | Fit/qualify before brief | −50 % to −80 % of brief spend (Dec run: 23 of 24 briefs did not become drafts) | None for kept leads | E |
| Briefs | Haiku 5.5 (after eval) | $0.121 → ≈ $0.03 (searches ≈ $0.023 + tokens ≈ $0.005) | Unknown — eval required | E |
| Details | Places Details instead of Claude search | $0.109 → ≈ $0–$0.017 | Lower (structured source) | E |
| Drafts / agents / replies | Bedrock (credit-paid) | Cash → credits; same model | None expected (parity to test) | I |
| Search rounds | Cache per area+trade (7–30 days) | −30–60 % on repeat runs | Staleness | E |

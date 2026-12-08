# 06 — Cost analysis and before/after scorecard

All eval runs: real pipeline, production keys, throwaway data, one run per case and code version (small sample; see
rubric §Instability). Model settings: search and drafts Sonnet 5.5; brief, details, fit, profile Haiku 5.5; web search
`web_search_20250305`. Costs are from each run's own ledger at list prices (Sonnet $2/$10, Haiku $0.10/$0.50 per MTok,
search $10 per 1,000); provider invoices were not read.

## 1. Scorecard

| Metric (rubric id) | Production before PR #96 (Prod) | Baseline: `main` e3131b3 (Live) | After: this branch (Live) |
|---|---|---|---|
| Runs reaching the asked count (D1) | 0 of 2 (both stopped on budget) | 2 of 2 local cases; 0 of 3 Anywhere | 3 of 3 local cases, incl. the "5 more" repeat |
| Leads actually in the area | n/a | Fresno: **3 of 5** (2 in Fountain Valley / LA) | Fresno: 5 of 5; SLO: 5 of 5 |
| "5 more in the same market" | n/a | **3 of 5, stopped at $2 cap, 17.9 min** (branch before the lookup fix) | **5 of 5, $1.14, 12.3 min** |
| Malformed inputs refused (D9) | n/a | 1 of 2 ("9340" ran: $1.77, 0 leads) | 2 of 2 |
| Sourced reason per lead (D5) | 0 of 34 briefs had any fact | All leads (gap or signal) | All leads; phone-number "reasons" no longer accepted |
| Facts per researched lead (D6, target ≥ 3) | 0 | median ~1–2 (no-website businesses dominate) | median ~1–2 — **target not met** |
| Reachable (D4) | — | 10 of 10 (phone); 0 with email | 15 of 15 (phone); 2 with email |
| Cost per lead (D7, target ≤ $0.50) | **$11.38 per drafted lead** (1 draft) | SLO $0.090; Fresno $0.071 per *valid* lead | SLO $0.049–0.055; Fresno $0.053; repeat $0.23 |
| Wall time, 5 leads (D8, ≤ 15 min) | runs stopped at 3–9 min | 5.9 and 2.1 min | 2.4, 2.6, 2.8 min; repeat 12.3 min |
| Honest final message | no | "each with an email" with 0 emails | "N with an email address, M to call" |
| Cache reuse (D10) | n/a | **not measured** (same-owner repeats skip known businesses before any brief) | not measured |
| Human-judged draft and reason quality (H1–H3) | — | **not measured** (needs the founder) | not measured |

Not claimed: reliability percentages (n = 1 per case), competitor parity (no competitor run on the same inputs).

## 2. Where the money goes (after-fix runs)

| Cost line | Share of AI spend | Unit cost | Rises with |
|---|---|---|---|
| Research briefs (Haiku + ~2 searches) | ~70% | $0.025 each | Candidates researched (now: located, not already screened out) |
| Candidate searches (Sonnet + up to 6 searches) | ~25% | $0.07–0.09 per round | Rounds needed (thin markets need more) |
| Drafts (Sonnet, email + call opener + text) | ~10% | $0.010 per lead | Leads |
| Google listings (Enterprise fields) | $0 so far | $35/1,000 after 1,000 free/month (server-wide) | Runs × trades × places |
| Google address lookups (Pro fields, new) | $0 so far | $32/1,000 after 5,000 free/month | Unlocated candidates (49 in the hard run) |
| Failed and wasted runs | — | Baseline: $1.77 (typo) + $0.92 (Anywhere) for 0 leads | Prevented by input checks; Anywhere hidden |

Fixed costs (unchanged): Lightsail $12/month + snapshots/S3 ≈ $1–2; Supabase and Cloudflare free tiers (inferred).

## 3. Scenarios (estimates, per paying customer per month)

| Profile | Usage | AI + API cost | Notes |
|---|---|---|---|
| Light | 2 runs × 10 leads, fresh markets | ≈ $1.10 | $0.055 per lead |
| Typical | 4 runs × 10 leads, half repeats in the same market | ≈ $3.00 | repeats ≈ $0.23 per lead |
| Heavy | 20 runs × 25 leads (500 leads) | ≈ $50–115 | above Agency tier lead caps (100 / 300 / 1,000 per month); owner plans have **no lead cap** |

Google beyond free allowances: about 33 runs a month server-wide before listings cost $35/1,000 (≈ $0.50–1 per run).
**Gross margin at list price** (Leads $49, typical customer): ≈ 90% after Stripe fees (estimate). The real risk is not
the average but owner-plan users with no lead cap (finding: add a monthly lead cap to owner plans before selling them
for outreach).

## 4. Savings achieved (measured, n = 1 per case)

* Cost per lead on a fresh market: $0.090 → $0.055 (SLO), and 3 → 5 valid Fresno leads for about the same spend.
* "5 more" run: from stopped at $2.00 with 3 leads to done at $1.14 with 5 leads (≈ −65% per lead).
* Input checks prevent the $1.77 zero-lead typo run; hiding Anywhere prevents ~$0.92 zero-lead runs.
* Versus production before PR #96: $11.38 per drafted lead → ≈ $0.05–0.23.

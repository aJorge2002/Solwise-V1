# 04 — What "better" means for the core job (defined before changing the run)

Harness: `eval/eval_runs.py` runs the real `runs.execute` pipeline in the app container with the production provider
settings, a throwaway data folder (own ledger, store and cache) and a $2.00 per-run cap. Fixed cases:

| Case | Type | Inputs |
|---|---|---|
| `web_trades_slo` | Representative | Website design and local SEO → contractors and trades, San Luis Obispo, CA, 5 leads |
| `receptionist_dental_fresno` | Representative | AI receptionist → medical and dental offices, Fresno, CA, 5 leads |
| `anywhere_startups` | Hard (no area) | Bookkeeping / fractional CFO → "seed-stage SaaS startups", Anywhere, 3 leads |
| `malformed_no_place`, `malformed_bad_zip` | Malformed | Empty place; "9340" |
| Repeat of `web_trades_slo` | Cache | Same inputs again, same data folder |

Tuning vs held-out: no prompt was tuned in this work. If prompts are tuned later, tune on the two representative cases
and keep `anywhere_startups` plus a new market (e.g. Reno, NV salons) held out.

## Deterministic checks (computed by the harness)

| # | Metric | Definition | Provisional target (before baseline) |
|---|---|---|---|
| D1 | Completion | Run status `done` and leads = requested, or an accurate message saying why fewer | 100% of runs end with an accurate message; ≥ 2 of 3 cases reach the count |
| D2 | Budget | Run cost ≤ cap ($2) and never "budget used up" before any lead | 100% |
| D3 | Grounding | Every kept brief fact has a source URL (by construction) | 100% |
| D4 | Reachable | Leads with a published email or a phone | ≥ 80% of leads |
| D5 | Reason | Leads with ≥ 1 sourced reason (quoted signal or detected site gap) | 100% of leads |
| D6 | Richness | Sourced brief facts per researched business | ≥ 3 median |
| D7 | Cost per lead | Ledger cost ÷ leads | ≤ $0.50 |
| D8 | Latency | Wall time per run | ≤ 15 min for 5 leads |
| D9 | Malformed input | Refused before any paid call | 100% |
| D10 | Cache | Repeat run makes no brief call for businesses already researched | 0 repeat briefs |

## Human judgment (founder; not an AI judge)

For 10 leads sampled across runs: (H1) is the quoted reason correct on the source page and relevant to the offer
(yes/no); (H2) would you send the email as is / with small edits / not at all; (H3) is anything in the email not
supported by the lead's facts (yes/no). Solwise's own review of drafts is recorded separately as **AI review**, not as
ground truth.

## Instability

AI runs vary. Each live case was run once per code version because of the $10 budget; differences smaller than one
lead or about 30% in cost are within noise and are not claimed as improvements.

Recorded settings: main model `claude-sonnet-5-5` (search, drafts), `claude-haiku-5-5` for brief, details, fit,
profile (production `.env` since 2026-12-08), web search `web_search_20250305`, effort low (medium for drafts).

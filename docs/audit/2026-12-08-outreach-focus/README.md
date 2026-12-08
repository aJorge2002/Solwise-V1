# Solwise focus review: finding qualified local clients (2026-12-08)

Files: `01_CURRENT_STATE.md` (what works), `02_FOCUS.md` (A), `03_COMPETITORS.md` (B), `04_RUBRIC.md` + `eval/` (C),
`05_FINDINGS.md` (D), `06_COST_AND_SCORECARD.md` (F, G). Code changes are on branch `feat/outreach-depth`
(uncommitted, not deployed).

## A. Focus

Freelancers and 1–5 person agencies selling websites, local SEO, answering or review services to local service
businesses in the western US. Core job: **10 local businesses I can contact today that need what I sell, with the proof
and a message I'd send.** Deepen: Outreach Pro run and the free client report. Maintain: billing, Google listings, the
OpenStreetMap list, the research cache. Freeze: financial analytics, agency CRM, messaging, agents, Anywhere runs.
Retire candidates: dormant Groq research modules, the unused OpenAI provider key. Provisional: there is no customer
evidence (0 paying customers, no feedback data). Validation: 5 target users each read one finished run for their own
market and answer "would you contact 3 of these this week?" and "would you pay $49/month for this?".

## B. Competition

LeadSwift ($25–100/mo, finding + unlimited sending), D7 ($45+), Scrap.io ($59, volume), Outscraper ($3/1,000 rows),
Get Map Leads (AI site audit, unverified), Apify audit actors ($0.004/business), Explee, Clay, and Google Maps + ChatGPT.
They win on volume, data cost and sending. None verified combines a **quoted, sourced reason** with **approval-first**
email + call opener + text. That is the narrow opening, and it is only a hypothesis: no competitor was run on the same
inputs, and site checks alone are commoditised.

## C. Quality baseline (fixed cases, real pipeline)

`main` before this work: local runs finish 5/5 in 2–6 minutes for $0.21–0.45, but 2 of 5 Fresno leads were 200+ miles
away; a typo ZIP ran for $1.77 with 0 leads; Anywhere found 0 of 3 for $0.92; "5 more in the same market" stopped at its
$2 cap with 3 of 5. Production before PR #96: 0 of 2 runs finished; 34 of 34 briefs empty.

## D. Top findings

1. "City, ST" made the whole state the run area (critical, fixed).
2. Typo ZIPs started full paid runs (high, fixed).
3. Unlocatable web-search businesses got paid research, then were held (high, fixed with a Google address lookup).
4. Messages claimed emails that didn't exist and hid failed searches, briefs and listings (medium, fixed).
5. Phone numbers accepted as "reasons" (medium, fixed). 6. Unsupported marketing claims (medium, fixed wording).
7. Facts per lead stay low (~1–2) for businesses without websites; emails are rare (open).

## E. Implemented (branch `feat/outreach-depth`)

| Change | Files | Verified by |
|---|---|---|
| State names/codes are not places; a state alone is refused | `outreach/buyers.py` | unit + live (Fresno 3/5 → 5/5 in area) |
| Digit-only places must be 5-digit ZIPs | `outreach/buyers.py` | unit + live (typo refused) |
| Google address lookup before paid research for unlocated businesses | `outreach/places.py`, `outreach/runs.py` | unit + live (repeat run 3/5 at $2 → 5/5 at $1.14) |
| Honest messages: emails vs calls, failed searches, failed briefs, Google limits, report map failures | `runs.py`, `places.py`, `leadreport/engine.py` | unit + live |
| Quoted reasons need ≥ 4 real words | `outreach/brief.py` | unit |
| Claims match behaviour; Anywhere hidden from the form | `opening.html`, `report.html`, `work_outreach.html` | unit (report test) |

Tests: full suite **7,451 passed, 0 failed** (6 shards). New tests in `tests/test_outreach_depth_fixes.py`.

## F–G. Cost and scorecard

See `06_COST_AND_SCORECARD.md`. Headline: cost per lead $0.09 → ~$0.05 on fresh markets; $0.66 → $0.23 on repeat
markets; every after-fix run finished 5/5 within 3 minutes (fresh) or 13 minutes (repeat). Eval spend: ≈ $7.25 of the
$10 approved. Unmeasured: human judgement of drafts and reasons, cache reuse, reliability rates, competitor parity.

## H. Remaining work for the same job (exit criteria before any feature expansion)

1. **Founder review** of 10 leads (H1–H3 in the rubric). Exit: ≥ 8/10 reasons correct and relevant, ≥ 6/10 drafts
   sendable with small edits.
2. **Exclude non-buyers** (distributors, wholesalers) from Google listings using the place type. Exit: 0 in 3 runs.
3. **More facts for no-website businesses** (median 1–2 now): use the Google listing's own details (hours, rating)
   already fetched. Exit: median ≥ 3 facts per lead.
4. **Lead cap for owner plans** (no cap today). Exit: heavy usage bounded under the plan price.
5. **Four funnel events** (run started, lead accepted, email sent, won). Exit: retention measurable.
6. **Validation step** with 5 target users (see A). Exit: ≥ 3 of 5 would contact leads and ≥ 2 would pay.
7. Repeat each eval case 3× on two new held-out markets (e.g. Reno salons, Sacramento dentists). Exit: ≥ 90% of runs
   reach the count within budget; no out-of-area leads.

## What the evidence does not support

* Any claim of customer demand, retention or willingness to pay (none exists).
* "Better than LeadSwift/D7" (no same-input comparison).
* Reliability percentages (one run per case).
* "Every claim has a source" for *drafts*: kept brief facts are sourced by construction; drafts are checked by
  `checks.copy_problems` but no human has judged them.
* Coverage outside the western US (the business list does not cover it).

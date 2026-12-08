# 05 — Prioritized findings for the core job

Evidence types: **Live** = observed in an eval run (`eval/`), **Prod** = production data (aggregate, read-only),
**Code** = code review only. "Fixed" means fixed on branch `feat/outreach-depth` with tests; not deployed.

| # | Severity | Finding | Customer impact | Files | Evidence | Action |
|---|---|---|---|---|---|---|
| 1 | Critical | **"Fresno, CA" made the whole state the run area**: the comma split made "CA" a city, so any California address counted as in the area (and "CA" was geocoded and searched as a place) | Leads hundreds of miles away presented as local; 2 of 5 baseline Fresno leads were in Fountain Valley and Los Angeles | `outreach/buyers.py` (parse), `outreach/qualify.py:131` | Live (baseline vs after) | **Fixed**: state names and codes are qualifiers, not places; a state alone is refused |
| 2 | Critical (fixed in PR #96) | All 34 production briefs were empty: the filtered search returned no citations, so every line was dropped | Every lead lacked its reason; $8.85 spent for nothing visible | `outreach/brief.py`, `claude_client.py` | Prod | Fixed and deployed 2026-12-08 (PR #96) |
| 3 | High | **A mistyped ZIP ("9340") started a full paid run** as a city name | $1.77 spent, 139 businesses, 0 leads in the baseline | `outreach/buyers.py` | Live | **Fixed**: refused with a clear message |
| 4 | High | **Most web-search businesses could not be placed**: no website, no cited address; each still got a paid brief, then was held "where they work could not be confirmed" | A "find 5 more" run stopped at its $2 budget with 3 of 5 leads after 18 min; ~52 of 61 held for location | `outreach/runs.py` (work_pro) | Live | **Fixed**: Google address lookup (address fields only) before paid research; not found there = skipped, no brief |
| 5 | High | Both production runs stopped on budget before finishing (pre-PR #96: Sonnet briefs at $0.12 each, empty) | The core job never completed for a real user | — | Prod | Resolved by #2 + Haiku briefs; baseline runs now finish in 2–6 min for $0.21–0.45 |
| 6 | Medium | Finished message said "each with an email" when 0 of 5 leads had an email address | Users expect sendable emails and find call-only leads | `outreach/runs.py` | Live | **Fixed**: "N with an email address, M to call" |
| 7 | Medium | Phone numbers and labels accepted as quoted "reasons" ("Current Patients: (559) 325-0700") | The shown proof of need proves nothing | `outreach/brief.py` | Live (AI review) | **Fixed**: a quoted reason needs ≥ 4 real words |
| 8 | Medium | Silent failures: failed brief, Google listings capped or failing ("0 found"), failed searches counted as searched, every search failing shown as "no businesses here", free-report map failure shown as "none found" | Users draw wrong conclusions about their market | `runs.py`, `places.py`, `leadreport/engine.py` | Code + tests | **Fixed** (feed notes and accurate final messages) |
| 9 | Medium | Unsupported claims: "scores every business for fit"; the free report's "an email, a call opener and a text for each one"; "Write the email in Leads" | Promise exceeds behaviour | `opening.html`, `report.html` | Code | **Fixed** wording |
| 10 | Medium | **Anywhere runs** (added earlier today) delivered 0 of 3 startup leads for $0.92: the free need checks are built for local businesses | Wasted spend, wrong expectations | `buyers.py`, `work_outreach.html` | Live | **Hidden** from the form (still accepted when typed); frozen |
| 11 | Medium | Distributors and supply houses appear as trade leads (e.g. an electrical distributor) via Google listings | A few irrelevant leads | `outreach/places.py`, buyer kinds | Live (AI review) | Open: exclude listing types such as wholesalers (needs a types field; next) |
| 12 | Low | Emails are rare: 1 of 10 after-fix leads had an email address; the rest are call/text leads | The email draft is often unsendable; the call opener is the real channel | `qualify.py`, `brief.py` (strict own-domain / listing rules) | Live | Open: keep strictness; present call-first leads honestly (done in #6) |
| 13 | Low | A run that ends with fewer leads than asked is `done` | Status list reads as success | `runs.py` | Code | Open (message is accurate now) |
| 14 | Low | No funnel events for outreach (run started, lead accepted, sent, won) | Cannot measure retention or value | `web/outreach_routes.py` | Code | Open: add 4 events before the validation step |

Security and tenancy checks for this path (code review, unchanged): every outreach query filters by owner; the shared
research cache holds only public business facts (no owner id); site fetches pin public IPs and honour robots.txt; drafts
require Accept then Send. Not re-tested here: cross-tenant access with two real accounts.

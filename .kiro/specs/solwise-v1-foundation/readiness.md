# Solwise V1 readiness (2026-10-12, after plan section 2A)

## Verdict
**Ready for a small, invited private beta of profit-and-loss and sales uploads once D5 is done** (Groq plan upgrade,
Waitress, privacy page). **Not V1-complete** against the spec: original file + correction history (D1), public demo
uploads (D2), balance sheet / cash flow (D3) and grounded AI chat (D4) are still missing and await approval.

Why: the core promise holds end to end on the owner's own files (deterministic figures, every finding in five parts
with evidence back to the owner's cells, nothing estimated, no model call on any page view), and isolation, upload
limits and sessions are in place. What blocks inviting people is operational (D5), not the analysis.

## What works (verified)
- Owner fixtures through the real routes with a throw-away app (fake sign-in, fake AI, temp databases):
  `clean_pl.csv`, `messy_pl.csv`, `coffee_monthly_pl.csv`, `uk_mgmt_accounts.xlsx` reach a report; `uk_sales_orders.xlsx`
  reaches the sales overview; all reach `/areas` (`tests/test_v1_owner_files_end_to_end.py`, 5 tests).
- Every report finding shows Finding / Evidence / Business impact / Next action / Uncertainty and limits. Money impact
  only where the engine holds the figure (loss, change in net revenue, change in an expense group); otherwise "not
  known from this file". Next actions are checks, never causes. Same parts on `/areas` P&L findings.
- Plain-English glossary: 27 fixed entries; terms on the report and `/areas` open on tap/click/keyboard (`<details>`,
  no JavaScript) and show on hover; a "What these words mean" list per page.
- Evidence names the owner's cells (`cell B2`), "row N of your file", "your line id X" or "not in your file: a zero
  you declared"; no `csv:row` text on report or `/areas` for any fixture. Excel shows the cell on the chosen sheet.
- Browser (headless Edge, iframe exactly 1280 / 375 px wide): report (synthetic, clean_pl, UK xlsx), `/areas`, sales
  overview. scrollWidth 1265 <= 1280 and 360 <= 375 on every page, also with a glossary term opened and every evidence
  box opened. Screenshot at 375 checked by eye.

## What does not work yet / limits
- D1 correction history, D2 public demo uploads, D3 balance sheet and cash flow: not built (approval).
- D4 grounded AI chat (2026-10-12, spec `.kiro/specs/solwise-ai-chat/`): part-built by Kiro and NOT verified (build stopped before any confirmed test run; see HANDOFF.md); intended to be tested with a fake model only
  (owner fixtures, isolation, injection, 429, limits, ledger, storage, mutations M1-M7). Not verified with real Groq
  (task 19 awaits the owner's yes; at most 3 calls) and not live until solwise.org is restarted. The Groq free plan
  still allows about one request a minute: a second question within a minute shows "busy, try again in a minute".
- D5: Groq free plan allows about one AI explanation a minute (HTTP 429 seen); Waitress (production server) and the
  privacy page are not done. solwise.org runs on Flask's server from this PC.
- The glossary term was opened by a script `click()` in headless Edge, not a physical tap or key press; keyboard use
  relies on native `<details>`/`<summary>` behaviour.
- Sales-file findings on `/areas` (retention, pricing, big customer/item) keep the old layout, not the five parts.
- Retention and pricing pages have no glossary terms; business diagnosis page still shows converted refs.
- A file whose own line ids all look like cells (A1, B2) would have them shown as cells (no stored flag says which).
- Not verified live: real Groq, real Supabase sign-in on solwise.org after this change (needs a restart).

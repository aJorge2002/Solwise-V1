# Proposal: a free taste of the paid report (not built)

2026-11-10. Owner asked for a plan only.

## The idea

After the free brief, a free account can upload **one month's profit and loss** and see **one finding**: the top
finding Solwise already produces, with the source row it came from (for example "Wages take 53 cents of every dollar you
bring in. From your file: Wages $9,800 / Income $18,400"). Everything else (more findings, charts, chat, plans) stays
behind the paywall, shown as "N more findings with a plan".

## How it fits what exists

- The P&L engine (`books`, `insights`) is deterministic: no AI is needed to read the file, check its totals or rank findings.
- The upload, check and save flow already exists (`/financials/upload` -> check -> report). The paywall currently blocks
  `financials_upload` for accounts without a plan (`billing_routes.py`).
- The free path would reuse the same reader and checks, but **not save** the report: show the one finding from the held
  upload (held in memory for 15 minutes today), then discard it. Paying later means uploading again (or a saved copy, see
  "Options").

## Effort (rough)

| Piece | Estimate |
|---|---|
| A "free taste" entitlement: one P&L upload per account, ever (a row in `billing.db`) | 0.5 day |
| A route that runs the existing reader and checks on one file and returns the top finding only | 1 day |
| A small results page: the finding, its source row, "N more findings with a plan", upgrade button | 0.5-1 day |
| Limits and abuse checks below, tests, browser check on phone and desktop | 1-1.5 days |
| **Total** | **about 3-4 days** |

Only P&L files (CSV/Excel/text PDF). Sales, balance sheet, cash-flow and aging stay paid.

## Cost per free user

- **AI:** none if the free path skips the AI "second check" and any AI explanation. The engine needs no AI. (If the second
  check is kept for accuracy, each free upload costs one Groq call; the exact cost per call is in the existing ledger,
  `ai_usage.db`, so measure it before deciding.)
- **Server:** reading one small file is a fraction of a second of CPU on the current server. OCR for scanned PDFs is the
  heavy case: leave OCR out of the free path.
- **Storage:** none if the upload is not saved.

So the marginal cost is close to zero; the real cost is support questions and abuse handling.

## Abuse risks and guards

| Risk | Guard |
|---|---|
| Many accounts to get many free reports | One taste per account; account needs a confirmed email (sign-up already requires it); a new per-address daily limit on free tastes; the finding is only the top one, so repeat use gains little. |
| Large or hostile files | Existing upload size limits and file checks; P&L kinds only; no OCR. |
| Someone else's financial file | Same terms as paid uploads ("only files you are allowed to share"); nothing is saved. |
| Load spikes | Existing per-account upload limits (20 an hour, 60 a day) plus a small daily cap on free tastes across the site. |
| Cannibalising paid plans | One finding, one month, nothing saved, no chat or plans. |

## Options to decide

1. **Save or discard** the free upload? Discarding is simpler and safer for privacy; saving makes the upgrade smoother.
2. **Keep the AI second check** on the free path (accuracy, small cost) or skip it (no cost)?
3. **Which finding** to show: the highest-ranked one, or the one closest to the brief's goal (for example "money left")?

## Not decided here

Pricing, plan limits and payment logic are unchanged by this proposal.

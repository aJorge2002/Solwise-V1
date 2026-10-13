# M8: Six-area results page (spec, 2026-10-12)

Status: draft for owner approval. No code until approved.

## Goal

After an owner uploads a profit and loss and/or a sales file, one page answers: "What can Solwise tell me about my
business in each of the six areas, and what would it take to know more?" It leads with the few most important findings,
then shows the six areas as a grid. Every number on it is one Solwise already calculates and can show the working for.

Success: an owner with only a P&L sees real findings in about 2.5 areas and a precise "upload your sales export to see
this" in the rest; an owner with both files sees something real in all six.

## Where it lives

- New page `/areas` (sidebar: "Your six areas", under Dashboard). Signed in only, owner's data only, `no-store`.
- It uses the owner's **latest P&L report** and **latest sales upload**. Two small pickers at the top let the owner
  choose a different one of each (or "none"). When the report and sales upload name different businesses, the page
  says so in one line and still shows both.
- After "Analyse" on the check page, the P&L report and the sales overview each get a button "See your six areas".
- The dashboard gets one card linking to it once anything has been uploaded.

## Layout (top to bottom)

1. **Top findings** (at most 3). Taken from what already exists, ranked: P&L patterns from `insights/patterns.py`
   (net loss, margin compression, expenses outpacing revenue, revenue decline) first, then sales facts that cross a
   threshold (one customer over 20% of sales; one item over 40%; repeat customers under 20%). Each: one sentence, the
   figure, "How calculated" (formula + the rows it came from), and the area it belongs to.
2. **The six-area grid.** One card per area, always in the owner's order: Customer Retention, Revenue, Marketing,
   Operational Efficiency, Demand Forecasting, Pricing. Each card shows a status word, what Solwise can say now (1 to 3
   figures), what it cannot, and the exact file that would answer the rest.
3. **What to upload next.** A short list, built from the grid: the single file that would unlock the most areas.

Status words: **Ready** (real figures shown), **Partly** (some figures; a named gap), **Needs a file** (nothing yet; the
card names the file). Never a score, a grade or a guess.

## What each area shows (from data Solwise already calculates)

| Area | From a P&L | From a sales file | Cannot say yet (and what would) |
|---|---|---|---|
| Customer Retention | Nothing (Needs a file) | Repeat-customer share; sales with no customer named; top customers' share | Who stopped buying and when (M9.1); needs sales with customer names covering 3+ months |
| Revenue | Net revenue per period, growth, revenue lines that rose or fell | Sales by month; top items | Why it changed (price vs volume vs mix: M9.2) |
| Marketing | Marketing/advertising spend and its share of revenue, when the P&L has such a line | Nothing direct | Return on marketing: needs dated campaigns or a channel/source column (after beta) |
| Operational Efficiency | Gross, operating and net margin; expense groups growing faster than revenue | Nothing direct | Cost per order: needs both files for the same months |
| Demand Forecasting | Nothing (Needs a file) | Sales by month (the baseline) | A forecast: needs 12+ months of sales (M9, later); the card says how many months are held |
| Pricing | Gross margin trend (margin compression flag) | Average price per item where quantity is present; discounts total | Price changes worth testing (M9.2) |

Rules:
- A figure appears only if the engine produced it with its formula and source rows; nothing new is calculated in M8
  except: marketing share of revenue (a line already classified, divided by net revenue) and average price per item
  (amount / quantity, only when both columns were read). Both carry formula and source rows like every other figure.
- Missing data is said in words, never shown as zero.
- Months held, rows read and the file names (as the owner labelled them) are shown on each card's "Based on" line.

## Not in M8

- No AI on this page (the existing optional P&L explanation stays on the report).
- No new storage and no migration. Citing the original file's rows on the P&L report (books.db v3, HANDOFF open item 1)
  stays out: the P&L figures keep citing Solwise's canonical rows, as today. (Decision for the owner: D3.)
- The deeper per-area analyses (M9.1 Retention, M9.2 Pricing) come next, each with its own spec.

## Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| D1 | A new page `/areas` built from the latest P&L and latest sales upload, with pickers | Yes |
| D2 | Top findings: at most 3, P&L patterns first, then the three sales thresholds above (20% / 40% / 20%) | Yes |
| D3 | No books.db v3 migration in M8 (original-row citations later) | Yes |
| D4 | Two new small calculations: marketing share of revenue, average price per item | Yes |

## Testing

- Pure builder `insights/areas.py` (`build_areas(report | None, sales_overview | None) -> AreasView`): one test per
  area per data combination (P&L only, sales only, both, neither), every figure has a formula and source rows, missing
  data never zero, thresholds exact at the boundary.
- Web: `/areas` signed out -> login; Bob never sees Alice's report or sales; pickers refuse ids that are not the
  owner's (404); buttons on the report and sales overview; empty state when nothing is uploaded.
- Browser pass at 1280 and 375 with synthetic files: P&L only, sales only, both.
- Mutations: drop a "missing" check (zero appears), swap a threshold, remove the owner filter on the picker.

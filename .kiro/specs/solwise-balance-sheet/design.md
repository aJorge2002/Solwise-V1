# Balance sheet import and liquidity analysis (design spec, D3 part 1)

> **Status: DRAFT for the owner's review (2026-10-12).** No product code until it is approved and an
> implementation plan is written. Approving it approves the two "stop and ask" items it names: **a new
> engine package** and **new storage (`balance.db`)**. Nothing else.
> **AI cost: none.** Every part of this spec is fixed rules and exact arithmetic; no model is called to read,
> check or calculate. Tests use synthetic files and fakes only.

## 0. Why, and what it is not

The P&L says how a period went. A balance sheet says what the business owns and owes on one day, so it can
answer the question a sponsor or lender asks first: *can this business pay its bills?* The roadmap (plan D3)
puts it first, then cash flow.

Not in this spec: cash flow statements, cash runway (needs cash flow), forecasting, PDFs, bank feeds,
currencies other than USD and GBP/EUR as the P&L importer already handles, AI explanation or chat about the
balance sheet (later, through the existing grounded-chat rules), and any change to `books`, `books_import` or
`books_store`.

## 1. Owner decisions needed (recommendation first)

| ID | Question | Recommendation | Why |
|---|---|---|---|
| B1 | Where does the engine live? | New package `gambit.balance`, same pure-core rules as `books` (exact integers, no floats, no I/O). `books` untouched. | A balance sheet is a point in time, not a period; forcing it into the P&L engine would risk the 3,665 passing tests. |
| B2 | Where is it stored? | New owner-scoped `balance.db`, same pattern as `sales.db` (strict types, owner_id on every row, written once, cascade delete). | No migration of `books.db`; deletable and backed up on its own. |
| B3 | Which uploads? | CSV and Excel, one statement file at a time, as for P&L. Audited PDFs not in V1. | Reuses the grid reader, xlsx reader and refusals already built. |
| B4 | Link to the P&L? | Link by business (same `business_ref` rule) and show side by side **only when dates align exactly**. No figure is derived from both in V1. | Cross-statement ratios (receivable days, return on equity) need matched periods and an accounting basis; they come in part 2 once real files show how owners really export. |
| B5 | Record the owner's answers? | Yes: save the correction history (answers, lines settled, exclusions) with each report. Never the raw file. | Matches plan D1 recommendation. |

## 2. What the owner sees

1. The upload box accepts a balance sheet. The check page says "This looks like a balance sheet as at
   31 December 2025" and the owner can change the kind (P&L / sales / balance sheet). No default if unclear.
2. **Check your data**, same page and style as M5.2: preview, how each column was read, questions one at a
   time, plain problems, technical details folded. Held in memory 15 minutes, owner only.
3. **Report** "Your balance sheet is ready": headline position, the checks that passed, ranked findings
   (finding / evidence / business impact / next action / uncertainty), glossary terms, and "what to upload
   next" (a P&L for the same year; the previous year's balance sheet for a trend).
4. Delete the report; its stored rows and correction history go with it.

## 3. The file contract (what the importer must read)

A balance sheet is a list of lines under an **as-at date** (a column heading such as "31 Dec 2025", "Dec-25",
"As at 2025-12-31"), usually with one to three date columns for comparison.

**Layouts to read (synthetic fixtures for each):**
1. *Long:* one row per line: `as_at_date, account, section, amount`.
2. *Wide:* one label column, one column per date (the common accounting export).
3. *Indented tree:* section headings ("Assets", "Current assets", "Liabilities and equity") with indented
   detail lines and "Total ..." rows (QuickBooks and Xero style; their exact layouts are used only after the
   owner supplies samples, otherwise the generic tree reader).

**Canonical sections** (exact aliases only, no fuzzy guessing; ambiguity is asked):
`current_asset` (with optional `cash`, `receivables`, `inventory`, `prepaid`), `non_current_asset`,
`current_liability` (with optional `payables`, `short_term_debt`), `non_current_liability`
(with `long_term_debt`), `equity` (with `retained_earnings`).

**Sign rules:** amounts are positive magnitudes within their section, except stated contra lines
(accumulated depreciation, owner drawings, treasury stock) which reduce their section. A negative amount
elsewhere is asked about, never netted silently. A blank is missing, never zero; `0.00` is a stated zero.

**Questions the importer asks instead of guessing:** as-at date versus a period, units, currency symbol,
a label that fits two sections ("Loans from director": current or long term?), whether a negative is a
contra line, which column is the current date, a fiscal-year label with no end date.

## 4. Checks (all exact, no tolerance, same spirit as `books.reconcile`)

| Check | Result if it fails |
|---|---|
| Total assets = total liabilities + total equity | Blocks that date: "This balance sheet does not balance by $X" with the two totals shown. Never plugged. |
| Each stated subtotal/total = the sum of its detail lines | Blocks that section, names the lines. |
| A date appears once per statement; the dates are real; no future as-at date | Blocks or asks. |
| Comparable dates | A trend is shown only for dates with the same units, currency and basis; the gap between dates is stated, never annualised. |
| Duplicate lines | Exact duplicates settled from the totals, as the P&L importer does; else asked. |

Blocked section = the figures that depend on it say "missing" and name the reason, as in `books`.

## 5. Metrics (fixed formulas, each with its inputs, formula text and source cells)

Per as-at date:
- `total_assets`, `total_liabilities`, `equity` (stated or derived only when both inputs are stated),
  `current_assets`, `current_liabilities`.
- `working_capital` = current assets - current liabilities.
- `current_ratio` = current assets / current liabilities (needs a positive denominator, else `invalid` with a reason).
- `quick_ratio` = (current assets - inventory) / current liabilities, **only if inventory is identified**; otherwise "not known from this file", never assumed.
- `cash_position` = stated cash lines only.
- `debt_to_equity` = (short + long term debt) / equity, **only if debt lines are identified** and equity is positive.
- `equity_ratio` = equity / total assets.

Between two comparable dates: absolute and percentage change of each metric above.
Ratios keep the exact fraction plus a 6-place half-even rounded value, as the P&L report does. A missing input
makes the metric `missing` and names the root requirement; nothing is estimated. "Verified" means parsed,
checked and calculated from the file supplied; not audited and not proof the records are complete.

## 6. Findings (rule-based, offline)

Each finding uses the five-part structure already on the report (finding, evidence cells, business impact,
next action, uncertainty). Candidate rules for V1:
1. Current liabilities exceed current assets (working capital negative).
2. Current ratio fell between dates, or is below 1.0.
3. Cash fell while payables rose (both shown, no cause claimed).
4. *(Left out of V1: receivables growing faster than revenue; it needs P&L revenue, so it is part 2.)*
5. Equity negative or fell.
6. Debt rose as a share of assets.
7. Missing or unclassified lines that stop a ratio (what to upload or answer next).

Wording rules as everywhere: "possible reason, not proven"; next actions are checks, not predictions; no
benchmark claims ("healthy ratio") without a cited source, so V1 states the arithmetic and the 1.0 meaning of
the current ratio only.

## 7. Storage (`balance.db`, needs approval B2)

Tables: `bs_workspaces` (or reuse the owner's business link by `business_ref`), `bs_snapshots`
(content hash, schema/parser version, currency, unit scale, source kind, validation state),
`bs_dates`, `bs_lines` (section, canonical key, amount in minor units, source cell, line role),
`bs_metrics` (exact fraction), `bs_findings`, `bs_corrections` (owner answers). All strict, owner-scoped with
composite foreign keys, written once (update triggers), delete by cascade. Original bytes are never stored.
Privacy page gets one line. Isolation tests are copied from the sales and books suites (Bob gets 404).

## 8. Where it plugs in

- `books_import.grid` / xlsx reader / `values` / `labels` reused read-only; new layout readers live in
  `balance_import`.
- Routes under `/financials` (private, CSRF, no-store, same endpoint registration as upload/check):
  the check page extended with a balance-sheet kind; `/financials/balance/<id>` report.
- Six-area page: balance sheet feeds **Operational efficiency** and a new "Cash and bills" line; coverage
  grid text updated ("a balance sheet adds liquidity").
- Glossary additions (fixed text, no AI): current ratio, working capital, equity, liabilities, quick ratio.

## 9. Build order (each step ends with tests and a stop)

1. Pure engine `gambit.balance` + checks + metrics + findings (tests first, synthetic fixtures, mutations).
2. Importer `balance_import` (three layouts, the question set, Excel through the existing reader).
3. `balance.db` store and isolation tests.
4. Routes, check-page kind, report page, glossary, privacy line.
5. Browser pass at 1280 and 375 with fake sign-in; full suites; notes; stop.

Estimated size: about 250 to 400 new tests, comparable to the sales import. Real money spent: **$0** (no AI,
no new provider, no dependency).

## 10. Mutation checks to include (each must be caught)

Allow an unbalanced sheet through; treat a blank as zero; netting a negative silently; skipping the subtotal
check; computing quick ratio with an unknown inventory; dropping the `owner_id` filter; mixing dates with
different units in a trend.

## 11. Not verified / needs the owner

- The three fixtures below are **simulated** layouts (their own footers say so), not genuine vendor exports.
  Real exports may differ; a genuine Xero, QuickBooks or Sage file is still wanted before any claim of "reads
  Xero/QuickBooks/Sage" is made on the site. Until then the product says "reads common balance-sheet layouts".
- Whether lenders or sponsors expect other ratios (the list in section 5 is deliberately short).
- Accounting basis (cash/accrual) is read when stated (Xero-style and QuickBooks-style say "accrual"); when not
  stated (the Sage-style file) V1 records "not recorded" and never infers it.

## 12. Acceptance fixtures (supplied by the owner 2026-10-12; copied to `tests/fixtures/balance_sheet/`)

Files `01_Xero_style_easy.csv`, `02_QuickBooks_style_medium.csv`, `03_Sage_Excel_style_hard.csv` and the
owner's `KEY.txt`. All names and amounts are fictional. They are **regression fixtures only**: nothing is
uploaded to train anything and no AI is involved. I recomputed every figure in the key from the files; all match.

**The three expected outcomes (these become the first tests, written before any code):**

| File | What the importer must do | Expected figures |
|---|---|---|
| 01 Xero-style (comma CSV, USD whole dollars, 30 Sep 2026) | Skip report-title rows and blanks; read the header row; treat section rows and "Total" rows as structure, never as amounts; contra line stays negative; reconcile every stated subtotal | Current assets 110,000; non-current 60,000; assets 170,000; current liabilities 35,000; non-current 45,000; liabilities 80,000; equity 90,000; difference 0; working capital 75,000; current ratio 3.142857. "Current Year Earnings" is an equity line, not income |
| 02 QuickBooks-style (BOM, quoted amounts, `$`, parentheses, indentation, two dates, repeated header) | Read both dates as separate statements, never summed; read the stated basis ("Accrual") and currency/units from the header; ignore the "Report generated" date; "—" = not applicable (blank, not zero), `0.00` = stated zero; nested subtotal "Total Bank Accounts" is not added again | Sep: current assets 173,000; non-current 85,000; assets 258,000; CL 80,000; NCL 70,000; liabilities 150,000; equity 108,000; difference 0; working capital 93,000; current ratio 2.1625. Dec: current assets 130,000; non-current 75,000; assets 205,000; CL 55,000; NCL 65,000; liabilities 120,000; equity 85,000; difference 0 |
| 03 Sage/Excel-style (semicolon, BOM, EUR thousands, decimal comma, dot thousands, two dates, page breaks) | Read the stated locale, delimiter and "EUR 000" scale from the header (never guess); drop page artifacts and repeated headers; collapse the single repeated account 2500 (same code, description and amounts after a page break) and keep both source rows; ignore the memo block entirely (USD memo is already inside account 1000, TBD is not an amount); keep Restricted cash out of the liquidity figure; Sep "Other current assets" is **unknown** | Sep: non-current 1,044,000 EUR; liabilities (CL 239,000; NCL 576,000) 815,000; equity 667,000; known current-asset detail 438,000 and known asset detail 1,482,000 are **incomplete**, so Sep total assets, working capital, current ratio, equity ratio and "assets = liabilities + equity" are all **unavailable** and a targeted question asks for the Sep other-current-assets schedule. Dec is complete: current assets 379,000; non-current 1,030,000; assets 1,409,000; liabilities 867,000; equity 542,000; difference 0 |

**New rules this teaches (added to sections 3 to 5):**
1. **Unknown is not zero, even when the equation would force a value.** Sep: known assets 1,482 equal
   liabilities plus equity 1,482 only if the blank were exactly 0, and Solwise must not solve for it. The
   balance check for a date with an unknown line is "cannot be confirmed", not "balanced".
2. **Printed totals are checked, not trusted.** A stated total that matches the detail only because a line is
   unknown is flagged "stale or unverified" (the memo says so; a file without that memo gets the same flag
   from the unknown line).
3. **Structure rows never carry amounts into sums.** Section rows, subtotals and totals are used only to check
   the detail. Nested subtotals (Total Bank Accounts) never double-count.
4. **Repeated carry-forward rows:** identical code, description and amounts directly after a page break are
   collapsed only when the stated totals confirm it (239 = sum of the six lines once), with both source rows
   kept and the choice shown on the check page. Identical amounts on different accounts are never merged.
5. **Memo and "TBD" rows** are excluded and listed as excluded, never added. A foreign-currency memo
   (USD 25,000 in actual dollars beside EUR thousands) is shown as a memo, never converted or added.
6. **Restricted cash** is a separate line; `cash_position` and any liquidity figure say whether it is included
   (V1: excluded, with the amount shown beside it).
7. **Contra lines** (allowance for bad debts, obsolescence reserve, accumulated depreciation or amortisation,
   dividends or distributions) are read as negatives and reduce their section; section subtotals must still
   reconcile exactly.
8. **Section by label when the file has no heading:** QuickBooks-style "Long-term term loan" sits under no
   "non-current" heading. A label that says "long term" is classified non-current and disclosed; the stated
   Total Liabilities then confirms it. Anything less clear is asked.
9. **Locale and units are read only when stated in the file** ("decimal comma", "EUR 000", "whole dollars").
   If absent, ask (same as the P&L importer). 30/09/2026 is unambiguous (day 30); a date like 03/04/2026 is asked.
10. **Scope limit text:** the report says what a balance sheet cannot show (profitability, cash flow, pricing)
    and never infers them.

Test data stays synthetic, and no real customer file is ever added. Tests parse each file through the real
check page and the pure engine, and assert the figures above exactly (decimal arithmetic, never floats).

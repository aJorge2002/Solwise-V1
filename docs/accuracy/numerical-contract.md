# Numerical contract (accuracy milestone, 2026-10-13)

What each figure Solwise shows means, and when Solwise must ask, refuse or say what it cannot know. Written from the current
source on branch `feat/sol-everywhere-dashboard` (base `99709cb` plus this milestone's uncommitted changes). The benchmark
(`tests/test_accuracy_benchmark.py`, results in `results.md`) checks these rules against hand-worked keys.

## Rules for every document

- **Money** is exact decimal to the cent; no float anywhere in a calculation (`test_insights_no_float_money.py`).
- **Ratios** are stored to 6 decimal places with their exact fraction, and shown as a percentage with 2 decimals rounded
  half-even **once, from the exact fraction** (2026-12-22; rounding the 6-place value again was off by 0.01 about once in 300).
- **Missing is not zero.** A blank amount is unknown. Anything that needs it is "not available", never filled in.
  An explicit `0.00` is a stated zero.
- **One currency per file, never converted.** It is either stated in the file (a £ or € sign, a code, or, new in this
  milestone, a sales Currency column where every row agrees) or chosen by the owner on the check page.
- **Units** (exact, thousands, millions) are always the owner's choice. A file that states other units is blocked until
  the two agree.
- **Verified means calculated from the supplied file.** It is not an audit, and nothing proves the file is complete or
  true.

## Profit and loss (CSV, TSV, XLSX; text PDF read by AI, then verified by code)

| Figure | Formula | Needs |
|---|---|---|
| Net revenue | total revenue − revenue adjustments (refunds, returns) | both stated |
| Gross profit / margin | net revenue − cost of goods sold; ÷ net revenue | margin only when net revenue > 0 |
| Operating profit / margin | gross profit − operating expenses; ÷ net revenue | as above |
| Total expenses (before tax) | cost of goods sold + operating expenses + other expenses | all stated |
| Net profit / margin | net revenue + other income − total expenses − tax; ÷ net revenue | other income, other expenses and tax stated (even as 0) |
| Expense group total / share | sum of the group's lines; ÷ total expenses | |
| Net revenue change (money, %) | later − earlier; ÷ earlier | only between comparable periods (same length and kind, same basis, no overlap) |

- **Asks:** units, currency, unclear categories, whether column periods are calendar periods, what a dash means.
- **Blocks:** a stated subtotal that disagrees with its lines; amounts in two currencies; units the file contradicts.
- **Known limits:** a repeated line with no total to check it against is added up, because a ledger may genuinely hold
  two equal payments (benchmark PL-P3). A line put in the wrong category but with the right total cannot be detected by
  any arithmetic.
- **PDF:** the AI only proposes rows. A row is kept only when its label and amount are whole words on the cited line.
  New in this milestone: on a line with more than one figure, the amount must also sit under its own column heading. If
  the column order can't be established, the figure is dropped and its value stays unknown.

## Sales export (detail or summary)

| Figure | Formula |
|---|---|
| Net sales | sum of row amounts (refunds are negative) |
| Discounts, refunds | sum of the discount column; sum of refund rows (stored as signed amounts) |
| Net sales by month | sum of row amounts in each calendar month |
| Repeat customers | named customers who bought on two or more different days (a refund is not a purchase) |
| Average price (pricing) | (amount + discount) ÷ quantity, per item per month; only when every sale of the item has a quantity |
| Volume / mix / price split | first vs last full month; adds up exactly to the change. **Assumes quantities of different items are comparable; open question S006, not certified.** |

- **Asks:** file kind; date order when a date reads two ways; two-digit years; unmarked negative amounts; placeholder
  names; column matching when the headings are not recognised. New: refund rows written as positive amounts (take them
  off, or leave them out).
- **Refuses:** European decimal commas. New: a Currency column holding more than one currency.
- **Wording (new):** "price stayed within 5%" now requires both every monthly move and the first-to-last change to be
  under 5%. The "1% more" note states that item costs and sales-linked charges (card fees, commission) are assumed
  unchanged.
- A row identical in every cell to an earlier row is asked about ("count it once" or "count each"), never added twice silently (benchmark S-P1; was a known limit until 2026-10-15). Several lines of one order are not copies.

- **Rules added 2026-12-22** (found by the oracle, `scripts/accuracy_oracle.py`):
  - Names that differ only in case or spacing are one customer or one item on every page, in the spelling used most.
  - A printed total ("Total", "Grand total", "Subtotal" and the like) is never a sale. A longer name such as "Total Wine" is one,
    unless the report groups its rows, or the row has no date and equals the sum of the rows above it.
  - Two months are compared only when both are complete and next to each other. The first month is incomplete when the file starts
    later in it than its longest quiet spell between sales.
  - A price change is judged on the unrounded price. Quantity before and after counts a whole month without the item as 0.
  - Discounts all under 1 are money when quantity x price proves it. When nothing can, they are left out **and the owner is told**.

## Balance sheet

- Totals are worked out from the lines. A printed total is checked against its lines and never used in their place.
- The balance check requires assets = liabilities + equity to the cent. Otherwise the date is "blocked".
- **New:** a blocked date keeps its totals marked "as read" but shows no ratio, no working capital and no verdict. The
  headline says no conclusion is drawn. Changes to or from a blocked date are not worked out.
- Current ratio = current assets ÷ current liabilities. Quick ratio only when inventory is identified.
- **Known limits:** in a single-date file, a row with a label and a blank amount reads as a heading. The printed totals
  then disagree and block the date, so the problem is visible (benchmark B-A1). Offsetting misclassifications that still
  balance cannot be detected (B-H1).

## Cash flow statement

- For each month, opening cash + movements = closing cash. Each month's opening must equal the previous month's closing.
- A month that doesn't add up, or a broken chain, is reported as a finding, not as a read error.
- A line is its section and its name: "Other" under operating and under investing are two lines (2026-12-22).
- An exact repeated row is counted **once** here (unlike a profit and loss). A row in another currency, or with an
  impossible month, is left out and listed.

## Sales pipeline (CRM export)

- Counts and known amounts by stage group. A blank or "tbc" amount is unknown, not zero.
- Weighted open pipeline = Σ amount × probability, over open deals where both are known. The deals left out are counted.
- Win rate = won ÷ (won + lost).

## Targets and commission

- Year-to-date target = annual target × (quarters ÷ 4). Later quarter columns that no rep has a figure for have not happened yet and
  are not counted (2026-12-22). Attainment = actual ÷ YTD target.
- A blank quarter is unknown. Actual YTD uses only the stated quarters, and the row is flagged.
- Commission is recalculated as rate × actual and compared with the stated commission (and adjustment). Differences are
  flagged, never corrected.

## Receivables, payables and stock (2026-12-22)

- "Over 90 days" is unknown when money sits in a bucket that spans day 90 (61-120, "over 60").
- Stock unit costs keep every digit the file states. A stated value is flagged only when it differs by more than rounding to the cent.

## Report chat (AI)

- Solwise, not the model, selects the figures, and builds "Figures used".
- Each sentence must cite sent figures, and every number in it must equal a cited figure (`interpret._grounded`).
- **New binding rules (`chat.bound`):** a sentence is removed when a cited number sits beside a different metric or
  expense group, when it names a period none of its citations has, when it describes a change in the opposite
  direction, or when it states a negative figure without saying it is negative or a loss. These are conservative word
  rules, not language understanding: a sentence that names no metric, period or direction gets only the number check.
- Sol's answer checker (`insights/sol_check.py`) still checks number membership only (see launch table).

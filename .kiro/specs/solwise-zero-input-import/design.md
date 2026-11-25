# Zero-input import ("Drop, read, scroll"): design

Status: draft for owner review, 2026-10-15. Owner decision the same day: **auto-save when the file's own arithmetic
checks out, show assumptions on the report, run the AI column suggestion automatically.**

## 1. Goal

An owner drops a file and scrolls their report. No column matching, no units box, no check page for a file that reads
cleanly. A question appears only when a wrong guess would change a material figure and the file cannot settle it, and
even then it never blocks the save.

Success, measured on the owner's 8 test files (Downloads, 2026-10-15) plus `tests/accuracy_cases.py`:
- Every one of the 8 files reaches a saved report with **zero required inputs**.
- The accuracy benchmark stays at 31/31 keyed figures (no figure may change to get there).
- A file that cannot be read safely is still refused or asked about. Zero inputs never means a silent wrong number.

## 2. What happens today (baseline, measured through the real routes)

| File | Inputs needed today | Cause |
|---|---|---|
| fictitious_sales_export.csv | 0 | known headings |
| Solwise_03_Cash_Flow_With_Errors.csv | 0 | |
| Solwise_Live_Test_PnL.csv | 0 required, 2 optional questions | |
| Solwise_Sales_Transactions_2026.csv | 1 (overlap with an earlier upload) | overlap is always a blocking question |
| Solwise_02_Messy_Balance_Sheet.csv | 1 (units) | `$18,000.00` and "amounts in USD" are not taken as whole units |
| Solwise_Live_Test_Sales.csv | 3 blocking steps + column table | `_plain_heading` strips currency marks before turning `_` into spaces, so `net_sales_usd` -> "net sales usd" (no match) |
| Solwise_Sales_Test_Report_2026.xlsx | 3 blocking steps + column table | first visible sheet ("Dashboard") is read; the data is on "Sales Data" (sheet 6 of 7) |
| same workbook, "Monthly Trends" sheet | header row + ~10 dropdowns | "Month" is not a known heading; AI suggestions always wait for confirmation |

Root rules that create the friction (`02 Decisions.md`): AI column matching only on the owner's click (2026-10-11);
the owner confirms every column (2026-10-12); headings match an exact list only.

## 3. Decisions this spec changes (to record in `02 Decisions.md` when built)

1. **The file's arithmetic replaces the owner's confirmation.** A matching that passes the proof checks (section 5) is
   used and saved with no click. Replaces "the owner confirms every column".
2. **The AI column suggestion runs on its own** when the deterministic steps cannot decide. It still sends only headings,
   column shape and sample numbers and dates (no text cells, unchanged), still costs no credit (`credits=0` today), and
   still goes through the AI ledger budget. Its suggestion is treated exactly like any other candidate: it must pass the
   proof checks to be used. Replaces "AI only on the owner's click".
3. **Defaults instead of blocking questions** for units, currency, date order, calendar periods and overlapping uploads.
   Each default is recorded as an *assumption* and shown on the report, where changing it recalculates.
4. **"Nothing is saved until you check it" is retired** for files that pass. The privacy page, the upload page hint and
   `_upload_help.html` must say instead: "Solwise saves your report when the numbers check out. You can change how it was
   read, or delete it, from the report."

Unchanged: no text cell is ever sent to AI; contact details are dropped at upload; the deterministic checks run on the
full file; refusals for files that are not sales/P&L/balance/cash flow stay as they are.

## 4. Pipeline

```
drop file(s)
  -> 1. tidy        (headings, title rows, encodings)
  -> 2. pick sheets (score every sheet; read each data sheet)
  -> 3. recognise   (known layout -> plain headings -> content shape)
  -> 4. AI suggest  (only if 3 left a material role open; automatic)
  -> 5. prove       (arithmetic checks pick or reject each candidate matching)
  -> 6. assume      (fill units, currency, date order, periods, overlap with recorded defaults)
  -> 7. decide      READY -> save -> report      |  material doubt -> save + one question card on the report
                                                   |  cannot read safely -> today's refusal / check page
```

Steps 1 to 3 and 5 to 6 are pure functions over the grid (no Flask, no AI), testable alone. Step 4 is the only one that
reaches the network.

### 4.1 Tidy (`sales_import/layouts.py`, `books_import/labels.py`)
- `_plain_heading`: turn `_` and `-` into spaces **before** removing currency marks, so `net_sales_usd`,
  `unit_price_usd` and `Net Sales ($)` all normalise the same way. Unit test on these three plus `Created (UTC)` (must
  stay as is).
- Header row: today's `guess_header_row` stays; the header-row number input is removed from the default view.

### 4.2 Pick sheets (`web/financials.py: read_spreadsheet`)
- Read every visible sheet and score it: rows of data under a recognised heading row, a date column, money columns.
  Sheets called "Read Me", "Notes", "Dashboard" and charts-only sheets score low by shape, not by name.
- The best-scoring sheet is read. Other sheets that score as data of a **different kind** (a P&L sheet beside a
  sales sheet) become extra uploads in the same batch (the existing `financial_batch` route).
- A sheet that is only a summary of another sheet in the same workbook (Monthly Trends from Sales Data) is not read
  twice: when a detail sheet and a summary sheet cover the same months, the detail sheet wins and the summary sheet is
  used as a cross-check (its monthly totals must match the detail sums; a mismatch is reported, not hidden).
- The sheet picker stays on the report's "How we read your file" strip.

### 4.3 Recognise
- Known layouts and `PLAIN_HEADINGS` stay first (exact, no fuzzy matching).
- Add to `PLAIN_HEADINGS`: `month`, `period`, `week` -> period (summary file); `orders`, `order count`, `# orders` ->
  recognised but not used (listed as "not used", never read as money or quantity; a new field is not added now).
- **Content shape** fallback for columns still unnamed: a column whose every filled cell is a date is a date candidate;
  money-looking columns are amount candidates. Shape only produces *candidates*; only the proof step (5) can promote
  one to a used column.

### 4.4 AI suggest (`sales_import/ai_suggest.py`, automatic)
- Runs when, after 4.3, any of date, amount (or gross + discount/refund), or kind (detail/summary) is still open.
- Same request body as today (`request_body`), same budget and ledger rows. If AI is unavailable, over budget or
  malformed, the pipeline carries on without it (it is never required).
- Runs inside the upload request with the existing timeout. Upload shows the existing busy spinner.

### 4.5 Prove (new `sales_import/proof.py`, pure)
Each candidate matching is scored by checks the file itself can pass or fail, over every filled row:
- `gross - discount - refund = net` (to the cent, allowing the existing half-cent-per-unit rounding).
- `quantity x unit price = line total` or `= gross`.
- Detail sheet sums = summary sheet totals (when 4.2 found both).
- P&L: stated subtotals (gross profit, operating profit) = the sum of their lines. Balance sheet: assets = liabilities +
  equity. Cash flow: opening + movements = closing. These checks exist already in the engines; the proof step reads
  their outcomes instead of re-implementing them.

Rules:
- A candidate is **proved** when at least one applicable check passes on at least 3 rows (or every period for
  statements) and none fails on more than the rows the importer already reports as problems.
- One proved candidate -> used. Several proved and they give the **same** net sales -> the one with plainer headings is
  used. Several proved that **disagree** -> material doubt (section 6).
- No check applicable (a file with only a date and one money column) -> the single candidate is used and the
  assumption "Amount column: <heading>" is shown. Two such candidates -> material doubt.

### 4.6 Assume (defaults, each recorded)
| Setting | Default | Evidence that overrides the default |
|---|---|---|
| Units | whole units | a stated "thousands/millions" word or `(000)` (existing `_THOUSANDS`); cents (`.00`) and currency signs confirm whole units |
| Currency | the file's sign/code, else USD (unchanged) | |
| Date order (dd/mm vs mm/dd) | the order that makes every date valid; if both do, the order that gives consecutive months; else mm/dd **and** material doubt | |
| Calendar vs fiscal periods | calendar | a stated fiscal year end |
| Kind (detail vs summary) | detail if order/line ids or many rows per date; summary if one row per period | |
| Overlap with an earlier upload | the new upload is saved; for the overlapping dates the **newest upload wins** in every analysis | owner's choice on the card |
| Optional "is anything missing?" P&L questions | not asked; the existing gaps note on the report stays | |

## 5. Data model

- New `assumptions` list saved with each upload/report: `[{id, label, value, evidence, choices}]`, for example
  `{id:"units", label:"Amounts are in", value:"1", evidence:"$ signs and cents", choices:["1","1000","1000000"]}`.
- Sales: stored inside the existing `matching_json` (no schema change). P&L (`books.db`), balance and documents:
  stored in the report snapshot JSON they already keep. If a store has no JSON field to hold it, the plan says so and
  asks the owner before any schema change (an existing rule).
- The original file bytes are needed to re-read after a change. Today held files live 15 minutes in memory. Option chosen
  for this spec: **keep the parsed grid (not the raw file) with the saved upload**, so a change on the report re-runs
  steps 5 to 7 without the file. This is new stored data, deleted with the report. **Owner approval is needed for this
  storage before building it** (see section 9).

## 6. Material doubt: the one question card

Shown at the top of the report, never on a separate page, never as a dropdown table. Material means it changes a
headline figure (net sales, revenue, profit, cash, totals):
- two proved matchings that disagree on net sales;
- date order that cannot be told and changes which month a sale falls in;
- an overlap with an earlier upload (the card offers Replace / Keep both; until answered, newest wins).

Format: one sentence, the two figures each option gives, two buttons. Example: "Net sales is either $81,557.95 (Net Sales
column) or $79,102.40 (Gross minus Discounts). [Use $81,557.95] [Use $79,102.40]". The report is already saved with the
first option and marked "1 thing to confirm" until answered. Nothing else is ever asked.

## 7. Screens

- **Upload (Home / My files):** drop box only. The unit selector and file-kind wording are removed.
- **Check page:** only shown when a file cannot be read safely (today's refusals and "hard to read" after AI and proof
  both failed). For those, the column table opens as today.
- **Report, new "How we read your file" strip** at the top, folded to one line: "Read as a sales file · Sales Data sheet ·
  12 columns used · 3 assumptions [See and change]". Unfolded: the assumptions (each with its choices), the columns used
  and not used, the sheet picker, and "Change how the columns are read" (today's table, for the rare case). Any change
  recalculates and saves in place; the report shows "Updated".
- The **two-layer AI second check** stays as it is (an optional button on the report). Running it automatically would
  spend a credit and send a masked view on every upload, so it is out of scope (section 9).

## 8. Error handling

- AI failure, timeout or budget reached: carry on without AI; if the proof step then has no candidate, today's check
  page opens with the column table (same as today's "hard to read").
- A proof check that fails on some rows: those rows are reported in "Problems and checks" on the report (as today), never
  silently dropped, and never enough on their own to switch matchings.
- Workbook with no sheet that scores as data: today's refusal message, naming the sheets it looked at.
- Re-read after a change fails (a stored grid missing or too old): the report says so and offers "Upload the file again".

## 9. Open items for the owner (block their parts of the build only)

1. **Stored grid for re-reading on the report (section 5).** New storage of the file's cells with each report, deleted
   with it. Needed for step 4 of the build. Without it, changing an assumption means uploading again.
2. **Privacy text** changes in section 3, item 4: confirm the wording.
3. **Second AI check on every upload:** stays a button (recommended), or runs automatically using 1 credit per file.

## 10. Build order (each step ships and is useful alone)

1. **Quick fixes, no rule change:** heading tidy order, best-sheet choice, units from `$`/cents, `Month`/`Orders`
   headings. Expected: Live_Test_Sales and the workbook read with no inputs; balance sheet asks nothing.
2. **Proof step + automatic AI:** `proof.py`, content-shape candidates, AI called on its own.
3. **Assumptions and auto-save:** `assumptions` list, defaults table, save without the check page when READY.
4. **Report strip:** "How we read your file", change-and-recalculate in place (needs item 9.1).
5. **Several files/sheets at once**, each straight to its report; the material-doubt card on the report.

## 11. Testing

- Unit: `_plain_heading` cases; sheet scoring on a 7-sheet workbook fixture; every proof rule (pass, fail, two
  candidates agreeing, two disagreeing); every default in 4.6 with and without overriding evidence.
- Route tests (existing `FinEnv` pattern): each of the 8 owner files (synthetic copies in `tests/fixtures/`, as with the
  Harbor files) uploads and lands on a saved report with **no POST other than the upload**; the expected assumptions
  are shown; changing one recalculates.
- Accuracy benchmark `scripts/accuracy_benchmark.py`: still 31/31, run before and after each build step.
- Mutation checks on `proof.py` (flip a sign, drop a tolerance, accept a single-row proof): each must be caught.
- Negative cases that must still stop: two amount columns that disagree (card, not a silent pick); a pipeline/bills file
  (refused as today); a P&L that does not add up (problem shown, not hidden).
- Browser at 375 and 1280: drop -> report with no other tap; the strip folds to one line on a phone.

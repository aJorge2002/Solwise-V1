# Document ingestion hardening (2026-10-19)

End-to-end hardening of upload -> extract -> classify -> normalize -> validate -> calculate -> explain, with PDFs read offline.
Nothing here is deployed, pushed or committed. Sections 1-2 describe the state BEFORE this work (from reading the code and probing it).

## 1. Capability matrix

### Before (probed at the start of the session)

| Document type | CSV/TSV | XLSX | PDF (text) | PDF (scanned) |
|---|---|---|---|---|
| Profit and loss | Real | Best sheet only | AI only (key + consent tick) | Refused |
| Sales export | Real | Best sheet only | Not read | Refused |
| Balance sheet | Real; exact equality only | Scored as "pl" in a workbook; month columns refused | AI only | Refused |
| Cash flow | Monthly only; **subtotals double-counted**; yearly/indirect statements **sent to the P&L reader** | Scored as "pl" | Not read | Refused |
| Stock (inventory snapshot) | Real | Real | Not read | Refused |
| Pipeline / targets | Real | Best sheet only | Not read | Refused |
| Receivables / payables aging | **Misread: an A/R Aging Detail auto-saved as sales** | same | Not read | Refused |

### After (this work; the new or changed cells are covered by the tests named in section 4, except where a cell says otherwise)

| Document type | CSV/TSV | XLSX | PDF (text) | PDF (scanned) |
|---|---|---|---|---|
| Profit and loss | Read (unchanged); stacked statements split | Read; every statement sheet of a workbook offered | **Read offline**; same questions as the same CSV | Not read without OCR (honest refusal); OCR path implemented, tested only with a mocked engine |
| Sales export | Read (unchanged) | Read (unchanged) | **Read offline**; always shown on the check page (no printed totals to prove it) | as above |
| Balance sheet | Read; declared rounding tolerance; month columns; unsplit sides | Read as its own report in mixed workbooks | **Read offline**, saved with no question when it balances | as above |
| Cash flow | **Read**: sections, subtotals checked not added, net change, FX, years/quarters/FY, budget/YTD columns ignored | Read as its own report | **Read offline** | as above |
| Stock (snapshot) | Read (unchanged) | Read | **Read offline** (classification + reader tested) | as above |
| Pipeline / targets | Read (unchanged) | Read (unchanged); scored by their own readers in mixed workbooks (not separately tested) | Not advertised (would be classified, untested) | — |
| Receivables / payables aging | **New type**: summary and detail, read and checked | Read | **Read offline** | as above |
| Expense lists, bank statements, inventory movements | Refused as a transaction list (unchanged) | same | not read | — |

## 2. Root causes found, and the fix for each

| # | Root cause (evidence) | Fix |
|---|---|---|
| 1 | Classification lived in two places with different orders and kinds (`financials.intake`, `sheet_pick.score_sheet`); anything unrecognised fell to the lenient P&L reader, which asked category questions about cash lines. | One content-based classifier, `gambit/classify.py`, used by intake, sheet switching, sheet scoring and PDF sections. File name = tie-break only (`filename_hint`), and only when that reader reads the table cleanly. |
| 2 | A QuickBooks "A/R Aging Detail" passed the sales heading test ("Open Balance", "Amount") and auto-saved as sales. | `crm_import/aging.py` detects aging reports (buckets; or party + balance + due date/invoice; or title) before sales. |
| 3 | Cash flow lines were classed by keywords only: "Net cash provided by operating activities" was added on top of its own lines (probe: every month 500 apart); yearly headings were not periods. | Positional structure (`cashflow._place`): headings place lines, subtotals close the lines above them and are checked, never added; nested IFRS subtotals; net change and FX; `period_of` reads months, quarters, years, FY, "year ended"; budget/YTD/total columns noted and skipped. The repository's HarborPine workbook cash flow (indirect, monthly, uppercase subtotals) reconciles in all 12 months; one month is hand-checked in section 5. |
| 4 | Workbook sheet scoring knew only stock/sales/P&L, so balance sheets and cash flows were scored "pl" and never offered beside the P&L. | `score_sheet` scores every kind by its own reader; the first sheet stays a sales/P&L/stock sheet when there is one (unchanged behaviour), the others are saved as their own reports. |
| 5 | Balance reader: `_name_section` compared `"current_asset".startswith("asset")`, which is never true, so every asset line under an "ASSETS" heading became a question. | Side comparison fixed; "receivable" added to the current-asset names; a side the file never splits into current/non-current is counted whole and working capital / current / quick ratios are withheld instead of asking row by row. Month headings ("2025-10", "2025-09 OPEN") read as month-end balances, said on the report. |
| 6 | Balance checks were exact: a statement printed in thousands that is 1 unit out from rounding was blocked. | Declared tolerance of one printed unit, only for figures printed in whole thousands/millions or a file that says its figures are rounded; whole-dollar and cents sheets stay exact (the accuracy benchmark's 1-dollar case still blocks). Used tolerance is said on the report; nothing is changed. |
| 7 | XLSX formulas with no saved result became blanks silently; stale cached results were never noticed. | `xlsx.formula_audit`: uncached formula cells listed on the report ("read as unknown, not zero"); simple SUM/±-reference formulas whose saved result differs from their cells (>0.005) stop auto-save with the cell, formula and both figures; links to other workbooks noted, never opened. Zero false positives on ~9,000 formulas in the repository's workbooks. |
| 8 | PDFs had no offline path: every PDF needed AI consent and a Groq key. pypdf's layout mode re-flows each line, so column positions drift by several characters (probe). | `pdf_import/positions.py` reads every text-show operation's true x/y from pypdf's own text state; `tables.py` finds figure columns by where figures end (money is right-aligned), text columns by gutters over data rows; titles cut statements into sections; running headers/footers, page numbers and repeated column headings dropped; tables stitched across pages; a figure's position counts as aligned only when measured. Rotated text (pypdf drops its position) and single-string rows use a second method (trailing figures under period headings) that is used ONLY when the statement's own arithmetic proves it. |
| 9 | "Text was extracted" was enough to proceed. | `document.validate`: a PDF table may save with no question only when its statement checks itself (balances; adds up; total row matches; printed P&L totals reconcile; sales arithmetic proof). Otherwise the check page shows every figure with page and line. |
| 10 | No OCR; garbled text layers were accepted as text and could be sent to the AI. | `pdf_import/ocr.py`: optional Tesseract (`GAMBIT_TESSERACT_CMD` or PATH; `GAMBIT_OCR=off`), stdin/stdout, 20 s per page, 10 pages, 90 s per upload; JPEG scans need no imaging library; figures read below 80% confidence are listed and block auto-save, never corrected. Garbled layers (private-use/replacement characters, `(cid:`, few real words) are not text; a PDF with no usable page is refused before any AI path. |
| 11 | Empty-password encrypted PDFs (common for exported statements) were refused. | `decrypt("")` tried; a real password is still refused. |
| 12 | Refusals had no stage. | Each refusal logs `category` (extraction / classification / normalization / capacity) and a short code; never a file name or content. |
| 13 | The same document file could be saved twice as two reports. | Docs reports (cash flow, aging, stock, pipeline, targets): an identical file opens the report already saved, with a notice. |
| 14 | Several statements stacked on one sheet or in one CSV were read as one table (a balance sheet's total lines made the whole sheet a "balance sheet"). | `classify.table_parts` cuts a sheet at statement titles whose kind changes (a statement's own section headings never cut it; a title with no table under it does not either); each part goes through intake alone, and its report says which rows of the file it is ("row 1 here is row 18 of your file"). |

Storage: receivables/payables needed `documents.db` v4 and `sources.db` v3 (same in-place, transactional upgrade pattern as v2/v3; every row copied; unknown versions refused untouched). **The repository rule "schema changes need approval" applies: the owner should confirm before this is committed or deployed.** A local V2 checkout pointed at the same `%LOCALAPPDATA%\Gambit` would refuse an upgraded file, so this was only run against temporary databases.

## 3. Rules each document type is validated by

- **Balance sheet**: A = L + E per date (exact, or within the declared one-unit tolerance, said); printed totals checked, never used in place of lines; a blank is unknown; liquidity only when the file supports current/non-current; nothing about cash movement or profit is inferred.
- **Cash flow**: each section's subtotal against its lines; sections against the stated net change; opening + movements against closing; each period opens where the last closed (same granularity only); "partial_check" when there is no opening/closing cash (said: "consistent, not matched to your cash balance"). Only a reported statement is read; nothing is derived from a P&L.
- **Receivables / payables**: subtotal and grand-total rows checked, never added; per-row buckets vs row total and amount - paid vs balance (a row that disagrees is left out and named); exact repeats counted once, same invoice with different figures left out; credits apart; "past due" only from due date + report date, a days-past-due column, or a report aged by due date (has a Current bucket or says "past due"); no report date -> nothing called past due; concentration and over-90 figures; DSO/DPO not computed (needs sales or purchases for a period).
- **Stock**: unchanged (snapshot; value = quantity x cost where both stated). Movements files are not a supported type.
- **P&L and sales**: unchanged readers; their regression suites pass (section 10).

## 4. Fixtures and tests added (127 tests)

| File | Tests | What it proves |
|---|---|---|
| `tests/test_cashflow_statements.py` | 10 | US indirect, monthly with subtotal and no headings, IFRS nested subtotals + FX, budget/YTD columns, missing opening/closing, blank detail line, subtotal mismatch |
| `tests/test_aging.py` | 14 | AR summary, AR detail (QuickBooks style), AP summary, buckets without Current, no report date, row/total/balance mismatches, duplicates and conflicts, direction question, file-name tie-break |
| `tests/test_aging_storage.py` | 4 | documents.db v3->v4 and sources.db v2->v3 upgrades keep rows, refuse unknown versions |
| `tests/test_aging_web.py` | 8 | upload -> saved report with hand figures; detail never saved as sales; payables; one direction question; forged answer refused; privacy; same file twice; two dates kept apart |
| `tests/test_classify_documents.py` | 7 | every type classified from content; bank statement refused; file-name tie-break; HarborPine workbook (P&L + BS + CF) offers all three, BS balances at 13 month-ends, CF reconciles 12 months (one month hand-checked) |
| `tests/test_xlsx_formulas.py` | 7 | uncached formula (unknown, named on the report), stale SUM (check page, both figures, nothing changed), external links |
| `tests/test_balance_rounding.py` | 5 | thousands 1 unit out = balanced and said; 2 units = blocked; whole dollars exact; "rounded" note; cents never rounded |
| `tests/test_pdf_documents.py` | 27 | positioned text PDFs of every statement; page/line of figures; several statements in one PDF; multipage with running header/footer and repeated headings; rotated text (used only because it balances; not used when it does not); garbled layer; empty-password and passworded encryption; malformed/empty; misaligned figures not validated; scanned and mixed PDFs without OCR (real committed fixtures); MOCKED OCR: line building, boxes kept, low confidence blocks auto-save, engine failure, page budget, text pages never OCR'd twice; Tesseract TSV parsing; no subprocess without an engine |
| `tests/test_pdf_upload_web.py` | 9 | real routes: BS PDF saved with row provenance and no AI call; three-statement PDF -> three reports; aging PDF; scan refused honestly; mixed PDF names the unread page; unprovable PDF never saved on its own; privacy; embedded "instructions" are data; garbled PDF refused with nothing sent |
| `tests/test_format_equivalence.py` | 7 | the same statement as CSV, XLSX and PDF: PDF reproduces the rows cell for cell; identical balance metrics, cash-flow periods, aging figures and P&L questions |
| `tests/test_sheet_statements.py` | 4 | three statements in one CSV cut into three parts with their file rows; one statement never cut; a title with no table never cuts; the stacked CSV saves three reports |
| `tests/test_ingestion_outcomes.py` | 25 | the 24 representative files of section 6 reach their pinned outcome; the partial PDF names what it left out |

Fixture files: `tests/pdf_layout_support.py` (pure-Python PDF builder: positioned cells, pages, rotation, garbled fonts, encryption, image pages), `tests/fixtures/pdf/` (`scanned_balance_sheet.pdf`, `mixed_text_and_scan.pdf`, `low_quality_scan.pdf`, `scan_page.jpg`, made by `scripts/make_pdf_fixtures.py`, which needs Pillow and is development-only). Every expected figure was written by hand from the fixture rows; the code under test never computed an expected value.

Existing tests changed (behaviour intentionally changed, assertions kept at least as strict):
- `test_balance_reader.py::test_unclassifiable_line_is_asked_and_answered`: now uses a file that splits liabilities (where the question is still needed); a new test pins the unsplit case (no question, liquidity withheld).
- `test_pl_workbooks_zero_input.py`: HarborPine now saves three reports (a batch); the P&L assertions are unchanged and a new test checks the balance sheet and cash flow were saved too.
- `test_pdf_web.py::test_a_balance_sheet_pdf_reaches_a_saved_report_with_the_owners_figures`: that PDF balances, so it is read offline; the test now also asserts no AI call and no ledger row. The other seven AI-path tests are unchanged and pass.
- `test_stock_storage.py`: upgraded files now land on documents v4 / sources v3.
- `test_accepted_files_page.py`: eight document cards; "Sales PDFs are not read" must be gone.

## 5. Numeric accuracy and reconciliation (hand keys)

| Fixture | Figure | Hand key | Result (CSV / XLSX / PDF) |
|---|---|---|---|
| Balance sheet (BALANCE_ROWS), 30 Sep 2026 | total assets; liabilities; equity; working capital | 165,000; 70,000; 95,000; 80,000 | identical in all three; balanced |
| Balance sheet, 30 Sep 2025 | total assets | 154,500 | identical; balanced |
| Cash flow (INDIRECT / CASHFLOW_ROWS), 2025 | operating; investing; financing; closing | 110,000; -40,000; -20,000; 125,000 | identical; balanced; net change agrees |
| Cash flow IFRS, FY2025 | operating; FX; closing | 60,000; -1,000; 54,000 | balanced; both subtotals agree |
| AR summary | owed; credits; past due; over 90 | 3,150; -50; 1,550; 1,000 | as keyed |
| AR detail | owed; past due (due dates vs 30 Sep) | 1,200; 900 (Acme 47 days, Gamma 30) | as keyed; 3 subtotals + total agree |
| AP summary | owed; past due | 1,600; 800 | as keyed |
| HarborPine workbook, balance sheet | 30 Sep 2025 assets; liabilities | 279,720; 68,800 | balanced at all 13 month-ends |
| HarborPine workbook, cash flow, Jan 2026 | 173,150.05 - 20,905.67 - 2,250 - 650 | 149,344.38 | balanced, all 12 months |

## 6. Outcomes: completion, clarification, partial results, rejection

Run `python scripts/ingestion_outcomes.py` (real upload route, temporary databases, auto-save on, no AI key). 24 of 24 as expected:

| Group | File | Outcome |
|---|---|---|
| clean | Receivables aging summary (CSV) | saved, no question |
| clean | Receivables aging detail, QuickBooks style (CSV) | saved, no question |
| clean | Payables aging summary (CSV) | saved, no question |
| clean | Cash flow, US indirect yearly (CSV) | saved, no question |
| clean | Cash flow, IFRS with FX line (CSV) | saved, no question |
| clean | P&L + balance sheet + cash flow workbook (XLSX) | three reports (batch) |
| clean | P&L, balance sheet and cash flow stacked in one CSV | three reports (batch) |
| clean | Balance sheet (text PDF) | saved, no question, no AI |
| clean | Cash flow statement (text PDF) | saved, no question, no AI |
| clean | Receivables aging (text PDF) | saved, no question, no AI |
| recoverable | Monthly cash flow, subtotal with no headings (CSV) | saved |
| recoverable | Balance sheet over two pages, running header/footer (PDF) | saved |
| recoverable | Balance sheet PDF encrypted with no password | saved |
| recoverable | Balance sheet with rotated text (PDF) | saved (second method, proved by its arithmetic) |
| recoverable | P&L workbook, a formula with no saved result (XLSX) | saved, the cell named as unknown |
| recoverable | Receivables detail, one invoice listed twice differently (CSV) | saved as a partial result, the invoice left out and named |
| recoverable | Text P&L + scanned balance sheet, no OCR (PDF) | check page (the P&L's own questions); page 2 named as not read |
| ambiguous | Aging report that does not say whose money it is (CSV) | one question, with the columns shown |
| ambiguous | Balance sheet PDF whose equity total does not add up | check page: "could not check the reading" |
| ambiguous | Workbook saved without recalculating (stale SUM) | check page: cell, formula, both figures |
| invalid | Scanned balance sheet, no OCR on this server (PDF) | refused: needs an OCR reader, not installed |
| invalid | PDF with a garbled text layer | refused; nothing sent anywhere |
| invalid | PDF with a password | refused |
| invalid | Bank statement (CSV) | refused as a transaction list |

## 7. Security and operations

- No new runtime dependency. Upload limits unchanged (20 MB intake, 5 MB P&L, PDF 10 MB); the offline PDF reader takes up to 40 pages, the AI read still 20.
- The PDF itself is never stored: only the table read from it (as before for every file, in `sources.db`, contact columns blanked, deleted with the report). Tenant isolation is unchanged (every store query filters by owner; the new routes' tests check another owner gets 404).
- Nothing is executed: no macros (`.xlsm` refused as before), no formula evaluated for reading, no linked workbook opened, no PDF script run (pypdf parses only). Text in a file is data: an "ignore previous instructions" line in a PDF is a table row (tested).
- OCR runs only if an operator installs it; it is a fixed command with no shell, the image on stdin, results on stdout, a timeout per page and a page and time budget per upload.
- Logs: a refused upload logs its stage (extraction / classification / normalization / capacity) and a short code, never the file name or content.

## 8. Checks run (final results are in section 10)

- `python -m pytest -q` (full suite), focused runs per area, `python scripts/ingestion_outcomes.py`, `python scripts/accuracy_benchmark.py` and `--auto`, `node --test tests/js/*.cjs`, `git diff --check`, a secrets scan of the diff.
- Baseline before any change: 5,296 passed, 1 skipped.

## 9. Remaining limitations and dependencies

- **OCR is not verified on real scans.** No OCR engine is installed on this machine, so scanned pages are read only where `tesseract` is installed (`apt-get install tesseract-ocr` in the Docker image, or `GAMBIT_TESSERACT_CMD`). The integration is tested with a mocked engine only. Non-JPEG scans (Flate, CCITT, JBIG2) also need Pillow (`pip install pillow`) for pypdf to hand the image over; without it those pages are reported as not read. Neither is in `pyproject.toml` or the Dockerfile; adding them is the owner's call (new dependencies).
- **PDF positions use pypdf internals** (`_text_extraction._layout_mode`), pinned by `pypdf==6.20.1`. If a pypdf upgrade changes them, `positions.oriented` returns None and pages fall back to layout text, which only feeds the arithmetic-proved method: fewer PDFs read offline, never a wrong reading.
- PDF bounding boxes: kept for OCR words (pixel boxes); for text PDFs the page and line of every row and figure are kept, not x/y boxes.
- Rows printed as one text string with no positions (some report generators) are read offline only when the statement's arithmetic proves the reading; otherwise they go to the AI read as before.
- A sales summary by month (no order lines) classifies the same as the same CSV (as a P&L-style revenue table); a PDF sales list is never saved without the owner seeing it (no printed totals to prove it).
- Not supported as types: expense lists, bank statements, inventory movements, budgets as their own document (budget/YTD columns are skipped and said). Merged header cells in XLSX are read as Excel stores them (value in the first cell only).
- Cross-document: identical files are not saved twice, and aging reports at different dates stay separate snapshots; two different cash flows covering the same months are not compared with each other, and sales vs P&L revenue differences are not newly explained by this work.
- Guest uploads do not exist (all financial routes need sign-in); only the signed-in path was exercised, plus the existing signed-out refusal tests.
- Schema bump (documents v4, sources v3) and the changed existing tests listed in section 4 need the owner's confirmation before commit.

## 10. Final verification

Run on 2026-10-19 in this checkout (Windows, Python 3.13.15, pypdf 6.20.1, no OCR engine installed):

| Check | Result |
|---|---|
| `python -m pytest -q` (full suite) | **5,425 passed, 1 skipped**, 0 failed (baseline before this work: 5,296 passed, 1 skipped) |
| New tests (section 4) | 127, all passing |
| `python scripts/ingestion_outcomes.py` | 24 of 24 files reach their expected outcome |
| `python scripts/accuracy_benchmark.py` | 31 of 31 cases, 122 keyed figures; committed results unchanged |
| `python scripts/accuracy_benchmark.py --auto` | 31 of 31 cases, 126 keyed figures, 19 straight to their report |
| `node --test tests/js/*.cjs` | 16 of 16 |
| Mutation check (7 rules broken one at a time in a scratch copy: subtotal added, total row read as an invoice, past due without evidence, every PDF reading validated, rounding on cents, sales checked before document readers, estimated PDF positions trusted) | 7 of 7 caught |
| `git diff --check`; secrets scan of the diff | clean; none found |
| Line endings | each edited file keeps its original style (checked against the V2 copy) |

Not run: a real OCR engine on real scans (none installed), a live AI provider (kept out of tests by design), a browser pass of the new pages, and anything on the deployed server.

## 11. Owner's HarborPine workbooks (2026-10-19, after the commit above)

Five synthetic workbooks from the owner (`tests/fixtures/harborpine_owner/`, `tests/test_harborpine_owner_files.py`). Before: P&L, sales and
stock stopped on a check page, and the balance sheet saved but **misread** (a "Net property and equipment" subtotal added on top of its
lines, "OWNER EQUITY" not recognised so equity was filed under liabilities by the unsplit-side default, the "BALANCE CHECK" row read as an
account). Fixes, each additive:
- P&L: a heading that only names results ("OPERATING RESULT") groups the lines under it; a month-range column ("Jan-Jun 2026") beside
  every one of its months is their checked total, not a seventh period.
- Sales: explicit headings added (Net/Gross Product Sales, Product Refunds, Shipping Collected, Sales Tax Collected, Net Units); sheet
  scoring applies the upload's recorded defaults; a "Partially Refunded" order status is only flagged when no line of the order has a
  refund; repeated rows are counted once or each according to the workbook's own monthly summary when one sheet states it.
- Stock: headings with units or dates ("Book On Hand Jun 30", "Unit Cost ($)"); a TOTAL row in the SKU column; physical count
  variances and stated line values (checked, never used in place of quantity x cost); count ages measured from the report's own date.
- Balance: more equity heading names; "Net ..." subtotals proved by their lines; sheet check rows ignored; the unsplit-side default
  never moves a line whose own name belongs to another part (it is asked about instead).

Result: all five save with no input. P&L: 6 months, 30 printed totals reconcile (June net revenue 10,289.05, net profit -120.68).
Sales: net 45,832.60 and each month equal to the Monthly Summary sheet. Stock: 23,416.00 and 985 units equal the total row. Balance:
7 month-ends balance (30 Jun: 58,604.26 = 12,173.52 + 46,430.74). Cash flow: 6 months add up, each ending on the balance sheet's cash.
Full suite after these fixes: 5,432 passed, 1 skipped.

## 12. Upload samples for a live test (`samples/v3_live_test/`, 2026-10-19)

Ten files for trying the new document types by hand on the site. 08, 09 and 10 are copies of `tests/fixtures/pdf/scanned_balance_sheet.pdf`,
`mixed_text_and_scan.pdf` and `pl_workbooks/HarborPine_Financial_Statements.xlsx`. Each was run through the real upload route in a
throwaway app (temporary databases, auto-save on, no AI key):

| File | Outcome |
|---|---|
| 01 balance sheet (PDF) | saved |
| 02 three statements (PDF) | batch: all three saved (P&L since the fix below) |
| 03 receivables aging (PDF), 04 receivables detail (CSV), 05 payables aging (CSV) | saved |
| 06 cash flow, two years (CSV) | saved |
| 07 three statements stacked (CSV) | batch: all three saved (P&L since the fix below) |
| 08 scanned balance sheet (PDF) | refused: no OCR reader on this server |
| 09 text P&L + scanned page (PDF) | saved (since the fix below), "Pages not read: Page 2" on the report |
| 10 P&L + balance sheet + cash flow workbook (XLSX) | batch: all three saved |

Gap fixed (2026-10-20, not committed): the yearly P&L in 02, 07 and 09 used to ask the fiscal year end, what a dash means and whether
negative costs are costs. Now (`books_import/values.title_year_end`, `wide_layouts`, `finish.periods` / `finish.dashes`):
- a title "For the years ended 31 December" (or "December 31") dates every "FY 2024" column, only when the day is that month's last
  day and the title names one month (period source "preamble"); "years ended 15 December" still asks;
- a dash is zero when every dash sits under a stated total that adds up only with it as zero (160,000 + 48,000 + "-" = 208,000);
  a dash under a total that does not add up, or with no total, is still asked;
- with the dash settled, the existing check that negative costs reproduce the printed gross, operating and net profit settles the signs.
Each is shown in "How we read your file" (notes Fiscal years, Dashes, Costs). Tests: `tests/test_pl_title_year_end.py` (7, hand
figures); `test_pdf_upload_web`, `test_pdf_documents`, `test_upload_flow_e2e` (its fixture's Insurance "-" is proved by
Total Expenses) and `ingestion_outcome_cases` updated (mixed PDF now saves; a new test keeps the
check-page "Not read" banner covered with a P&L whose total does not prove its dash). Full suite: 5,449 passed + 1 skip, with
one failure (that e2e pin), then fixed and its file re-run.

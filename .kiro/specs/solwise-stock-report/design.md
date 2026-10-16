# Stock report: design (APPROVED 2026-10-16: decisions A, B, C, D all as recommended)

## 1. Why, and what "done" looks like

The owner's real stock report (`Solwise_Stock_Report_FINAL_v3 (Lee edits).xlsx`) is refused today ("This looks like a stock
report ... UNRECOGNIZED_LAYOUT") because no stock reader exists. Goal: it lands on a saved report with **no required input**,
and the report says only what the file supports. Same promise as every other file: evidence or nothing.

Non-goals (anti-goals):
- Stock is **never** added to sales, profit, cash or a balance sheet's inventory line, and is not compared with them (same
  separation as pipeline and targets). No days-of-cover, no sell-through, no "what to reorder" quantity: those need sales
  history and supplier lead times the file does not hold.
- No guessing a cost, a quantity or a date. Blank, `TBC`, `n/a` = unknown, never zero.
- No reasons ("dead stock", "shrinkage"). The report lists what the file shows and what to check.

## 2. The real file (what it forced me to decide)

Sheet `Stock 30-09`: 3 title/note rows (one holds a person's login name, one a stray note in column H), a blank row, headings
`SKU, Description, Bin Loc, Qty On Hand, Qty Allocated, Unit Cost, Reorder Pt, Last Count, Notes`, then **20 stock lines**
plus a `--- Bay C ---` section row, a blank row and a `TOTAL` row whose quantity is `#VALUE!`. `Sheet2` ("old stock lines -
ignore?", no headings) and `Sheet3` (empty). One cell comment on D6 ("Lee recounted 61") that no reader sees.

| In the file | Rule (evidence only) |
|---|---|
| Title rows, blank rows | Header row found by heading words (the existing `find_header`); rows above it are never read or stored (the login name stays out). |
| `16 units` in Qty On Hand | A number followed by a plain count word (unit/units/pcs/each/ea) is read as that number and **disclosed**; any other text is unknown. |
| Blank qty (`SW-PTP-5G-KIT`), `TBC` cost (`SW-RT-5G-X`), blank Reorder Pt | Unknown. The line is kept; the figures that need the missing value leave it out and **say so with a count and the lines**. |
| `-14` on hand | Stated, shown as a negative-stock finding. Left out of stock value (value of stock you hold), listed with its value at cost. |
| Same line twice, every cell identical (`SW-AP-AX1800O`) | Counted **once** by default, recorded as an assumption, with the choice to count both (the value is £20,779 of the headline). See decision B. |
| Same SKU again with other numbers (`sw-pl1200-2pk ` after a trailing space and case change; qty 12 vs 327) | Matched for flagging only (case/space-insensitive). **Not merged, not dropped**: both lines count as stated and the SKU is listed under "SKU on more than one line"; it is left out of the reorder and allocated checks because Solwise cannot tell which line is right. |
| `--- Bay C ---` (only the first cell filled) | Not a stock line. Listed under "Rows not read as stock lines" with its row number. |
| `TOTAL ... #VALUE!` | Recognised as the sheet's own total. If it is a number it is compared with Solwise's sum and a difference is flagged (as for targets); here it is an error, so the report says "the sheet's own total is an error (#VALUE!), Solwise added the lines itself". |
| Last Count in 8 date styles (`2026-06-29`, `08/15/2026`, `17/08/2026`, `15 September 2026`, `19-Jul-26`, `25.09.2026`, `2024`, `n/a`) | Each date read by its own evidence. Three are valid both ways (`09/02/2026` ...) and the file mixes day-first and month-first, so the column order is unknowable: those stay **unknown** and are counted, with an assumption "Dates that read two ways" the owner can set day-first or month-first. A bare year (`2024`) is read as "some time in 2024" (so certainly stale); `n/a` = never counted / not stated. |
| `Sheet2`, `Sheet3` | Not stock (no headings / empty). Shown in "Sheets not read", never as a second file. |
| Notes column, cell comments, `Run by` | Never read, never stored. The report says so. |
| Currency | None stated, so the usual default (US dollars) as a changeable assumption, as for HubSpot and targets. |

## 3. What the report shows (every number stated or Solwise-calculated, labelled)

Page `/financials/documents/<id>` (same page as the other documents, `kind = stock`), top to bottom:

1. **Tiles.** Stock value at cost (Σ quantity x unit cost, only lines with a stated non-negative quantity and a stated cost;
   "N of M lines counted"); units on hand (same lines); lines below reorder; over-allocated lines; counts not done in 90 days.
2. **Stock value** with the lines left out and why (no quantity / no cost / negative), each line listed by SKU.
3. **At or below reorder point**: quantity <= reorder point, both stated, quantity >= 0. Listed with the gap.
4. **Allocated more than on hand**: allocated > on hand, both stated, on hand >= 0. Shows the shortfall.
5. **Negative stock**: listed, with value at cost shown but not counted.
6. **Counts**: older than 90 days (against the day the report was saved, stated on the page), no count date, unreadable or two-way dates (counted).
7. **Lines to check**: SKU more than once, identical repeated line, total row difference.
8. **How this file was read** (the existing strip): sheet used, columns used / not used on purpose, assumptions with their choices.

Each list is capped for display at 25 lines with "N more" (the full count is always shown). Second check (Python
cross-check + optional AI check of a masked view, like the other documents): the AI sees SKU, quantities, costs and dates only,
never the Notes or title rows.

## 4. Decisions needed from the owner

A. **What counts toward stock value** (recommended): lines with a stated quantity >= 0 and a stated cost; negative, blank-quantity
   and `TBC`-cost lines are left out and listed. (Alternative: also include negative quantities as negative value; I advise
   against, a negative on-hand is a data error until someone clears it.)
B. **Identical repeated line**: count once and record it as an assumption with a one-tap "count both" (recommended; real file:
   £177,015 once vs £197,794 both), or count both. Different-number repeats are always flagged, not merged.
C. **Stale count**: older than 90 days at the day the report is saved (recommended; fixed, stated on the page), or 60 / 180.
D. **Storage**: add `stock` as a kind to `documents.db` (schema v3, in-place, additive, every saved report copied across, as v2
   did for cash flow) and to `sources.db` (v2, same method), so the report reuses owner scoping, the 50-report cap, deletion
   with the report, and the "How we read your file" strip. The alternative, a new `stock.db`, would still need `sources.db`
   to accept the kind, so it costs more and gains nothing. This is a migration, so it needs your yes.
Not asked (my calls, said here so you can reject them): bin location and description are kept (product data, not personal);
the report is saved the moment the file reads and the Python check raises nothing (auto-save), as for the other documents.

## 5. Build (test first, in this order)

1. `crm_import/stock.py` (pure): `read_stock(data, options) -> StockResult` and `analyze_stock(result, today) -> dict`.
   Tests from the real file's rows (synthetic copy in `tests/fixtures/`, no real names), one rule per test.
2. Detection: `detect.crm_kind` returns `"stock"` from headings (SKU + qty on hand + one of unit cost / reorder point); the
   "refuse as a stock report" wording in `web/file_kind.py` and `accepted_files.html` is replaced.
3. Storage: `documents_store` v3 and `sources_store` v2 (tests: migrate a v2 file, refuse an unknown shape, a saved report
   survives, owner scoping, deleted with the report).
4. Flow: `DocsFlow` (read, options, check page, save, report view-model), `AutoSave` kinds, assumptions
   (`currency`, `date_order`, `duplicates`), strip change-and-recalculate, `review/crm.py` stock facts and cross-check,
   `home_page`/`/financials` lists, `document_report.html`, `check_docs.html`.
5. Privacy page line (what is saved, deleted with the report, notes never stored). Sheet scoring: a sheet with stock headings
   scores as stock; `Sheet2` and `Sheet3` score as nothing.
6. Real file read in an isolated store (all `GAMBIT_*_DB_PATH` in a temp folder), full suite, notes, mutation checks on the
   reader's rules (flip a comparison, drop the duplicate rule, treat blank as zero: each must be caught).

| Case | Kind | Purpose | Expected | Actual | Result | Detail |
|---|---|---|---|---|---|---|
| PL-N1 | pl | normal | saved | saved | PASS |  |
| PL-N2 | pl | normal | saved | saved | PASS |  |
| PL-A1 | pl | ambiguous | saved | saved | PASS | Blank other income and tax: net profit unknown, never zero. |
| PL-A2 | pl | ambiguous | blocked | blocked | PASS |  |
| PL-P1 | pl | planted | blocked | blocked | PASS |  |
| PL-P2 | pl | planted | blocked | blocked | PASS |  |
| PL-P3 | pl | planted | saved | saved | PASS | LIMIT: with no control total a repeated line is summed as the file states. |
| PL-P4 | pl | planted | saved | saved | PASS |  |
| PL-P5 | pl | planted | saved | saved | PASS |  |
| PL-P6 | pl | planted | saved | saved | PASS |  |
| PL-H1 | pl | held_out | saved | saved | PASS | Solwise asked 7 questions (periods, 5 categories, what a dash means) instead of guessing; answered as the owner. |
| S-N1 | sales | normal | saved | saved | PASS | Headings not recognised: Solwise asked the owner to match the columns. |
| S-A1 | sales | ambiguous | asks | asks | PASS |  |
| S-A2 | sales | ambiguous | blocked | blocked | PASS |  |
| S-H1 | sales | held_out | saved | saved | PASS | Before the fix the refund was added (net 72.00); now Solwise asks whether a positive refund comes off. |
| B-N1 | balance | normal | saved | saved | PASS |  |
| B-P1 | balance | planted | saved | saved | PASS | Saved with 'Does not balance'. Before the fix it also showed working capital, current ratio and their verdicts. |
| B-P2 | balance | planted | saved | saved | PASS |  |
| B-A1 | balance | ambiguous | saved | saved | PASS | The blank inventory row reads as a heading; the printed totals then disagree, so the date is refused (visible). |
| C-N1 | cashflow | normal | saved | saved | PASS |  |
| C-P1 | cashflow | planted | saved | saved | PASS | A month that does not add up is reported to the owner as a finding (decision 2026-10-13), not a read error. |
| PI-N1 | pipeline | normal | saved | saved | PASS |  |
| T-N1 | targets | normal | saved | saved | PASS |  |
| PL-A3 | pl | ambiguous | saved | saved | PASS |  |
| PL-A4 | pl | ambiguous | blocked | blocked | PASS | The owner chose exact amounts; the file says thousands. |
| PL-X1 | pl | held_out | saved | saved | PASS | The PL-N1 figures as an Excel workbook (built by tests/xlsx_support). |
| S-P1 | sales | planted | saved | saved | PASS | Was a LIMIT (an exact repeated sale was summed); since 2026-10-15 the repeat is asked about and counted once. |
| B-H1 | balance | held_out | saved | saved | PASS | LIMIT: offsetting misclassifications that still balance cannot be detected by any arithmetic check. |
| PDF-clean | pdf | normal | saved (key) or asks | saved | PASS | clean read |
| PDF-line | pdf | planted | saved (key) or asks | saved | PASS | AI cites an amount from another line |
| PDF-period | pdf | planted | saved (key) or asks | saved | PASS | AI swaps the two years on one line |

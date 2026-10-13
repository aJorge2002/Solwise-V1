# Synthetic P&L fixtures for gambit.books

Every file here is fictional. No real business, customer or public-company data. Amounts were
chosen so the expected results can be checked by hand.

| File | Purpose |
| --- | --- |
| `valid_period_a.csv` | Complete valid 2023 statement. Gross revenue 100,000, adjustments (5,000), COGS 35,000, opex 30,000, explicit zero other income and expenses, tax 6,000: net revenue 95,000, gross profit 60,000, operating profit 30,000, net profit 24,000. Stated subtotals and totals included; adjustments written as negatives. |
| `valid_period_b.csv` | Comparable 2024 statement (net revenue 109,500, net profit 27,500). Adjustments written as positives. |
| `valid_two_periods.csv` | Periods A and B in one file. Identical to `src/gambit/books/samples/two_period_pnl.csv` (a test checks this). |
| `expected_two_period_report.json` | Golden report for `valid_two_periods.csv` with `--fixed-time` and the default business label. |
| `missing_values.csv` | A blank COGS amount and no "other expenses" lines: dependent results are unavailable, not zero. |
| `explicit_zeros.csv` | Zeros stated explicitly (`0`, `0.00`, `(0.00)`), so every metric is established. |
| `repeated_lines.csv` | Three "Software subscription" lines (two identical): legitimate repeats, all summed, not duplicates. |
| `incorrect_totals.csv` | Stated COGS total off by one cent and a wrong stated net income. |
| `unsupported_currency.csv` | Every row in EUR. |
| `mismatched_periods.csv` | A full year and a single quarter: each analysed, never compared or annualised. |
| `ambiguous_categories.csv` | "Payroll" and "Other" (ambiguous) and an unknown label. |
| `malformed.csv` | An unterminated quoted field. |

Regenerate the golden report only after reviewing why it changed:

```powershell
$env:PYTHONPATH = "src"
python -m gambit.books.demo --fixed-time --json-out tests/fixtures/books/expected_two_period_report.json
```

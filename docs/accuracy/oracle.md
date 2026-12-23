# The accuracy oracle (2026-12-22)

`python scripts/accuracy_oracle.py` draws random files with known answers, recounts every figure without Solwise's own arithmetic
(`tests/analytics_oracle.py`: integers and exact fractions only) and compares. About a minute, offline, no database. A fixed sample
runs in the suite (`tests/test_analytics_oracle.py`). `--cases 700 --seed 99` is the run below; any other seed draws new files.

| Run | Figures | Wrong | Claim (95% confidence) |
|---|---|---|---|
| First version, first run (awkward cases planted on purpose, and a few rules in the oracle itself still wrong, so not a real-world rate) | 32,108 | 7,537 | - |
| After the fixes, `--cases 700 --jobs 6 --seed 99` | 1,232,865 | 0 | at least 99.9998% |

**Covered:** profit and loss (long and wide, months, thousands, subtotals, blanks, Excel), sales exports (6 date styles, refunds,
discounts, unit prices, Excel), sales summary, customers, months, prices, products, balance sheet, cash flow, aging, stock, pipeline, targets.

**Not covered, so not claimed:** real customer files, PDFs and scans, AI-written text, quarter and fiscal-year statements, currencies
other than dollars, Shopify and other named layouts, plans and forecasts, and the client results report (calls, texts, bookings).

**Cannot be known from a file:** a line in the wrong category with the right total; a row missing with no total to show it; a bare
0.50 discount with no unit price (50 cents or 50%).

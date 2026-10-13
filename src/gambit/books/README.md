# gambit.books: offline financial intelligence engine

Takes a structured profit-and-loss CSV, verifies what it can, calculates supported profitability
metrics with fixed formulas, and returns an evidence-linked JSON report. Pure Python standard
library. No Flask, database, network, API key or AI model. Money is integer minor units (cents);
ratios are produced with integer arithmetic. Binary floats are never used for amounts, and a test
enforces that.

## Run the demonstration

From the repository root (src layout, so `PYTHONPATH=src` is needed):

```powershell
$env:PYTHONPATH = "src"
python -m gambit.books.demo                          # bundled synthetic two-period statement
python -m gambit.books.demo statement.csv --fixed-time --json-out report.json
python -m gambit.books.demo --fixed-time --print-json
```

Exit code: 0 for complete or partial results, 1 when the result is blocked, 2 when the file cannot
be opened. A file is written only when `--json-out` is given. `--fixed-time` makes `generated_at`
constant so the JSON is byte-for-byte reproducible.

Run the tests with `python -m pytest -q tests/test_books_*.py`.

## Pipeline

`analyze_csv(bytes)` runs: `csv_reader` (bounded, strict) -> `normalize` (exact money, dates,
mapping) -> `validate` (signs, repeats, periods) -> `reconcile` (stated totals vs detail, exact) ->
`metrics` (deterministic formulas) -> `findings` (plain language, evidence-linked) -> `report`
(versioned JSON). `build_report(analysis)` returns a dict that contains only strings, ints, bools,
nulls, lists and dicts.

## CSV contract

One row per statement line. Required columns: `period_start`, `period_end` (YYYY-MM-DD),
`account`, `category`, `amount`, `currency` (USD only), `unit_scale` (1, 1000 or 1000000; never
guessed). Optional: `subcategory`, `line_role` (`detail` default, `stated_subtotal`,
`stated_total`), `accounting_basis` (`cash`, `accrual`; blank means unknown and is disclosed),
`source_id`. Unknown columns are ignored and reported by name only.

Amounts: `1234.50`, `1,234.50`, `$1,234.50`, `-1,234.50`, `(1,234.50)`. A blank cell is not zero;
write `0` or `0.00` to state an explicit zero. More decimals than the units allow is an error; it
is never rounded.

Categories (exact aliases only, no fuzzy matching): `revenue`, `revenue_adjustment`, `cogs`,
`opex`, `other_income`, `other_expense`, `tax`. Result lines (`net_revenue`, `gross_profit`,
`operating_profit`, `net_profit`) may only be stated lines. A label that could belong to several
categories (for example "Payroll") is reported as a suggestion and a person must choose.

Sign convention: amounts are positive magnitudes. Revenue adjustments may be written all positive
or all negative within a period. A negative amount elsewhere is an `AMBIGUOUS_SIGN` issue and is
never netted. Result lines may be negative (a loss).

Repeated account lines are legitimate and are all summed. Only a repeated `source_id`
(`DUPLICATE_SOURCE_IDENTITY`) or a second stated total for the same measure and period
(`DUPLICATE_STATED_TOTAL`) is flagged. A repeated import is detected by comparing
`snapshot.content_hash` (`validate.is_duplicate_import`).

## Metrics

Per period: `total_revenue`, `revenue_adjustments`, `net_revenue` (= total revenue - adjustments),
`cost_of_goods_sold`, `operating_expenses`, `other_expenses`, `total_expenses` (COGS + operating
+ other expenses; tax excluded), `other_income`, `tax_expense`, `gross_profit`, `operating_profit`,
`net_profit`, margins as a fraction of net revenue, and per expense group totals and shares of
total expenses. Between consecutive comparable periods: `period_comparability`,
`revenue_absolute_change`, `revenue_percentage_change` and `expense_category_change`.

A missing category is never zero. A derived metric whose input is missing reports `missing` and
names the root requirement. A margin or percentage needs a positive base, otherwise `invalid` with
a reason. Periods are comparable only with the same period type (month, quarter, year), the same
accounting basis and no overlap; nothing is annualised. Stated subtotals and totals must equal the
value recomputed from detail lines exactly (no tolerance); a mismatch blocks the period.

## Issue codes

Every issue has `error_code`, `severity`, an explanation that never quotes source rows, the
affected period and source row where known, and whether it blocks confirmation or calculation.
The full table is `contracts.ISSUE_SPECS`. An issue that blocks calculation and names no period
blocks every period.

## Report

`schema_version` `gambit.books.report.v1`. Money values are decimal strings (`"95000.00"`). A ratio
has a full-precision `value_exact`, the fraction of its minor-unit operands (`"6000000/9500000"`),
and a `value` that is that fraction rounded to 6 places, half-even (`"0.631579"`, not a
percentage); `value_exact` is null for every other metric. Every metric lists `evidence_refs`
(`line:`, `metric:` or `period:`); `provenance_summary.lines` maps each line id to its CSV row,
category mapping and amount. `find_reference_problems(report)` verifies that no reference is
invented and that every calculated number traces to source rows.

"Verified" means parsed, validated and calculated from the file supplied. It does not mean audited,
and it does not show that the records are complete or authentic.

## Not in this milestone

XLSX, other currencies and conversion, rounded-statement tolerances, persistence or schema
changes, owner confirmation, encryption and retention, Flask routes, and any AI narration. These
are separate integration steps.

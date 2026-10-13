# Synthetic statements for gambit.books_import

Every file is fictional. The amounts were chosen so the expected engine results can be checked by
hand; the tests recompute them with plain integers.

| File | Layout | What it exercises |
| --- | --- | --- |
| `accounting_export_single.csv` | accounts by period | Accounting-software export: title rows, one `Total` column, period in the title, sections, nested payroll group, account codes, `Accrual Basis` footer. 2023: net revenue 95,000, gross 60,000, operating 30,000, net 24,000. |
| `accounts_by_period.csv` | accounts by period | Two year columns, `$` amounts, parenthesised refunds, a cross-period `Total` column and an ignored `% Change` column. Same figures as `tests/fixtures/books/valid_two_periods.csv`. |
| `periods_by_category.csv` | periods by category | One row per period, one column per category, and a `Total` row that is checked but not used. |
| `long_variant.csv` | long, different headings | `Start Date`/`End Date` in MM/DD/YYYY (order inferred from 03/31), `Account Type`, `Amount (USD)`. Q1 net profit 13,515.00, Q2 16,017.75. |
| `missing_categories.csv` | accounts by period | Service business without COGS, refunds, other income, other expenses or tax sections. Nothing is assumed zero. |
| `ambiguous_labels.csv` | accounts by period | `FY2024` period and `Payroll`/`Sundry` labels that need a person's answer. |
| `repeated_rows.csv` | accounts by period | Three legitimate `Software subscription` rows (summed) and a `Total Software` subgroup subtotal (checked, never added). |
| `conflicting_subtotal.csv` | accounts by period | A subgroup total that does not match its lines. Rejected. |
| `costs_negative.csv` | accounts by period | Costs written as negatives. Needs the owner to confirm the sign convention. |

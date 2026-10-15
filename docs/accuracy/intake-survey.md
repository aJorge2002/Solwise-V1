# Intake survey: does Solwise take the files owners have? (2026-10-13)

Run `python scripts/intake_survey.py` (offline: fake sign-in, temporary databases, nothing sent). The 21 files are
hand-written reconstructions of common exports and hand-made sheets, **not genuine vendor exports**; figures are
synthetic and add up. Questions were answered as an owner would, with typed dates written naturally. Raw rows:
`intake-survey.json`. Follow-up checks (hand column matching, typed date formats, saved figures against hand keys)
were run separately with the same harness.

## Result: 10 of 21 saved without help; 5 of those 10 have a problem

| File | Outcome | Why |
|---|---|---|
| QuickBooks P&L (year, by month, Excel), Wave P&L | Saved, figures match keys | |
| Xero P&L (two years) | Blocked | "31 Dec 2025" columns: only a typed answer in the exact form `2025-01-01/2025-12-31` works. "1 Jan 2025 to 31 Dec 2025" and "2025-01-01 to 2025-12-31" are refused, and no example is shown. The title row says "For the year ended 31 December 2025" but is not used. |
| Hand-made P&L with a printed profit line | Saved, matches | |
| Hand-made P&L **without** a profit line (Sales, Cost of sales, Wages, Rent) | Saved but **empty**: net revenue, gross profit and net profit all "Not available" | Unknown revenue adjustments make net revenue unknown, so everything below it is unknown. Same for the workbook with the P&L on sheet 2. |
| Hand-made P&L with month names and no year ("January, February") | Refused | Asks for date ranges in headings; never asks the year. |
| One row per month (Month, Revenue, Expenses, Profit) | Saved, matches | |
| Income/expense log, PayPal activity, bank statement | Blocked | Read as a P&L: asks the category of each date or description ("Which category is 03/01/2025?"). Transaction lists are not supported, and nothing says so. |
| Square transactions | Saved | Known layout |
| Shopify, Stripe, Etsy, WooCommerce | Blocked until every column is matched by hand (or 1 AI credit) | Only six sales layouts are known (Square x2, Toast, QuickBooks x3). Headings such as "Paid at", "Created (UTC)", "Order Total" are not recognised. |
| Hand-made sales list, QuickBooks invoice list | Saved | |
| QuickBooks balance sheet | Refused | "As of December 31, 2025" is in the title; the column is headed "Total", so there is no as-at date. |
| Xero balance sheet (balances) | Saved as **"does not balance, no conclusion"** | The "Net Assets" subtotal must be put into a section (no "this is a total" option); a missing non-current liabilities section is unknown, not none. |

## Wrong figures after hand column matching (sales)

The hand keys are net sales after refunds, excluding failed payments.

| Export | Key | Solwise, owner answers "yes, take refunds off" |
|---|---|---|
| Shopify | 112.60 | 86.00 (refunded order subtracted twice) |
| WooCommerce | 104.36 | 77.76 (same) |
| Stripe | 370.00 | 330.00 (refund subtracted twice and a **failed** charge counted) |

Causes in `sales_import/reader.py`:

- Status "refunded" marks an original sale row as a refund. "Yes" then counts it negative; "No" leaves it out, which is right here.
- The `refund` field is a yes/no marker. A refund-**amount** column matched to it is silently ignored.
- "failed" and "declined" are not void statuses.

Update 2026-10-14: the refund causes are fixed (Codex: failed and declined payments; Claude: refund amounts). With
the refund amount matched as "Refund amount" and "before refunds" answered, all three save and reopen at their keys.
See `tests/test_sales_refunds.py` and BUSINESS-THREAD S027. Recognising vendor headings is still open.

Update 2026-10-14 (step 4): the expense log, PayPal and bank files are now refused up front as lists of transactions,
before any category question (`tests/test_transaction_list_refusal.py`, BUSINESS-THREAD S031).

Update 2026-10-14 (step 5): a simple P&L with no profit line now asks "Does this file list all your income and costs?".
Yes counts the unmentioned categories as zero and says so; no or no answer saves a partial report. See
`tests/test_pl_completeness_question.py` and BUSINESS-THREAD S033.

Update 2026-10-14 (steps 6-7): typed period answers accept written ranges ("1 Jan 2025 to 31 Dec 2025"); a balance sheet
dated only in its title ("As of December 31, 2025" over one "Total" column) is now read and says so.
See `tests/test_period_answer_formats.py`, `tests/test_balance_title_date.py`, BUSINESS-THREAD S035-S036.

## Not tested

Genuine vendor files, PDFs (they need paid model calls), CRM/targets/cash-flow files, Excel quirks (merged cells,
formulas).

Signed: Claude — Claude Opus 5.5.

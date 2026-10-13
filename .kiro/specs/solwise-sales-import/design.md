# M6 Sales file import (design spec)

> **Status:** design agreed with the owner section by section on 2026-10-11; this written spec awaits the
> owner's review. **No product code until it is approved and an implementation plan is written.**
> Build after M5.2 (dashboard upload, one-page check) is finished and accepted: M6 extends M5.2's held
> upload and check page.

---

## 0. Where this sits

The owner wants help in six areas: Customer Retention, Revenue, Marketing, Operational Efficiency, Demand
Forecasting and Pricing. A profit-and-loss statement supports about two and a half of them (Revenue,
Operational Efficiency, and Marketing spend only). A sales file supports all six. The agreed order is:

| Piece | What | Status |
|---|---|---|
| A | M5.2: dashboard upload, one-page check, attach once | In progress (prompt `.kiro/specs/solwise-upload/kiro-prompt.md`) |
| **C** | **M6: sales file import (this spec)** | Designed |
| B | Six-area results page, with what each area can and cannot say from the data held | Next |
| E | Per-area analyses on sales data (retention groups, price/volume/mix, demand baseline and forecast) | Later, one milestone each |
| F | AI help layer: AI proposes advice, checks verify it, unverified stays labelled | Later |
| D | Excel (.xlsx) files | After C works |
| G | PDFs and scanned reports | Last (rule change: file content to AI) |

**M6 delivers:** an owner uploads a sales export, Solwise reads it (fixed rules first, AI suggestion on
request when the file is hard to read), the owner confirms on the check page, the rows are saved to a new
owner-only `sales.db`, and a **sales overview** page shows fixed calculations. The six-area help is B, E
and F; M6 does not attempt it.

---

## 1. Owner decisions (2026-10-11; record each in `docs/brain/02 Decisions.md`)

| ID | Decision | Why |
|---|---|---|
| D1 | **Order A -> C -> B -> E -> F**, Excel (D) after C, PDFs (G) last. | Owner: get all six areas working sooner by importing sales data before building the six-area page. |
| D2 | **"Offline" files only:** files the owner downloads and uploads. No live connections to Square, QuickBooks or other accounts. | Owner: "anything that can be offline". |
| D3 | **"If a business has it, try to make it work."** First targets: point-of-sale exports (Square, Toast, Clover) and accounting reports (QuickBooks, Xero: sales by customer, sales by item). | Owner's answer on what their owners can export. |
| D4 | **Keep customer names; drop contact details.** Emails, phone numbers, postal addresses and card digits are dropped at import and never stored. Names are kept, can be deleted by the owner, and **never go to AI**. | Owner: names make results actionable ("Jane D. has not been back in 90 days"). |
| D5 | **AI suggests the column matching**, but **only when the file is hard to read or very messy**, and **only when the owner clicks**. Fixed rules handle recognised layouts at no cost. | Owner chose AI matching, then: "if the file is struggling to be read, or if the data is extremely messy". The click keeps the rule "user click only for paid calls". |
| D6 | **No text cell from an uploaded file is ever sent to AI.** AI sees headings, row shapes, number and date samples, and text-column statistics. **Supersedes** "never send an uploaded file" for this one, narrow purpose. | The only reliable way to honour D4: which column holds names is unknown until matching is done. |
| D7 | **A separate `sales.db`**, owner-scoped like `books.db`. `books.db`, the P&L engine and the P&L importer are unchanged. | No risk to the P&L side; sales data (which holds names) can be deleted and backed up on its own. |
| D8 | **The owner provides real export files** for layout profiles. Only headings and layout are copied into tests; every value is replaced with invented data. | Real files are the test of "make it work"; the project rule is synthetic test data only. |

Approving this spec approves the two "stop and ask" items it contains: new storage (`sales.db`) and a new
AI agent (the column suggestion).

---

## 2. The owner's journey

1. **One upload box** (M5.2's dashboard card) accepts a P&L or a sales file. Sales files may be up to
   **20 MB**; P&L files stay at 5 MB. CSV only.
2. **File kind.** Solwise runs the P&L recogniser (`books_import`, read only) and the sales recognisers.
   The check page states the result in plain words ("This looks like a Square item-sales export") and the
   owner can change it (P&L / sales detail / sales summary). Both recognised, or neither: the owner is asked.
   No default.
3. **Check your data** (M5.2's page, extended for sales). Before anything is saved it shows: a preview of
   the file; how each column was read (column -> field); totals to sense-check (rows read, rows left out
   and why, date range, number of customers and items, net sales); every problem and every question.
   Answers are given on the page, without attaching the file again.
4. **Hard to read.** The file is hard to read when any of these holds: the layout is not recognised; the
   date or the amount cannot be found; more than 1 row in 20 cannot be read. The page then says so plainly
   and offers **"Match the columns myself"** (a matching table, one dropdown per column) and **"Ask AI to
   suggest"** (section 5). Both lead back to the same check page.
5. **Looks right, analyse.** Enabled only when the date and amount are matched, every blocking question is
   answered and no check fails. It saves the rows to `sales.db`, discards the held file, and opens the
   **sales overview** (section 6).
6. **Delete.** The overview offers **"Delete customer names for this business"** (all of this owner's sales
   uploads for that business: names are blanked, customers become codes such as "Customer 0042", every
   figure stays) and **"Delete this upload"** (rows and upload record; customers left with no rows are
   removed). Both ask for confirmation.

Names are held per business, not per upload, so a returning customer is recognised across uploads. That is
why name deletion acts on the whole business.

---

## 3. The standard sales format

Every sales file, whatever its source, becomes this list. Amounts are exact decimals (text in storage,
`Decimal` in code), USD only.

| Field | Required | Meaning |
|---|---|---|
| `sale_date` | Detail: **yes** | The date of the sale (ISO). |
| `period_start`, `period_end` | Summary: **yes** | The period a summary row covers. |
| `amount` | **yes** | What the customer paid for goods or services: net of discounts, **excluding sales tax and tips**. When a file has gross and net sales, net is used and the check page says so. |
| `gross_amount`, `discount`, `tax`, `tip` | no | Kept separately when the file states them. Tax and tips never enter `amount`. |
| `refund` | no | True for refund rows (a refund flag, or a negative amount in a refund-typed row). Refunds are kept as refunds: the overview shows gross, refunds and net. |
| `quantity`, `unit_price` | no | |
| `item`, `item_category` | no | |
| `customer_name` | no | Trimmed; inner whitespace collapsed; case kept. |
| `order_id`, `channel`, `location` | no | |
| `source_row` | always | The 1-based row number in the uploaded file. |

### 3.1 Detail and summary files
- **Detail:** one row per sale or item line, with its own date (Square item sales, Toast item selection
  details, Clover line items, QuickBooks "Sales by customer detail" and "Sales by product/service detail").
  Supports every later analysis.
- **Summary:** one row per customer or item for a whole period (QuickBooks "Sales by customer summary",
  "Sales by product/service summary"). Supports top customers, top items and period comparison. It cannot
  support retention or monthly forecasting; the overview says so.

### 3.2 Rules (evidence or nothing)
- A **blank or unreadable amount** is unknown: the row is listed as a problem and left out of every total.
  It is never read as zero. An explicit `0.00` is a stated value and kept.
- **Voided** rows (a void status column) are left out, counted and shown ("14 voided rows were left out").
- **Subtotal and total rows** recognised by the layout are left out and listed. A "Total" row that is not
  recognised becomes a question, never silently added.
- **Contact details are dropped, not stored.** A column is a contact column when its heading, compared
  as whole words and case-insensitively, contains `email`, `e-mail`, `phone`, `mobile`, `telephone`,
  `address`, `street`, `zip`, `postal code`, `postcode`, `card number`, `card last`, `last 4` or `pan`, or
  when at least half its non-blank values look like an email address or a phone number. (`card` alone is
  not a contact word: "Gift Card Sales" is an amount column in Square exports.) Contact
  columns are never offered as a field and never stored. A `customer_name` value that itself looks like an
  email or phone number is dropped (that row has no customer) and counted on the check page.
- **Placeholder customers** (`walk-in`, `walk in`, `guest`, `cash`, `cash customer`, `customer`, `no name`,
  `unknown`, `n/a`, `-`, blank; case-insensitive) are listed on the check page; once the owner confirms,
  they count as "no customer". The owner can add or remove entries for this upload.
- **Names are never merged by guesswork.** "Jane Doe" and "Jane D." are two customers. Only exact matches
  after trimming and whitespace collapsing are the same customer.
- **Overlap.** If the date range of a new upload overlaps a saved sales upload for the same owner and
  business, the check page asks: **replace the earlier upload** or **keep both** (for example two
  locations). No default. Nothing is counted twice silently.
- **Same file again** (same SHA-256, same kind and same column matching): the saved overview is shown with
  a notice, nothing new is stored. This check runs **before** the overlap check (the same file always
  overlaps itself).
- **Dates in the future** (after today, server date) fail the date check.
- Limits: 20 MB, 200,000 data rows, 60 columns, 50 saved sales uploads per owner.

---

## 4. Components

The P&L engine (`books`), the P&L importer (`books_import`) and `books_store` are **not changed**.

### 4.1 `src/gambit/sales_import/` (pure: no network, no database)
- `contracts.py`: `SalesKind` (`DETAIL`, `SUMMARY`), `ImportStatus` (`READY`, `NEEDS_ANSWERS`,
  `REFUSED`), `Field` (the section 3 fields), `ColumnMatch` (column index -> field), `SalesLine`
  (frozen, the section 3 row), `Problem` (code, rows, plain message), `Question` (id, kind, options,
  blocking), `SalesImportResult` (status, kind, layout id or `None`, matching, lines, problems, questions,
  `hard_to_read: tuple[str, ...]` reasons, counts).
- `grid.py`: CSV bytes -> rows of cells (encoding detection as in `books_import`: UTF-8 with or without
  BOM, then cp1252; refuse others), with row and column limits.
- `layouts/`: one module per known layout, each a pure `recognise(grid) -> LayoutMatch | None` keyed on
  exact heading sets plus title-row patterns. Initial set from published layouts: Square item sales,
  Square transactions, Toast item selection details, Clover line items, QuickBooks sales by customer
  detail and summary, QuickBooks sales by product/service detail and summary, Xero sales by item.
  The owner's real samples correct and extend these (D8).
- `contacts.py`: contact-column detection and value screening (section 3.2).
- `reader.py`: `import_sales(data, options) -> SalesImportResult`. Options carry the owner's answers:
  kind, column matching (manual or accepted AI suggestion), header row, rows to skip, date order,
  placeholder list, overlap choice. Applies the matching, runs every check (section 5.4), produces the
  standard lines. Same input and options always give the same result.
- `column_profile.py`: `profile(grid) -> dict`, the **only** builder of anything sent to AI (section 5.2).
- `ai_suggest.py`: builds the request from `profile`, calls an injected provider, parses the reply into a
  `Suggestion` (header row, rows to skip, column matching, date order). No other module calls a provider.

### 4.2 `src/gambit/sales_store/` (`sales.db`)
SQLite, standard library, same patterns as `books_store` (repository + service, owner-scoped reads, a
missing or other owner's record is `None`). Path: `GAMBIT_SALES_DB_PATH`, default
`%LOCALAPPDATA%\Gambit\sales.db`; `tests/conftest.py` points it at a temporary path. Pragmas on every
connection: `foreign_keys=ON`, `secure_delete=ON` (deleted names are overwritten in the file).

```sql
-- schema_v1.sql (user_version = 1)
CREATE TABLE sales_uploads (
  upload_id      TEXT PRIMARY KEY,          -- random
  owner_id       TEXT NOT NULL,
  business_ref   TEXT,                      -- saved business id, or NULL for standalone
  kind           TEXT NOT NULL CHECK (kind IN ('detail','summary')),
  layout         TEXT,                      -- known layout id, or NULL (matched by hand / AI)
  matching_source TEXT NOT NULL CHECK (matching_source IN ('layout','owner','ai_confirmed')),
  source_sha256  TEXT NOT NULL,
  matching_json  TEXT NOT NULL,             -- the column matching and options used (no cell values)
  date_from      TEXT NOT NULL, date_to TEXT NOT NULL,
  rows_read      INTEGER NOT NULL, rows_left_out INTEGER NOT NULL,
  created_at     TEXT NOT NULL
);
CREATE TABLE customers (
  customer_id    INTEGER PRIMARY KEY,
  owner_id       TEXT NOT NULL,
  business_ref   TEXT,
  code           INTEGER NOT NULL,          -- shown as "Customer 0042"; stable per owner and business
  display_name   TEXT,                      -- NULL after "Delete customer names"
  UNIQUE (owner_id, business_ref, code)
);
CREATE UNIQUE INDEX customers_name ON customers (owner_id, business_ref, display_name) WHERE display_name IS NOT NULL;
CREATE TABLE sales_lines (
  upload_id      TEXT NOT NULL REFERENCES sales_uploads (upload_id) ON DELETE CASCADE,
  line_no        INTEGER NOT NULL,
  source_row     INTEGER NOT NULL,
  sale_date      TEXT, period_start TEXT, period_end TEXT,
  amount         TEXT NOT NULL, gross_amount TEXT, discount TEXT, tax TEXT, tip TEXT,
  refund         INTEGER NOT NULL DEFAULT 0,
  quantity       TEXT, unit_price TEXT,
  item           TEXT, item_category TEXT, order_id TEXT, channel TEXT, location TEXT,
  customer_id    INTEGER REFERENCES customers (customer_id),
  PRIMARY KEY (upload_id, line_no)
);
```

Service methods (all take `owner_id` first): `save_upload(...)` (one transaction; customers matched by
exact name within owner and business; returns the upload id), `find_duplicate(owner, business, sha, kind,
matching)`, `overlapping(owner, business, date_from, date_to)`, `get_upload`, `list_uploads`, `lines`,
`delete_upload`, `delete_customer_names(owner, business)`.

### 4.3 `src/gambit/insights/sales_overview.py` (pure)
From one saved upload's lines: net sales, gross, refunds, discounts, tax and tips (shown separately);
net sales by month (detail) or by period (summary); top 10 items and top 10 customers by net sales; for
detail files with customers, how many customers bought on more than one date; the share of net sales with
no customer. Every figure carries its formula and its source rows. Evidence lists show at most 20 rows and
**say when they are cut short** ("20 of 312 rows shown"), which avoids the gap recorded as HANDOFF open
item 3.

### 4.4 Web
- `held_uploads.py` (from M5.2): a held record gains `kind`, `sales_options` (matching, header row, rows to
  skip, date order, placeholders, overlap choice) and `ai_suggestion`. New total cap: **200 MB** across all
  held files (`MAX_HELD_BYTES`); over the cap the upload is refused with "Solwise is busy, try again in a
  few minutes", nothing held. Replacing one's own held file is exempt, as with the count cap.
- `check_view.py`: a sales branch (column table, totals, problems, questions, hard-to-read panel).
- Routes (all in `PRIVATE_ENDPOINTS`; POSTs need CSRF and same origin; other owners' ids are a plain 404;
  private pages send `no-store`; with accounts off, the existing disabled page):

| Method and path | Does |
|---|---|
| `POST /financials/upload` (M5.2) | Now accepts sales files up to 20 MB; holds the file; 303 to the check page. |
| `POST /financials/check/<upload_id>/kind` | Sets the file kind. |
| `POST /financials/check/<upload_id>/columns` | Saves the owner's column matching and options. |
| `POST /financials/check/<upload_id>/ai-suggest` | Runs one AI suggestion (section 5). |
| `POST /financials/check/<upload_id>/analyse` (M5.2) | Sales branch: saves to `sales.db`, discards the held file, 303 to the overview. |
| `GET /sales/<sales_id>` | The sales overview. |
| `POST /sales/<sales_id>/delete` | Deletes the upload. |
| `POST /sales/<sales_id>/delete-names` | Deletes customer names for that upload's business. |

- The upload page and the overview carry a short privacy notice: names are kept for this account only and
  can be deleted; emails, phones, addresses and card digits are dropped at upload; no names or other text
  from the file are sent to AI.

---

## 5. The AI column suggestion

### 5.1 When
Offered only when the check page is hard to read (section 2, step 4), only as a button, and never on GET
or refresh. Hidden (with "AI suggestions are not available") when there is no `GROQ_API_KEY`.

### 5.2 What is sent (`column_profile.py`)
- **Headings**, when the file has at most 40 columns. Over 40, nothing is offered to AI and the owner
  matches by hand (some layouts put customer names in headings).
- **Row shapes** for the first 40 rows and the last 10: per row, the count of filled cells and the type of
  each (`empty`, `date`, `number`, `money`, `text`).
- **Up to 5 sample values from each column whose non-blank values are all dates or numbers**, after
  stripping currency symbols. Never from any other column.
- **For every other column, statistics only:** distinct count, blank count, mean length.
- **Never:** any text cell, the filename, the business name, the owner's id.

Before the click, the page states this in one sentence, shows the maximum cost, and offers **"See exactly
what will be sent"**, which renders the actual request body.

### 5.3 The request and reply
- Model `openai/gpt-oss-20b` via the existing Groq client conventions, reasoning effort low. Input capped
  at 12,000 tokens (a larger profile is not sent; the owner matches by hand), output capped at 3,000.
- Reply: strict JSON with `header_row`, `skip_rows`, `columns` (index -> field or `ignore`), `date_order`
  (`dmy`/`mdy`/`ymd`/`unknown`), `unsure` (bool). Unknown keys, fields not in section 3, contact fields,
  and indexes out of range are discarded. Unparseable JSON is a failed suggestion.
- Cost: through `AiLedger` via `insights/metering.py` (reserve worst case, one request, settle with
  reported tokens, no retry). Purpose `sales_column_suggestion`. Counts against the money caps
  (default $0.10/day and $1 total per account); does **not** use an investigation credit. Worst case at the
  current default prices ($0.075 / $0.30 per million tokens): about $0.002. Those prices are unverified
  against a Groq invoice (HANDOFF open item 7).

### 5.4 Checks (same for owner-made and AI-suggested matching)
Each matched column must read correctly in at least 19 of 20 non-skipped rows; `amount` must be numeric;
where `quantity`, `unit_price` and `amount` are all present on a row, `quantity x unit_price - discount`
must equal `amount` to the cent (rows that do not are listed; more than 1 in 20 fails the check); dates
must not be in the future; a summary file must have a period. The AI suggestion is **pre-filled** into
the matching table with every check shown as passed or failed. Nothing is applied until the owner submits
the table.

### 5.5 Failure states (manual matching stays available in every case)

| Event | Owner sees | Ledger |
|---|---|---|
| No API key | Button replaced by "AI suggestions are not available" | nothing |
| Daily or total cap reached | "You've reached today's AI limit" | nothing (refused before reserve) |
| Provider rejects (auth, bad request) | "The AI service refused the request" | settled at $0 |
| Timeout, network error, unparseable reply | "The AI suggestion didn't arrive" | reserved cost kept |
| `unsure: true` or no usable column | "AI couldn't work this file out either" | actual |

No file content, headings or reply text is logged.

---

## 6. The sales overview (`GET /sales/<sales_id>`)
Header: business, file kind (detail or summary), layout ("Square item sales" / "Matched by you" /
"Suggested by AI, confirmed by you"), date range, rows read and left out. Then the section 4.3 figures,
each with "how calculated" and its source rows. For a summary file, one line states what it cannot
support (retention, monthly forecasting). A "What's next" note says the six-area help is on the way
(allowed by M5.2's decision D4, "more is on the way" messages). Links: delete names, delete upload, back to the dashboard.

---

## 7. Edge cases (each needs a test)
1. Unknown layout -> hard to read; manual matching works end to end.
2. Known layout with an extra column -> still recognised; the extra column is shown as ignored.
3. Title rows, footer rows ("Generated on ..."), subtotal rows -> left out and listed.
4. Mixed date formats; numeric dates read only one way -> date order inferred; ambiguous -> asked.
5. `$1,234.50`, `(120.00)`, `-120.00`, `1234.5` -> exact decimals; `1.234,56` -> refused with a message.
6. Refund rows (flag and negative) -> refunds, not negative sales.
7. Voided rows -> left out and counted.
8. Tax and tip columns -> separate, never in `amount`.
9. Gross and net columns -> net used, stated.
10. Blank amount -> problem, left out, never zero; explicit `0.00` -> kept.
11. Email and phone columns, and an email typed in the name column -> never stored.
12. Placeholder customers -> listed, confirmed, "no customer".
13. "Jane Doe" and "Jane D." -> two customers.
14. Overlapping dates with a saved upload -> asked; replace and keep both both work.
15. Same file twice -> saved overview, nothing new stored.
16. Future date -> date check fails.
17. 20 MB + 1 byte, 200,001 rows, 61 columns -> refused, nothing held.
18. Held-bytes cap reached -> refused, nothing held; replacing one's own file still works.
19. Another owner's upload id or sales id -> 404 everywhere; nothing changes.
20. Signed out -> sign-in; accounts off -> disabled page.
21. AI: each section 5.5 state; no provider call on GET; one call per click.
22. Delete names -> codes shown, figures unchanged, names gone from the file bytes.
23. Delete upload -> rows gone; customers with no remaining rows gone.

---

## 8. Testing
- **Fixtures:** `tests/fixtures/sales/`, synthetic values only. One per known layout (section 4.1), the
  messy cases of section 7, and an unknown layout. Real samples (D8) contribute headings and layout only.
- **Privacy:** (a) every fixture's text cells are replaced by unique random tokens and the test proves none
  appears in `profile()` output or in the request the fake provider receives; (b) after saving fixtures
  that contain emails and phone numbers, none of them occurs anywhere in the bytes of `sales.db`;
  (c) after `delete_customer_names`, no name occurs in the bytes of `sales.db`.
- **Security:** owner isolation on every route; CSRF and same origin on every POST; `no-store`; accounts
  off; new routes are in `PRIVATE_ENDPOINTS` (extend `tests/test_paid_endpoints_closed.py` with the AI
  route).
- **AI:** fake provider only; the network stays blocked; ledger row per state.
- **Engine untouched:** the P&L suites pass unchanged; `books`, `books_import`, `books_store` have no diff.

### Mutation checks (break, confirm a named test fails, restore exactly, re-run)

| ID | Break | Must be caught by |
|---|---|---|
| M1 | `profile()` includes one text cell | privacy test (a) |
| M2 | a contact column is stored | privacy test (b) |
| M3 | the AI suggestion is applied without the checks | "suggestion pre-filled, checks shown" test |
| M4 | `delete_customer_names` leaves `secure_delete` off | privacy test (c) |
| M5 | overlap check skipped | edge case 14 |
| M6 | a blank amount is read as zero | edge case 10 |

---

## 9. Done means
- All new tests pass; the full Python and JS suites pass (apart from tests belonging to unfinished work,
  named in the report).
- Browser run with the stand-in sign-in and synthetic files, at 1280 and 375 widths: upload -> file kind
  -> check -> hard to read -> AI suggestion (fake provider) -> confirm -> overview -> delete names.
- Report: files changed, test results, mutation results, limitations; then **stop**. No commit (this folder
  has no git) and no real Groq call (needs an owner-approved spending ceiling).

## 10. Out of scope
Excel and PDF files; live account connections; the six-area page and per-area analyses; AI advice;
currencies other than USD; merging customers across spelling variants; linking sales to P&L figures;
editing saved rows.

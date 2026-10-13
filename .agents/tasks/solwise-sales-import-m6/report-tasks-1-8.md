# M6 sales import: Tasks 1-8 report (2026-10-11)

Source: `progress.md` in this folder, plus the orchestrator's own checks. The coder stalled after its last full run, so the orchestrator ended it and wrote this report.

## Built (pure layer only; no web changes)
- `src/gambit/sales_import/`: `__init__`, `contracts`, `values`, `contacts`, `reader`, `layouts`, `column_profile`, `ai_suggest`.
- `src/gambit/sales_store/`: `__init__`, `schema_v1.sql`, `store` (sales.db). `src/gambit/insights/sales_overview.py`.
- Tests: `tests/test_sales_{values,contacts,reader,layouts,column_profile,store,overview,ai_suggest}.py`, 8 synthetic fixtures in `tests/fixtures/sales/`.
- Changed: `tests/conftest.py` (sets `GAMBIT_SALES_DB_PATH`; CRLF kept).

## Tests
- 135 new tests (21 values, 33 contacts, 17 reader, 13 layouts, 21 profile, 9 store, 8 overview, 13 AI). Each task failed first with ModuleNotFoundError.
- Full Python suite (21:44): 3,187 passed, 1 skipped (baseline 3,052 + 135). Node: 10 passed (re-run by the orchestrator).
- `books`, `books_import`, `books_store`: 32 files hashed before and after, 0 differences. Secrets scan of the 29 changed files: clean.

## Mutation checks (break, confirm the test fails, restore exactly, re-run green)
- M6 (blank amount read as 0): caught by `test_a_blank_amount_is_left_out_and_never_zero`.
- M1 (samples from every column): caught by `test_only_the_one_heading_row_reaches_the_profile` (all 8 cases).
- M4 (`secure_delete` off): caught by `test_delete_customer_names_removes_them_from_the_file_bytes`.
- M2, M3 and M5 belong to Tasks 10-11.

## Bugs in the plan's code, fixed (each test below failed against the plan's code before the fix)
- Reader: footer and title rows, and negative rows the owner chose to leave out, are now listed and counted (`test_footer_rows_are_left_out_and_listed`, `test_negative_rows_left_out_by_choice_are_counted_and_listed`).
- Profile: a QuickBooks title row ("Sample Cafe LLC", the business name) was taken as the headings and sent to AI, and PAN Suffix card digits were sent as samples (`test_the_heading_row_is_the_real_one_and_titles_never_reach_the_profile`, `test_contact_columns_send_no_samples_even_when_numeric`).
- Store: replacing an upload deleted the old one before saving the new lines, so a returning customer's code changed from 1 to 3. The old upload is now deleted after the insert (`test_replacing_an_upload_keeps_each_customers_code`).
- AI reply parsing: a non-list `columns` or `skip_rows` crashed and left the ledger reservation open, and a boolean index or rows past the end of the file were accepted (`test_a_reply_of_the_wrong_shape_never_leaves_a_reservation_open`, `test_rows_outside_the_file_are_dropped_from_the_suggestion`).
- Overview: the plan's `/` division tripped the existing guard `test_insights_no_float_money` (1 failure in the first full run). It now uses Decimal context division (`test_the_share_with_no_customer_is_an_exact_decimal`).

## Other deviations from the plan
- Store: every connection is closed (`contextlib.closing`); explicit `BEGIN IMMEDIATE` as in books_store; `secure_delete` is checked after it is set; amounts are written with `decimal_text`; INSERTs name their columns; a clear error is raised when no line has a date.
- Overview: added a "discounts" figure (spec 4.3 lists it, the plan's code did not), shown only when the file states discounts.
- AI: the rejected case uses GroqError code `rejected` (what `groq._classify` returns for HTTP 400/401/403), not the plan's `request_failed`; the schema text counts toward the input estimate; 2 plan tests gained ledger assertions.

## Not done
- Clover and Xero layouts, and Task 4 Step 6: no real export samples yet (owner: later, as planned).
- No real Groq call; AI prices still unverified. Tasks 9-12 (web, browser pass, docs incl. M5.2 accepted in `03 Status.md`) go to Claude.
- `progress.md`'s Task 7 line says 7 tests; there are 8 (one was added with the division fix).

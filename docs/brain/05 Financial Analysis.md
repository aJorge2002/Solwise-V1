# Financial analysis (upload -> verified results -> AI explanation)

Signed-in users upload a profit-and-loss CSV at `/financials`. The deterministic engine (`gambit.books`, unchanged) calculates; `gambit.books_store` saves the verified analysis; `gambit.insights` adds rule-based patterns, an evidence-checked AI explanation and the cost ledger. Routes are in `web/financials.py`, listed in `PRIVATE_ENDPOINTS`. Accounts must be on (404 otherwise).

## Flow
upload (CSRF + same-origin, <= 5 MB, content sniffed) -> engine (strict CSV, 5,000 rows) -> blocked? show the problems, save nothing -> else save to `books.db` (owner-scoped) -> optional AI -> `/financials/reports/<id>` dashboard.

## Per-business analyses (M2.2B)
From a business's research page, "Financial analysis" opens `/financials?business_id=<id>`: the same upload and dashboard, saved in the signed-in account's workspace linked to that business (`workspaces.business_ref`, books.db v2). Reads never create the workspace; the first upload does. The id is validated server-side against the live business table, and only the caller's own workspace is ever used, so two accounts can link the same public business to separate private analyses. The standalone `/financials` list and upload are unchanged (they use unlinked workspaces; business-linked reports are tagged "for <business>"). Choosing a business does not prove ownership.

## What the engine needs (shown on the page and in the template)
Long format, one row per line: `period_start, period_end, account, category, amount, currency, unit_scale` (+ optional `subcategory, line_role, accounting_basis, source_id`). USD only. A blank amount is "not provided", never zero: net revenue and net profit need revenue adjustments, other income, other expenses and tax stated, even as `0.00`. Excel/PDF are refused (save as CSV UTF-8).

## AI explanation
- Opt-in every time (unticked box). Sent: calculated money/ratio metrics as short refs (`m12`), rule-based patterns, a list of what is missing, expense-category names. NOT sent: the file, row numbers, line ids, hashes, business name.
- Output is checked (`insights/interpret.py`): every item cites known refs; every figure, percentage and year must match a cited metric/pattern; recommendations and concerns are always "hypothesis"; causal wording is downgraded; links/addresses dropped. If nothing passes, nothing is shown (cost is still recorded).
- Known limit: qualitative statements without numbers (for example "margin fell") are not verified against the data. They stay labelled as hypotheses.
- Model: Groq `openai/gpt-oss-20b`, one request, no retries, output capped at 3,000 tokens.

## Cost control (`insights/ledger.py`, file `ai_usage.db`, separate from gambit.db and books.db)
Worst case is reserved in a `BEGIN IMMEDIATE` transaction before the call, then settled with real tokens (or the reservation if usage is not reported). Limits: per-user daily, per-user total, per-user credits, app daily, app monthly. A timeout keeps its reserved charge; other failures cost nothing and return the credit. Identical report + prompt = saved result, no call. Cost rows outlive reports and hold no content.

| Setting (env) | Default |
|---|---|
| `GAMBIT_AI_USER_DAILY_USD` / `_USER_TOTAL_USD` | 0.10 / 1.00 |
| `GAMBIT_AI_USER_CREDITS` | 20 |
| `GAMBIT_AI_APP_DAILY_USD` / `_APP_MONTHLY_USD` | 2.00 / 20.00 |
| `GAMBIT_AI_PRICE_INPUT_USD_PER_MTOK` / `_OUTPUT_` | 0.075 / 0.30 (third-party figures, NOT verified against Groq; set from your invoice) |
| `GAMBIT_AI_DB_PATH`, `GAMBIT_BOOKS_DB_PATH` | `%LOCALAPPDATA%\Gambit\` |

An invalid value stops startup (`AiConfigurationError`). Operator summary: `AiLedger.summary()` (no UI yet).

## Privacy and retention
Since M5.2 the upload is held in memory for its owner for at most 15 minutes while it is checked (`web/held_uploads.py`), then deleted when the analysis is saved, on cancel, on a newer upload, at expiry or on restart. It is never written to disk, so "Delete original file only" changes nothing and says so. "Delete report and analysis" removes the analysis, evidence and AI explanation. Cost rows are kept (no financial content). Sessions are in memory: see 03 Status for production blockers. `secure_delete` is not complete erasure (see books_store README).

## Real-provider smoke test (not yet run)
`python -m gambit.insights.smoke --max-usd 0.01 --approve-spend` makes at most one real request on the bundled synthetic statement, under the ledger's ceiling. Needs `GROQ_API_KEY`. Refuses without both flags.

# Next step for Codex: remove refund double counting

Continue the same local Solwise checkout: `C:\Users\ajorg\Solwise V2`, branch `feat/sol-everywhere-dashboard`, base HEAD `bd9c064`, with preserved uncommitted work from Claude's intake survey and Codex's chat/calculation/Sol continuation. Read current `git status` and the latest handoffs first. Do not reset or overwrite other work.

## Completed in the preceding slice

Codex added a synthetic regression proving rows whose explicitly mapped `Status` is `Failed` or `Declined` were counted as sales. The focused test failed before the fix (source rows `[2, 3, 4]` all included). `src/gambit/sales_import/reader.py` now excludes those status values and reports a `failed_payment` problem with source row numbers; the corrected regression passes. `tests/test_sales_reader.py`: **20 passed** on Python 3.13.15. No schema, dependency, provider or production changes.

## One next slice only

Reproduce and fix the survey's refund-amount double counting for a fully refunded order/payment in Shopify, WooCommerce and Stripe. The synthetic survey states expected net sales are Shopify **112.60**, WooCommerce **104.36**, Stripe **370.00** after subtracting explicit refunds once and excluding failed/declined payments. Inspect exact synthetic rows and manual column mappings in `scripts/intake_survey.py` and `docs/accuracy/intake-survey.md` before coding. These are reconstructed, not vendor-authentic exports.

Start test-first with cases that distinguish: (a) gross order amount plus explicit full/partial refund amount; (b) an amount column already net of refund; (c) a yes/no refund marker without a numeric refund amount; (d) duplicate/multi-line order rows; and (e) failed payment. Do not assume that a `refunded` status means the amount field itself is a negative refund. Determine from the selected column's meaning and amount/refund columns, then represent source and refund exactly once. Keep unknown/ambiguous semantics visible and blocking. Preserve row-level provenance. Avoid adding vendor layouts from memory; the survey warns these are reconstructed.

Use the repository's test-first workflow and only touch the narrow files needed for this refund slice. Run its focused tests on Python 3.13.15 and report the red/green evidence. Ask the independent reviewer/other agent to review the semantics and edge cases before the next slice; append that feedback and next task to BUSINESS-THREAD and community handoffs. No full-suite rerun unless the change reveals a relevant risk. No schema or books engine redesign, genuine vendor/customer files, paid provider calls, commit, push or deployment.

After this one slice, stop and return to Codex for review before proceeding. Keep launch readiness open until the survey failures are reproduced, fixed and independently keyed through save/reopen.

Signed: Codex — GPT-6.

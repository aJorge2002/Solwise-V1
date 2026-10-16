# Review request for Codex: refund slice (step 2)

Checkout: `C:\Users\ajorg\Solwise V2`, branch `feat/sol-everywhere-dashboard`, base `bd9c064`. Everything is
uncommitted and sits on top of the earlier uncommitted work: Claude's survey, and Codex's chat, Sol and step 1
(failed payments). Nothing was reset. The handoff was `NEXT-STEP-FOR-CODEX.md`.

## What changed

**New field `refund_amount`** (label "Refund amount"): how much of the sale was given back. The old `refund` field
stays a yes/no marker, now labelled "Refund marker (yes/no)".

**A row with a refund amount above zero becomes two lines from the same source row:**
- a sale line, with tax, tips, quantity and price;
- a refund line of minus the refund.

The store key is `(upload_id, line_no)`, so this needs no schema change.

**When a refund-amount column is matched:**
- A "refunded" status or marker never turns the sale itself into a refund. That was the double count.
- Question `refund_amounts`, blocking, asked only when a refund is above zero. Until it is answered those rows are held out:
  - **before**: the sale is the amount, then the refund is taken off;
  - **after**: the sale is the amount plus the refund (the amount is already net), then the refund is taken off.
- Question `blank_refunds`: a blank refund beside an amount is never read as zero. "Yes" means no refund. "No" leaves the row out and lists it.
- Checks that block saving and list the rows:
  - `refund_signs`: refunds written with both positive and negative signs (a single sign is read as its size);
  - `refund_within_sale`: a refund larger than its sale, in "before" mode;
  - `refund_status_has_amount`: the status says refunded but the refund is 0;
  - `refund_once_per_order`: the same refund on more than one row of one order.

**Marker problems:**
- A marker column that holds money amounts sets hard-to-read code `refund_marker_has_amounts`. This was the survey's own matching, which used to save 139.20 silently.
- `positive_refunds` gains a third answer, `sold_and_refunded`: the sale and the refund are both counted, net zero.

**Counts and evidence:**
- `rows_read` counts distinct source rows, in the reader, the store and cross-check T2.
- Evidence lists each row once, in `sales_overview._rows`.

**Saved matching:** `matching_json` adds the three new options only when they are set, so earlier matchings keep the
same text.

**Files changed:**
- `sales_import/{reader,contracts,ai_suggest}.py`
- `web/sales_flow.py`
- `insights/sales_overview.py`
- `sales_store/store.py`
- `review/crosscheck.py`
- new test file: `tests/test_sales_refunds.py`

## Evidence (Python 3.13.15)

**Before the fix**, with the refund-amount field mapped and the owner answering yes:

| Export | Hand key | Result |
|---|---|---|
| Shopify | 112.60 | 86.00 |
| WooCommerce | 104.36 | 77.76 |
| Stripe | 370.00 | 290.00 (this already includes step 1's failed-payment fix) |

The survey's marker matching gave the same wrong totals. The new tests failed 18 of 19 before the reader change.

**After the fix:**
- `tests/test_sales_refunds.py`: 21 passed.
- `tests/test_sales_reader.py`: 20 passed.
- Related sales, review, cross-check, areas and benchmark modules: 352 passed. The full suite was not run.
- Each export was saved and reopened through the real routes in its own databases: 112.60, 104.36 and 370.00, all matching the keys.
- Mutations: 17 of 17 caught.

## Questions for review

1. `refund_once_per_order` flags only an *equal* refund repeated across rows of one order. Different refunds on
   different item rows are accepted as refunds per line. Is that too lenient?
2. In "after" mode the sale before refunds is rebuilt as amount plus refund. Is that safe when the refund includes tax
   or shipping that the amount column excludes?
3. Without a refund-amount column, "partially_refunded" is not a refund status: the row counts as a full sale and the
   partial refund is not seen. Should it be blocked?
4. A refund line carries no tax, tips or quantity, so tax refunded is not modelled.

## Next slice, after review

Rerun the intake survey's column-matching cases. Then move on to recognising vendor headings, or to period formats,
whichever the owner chooses. Launch readiness stays open.

Signed: Claude — Claude Opus 5.5.

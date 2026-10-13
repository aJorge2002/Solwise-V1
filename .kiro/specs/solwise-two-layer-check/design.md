# Two-layer check and multi-file upload (design, 2026-10-13) - NOT BUILT, awaiting the owner's approval

## What the owner asked for
- Several files in one upload.
- Every accepted file, whatever its type (P&L, sales, balance sheet; CSV, Excel, PDF), goes through TWO checks: **layer 1**
  Python (what exists today) and **layer 2** an AI pass over what Python produced. "If we accept it, it goes through two checks."
- Decisions made (2026-10-13): the AI sees **Python's results plus the matching source rows, masked**; on disagreement the file is
  **blocked until the owner decides**; several files make **one batch page, each file checked and saved separately**.

## Rules that change (recorded in 02 Decisions.md when approved)
- Today only PDF text may go to AI. New: for every accepted file, a masked view may go to Groq after one tick per batch.
  Masked = emails, phones, street addresses, card numbers replaced ([email] [phone] [address] [card]); sales customer names and
  any other free-text name column replaced by [name]. Uploaded bytes and unmasked cells never leave the machine.
- Unchanged: AI never decides. It may only raise a concern; Python's figures are never edited by AI; paid calls only on a click;
  ledger reserve/settle, one request per file, no retry; owner-scoped; nothing stored except the result.

## Flow (one pipeline for every file; existing flows are wrapped, not rewritten)
1. **Upload** (the form takes up to 5 files, 20 MB each, 40 MB total). Each file is sniffed by its bytes and routed:
   P&L / sales / balance sheet / PDF / refused (the existing refusal list and "What you can do" text per file).
2. **Layer 1, Python** per file: today's importers and engines, unchanged, plus new cross-checks that need no AI
   (see "Layer 1 additions").
3. **Batch page** (`/financials/batch/<id>`): one row per file: name, kind, layer 1 status, layer 2 status, open questions.
   Totals the credits layer 2 will use (1 per file; PDFs also 2 for reading) and shows the one tick:
   "Send a masked view of each file to Groq for a second check". No tick, no call.
4. **Layer 2, AI second check** per file after layer 1 is ready (`review/ai_review.py`): one metered request per file. Input is a
   compact JSON the code builds: the file kind, Python's figures each with an id and its source rows (masked cell text),
   the checks that passed or failed, counts, and for large files a deterministic sample (first 30, last 30 and 60 rows chosen by a
   seed from the file hash) with a plain "checked a sample of N of M rows" shown to the owner.
   Output: `{verdict: agrees|concerns, concerns: [{ref, kind, explanation}]}`; `kind` from a closed list
   (misread_amount, wrong_column, wrong_period, wrong_sign, missing_row, duplicate_row, other). Code drops any concern whose `ref`
   is not a figure or row it sent; the explanation is dropped if it contains a number it was not given.
5. **Disagreement blocks.** Each open concern shows Python's value, the source row and the AI's words. The owner chooses per
   concern: *Python is right* (kept with the report, with who decided and when), *fix it* (change the column, unit or answer;
   layer 1 and layer 2 re-run on one more credit), or cancel the file. Saving is disabled while any concern is open.
6. **Save** needs: layer 1 ready, layer 2 done with no open concern, owner confirms. The saved report records both layers'
   outcome ("Checked by Python and by AI; 0 concerns" or "2 concerns, accepted by you").

## If AI is unavailable (decision D-A)
Recommended: if the server has no AI key, or the allowance is used, the file waits (held 15 minutes) and the page says why; it can be
saved only as **"Python check only"**, a label stored on the report and shown on its page. Strict alternative: cannot save at all.

## Layer 1 additions (Python, no AI) so the two layers are genuinely independent
Re-derive every headline figure from the source rows by a second code path and compare (sum of lines = total, periods in order,
balance equation, no duplicated rows across files in a batch, same period uploaded twice in a batch flagged), and re-read each
PDF figure from its cited line. Disagreement between these two Python paths blocks exactly like an AI concern.

## Cost and limits
Layer 2 = 1 credit per file from the shared allowance of 20 (PDF: 2 to read + 1 to review). Batch of 5 shows its total before the
tick; if the allowance cannot cover it, the batch page says which files can be checked. Real Groq cost per file is a fraction of
a cent (about 3k input tokens).

## Files
New `src/gambit/review/{facts.py, mask_rows.py, ai_review.py, verdict.py}`, `web/batch_flow.py`, templates `batch.html`,
`_review_panel.html`. Touches `web/financials.py` (multi-file upload, dispatch, save gate), the three check templates, the held
store (`review` and `concerns` fields), the privacy page, `/files` page. No new dependency, no new database (the saved report
gains a small `checks` block in its existing JSON).

## Risks and guards
- Layer 2 flags too much -> concern kinds are closed, each needs a valid ref; the owner can accept Python in one click.
- A sample hides an error in an unsent row -> stated plainly; Python layer 1 still checks every row.
- Customer or personal text leaks -> masking applied before any call, preview of exactly what is sent, test that fixtures'
  names and emails never appear in a prompt.
- Cost surprise -> total shown before the tick, per-batch cap of 5 files, ledger limits.

## Decisions needed
- **D-A** AI unavailable: allow "Python check only" labelled (recommended) or refuse to save.
- **D-B** Limits: 5 files per batch, 40 MB total, 1 credit per file for layer 2.
- **D-C** Record the privacy-rule change above in 02 Decisions.md and the privacy page.
- **D-D** A real Groq test of at most 3 calls on synthetic files (separate yes).

## Build order (each slice ends with tests, mutation checks, browser pass at 1280 and 375, then a stop)
R1 layer-1 additions + facts/mask builders (offline) -> R2 AI review + verdict validation + ledger -> R3 per-file panel and the
save gate on the existing three check pages -> R4 multi-file upload and batch page -> R5 privacy page, /files page, notes, full
suites. Mutations: skip masking; let AI edit a figure; save with an open concern; call the model on GET or without the tick;
accept a concern with an unknown ref; drop the owner filter; double-charge a re-run.

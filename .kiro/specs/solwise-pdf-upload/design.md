# PDF upload (design, 2026-10-13) - NOT BUILT, awaiting the owner's approval of D-P1 to D-P4

Owner's choice (2026-10-13): **text PDFs, with AI reading the extracted text.** This knowingly changes the standing rule
"never send an uploaded file to AI" for PDFs only. Everything else keeps the rule.

## Scope
- Documents: **profit and loss** and **balance sheet** PDFs that have a text layer. Sales PDFs are refused (too many rows to
  read safely; they stay CSV/Excel). Scanned or image PDFs are refused with a plain reason (no OCR in this slice).
- Limits: 10 MB, 20 pages, encrypted PDFs refused, text over a size cap refused ("too long: upload the pages you need").

## Flow (every step visible to the owner, nothing automatic)
1. **Upload** (same form). PDF recognised from its bytes (`%PDF`), held in memory like any file (15 min, owner-only).
2. **Extract text, offline** (`pdf_import/extract.py`, new dependency D-P1). Keep page and line numbers. No network.
3. **Say what will be sent.** A new check-page state shows the extracted text with emails, phone numbers, street addresses and
   card digits already masked (the same masking as sales uploads), a plain list of what goes to Groq, the cost cap, and one
   tick "Send this text to Groq, an AI provider, to read the figures". Nothing is sent without the tick.
4. **One metered request** (`pdf_import/ai_read.py`): reserve the worst case in the ledger, one request, no retry, 2 credits.
   The model returns rows only: `{label, period or as_at date, amount_text, page, line}` plus the document kind.
5. **Verify in code, never trust** (`pdf_import/verify.py`). A row survives only if its label AND its amount text appear
   word for word on the cited page and line of the extracted text; no amount is computed, converted or filled in. Rows that fail
   are dropped and listed ("not found in the PDF"). A missing amount is never zero.
6. **Rebuild a CSV grid of strings** from the verified rows and feed the EXISTING readers (`books_import` for a P&L,
   `balance.api.analyze_balance_sheet` for a balance sheet). They run their own checks: stated totals must reconcile with the
   detail, units/currency/date questions are asked, nothing is solved from an equation.
7. **Check page as usual**, plus a banner "Read from a PDF by AI; every figure was found in the text at the page and line
   shown", with page/line beside each figure. The owner confirms before anything is saved. Saved reports keep the page/line
   refs, never the PDF.

## Rules kept
- Evidence or nothing: AI reads, code verifies, readers reconcile, the owner confirms. A failed check blocks, it does not warn.
- Paid call only on a click with a tick; GET and refresh never call the model. Ledger reserve/settle as for every paid call.
- PDF bytes are never stored; extracted text lives only in the held record (15 min) and is not logged.
- Private: new routes in `PRIVATE_ENDPOINTS`, owner-scoped, CSRF, same-origin, no-store, other owners get 404.
- Privacy page gets the new line: "For a PDF, the text of the PDF (with emails, phone numbers, addresses and card digits
  masked) is sent to Groq after you tick the box. Your PDF file is never kept."

## New files
`src/gambit/pdf_import/{extract.py, mask.py, ai_read.py, verify.py, grid.py}`, `web/pdf_flow.py`, templates
`check_pdf.html`, tests `test_pdf_extract/mask/verify/ai_read/web.py` with hand-built text PDFs (no real customer files).
Touches: `web/financials.py` (upload recognises `%PDF`), `check_upload` (PDF no longer refused when allowed), privacy page.

## Risks (and the guard for each)
- Table order lost in extraction -> rows must carry page+line and pass the verify step; totals must reconcile or it is blocked.
- AI puts a figure under the wrong label -> label and amount must co-occur on the same cited line; stated totals catch the rest;
  the owner sees every row with its source before saving.
- Sensitive text leaves the machine -> masking, preview of exactly what is sent, per-upload tick, privacy page, cap on size.
- Scanned PDF -> refused plainly; OCR is a separate decision.

## Decisions needed
- **D-P1** Add one dependency for text extraction. Recommended: `pypdf` (pure Python, BSD, no network, no native code),
  pinned to an exact version. Alternatives: `pdftotext` (external program, not on every PC), `pdfminer.six` (heavier).
- **D-P2** Record the rule change in `02 Decisions.md`: for PDFs only, masked extracted text may be sent to Groq after a
  per-upload tick and preview. Everything else stays "never send an uploaded file".
- **D-P3** Limits 10 MB, 20 pages, 2 credits per PDF (shared 20-credit allowance). Approve or change.
- **D-P4** A real Groq test of at most 3 calls on synthetic PDFs (separate yes, as before).

## Build order (each ends with tests, mutation checks, browser pass, then a stop)
P1 extract + mask + verify (offline, no AI) -> P2 AI read + ledger -> P3 web flow and check page -> P4 privacy page, notes,
full suites. Mutations to include: skip the verify step; accept an amount not on the cited line; treat a blank as zero; send
unmasked text; call the model on GET; skip the consent tick; drop the owner filter.

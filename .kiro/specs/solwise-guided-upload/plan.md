# Guided upload: no dead ends, AI help when stuck (plan, 2026-10-13)

Status: G1-G4 BUILT 2026-10-13 (D1-D3 approved as recommended). D4 (real Groq run for G3) not yet approved.

## What the owner saw (local test server, 2026-10-13)
1. **Balance sheet**: now named ("This looks like a balance sheet") but still cannot be read. It is a dead end.
2. **Sales file stuck before "Looks right, analyse"**: the button is grey, the only reason ("Match the columns first: needs the date
   and the amount") is at the very bottom, far from the controls that fix it. The page above it shows three separate blocks
   ("This file is hard to read", "What kind of sales file is this? (required)", the column table) with no order.
   Also "AI suggestions are not available" (test server had no Groq key; a real server does, but a person who sees this has no help).
3. A silent reload on an empty "Save answers" (fixed 2026-10-13, regression test added).

## Root causes
- The check page shows every problem at once but never says **what to do first** or **what is left**. Reasons for the disabled
  button are a footnote, not a checklist.
- Refusals name what is wrong but offer no way forward except "upload something else".
- AI help exists only for one narrow job (column suggestion, `sales_import/ai_suggest.py`) and is hidden when unavailable.

## Plan (4 slices; each is test-first, mutation-checked, browser-checked at 1280 and 375, then stop for approval)

### G1. One "what's left" checklist at the top of both check pages (no AI, no new storage)
- A short ordered list above everything: "1. Say what kind of sales file this is (open) · 2. Match the date column (open) · 3. Match
  the amount column (open) · 4. Analyse". Each open item links to its control; done items show a tick.
- The disabled "Looks right, analyse" button repeats the first open item, next to the button, not only at the bottom.
- Built from data the pages already compute (`reasons`, `questions`, `blockers`). Files: `web/sales_flow.py`, `web/check_view.py`,
  `templates/check_sales.html`, `templates/check.html`, `static/financials.css`. Pure view-model function, unit-tested.
- Auto-pick the obvious: if a per-row sale-date column is matched and the owner has not been asked anything else, pre-select
  "One row per sale" but leave it visible and changeable (never silent).

### G2. Every refusal has a next step
- Replace "upload something else" with a short "What you can do" list: the template download, the supported kinds, and the **Ask for
  help** button (G3). Applies to: balance sheet, PDF/.xls/.ods, unknown layout, "hard to read", pipeline/contacts/stock files.
- Balance sheet specifically: say plainly it is not supported yet, offer "Notify me when balance sheets are supported" only if the
  owner wants it (no new storage in this slice; see D1).

### G3. "Ask for help" (AI) on every check page and refusal
- A plain form button (no new JavaScript, same pattern as the report chat): consent tick once, one credit from the shared 20-credit
  allowance, one request, no retry, through the ledger (`insights/metering.py`), HTTP 429 -> "busy, try again in a minute".
- It answers only from a **fixed fact sheet built in code**: file kind guess, the checklist from G1, heading names of the columns
  (never cell values, never customer names, never the file), the refusal code. The AI explains in plain words and picks from a closed
  list of next steps (match a column, change kind, upload another file type, download template). Anything else = fixed refusal text.
- It may *suggest* a column match (existing `ai_suggest.py`); the owner still confirms, the engine's own checks still decide.
- If AI is off or the allowance is used: show the G1 checklist and say why help is unavailable ("AI help is switched off" or
  "20 of 20 used"), never a bare "not available".
- Spec/design follows `.kiro/specs/solwise-ai-chat/design.md`; mutations: AI cannot change an answer, cannot see cells, cannot name a
  next step outside the list.

### G4. Balance sheets (BS-2, from `.kiro/specs/solwise-balance-sheet/`)
- Wire the finished BS-1 engine: upload kind on the check page, `balance.db` storage (new storage: needs the owner's go), report
  page with the figures the key checks, glossary, privacy line. Until G4 ships, G2 is the honest message.
- Same guided checklist (G1) and help (G3) apply, so the three upload kinds feel the same.

## Order and size
G1 -> G2 -> G3 -> G4. G1 and G2 are small and need no decisions. G3 needs D2/D3. G4 needs D1. Full suites after each slice.

## Decisions for the owner
- **D1** Go for BS-2 now (new `balance.db`, per the stop-and-ask rule)? Recommended: yes, after G1-G3.
- **D2** AI help sends only the fact sheet above (heading names, counts, refusal code). Approve? Recommended: yes.
- **D3** AI help shares the 20-credit allowance with chat and explanations (1 credit each)? Recommended: yes.
- **D4** Any real Groq run for G3 (max 3 calls) is a separate yes, as with the chat.

## Out of scope
Renaming, hosting, publishing on solwise.org, new file formats (.txt, PDF), Clover/Xero sales layouts without real samples.

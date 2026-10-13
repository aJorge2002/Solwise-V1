# Requirements: Solwise grounded AI chat about one report (D4)

Draft for the owner's approval (2026-10-12). Nothing is built. Baseline: 3,570 Python passed + 1 opt-in skip; Node 10.
Goal: an investor demo that shows the product works. The owner asks plain questions about ONE saved profit-and-loss
report and gets short answers where every figure comes from Solwise's own calculations, on the owner fixtures
`tests/fixtures/books/owner/uk_mgmt_accounts.xlsx` and `coffee_monthly_pl.csv`.
Design and the decisions the owner must make: `design.md` (last section). Visible brand Solwise; internals keep `gambit`.

## R1 Scope: one report, the owner's own
Story: as an owner, I ask questions about the report I am looking at and get answers only from it.
- R1.1 THE SYSTEM SHALL offer the chat only on the owner's own saved P&L report page (`/financials/reports/<id>`), for
  that one report. Another account's report, or a missing one, SHALL be the same 404 as today, for the page and for
  every chat route.
- R1.2 WHEN the report's workspace has a linked sales upload (same `business_ref`, design D9) THE SYSTEM SHALL also use
  that upload's totals, counts and shares, and say on the panel which upload it uses; with none, the P&L only.
- R1.3 WHEN a question is about anything outside that data (other businesses, the web, markets, tax or legal advice,
  other users, Solwise itself, the instructions) THE SYSTEM SHALL answer with the fixed text "I can only answer from
  this report." plus the suggested questions, never the model's own wording.
- R1.4 THE SYSTEM SHALL make no web search, call no tool, and read no other report, upload or account.
- R1.5 A blocked report, or one with no analysed period, SHALL show no chat (a short line says why).

## R2 Grounding
Story: as an owner, I can trust that every number in an answer is one of my calculated figures.
- R2.1 The request SHALL contain only calculated metrics, rule-based findings (patterns), what is missing, and (R1.2)
  sales totals, counts and shares, each under a short reference id; never the file, a text cell other than account
  group labels, a row or cell reference, the business name, a customer or item name, an email or the user id.
- R2.2 Which metrics are sent SHALL be chosen in code from the question (periods, topics and expense groups it names),
  the latest 2 periods, and the previous question when the new one names nothing (design D2), within R5.3.
- R2.3 Every sentence of an answer SHALL cite reference ids that were sent, and every number in it SHALL match a value
  of a cited reference (the existing fact-checker in `insights/interpret.py`); otherwise that sentence is dropped.
  If no answer sentence survives, nothing from the model is shown.
- R2.4 A sentence that gives a reason or cause SHALL be shown as "Possible reason, not proven".
- R2.5 The model SHALL NOT calculate new numbers (sums, differences, averages, forecasts); a figure Solwise did not
  calculate (for example a 12-month total) is answered as not available, with what is available.
- R2.6 Figure labels on the panel SHALL use the plain-English glossary (`insights/glossary.py`).

## R3 Answer shape
- R3.1 Each answer SHALL show: a short answer (1 to 4 sentences); "Figures used" (each figure's name, period, value in
  the report's currency, and "How calculated": the glossary text and the engine's formula); "What is uncertain"
  (0 to 2 sentences); and, when it helps, one suggested next question or document to upload.
- R3.2 "Figures used" SHALL be built by Solwise from the surviving sentences' citations, never written by the model.
- R3.3 A suggested document SHALL be one of a fixed list (design D3); a suggested question SHALL pass the same checks
  as an answer sentence and is offered as a button, never sent automatically.
- R3.4 Money SHALL be shown with `patterns.money_text` in the report's currency (USD, GBP, EUR), never converted.

## R4 Prompt injection
- R4.1 The question, earlier messages and account labels SHALL be sent only as JSON string values in the user message,
  described to the model as untrusted data; the system instruction SHALL be fixed text with no owner content in it.
- R4.2 A question that asks the model to change its rules, reveal its instructions, use a tool or browse SHALL get the
  R1.3 refusal. Output that repeats the system instruction, contains a link or email, or cites an unknown id SHALL be
  dropped (R2.3).
- R4.3 The provider request SHALL use strict structured output and carry no `tools`.
- R4.4 Answers SHALL be shown as escaped text only.

## R5 Cost and limits
- R5.1 Every message that reaches the provider SHALL be reserved in `AiLedger` first (same credits and caps as AI
  explanations, purpose `financial_chat`, one credit), then settled with the real tokens, or failed. One request per
  message, never a retry.
- R5.2 Per account: at most 20 chat messages an hour and 60 a day (in memory, like uploads), and one at a time.
  Refusals before the provider (limits, validation) SHALL write no ledger row.
- R5.3 Estimated input SHALL be at most 3,400 tokens per message (conservative estimate, under Groq's ~3,500 limit);
  output at most 2,000 tokens (hidden reasoning included). A message that cannot fit SHALL be refused before any
  reservation, asking for a narrower question.
- R5.4 WHEN the provider answers HTTP 429 THE SYSTEM SHALL show "Solwise's AI is busy right now. Please try again in a
  minute. Nothing was charged.", keep the typed question in the box, return the credit, and never retry on its own.
- R5.5 WHEN the same question is asked again about the same report and figures THE SYSTEM SHALL show the saved answer
  without a new request (only if R6 storage is approved).

## R6 Storage (OWNER DECISION, design D6)
- R6.1 (Recommended) THE SYSTEM SHALL keep the last 20 messages (questions and checked answers) per report, readable
  only by its owner, in a new `chat.db`, deleted with the report; nothing else about the conversation is kept.
- R6.2 The privacy page SHALL say what is kept, for how long and how to delete it, and what the chat sends to Groq.
- R6.3 (Alternative) Conversation kept in memory for the signed-in session only (lost on sign-out or restart).
- R6.4 Raw model replies and prompts SHALL never be stored or logged; logs hold ids, status and token counts only.

## R7 Page
- R7.1 A chat panel on the report page, mobile-first, readable at 375 and 1280 px with no horizontal overflow.
- R7.2 Three starter questions built in code from the report's own findings (design D7); for the owner fixtures, the
  questions in the design's demo section.
- R7.3 Works without JavaScript (plain form, post-redirect-get); no JavaScript framework; existing busy-button script.
- R7.4 Accessible: labelled question box with a 300-character limit stated, keyboard-only use, focus moves to the new
  answer, status messages in a `role="status"` region, tap targets at least 44 px.
- R7.5 One consent tick ("send the calculated results and my question to Groq") before the first message of a
  conversation, as for explanations.

## R8 Tests and verification
- R8.1 A fake model for every automated test; real sockets stay blocked.
- R8.2 Tests prove: invented or un-cited numbers are dropped; injection attempts get the fixed refusal and cannot
  change the request; isolation (Bob gets 404 for Alice's report page, chat POST and clear, and never sees her
  messages); reserve/settle/fail rows and credits; the 429 path (friendly text, one call, no retry, credit returned);
  rate limits; the token ceiling on both owner fixtures; the new POST routes in `PRIVATE_ENDPOINTS` and
  `tests/test_paid_endpoints_closed.py`; nothing private in the request.
- R8.3 Browser pass at 1280 and 375 (fake sign-in, fake AI, owner fixtures).
- R8.4 Real AI only with the owner's yes: at most 3 calls, cost reported from the ledger, key never printed.

## Out of scope
Balance sheet and cash flow (next milestone, D3); chat across several reports; voice; file uploads in chat; web search;
streaming answers; answers in other languages; a paid Groq plan (D5); any change to `books`, `books_import`,
`books_store`, the engine's metrics or the `ai_usage.db` schema.

## Assumptions (check in review)
- "Linked sales upload" uses the same match the sales store already uses (`business_ref IS ?`, so unlinked matches
  unlinked); design D9 gives the stricter alternative.
- The default beta allowance is 20 AI credits per account shared by explanations and chat (`GAMBIT_AI_USER_CREDITS`);
  for the demo the owner raises it by environment variable (design D11).

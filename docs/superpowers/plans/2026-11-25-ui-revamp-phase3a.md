# UI revamp phase 3a: Answer (plan)

Spec: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md`, sections 8.6, 10 ("Stop it scope", the
`agency_message_stop` row of the input table), 13, 14, 16 (3a), R20, R24, R25. Phases 1 and 2 rulings still bind.
Worktree `.worktrees/ui-revamp-phase3a`, branch `ui-revamp/phase3a`, base `33c59a0`. Ledger
`.superpowers/sdd/2026-11-25-ui-revamp-phase3a/progress.md`.

Global: no new dependency; every route, endpoint name and permission kept (one new endpoint, `agency_message_stop`,
already named in spec 5 and whitelisted by phase 2); TDD; copy in plain words, no dashes, US English; R20 for old copy
asserted by tests (one ledger line each); never run the app outside pytest.

## Task 3a.1: `MessagingService.stop_waiting`

Files: `src/gambit/messaging/service.py`; tests `tests/test_ui_answer.py`.

`stop_waiting(actor, agency_id, client_id, message_id) -> None`: under `crm._run(..., "message.send", client_id=...)`
find the outbox row with this `message_id`, `kind = 'message'`, this client and agency (else `NotFound`); `UPDATE outbox
SET status = 'cancelled', error = 'stopped by a member' WHERE id = ? AND status = 'queued'`; no row changed raises
`Invalid("Too late. It already went out.")`; else `UPDATE messages SET status = 'cancelled' WHERE id = ? AND status =
'queued'` and an activity line "Text stopped" or "Email stopped" (actor is the member).

Tests: a queued automatic text is stopped (outbox and message cancelled, activity line, the worker sends nothing);
a sent row refuses with "Too late. It already went out."; another client's message id is NotFound; staff
(`message.send`) may stop; a member without `message.send` is refused.

## Task 3a.2: route `agency_message_stop`

Files: `src/gambit/web/messaging_routes.py`; tests in `tests/test_ui_answer.py`.

POST `/agency/c/<id>/inbox/<conv>/messages/<msg>/stop`, guarded. The message must belong to this conversation (else
404). Success notice "Stopped. It will not go."; refused notice "Too late. It already went out." and
`log.info("Stop refused for message %s", id)`; back to the conversation. Another agency: 404.

## Task 3a.3: `today.waiting` and the Answer page (`inbox.html`)

Files: `src/gambit/crm/today.py` (`waiting(crm, actor, agency_id, client_id, limit=20)`), `messaging_routes.py`
(`agency_inbox` passes `waiting`), `inbox.html` rewritten with the `_ui.html` macros; tests `tests/test_ui_answer.py`,
`tests/test_crm_today.py`.

`waiting` returns conversations of this client whose contact is waiting (the Answer tile rule: unread, a waiting Sol
suggestion, or a waiting agent draft), newest first, each with the contact's name, `preview`, `last_message_at` and
flags `sol`, `agent`, `unread` (requires `message.read`).

Page: h1 "Answer"; filter links All, Unread, Texts, Emails, Calls (`aria-current="page"` on the chosen one; Calls is
`channel=call`); card "Waiting for you" (rows with pills "Sol wrote", "Agent draft", "New"; button "Answer" to the
conversation `#draft` when a draft waits, else `#reply`); card "Everyone" (the existing list, same paging "Older");
empty lines "Nobody is waiting." and "No conversations yet. Texts, emails and calls from customers land here."
Main choices at most 5 (spec 13 says 3).

## Task 3a.4: conversation (`conversation.html`)

Files: `messaging_routes.py` (`agency_conversation` adds `waiting_ids` = message id to local "8:00 am" words for
queued `kind='message'` outbox rows of this conversation with `send_after` 60 seconds or more away; `draft` = Sol's
first suggestion else the oldest agent draft; `more_drafts` = the count of the others), `conversation.html` rewritten;
tests `tests/test_ui_answer.py`.

- Thread: one list; each message row shows when, channel, status; a waiting row shows "Waiting to send until 8:00 am"
  and a "Stop it" button (form to `agency_message_stop`). "Contact details" link kept.
- One draft card `id="draft"`: Sol: heading "Sol wrote this reply", the same form fields to `agency_sol_suggestion`,
  buttons "Send to Ann" (`op=send`) and "Skip" (`op=dismiss`); agent: "Your agent wrote this", same fields to
  `agency_ai_agents`, buttons "Send to Ann" (`op=send`) and "Skip" (`op=skip`). Line "N more drafts after this one"
  (1: "1 more draft after this one").
- Reply `id="reply"`: one form, channel radios for the channels whose option is `None` in the order Chat, Text, Email
  (first checked), "Subject (for email)", label "Write to Ann", button "Send to Ann"; the same `channel`, `subject`,
  `body` fields; a line per unavailable channel as today. No channel available: no form.
- Main choices 4 at most.

## Task 3a.5: Calls page and legacy class pin

Files: `calls.html` rewritten with `ui-` classes (filter links All, Missed, Answered, Recorded on the existing `show`
argument; a list of rows instead of the table); `tests/test_ui_templates.py` (`MIGRATED` gains `agency/inbox.html`,
`agency/conversation.html`, `agency/calls.html`); `tests/test_ui_links.py` gains a test pinning the legacy classes
(`ag-*`, `wk-*`, `ms-*`, `pill*`, app.css set) still used by agency templates: the set may only shrink, and none of the
three migrated templates uses one.

## Task 3a.6: click path 1 and the end

Update `test_ui_click_paths.py` path 1 to the new words ("Send to Zed"), add path 1 with a Sol draft ("Send to ...")
from the conversation, add a Stop it path (agent send held for the morning: thread row "Stop it", 1 press). R20 lines for
`test_ai_replies_web.py` ("Sol suggests" -> "Sol wrote this reply"). Screens for Answer and a conversation; full suite;
one independent review; one fix pass; owner OK before commit and deploy.

## Rulings at plan time
- The agent send notice with the notice action "Stop it" (spec 10, row "Send an agent's draft") waits for phase 4's
  `send_draft` return value; in 3a the held message shows in the thread with "Waiting to send until ..." and Stop it,
  which meets R24 ("the page says when it will go and offers Stop it"). Cost if wrong: one extra press to stop.
- R20 applies to tests outside the revamp; the revamp's own `test_ui_*` tests follow the spec copy as it lands.

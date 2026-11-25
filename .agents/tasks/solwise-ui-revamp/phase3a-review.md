# Phase 3a review: Answer, conversation, Calls, Stop it (2026-11-25)

Reviewer: independent senior review, read only. Package: `.superpowers/sdd/2026-11-25-ui-revamp-phase3a/phase3a-review.diff`
(33c59a0 to tree 966b508), checked against the live worktree `.worktrees/ui-revamp-phase3a`, the plan, spec 8.6, 10, 11,
13, 14, 16, R20, R24, R25, R27 and the ledger. Paths below are relative to the worktree.

Counts: Critical 0, Important 4, Minor 12.

## What holds up (checked, no finding)

- Stop it permission: `stop_waiting` runs under `crm._run(..., "message.send", client_id=...)`; every member role
  with `message.read` also has `message.send` (`crm/access.py:25-40`), and staff have it, so staff may stop
  (`test_staff_may_stop`).
- Stop it scope: the select filters `message_id`, `kind = 'message'`, `client_id` and `agency_id = p.agency_id`
  (`messaging/service.py:207-219`). One outbox row per message (insert only in `_queue`; retries reuse the row).
- The race: `outbox.claim_due` is one `UPDATE ... WHERE status = 'queued'` (`messaging/outbox.py:51-54`), and the stop
  is `UPDATE ... WHERE id = ? AND status = 'queued'` inside `_run`'s write transaction. Exactly one wins. Correct.
- Route: `get_conversation(mark_read=False)` gives 404 for another client or agency; the message is checked against
  the conversation and client; `guarded` turns NotFound/Forbidden into 404 and runs `post_guard` (CSRF). The refusal
  notice and the id only log line match spec 11.
- No route, endpoint name or permission changed apart from `agency_message_stop`. Adding it to `ENDPOINTS` (ledger
  ruling) is needed and correct. `agency_inbox`, `agency_conversation` and `agency_calls` keep their arguments.
- R25: Sol first (`ai_replies.suggestions`, and the worker keeps at most one `suggested` job per conversation,
  `ai_replies.py:551`), else `agent_drafts[-1]`, the oldest of the newest first list. `more_drafts` counts the rest.
- Reply form posts the same `channel`, `subject`, `body` fields to the same endpoint; Chat still goes to `chat.reply`.
- `today.waiting` uses exactly the Answer tile rule (`today.tiles`, `today.py:51-59`), checks `message.read`, and is
  scoped by `crm._read(..., client_id=...)`; `conversations` is unique per (client, contact), so the LEFT JOIN cannot
  duplicate rows.
- Escaping: all values go through autoescaped `{{ }}`; no `|safe`. No inline style or script, no `on*` attributes;
  the three templates are in the CSP scan list. Every field has a label (radios in a fieldset with a legend).
- Main choices: Answer 3 (filters, Waiting, Everyone), conversation 4 (thread, Send, Skip, reply form), as spec 13.
- Staff and the AI agents link for a draft with no conversation: acceptable. The page has no permission gate on GET,
  shows "drafts waiting" first, and staff (who hold `message.send`) can Send or Skip there. Today's Needs you row
  already links the same way (`today.py:374-376`). Only the owner forms on that page would refuse them (pre-existing).

## Important

### I1. "Too late. It already went out." is shown for a message that was stopped, not sent
`src/gambit/messaging/service.py:219`, `src/gambit/web/messaging_routes.py:247-250`; asserted at
`tests/test_ui_answer.py:86`.
Failure: any row not `queued` gets the same refusal, including `cancelled` (already stopped by this member, or dropped
by `engine._drop_queued`) and `failed`. A double click on Stop it sends two POSTs; the second overwrites the session
notice, so the member reads "Too late. It already went out." about a message that will never go. The back button and a
second tab do the same. The test pins this false outcome (second press after a successful stop).
Fix: read the row's status first. `cancelled`: notice "Already stopped. It will not go." (no log, or a different
line); `failed`/`undelivered`: "It did not go."; only `sending`/`sent`/`delivered` get "Too late. It already went out."
Change the test's second press to expect "Already stopped", and add a separate `sending` case for "Too late".

### I2. "Waiting for you" says "An agent wrote a message for you to check." for calls, chats and forms
`src/gambit/web/templates/agency/inbox.html:24`, `src/gambit/crm/today.py:202-226` (preview from `messages` only).
Failure: `preview` comes only from the `messages` table (texts and emails). An unread conversation that holds only a
missed call, a voicemail, a website chat, a form or a booking, or a Sol suggestion on a chat, has an empty preview, and
the row then claims an agent wrote a message. Missed calls and chats are among the most common reasons to be waiting.
Fix: make the fallback depend on the flags: `agent and not conversation_id` -> the agent line; otherwise use the same
fallback as Everyone ("Call") or, better, a preview that also reads `chat_messages` and the newest call outcome. Add a
test with a missed call only conversation.

### I3. The thread lost its layout: who wrote what is no longer visible, and line breaks collapse
`src/gambit/web/templates/agency/conversation.html:14-36`; `src/gambit/web/static/ui.css` (no rule for `ui-thread`,
`ui-msg`, `ui-msg--in`, `ui-msg--out`, `ui-choice`).
Failure: the old thread used `.ms-thread`, `.ms-out` (right aligned, tinted), `.ms-call` (dashed) and
`white-space: pre-wrap` (`static/agency.css:45-52`). The new classes have no CSS at all. Customer and member messages
now look identical (the meta line names no direction; only the presence of a status hints it), and every multi line
text or email body renders as one run on paragraph. Tests pass because none checks styling.
Fix: add `ui-thread` / `ui-msg` rules to `ui.css` (in and out alignment or tint, `white-space: pre-wrap`,
`overflow-wrap: anywhere`, a quieter look for calls and forms) and, for screen readers and colour blind users, put the
direction in words in the meta line ("from Ann" / "from you"). Style `ui-choice` (fieldset border and radio spacing,
48 px touch targets per spec 14).

### I4. A missing email subject now throws away the typed message
`src/gambit/web/templates/agency/conversation.html:89-93`, `src/gambit/web/messaging_routes.py:259-270`.
Failure: the old per channel email form had `required` on Subject, so the browser stopped the send. The single form
cannot require it, so the server refuses ("An email needs a subject."), `guarded` redirects, and the body the member
typed (up to 20,000 characters) is gone. Spec 8.6 accepted the server refusal but did not consider the lost text; a
reasonable person would not expect to lose a written email.
Fix: on `Invalid` in the POST branch, render the conversation page with status 400 and the typed `channel`,
`subject` and `body` kept (as spec 11 already does for `agency_book`), or keep the draft in the session for one
redirect. Add a test that the body survives the refusal.

## Minor

M1. `src/gambit/web/messaging_routes.py:332` (ruling at plan time, ledger line 5). After an agent draft is sent at night
the notice says "Sent." while the thread row right under it says "Waiting to send until 8:00 am". R24 is met by the
row, so the ruling is defensible, but the page contradicts itself. Fix without phase 4: after `send_draft`, look up
the outbox row by the job's `wf:` key prefix (or the newest outbox row of the contact) and choose the notice from its
`send_after`. I disagree with the ruling's stated cost ("one extra press"); the real cost is a false "Sent.".

M2. `src/gambit/web/templates/agency/conversation.html:93`. `maxlength` is 20000 whenever email is open, so a text or
chat can be typed far past the server limits; and 2000 when email is closed (texts were 1600 before). Fix: keep the
largest limit only for email and say the text limit in a note, or rely on the server message and keep the text (I4).

M3. `src/gambit/crm/today.py:226`. `LIMIT 20` with no "more" line: beyond 20 people waiting, the rest vanish from the
card, and the `COALESCE(..., '') DESC` order puts agent drafts with no conversation last, so they are cut first and
appear nowhere else on the Answer page. Fix: show "N more waiting" with a link (Today's `needs=all` pattern), or sort
no conversation drafts by `agent_jobs.created_at`.

M4. `src/gambit/web/templates/agency/calls.html:19-21`. A recorded call from a known customer now offers only
"Recording"; the old page linked the number to the contact as well. Fix: make the title or sub line link to the
contact, or keep "Open" in the row and put Recording in the sub line.

M5. `src/gambit/web/templates/agency/calls.html:26`. With a filter on ("Missed") or a later page, an empty result says
"No calls yet.", which is false when other calls exist. Fix: "No missed calls." / "Nothing here." when `show` or
`page` is set.

M6. `src/gambit/web/templates/agency/inbox.html` filter links. The old form let a member combine Unread with a
channel; the links offer one at a time. Spec 8.6 chose this, so not a defect, but the query string still accepts both
and the page then marks only "Unread". Acceptable; note it.

M7. `src/gambit/web/templates/agency/conversation.html:4`. A contact with no first name gets "Send to ann@x.example"
or "Send to (559) 555-0101"; with no name, company, email or phone it reads "Send to " and the h1 is empty. Fix: fall
back to "them" for the button and "Customer" for the heading.

M8. `src/gambit/messaging/service.py:207`. `stop_waiting` stops any queued row, including one due now (a member's own
reply inside its 5 second tick); spec 10 scopes Stop it to rows 60 seconds or more away. Harmless (stopping is always
safe) and only reachable by a crafted POST; note the deviation in the docstring or a ledger ruling.

M9. `tests/test_ui_answer.py:89`. "A message of another conversation" uses `conv + 1`, which does not exist, so the 404
comes from `get_conversation`, not from the new "message belongs to this conversation" check
(`messaging_routes.py:241-244`). Fix: create a second conversation of the same client and post its id with the first
conversation's message.

M10. `tests/test_crm_today.py:809` `test_waiting_needs_message_read_and_stays_in_the_client` never tests
`message.read` (it checks another client and a missing id). Either add a principal without `message.read` (an agent
actor) expecting Forbidden, or rename the test. The plan's 3a.1 tests "the worker sends nothing" and "a member without
`message.send` is refused" were also not written; add the first (run the worker tick after the stop and assert no
provider call).

M11. `tests/test_ui_answer.py:13`. The comment on `FAR` is wrong: 15:00 UTC on 1 Jan is 7:00 am in Fresno (UTC-8), and
"UTC-7 in January is UTC-8" is garbled. Fix the comment (the value itself is fine).

M12. Main choices on the conversation page are asserted only without a draft card
(`test_one_reply_form_with_a_channel_choice`). Add `main_choices(html) <= 4` to
`test_one_draft_card_sol_first_then_the_agent`, where the draft card and a waiting row are both present. Also the
filter list is a `<ul aria-label="Show">`; a `<nav aria-label="Show">` around it would announce it as navigation.

## Rulings in the ledger

- Phase 3 starts with 3a only: agree.
- Agent send notice action waits for phase 4: acceptable for R24, but see M1 (the "Sent." words are false at night).
- `agency_message_stop` joins `ENDPOINTS`: agree; required for sign in.
- "Waiting for you" only on the plain first page: agree.
- `row()` gains `pills=()` and `action=None`: agree; defaults keep every caller.
- "Waiting to send until" shows the time alone within 24 hours: agree.
- Thread meta lines in commas and lowercase, with R20 lines: agree; the R20 lines for `test_ai_replies_web` and
  `test_messaging_web` are present and name old and new words. No route, status, permission or data assertion changed.
- HOSTILE Stop it case now carries a text id: agree; the valid case is still covered in `tests/test_ui_nav.py:259-263`.
- `ClickPath` `within="#id"` with its own test: agree.
- Legacy class pin (may only shrink; the three Answer templates use none): agree. Note that it passes partly because
  the new templates use `ui-*` classes that have no CSS yet (I3).

## Declined to judge

- Whether "Waiting for you" should be newest first (the plan) or oldest first like Needs you (R27): product choice.
- Whether times should show in the client's zone (as built) or the customer's (the zone the hold uses): the client's
  zone is consistent with every other time on the page.
- Visual quality at phone width: no screenshots or app run in this review (read only, and the owner's rule is no app
  run outside pytest).
- Rows stuck `queued` for a suspended agency (their `send_after` is past, so no Stop it shows): outside 3a.
- The activity `action` value `message.send` for a stop line: matches the existing pattern; a distinct action is a
  wider change.

## Verdict

Not ready to ship as is; ready after one fix pass. The Stop it core (permission, scope, race, 404s, CSRF) is sound,
and no route or permission drifted. Fix I1 to I4 (a false "already went out", a wrong preview line, the unstyled
thread, and lost email text), then take the Minor items as time allows (M1, M3, M9 and M10 first). No Critical issue.

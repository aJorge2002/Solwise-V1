# Phase 3c review: Customers, contact, Email a list and Stop sending, import, tags and fields, deals (2026-11-25)

Reviewer: independent senior review, read only. Package: `.superpowers/sdd/2026-11-25-ui-revamp-phase3/phase3c-review.diff`
(base 778b780, uncommitted, untracked files included), checked against the live worktree `.worktrees/ui-revamp-phase3`,
the plan `docs/superpowers/plans/2026-11-25-ui-revamp-phase3c.md`, spec 8.8, 8.12, 10, 12, 13, 14, 15, 16, R20 and the
ledger (every `Task 3c.*: Ruling:` line weighed). Paths below are relative to the worktree. Focused suite run:
`test_ui_customers`, `test_email_list`, `test_phase2_crm_fixes`, `test_ui_css`, `test_ui_links`, `test_ui_templates`,
`test_ui_click_paths`, `test_automations`: 205 passed. One timing check outside the app (an in-memory SQLite with the
`outbox` table and its two indexes, stdlib only, scratchpad script).

Counts: Critical 0, Important 4, Minor 12.

## What holds up (checked, no finding)

- Permission for `campaigns.stop`: `crm._run(actor, agency_id, "workflow.manage", client_id=...)`, which runs
  `_principal`, `_client` (agency match, member client limits) and `decide`; staff are refused with `Forbidden` at the
  service and get 404 on the page because `require_manage` runs first (`automation_pages.py:246`). Tested both ways.
- Cross client and cross agency ids: `_page_send` reads `WHERE id = ? AND client_id = ? AND trigger = 'list'` and then
  checks the `Email: ` name and one email step, so another client's workflow, another agency's workflow (its client
  fails `_client` first) and a look-alike workflow with two steps are all `NotFound`. A missing or non-numeric
  `workflow` becomes 0 and gives 404.
- Races with `engine.run_due`: `stop` is one `BEGIN IMMEDIATE` transaction (`crm/service.py:128`); `_advance` and
  `outbox.claim_due` also write inside `BEGIN IMMEDIATE`. If `_advance` wins, the email row exists and `stop` cancels
  it (counted in `stopped`); if `stop` wins, `_advance` sees `status = 'stopped'` and returns. A row the worker has
  already claimed (`sending`) is counted as `gone` and left alone, as spec 10 says. Exactly one side wins each row.
- Counting: `gone` = runs with a `sending` or `sent` row; `stopped` = rows `_drop_queued` cancelled plus active runs with
  no row. A second Stop returns `{"stopped": 0, "gone": m}` and the "Nothing was waiting" notice. Matches spec 10 and the
  3c.1 ruling (runs for people the engine would skip still count as stopped; the cost is stated).
- Key prefixes: every match uses the full prefix with its trailing colon (`wf:<run>:`), so `wf:1:` can never match
  `wf:12:...` (character 5 is `:` against `2`). Run ids are global, so no cross agency collision. `kind = 'message'`
  keeps maintenance rows out.
- Time comparison in `_state`: both sides go through `_moment` (ISO parse, `Z` handled, made naive UTC) and compare as
  `datetime`, never as strings; `send_after` is written by `rules.stamp` (naive UTC ISO). An unparsable stamp falls back
  to "not held". The 60 second rule matches spec 10's Stop it rule.
- Forms kept (old template against new, field by field): contacts (`agency_contact_new` five fields; search `op=search`
  with `q`, `tag`, `consent`, `archived`; Show everyone; bulk `ids`, `add_tag`, `remove_tag`, `archive`, `back`;
  Export CSV still `is_admin` only; pager); contact (details fields, `tags`, `field_<id>`; consent four fields; note;
  deal add with `op=add`, `contact_id`, `back`; archive `archived` 0 or 1; delete still `is_admin` only); import (upload
  `file` multipart, confirm `token`, `map_<n>`, `overwrite`, `consent_confirmed`); settings (`tag_create`, `tag_delete`,
  `field_create`, `field_delete` with their ids); pipeline (`add`, `move` with `deal_id` and `stage_id`, `stages` with
  `pipeline_id` and `names`, still `can_manage` only). Every form has `csrf`. The old forms with no `action` posted to
  the current URL; the new explicit actions are the same routes.
- Search words never reach a URL: the Find form posts; the route keeps the search in the session and redirects to the
  bare page; `back` is `request.full_path` of a page that carries only `page=`; pager links carry only `page=`.
- Contact archive Undo: `agency_contact_archive` was already in `NOTICE_ENDPOINTS` with `("client_id",
  "contact_id")`; the session value has exactly the four keys, int ids from the route, fields `{"archived": "0"}`, word
  "Undo", so `notice_action` accepts it and `notice_action_now` rechecks it on render. Undo posts `archived=0` to the
  same endpoint, which says "Restored." and redirects to the contact.
- `agency_book?contact=<id>`: 3b's route already reads `contact`, fills name, phone and email through
  `crm.get_contact` (client scoped; `NotFound` ignored) and carries `contact` on its kind and day links.
- R20: two tests outside the revamp changed, each with a ledger line naming old and new words
  (`test_email_list.py::test_page_shows_counts_and_is_linked`, `test_phase2_crm_fixes.py::
  test_phase2_contact_search_is_a_post_and_not_in_the_url`). Neither touches a route, status, permission or data
  assertion: the search test still posts, checks the 302 and that the word is not in `Location`; the tag counts stay
  covered by `test_counts_tagged_and_who_can_get_email`. The `test_ui_links` pin shrink is a revamp test and only shrinks.
- Copy: no dashes in the six templates; plain words; all values autoescaped, no `|safe`, no inline script or style,
  no `on*` attributes. Customers main choices 4 (spec 13), asserted.

## Important

### I1. Pressing Enter in Subject sends the email to everyone without the confirm
`src/gambit/web/templates/agency/email_list.html:66-79`.
What is wrong: the only submit button in the send form is "Yes, send to N", inside the closed `<details
class="ui-confirm ui-confirm--go">`. A button in a closed disclosure is still the form's default button (it is not
disabled), so implicit submission clicks it. This is the same class of bug as 3b I1.
Failure: an owner picks "Past customers (412)", types the subject, and presses Enter to move on (a common habit). The
browser submits the form; `subject` and `body` are `required`, so with an empty message nothing happens, but if the
owner typed the message first and then went back to fix the subject and pressed Enter, the email goes to 412 people
without the "Email 412 people with the tag Past customers now?" question that spec 8.12 and 10 require.
Fix: as in the 3b fix, put a disabled default button first in the form, for example `<button type="submit" disabled
hidden aria-hidden="true" tabindex="-1"></button>` right after the hidden inputs, so implicit submission does nothing;
add a page test that the first submit button of the send form is disabled.

### I2. Several waiting sends show identical "Stop sending" buttons under the list, apart from their rows
`src/gambit/web/templates/agency/email_list.html:698-706` (diff lines 700-706).
What is wrong: each row keeps its "Open" link (the `row` macro takes one action), and every "Stop sending" button is
printed after the `</ul>`, one after another, with only `aria-describedby` tying it to its row. Sighted users see two or
three buttons with the same words and no subject next to them.
Failure: on Monday the owner sends "Spring sale" to Past customers, then "Holiday hours" to Everyone; both are held for
the morning. The owner wants to stop "Spring sale" (a wrong price) and presses the first "Stop sending", which belongs
to the newest send, "Holiday hours". Those emails are cancelled for good (no restart) and "Spring sale" still goes at
8 am.
Fix: put the Stop form inside the row. Either write the `<li class="ui-row">` by hand for past sends (the subject as a
text link to `agency_automation`, so the route stays linked, and the Stop button as the row action), or let the `row`
macro take a second action. At least name the send in the button ("Stop Spring sale"). Add a page test with two waiting
sends that each Stop form sits in the row with its subject.

### I3. "Book a time" on the contact page is a dead link (404) when the client has no booking type
`src/gambit/web/templates/agency/contact.html:333-338` (diff), with `src/gambit/web/capture_pages.py:147-152`.
What is wrong: the card shows whenever capture is on and the role holds `appointment.update`, but `agency_book` aborts
404 when the client has no active booking type (`kind is None`).
Failure: a new client with capture on (the server default) and booking not yet set up. A staff member opens Ann Lee and
presses "Book a time": "Not found". Every contact page for that client shows the broken card. The Q9 link test does
not visit contact pages, so nothing catches it.
Fix: pass whether the client has an active booking type (for example `can_book = bool([k for k in cap.types(...) if
k.get("active", 1)])`, or reuse what the Calendar page uses) and show the card only then; otherwise show "Set up
booking first" with a link to `agency_booking` for admins, like the Calendar page. Add a contact page test with capture
on and no booking type: no `agency_book` link, or the link answers 200.

### I4. `campaigns.stop` scans the whole outbox once per run while holding the write lock
`src/gambit/automations/campaigns.py:143-147` (diff lines 143-147); the same pattern in `_queued` (`:103-107`).
What is wrong: `substr(idempotency_key, 1, ?) = ?` cannot use the unique index `outbox_key`, and the first query has no
`status` filter, so each run reads every `outbox` row. `stop` runs inside `BEGIN IMMEDIATE`, so the worker, bookings,
sends and every other write wait. Sent rows are never removed, so the outbox only grows.
Failure: measured on an in-memory SQLite with the real two indexes: 2,000 runs against 100,000 outbox rows took 15.3 s
for this one query alone (on disk and under load it is slower). A Stop on a 2,000 person list on a server that has
sent 100,000 messages holds the write lock about 15 to 30 s; the request may hit the server's worker timeout and roll
back, so nothing is stopped and the owner sees an error while the emails go at 8 am. `past_sends` has the same
unindexable join (queued rows times runs) on every page load, which grows heavy exactly while a big send is held for
the morning.
Fix: use an index range instead of `substr`: `idempotency_key >= ? AND idempotency_key < ?` with `(prefix, prefix[:-1]
+ ";")` (`;` follows `:`), or `idempotency_key GLOB 'wf:12:*'`; better, read all of the workflow's rows in one query
(join on the run id parsed from the key, or one range per run batched). Apply the same to `_queued`. Add a test that
`EXPLAIN QUERY PLAN` uses `outbox_key`, or a size test with a few thousand rows under a time bound.

## Minor

- M1. `campaigns.py:116` "Waiting for the morning" is shown for any queued row 60 s or more away, which includes a
  provider retry backed off 5 or 30 minutes at midday. Copy is then untrue. Fix: "Waiting to send" when the row has
  `attempts > 0` or when its `send_after` is inside allowed hours, or a neutral "Waiting" word.
- M2. `campaigns.py:148` A row counted as `gone` because it is `sending` can come back to `queued` (`send_one` re-queues
  on quiet hours, a suspended agency, or a passing provider failure) and then goes out, although the notice said Stop
  worked and the workflow is off. Narrow window; the page shows the send as waiting again so a second Stop catches it.
  Fix (later, outside 3c if preferred): in `send_one`, cancel a `wf:` row whose workflow is a stopped page send, or note
  the case in the ledger.
- M3. `automation_pages.py:197` When every run was skipped (no one could get email, no rows) a second Stop says "All of
  it had gone." although nothing went. Edge; the button is not shown for such a send. Fix: "Nothing was waiting."
  alone when `m` is 0.
- M4. `email_list.html` Past send rows now say only "N entered, <state>"; the old "done" and "skipped" counts are gone
  from this page (still on the automation page). A stopped send reads "Done". Consider "Stopped" as a fourth word, or
  keep "N skipped" in the sub line.
- M5. `email_list.html:663` Changing the tag is a GET link, so a subject and message already typed are lost. Put the
  tag links above the fields (they are) and say "Pick the tag first" in the note, or keep the text across a tag change.
- M6. `agency_routes.py:838` with `contact.html` More: recording consent redirects to `#consent`, which now sits inside
  the closed More disclosure and has no notice. Browsers that do not open ancestor `<details>` on a fragment show the
  page top with no sign it worked. Fix: `notice("Saved.")` in `agency_contact_consent` (and on a note); opening More
  for the fragment would need script, so the notice is the simple fix.
- M7. `contact.html` consent pills lost their colors (`pill-ready`, `pill-failed`); opted in and opted out now look the
  same. Words still say it. Consider `ui-pill` variants.
- M8. `contacts.html` bulk "Archive them" still archives many people with no confirm and no Undo, while spec 10 asks
  confirm then Undo for archiving a contact. Pre-existing; note it or add the Undo for the bulk case.
- M9. `tests/test_ui_customers.py:1263` asserts `main_choices(html) <= 6` for the contact page; spec 13 says 5. Tighten
  to 5 or record why it is 6.
- M10. `pipeline.html` one card per stage gives 5 stage cards with the default stages, plus Add a deal, Change the
  stages and possibly Run an automation: 7 or 8 main choices, above the "at most 5" bar in spec 1 (Deals has no row in
  spec 13; the 3c.5 ruling accepts the layout). Consider the stages inside one card as a list, or no main choices test
  until 3f.
- M11. Checkboxes in the customer rows and the "Tags and more" list are browser size, under the 48 px touch size of
  spec 14. Wrap them in a label sized by `.ui-row-picture` or give the checkbox a size.
- M12. Email a list send notice still says "Sending to N contacts." and the bulk notice "Updated N contacts."; the rest
  of 3c says "customers" and "people". Copy only.

## Declined to judge

- "Change the ticked ones" and "Apply to ticked" (US English would say "checked"): the words are the spec's own (8.8).
- Visual layout of the Move form inside a deal row on phones, and the chevron look: judged by the screens in
  `.agents/tasks/solwise-ui-revamp/screens/after-phase3c`, which I did not open.
- Whether `stopped` should count people the engine would skip (3c.1 ruling); spec 10 says so literally.
- Find on Today (listed in the 16 row for 3c): it predates 3c and the click path 3b tests pass; not part of this diff.
- The 3b status line edit in `docs/brain/03 Status.md`: release notes, not code.

## Verdict

Not ready to commit as is. No Critical finding. Fix I1 (Enter skips the send confirm) and I2 (Stop buttons apart from
their sends) before release, since both can send or cancel the wrong emails for good; I3 is a dead link on every
contact page of a client without booking; I4 is a lock held for seconds on real data sizes and a cheap query change.
The Minor items can wait for the ledger. The rest of 3c, including permission, scoping, the race with the engine, the
key prefixes, the time comparison, every kept form and the R20 edits, holds up.

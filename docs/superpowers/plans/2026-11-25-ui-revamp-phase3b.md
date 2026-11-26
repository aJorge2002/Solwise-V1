# UI revamp phase 3b: Calendar and Book a time (plan)

Spec: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` sections 8.7 (all of it), 10 (input table rows for
`agency_book`), 13, 14, 16 (3b), R6, R20, R23. Phase 1, 2 and 3a rulings still bind (ledgers in each worktree's
`.superpowers/sdd/`). Worktree `.worktrees/ui-revamp-phase3` (branch `ui-revamp/phase3`, base `9c710cf`; 3b to 3f all
land on this one branch, one ledger section per part). Ledger `.superpowers/sdd/2026-11-25-ui-revamp-phase3/progress.md`.

Global: no new dependency; every route, endpoint name and permission kept (one new endpoint `agency_book`, named in spec
5 with `appointment.update`, not client role, not agent, capture on); TDD; plain words, no dashes, US English; R20 for
old copy asserted by tests (one ledger line each); never run the app outside pytest. New agency endpoints must join the
module's `ENDPOINTS` tuple (capture_pages.py has its own list) or `app.require_sign_in` never loads `g.user` (3a ruling).

Code facts (read 2026-11-25): `Capture.book` at `capture/booking.py:428` (public booking; `_offer` 395, `_free_person`
417, `match_or_create_contact` 76, `conversation_for`, `reached_out` 60, the INSERT inline, `_to_google` 607,
`_confirm` 645, `BOOKED_HOOKS` 695); `send_confirmation` 699 always passes `is_reply=True`; `_reply_state` appointment
checks at `messaging/service.py:138` and `:143`; routes `agency_appointments` and `agency_appointment` in
`web/capture_pages.py:106` and `:116`; templates `agency/appointments.html` (18 lines), `agency/appointment.html` (23).

## Task 3b.1: consent rules (R6, R23)

Files: `messaging/service.py` (`_reply_state`: both appointment queries add `AND source = 'booking'`),
`capture/booking.py` (`send_confirmation(..., customer_acted=True)` returns the channel queued or None; with False it
uses `msg._reply_state(conn, client_id, contact_id, channel)[0]` as `is_reply`; `_confirm` passes
`customer_acted = row["source"] == "booking"` and returns the channel). Tests (new `tests/test_ui_calendar.py`):
a `manual` appointment opens no reply window (text and email); a public booking still does (existing tests stay green);
`send_confirmation` returns "email"/"sms"/None; with `customer_acted=False` a text to a contact with no opt in and no
earlier message is not queued.

## Task 3b.2: `Capture.member_free_times` and `Capture.book_for`

Factor the INSERT out of `book` into `_insert_booking(conn, client, kind, moment, contact, note, *, status, source,
actor)`; `book` keeps behavior and tests. `member_free_times(actor, agency_id, client_id, type_id, start, days)` and
`book_for(actor, agency_id, client_id, type_id, start, *, name, phone, email, note)` read client and type by id inside
`crm._read`/`crm._run` with `appointment.update`; refuse `p.role == "client"` and agents with `Forbidden`; no slug
needed; `book_for` does not call `reached_out`; status `booked`, source `manual`, activity actor the member, summary
"<Type> booked by a member"; `match_or_create_contact(..., source="booked by a member")`; `_to_google`, `_confirm`,
`BOOKED_HOOKS` as `book`. Returns `{"id", "status", "start", "person", "told"}`. Errors: "Add their name and a phone
number or email.", "That time was just taken. Pick another time.", "Pick one of the times shown." Tests: booking
parity (same record shape as `book` except source and actor), conversation unread and last inbound untouched, staff
may book, client login and agent refused, another client's type 404.

## Task 3b.3: route `agency_book` and `agency/book.html`

GET `/agency/c/<id>/book` with `type`, `date`, `contact` (prefill); type links ("Which kind"), a week of days, free
times as submit buttons ("Pick a time"), the customer fields (Name, Phone, Email). POST books; success notices per
`told` (spec 8.7 copy), redirect to the Calendar; refusals render the page 200 with typed values kept (spec 10);
capture off or another client's type 404. Join `ENDPOINTS`.

## Task 3b.4: Calendar page (`appointments.html`)

Upcoming grouped by the client's local day: "Today", "Tomorrow", "Later"; `show=past` stays ("Past appointments" text
link). A "Book a time" card: the first active booking type, Name, Phone, Email, the next 6 free times as submit buttons
("Tue 10:45 am") posting to `agency_book`, text link "More times" (to `agency_book`). No booking types: "Set up booking
to book times here." with button "Set up booking" (owners, admins) or the sentence alone (staff). `appointment.html`
restyled with `ui-` classes, every form kept. Main choices at most 5; no legacy classes in the three templates
(extend `test_answer_templates_use_no_legacy_class` and shrink `LEGACY_AFTER_3A` if the set shrinks); `MIGRATED` +3.

## Task 3b.5: click paths 2a and 2b, the end

2a (see today's calendar) from Home and Today (already in `test_ui_click_paths.py`; update words if the page changed);
2b (book a time for a customer): Home > Calendar > a time button: 2 presses with a booking type and a free person.
Screens (capture script pattern in `.agents/tasks/solwise-ui-revamp/capture/`), full suite, one independent review on
the most capable model, one fix pass, full suite, owner OK before commit and deploy (pre-deploy gate: backup, copy the
commit with `git archive`, `docker compose up -d --build`, health, logs, page checks).

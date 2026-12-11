# Phase 3b review: Calendar, Book a time, member bookings and consent (2026-11-25)

Reviewer: independent senior review, read only. Package: `.superpowers/sdd/2026-11-25-ui-revamp-phase3/phase3b-review.diff`
(base 9c710cf, uncommitted, untracked files included), checked against the live worktree `.worktrees/ui-revamp-phase3`
(which has since gained 3c files; only the 3b files were judged), the plan, spec 8.7, 10, 11, 13, 14, 15, 16, R6, R20,
R23 and the ledger. Paths below are relative to the worktree. Focused suite run: `test_ui_calendar`,
`test_capture_booking`, `test_capture_web`, `test_ui_click_paths`, `test_ui_css`, `test_ui_links`, `test_ui_templates`,
`test_messaging_conversations`, `test_phase2_messaging_sends`, `test_automations`: 211 passed.

Counts: Critical 0, Important 3, Minor 15.

## What holds up (checked, no finding)

- Who may book: `_member_type` (`capture/booking.py:656-666`) refuses agents, `role == "client"` and anyone without
  `appointment.update` with `Forbidden`, inside `crm._read` / `crm._run`, which also run `_client` (agency match and the
  staff and client `member_clients` limit). `book_for` reaches the zone read first, so an agent is refused before
  `_run` could queue an approval. Owners, admins and staff hold `appointment.update` (`crm/access.py:25-40`). On the web,
  a client login never reaches the route: `pages.context()` redirects it to `/app`.
- Cross client and cross agency ids: the type is read with `client_id = ? AND active = 1`, the client with
  `agency_id = p.agency_id`; the route also filters `kinds` to this client and aborts 404 for any other `type`
  (tested with 999999 and with another client's id at the service).
- Start times not offered: `_free_person` recomputes the offer for that local day inside the write and requires an
  exact match, so any crafted time is refused with "That time was just taken. Pick another time."; an unparsable one
  gets "Pick one of the times shown.".
- Double booking race: `crm.transaction()` is `BEGIN IMMEDIATE` (`crm/service.py:128`), so two bookings for the same
  slot serialize and the second sees the first in `_busy`. Correct.
- CSRF and same origin: `pages.guarded` runs `post_guard()` (same origin, then CSRF) on every POST before the view;
  NotFound and Forbidden become 404.
- `_insert_booking` parity: same columns, same values, `source` now a bound parameter instead of the literal
  `'booking'`, same activity line, same order of writes (contact, `reached_out`, appointment, log). `book` still returns
  the token. The `now` stamp is read a few statements later than before, on the same store clock. Public behavior
  unchanged; `test_capture_booking` green.
- R23 narrowing is safe for existing data: `appointments.source` is `NOT NULL DEFAULT 'booking' CHECK (source IN
  ('booking', 'manual'))` (`crm/store.py:463`) and `_insert_booking` is the only insert in `src/`.
- Consent code path: `_confirm` passes `customer_acted = source == "booking"`; with False, `is_reply` comes from
  `_reply_state`, which for a member booked contact with no inbound column returns `(False, False)`, so `can_send`
  refuses a text without an opt in (`messaging/rules.py:19`). The automation engine already uses `_reply_state` for
  reminders (`automations/engine.py:100`), so a "booked" trigger on a manual booking follows the same rule.
  `book_for` calls `conversation_for` only: `unread`, `last_inbound_*` and `last_message_at` are untouched (tested).
- Endpoint registration: `agency_book` is in `capture_pages.ENDPOINTS`, so it joins `PRIVATE_ENDPOINTS` and
  `_RETURN_AFTER_LOGIN` in `app.py`.
- R20: the only changed tests are revamp tests (`test_ui_click_paths`, `test_ui_css`, `test_ui_links`,
  `test_ui_templates`) plus the new `test_ui_calendar`; no route, status, permission or data assertion changed.
- Copy: no dashes, plain words, US English in the three templates and the notices; all values autoescaped, no `|safe`,
  no inline script or style. Customer details never go in a URL (the `contact` prefill is an id).
- Time zones: grouping and the week use `availability.to_local` on the store clock in the client's zone, date
  arithmetic is on local dates, so DST days group correctly; `pages_client_zone`'s Los Angeles fallback matches
  `availability.zone`'s fallback used by `_offer`.

## Important

### I1. Pressing Enter in any field books the first time shown, without the member picking it
`src/gambit/web/templates/agency/appointments.html:34-45`, `src/gambit/web/templates/agency/book.html:20-33`.
Failure: both forms have no other submit button before the time buttons, so the first time button is the form's
default button. A member types "Ann Lee", tabs to Phone, types the number and presses Enter (the usual way to finish
a form). The browser submits `start=<first time>` and the server books "Thu 8:00 am" and sends Ann a confirmation,
although the member never chose a time. On the Calendar the first button is the earliest free time of the next two
weeks, so this lands real bookings at the wrong time and tells the customer about them.
Fix: make implicit submission do nothing. Put a disabled default button first in each form, for example
`<button type="submit" disabled hidden aria-hidden="true" tabindex="-1"></button>` (per the HTML spec, a disabled
default button blocks implicit submission), or a first hidden submit with `name="start" value=""` so Enter yields
"Pick one of the times shown." with the typed values kept. Add a page test that the first submit control in each
booking form is not a time button.

### I2. A double click shows "That time was just taken" for the member's own booking, inviting a second booking
`src/gambit/capture/booking.py:684-723`, `src/gambit/web/capture_pages.py:152-167`.
Failure: the first POST books inside the write, then spends time on network work outside it (`_to_google`, the
confirmation, hooks). A second POST from a double click waits on `BEGIN IMMEDIATE`, then finds the slot busy and
returns the 200 page with "That time was just taken. Pick another time.". The browser shows the last response, so the
member believes nothing was booked, picks the next time, and the customer ends up with two appointments and two
confirmations. The Calendar card makes this likely: the time buttons are the submit buttons and the page is slow
(Google busy refresh, see M10).
Fix: make the refusal idempotent for the same customer. Inside `apply`, when `_free_person` is None, look for an
appointment of this client at `start_utc = moment`, status open, `source = 'manual'`, whose contact matches the typed
email or phone and that was created in the last few minutes; if found, return it as the result (the route then shows
the success notice). Alternatively carry a one time form token (hidden field) and treat a reused token as success.
Add a test that posts the same booking twice and expects one appointment and the success notice.

### I3. The core R6 consent rule is not pinned on the booking path; the spec 15 `book_for` tests are mostly missing
`tests/test_ui_calendar.py:59-71, 82-108, 159-178`.
Failure: the consent tests call `send_confirmation` and `_reply_state` directly. No test books through `book_for` (or
the page) and then checks the outbox. If `_confirm` regressed to `customer_acted=True` (or a later refactor dropped
the argument), every test still passes and member bookings would text customers who never opted in. The page test
accepts either notice, so `told` is never checked, and `test_book_for_matches_a_public_booking_but_marks_the_member`
only asserts `"told" in got`. The client login refusal accepts `NotFound`, and since the test member has no
`member_clients` row, `_client` raises NotFound before `_member_type`'s role check is ever reached. Spec 15 also lists
"same times as `free_times`, taken time, notice window, Google busy" for `book_for`; only the taken time is covered.
Fix: add (a) `book_for` with SMS ready, a phone only contact with no opt in and no earlier message: no outbox row,
`told is None`, page notice "We could not send her the details, so tell her yourself."; (b) with email ready: one email
row, `told == "email"`, notice "We sent her the details."; (c) a contact who texted before: an SMS row; (d) link the
client login to the client in `member_clients` and require `Forbidden`; (e) `member_free_times` equals `free_times`
for the same type, a time inside `notice_minutes` is refused, a fake Google busy span removes a time.

## Minor

M1. `src/gambit/web/static/ui.css` has no `.ui-times` rule, yet all three templates use it
(`appointments.html:43`, `book.html:29`, `appointment.html:15`). The buttons are emitted with no whitespace between
them and wrap only by luck of `inline-flex`; on `appointment.html` the class wraps status buttons that are not times
(the screen shows Mark done, No show and Cancel stacked with no gap). Fix: add `.ui-times { display: flex;
flex-wrap: wrap; gap: var(--ui-space-2); }` and a separate class (or the same flex rule under another name) for the
status buttons; pin it in `test_ui_css`.

M2. `src/gambit/web/capture_pages.py:175-181`. After a refusal the page always renders today's times: the Calendar
card and `book.html` post no `date`, so a "just taken" refusal for a Thursday time from the Calendar shows today
(often empty, because of the notice window). "More times" also opens on today, which the 3b screen shows as "No free
times this day." Fix: post a hidden `date` (or derive the day from `start` on refusal), and on GET without `date`
default to the first day of the week that has times.

M3. `src/gambit/web/templates/agency/book.html:12-14`. The day and kind links are GET links, so changing the day
throws away the typed name, phone and email. Fix: put the day choice before the fields with a short note, or make
the days submit buttons in the same POST form (`op=day`) so the typed values survive (never put them in the URL).

M4. `src/gambit/web/capture_pages.py:156,164-166`. The notice uses the typed name truncated to 2,000 characters, not
the 200 `book_for` stores, and it goes into the signed session cookie. A long or multibyte name can push the cookie
past the 4 KB browser limit, so the browser drops the Set-Cookie and the notice silently disappears. Fix: use
`typed["name"].strip()[:200]` (or return the stored name from `book_for`).

M5. `src/gambit/web/capture_pages.py:175-181`. `date=9999-12-31` passes `date.fromisoformat`, and `_offer` then adds
a day (`start + timedelta(days=i)`, `last = start + ...`), raising `OverflowError`: a 500 for a crafted member URL.
Fix: clamp `day` to `[today, today + kind days_ahead]` (or `today + 62`).

M6. `src/gambit/capture/booking.py:708-709`. `match_or_create_contact` is called without `actor=`, so a contact a
member creates by booking is logged as `system:booking`. Spec 8.7 wants the member as the actor. Fix: pass
`actor=p.actor`.

M7. `src/gambit/web/templates/agency/book.html` has no Note field, although spec 10 lists `note` (at most 2,000) for
`agency_book`, `book_for` accepts it and the route keeps `typed["note"]`. Fix: add a "Note" textarea (optional) on
the Book a time page, or drop `note` from `typed` and say so in the ledger.

M8. `src/gambit/capture/booking.py:483-500`, `src/gambit/web/capture_routes.py:168-171`. Spec 8.7 says a client needs
no slug for member booking, but the confirmation still says "To change or cancel: <link>", and for a slug less
client the manage page offers no times and `reschedule_by_token` raises NotFound (404) because it reads the client by
slug. Cancel still works. Fix: read the client by `row["client_id"]` in `reschedule_by_token` and the manage page, or
word the text "To cancel" when the client has no slug.

M9. `src/gambit/capture/booking.py:656-666`. `_member_type` does not check `archived_at`, so an archived client's
Calendar shows the Book a time card with times, and the press then fails with "This client is archived. Restore it
to make changes." from `_run`. Fix: hide the card (or show that sentence) for archived clients, or refuse in
`_member_type` before offering times.

M10. `src/gambit/web/capture_pages.py:121,128-139`. Every Calendar view computes 14 days of offers and may call
Google for each connected person (busy refresh, network, outside a transaction), including `show=past`, where the
card is not shown. Fix: compute `book_card` only for `show == "upcoming"`; consider 7 days, since 6 times rarely need
two weeks.

M11. `tests/test_ui_calendar.py:126-137`. The grouping test uses the wall clock and accepts two outcomes, so neither
"Today" nor a midnight or DST edge is pinned. Fix: use the fixture's fixed store clock and assert exact groups, plus
one case on 2026-11-01 (Los Angeles DST end) with an appointment at 23:30 local.

M12. `src/gambit/web/capture_pages.py:136-138`. The Calendar labels carry only the weekday ("Tue 10:45 am") but span
14 days. With a sparse schedule the six times can cross a week, and "Tue" then means two different days. Fix: add the
date when a time is 6 or more days out ("Tue Dec 8, 10:45 am"), or limit the card to 7 days. Spec copy shows the
short form, so this needs an owner nod (R20 does not apply; it is new copy).

M13. `src/gambit/capture/booking.py:795-799`. A member booking's text confirmation (opted in contact) is queued with
`automatic=False` and the system principal, so it goes at once at any hour. A customer who did nothing gets a text at
11 pm because a member booked late. Fix: pass `automatic = not customer_acted` to `_queue`, so the existing morning
hold (`next_allowed`) applies to member bookings only.

M14. `src/gambit/capture/booking.py:688-689`. A phone that does not normalize (for example "call me") with no email
passes the "phone or email" check, and the contact is created with neither, so the member is told to "tell her
yourself" with no way to reach her. Same as the public form (pre-existing), but members type faster. Fix: in
`book_for`, refuse a phone that `normalize.phone` cannot read when there is no email ("That phone number does not
look right.").

M15. `tests/test_ui_calendar.py:159-178`. The Book a time page has no `main_choices` assertion. Spec 13 counts 2
(kind links; time buttons with fields), but the page also has the day links, which by R22 are likely a third group.
Fix: assert `main_choices(page) <= 5` now and record in the ledger how the day links count against spec 13.

## Rulings in the ledger

- `agency_book` joins `capture_pages.ENDPOINTS` (3a lesson): agree; without it `g.user` is never loaded.
- Refusals render 200 with typed values; success redirects with the spec 8.7 notice by `told`: agree; matches spec 10.
  See M2 for the day that is lost on refusal.
- The notice says "her" whatever the customer: agree that it matches the spec copy, but I would raise it with the
  owner; "We sent them the details" / "so tell them yourself" is equally plain and never wrong.
- `.ui-field` owns border, radius, background and ink, plus `.ui-agency .ui-field[class]` (0,3,0) to beat
  `body.app input[type="text"]` (0,2,2): agree. The cost (taller fields on phase 1 to 3a pages, including the agency
  picker `select`) is the intended touch size from spec 14. The first rule is redundant on agency pages but keeps
  public and app pages right once product.css goes in 3f.
- End to end means build, review, fix and full suite; commit and deploy wait for the owner: agree.
- 3b.4 (no booking types: the button for owners and admins, the sentence alone for staff): agree; matches spec 8.7.

## Declined to judge

- Visual quality at phone width: the 3b phone screens are cropped on the right, as the 3a screens are, which looks
  like the capture harness, not the page. No app run in this review (owner rule).
- Whether a customer who cancels or moves a manual booking from their own link should get the reply rules of a
  customer action (`_confirm` keys only on `source`): spec 8.7 chose `source`, and they acted on a link the business
  sent, so either answer is defensible.
- Whether member bookings should honor `notice_minutes` (a member on the phone may want a slot in 30 minutes): R6 says
  the same free times as `/b`, as built.
- `test_task2b` imports `bookable` from `test_ui_calendar` (a test module importing another): style only.

## Verdict

Ready after one fix pass. Permissions, cross client ids, CSRF, the race, the `_insert_booking` parity and the consent
code itself are sound, and no route or permission drifted. Fix I1 (Enter books the first time), I2 (double click
leads to a second booking) and I3 (pin the consent rule on the real booking path), then take M1, M2, M4, M5 and M6
first among the Minor items. No Critical issue.

# UI revamp phase 2: final review (2026-11-25)

Scope: the review package `phase2-final-review.diff` (tree f615ceb to b3ac815), read against the plan, the spec
(R1, R2, R13, R14, R20, R22; 4.1, 4.2, 4.4 to 4.6, 5, 8.1, 8.3 to 8.5, 8.10, 10, 11, 13, 14) and the ledger
(`progress.md`, `preflight.md`). This was a read only review: no file, index or branch was changed, and nothing was run
against the app. Line numbers are from the live worktree.

Known and already ruled, so not repeated here: the billing banner, "Set up, N left" on archived clients, and the minors
deferred in progress.md. While reading the live tree I saw that the fix pass already moves the frame's `h1`, alert and
notice inside `.wk` and fixes the link button colours. I would have raised both, so they are left out too.

## Counts

Critical 0, Important 1, Minor 8.

## The seven deliberate checks

1. **Old menu reach.** Every link in the old client menu and agency menu, and every agency-page link in the
   `base.html` sidebar, is still reachable for the same roles. Client More or Agency More holds most of them. Contacts,
   Inbox, Appointments and Billing are reached from the Home tiles (spec 5), and All clients from the picker. Tasks is
   the `tab=tasks` view on Plans, as spec 4.5 says. I checked the staff action set (`_STAFF`) against each item's rule.
   Import, Tags and fields, Pipeline (now "Deals"), Calls, Results, Client templates and Activity all stay visible to
   staff, as before. The items that were admin only are gated by actions that only owners and admins hold. No role
   lost a link.
2. **Routes and permissions.** No route or endpoint changed except the additions. The four new endpoints are in
   `ENDPOINTS`, so they are private, no-store, exempt from the paywall and return after login. `agency_setup` answers
   404 without a setup action. Client More and About use `get_client`, so another agency's client is a 404. Find reads
   only `visible_clients`. After Add a client the redirect goes to Set up, but only for members who can set up (every
   creator can). I found no gain or loss of access.
3. **Notice whitelist.** `NOTICE_ENDPOINTS` and `_fields_ok` match spec 4.1, and the code is stricter. Values must be
   exactly the named positive int ids. Fields are exactly `{archived}` with "0" or "1", exactly `{op: "on", workflow:
   id}`, or empty for `agency_message_stop`. The words come from a closed list, and an unregistered endpoint is dropped.
   The value is popped every time, so it shows once. A dropped value logs at info, and an absent one logs nothing
   (F11). The form carries the csrf token.
4. **Sign in landing.** This matches 8.10 and F16 on the path with no `next`: `/app` only when every membership is
   `client`, otherwise the first membership that is not `client` decides, and `session["agency_id"]` is written after
   `session.clear()`. A connected domain gives `/app`. A failed lookup logs "Sign in landing lookup failed" and goes to
   `/workspace`. `next` passes through `safe_redirect` on both GET and POST, with an empty default, and the landing
   addresses come from `url_for`. I found no open redirect. One gap remains on the path *with* a `next` (I1).
5. **Review Focus classes.** Mixed memberships: see I1. Zero, one and many clients: the empty states, "Show archived
   clients" when every client is archived, the picker, and the 60 client budget test all hold. Archived client and
   suspended agency: the alert, notices and archived rows are right (M3, M4). Features off crossed with staff: `top_bar`,
   `row_shortcuts`, `more_groups` and `client_counts` all gate on both, and the Q9 link test runs every feature set for
   each role. Phone width: the tab bar is fixed at the bottom, there is padding at the bottom, and touch sizes are 48
   px. No JavaScript: the picker, More, confirms and Sales steps are all `<details>`, and every action is a form post
   (M2). Long names: `overflow-wrap: anywhere`, and the picker test has a 200 character name with escaped markup.
6. **Security.** Every new form carries csrf: Find (both), the picker Switch (`ensure_csrf()`), the notice action, the
   confirms and every About form. `agency_find` POST goes through `post_guard`. All output goes through autoescape,
   including the confirm questions built with `~` and the aria-labels. The new templates have no `on*` attributes, no
   `style=` and no inline script, and the CSP test checks every phase 2 page. Per client budgets: Today measured 511
   statements for 60 clients (budget 560), and `client_counts` does not grow with conversations or workflows (200
   client unit test). See M6 for the worst case of Find.
7. **Tests that assert nothing or pass for the wrong reason.** An AST scan of the 12 phase 2 test files found no test
   without an assert or a `raises`. The asserts that sit inside an `if` are real conditions, not skips. Weak spots are
   listed under M5, M7 and M8.

## Important

### I1. A member with a client login first is locked out of their staff agency after any sign in that carries `next`
- Where: `src/gambit/web/app.py:1212` (`nxt = nxt or _landing_for(user)`) and `agency_routes.py` `context()`
  (`row = next((r for r in rows if r["agency_id"] == chosen), rows[0])`). `landing_for` (`agency_routes.py:241-251`)
  sets `session["agency_id"]` only when no `next` was given.
- Failure: someone is a `client` login at agency A (their first row) and `staff` at agency B. Their session expires,
  they click any agency link (`/agency/c/9/inbox`) and land on `/login?next=/agency/c/9/inbox`, then sign in. Because
  `next` is set, `landing_for` never runs, and `session["agency_id"]` stays unset after `session.clear()`. `context()`
  falls back to `rows[0]`, the client row, and redirects to `/app`. From then on, every `/agency...` address, including
  `/agency/switch`, goes through `context()` and redirects to `/app` again. They cannot reach agency B until they sign
  out and sign in again without a `next`. Before phase 2 the same lockout happened on every sign in. Phase 2 fixed the
  no-`next` path, so the gap is now only on the deep link path. That path is common: it runs every time a session
  expires.
- Fix (one line, and it covers both paths): in `context()`, when the session has no matching agency, fall back to the
  first non-client row: `row = next((r for r in rows if r["agency_id"] == chosen), None) or next((r for r in rows if
  r["role"] != "client"), rows[0])`. Also apply the same rule in `messaging_nav` (it picks the agency the same way).
  As an alternative, have `login_submit` always call the agency choosing part of `landing_for`. Add a landing test for
  "client then staff" with `?next=/agency`, which should answer 200 and not redirect to `/app`.

## Minor

### M1. Sales steps are closed again after every tick, phase move or added item
- Where: `templates/agency/client.html:44` (`<details>` "Show sales steps", no `open`). The checklist, phase and add
  forms post `back = about_url#checklist`.
- Failure: an agency ticks a checklist item, and the page reloads with the disclosure closed. Chromium opens a
  `<details>` for a fragment target, but Safari and Firefox do not reliably do so. The person has to reopen "Show sales
  steps" after every one of 5 or 10 ticks. The old page kept the current phase open.
- Fix: these forms send `back = about_url + "?steps=1#checklist"`, and the view renders `<details open>` when
  `request.args.get("steps") == "1"`. Spec 4.6 still holds: the disclosure is closed on a plain visit.

### M2. The ledger's email_list:134 ruling (progress.md line 50) overrides the preflight controller ruling without saying so
- Where: `tests/test_email_list.py:135`. Preflight "Controller rulings" F10 allowed one change only, and it had to
  assert the *same fact* ("the Email a list page marks where you are", via the More link's aria-current *or the page
  h1*). The 2.7 ruling took option (a) and retired the fact.
- Failure: no test now proves that the Email a list page tells the person where they are. The new frame does give the
  page `h1` "Email a list", so the controller's fallback was open and was not used.
- Fix: keep the new More link assert, and add `h1 == "Email a list"` on `/agency/c/<c>/email-list`. Note in the ledger
  that this supersedes the preflight F10 wording.

### M3. On About, staff of an archived client are told to "Restore it", but they have no Restore button
- Where: `templates/agency/client.html:9`.
- Failure: a staff member opens About for an archived client and reads "This client is archived. Restore it to make
  changes." The Restore form sits in the `is_admin` card, so they cannot act on the sentence. Spec 8.2 gives "Ask an
  owner to bring it back." for others.
- Fix: `{% if is_admin %}...Restore it to make changes.{% else %}...Ask an owner to bring it back.{% endif %}`.

### M4. The Set up tab and page stay fully actionable for an archived client
- Where: `ui_nav.top_bar` (the Set up item is added whenever a client is open) and `agency_routes.py:624`
  (`agency_setup` does not look at `archived_at`).
- Failure: an owner opens an archived client. Home correctly hides the Set up row, and the fix pass hides the count,
  but the top bar still shows "Set up", and the page offers "Next: Phone number" and its step buttons for a client the
  About page says must be restored first.
- Fix: either drop the Set up item from `top_bar` when `client.get("archived_at")` (Home and Today already hide it), or
  render Set up with the archived note and no Next button. The first is one condition.

### M5. The Q9 "every link opens" tests accept any 302, whatever its target
- Where: `tests/test_ui_links.py:121`, `tests/test_ui_more.py:190` (`status_code in (200, 302)`).
- Failure: a link that now bounces the member out would pass, for example a redirect to `/app`, `/plans` or `/login`,
  or a 302 to a page that answers 404. So "every shown link opens" is not fully proven.
- Fix: on a 302, assert that `Location` is not `/app`, `/login` or `/plans`, or follow one hop and require 200.

### M6. Find's worst case is not budgeted: a search with no match reads every visible client
- Where: `src/gambit/crm/today.py:202` (`find`). It breaks only after 20 rows, and each client costs about 3
  statements. The budget test (`test_ui_today.py:320`) uses a search that fills 20 rows early.
- Failure: an agency with 200 clients searches a name that does not exist. The search runs about 600 statements, and
  runs them again on every GET of `/agency/find` while the words are kept. It works, but it is the slowest page in
  phase 2, and nothing would catch growth there.
- Fix: add a budget test with no match over N clients (say 60, budget around 3N + 10). Later, one `list_contacts`
  style query with `client_id IN (...)` would make it constant.

### M7. `test_frame_links_are_not_text_links` cannot fail for the reason its name gives
- Where: `tests/test_ui_frame.py:402`.
- Failure: `text_links` reads only inside `<main>`, and the top bar is outside `<main>`, so frame links can never be
  counted as text links. The test only checks that no body text link shares an href with a frame link. That is a
  different property, and a fair page could break it (a body "All clients" link to `/agency`). preflight F18 marked it
  as a regression guard that needs a P10 break-on-purpose check, and progress.md records none for it (the 2.12 P10 line
  names other tests).
- Fix: assert the property directly. Count `main_choices`/`text_links` for a copy of the page with the frame moved
  inside `<main>`, and show the frame is ignored (it is `is_frame`). Or rename the test to what it checks and record
  the P10 check.

### M8. `test_every_more_item_is_allowed_for_that_role` checks `ui_nav` against a hand copy of itself
- Where: `tests/test_ui_nav.py:183` (`RULES`) and `:220`.
- Failure: `RULES` repeats the `_CLIENT_MORE`/`_AGENCY_MORE` table with the same actions. If a rule in `ui_nav` is too
  loose (say "Forms" gated on `field.update`), it is copied into `RULES` and passes. What really proves the gating is
  the Q9 link test, which is weakened by M5.
- Fix: derive the expected action of each endpoint from the route side (the service action that each view's
  `crm._run`/`_read` requires), or for each role assert the hidden set against spec 5's "Who" column written as data
  once, not copied from `ui_nav`.

## Rulings I weighed

- Agreed: F16 (spec 8.10 over the plan); F14(a) (no current tab on About, Find and Add a client); 2.10 back=About on the
  delete confirm (it fixes a real 405); 2.11 landing_for writes the session (but see I1: the write belongs in
  `context()`'s fallback too); 2.12 staff GET of Add a client stays 200 (unchanged before the revamp, and the service
  refuses the post); 2.12 one world per (role, body); app.css kept with a pinned class set; F5 one texting map (the Set
  up page now says "Rejected" and "Waiting for the code", the Messaging page's words).
- Questioned: progress.md line 50, email_list:134 (M2).
- No other ruling looks wrong to me.

## Declined to judge

- The `h1`, alert and notice gutter, and link buttons coloured blue on blue: already changed in the live tree's fix pass
  (`ui.css` `.ui-agency .wk:has(...)`, `_layout.html` puts them in `.wk`). Not part of the reviewed tree.
- Theme switch (system, light, dark) no longer on agency pages: spec 4.1 and Q3 remove the sidebar there on purpose,
  the saved theme still applies through `_head.html`, and the switch is on every workspace page reached from More.
- The picker's Switch list includes agencies where the member is only a client (switching sends them to `/app`): it was
  the same in the old layout, and spec 4.1 is silent.
- The notice whitelist allows `archived: "1"` with the word "Undo" on the archive endpoints: spec 4.1 allows the field.
  Only the server writes the value, and the cookie is signed.
- About's Details form is shown to staff: "as today" per spec 4.6. The service decides.
- Copy the ledger already marks as invented (Your progress, the staff empty state, the count pill hidden at 0): the
  owner was flagged, and I add nothing.
- Today's cost of about 9 statements per client: measured, budgeted and ruled (2.3, 2.9).
- Visual checks in a real browser (phone width, dark mode): not run in this read only review.

## Verdict

Ready to ship once the fix pass lands and I1 is fixed. I1 is a one line change in `context()` plus one landing test, and
it closes the last mixed membership lockout that F16 set out to remove. The minors can go to the deferred list,
although M1 and M3 are cheap and people will notice them.

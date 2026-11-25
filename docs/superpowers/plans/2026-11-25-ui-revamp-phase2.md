# UI revamp phase 2: navigation and the Set up checklist, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** written 2026-11-25 for the owner's approval. Nothing is built before the owner approves it. Nothing is
committed, pushed or deployed without the owner's OK in that session.

**Goal:** four choices everywhere (client picker, Home, Set up "N left", More), the right landing after sign in, one Set
up list of what is left, and Today at `/agency` as the second starting screen: tasks 1, 2a, 3a, 3b, 5b, 6a, 6b and 7 take
3 or fewer presses from Today and from Home, no phase 2 screen offers more than 5 main choices, the old 21 link menu is
gone and every page it reached is still reachable, the full suite is green.

**Architecture:** `agency/_layout.html` stops extending `base.html` and becomes the new frame (top bar before `<main>`,
bottom bar on phones by CSS only, notice and alert lines at the top of `<main>`). The frame's data is built once in
`agency_routes.render()`, which every agency page already goes through. What a member sees stays decided by the pure
`web/ui_nav.py` (new `top_bar`, `row_shortcuts`, `more_groups`, `can_set_up`, `notice_action`); the new numbers come from
the pure `crm/today.py` (new `client_counts`, `find`), every read through `CrmService._read`. Four new GET endpoints
(`agency_setup`, `agency_client_more`, `agency_more`, `agency_find` with its POST) join `agency_routes.ENDPOINTS`, so they
are private, `no-store` and outside the paywall. The sign in landing gets one seam, `app.extensions["agency_landing"]`.
Pages stay server rendered and work without JavaScript.

**Tech stack:** Python 3.13, Flask 3.1.3, Jinja2 (comes with Flask), sqlite3, pytest 9.1.1. Test helpers use the
standard library's `html.parser` only. No new dependency.

**Spec:** `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` (binding; this plan does not repeat its tables).
Sections used: 3 (R1, R2, R7, R8, R13, R14, R17, R20, R22, R27), 4.1, 4.2, 4.4, 4.5, 4.6, 5, 6.2, 6.3, 6.5, 7, 8.1, 8.3,
8.4, 8.5, 8.9 (last bullet), 8.10, 10, 11, 12, 13, 14, 15, 16, 17. **Phase 1 plan:**
`docs/superpowers/plans/2026-11-24-ui-revamp.md`. **Controller ledger (rulings P1 to P21 and the 1.x rulings, all binding
here):** `.worktrees/ui-revamp-phase1/.superpowers/sdd/2026-11-24-ui-revamp/progress.md`. **Owner ledger:**
`.agents/tasks/solwise-ui-revamp/progress.md`. **Phase 1 review (parked items):**
`.agents/tasks/solwise-ui-revamp/phase1-review.md`. **Design review (findings 2, 7, 9, 11, 13 owned here):**
`.agents/tasks/solwise-ui-revamp/design-review.md`.

## Global Constraints

Copied from the phase 1 plan (every phase):

- TDD: every change starts with a failing pytest test; run it and see it fail before writing code. Tests only in pytest
  with fakes (`tests/test_agency_web.py::AgencyEnv`, `GAMBIT_MESSAGING_MODE=demo`, `FakeAuthClient`, the fake Stripe
  that demo messaging turns on, `FakeSdk` for Claude, the `tests/conftest.py` guard on the real data folder). Never run
  app or store code outside pytest; never run `python run.py`.
- Commands, from `C:\Users\ajorg\Solwise V4`: one file `python -m pytest tests/<file>.py -q`; full suite
  `python -m pytest -q`. A task is done only when its own tests and the full suite pass.
- Each task ends with "Stage nothing; report the task done". No commit, push or deploy without the owner's OK.
- Keep every route, endpoint name and permission. R20: a test that asserts old page copy may change only in the phase
  that changes that copy, with a ledger line naming the test and the old and new words or page. Tests on routes,
  status codes, permissions and data never change, except the one named in phase 4 (`CLIENT_ALLOWED`).
- CSP: no inline script without this response's nonce, no `on*` attributes, no service worker, no notification prompt.
  Style attributes only for the brand custom property on `<body>`. The meter is a native `<meter>`.
- Accessibility: a label on every field, one `h1`, focus outline 3 px, text contrast 4.5:1 (3:1 for control borders),
  48 px touch targets (44 px the floor), keyboard order follows the page, icons `aria-hidden`.
- Brand: agency member pages keep the Solwise look (R17); the phone app and public pages carry the agency's brand.
- Page copy: plain words, no dashes, US English, USD, and the exact words in spec section 8.
- Before creating a file, check it does not exist (all names below were checked free on 2026-11-24).
- Phase 1 test data uses the repo's helpers: `tests/messaging_support.py::World` for unit tests;
  `tests/test_messaging_web.py` (`approved_number`, `texted_in`), `tests/test_ai_replies_web.py` (`plug_in`, a `FakeSdk`
  answer, `ai_replies.run_due`) and `tests/test_agents_web.py::a_draft` for web tests; a small new
  `tests/ui_support.py` gathers the inserts several files need.

Phase 2 lines (spec values, one per line):

- Phase 2 runs in the worktree `C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase2` (branch `ui-revamp/phase2`, from
  live `main`); "from `C:\Users\ajorg\Solwise V4`" above means that checkout. All names below were checked free there on
  2026-11-25.
- Every task's last step is "Snapshot (no commit; the controller records the tree)" in place of "Stage nothing": never
  `git add`, commit, stash, push or deploy (owner rule).
- Top bar (4.1): place 1 client picker (a `<details>`), 2 Home, 3 Set up with "3 left" or "Done", 4 More.
- Home goes to `agency_client` for the open client, else `agency`; More goes to `agency_client_more` when a client is
  open, else `agency_more`.
- Set up shows only when a client is open and the member has at least one of `messaging.setup`, `capture.setup`,
  `workflow.manage`, `brand.manage`; it goes to `agency_setup`.
- Picker: each visible client's Home; "All clients" to `agency`; "Add a client" (owners, admins) to `agency_client_new`;
  a "Switch agency" form (POST `agency_switch`, field `agency_id`) only with 2 or more agencies.
- Narrower than 640 px: the same four items render as a fixed bottom bar, icon over word, same HTML order, CSS only; the
  picker stays at the top.
- Kept from today's layout: `suspended_notice` as `role="alert"` above the notice; `notice` as `role="status"` with
  `notice_link` (`{"href", "text"}`) as a link inside it; the unread dot with the accessible name "New messages"; "New"
  beside each client with unread conversations inside the open picker.
- Notice action: `session["agency_notice_undo"] = {"endpoint", "values", "fields", "word"}`, rendered as one POST form with
  `csrf`; endpoint one of `agency_client_archive`, `agency_contact_archive`, `agency_ai_agents` (only with
  `fields == {"op": "on", "workflow": id}`), `agency_message_stop`; `values` only `client_id`, `contact_id`,
  `conversation_id`, `message_id` as integers; `fields` only `archived`, `op`, `workflow`; anything else is dropped,
  logged at info "Notice action ignored", and the notice words still show; popped with the notice, shown once.
- The frame includes `_head.html`, `_icons.html` and `_icons_app.html` once each, and `ui.css` loads last.
- New endpoints (all GET unless named; private, `no-store`, in `agency_routes.ENDPOINTS`): `agency_setup`
  `/agency/c/<id>/setup` (any setup permission, else 404); `agency_client_more` `/agency/c/<id>/more`; `agency_more`
  `/agency/more`; `agency_find` `/agency/find` (GET and POST).
- `needs` on `agency`: only `all` changes anything (at most 100 rows); any other value is ignored.
- `agency_find` `q`: required, 2 to 200 characters after trimming, posted, kept in `_SEARCHES` under the session and client
  0, never in the address and never logged; on failure the notice "Type at least 2 letters."; `today.find` stops at 20.
- Top bar "N left" on every page: on any exception log at exception level "Set up count failed" and draw "Set up" with no
  count; the page still renders.
- Sign in: `login` (GET) renders a `next` only when one was asked for (`?next=` or `after_signup`); `login_submit` uses a
  posted non empty safe `next`, else the computed landing; a lookup failure logs at exception level "Sign in landing
  lookup failed" and lands on `/workspace`; the "again" render keeps the posted `next`.
- Landing: connected agency domain `/app`; client membership `/app`; another role with exactly one visible, not archived
  client `/agency/c/<id>`, else `/agency`; anyone else `/workspace`. `/agency` itself never redirects (R2).
- Add a client: `agency_client_new` POST without an account template redirects to `agency_setup` for members who can set
  up, else `agency_client`; the account template redirect stays.
- More: 5 groups per page, each a `<details>` with at most 5 links; a link shows only when its section 5 rule allows; an
  empty group is not shown. Agency More heading "Agency and workspace"; Client More heading "More".
- Set up: "N left" and the meter count only shown steps; every shown step has one button, "Set up" (left) or "Open"
  (done); one Next button to the first left step, or "All set. Go home" to Home.
- Main choices (R22): Today 4, Set up 2, Client More 5, Agency More 5, About 5; every phase 2 screen at most 5 and at
  most 2 text links.
- Copy: spec 8.1 (Today), 8.3 (Set up), 8.4 (More), 8.5 (About) word for word.
- The copy and CSP scans (`tests/test_ui_templates.py::MIGRATED`) gain every template this phase writes.

## Plan rulings

Before Task 2.1 the controller appends these to the controller ledger as `Ruling:` lines (a new "Phase 2 build"
section). Phase 1's P1 to P21 and 1.x rulings still bind.

- Ruling: the top bar is `<header class="ui-topbar ui-frame">` placed before `<main id="main">`; the page `h1` (the
  existing `heading` block) and the notice and alert lines open `<main>` — R22 reads only `<main>` and the click path
  helper separates body from frame by `ui-frame` — cost if wrong: none for the count; a screen reader meets the picker
  before the skip link target, as with today's sidebar.
- Ruling: the frame keeps from `base.html` (finding 13) `<body class="app ui-agency">`, the skip link, the legacy wrappers
  `<div class="wk"><div class="wk-page">` around the page body, the stylesheets `gambit.css` (via `_head.html`),
  `app.css` (next ruling), `product.css`, `workspace.css`, `agency.css` and then `ui.css`, the demo banner, and a footer
  line with Privacy and Terms outside `<main>`; it drops the sidebar, the theme switch, the billing banner (agency pages
  are outside the paywall), `_add_reports.html`, `_sol_widget.html` (already off with `page="work"`) and `product.js`
  (no agency template uses its hooks) — spec 4.1 and 6.5, and 41 legacy page bodies depend on `body.app` and `.wk`
  selectors — cost if wrong: a member who wants the theme switch uses it on a workspace page; the saved theme still
  applies (R18).
- Ruling: `app.css` stays on agency pages in phase 2. "No agency template uses its classes" is read as: no class that
  appears in an `app.css` class selector appears in an agency template's `class` attribute. Today 7 do (`btn`,
  `btn-danger`, `btn-danger-link`, `btn-secondary`, `btn-small`, `card`, `hint`); `app.css` overrides their look, so
  dropping it now would restyle 41 legacy pages. Task 2.12 pins the set, which may only shrink, and links `app.css`
  exactly while it is not empty — cost if wrong: `app.css` leaves in 3a to 3f instead of phase 2; no visible cost.
- Ruling: the frame's values (top bar items, "N left", picker, unread marks, notice action) are built in
  `agency_routes.render()`, not a Flask context processor — every agency page renders through it (`AgencyPages.render`
  and `client_page`), and it already holds the member, the clients and the open client; the spec 11 fallback applies
  unchanged — cost if wrong: none.
- Ruling: the unread dot is `<span class="ui-dot nav-dot" role="img" aria-label="New messages">`; keeping `nav-dot`
  leaves `tests/test_messaging_web.py::test_unread_dot_in_nav` unchanged; `messaging_nav` also returns
  `messaging_unread_clients` (the id set it already computes) for the per client "New" — cost if wrong: one legacy class
  name in a new template.
- Ruling: the whitelist lives in the pure `ui_nav.notice_action(value, registered)`. An allowed endpoint that is not
  registered (`agency_message_stop` until phase 3a) is dropped like an unknown one, because `url_for` would raise.
  Beyond the spec it also requires `word` in "Undo", "Turn back on", "Stop it", `archived` in "0", "1", `op` only "on",
  and `workflow` an integer — the value becomes a form, so the narrowest reading is safest — cost if wrong: none.
- Ruling: phase 2 produces exactly one notice action, "Undo" after archiving a client (spec 10, About's archive
  confirm). Contact archive (3c), Turn back on (3e) and Stop it (3a) are produced with their screens; the whitelist
  already accepts them.
- Ruling (findings 7 and 11): the sign in functions are `login` and `login_submit`. `register_agency_routes` stores
  `app.extensions["agency_landing"] = landing_for` (the `brief_lookup` pattern); `landing_for(user)` reads
  `service().memberships_for(user.id, user.email, user.email_confirmed)` directly (not the `g` cache) and decides by
  `rows[0]`, which is what `context()` uses on the next request after `session.clear()`; so "first membership is
  `client`" lands on `/app` even when a later one is `staff`, where spec 8.10 says "only `client`" — cost if wrong: such a
  member lands on `/app` and switches agency from there, which is what `context()` would force anyway.
- Ruling: on a connected agency domain the `login` GET still renders `next="/app"` (the landing there is always `/app`),
  elsewhere an empty `next`; same outcome as spec 8.10, and
  `tests/test_white_label.py::test_sign_in_on_a_connected_domain_is_branded` stays unchanged — cost if wrong: none.
- Ruling: a Today Needs you row names its client in the second line, "Valley Plumbing: Need a plumber today" — spec 4.2
  says only "each row names its client" — cost if wrong: a word order change.
- Ruling: `today.client_counts` gives `waiting = None` when the Answer tile would be hidden (messaging off or no
  `message.read`), and the row then shows no waiting words; `setup_left = None` for members who cannot set up (spec 8.1)
  — cost if wrong: none.
- Ruling: Today with no visible clients hides the Find box (nothing to find); the owner and admin copy is spec 8.1's
  "Add your first client." with "Add a client"; staff read "No clients yet. Ask an owner to add one." (spec silent) —
  cost if wrong: one sentence.
- Ruling: Today's archived view (`?archived=1`, today's argument) lists archived clients with the word "Archived" and no
  shortcuts, and its text link reads "Hide archived clients" (to `agency`) in place of "Show archived clients" — cost if
  wrong: one link's words.
- Ruling: Find posts to `agency_find`, stores the words and redirects to its GET (post, redirect, get, as the contact
  search does); a refusal redirects to the same GET with the notice. The results page holds the Find form and a
  `ui-list` of rows (title the customer's name, line the client's name, button "Open" to `agency_contact`), the empty
  line "No one found." and, at 20 rows, the line "Showing the first 20." (spec silent on this copy; finding 2: 2 main
  choices) — cost if wrong: two sentences.
- Ruling: the Add a client page (`client_new.html`) moves to `ui-` classes with heading "Add a client" and the submit
  "Add" (spec 12 path 6a names it); its fields and `name`s do not change; no test asserts "Create client" (finding 2: 1
  main choice) — cost if wrong: one word.
- Ruling: About's delete confirm keeps today's sentence "Its phone numbers are released too..." when messaging is on
  (`test_client_delete_page_releases_numbers` reads "phone numbers are released"); the confirm macro gains
  `typed=(label, name)` for the typed name field; staff see the Template card only when templates exist (today's rule) —
  cost if wrong: none.
- Ruling: Set up also opens for an archived client, and the top bar shows its Set up item (each step's page already opens
  for archived clients; spec silent) — cost if wrong: an archived client shows "N left".
- Ruling: phase 2 adds the symbols `i-more`, `i-find` and `i-undo`; Set up keeps `i-tasks` (phase 1 ruling) instead of a
  new `i-setup` — cost if wrong: one symbol swap.
- Ruling (parked 1.11 minors, shown for the first time on the Set up page): `today.TEXTING_WORDS` takes the Messaging
  page's words (`messaging_routes.A2P_LABELS`: "Waiting for the code", "Rejected"), pinned by a test that the two maps
  are equal; the booking detail reads "Choose a web address for booking" when only the slug is missing, else "Add a
  person and a booking type" — cost if wrong: two words.
- Ruling (finding 9): every form shown on the phase 2 screens is submitted as the browser would send it (rendered hidden
  inputs and defaults plus `csrf`), each in a fresh `AgencyEnv`, for owner, admin and staff in the "all on" set; hrefs
  are fetched for all 3 roles × 6 feature sets. A 302 or a 200 with a notice passes; 403 or 404 fails — cost if wrong: a
  form drawn only with a feature off goes unposted (none exists on these screens).
- Ruling: the phase 1 tests `tests/test_ui_home.py::test_old_agency_frame_is_marked` and
  `::test_old_menu_says_home_and_about` are replaced by frame tests (phase 1 tests; R20 does not bind them);
  `tests/test_agency_web.py::test_create_client_with_default_template_shows_checklist` changes its fetch address from
  `Location + "/about"` to `/agency/c/<new id>/about` (R20 ledger line; spec 8.9 moves the redirect to Set up; assertions
  unchanged) — cost if wrong: none.
- Ruling: the picker lists every visible client (no cap; spec silent) — cost if wrong: a long list inside a closed
  disclosure for a 200 client agency.
- Ruling (phase 1 Minor 6): the `row` macro gains `row_id`; the row title carries that id and the row's button
  `aria-describedby`, so a screen reader hears "Answer, Ann Lee"; Home and Today pass it — cost if wrong: none.

## Review Focus

The five input classes most likely to bite a real user that no task's own happy path exercises. Each has a pinning test
in its owning task.

1. **Roles and mixed memberships** (owner, admin, staff, a client login, a person whose first membership is `client` and
   second `staff`). Pinned by `test_q9_every_link_opens` and `test_q9_every_form_posts_as_a_browser_would` (Task 2.12),
   `test_client_login_is_sent_to_the_app_from_every_new_page` (2.12) and `test_landing_after_sign_in[client then staff]`
   (2.11).
2. **Zero, one and many clients.** Zero: Today's empty state, the picker with only "All clients" and "Add a client", the
   landing `/agency`. One: the landing goes to Home while `/agency` still shows Today (R2). Many (60): picker lists all,
   Needs you stops at 5 and at 100 with `needs=all`, reads stay bounded. Pinned by
   `test_today_with_zero_one_and_many_clients` (2.9), `test_picker_lists_clients_all_clients_add_and_switch` (2.7) and
   `test_landing_after_sign_in` (2.11).
3. **Archived client and suspended agency.** An archived client's Home, Set up, About (Restore in place of Archive), its
   absence from the picker and from Today's Needs you, Undo after archive; a suspended agency's alert on every frame page.
   Pinned by `test_about_archived_client_shows_restore` (2.10), `test_archive_then_undo` (2.8),
   `test_today_archived_view` (2.9) and `test_suspended_agency_alert_and_notice_link` (2.7).
4. **Features off** (messaging, capture, money, `GAMBIT_AI_REPLIES`, `GAMBIT_AI_AGENTS`), crossed with staff: no top bar
   item, More link, Today shortcut or Set up step that leads to a 403 or 404. Pinned by
   `test_every_more_item_is_allowed_for_that_role` (2.2), `test_today_rows_per_role_and_features` (2.9) and
   `test_q9_every_link_opens` (2.12).
5. **Phone width, no JavaScript and long names.** The bottom bar below 640 px with 48 px items, every disclosure a
   `<details>`, no new script, a 200 character client name that wraps in the picker. Pinned by
   `test_ui_css_bottom_bar_on_phones_and_long_names` (2.4), `test_topbar_order_is_the_same_on_every_width` (2.7) and
   `test_phase2_pages_keep_the_csp` (2.12).

## Files

Create: `src/gambit/web/templates/agency/setup.html`, `agency/more_client.html`, `agency/more.html`, `agency/find.html`,
`tests/test_ui_setup.py`, `tests/test_ui_more.py`, `tests/test_ui_frame.py`, `tests/test_ui_today.py`,
`tests/test_ui_about.py`, `tests/test_ui_landing.py`, `tests/test_ui_links.py`; outside the suite
`.agents/tasks/solwise-ui-revamp/capture/test_capture_after_phase2.py`.

Modify: `src/gambit/web/ui_nav.py`, `src/gambit/crm/today.py`, `src/gambit/web/templates/_ui.html`,
`src/gambit/web/templates/_icons_app.html` (3 symbols), `src/gambit/web/static/ui.css`,
`src/gambit/web/templates/agency/_layout.html` (rewritten), `agency/index.html` (rewritten), `agency/client.html`
(regrouped), `agency/client_new.html` (restyled), `agency/home.html` (row ids only), `src/gambit/web/agency_routes.py`,
`src/gambit/web/messaging_routes.py` (`messaging_nav` only), `src/gambit/web/app.py` (`login`, `login_submit`, new
`_landing_for`), `tests/ui_helpers.py`, `tests/test_ui_helpers.py`, `tests/test_ui_nav.py`, `tests/test_crm_today.py`,
`tests/test_ui_components.py`, `tests/test_ui_css.py`, `tests/test_ui_templates.py`, `tests/test_ui_home.py`,
`tests/test_ui_click_paths.py`, and under R20 one fetch address in `tests/test_agency_web.py`.

## Tasks

#### Task 2.1: click path helpers for the frame, and the scoped first row

**Files:** modify `tests/ui_helpers.py`, `tests/test_ui_helpers.py`, `tests/test_ui_click_paths.py`.

**Interfaces:**
- Produces: `ClickPath.link(words, within="body")`, `ClickPath.submit(words, within="body", **typed)` with `within` in
  `"body"` (`<main>` outside the frame and outside `role="status"` and `role="alert"`), `"frame"` (inside any `ui-frame`
  element anywhere in the page) or `"notice"` (inside `role="status"`); `ClickPath.open(words, within="frame") ->
  ClickPath` (the `<details>` whose `<summary>` words start with `words`; 1 press, no request; the next `link` or `submit`
  looks only inside it, then the scope clears); `frame_links(html) -> list[tuple[str, str]]` (words, href, page order);
  `card_of(html, heading) -> Node` (the `ui-card` whose `h2` words equal `heading`; moved from the local `card` in
  `test_ui_home.py`, which then imports it); `rows_in(node) -> list[Node]` (its `ui-row` descendants in order).
- Consumes: the phase 1 `parse`, `_links`, `forms`, `ClickPath`.

- [ ] **Step 1: failing tests** in `tests/test_ui_helpers.py` (each with a Flask app made inside the test):
  ```python
  def test_click_path_presses_frame_links_and_disclosures():
      # "/" = <header class="ui-frame"><details><summary>Pick</summary><a href="/b">B</a></details></header>
      #       <main><a href="/c">B body</a></main>
      walk = ClickPath(client).start("/")
      walk.open("Pick").link("B")
      assert walk.url == "/b" and walk.presses == 2
      assert ClickPath(client).start("/").link("B").url == "/c"          # body only: the prefix match "B body"
  def test_submit_skips_frame_and_notice_forms_unless_asked():
      # a "Switch" form in the frame, an "Undo" form in role="status", a "Save" form in main
      with pytest.raises(AssertionError, match="no button with the words 'Undo'"): walk.submit("Undo")
      assert walk.submit("Undo", within="notice").presses == 1
      assert ClickPath(client).start("/").submit("Switch", within="frame").presses == 1
  def test_card_of_scopes_rows():
      # two cards "Needs you" and "Your clients", each a ui-list of ui-row items
      assert [plain_text(r) for r in rows_in(card_of(html, "Your clients"))] == ["Valley Plumbing", "Bright Co"]
      with pytest.raises(AssertionError): card_of(html, "Nope")
  ```
- [ ] **Step 2:** `python -m pytest tests/test_ui_helpers.py -q` fails (`open`, `within`, `card_of` missing).
- [ ] **Step 3:** implement in `tests/ui_helpers.py`; change the first row lookup in
  `test_task1_plain_message_sol_and_agents_off` to `rows_in(card_of(walk.html, "Needs you"))[0]` (parked phase 1 item).
- [ ] **Step 4:** `python -m pytest tests/test_ui_helpers.py tests/test_ui_click_paths.py tests/test_ui_home.py -q` and
  the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.2: `ui_nav`: top bar, row shortcuts, More groups and the notice whitelist

**Files:** modify `src/gambit/web/ui_nav.py`, `src/gambit/crm/today.py` (only the constant below), `tests/test_ui_nav.py`.

**Interfaces (pure, no Flask):**
- `today.SETUP_ACTIONS = ("messaging.setup", "capture.setup", "workflow.manage", "brand.manage")` (in `today.py` so
  `client_counts` can use it without importing `ui_nav`, which imports `today`).
- `ui_nav.can_set_up(can: Collection[str]) -> bool`.
- `@dataclass(frozen=True) class NavItem: key: str; word: str; icon: str; endpoint: str; values: Mapping[str, int];
  anchor: str = ""`.
- `ui_nav.top_bar(can, features, client: Mapping | None) -> list[NavItem]`: keys `home` (`i-home`), `setup` (`i-tasks`),
  `more` (`i-more`), per the Global Constraints; `values` holds `client_id` when a client is open.
- `ui_nav.row_shortcuts(can, features) -> list[tuple[str, str]]`: `("Set up", "agency_setup")` when `can_set_up`,
  `("Money", "agency_billing")` with `billing.manage` and money on.
- `@dataclass(frozen=True) class Group: word: str; items: tuple[NavItem, ...]`;
  `ui_nav.more_groups(can, features, client, paywall_on: bool) -> list[Group]` (Client More when `client` is given, else
  Agency More; words and order exactly spec 4.5; empty groups dropped). Rules (action needed, feature needed):

  | Item (endpoint) | Rule | Item (endpoint) | Rule |
  |---|---|---|---|
  | Bring in a list (`agency_import`) | `contact.import` | All clients (`agency`) | any member |
  | Tags and fields (`agency_settings`) | `field.update` | Add a client (`agency_client_new`) | `client.create` |
  | Deals (`agency_pipeline`) | `pipeline.update` | Client templates (`agency_templates`) | `template.apply` |
  | Forms (`agency_forms`) | `capture.setup`, capture | Account templates (`agency_account_templates`) | `workflow.manage` |
  | Email a list (`agency_email_list`) | `workflow.manage` | Brand (`agency_brand`) | `brand.manage` |
  | Calls (`agency_calls`) | `message.read`, messaging | Money (`agency_money`) | `billing.manage`, money |
  | Automations (`agency_automations`) | `workflow.manage` | Plans you sell (`agency_plans`) | `billing.manage`, money |
  | AI agents (`agency_ai_agents`) | `workflow.manage`, messaging | Rebilling (`agency_rebilling`) | `billing.manage`, money |
  | Usage (`agency_client_usage`) | `messaging.setup`, messaging | Usage (`agency_usage`) | `messaging.setup`, messaging |
  | Details and phone app (`agency_client_about`) | any member | Approvals (`agency_approvals`) | `approval.decide` |
  | Results (`agency_report`) | any member | Agents for other apps (`agency_agents`) | `agent.manage` |
  | Account template (`agency_client_account_template`) | `workflow.manage` | Activity (`agency_activity`) | `activity.read` |
  | Archive or delete (`agency_client_about`, `#archive`) | `client.archive` | Health (`agency_health`) | `messaging.setup`, messaging |
  | Phone and email (`agency_messaging`) | `messaging.setup`, messaging | Overview, Explore, Reports, Assistant, Plans (`workspace`, `dashboard`, `financials`, `work_chat`, `work_plans`) | any member |
  | Booking (`agency_booking`) | `capture.setup`, capture | Calendar, Outreach, Help, Account (`work_calendar`, `work_outreach`, `help_page`, `account`) | any member |
  | Website chat (`agency_chat`) | `capture.setup`, capture and messaging | Billing (`billing_home`) | `paywall_on` |
  | Sol answers (`agency_sol_replies`) | `messaging.setup`, messaging | Agency and workspace (`agency_more`) | any member |

- `ui_nav.NOTICE_ENDPOINTS` and `ui_nav.notice_action(value: Any, registered: Collection[str]) -> dict | None`: the
  checked `{"endpoint", "values", "fields", "word"}` or `None` (whitelist in the Global Constraints plus the ruling).

- [ ] **Step 1: failing tests** in `tests/test_ui_nav.py`, each with a literal expected table (not a copy of the rules
  above; the 1.6 to 1.8 deferred minor):
  ```python
  def test_top_bar_per_role_and_client():
      c = {"id": 7}
      assert keys(ui_nav.top_bar(ROLE_ACTIONS["owner"], ON, c)) == [("home", "agency_client", {"client_id": 7}),
          ("setup", "agency_setup", {"client_id": 7}), ("more", "agency_client_more", {"client_id": 7})]
      assert keys(ui_nav.top_bar(ROLE_ACTIONS["owner"], ON, None)) == [("home", "agency", {}), ("more", "agency_more", {})]
      assert [i.key for i in ui_nav.top_bar(ROLE_ACTIONS["staff"], ON, c)] == ["home", "more"]
  def test_row_shortcuts():
      assert ui_nav.row_shortcuts(ROLE_ACTIONS["owner"], ON) == [("Set up", "agency_setup"), ("Money", "agency_billing")]
      assert ui_nav.row_shortcuts(ROLE_ACTIONS["admin"], MONEY_OFF) == [("Set up", "agency_setup")]
      assert ui_nav.row_shortcuts(ROLE_ACTIONS["staff"], ON) == []
  def test_client_more_groups_literal():   # owner all on, staff all on, owner messaging off, owner capture off
      assert words(ui_nav.more_groups(ROLE_ACTIONS["staff"], ON, {"id": 7}, False)) == [
          ("Customers", ["Bring in a list", "Tags and fields", "Deals"]), ("Messages", ["Calls"]),
          ("This client", ["Details and phone app", "Results"]), ("Agency", ["Agency and workspace"])]
      # owner all on: the five groups word for word as spec 4.5; "Archive or delete" has anchor "#archive"
  def test_agency_more_groups_literal():   # owner paywall off has no Billing; paywall on adds it last in "You"
      assert words(ui_nav.more_groups(ROLE_ACTIONS["staff"], ON, None, False)) == [
          ("Clients", ["All clients", "Client templates"]), ("Team", ["Activity"]),
          ("Workspace", ["Overview", "Explore", "Reports", "Assistant", "Plans"]),
          ("You", ["Calendar", "Outreach", "Help", "Account"])]
  @pytest.mark.parametrize("role", ["owner", "admin", "staff", "client"])
  @pytest.mark.parametrize("features", MIXES)   # all on, each feature off, all off
  def test_every_more_item_is_allowed_for_that_role(role, features):
      # every item of top_bar, row_shortcuts and both more_groups needs an action in ROLE_ACTIONS[role] and an "on"
      # feature, checked against a literal RULES dict written in the test; every group has 1 to 5 items
  def test_notice_action_whitelist():
      ok = {"endpoint": "agency_client_archive", "values": {"client_id": 3}, "fields": {"archived": "0"}, "word": "Undo"}
      assert ui_nav.notice_action(ok, REGISTERED) == ok
      assert ui_nav.notice_action({"endpoint": "agency_ai_agents", "values": {"client_id": 3},
          "fields": {"op": "on", "workflow": 9}, "word": "Turn back on"}, REGISTERED) is not None
      for bad in (None, "x", {**ok, "endpoint": "agency_client_delete"}, {**ok, "values": {"client_id": "3"}},
                  {**ok, "values": {"client_id": True}}, {**ok, "values": {"client_id": 3, "agency_id": 1}},
                  {**ok, "fields": {"confirm_name": "x"}}, {**ok, "fields": {"archived": "2"}}, {**ok, "word": "Delete"},
                  {**ok, "endpoint": "agency_ai_agents", "fields": {"op": "make"}},
                  {**ok, "endpoint": "agency_message_stop", "values": {"client_id": 3, "conversation_id": 4, "message_id": 5},
                   "fields": {}, "word": "Stop it"}):   # agency_message_stop is not in REGISTERED in phase 2
          assert ui_nav.notice_action(bad, REGISTERED) is None
  ```
- [ ] **Step 2:** `python -m pytest tests/test_ui_nav.py -q` fails (names missing).
- [ ] **Step 3:** implement in `ui_nav.py` (tables as module tuples, like `_TILES`).
- [ ] **Step 4:** the file and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.3: `today.client_counts`, `today.find`, and the two parked Set up words

**Files:** modify `src/gambit/crm/today.py`, `tests/test_crm_today.py`.

**Interfaces:**
- Produces: `today.client_counts(crm, rt, actor, agency_id, client_ids, features) -> dict[int, dict[str, int | None]]`,
  `{client_id: {"waiting": n or None, "setup_left": n or None}}` for the given ids that the member can see (others are
  left out, not an error). `waiting` is the Answer tile's rule (distinct contacts with an unread conversation, a waiting
  Sol suggestion or a waiting agent draft), computed for all ids in one read with `GROUP BY client_id`, `None` without
  messaging or `message.read`. `setup_left` is the number of not done steps of `setup_steps(crm, None, ...)` when the
  member holds any of `SETUP_ACTIONS`, else `None`. `rt` is passed through to `setup_steps` (Today passes `None`).
- Produces: `today.find(crm, actor, agency_id, words, limit=20) -> list[dict]`, rows `{"client_id", "client_name",
  "contact"}`, from `CrmService.list_contacts(actor, agency_id, client_id, q=words, page=1)` over
  `visible_clients(actor, agency_id)` in their order (name), stopping at `limit` rows.
- Changes: `TEXTING_WORDS` equals `messaging_routes.A2P_LABELS`; the booking step's detail per the ruling.

- [ ] **Step 1: failing tests** (`messaging_support.World`, fixed `Clock`, `agency_support.member`):
  ```python
  def test_client_counts_waiting_and_setup_left(tmp_path, monkeypatch):
      # client A: one unread conversation, a Sol suggestion on a second, an agent draft for a contact with no
      # conversation; client B: nothing
      got = today.client_counts(w.crm, None, w.owner, w.a, [A, B], ON)
      assert got[A]["waiting"] == 3 and got[B]["waiting"] == 0
      assert got[A]["setup_left"] == len([s for s in today.setup_steps(w.crm, None, w.owner, w.a, A, ON) if not s["done"]])
      staff = today.client_counts(w.crm, None, w.staff, w.a, [A, B], ON)
      assert all(v["setup_left"] is None for v in staff.values())
      assert today.client_counts(w.crm, None, w.owner, w.a, [A], MESSAGING_OFF)[A]["waiting"] is None
      assert set(today.client_counts(w.crm, None, w.limited_staff, w.a, [A, B], ON)) == {A}   # hidden B left out
  def test_client_counts_reads_stay_bounded(tmp_path, monkeypatch):
      # 60 clients; with the phase 1 `counted` wrapper: statements <= 15 * 60 + 10, and the count of statements does not
      # grow when each client gets 20 more conversations
  def test_find_searches_every_visible_client(tmp_path):
      # "Ann Lee" in Valley Plumbing, "Ann Ray" in Bright Co, "Ann Zed" in another agency, "Ann Old" archived
      got = today.find(w.crm, w.owner, w.a, "Ann")
      assert [(r["client_name"], r["contact"]["first_name"] + " " + r["contact"]["last_name"]) for r in got] == [
          ("Bright Co", "Ann Ray"), ("Valley Plumbing", "Ann Lee")]
      assert {r["client_id"] for r in today.find(w.crm, w.limited_staff, w.a, "Ann")} == {VALLEY}
      # 25 matching contacts give 20 rows
  def test_texting_words_match_the_messaging_page():
      from gambit.web.messaging_routes import A2P_LABELS
      assert today.TEXTING_WORDS == A2P_LABELS
  def test_booking_detail_names_what_is_missing(tmp_path):
      # a person and an active type but no slug: "Choose a web address for booking"; a slug and no type:
      # "Add a person and a booking type"; both: done with an empty detail
  ```
- [ ] **Step 2:** `python -m pytest tests/test_crm_today.py -q` fails.
- [ ] **Step 3:** implement (one `_read` for the waiting counts; `find` is a loop over `list_contacts`).
- [ ] **Step 4:** the file and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.4: the frame components, three icons and the frame styles

**Files:** modify `src/gambit/web/templates/_ui.html`, `src/gambit/web/templates/_icons_app.html`,
`src/gambit/web/static/ui.css`, `src/gambit/web/templates/agency/home.html` (pass `row_id`), `tests/test_ui_components.py`,
`tests/test_ui_css.py`.

**Interfaces (spec 6.2):**
- `confirm(word, question, action, fields, yes_word, kind="danger", typed=None)`: `<details class="ui-confirm">`, its
  `<summary>` the word, a `<p>` with the question, one `<form method="post">` with the hidden `fields`, an optional typed
  text field (`typed=(label, name)`, `required`, `autocomplete="off"`, labelled) and one button `yes_word`.
- `notice(words, link=None, action=None)`: `<div class="ui-notice" role="status">`; `link` `{"href", "text"}`; `action`
  `{"href", "fields", "word"}` (the view builds `href` with `url_for`), one POST form with its hidden fields and one
  button with `i-undo`.
- `alert(words)`: `<div class="ui-alert" role="alert">`.
- `client_row(client, counts, shortcuts)`: `client` `{"name", "href", "phase_label", "archived"}`; `counts` as
  `client_counts`; `shortcuts` `[(word, href)]`. One `<li class="ui-row ui-client-row">` holding the main link
  (`ui-client-main`: name, phase label, "3 waiting" or "All answered", "2 set up steps left" or "Set up done", "Archived")
  and then each shortcut as `<a class="ui-shortcut">`.
- `topbar(picker, items)`: `picker` `{"word", "unread", "clients": [{"name", "href", "new"}], "all_href", "add_href" or
  None, "agencies": [{"agency_id", "agency_name"}], "agency_id", "switch_action", "csrf"}`; `items`
  `[{"key", "word", "icon", "href", "count", "current"}]`. Renders the picker `<details class="ui-picker">` and
  `<nav class="ui-tabbar" aria-label="Main">` with one `<a class="ui-tab">` per item, `aria-current="page"` on the current
  one; the Set up tab's accessible name is "Set up, 3 left", "Set up, Done" or "Set up".
- `row(..., row_id=None)` and `button(..., described_by=None)`: the ruling for Minor 6.
- Icons `i-more`, `i-find`, `i-undo` in `_icons_app.html` (stroke style, `viewBox="0 0 24 24"`, no `style`).
- `ui.css`: `.ui-topbar`, `.ui-picker`, `.ui-tabbar`, `.ui-tab`, `.ui-dot`, `.ui-client-row`, `.ui-client-main`,
  `.ui-shortcut`, `.ui-confirm`, `.ui-notice`, `.ui-alert`, `.ui-h1`, `.ui-foot`; under `@media (max-width: 639.98px)`
  the tab bar is `position: fixed; bottom: 0; left: 0; right: 0` with each tab a column (icon over word) and
  `.ui-agency` gets bottom padding for it; `min-height: var(--ui-touch)` on `.ui-tab`, `.ui-picker summary`,
  `.ui-shortcut`, `.ui-confirm summary`; `overflow-wrap: anywhere` on `.ui-picker summary` and `.ui-client-main`; the dot
  uses `--ui-bad` (non text, 3:1 on `--ui-card` and `--ui-bg`).

- [ ] **Step 1: failing tests:**
  ```python
  def test_confirm_is_a_disclosure_with_one_post_form():
      html = render('{{ confirm("Archive", "Archive Valley Plumbing? It leaves your client list. You can bring it back.", '
                    '"/agency/c/3/archive", {"csrf": "t", "archived": "1"}, "Yes, archive") }}')
      assert details_closed(html, "ui-confirm") and summary(html) == "Archive"
      [f] = forms(html); assert f.method == "post" and f.fields == {"csrf": ["t"], "archived": ["1"]}
      assert [b.words for b in f.buttons] == ["Yes, archive"] and "ui-button--danger" in html
      typed = render(... typed=("Type its name to confirm", "confirm_name"))
      assert labelled_field(typed, "confirm_name", required=True) and 'autocomplete="off"' in typed
  def test_notice_renders_words_link_and_one_action_form(): ...   # role="status"; link; one form, button "Undo", i-undo
  def test_alert_is_role_alert(): ...
  def test_client_row_has_one_main_link_and_labeled_shortcuts():
      html = render_row({"name": "Valley Plumbing", "href": "/agency/c/3", "phase_label": "Free week", "archived": False},
                        {"waiting": 3, "setup_left": 2}, [("Set up", "/agency/c/3/setup"), ("Money", "/agency/c/3/billing")])
      assert link_words(html) == ["Valley Plumbing Free week 3 waiting 2 set up steps left", "Set up", "Money"]
      assert main_choices(f'<main><ul class="ui-list">{html}</ul></main>') == 1 and text_links(...) == []
      # waiting 0 "All answered"; setup_left 0 "Set up done"; None hides each; archived adds "Archived"
  def test_topbar_items_current_and_unread_dot(): ...   # aria-label "Main"; aria-current on the current tab only;
      # "Set up, 3 left" / "Set up, Done" / "Set up"; unread -> span.ui-dot.nav-dot role="img" aria-label="New messages";
      # a client with new=True shows "New"; add_href None hides "Add a client"; two agencies give a POST form to
      # switch_action with a labelled select "agency_id" and a button "Switch"; one agency gives none
  def test_row_button_names_its_row(): ...   # row_id="r1": title id="r1", button aria-describedby="r1"
  def test_phase2_icons_exist(): ...   # i-more, i-find, i-undo as <symbol viewBox="0 0 24 24"> without style
  def test_ui_css_bottom_bar_on_phones_and_long_names():
      block = media_block(css, "(max-width: 639.98px)")
      assert rule(block, ".ui-tabbar")["position"] == "fixed" and rule(block, ".ui-tabbar")["bottom"] == "0"
      assert rule(css, ".ui-picker summary")["overflow-wrap"] == "anywhere"
  # test_ui_css_focus_and_touch_rules gains .ui-tab, .ui-picker summary, .ui-shortcut, .ui-confirm summary;
  # the contrast test gains --ui-bad on --ui-bg at 3:1 for the dot; the 30 KB budget still holds
  ```
- [ ] **Step 2:** `python -m pytest tests/test_ui_components.py tests/test_ui_css.py -q` fails.
- [ ] **Step 3:** write the macros, symbols and rules; Home passes `row_id="row-{{ loop.index }}"`.
- [ ] **Step 4:** both files, `tests/test_ui_templates.py`, `tests/test_ui_home.py` and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.5: the Set up page, and Add a client lands on it

**Files:** modify `src/gambit/web/agency_routes.py` (new `agency_setup`, `ENDPOINTS`, the `agency_client_new` redirect);
create `src/gambit/web/templates/agency/setup.html`, `tests/test_ui_setup.py`; modify
`src/gambit/web/templates/agency/client_new.html` (ruling), `tests/test_ui_templates.py` (`MIGRATED` gains
`agency/setup.html`, `agency/client_new.html`), and under R20 `tests/test_agency_web.py` (one fetch address, ledger line).

**Interfaces:**
- Produces: `GET /agency/c/<int:client_id>/setup`, endpoint `agency_setup`, `@guarded`: 404 unless
  `ui_nav.can_set_up(ROLE_ACTIONS[row["role"]])`; `steps = today.setup_steps(svc, app.config.get("MESSAGING_RUNTIME"),
  actor, agency_id, client_id, features)`; each step's href built as Home builds the Set up row (`AGENCY_WIDE` without
  `client_id`, plus `anchor`); renders `setup.html` through `client_page`.
- Changes: `agency_client_new` POST without an account template returns `redirect(url_for("agency_setup",
  client_id=cid))` when `ui_nav.can_set_up(can)`, else `url_for("agency_client", client_id=cid)`.
- Body (spec 8.3): `h1` via `heading` "Set up Valley Plumbing"; `meter(done, total)`; a `ui-list` of `step(...)` rows
  (each `<li>`); the main button "Next: {first left word}" to that step, or "All set. Go home" to `agency_client`.

- [ ] **Step 1: failing tests** in `tests/test_ui_setup.py` (demo messaging, money on, both AI switches on with
  `monkeypatch`):
  ```python
  def test_setup_page_lists_the_shown_steps_in_order(menv, world):
      html = owner.get(f"/agency/c/{c}/setup").get_data(as_text=True)
      assert h1(html) == "Set up Valley Plumbing" and "0 of 7 done" in visible_text(html)
      assert step_words(html) == ["Phone number", "Email from your domain", "Online booking", "Website chat",
                                  "Sol answers texts and chats", "AI agents", "Your brand"]
      assert step_buttons(html) == ["Set up"] * 7
      assert step_hrefs(html) == [u("agency_messaging"), u("agency_messaging") + "#m-mail", u("agency_booking"),
          u("agency_chat"), u("agency_sol_replies"), u("agency_ai_agents"), url("agency_brand")]
      assert main_button(html) == ("Next: Phone number", u("agency_messaging"))
      ui.verified_domain(...);  assert "1 of 7 done" in ... and step_buttons(...)[1] == "Open"
  def test_setup_page_detail_lines(menv, world):
      # "Texting registration: Not started"; a pending domain gives "Add the records at your domain host";
      # no slug gives "Choose a web address for booking"
  def test_setup_page_all_done_goes_home(tmp_path):
      # messaging, capture and money off, brand saved: "1 of 1 done", main button "All set. Go home" to agency_client
  def test_setup_page_is_private_and_scoped(menv, world):
      # staff 404; signed out goes to sign in; another agency's client 404; a client login 302 to /app; no-store;
      # "agency_setup" in PRIVATE_ENDPOINTS; /agency/c/99999999999/setup 404; an archived client 200 (ruling)
  def test_setup_page_has_2_main_choices_and_no_text_links(menv, world):
      assert main_choices(html) == 2 and text_links(html) == []
  def test_add_a_client_lands_on_set_up(env, owner):
      page = owner.get("/agency/clients/new").get_data(as_text=True)
      assert h1(page) == "Add a client" and [b.words for f in forms(page) for b in f.buttons] == ["Add"]
      assert main_choices(page) == 1
      got = post(owner, "/agency/clients/new", name="New Co", phase="prospect", timezone="America/Los_Angeles")
      assert got.status_code == 302 and got.headers["Location"].endswith(f"/agency/c/{new_id}/setup")
  ```
- [ ] **Step 2:** `python -m pytest tests/test_ui_setup.py -q` fails (404 on `/setup`, old redirect).
- [ ] **Step 3:** implement; move the fetch address in
  `test_create_client_with_default_template_shows_checklist`; write its R20 ledger line (old: `Location + "/about"`, new:
  `/agency/c/<id>/about`, assertions unchanged).
- [ ] **Step 4:** `python -m pytest tests/test_ui_setup.py tests/test_agency_web.py tests/test_account_templates_web.py
  tests/test_ui_templates.py -q` and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.6: Client More and Agency More

**Files:** modify `src/gambit/web/agency_routes.py` (two GET routes, `ENDPOINTS`); create
`src/gambit/web/templates/agency/more_client.html`, `agency/more.html`, `tests/test_ui_more.py`; modify
`tests/test_ui_templates.py` (`MIGRATED`).

**Interfaces:**
- Produces: `GET /agency/c/<int:client_id>/more` (`agency_client_more`, through `client_page`) and `GET /agency/more`
  (`agency_more`, through `render`), both `@guarded`, with `groups` from `ui_nav.more_groups(can, features, client,
  paywall_on=app.extensions["gambit"].billing is not None)`, each item's href `url_for(item.endpoint, **item.values) +
  item.anchor`.
- Body: `h1` "More" or "Agency and workspace"; one closed `<details class="ui-more-group">` per group, outside any card,
  its `<summary>` the group word, a `<ul>` of plain links.

- [ ] **Step 1: failing tests** in `tests/test_ui_more.py`:
  ```python
  def test_client_more_groups_and_links_for_an_owner(menv, world):
      assert summaries(html) == ["Customers", "Messages", "This client", "Set up pages", "Agency"]
      assert group_links(html, "This client") == [("Details and phone app", u("agency_client_about")),
          ("Results", u("agency_report")), ("Account template", u("agency_client_account_template")),
          ("Archive or delete", u("agency_client_about") + "#archive")]
      # every group's words exactly as spec 4.5
  def test_client_more_for_staff(menv, world):
      assert summaries(html) == ["Customers", "Messages", "This client", "Agency"]
  def test_agency_more_groups_and_links(menv, world, monkeypatch):
      assert h1(html) == "Agency and workspace"
      assert summaries(html) == ["Clients", "Money", "Team", "Workspace", "You"]
      assert "Billing" not in link_words(html)   # paywall off; an AgencyEnv with GAMBIT_PAYWALL=1 adds "Billing"
  def test_more_pages_have_5_closed_groups_and_no_text_links(menv, world):
      assert main_choices(html) == 5 and text_links(html) == [] and all_details_closed(html)
  def test_more_pages_are_private_and_scoped(menv, world): ...   # signed out, other agency 404, client login /app,
      # no-store, both endpoints in PRIVATE_ENDPOINTS
  def test_every_more_link_opens_for_its_member(menv, world): ...   # owner, admin, staff, all on: 200 or 302
  ```
- [ ] **Step 2:** `python -m pytest tests/test_ui_more.py -q` fails.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** the file, `tests/test_ui_templates.py` and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.7: the new agency frame

**Files:** rewrite `src/gambit/web/templates/agency/_layout.html`; modify `src/gambit/web/agency_routes.py` (`render()`
builds `frame`), `src/gambit/web/messaging_routes.py` (`messaging_nav` adds `messaging_unread_clients`); create
`tests/test_ui_frame.py`; modify `tests/test_ui_home.py` (replace the two phase 1 frame tests, ruling),
`tests/test_ui_templates.py` (`MIGRATED` gains `agency/_layout.html`).

**Interfaces:**
- Produces, inside `register_agency_routes`: `frame_values(actor, agency_id, row, rows, clients, client) -> dict`
  (`{"picker": ..., "items": ...}` in the `topbar` macro's shapes). Items from `ui_nav.top_bar`; `current` from
  `request.endpoint` (`home`: `agency_client` with a client or `agency` without; `setup`: `agency_setup`; `more`:
  `agency_client_more`, `agency_more`); the Set up count "N left" or "Done" from `today.setup_steps(svc, None, ...)`
  inside `try`/`except Exception` with `log.exception("Set up count failed")` and `count=None`; picker word the open
  client's name, else the agency name; `new` from `messaging_unread_clients`. `render()` passes `frame=...`.
- Layout outline: `<!doctype html>`, `<html lang="en">`, `<head>` with `_head.html`, `<title>` from the `title` block,
  then `app.css` (only while the Task 2.12 set is not empty; until then always), `product.css`, `workspace.css`,
  `agency.css`, `ui.css`; `<body class="app ui-agency">`, skip link to `#main`, `_icons.html`, `_icons_app.html`,
  `<header class="ui-topbar ui-frame">{{ topbar(...) }}</header>`, the demo banner when `mode == 'demo'`,
  `<main id="main">` with `<h1 class="ui-h1">{% block heading %}Today{% endblock %}</h1>`, `alert(suspended_notice)`,
  `notice(notice, notice_link, None)` (the action arrives in 2.8), `<div class="wk"><div class="wk-page">{% block body
  %}{% endblock %}</div></div>`, `</main>`, `<footer class="ui-foot">` with Privacy (`privacy`) and Terms (`terms`).
  No sidebar, no theme switch, no `product.js`, no other script.

- [ ] **Step 1: failing tests** in `tests/test_ui_frame.py`:
  ```python
  @pytest.mark.parametrize("path", ["/agency", "/agency/c/{c}", "/agency/c/{c}/contacts", "/agency/templates",
                                    "/agency/c/{c}/setup", "/agency/more"])
  def test_agency_pages_use_the_new_frame_not_base(menv, world, path):
      for gone in ('id="sidebar"', "data-theme-choice", 'class="ag-tabs', "wk-head", "product.js"): assert gone not in html
      assert html.index('class="ui-topbar ui-frame"') < html.index('<main id="main"')
      assert sheets(head) == ["gambit.css", "app.css", "product.css", "workspace.css", "agency.css", "ui.css"]
      assert html.count('id="i-home"') == 1 and html.count('id="i-money"') == 1
      assert count_h1(html) == 1 and 'href="#main"' in html
  def test_top_bar_items_with_and_without_a_client(menv, world):
      assert frame_tabs(home) == [("Home", u("agency_client")), ("Set up", u("agency_setup")), ("More", u("agency_client_more"))]
      assert re.fullmatch(r"Set up, \d+ left", tab_name(home, "Set up"))
      assert frame_tabs(today) == [("Home", "/agency"), ("More", "/agency/more")]
      assert [w for w, _ in frame_tabs(staff_home)] == ["Home", "More"]
      # aria-current="page": Home on agency_client and agency, Set up on agency_setup, More on both More pages
  def test_set_up_count_reads_done_when_nothing_is_left(tmp_path): ...   # features off, brand saved: "Set up, Done"
  def test_set_up_count_failure_still_draws_the_page(menv, world, monkeypatch, caplog):
      monkeypatch.setattr(today, "setup_steps", boom)
      assert got.status_code == 200 and tab_name(html, "Set up") == "Set up"
      assert any(r.levelname == "ERROR" and "Set up count failed" in r.getMessage() for r in caplog.records)
  def test_picker_lists_clients_all_clients_add_and_switch(menv, world):
      # two clients and a second agency: picker word is the open client's name ("Solwise Agency" on Today); links
      # "All clients" (/agency), each client (agency_client), "Add a client" (agency_client_new); a POST form to
      # agency_switch with select agency_id and button "Switch"; staff: no "Add a client"; one agency: no form;
      # an archived client is not listed; a client named with 200 characters renders escaped and whole
  def test_unread_dot_and_new_marks(menv, world): ...   # dot with aria-label "New messages" only while unread; "New"
      # beside the client with the unread text only
  def test_suspended_agency_alert_and_notice_link(menv, world):
      menv.svc.suspend_agency(agency, reason="test")
      # /agency, Home and Set up each show role="alert" with SUSPENDED_NOTICE above role="status";
      # session agency_notice "Saved." and agency_notice_link {"href": "/agency", "text": "Open it"} render as one
      # role="status" holding the words and that link, once
  def test_old_menu_is_gone(menv, world):
      assert {w for w, _ in frame_links(html)} <= {"Home", "Set up", "More", "All clients", "Valley Plumbing",
                                                    "Add a client", "Privacy", "Terms"} | set(client_names)
  def test_topbar_order_is_the_same_on_every_width(menv, world): ...   # one nav aria-label="Main" with tabs in the
      # order Home, Set up, More, after the picker; no second copy of the items for phones
  def test_agency_switch_still_opens_a_client_and_switches_agency(menv, world): ...   # POST client_id -> agency_client;
      # POST agency_id of the other agency -> /agency and the picker word is the other agency's name
  def test_frame_links_are_not_text_links(menv, world):   # replaces test_old_agency_frame_is_marked
      assert not set(href for _, href in frame_links(html)) & set(text_links(html))
  ```
- [ ] **Step 2:** `python -m pytest tests/test_ui_frame.py -q` fails (old layout).
- [ ] **Step 3:** implement; delete `test_old_agency_frame_is_marked` and `test_old_menu_says_home_and_about` with the
  ruling's ledger line; any other existing test that fails only because it read the old header or menu words gets an
  R20 ledger line naming it and the old and new words; a failing test on a route, status, permission or data is a bug in
  the frame, not a test to change.
- [ ] **Step 4:** `python -m pytest tests/test_ui_frame.py tests/test_ui_home.py tests/test_ui_shell.py
  tests/test_agency_web.py tests/test_messaging_web.py tests/test_white_label.py -q` and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.8: the notice action, and Undo after archiving a client

**Files:** modify `src/gambit/web/agency_routes.py` (`render()` pops `session["agency_notice_undo"]`; the archive branch of
`agency_client_archive` sets it), `src/gambit/web/templates/agency/_layout.html` (passes the action), `tests/test_ui_frame.py`.

**Interfaces:**
- Consumes `ui_nav.notice_action(value, registered=app.view_functions)`; on a value that is present but refused,
  `log.info("Notice action ignored")`. A checked value becomes `{"href": url_for(endpoint, **values), "fields":
  {"csrf": csrf_token, **fields}, "word": word}`.
- Produces: after an archive (`archived=1`), `session["agency_notice_undo"] = {"endpoint": "agency_client_archive",
  "values": {"client_id": client_id}, "fields": {"archived": "0"}, "word": "Undo"}` next to the notice "Client archived.".
  The restore branch (unchanged) answers "Client restored." at `safe_back(back, Home)`.

- [ ] **Step 1: failing tests:**
  ```python
  def test_archive_then_undo(menv, world):
      walk = ClickPath(owner).start(about_url)
      walk.open("Archive", within="body").submit("Yes, archive")   # About's confirm (Task 2.10) or a direct post here
      assert walk.url == "/agency" and "Client archived." in notice_text(walk.html)
      [f] = notice_forms(walk.html); assert f.action == f"/agency/c/{c}/archive" and f.fields["archived"] == ["0"]
      walk.submit("Undo", within="notice")
      assert get_client(c)["archived_at"] == "" and walk.url == f"/agency/c/{c}" and "Client restored." in walk.html
      assert notice_forms(owner.get("/agency").get_data(as_text=True)) == []   # shown once
  @pytest.mark.parametrize("bad", HOSTILE)   # the refused values of the 2.2 test, set with session_transaction
  def test_notice_action_whitelist_drops_anything_else(menv, world, bad, caplog):
      # sets agency_notice "Done." and agency_notice_undo bad; GET /agency: "Done." shows, no form in role="status",
      # an INFO record "Notice action ignored"
  def test_notice_action_turn_back_on_renders(menv, world): ...   # agency_ai_agents, op on, workflow 7 -> form action
      # /agency/c/<c>/ai-agents with op=on, workflow=7 and the button "Turn back on"
  ```
  (Until Task 2.10 the archive in `test_archive_then_undo` is a direct POST of `archived=1`; 2.10 switches it to the
  confirm.)
- [ ] **Step 2:** `python -m pytest tests/test_ui_frame.py -q` fails.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** the file, `tests/test_agency_web.py` and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.9: Today at `/agency`, with Find

**Files:** modify `src/gambit/web/agency_routes.py` (`agency_home` values; new `agency_find` GET and POST; `ENDPOINTS`;
one helper `needs_hrefs(rows)` shared with Home); rewrite `src/gambit/web/templates/agency/index.html`; create
`src/gambit/web/templates/agency/find.html`, `tests/test_ui_today.py`; modify `tests/test_ui_templates.py` (`MIGRATED`).

**Interfaces:**
- `agency_home` (route, `@guarded`, `wants_to_start`, the remembered client check and `archived` unchanged) adds:
  `active = [c["id"] for c in clients if not c["archived_at"]]`; `needs = today.needs_you(svc, actor, agency_id, active,
  features, svc._now(), limit=100 if request.args.get("needs") == "all" else 5)`; `counts = today.client_counts(svc,
  None, actor, agency_id, [c["id"] for c in rows], features)`; `shortcuts = ui_nav.row_shortcuts(can, features)` (none on
  archived rows).
- `POST /agency/find` (`agency_find`, `@guarded`): trims `q`; outside 2 to 200 characters `notice("Type at least 2
  letters.")`; else `_remember_search(_search_key(actor, 0), {"q": q})`; both redirect to `url_for("agency_find")`.
  `GET /agency/find`: `today.find(svc, actor, agency_id, wanted["q"])` when a search is kept, else no rows; renders
  `find.html` (heading "Find a customer", the Find form with the kept words as its value, the results list per the
  ruling).
- Body (spec 8.1): `h1` "Today"; card "Needs you" with a count pill (rows shown plus `more`), a `ui-list` of rows (sub line
  "Client name: detail", `row_id`), the empty "Nothing needs you right now.", the text link "N more need you" (or "1 more
  needs you") to `/agency?needs=all`, hidden under `needs=all`; a card with the Find form (label "Find a customer", field
  `q`, button "Find", posting to `agency_find`; hidden without clients); card "Your clients": a `ui-list` of `client_row`
  and the button "Add a client" (owners, admins); the empty states of the ruling; the text link "Show archived clients"
  or "Hide archived clients".

- [ ] **Step 1: failing tests** in `tests/test_ui_today.py`:
  ```python
  def test_today_shows_needs_you_find_clients_and_add(menv, world):
      # Valley Plumbing and Bright Co; an unread text to Bright Co older than one to Valley Plumbing
      assert h1(html) == "Today" and pill(card_of(html, "Needs you")) == "2"
      first, second = rows_in(card_of(html, "Needs you"))
      assert sub(first).startswith("Bright Co: ") and button(first) == ("Answer", conversation_url + "#reply")
      clients = rows_in(card_of(html, "Your clients"))
      assert main_words(clients[0]).startswith("Bright Co ") and "1 waiting" in main_words(clients[0])
      assert re.search(r"\d+ set up steps left", main_words(clients[0]))
      assert shortcuts(clients[0]) == [("Set up", u("agency_setup", bright)), ("Money", u("agency_billing", bright))]
      assert link(html, "Add a client") == "/agency/clients/new" and text_links(html) == ["/agency?archived=1"]
      [find] = [f for f in forms(html) if f.action == "/agency/find"]
      assert labelled(html, "q") == "Find a customer" and [b.words for b in find.buttons] == ["Find"]
  def test_today_needs_all_and_more_link(menv, world): ...   # 7 rows: 5 and "2 more need you" -> /agency?needs=all;
      # needs=all: 7 rows, no more link; needs=x: 5 rows
  def test_today_rows_per_role_and_features(tmp_path, monkeypatch):
      # staff: no shortcuts, no "set up steps left", no "Add a client", no approval or invoice rows;
      # money off: no Money shortcut; messaging off: no "waiting" words and no conversation rows
  def test_today_with_zero_one_and_many_clients(tmp_path, monkeypatch):
      # zero, owner: "Add your first client." with button "Add a client", no Find form, "Nothing needs you right now."
      # zero, staff: "No clients yet. Ask an owner to add one."
      # one client: GET /agency answers 200 (never a redirect, R2) and lists it
      # 60 clients, each with an unread text: 60 client rows, 5 Needs you rows, "55 more need you", needs=all 60 rows;
      #   main_choices <= 5, text_links <= 2; statements for the GET <= 15 * 60 + 40 (the `counted` wrapper)
  def test_today_archived_view(menv, world): ...   # ?archived=1 lists the archived client with "Archived" and no
      # shortcuts; text link "Hide archived clients" -> /agency; an archived client's unread text is never a row
  def test_today_choices_and_text_links(menv, world): ...   # owner with rows: main_choices == 4; staff <= 4
  def test_find_searches_every_visible_client_and_keeps_words_off_the_address(menv, world, caplog):
      got = post(owner, "/agency/find", q="Ann")
      assert got.status_code == 302 and got.headers["Location"].endswith("/agency/find") and "Ann" not in got.headers["Location"]
      html = owner.get("/agency/find").get_data(as_text=True)
      assert [(title(r), sub(r)) for r in rows_in(card_of(html, "Find a customer"))] == [("Ann Ray", "Bright Co"),
                                                                                     ("Ann Lee", "Valley Plumbing")]
      # each row's "Open" goes to agency_contact; limited staff see only theirs; q="A" and q of 201 letters give the
      # notice "Type at least 2 letters."; no log record holds "Ann"; no-store; agency_find in PRIVATE_ENDPOINTS;
      # a POST without csrf 403; main_choices(html) == 2; a fresh session's GET shows only the form
  ```
- [ ] **Step 2:** `python -m pytest tests/test_ui_today.py -q` fails.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** `python -m pytest tests/test_ui_today.py tests/test_agency_web.py tests/test_agency_signup.py
  tests/test_account_templates_web.py tests/test_messaging_web.py -q` and the full suite pass
  (`test_member_sees_nav_and_list` still finds "Acme Plumbing" and "Free week").
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.10: About regrouped into 5 cards

**Files:** modify `src/gambit/web/templates/agency/client.html` (regroup), `tests/test_ui_templates.py` (`MIGRATED` gains
`agency/client.html`), `tests/test_ui_frame.py` (`test_archive_then_undo` uses the confirm); create `tests/test_ui_about.py`.

**Interfaces:** every form keeps its action, method, `op`, fields and `back` (phase 1 Task 1.13); only grouping, classes
and copy change (spec 4.6 and 8.5):
- "Details": the details form, button "Save".
- "Phone app for the owner" (owners, admins): `op=invite_app`, field "Their email", button "Give access", line "They
  sign in on their phone with this email."
- "Sales steps": one closed `<details>` "Show sales steps" holding the phase form, the checklist and its tick forms
  (`id="checklist"` kept) and the add item form.
- "Template" (as today's rules): "Copy in a template" with "Apply" (`op=apply`); for owners and admins a closed
  `<details>` "Save as a template" with the field "Template name" and "Save" (`op=create`).
- "Archive or delete" (`id="archive"`, owners and admins): `confirm("Archive", "Archive Valley Plumbing? It leaves your
  client list. You can bring it back.", archive, {"csrf", "archived": "1", "back"}, "Yes, archive")` or, archived, the
  Restore button (`archived=0`, `back`); `confirm("Delete", "Delete Valley Plumbing and all its customers for good? Type
  its name to confirm.", delete, {"csrf"}, "Delete for good", typed=("Type its name to confirm", "confirm_name"))`, with
  the phone numbers sentence inside when messaging is on.

- [ ] **Step 1: failing tests:**
  ```python
  def test_about_has_five_cards_for_an_owner(menv, world):
      assert h1(html) == "About Valley Plumbing"
      assert card_headings(html) == ["Details", "Phone app for the owner", "Sales steps", "Template", "Archive or delete"]
      assert card_of(html, "Archive or delete").attrs["id"] == "archive"
      assert main_choices(html) == 5 and text_links(html) == []
  def test_about_cards_hold_their_forms(menv, world):
      # invite: labelled "Their email", button "Give access", the line; Sales steps: closed details "Show sales steps"
      # holding agency_client_phase, agency_checklist_item and agency_checklist_add forms; Template: "Apply" and a
      # closed details "Save as a template" with "Template name" and "Save"
  def test_about_confirms_archive_and_delete(menv, world):
      # the two questions and yes words above; archived=1 and back hidden; confirm_name required; with messaging on
      # "phone numbers are released" sits inside the delete confirm; a wrong name posted gives the existing refusal
      # notice and the client stays
  def test_about_archived_client_shows_restore(menv, world): ...   # Restore (archived=0) in place of the archive
      # confirm, the delete confirm still there; staff on an archived client: no Archive or delete card
  def test_about_for_staff(menv, world): ...   # cards ["Details", "Sales steps", "Template"] with a template saved;
      # no invite, no "Save as a template", no archive or delete; main_choices <= 5
  ```
  The phase 1 tests `test_about_page_keeps_every_overview_form`, `test_about_forms_come_back_to_about`,
  `test_about_is_private_and_scoped`, and the existing `test_client_delete_page_releases_numbers` and
  `test_phase2_staff_cannot_edit_agents_or_templates_but_may_apply` pass unchanged.
- [ ] **Step 2:** `python -m pytest tests/test_ui_about.py -q` fails.
- [ ] **Step 3:** rewrite `client.html` with the macros; switch `test_archive_then_undo` to `open("Archive")` and
  `submit("Yes, archive")`.
- [ ] **Step 4:** `python -m pytest tests/test_ui_about.py tests/test_ui_home.py tests/test_ui_frame.py
  tests/test_agency_web.py tests/test_messaging_web.py tests/test_phase2_crm_fixes.py tests/test_client_app.py -q` and the
  full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.11: the sign in landing

**Files:** modify `src/gambit/web/app.py` (`login`, `login_submit`, new `_landing_for(user) -> str`),
`src/gambit/web/agency_routes.py` (`landing_for(user) -> str | None` and `app.extensions["agency_landing"]`); create
`tests/test_ui_landing.py`.

**Interfaces:**
- `login` GET: `asked = request.args.get("next") or session.get("after_signup") or ""`; `nxt =
  auth_security.safe_redirect(asked, default="") if asked else ("/app" if g.get("host_agency") is not None else "")`.
- `login_submit`: `explicit = request.form.get("next") or ""`; `nxt = auth_security.safe_redirect(explicit, default="")
  if explicit else ""`; `again(...)` renders that `nxt`; after `session.clear()` and the new session values,
  `nxt = nxt or _landing_for(user)`.
- `_landing_for(user)`: `/app` on a connected domain; else the hook's answer inside `try` (`log.exception("Sign in landing
  lookup failed")` on any exception), else `/workspace`.
- `landing_for(user)`: `rows = service().memberships_for(user.id, user.email, user.email_confirmed)`; none gives `None`;
  `rows[0]["role"] == "client"` gives `/app`; else `visible_clients(Actor.user(user.id), rows[0]["agency_id"])` (not
  archived): exactly one gives `/agency/c/<id>`, else `/agency`.

- [ ] **Step 1: failing tests** in `tests/test_ui_landing.py` (`AgencyEnv`, `FakeAuthClient`; each signs up and confirms
  the user, then GETs `/login`, reads the hidden `next` with `forms()`, and posts the form back with the password):
  ```python
  def test_login_form_carries_no_next_unless_asked(env):
      assert hidden_next(get("/login")) == ""
      assert hidden_next(get("/login?next=/agency/c/5/billing")) == "/agency/c/5/billing"
      # with session after_signup "/plans" the hidden next is "/plans"
  @pytest.mark.parametrize("case, expected", [
      ("several clients", "/agency"), ("one client", "/agency/c/{c}"), ("one active one archived", "/agency/c/{c}"),
      ("no clients", "/agency"), ("client login", "/app"), ("client then staff", "/app"), ("staff then client", "/agency"),
      ("no agency", "/workspace")])
  def test_landing_after_sign_in(tmp_path, case, expected):
      # "client then staff": agency 1 invites the email as a client login (invite_client_user), agency 2 adds it as
      # staff; precondition memberships_for(...)[0]["role"] == "client"
      assert response.status_code == 302 and response.headers["Location"].endswith(expected.format(c=c))
  def test_asked_and_unsafe_next(env): ...   # ?next=/agency/c/5/billing lands there; "//evil.example" and
      # "https://evil.test/x" land on the computed landing
  def test_landing_lookup_failure_falls_back(env, monkeypatch, caplog):
      monkeypatch.setitem(env.app.extensions, "agency_landing", boom)
      # lands on /workspace; an ERROR record "Sign in landing lookup failed"; sign in itself succeeds
  def test_again_keeps_the_posted_next(env): ...   # wrong password: hidden next "" stays ""; "/agency/c/5/billing" stays
  ```
  The existing `test_untrusted_redirect_is_rejected` (no agency, lands on `/workspace`) and
  `test_sign_in_on_a_connected_domain_is_branded` pass unchanged.
- [ ] **Step 2:** `python -m pytest tests/test_ui_landing.py -q` fails (every landing is `/workspace`).
- [ ] **Step 3:** implement.
- [ ] **Step 4:** `python -m pytest tests/test_ui_landing.py tests/test_auth.py tests/test_white_label.py
  tests/test_agency_signup.py tests/test_access_code.py tests/test_client_app.py -q` and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.12: the Q9 link and form tests, the page scans, and the `app.css` class test

**Files:** create `tests/test_ui_links.py`; modify `tests/test_ui_templates.py`; fix templates or views only where a test
finds a gap.

**Interfaces:** consumes everything above. `MIGRATED` ends as `["_ui.html", "agency/home.html", "agency/_layout.html",
"agency/index.html", "agency/setup.html", "agency/more_client.html", "agency/more.html", "agency/client.html",
"agency/find.html", "agency/client_new.html"]`. `PHASE2_PAGES` in the test: Today, Today `needs=all`, Home, Set up,
Client More, Agency More, About, Find with a search kept, Add a client.

- [ ] **Step 1: failing tests** (written after the code, P10: each is checked once by breaking a link or rule on purpose,
  seeing it fail, then restoring; the report says which):
  ```python
  @pytest.mark.parametrize("which", FEATURE_SETS)   # all on, messaging off, capture off, money off, agents off, replies off
  def test_q9_every_link_opens(tmp_path, monkeypatch, which):
      # world as test_home_per_role_and_feature_set; for owner, admin and staff, every href in the frame and the body of
      # each PHASE2_PAGES page the member can open answers 200 or 302 (never 403 or 404); staff never see agency_setup
  @pytest.mark.parametrize("role", ["owner", "admin", "staff"])
  def test_q9_every_form_posts_as_a_browser_would(tmp_path, monkeypatch, role):
      # for each form shown on Today, Find, the picker (Switch, with two agencies), the notice (Undo), Home of an
      # archived client (Restore) and About: a fresh AgencyEnv and world, the page fetched, the form posted with
      # forms() defaults plus csrf; the answer is not 403 or 404; the delete confirm with an empty name answers its
      # refusal notice and the client stays (phase 1 Minor 9)
  def test_client_login_is_sent_to_the_app_from_every_new_page(menv, world):
      # GET /agency/c/<c>/setup, /agency/c/<c>/more, /agency/more, /agency/find and POST /agency/find: 302 to /app
  def test_phase2_pages_have_at_most_5_choices_and_2_text_links(menv, world): ...   # owner and staff on PHASE2_PAGES
  def test_phase2_pages_read_well(menv, world): ...   # one h1, a label or aria-label on every field, every svg
      # aria-hidden, the skip link, exactly one aria-current="page" in the tab bar
  def test_phase2_pages_keep_the_csp(menv, world): ...   # every inline script carries this response's nonce; no on*
      # attribute; no style attribute anywhere in the page; no <script src> other than gambit.js
  def test_phase2_words_made_in_python_have_no_dashes(menv, world, monkeypatch): ...   # Today rows of every kind,
      # client row words, Set up details and the frame count: visible text minus customer data has no -, en or em dash
  def test_agency_templates_using_app_css_classes():
      assert app_css_classes_in_agency_templates() == {"btn", "btn-danger", "btn-danger-link", "btn-secondary",
                                                       "btn-small", "card", "hint"}   # may only shrink (3a to 3f)
  def test_app_css_is_linked_exactly_while_agency_templates_use_it(menv, world):
      assert ("app.css" in sheets(head_of("/agency"))) == bool(app_css_classes_in_agency_templates())
  ```
- [ ] **Step 2:** `python -m pytest tests/test_ui_links.py tests/test_ui_templates.py -q` fails where a gap exists.
- [ ] **Step 3:** fix the gaps (the layout's `app.css` link becomes conditional on a value `render()` computes once per
  process from the same scan the test uses, or stays unconditional with the test asserting the set is not empty;
  choose the second unless the set is empty).
- [ ] **Step 4:** both files and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.13: click paths from Today, and the phase 2 paths from Home

**Files:** modify `tests/test_ui_click_paths.py` (fix the views only where a path finds a gap).

Every test asserts `presses <= 3` and the exact count. Today starts with `ClickPath(client).start("/agency")`; the world
has two clients, so Today is not skipped (R2).

- [ ] **Step 1: failing tests:**
  ```python
  @pytest.mark.parametrize("start", ["home", "today"])
  def test_task1_plain_message_sol_and_agents_off(menv, world, monkeypatch, start):   # spec 15 name; today: the
      # text is rows_in(card_of(html, "Needs you"))[0]; link("Answer") (1); submit("Send text", body="On our way") (2)
  def test_task1_draft_from_today(menv, world, monkeypatch): ...   # Sol suggestion: "Check and send" then "Send": 2
  def test_task1_agent_draft_from_today(menv, world, monkeypatch): ...   # agent draft with a conversation: 2
  def test_task2a_calendar_from_today(menv, world): ...   # link("Valley Plumbing") (1), link("Calendar") (2)
  def test_task3a_add_customer_from_today(menv, world): ...   # client row, Customers, submit("Add", first_name="Ann"): 3
  def test_task3b_find_customer_from_today(menv, world):
      walk = ClickPath(owner).start("/agency").submit("Find", q="Ann Lee")
      walk.link("Open")   # the one result
      assert walk.url == f"/agency/c/{c}/contacts/{ann}" and walk.presses == 2
  def test_task5b_who_paid_from_today(menv, world): ...   # link("Money") shortcut (1); the paid $249.00 invoice shows "Paid"
  def test_task6a_new_client_from_today(menv, world): ...   # link("Add a client") (1), submit("Add", name="New Co") (2),
      # lands on /agency/c/<new>/setup
  def test_task6a_new_client_from_home(menv, world): ...   # open("Valley Plumbing", within="frame") (1),
      # link("Add a client") (2), submit("Add", name="New Co") (3), lands on Set up
  def test_task6b_what_is_left_from_today(menv, world): ...   # 0 presses: "N set up steps left" on the row;
      # link("Set up") shortcut (1) shows the step list
  def test_task6b_what_is_left_from_home(menv, world): ...   # 0 presses: the meter and the tab "Set up, N left"
  def test_task7_this_month_from_today(menv, world): ...   # link("Valley Plumbing") (1): Leads, Booked, Paid, Reviews asked
  ```
  Phone counts equal desktop: same HTML, the bottom bar is CSS only (Task 2.7's order test).
- [ ] **Step 2:** `python -m pytest tests/test_ui_click_paths.py -q` fails until Today and the frame are right (any test
  that passes at once is checked by breaking its link on purpose, then restored).
- [ ] **Step 3:** fix what the paths find.
- [ ] **Step 4:** the file and the full suite pass.
- [ ] **Step 5:** Snapshot (no commit; the controller records the tree).

#### Task 2.14: screens, full suite, independent review, one fix pass, the owner

- [ ] Screens (outside the suite): a new `.agents/tasks/solwise-ui-revamp/capture/test_capture_after_phase2.py` on the
  pattern of `test_capture_after_phase1.py`, with `REPO` set to `.worktrees\ui-revamp-phase2` and the import check, saves
  Today (owner with rows across clients, staff, zero clients), Home in the new frame, Set up, Client More, Agency More,
  About (owner, archived), Find results and Add a client. Shoot desktop (1280) with `capture/shoot.ps1` and phone (390)
  with Chrome DevTools device emulation (the 1.17 ruling: headless Chrome lays out 390 at 526 px) into
  `.agents/tasks/solwise-ui-revamp/screens/after-phase2/`. Verify the files exist and `git status --short` in the
  worktree shows only the files listed under Files.
- [ ] `python -m pytest -q` from the worktree is green; record the passed count in the ledger.
- [ ] Independent review: a separate reviewer (not the author), on the most capable model, reads the phase 2 tree diff
  against this plan and the spec (R1, R2, R13, R14, R20, R22, sections 4.1, 4.2, 4.4 to 4.6, 5, 8.1, 8.3 to 8.5, 8.10,
  10, 11, 13, 14), checks that every page the old menu reached is reachable from More or the top bar, every route,
  endpoint name and permission still works, the notice whitelist matches 4.1, the landing matches 8.10 and finding 7,
  and the ledger lines exist. Findings go to `.agents/tasks/solwise-ui-revamp/phase2-review.md`.
- [ ] One fix pass: each finding gets a failing test first, or a `Ruling:` line if it is not changed; the full suite is
  green again.
- [ ] Show the owner the screenshots and the summary, with a short checklist.
- [ ] Pre deploy gate, only after the owner says to deploy: full suite green; a backup on the server
  (`sudo docker compose exec -T app python -m gambit.backup create --keep 14 && ls -l /srv/solwise/data/backups`);
  then the checks in `docs/deploy-lightsail.md` part 8: copy the approved commit (part 4),
  `sudo docker compose up -d --build`, `sudo docker compose ps` (app up and healthy),
  `sudo docker compose logs --tail 100 app` (no errors), `/healthz` answers 200, the new backup is listed, and a page
  check of `/login` (sign in lands on Today or Home), `/agency`, one client Home, its Set up and More, and `/app`.
- [ ] Stop for the owner's OK before any commit, push or deploy.

## Self review

- **Spec coverage.** 4.1 frame: Tasks 2.4, 2.7, 2.8 (top bar, bottom bar, picker, unread dot and "New", suspended alert,
  notice and its link, notice action and whitelist, what is kept from `base.html`). 4.2 and 8.1 Today: 2.3, 2.9 (Needs
  you across clients with New message rows first, `needs=all`, Find with `agency_find` and R13, client rows with both
  shortcuts, Add a client, archived link). 4.4 and 8.3 Set up: 2.3, 2.5. 4.5 and 8.4 More: 2.2, 2.6. 4.6 and 8.5 About:
  2.4 (`confirm`), 2.10. 5 (every page placed, nothing deleted): 2.2's rule table, 2.6, 2.7's `test_old_menu_is_gone`,
  2.12's Q9 test. 6.2 (`client_row`, `confirm`, `notice`, `alert`, `topbar`): 2.4. 6.3 icons: 2.4. 6.5 (`app.css`): 2.12
  and the ruling. 7 (`client_counts`, `find`, `top_bar`, `more_groups`, `row_shortcuts`): 2.2, 2.3. 8.9 last bullet: 2.5.
  8.10 and R14: 2.11. 10 (Undo after archive; confirm before archive and delete): 2.8, 2.10. 11 (`agency_setup` 404,
  `needs`, `agency_find q`, notice whitelist, landing lookup, "Set up count failed"): 2.5, 2.7, 2.8, 2.9, 2.11. 12 paths
  1, 2a, 3a, 3b, 5b, 6a, 6b, 7: 2.13 (2b, 4a, 4b, 5a stay with 3b, 3e, 3d). 13 counts: 2.5, 2.6, 2.9, 2.10, 2.12. 14:
  2.4, 2.12. 15 (Q9, click paths, sign in tests, copy scans): 2.11 to 2.13. 16 and 17: 2.14 and the many clients test.
  Design review findings 2 (Add a client 1, Find results 2), 7 and 11 (2.11), 9 (2.12), 13 (2.7 ruling); 4 acted on
  (shortcuts and Find ship with their endpoints in 2.5 and 2.9). Parked phase 1 items: Minor 6 (2.4), Minor 9 (2.12), the
  loose first row (2.1), About form and link checks (2.10, 2.12), the 1.11 words (2.3).
- **Step scan.** Every task has Files, Interfaces, a failing test with the spec's words, a run that fails for a named
  reason, the implementation's signatures and pinned values, a passing run that includes the full suite, and the
  Snapshot step. Bodies are given only where the spec fixes the code (8.10's landing lines) or the copy.
- **Type consistency.** `NavItem` and `Group` from 2.2 feed 2.6 and 2.7; `client_counts` values (`waiting`,
  `setup_left`, either `None`) match the `client_row` macro (2.4) and Today (2.9); `notice_action` returns the shape 2.8
  turns into the macro's `{"href", "fields", "word"}`; `SETUP_ACTIONS` lives in `today.py` and `ui_nav.can_set_up` reads
  it, so no import cycle; `ClickPath.open` and `within` (2.1) are what 2.8, 2.10 and 2.13 call.
- **Review focus.** Each of the five classes names its pinning test and owning task above, and every one of those tests
  appears in its task's Step 1.
- **Proportion.** The plan names files, signatures, rules and assertions; it does not restate the code it changes, and
  it points at spec sections for copy and tables instead of copying them, except where a test needs the literal words.

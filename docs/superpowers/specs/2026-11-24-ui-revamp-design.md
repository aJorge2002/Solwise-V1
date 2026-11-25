# UI revamp: a home for each client, one Set up list, one More page (2026-11-24)

Owner: "a revamp in UI. Make it simpler and much easier to maneuver. A 5 year old should be able to use it without
removing the value of the product." Direction A was picked on 2026-11-24 with yes to questions 2 to 9 (question 6
narrowed by the owner). Phase 1 audit: `.agents/tasks/solwise-ui-revamp/brainstorm.md`. Ledger with every `Ruling:`
line: `.agents/tasks/solwise-ui-revamp/progress.md`. Mockup: `.agents/tasks/solwise-ui-revamp/mockups/A-tiles-home.html`.
Design review of the first pass: `.agents/tasks/solwise-ui-revamp/design-review.md` (responses in section 19).

Status: design only (second pass, plus the owner's fixes of 2026-11-24: R27 and the exact R22). No code, commit, push or
deploy until the owner approves this spec's plan and then each phase. The owner confirmed R1 and R22 on 2026-11-24
(section 3), so planning has started: `docs/superpowers/plans/2026-11-24-ui-revamp.md`, phase 1 waiting for approval.
The other second pass findings (2 and 4 to 21 in `design-review.md`) are settled per phase in the plan.

## 1. Goals and the bar

The bar ("a five year old can use it"):

- One clear thing to do on every screen.
- Big buttons with a word and an icon; pictures and counts instead of paragraphs.
- At most 5 main choices at a time (counting rules in section 13, R22).
- Nothing a person needs daily is hidden; power settings move behind Set up or More, never away.
- Every action is undoable or confirmed in plain words.
- Works with one thumb on a phone (48 px touch targets, 44 px the floor; the top bar becomes a bottom bar on narrow
  screens).
- The value stays: every page, endpoint and form that exists today stays reachable (sections 5 and 8 place all of them).

Done when: every task in section 12 takes 3 or fewer presses on desktop and phone from both starting screens (the client
Home and Today), no screen offers more than 5 main choices, every existing feature is reachable, the full suite is green,
and the owner has seen it live.

How presses are counted (same rule as the audit): one press of a link, button, tab, menu button, disclosure or time
button is one click. Typing is free. Two starting screens are counted (R1): the client Home (`/agency/c/<id>`, where a
one client agency lands and where the top bar's Home goes) and Today (`/agency`, where an agency with several clients
lands under Q2). Every task meets 3 from both.

## 2. Owner rulings (final, 2026-11-24)

1. Direction A: the client Home at the existing `/agency/c/<id>` (`agency_client`) with 4 tiles (Answer, Calendar,
   Customers, Money), each with a count and an icon; a Needs you list of at most 5 rows (new messages first, added by
   the owner on 2026-11-24 as R27; then Sol replies, agent drafts, missed calls, late invoices, approvals), each with
   one big button; a This month band (Leads, Booked, Paid, Reviews);
   a Set up meter ending in one Next button. Top bar with 4 choices: client picker, Home, Set up (with "N left"), More.
   Today's Overview content moves to More, This client. One Set up page with 7 steps (phone, email, booking, chat,
   Sol, agents, brand). A More page in plain groups with every other page. Works without JavaScript.
2. Q2: agency members land on `/agency` showing Today, or go straight to the client Home when the agency has one client.
3. Q3: the workspace sidebar (Explore, Reports, Assistant, Plans, Tasks, Calendar, Outreach, Help, Account) moves into
   More for agency members.
4. Q4: a job card's Start button makes the agent right away with the card's example prompt, set to approve each
   message, editable later.
5. Q5: New invoice gets a Send now button with a plain words confirm ("Send $249 to ann@x.example?").
6. Q6 (narrow): client logins (phone app) may Send or Skip only approve each drafts (Sol's suggestions and agent
   drafts) for their own business, as its own new narrow permission with tests. No other client permission widens.
7. Q7: a new member page books a customer with the same booking rules as `/b` (new route; old routes unchanged).
8. Q8: plain words confirm before delete, archive and send to a list; Undo only where the queue can still stop a
   message. This spec decides which actions (section 10), from the queue code.
9. Q9: staff never see a tile, step or More item they cannot use (no button leads to a 403 or 404).

## 3. Decisions beyond the rulings (each is a `Ruling:` line in the ledger)

Confirmed by the owner on 2026-11-24 (they shape the DONE check):

- R1. Presses are counted from both starting screens: the client Home and Today. Every task is 3 or fewer from both
  (section 12). Today meets 3 because each client row carries two small shortcuts, "Set up" and "Money" (section 8.1).
  Owner, 2026-11-24: "yes, count presses from both Home and Today with the Set up and Money shortcuts on Today rows".
- R22. Main choices are counted by this exact rule. `main_choices(html)` in `tests/ui_helpers.py` implements it with
  the standard library's `html.parser` only, `text_links(html)` returns the text links from the same walk, and
  `tests/test_ui_helpers.py` has one unit test per clause. A screen passes when `main_choices(html)` is 5 or less and
  `text_links(html)` holds at most 2 links.
  1. Scope. Only what sits inside `<main>` is read; a page without `<main>` is an error. Inside it, the frame is
     skipped with everything it holds: any element with the class `ui-frame` (the top bar with the client picker, the
     phone bottom bar, the app tab bar and, while phase 1 still uses the old agency layout, its header and client
     menu) and the notice and alert lines (`role="status"`, `role="alert"`) with their one action.
  2. Pressable things. A link is an `<a>` with an `href`; a button is a `<button>` or an `<input>` of type `submit`,
     `image`, `button` or `reset`; a disclosure is a `<details>`, pressed through its `<summary>`. Fields (every other
     `<input>`, `<select>`, `<textarea>`) and labels never count, so a form counts only through its buttons: a form
     with its submit counts 1, and each further button in it 1 more. Nothing else is pressable. An action is a
     button, a link with the class `ui-button`, or a tile, list or set (clause 3).
  3. Owners. A tile (`ui-tile`), a list of like rows (`ui-list`), a set of filter links (`ui-filters`), a set of time
     buttons (`ui-times`), a pager (`ui-pager`) and a closed `<details>` (no `open` attribute) each own everything
     inside them, which is never counted again: each row's one big button, a Today client row's two small shortcuts,
     a row's `<details>` "More", the links and forms in a closed disclosure. When owners nest, the outermost one owns.
     A tile, a list and a set are one action each, however many rows, links or buttons they hold. A pager (the
     Previous and Next links) is no action; it belongs to the list it pages.
  4. Disclosures. A closed `<details>` counts 1 for its summary when it is in no card (clause 6), and inside a card it
     is the card's one choice only when the card has no action (clause 5). An open `<details>` counts as if it were a
     `<div>`: its summary counts 0 and what it holds is counted where it sits.
  5. Cards. A card (`ui-card`) counts its actions, that is the actions inside it that are not inside an owner (so not
     those in its closed `<details>`). A card with no action counts 1 when it holds a closed `<details>` and 0
     otherwise (an information card such as This month). A card inside a card is part of the outer card; an element
     with an owner class is an owner, not a card.
  6. Outside cards. Each action and each closed `<details>` that is in no card and not inside an owner counts 1. A
     form outside any card therefore counts 1 for its submit and 1 more for each further button.
  7. Text links. A link that is not an action (no `ui-button` or `ui-tile` class), not inside an owner and outside the
     frame is a text link, in a card or not. Text links are not main choices; `text_links(html)` returns them, and a
     screen shows at most 2.
  Worked examples:
  - Client Home: 4 tiles (4); a Needs you card holding a `ui-list` of 5 rows, each with one big button, and the text
    link "3 more need you" (1); a This month card with 4 numbers and the text link "See all results" (0). Main
    choices 5, text links 2.
  - About: the Template card holds an Apply form with one button and a closed `<details>` "Save as a template" with
    the create form inside (1: the card counts its Apply button, the disclosure adds nothing). The Sales steps card
    holds only a closed `<details>` "Show sales steps" (1).
  - Outside cards: a lone `ui-button` link "Add a client" (1), a form with "Send now" and "Save as draft" (2) and a
    top level closed `<details>` "More" holding an Export button and two links (1). Main choices 4, text links 0.
  Owner, 2026-11-24: "yes, use your main choices counting rule (top bar not counted, a list counts 1, a form with its
  submit counts 1)".

Other decisions:

- R2. The one client shortcut (Q2) happens at sign in: the landing address is the client Home. `/agency` itself always
  shows Today and never redirects, so the "All clients" link and today's `/agency` tests keep working.
- R3. Undo and confirm rules follow the queue code (section 10): no Undo on one to one member sends (they leave within
  one 5 second worker tick); "Stop it" on any message still waiting 60 seconds or more (agent and automation sends held
  for the morning, retries); "Stop sending" on Email a list sends; Undo after archive (restore); "Turn back on" after an
  agent is turned off; confirm before delete, archive, send to a list and send an invoice.
- R4. Confirms on existing endpoints are a page disclosure (`<details>`), so existing endpoint contracts and tests do
  not change. New flows (Send now for invoices) use a server confirm step.
- R5. The new permission is `draft.decide` (section 9). It is checked only for the client role; member roles keep
  exactly today's checks; it is never offered to outside agents.
- R6. Member bookings (Q7) use the same free times as `/b` (hours, notice, buffer, Google busy times, people), are
  stored as `booked` with `source = 'manual'` even for confirm first types (the business itself booked it). A member
  booking is not the customer reaching out: it never marks the conversation unread, never sets the inbound columns and
  never opens the reply window. The confirmation goes through the normal consent rules (no text without a text opt in or
  an earlier customer message). Client logins and outside agents may not use it.
- R7. The Set up meter is the last row of the Needs you card while steps are left, so Home stays at 5 main choices.
- R8. More is a page, not a drawer: 5 groups shown as disclosures; agency and workspace pages sit on a second More page
  reached from the first.
- R9. Phone app tabs: Home, Messages, Jobs. No More tab (nothing would be in it).
- R10. Stylesheets in scope: the agency, phone app and public capture pages move to one new `ui.css`; `agency.css`,
  `phone_app.css` and `capture.css` are deleted at the end; agency pages stop loading `app.css`, `product.css` and
  `workspace.css`. The 17 sheets used only by the analyst product stay (out of scope, section 18).
- R11. This month numbers: Leads = new contacts; Booked = appointments made this month from any source with status
  `booked`, `completed` or `no_show` (requested and cancelled ones are left out; a new count); Paid = payments received
  this month (owners and admins, money on); Reviews shows "Reviews asked" (Solwise cannot see real reviews; the evidence
  rule forbids calling them reviews).
- R12. Start on a job card is guarded against a double press: the same card for the same client within 60 seconds
  returns the agent already made.
- R13. "Find a customer" on Today searches every client the member can see; the words are posted and kept on the
  server like today's contact search, never in the address.
- R14. Sign in landing: the login form carries a `next` only when one was asked for (`?next=` or the saved
  `after_signup`); with no `next`, the landing is decided after the password check (section 8.10). A membership lookup
  failure falls back to `/workspace`.
- R15. No database schema change. Every new count reads existing tables; Stop uses the existing `cancelled` status.
- R16. The no dashes check runs on template source text, not rendered pages (phone numbers and dates in data contain
  hyphens).
- R17. Agency member pages keep the Solwise look; the agency's brand stays on the phone app and every public page.
- R18. Dark theme tokens exist for agency pages only (they follow today's saved theme); the phone app and public pages
  stay light, as today.
- R19. Turning an agent off needs no confirm. It stops the people the agent was working on and cancels their messages
  still waiting in the queue, in one transaction, and the notice says how many of each. "Turn back on" starts new people
  again; the stopped people do not restart, and the notice says so.
- R20. A test that asserts old page copy may change only in the phase that changes that copy, with a ledger line naming
  the test and the old and new words. Tests on routes, status codes, permissions and data never change, with one named
  exception: in phase 4, `CLIENT_ALLOWED` in `tests/test_crm_access.py` gains `"draft.decide"` (section 9.4).
- R21. The mockup's "Undo for 10 seconds" after Send is dropped: the queue sends member replies within one tick.
- R23. Member booking leaves the reply rules untouched for customers: `MessagingService._reply_state` counts only
  appointments with `source = 'booking'` as the customer reaching out. No `manual` appointment exists today, so nothing
  changes for existing data.
- R24. An agent draft sent by a member is still an automatic send (it goes through `engine._send`), so it waits for the
  customer's allowed hours. The page says when it will go and offers Stop it (agency pages only).
- R25. The conversation shows one draft card at a time: Sol's draft first, else the oldest agent draft, with the line
  "2 more drafts after this one". After Send or Skip the next one shows.
- R26. A late invoice is `status = 'sent'` with a due date set and before the client's local today. Invoices without a
  due date are never late.
- R27. Needs you has a "New message" kind, first in every list of kinds and first on screen (owner, 2026-11-24; second
  pass finding 1). A New message row is a conversation of a visible, not archived client that is unread and has no
  waiting Sol suggestion and no waiting agent draft. Unread is today's inbox mark, `conversations.unread > 0`, the same
  test `MessagingService.list_conversations(unread_only=True)` and `unread_clients` use: `MessagingService.touch_inbound`
  raises it for every inbound text, email and call, `capture.booking.reached_out` for a booking, a form or a chat
  message, `agents.py` and `ai_replies._handover` set it to at least 1 when an agent writes a draft or Sol hands over,
  and `MessagingService.get_conversation(mark_read=True)` sets it back to 0 when a member opens the conversation. A
  waiting Sol suggestion is an `ai_reply_jobs` row of that conversation with `status = 'suggested'`; a waiting agent
  draft is an `agent_jobs` row of that client and contact with `status = 'draft'`. A conversation with a waiting draft
  keeps its Sol reply or agent draft row and is never also a New message row, and a missed call in a conversation that
  already shows as a New message row is not listed again. Permission `message.read`, messaging on; oldest
  `last_message_at` first. The row has one big button, "Answer", that opens the conversation (`agency_conversation`,
  anchor `#reply`), where the person answers. The 5 row cap and the "N more need you" link stay as they are.

## 4. Information architecture

### 4.1 The agency frame (every agency page)

Top bar:

| Place | Choice | Goes to | Shown to |
|---|---|---|---|
| 1 | Client picker (a `<details>` list) | each visible client's Home; "All clients" goes to Today; "Add a client" (owners, admins); "Switch agency" form when the member has 2 or more agencies | every member |
| 2 | Home | the open client's Home (`agency_client`), or Today (`agency`) when no client is open | every member |
| 3 | Set up, with "3 left" or "Done" | `agency_setup` for the open client | members with at least one setup permission (`messaging.setup`, `capture.setup`, `workflow.manage`, `brand.manage`), only when a client is open |
| 4 | More | `agency_client_more` when a client is open, else `agency_more` | every member |

On screens narrower than 640 px the same four items render as a fixed bottom bar (icon over word); the picker stays at
the top as the page heading. Same HTML order, CSS only. The workspace sidebar from `base.html` is not shown on agency
pages (Q3); its links live on the agency More page.

Kept from today's `agency/_layout.html` (finding 15):

- The suspended agency alert: `suspended_notice` renders as `role="alert"` above the notice, exactly as today.
- The notice and its link: `notice` renders as `role="status"`; `notice_link` (`{"href", "text"}`, set today by the
  contact duplicate check) renders as a link inside it.
- The unread signal: `messaging_unread` (from `messaging_nav`) shows as a dot on the client picker with the accessible
  name "New messages"; inside the open picker, each client with unread conversations shows "New" (from
  `msg.unread_clients`, which the picker already has the ids for).
- The notice action (Undo, Turn back on, Stop it): a third session value, `session["agency_notice_undo"]`, stores
  `{"endpoint": e, "values": {...}, "fields": {...}, "word": "Undo"}`. The frame renders it as one POST form with the
  `csrf` field, `url_for(e, **values)` as the action and `fields` as hidden inputs. `e` must be one of
  `agency_client_archive`, `agency_contact_archive`, `agency_ai_agents` (only with `fields == {"op": "on", "workflow": id}`)
  or `agency_message_stop`; `values` may only hold `client_id`, `contact_id`, `conversation_id` and `message_id` as
  integers; `fields` may only hold `archived`, `op` and `workflow`. Anything else is dropped without rendering, logged at
  info ("Notice action ignored"), and the notice words still show. The value is popped with the notice, so it shows once.

The frame is a new `agency/_layout.html` body (phase 2) that no longer extends `base.html`; it includes `_head.html`, the
icon partials and `ui.css`.

### 4.2 Today (`/agency`, endpoint `agency`, unchanged route)

- Needs you across all visible clients (at most 5 rows, New message rows first, R27; each row names its client);
  "N more need you" text link to `/agency?needs=all`, which shows every row (at most 100) in the same card.
- Find a customer: one search box across visible clients (R13).
- Clients list: one row per client. The row's main link (name, sales phase label, "N waiting" and, for members who can
  set up, "N set up steps left") opens the client Home. Each row also has up to two small shortcuts (R1): "Set up" to
  `agency_setup` (members with a setup permission) and "Money" to `agency_billing` (`billing.manage` and money on).
- Add a client (owners and admins; `agency_client_new`).
- "Show archived clients" text link (today's `?archived=1`).
- `start.html` (no agency yet) is unchanged in behavior and restyled in phase 3f.
- Template: `agency/index.html` (rewritten body).

### 4.3 Client Home (`/agency/c/<id>`, endpoint `agency_client`, unchanged route)

- 4 tiles: Answer, Calendar, Customers, Money (section 8.2 has counts and who sees each).
- Needs you: at most 5 rows, New message rows first (R27); while set up steps are left (and the member can set up), the
  last row is the Set up meter with one Next button (R7). When more rows exist, one text link "N more need you" goes to
  `?needs=all` (the full list in the same card).
- This month band: Leads, Booked, Paid, Reviews asked; one text link "See all results" to `agency_report`.
- Archived client: one card "This client is archived." with a "Restore" button (owners and admins, posting
  `archived=0` to `agency_client_archive`) above the tiles, which show their counts but no Needs you buttons and no Set
  up row (section 8.2).
- GET only changes. The POST handler (details save and phone app invite) stays on this endpoint.
- Template: new `agency/home.html`. Today's `agency/client.html` becomes the About page (4.6), so its forms stay in the
  file that already holds them.

### 4.4 Set up (`/agency/c/<id>/setup`, new endpoint `agency_setup`)

Seven steps in this order. Every shown step has one button, "Set up" when the step is left and "Open" when it is done,
so the setup page is always one press away (finding 4).

| Step | Done when (existing tables) | Opens | Shown when |
|---|---|---|---|
| Phone | an active row in `phone_numbers` for the client; detail line shows the texting registration status from `a2p.summary(rt, actor, agency_id, client_id)` | `agency_messaging` | messaging on, `messaging.setup` |
| Email | an `email_domains` row for the client with `status = 'verified'` | `agency_messaging#m-mail` (the existing "Email domain" heading id) | messaging on, `messaging.setup` |
| Booking | client `slug` set, and the query below finds a row | `agency_booking` | capture on, `capture.setup` |
| Chat | `capture_settings.chat_on = 1` | `agency_chat` | capture and messaging on, `capture.setup` |
| Sol | `ai_reply_settings.mode` is `suggest` or `answer` | `agency_sol_replies` | messaging on, `GAMBIT_AI_REPLIES=on`, `messaging.setup` |
| Agents | at least one active automation with an AI step (`agents.agents`) | `agency_ai_agents` | messaging on, `GAMBIT_AI_AGENTS=on`, `workflow.manage` |
| Brand | `agency_brand.display_name` is not empty (agency wide, same for every client) | `agency_brand` | `brand.manage` |

Booking query (`booking_types.people` is a JSON list of `calendar_people.id`):

```sql
SELECT 1 FROM booking_types t, json_each(t.people) j
JOIN calendar_people p ON p.id = j.value
WHERE t.client_id = :client AND t.active = 1 AND p.client_id = :client AND p.active = 1
LIMIT 1
```

"N left" counts only shown steps. One Next button goes to the first step left; when all are done it reads "All set. Go
home" and links Home. A step whose feature is off on the server is not shown and not counted. Template: new
`agency/setup.html`.

### 4.5 More

Client More (`/agency/c/<id>/more`, new endpoint `agency_client_more`, template `agency/more_client.html`): 5 groups, each
a `<details>` with at most 5 links. Agency More (`/agency/more`, new endpoint `agency_more`, template
`agency/more.html`): 5 groups. Each link is shown only when its rule in section 5 allows it; an empty group is not shown.

| Page | Group | Links (endpoint) |
|---|---|---|
| Client More | Customers | Bring in a list (`agency_import`), Tags and fields (`agency_settings`), Deals (`agency_pipeline`), Forms (`agency_forms`), Email a list (`agency_email_list`) |
| Client More | Messages | Calls (`agency_calls`), Automations (`agency_automations`), AI agents (`agency_ai_agents`), Usage (`agency_client_usage`) |
| Client More | This client | Details and phone app (`agency_client_about`), Results (`agency_report`), Account template (`agency_client_account_template`), Archive or delete (`agency_client_about#archive`, owners and admins only) |
| Client More | Set up pages | Phone and email (`agency_messaging`), Booking (`agency_booking`), Website chat (`agency_chat`), Sol answers (`agency_sol_replies`) |
| Client More | Agency | one link: Agency and workspace (`agency_more`) |
| Agency More | Clients | All clients (`agency`), Add a client (`agency_client_new`), Client templates (`agency_templates`), Account templates (`agency_account_templates`), Brand (`agency_brand`) |
| Agency More | Money | Money (`agency_money`), Plans you sell (`agency_plans`), Rebilling (`agency_rebilling`), Usage (`agency_usage`) |
| Agency More | Team | Approvals (`agency_approvals`), Agents for other apps (`agency_agents`), Activity (`agency_activity`), Health (`agency_health`) |
| Agency More | Workspace | Overview (`workspace`), Explore (`dashboard`), Reports (`financials`), Assistant (`work_chat`), Plans (`work_plans`; its Tasks tab, `work_plans` with `tab=tasks`, is reached on that page) |
| Agency More | You | Calendar (`work_calendar`), Outreach (`work_outreach`), Help (`help_page`), Account (`account`), Billing (`billing_home`, when the paywall is on) |

### 4.6 About this client (`/agency/c/<id>/about`, new endpoint `agency_client_about`)

Template: `agency/client.html`, regrouped into 5 cards. Every existing form stays with the same action and `op`:

| Card | Holds (action, op) | Who |
|---|---|---|
| Details | details form (posts to `agency_client`) | as today |
| Phone app for the owner | `op=invite_app` to `agency_client` | owners, admins |
| Sales steps | one `<details>` "Show sales steps": phase select (`agency_client_phase`), checklist ticks (`agency_checklist_item`), add item (`agency_checklist_add`) | as today |
| Template | "Copy in a template" with Apply (`op=apply` to `agency_templates`, `template.apply`), and inside a `<details>` "Save as a template" the create form (`op=create` to `agency_templates`, owners and admins) | as today |
| Archive or delete (`id="archive"`) | confirm disclosures posting to `agency_client_archive` and `agency_client_delete` (typed name check kept); for an archived client, the Restore button (`archived=0`) instead of Archive | owners, admins |

Each form sends a hidden `back` field with this page's address; the POST handlers redirect to
`safe_back(back, <today's target>)`, so a post without `back` (every existing test) behaves exactly as today.

### 4.7 Phone app (`/app`)

- Tabs: Home, Messages, Jobs (R9).
- Home (`client_app_home`, unchanged route): "Okay to send?" (approve each drafts for this business, Send and Skip on
  each), "New messages" (up to 5 unread conversations), "Today" (today's jobs with Done).
- Messages (`/app/c/<id>/inbox`, new endpoint `client_app_inbox`): every conversation, newest first.
- Conversation (`client_app_conversation`): the thread, one draft card at a time (R25; editable, Send and Skip), the
  reply form, a Call button.
- Jobs (`client_app_jobs`): today and upcoming; each row has one big Done button and a `<details>` "More" with No show,
  Confirm (for requested ones) and Call.
- Brand: the agency's name, logo and accent color as today.

## 5. Where every existing page and endpoint goes (nothing deleted)

"Who" is today's rule and does not change. Every route, endpoint name and permission below stays. Section 8 places each
existing form and section inside the pages that change.

| Endpoint (route) | Today | After | Who sees the link |
|---|---|---|---|
| `agency` (`/agency`) | client list | Today (section 4.2) | every member |
| `agency_start` (POST `/agency/start`) | start form | same, restyled (3f) | signed in, no agency, sign up open |
| `agency_switch` (POST `/agency/switch`) | picker Open | picker's Switch agency and client links (client links become plain links to `agency_client`; the POST stays for the agency switch) | members of 2 or more agencies |
| `agency_client_new` (`/agency/clients/new`) | New client | picker, Today and Agency More, Clients; after Add the page goes to Set up (see 8.9) | owners, admins |
| `agency_client` (`/agency/c/<id>`) | Overview | client Home; POST unchanged | every member |
| `agency_client_phase`, `agency_checklist_item`, `agency_checklist_add` (POSTs) | Overview forms | About page, Sales steps | as today (staff and up) |
| `agency_client_archive`, `agency_client_delete` (POSTs) | Overview buttons | About page, Archive or delete, with confirm; Restore also on an archived client's Home | owners, admins |
| `agency_contacts` (+ `agency_contact_new`, `agency_export`) | Contacts | Customers tile | every member; export owners, admins |
| `agency_contact` (+ note, consent, archive, delete) | contact page | Customers, a row | every member; delete owners, admins |
| `agency_import` (+ `agency_import_confirm`) | Import | Client More, Customers | staff and up |
| `agency_settings` | Tags and fields | Client More, Customers | staff and up |
| `agency_inbox` | Inbox | Answer tile | messaging on, `message.read` |
| `agency_conversation` (+ `agency_message_media`, `agency_sol_suggestion`) | conversation | Answer, a row; Needs you rows | as today |
| `agency_calls` (+ `agency_call_recording`) | Calls | Answer page filter "Calls" and Client More, Messages | messaging on, staff and up |
| `agency_report` | Results | This month band link and Client More, This client | every member (settings owners, admins) |
| `agency_billing` | Billing | Money tile; Today row "Money" | owners, admins, money on |
| `agency_invoice` | invoice | Money, a row; Needs you late invoice rows | owners, admins, money on |
| `agency_pipeline` | Pipeline | Client More, Customers ("Deals"); contact More, Deals | staff and up |
| `agency_automations`, `agency_automation` | Automations | Client More, Messages | owners, admins |
| `agency_email_list` | Email a list | Client More, Customers | owners, admins |
| `agency_client_account_template` | Account templates (client) | Client More, This client | owners, admins |
| `agency_appointments` | Appointments | Calendar tile | capture on, every member |
| `agency_appointment` | appointment | Calendar, a row | capture on, every member |
| `agency_booking` (+ `_booking_type_fields.html`) | Booking | Set up, Booking step; Client More, Set up pages | owners, admins |
| `agency_forms` | Forms | Client More, Customers | owners, admins, capture on |
| `agency_chat` | Chat | Set up, Chat step; Client More, Set up pages | owners, admins, capture and messaging on |
| `agency_messaging` | Messaging | Set up, Phone and Email steps; Client More, Set up pages | owners, admins, messaging on |
| `agency_ai_agents` | AI agents | Set up, Agents step; Client More, Messages | owners, admins, messaging on |
| `agency_sol_replies` | Sol answers | Set up, Sol step; Client More, Set up pages | owners, admins, messaging on |
| `agency_client_usage` | Usage (client) | Client More, Messages | owners, admins, messaging on |
| `agency_usage` | Usage (agency) | Agency More, Money | owners, admins, messaging on |
| `agency_templates`, `agency_template_edit` | Templates | Agency More, Clients ("Client templates"); About, Template card | staff and up see the list; edit owners, admins |
| `agency_activity` | Activity | Agency More, Team | staff and up |
| `agency_approvals` | Approvals | Agency More, Team; Needs you rows when waiting | owners, admins |
| `agency_agents`, `agency_agent_edit` | Agents | Agency More, Team ("Agents for other apps") | owners, admins |
| `agency_account_templates` | Account templates (agency) | Agency More, Clients | owners, admins |
| `agency_brand` (+ `brand_logo`) | Brand | Set up, Brand step; Agency More, Clients | owners, admins |
| `agency_health`, `agency_unmatched_email` | Health | Agency More, Team | owners, admins, messaging on |
| `agency_money` | Money (agency) | Agency More, Money | owners, admins, money on |
| `agency_plans`, `agency_rebilling` | Plans, Rebilling | Agency More, Money ("Plans you sell", "Rebilling") | owners, admins, money on |
| `report_abuse` | public form | unchanged, restyled (phase 5) | public |
| suspended agency hook (`not_available.html`) | public page | unchanged, restyled (phase 5) | public |
| `client_app` (`/app`) | business picker | unchanged, restyled | client login, members |
| `client_app_home` | inbox and next jobs | Home (section 4.7) | client login (own), members |
| `client_app_conversation` | thread and reply | same plus drafts | client login (own), members |
| `client_app_jobs` | jobs | Jobs tab | client login (own), members |
| `client_app_manifest` | manifest | unchanged | open |
| `cap_booking`, `cap_booking_type`, `cap_manage` | public booking | same routes, restyled with a day picker (phase 5) | public |
| `cap_form` | public form | restyled | public |
| `cap_chat`, `cap_chat_js`, `cap_chat_send`, `cap_chat_poll`, `cap_chat_details` | public chat | restyled; `capture_chat.js` and the snippet unchanged | public |
| `cap_connect`, `cap_connect_callback` | Google connect | restyled | person with the link |
| `pay_invoice`, `pay_retainer` | pay pages | restyled | public |
| `join_plan` | join page | restyled | public |
| `home`, `login`, `signup` | public | look unchanged (out of scope); the sign in landing changes (8.10) | public |
| sidebar: `workspace`, `dashboard`, `financials`, `work_chat`, `work_plans`, `work_plans?tab=tasks`, `work_calendar`, `work_outreach`, `help_page`, `account`, `billing_home` | sidebar on agency pages | Agency More, Workspace (Overview, Explore, Reports, Assistant, Plans with its Tasks tab) and You (Calendar, Outreach, Help, Account, Billing); sidebar unchanged on workspace pages | as today |

New endpoints (all private, `no-store`, POSTs with same origin and CSRF, added to the module `ENDPOINTS` tuple so they
join `PRIVATE_ENDPOINTS` and `_RETURN_AFTER_LOGIN`):

| Endpoint | Route | Methods | Module | Permission |
|---|---|---|---|---|
| `agency_setup` | `/agency/c/<id>/setup` | GET | `agency_routes.py` | any setup permission (else 404) |
| `agency_client_more` | `/agency/c/<id>/more` | GET | `agency_routes.py` | member who sees the client |
| `agency_more` | `/agency/more` | GET | `agency_routes.py` | member |
| `agency_client_about` | `/agency/c/<id>/about` | GET | `agency_routes.py` | member who sees the client |
| `agency_find` | `/agency/find` | GET, POST | `agency_routes.py` | member (results only from visible clients) |
| `agency_book` | `/agency/c/<id>/book` | GET, POST | `capture_pages.py` | `appointment.update`, not client role, not agent; capture on |
| `agency_message_stop` | `/agency/c/<id>/inbox/<conv>/messages/<msg>/stop` | POST | `messaging_routes.py` | `message.send` |
| `client_app_inbox` | `/app/c/<id>/inbox` | GET | `client_app.py` | as `client_app_home` |
| `client_app_draft` | `/app/c/<id>/drafts/<kind>/<job>` | POST | `client_app.py` | client role: `draft.decide` plus own business plus approve each; members: `message.send` as today |

New ops on existing endpoints (existing ops unchanged): `agency_billing` `op=invoice_send`; `agency_ai_agents`
`op=start`, `op=on`, `op=off`; `agency_email_list` `op=stop`. `agency_invoice` gains a `confirm=send` GET argument
that only changes what the page shows. `agency` and `agency_client` gain a `needs=all` GET argument that only shows the
full Needs you list.

## 6. Design system

### 6.1 One stylesheet: `src/gambit/web/static/ui.css`

Plain CSS, no build step, no new dependency, no `@layer` (unlayered legacy rules would beat layered ones). Every class
starts with `ui-` so it cannot clash with legacy classes. Loaded last on agency pages during migration. Budget: 30 KB.

Tokens (custom properties on `:root`). "May sit on" lists the only backgrounds each text token is used on; the contrast
is the lower of the two (finding 22).

| Token | Light | Dark (agency pages only, R18) | Use | May sit on | Contrast (light) |
|---|---|---|---|---|---|
| `--ui-ink` | `#111827` | `#f3f4f6` | body text | `--ui-card`, `--ui-bg`, `--ui-soft` | 16.5:1 or better |
| `--ui-muted` | `#4b5563` | `#cbd5e1` | second lines | `--ui-card`, `--ui-bg` | 7.0:1 or better |
| `--ui-bg` | `#f5f6fa` | `#0f172a` | page | | |
| `--ui-card` | `#ffffff` | `#1e293b` | cards, tiles, pills | | |
| `--ui-line` | `#e5e7eb` | `#334155` | dividers (decorative only) | | |
| `--ui-edge` | `#6b7280` | `#94a3b8` | input and button borders | `--ui-card`, `--ui-bg` | 4.4:1 (meets 3:1 for controls) |
| `--ui-brand` | `#1d4ed8` (agency pages); the agency accent on app and public pages | `#93c5fd` | primary buttons, counts, links | `--ui-card` only on app and public pages; `--ui-card` and `--ui-bg` on agency pages | 6.2:1 or better (agency); 4.5:1 on white (accent, by `brand.check_accent`) |
| `--ui-brand-ink` | `#ffffff` | `#0f172a` | text on brand buttons | `--ui-brand` | 6.7:1 (agency); accent checked at save |
| `--ui-soft` | `#eef2ff` | `#1e3a8a` | soft buttons and highlighted rows | | text on it is always `--ui-ink` |
| `--ui-good` | `#047857` | `#6ee7b7` | Done | `--ui-card` only | 5.5:1 |
| `--ui-warn` | `#b45309` | `#fcd34d` | Left, late | `--ui-card` only | 5.0:1 |
| `--ui-bad` | `#b91c1c` | `#fca5a5` | delete, failed | `--ui-card` only | 6.5:1 |
| `--ui-focus` | `#111827` | `#f3f4f6` | 3 px focus outline with 2 px offset, on every focusable element | any | 16.5:1 or better |
| `--ui-radius` | `16px` | same | cards and tiles (`12px` for buttons) | | |
| `--ui-space-1` to `--ui-space-6` | `4, 8, 12, 16, 24, 32 px` | same | spacing | | |
| `--ui-touch` | `48px` | same | minimum height and width of every button, tile, tab, row action and summary | | |
| `--ui-font` | Inter (already served at `/static/fonts/`), then system UI | same | 17 px body on phones, 16 px on desktop; 20 px tile words | | |

Pills (counts, Done, Left, late) always draw on `--ui-card`, never on `--ui-bg` or `--ui-soft`. Status words (good,
warn, bad) therefore only meet `--ui-card`. A `ui.css` unit test parses the sheet and checks each pair in the table
with the WCAG formula, light and dark.

Dark values apply under `:root[data-theme="dark"]` and under `prefers-color-scheme: dark` unless
`data-theme="light"`, the same switch `_head.html` already sets before first paint. App and public pages set
`color-scheme: light` and never read the dark block.

### 6.2 Components (Jinja macros in `src/gambit/web/templates/_ui.html`)

| Macro | Renders | Rules |
|---|---|---|
| `tile(href, icon, word, count, quiet=False)` | a link card: icon (44 px), word, a count pill | the link's accessible name is "word, count" (for example "Answer, 3 waiting"); `quiet` greys the pill when the count is zero |
| `row(title, sub, picture, action)` | one list row: initials or icon, title, one line of detail, one action | at most one big button; a second action only inside a `<details>` "More" |
| `client_row(client, counts, shortcuts)` | a Today client row: main link to Home, then up to two small labeled links | shortcuts are `[("Set up", href), ("Money", href)]` filtered by `ui_nav`; each is at least `--ui-touch` |
| `button(word, icon, href=None, form=None, kind="primary")` | a big button, link or form submit | word always shown next to the icon; kinds `primary`, `soft`, `danger`; at least `--ui-touch` tall |
| `empty(icon, words, action)` | an empty state: picture, one sentence, one button | the sentence is at most 12 words |
| `step(done, word, detail, href)` | a Set up step row | Done: check icon and "Done" in `--ui-good`, plus a soft button "Open"; Left: "Left" in `--ui-warn`, plus a primary button "Set up"; the button is drawn in both states |
| `meter(done, total)` | a native `<meter>` with the words "4 of 7 done" | no style attribute; the words carry the meaning |
| `stat(number, word)` | one number in the This month band | |
| `confirm(word, question, action, fields, yes_word, kind="danger")` | `<details class="ui-confirm"><summary>word</summary><p>question</p><form method="post">... yes_word</form></details>` | works without JavaScript; the question names the thing and the number ("Delete Ann Lee for good? This cannot be undone.") |
| `notice(words, link=None, action=None)` | the `role="status"` notice under the top bar | `link` is today's `notice_link`; `action` is the checked `agency_notice_undo` value (4.1), rendered as one POST form with `csrf` and one button |
| `alert(words)` | the `role="alert"` suspended agency line | |
| `topbar(...)`, `tabbar(...)` | agency top bar; app tab bar | `nav` with `aria-label`, `aria-current="page"` on the current item; the picker carries the unread dot |

Agency pages and the phone app and public pages use the same macros and the same `ui.css`.

### 6.3 Icons

One inline SVG set, no CDN: new symbols are added to `templates/_icons_app.html` (existing stroke style, 24 px grid,
no style attributes): `i-answer` (speech bubble), `i-money`, `i-more`, `i-send`, `i-sol` (sun), `i-jobs` (wrench),
`i-phone`, `i-undo`, `i-stop`, `i-setup` (check list), `i-find`. Existing ones reused: `i-home`, `i-calendar`,
`i-clients`, `i-mail`, `i-check`, `i-plus`, `i-back`, `i-chevron`, `i-alert`, `i-ok`. Every new layout (agency, app,
public) includes `_icons.html` and `_icons_app.html` once. `ui.css` defines `.ui-icon` (the `.icon` rule lives in
`gambit.css`, which app and public pages do not load). Icons are `aria-hidden="true"`; the word beside them is the label.

### 6.4 Brand

- Agency member pages: the Solwise look (R17); the top bar shows the agency's name as today's heading does.
- Phone app and public pages: `--ui-brand` is set from `brand.accent` with the existing pattern
  `style="--ui-brand: {{ brand.accent }}"` on `<body>` (the value is `#rrggbb`, checked at save by
  `brand.check_accent`, which also requires 4.5:1 on white). Logo and name in the app bar and the public header;
  "Powered by Solwise" and the support email follow `brand.show_powered` and `brand.support_email` as today.
- Brand colored text only ever sits on white (`--ui-card`) on these pages, never on `--ui-bg` or `--ui-soft`, so the
  4.5:1 guarantee holds.

### 6.5 Stylesheet migration order (one step per phase, never all at once)

| Phase | Change | Sheets after |
|---|---|---|
| 1 | add `ui.css`; the new Home, Today and About bodies use it; agency layout still loads `app.css`, `product.css`, `workspace.css`, `agency.css` | 24 files |
| 2 | new agency frame (`agency/_layout.html` no longer extends `base.html`; it includes `_head.html`, the icon partials and `ui.css`); drops `app.css` from agency pages once a test proves no agency template uses its classes | 24 |
| 3a to 3f | each area's templates move to `ui-` classes; a test lists the legacy classes still used by agency templates and must shrink each phase | 24 |
| end of 3f | agency layout stops loading `product.css`, `workspace.css`, `agency.css`; `agency.css` deleted (only agency templates used it); the legacy inline styles in `unmatched_email.html` removed | 23 |
| 4 | phone app loads only `ui.css`; `phone_app.css` deleted | 22 |
| 5 | public capture pages load only `ui.css`; `capture.css` deleted; the legacy inline styles in `report_abuse.html` removed | 21 |

`workspace.css`, `product.css` and `app.css` stay because the analyst workspace pages use them.

## 7. Data the new screens need

All reads go through `CrmService._read(actor, agency_id, fn, client_id=...)`, so another agency's or a hidden client's
record is a 404 exactly as today. New code lives in one pure module, `src/gambit/crm/today.py` (no Flask, no network),
plus a small pure nav module `src/gambit/web/ui_nav.py`.

`Features` (a frozen dataclass built by the web layer): `messaging`, `capture`, `money` (runtime present),
`ai_replies` (`ai_replies.is_on()`), `ai_agents` (`workflows.ai_agents_on()`).

`today` below is the client's local date from `today_for(client timezone)`; for agency wide lists each client's own
local date is used.

| Function (new unless noted) | Returns | Permission inside | Built from |
|---|---|---|---|
| `today.tiles(crm, actor, agency_id, client_id, features, today)` | `{"answer": n or None, "calendar": n or None, "customers": n, "money_owed_cents": n or None, "late": n or None}`; `None` means the tile is not shown | answer: `message.read` and messaging; calendar: capture; money: `billing.manage` and money | answer = conversations with `unread > 0` or a waiting draft (`ai_reply_jobs.status = 'suggested'`, `agent_jobs.status = 'draft'`), counted once each; calendar = `appointments` with status `requested` or `booked` starting on the client's local today; customers = `contacts` with `archived_at = ''`; owed = sum of `invoices.total_cents` with `status = 'sent'`; late = the late invoice rule below |
| `today.needs_you(crm, actor, agency_id, client_ids, features, today, limit=5)` | `{"rows": [...], "more": n}` (`more` is the count of rows past the limit, all kinds together) | per kind, below | one query per kind over the given visible client ids, oldest first, kinds in this order: New message (`message.read`, messaging on: `conversations.unread > 0` with no waiting Sol suggestion or agent draft, one row per conversation, R27), Sol replies (`message.send`), agent drafts (`message.send`, not agent), missed calls (`message.read`: `calls.outcome` in `missed`, `voicemail` in the last 48 hours with no later outbound message or call in that conversation), approvals (`approval.decide`, pending, for these clients or agency wide), late invoices (`billing.manage`, money on, `status = 'sent' AND due_date <> '' AND due_date < :today`, R26); archived clients are left out; `limit=100` for `needs=all` |
| `today.month(crm, actor, agency_id, client_id, features, start, end)` | `{"leads", "booked", "paid_cents" or None, "reviews_asked"}` | paid: `billing.manage` and money | leads and reviews_asked from existing `report.build(...)["numbers"]` (`new_contacts`, `reviews_asked`); booked = `appointments` created in the period, any source, status in `booked`, `completed`, `no_show` (R11, new); paid = sum of `payments.amount_cents` for the client in the period (new) |
| `today.setup_steps(crm, rt, actor, agency_id, client_id, features)` | list of `{key, word, done, detail, endpoint, anchor}` for shown steps | each step's permission from the table in 4.4 | the tables and the booking query in 4.4; `a2p.summary(rt, ...)` for the phone detail line only when `rt` is not `None` and the member has `messaging.setup` (finding 19); a failure in `a2p.summary` leaves the detail line empty and logs at warning ("Texting status unavailable") |
| `today.waiting(crm, actor, agency_id, client_id)` | conversations waiting for an answer with flags `sol`, `agent`, `unread` | `message.read` | for the Answer page's top list |
| `today.client_counts(crm, rt, actor, agency_id, client_ids, features)` | `{client_id: {"waiting": n, "setup_left": n or None}}` | as above | for Today's client rows |
| `today.find(crm, actor, agency_id, words, limit=20)` | rows `{client_id, client_name, contact}` | visible clients only | existing `CrmService.list_contacts(..., q=words, page=1)` per visible client, stopping at 20 rows |
| `ui_nav.top_bar(can, features, client)`, `ui_nav.more_groups(can, features, client, paywall_on)`, `ui_nav.tiles_shown(can, features)`, `ui_nav.row_shortcuts(can, features)` | the items to draw, each with endpoint and arguments | pure: decides from `can` (`ROLE_ACTIONS[role]`, already passed to templates) and `features` | the "Who sees the link" column of section 5 |

"This month" uses the existing `report.preset("month", today)` with the client's local date (the `today_for` helper in
`results_pages.py` moves to `today.py` and both pages call it).

## 8. Pages: new and changed

Copy below is the page copy. It uses plain words, no dashes, US English, USD.

### 8.1 Today (`agency`, GET `/agency`, template `agency/index.html`)

- Data: `visible_clients` (exists), `today.needs_you` (new), `today.client_counts` (new), `ui_nav.row_shortcuts`.
- Copy: heading "Today". Card "Needs you" with a count pill. Empty: "Nothing needs you right now." Text link "10 more
  need you". Search box label "Find a customer", button "Find". Card "Your clients". Row detail "3 waiting" or "All
  answered"; for members who can set up "2 set up steps left" or "Set up done". Row shortcuts "Set up" and "Money". Button
  "Add a client". Text link "Show archived clients". No clients yet: "Add your first client." with button "Add a client".

### 8.2 Client Home (`agency_client`, GET `/agency/c/<id>`, template `agency/home.html`)

- Data: `get_client` (exists), `today.tiles`, `today.needs_you` for this client, `today.month`, `today.setup_steps`
  (new).
- Tiles and who sees them (Q9): Answer (messaging on and `message.read`), Calendar (capture on), Customers (always),
  Money (money on and `billing.manage`). Staff therefore see 2 or 3 tiles.
- Copy: tile words "Answer", "Calendar", "Customers", "Money". Counts: "3 waiting" or "All answered"; "2 today" or
  "None today"; "184 people" or "No one yet"; "$498 owed" or "All paid", and "2 late" added when late invoices exist.
  Card "Needs you". Rows:
  - New message (R27, always first): title the customer's name, detail the first 80 characters of their newest text,
    email or chat message ("Missed call at 2:10 pm" or "Called at 2:10 pm" when a call is newer, "Reached out online"
    when they only sent a form or booked), button "Answer" (to `agency_conversation`, anchor `#reply`).
  - Sol reply: title the customer's name, detail the first 80 characters of their last message, button "Check and send"
    (to `agency_conversation`, anchor `#draft`).
  - Agent draft: detail "Agent draft: Quote follow up", button "Check and send" (anchor `#draft`).
  - Missed call: detail "Missed call at 2:10 pm", button "Call back or text" (to the conversation).
  - Approval: detail "Waiting for you to decide", button "Decide" (to `agency_approvals`).
  - Late invoice: title "Invoice 1001", detail "$249.00 for Ann Lee, 9 days late" (days counted from `due_date` to the
    client's local today), button "Remind" (to `agency_invoice` with `confirm=send`).
  - Set up row: "Set up", the meter "4 of 7 done", button "Next: Turn on website chat".
  - More than 5 rows: one text link "10 more need you" (to `?needs=all`). Late invoices past the 5 rows also show in the
    Money tile's "2 late".
  - Empty: "Nothing needs you right now."
- This month: "This month", stats "Leads", "Booked", "Paid", "Reviews asked"; text link "See all results". Text links on
  Home are therefore at most 2.
- Archived client: card "This client is archived." with button "Restore" (owners and admins); for others the sentence
  "Ask an owner to bring it back." The tiles still link to their pages (read only lists work today for archived
  clients); the Needs you card and Set up row are not shown.

### 8.3 Set up (`agency_setup`, GET `/agency/c/<id>/setup`, template `agency/setup.html`)

- Data: `today.setup_steps`. 404 for a member with none of the setup permissions.
- Copy: heading "Set up Valley Plumbing". Meter "4 of 7 done". Step words: "Phone number", "Email from your domain",
  "Online booking", "Website chat", "Sol answers texts and chats", "AI agents", "Your brand". Details: "Texting
  registration: In review"; "Add the records at your domain host"; "Add a person and a booking type". Status words
  "Done" and "Left". Step buttons "Set up" (left) and "Open" (done). Main button "Next: Phone number" or, when all done,
  "All set. Go home".

### 8.4 More (`agency_client_more`, `agency_more`, GET)

- Data: `ui_nav.more_groups`.
- Copy: heading "More". Group words and link words exactly as in section 4.5. Agency More heading "Agency and
  workspace".

### 8.5 About this client (`agency_client_about`, GET `/agency/c/<id>/about`, template `agency/client.html`)

- Data: today's `agency_client` GET values (`checklist`, `list_templates`), unchanged queries.
- Copy: heading "About Valley Plumbing". Cards "Details" (button "Save"), "Phone app for the owner" (field "Their email",
  button "Give access", line "They sign in on their phone with this email."), "Sales steps" (summary "Show sales
  steps"), "Template" (field "Copy in a template", button "Apply"; summary "Save as a template", field "Template name",
  button "Save"), "Archive or delete". Confirms: "Archive Valley Plumbing? It leaves your client list. You can bring it
  back." yes "Yes, archive"; delete keeps today's typed name check: "Delete Valley Plumbing and all its customers for
  good? Type its name to confirm." yes "Delete for good". Archived: button "Restore" in place of the archive confirm.
- Main choices: the 5 cards (R22: Template is one form plus one disclosure inside one card, counted as the card).
- Page test: every existing form's `action` and `op` (`invite_app`, `apply`, `create`, phase, checklist item, checklist
  add, archive with `archived=1` and `archived=0`, delete) is present for an owner.

### 8.6 Answer (`agency_inbox`, restyled) and conversation (`agency_conversation`, restyled)

- Inbox data: `today.waiting` (new) and `list_conversations` (exists). Filter links: All, Unread, Texts, Emails, Calls
  (existing `channel` and `unread` arguments). Copy: card "Waiting for you", card "Everyone". Row pills "Sol wrote",
  "Agent draft", "New".
- Conversation data: as today. Drafts (R25): one card, `id="draft"`: Sol's waiting draft if any, else the oldest agent
  draft from `agents.drafts(conversation_id=...)` (the last in its newest first list); the count of the others shows as a
  plain line. Thread rows: for each outbound message whose outbox row is `queued` with `send_after` 60 seconds or more
  away, the row shows "Waiting to send until 8:00 am" and a "Stop it" button inside the row (section 10).
- Reply: one form with a channel choice (radio buttons for the channels whose `reply_options` value is `None`, in the
  order Chat, Text, Email), a Subject field labeled "Subject (for email)" and the message box. It posts the same
  `channel`, `subject` and `body` fields to the same endpoint as today's per channel forms; the server already refuses an
  email without a subject ("An email needs a subject."). Channels not available show one line each, as today.
- Copy: Sol card "Sol wrote this reply" with buttons "Send to Ann" and "Skip"; agent card "Your agent wrote this" with
  "Send to Ann" and "Skip"; line "2 more drafts after this one"; reply box label "Write to Ann", channel words "Chat",
  "Text", "Email", button "Send to Ann"; waiting message line "Waiting to send until 8:00 am" with button "Stop it".
- Main choices: thread list 1, draft card 2 (Send, Skip), reply form 1: 4.

### 8.7 Calendar (`agency_appointments`, restyled) and Book a time (`agency_book`, new)

- Calendar data: `appointments(show="upcoming")` (exists), grouped by the client's local day into Today and Tomorrow
  and Later; `show=past` stays. The page also shows a "Book a time" card: the first active booking type, name, phone
  and email fields, and the next 6 free times as submit buttons (each posts to `agency_book`). Copy: "Today",
  "Tomorrow", "Later", "Book a time", "Name", "Phone", "Email", time buttons "Tue 10:45 am", text links "More times"
  and "Past appointments". No booking types: "Set up booking to book times here." with button "Set up booking" (admins)
  or the sentence alone (staff).
- Book a time page (`/agency/c/<id>/book`, template `agency/book.html`): GET arguments `type` (booking type id), `date`
  (ISO date), `contact` (contact id to prefill). Shows type links, a week of days, free times as buttons, the customer
  fields. POST books.
- Copy: heading "Book a time", "Which kind", "Pick a time". Success notice, by what happened:
  - "Booked Ann Lee for Tue Nov 25 at 10:45 am. We sent her the details." when a confirmation was queued;
  - "Booked Ann Lee for Tue Nov 25 at 10:45 am. We could not send her the details, so tell her yourself." when none was.
  Error notices: "Add their name and a phone number or email.", "That time was just taken. Pick another time.", "Pick
  one of the times shown."
- Service (new, `capture/booking.py`): `Capture.member_free_times(actor, agency_id, client_id, type_id, start, days)`
  and `Capture.book_for(actor, agency_id, client_id, type_id, start, *, name, phone, email, note)`. Both read the client
  and type by id inside `crm._read`/`crm._run` with `appointment.update`, refuse `p.role == "client"` and agents with
  `Forbidden`. `book_for` uses the same helpers as `book` for times and the record (`_offer`, `_free_person`,
  `match_or_create_contact` with `source="booked by a member"`, `conversation_for`, `_to_google`, `_confirm`,
  `BOOKED_HOOKS`). It does not call `reached_out` (R6): the conversation's `unread`, `last_inbound_sms` and
  `last_inbound_email` stay as they were. The insert is factored out of `book` into `_insert_booking(conn, client, kind,
  moment, contact, note, *, status, source, actor)` so both paths share it; `book` keeps its behavior and its tests.
  Member bookings: status `booked`, source `manual`, activity actor the member, summary "Repair booked by a member". The
  client needs no slug for member booking.
- Consent for the confirmation (R6, R23):
  - `MessagingService._reply_state`: both appointment checks (the 30 day text window and the email "customer wrote
    first" check) add `AND source = 'booking'`, so a member booking opens nothing.
  - `send_confirmation(cap, ..., customer_acted=True)` gains a keyword. With `customer_acted=True` (every existing
    caller) it behaves as today (`is_reply=True`). With `False`, it uses `msg._reply_state(conn, client_id,
    contact_id, channel)[0]` as `is_reply`, so a text needs an opt in or an earlier customer message, and email follows
    the normal rules. It returns the channel queued (`"email"`, `"sms"`) or `None`.
  - `Capture._confirm` passes `customer_acted = (row["source"] == "booking")` and returns the channel, so later moved,
    confirmed and cancelled notices for a member booking follow the same rule. `book_for` returns `{"id", "status",
    "start", "person", "told"}` with `told` the channel or `None`, which picks the notice above.

### 8.8 Customers (`agency_contacts`, restyled) and contact (`agency_contact`, restyled)

Customers page. Every existing form stays with the same fields and `op`:

| Part | Holds | Who |
|---|---|---|
| Add a customer (open at the top) | `agency_contact_new` form: first name, last name, phone, email; button "Add" | as today |
| Find | the posted search (`op=search`, field `q`), button "Find"; inside a `<details>` "More ways to find": Tag, Consent, "Archived too" and the "Filter" submit, all in the same form; "Show everyone" (`op=search` with nothing) when a filter is on | as today |
| List | rows with checkboxes and the bulk form (`add_tag`, `remove_tag`, `archive`, "Apply to ticked") inside a `<details>` "Change the ticked ones"; Previous and Next pager links | as today |
| More (`<details>`) | Export CSV (`agency_export`, owners and admins), text links "Bring in a list" and "Tags and fields" | as today |

Copy: "Add a customer", "Find", "More ways to find", "184 people", "Change the ticked ones", "Show everyone", empty "No
one yet. Add your first customer." Main choices: Add form, Find form, list, More: 4.

Contact page, 5 cards:

| Card | Holds (action, op) | Who |
|---|---|---|
| Details | today's details form, with the Tags checkboxes and the custom field values inside a `<details>` "Tags and more" in the same form; button "Save" | as today |
| Book a time | link button to `agency_book?contact=<id>` | capture on, `appointment.update` |
| Write to them | link button to the conversation, then the last messages list ("Messages and calls") | messaging on |
| Notes | `agency_contact_note` form and the notes | as today |
| More (`<details>`) | Consent (record form to `agency_contact_consent`, the pills and the History disclosure); Deals (list, "Pipeline" link, add deal form `op=add` to `agency_pipeline` with `contact_id` and `back`, the automations line); History (activity list); Archive or Restore (`agency_contact_archive`, with the archive confirm); Delete for good (`agency_contact_delete`, owners and admins, confirm) | as today |

Confirm copy in section 10. Page test: each listed action and `op` is present for an owner.

### 8.9 Money (`agency_billing`, restyled; `agency_invoice`, restyled)

Billing page. Every existing form stays:

| Part | Holds | Who |
|---|---|---|
| Send an invoice | fields "For" (`title`), "To (email)" (`to_email`), "Due date" (`due_date`), line 1 as "What" (`desc_1`), "How many" (`qty_1`, default 1) and "Price each in USD" (`unit_1`); lines 2 to 8 (`desc_2` to `unit_8`, read by `lines_from_form`) inside a `<details>` "More lines"; buttons "Send now" (`op=invoice_send`) and "Save as draft" (today's `op=invoice`) | owners, admins, money on |
| Waiting to be paid | invoices with status `draft` or `sent`, each a row to `agency_invoice` | |
| Paid | paid invoices, then the Payments list ("Paid by card", "Paid by check", the `how` value) | |
| Monthly retainers (`<details id="retainers">`) | the retainer list with pay links and the new retainer form (`op=retainer`) | |

`op=invoice_send` (new): before creating anything it requires `to_email` (else notice "Add the email to send it to.")
and a total above $0 from `lines_from_form` (else notice "Add an amount."); on either refusal nothing is created and the
typed values are kept by rendering the page (200). Then it calls `billing.create_invoice` with the same fields as
`op=invoice` and redirects to `agency_invoice` with `confirm=send`.

Invoice page. Parts: the invoice lines and total; the confirm panel when `confirm=send` and the invoice is `draft` or
`sent` with an address and a total above $0 (else the panel is not shown and the normal page shows); "Send" (`op=send`)
when no panel shows; "Mark as paid" (`op=paid` with `how`); a `<details>` "Change it" holding the line editor
(`op=save`) and "Add usage" (`op=usage`); Void (`op=void`) as a confirm disclosure. Main choices: Send, Mark as paid,
Change it, Void: 4 (with the panel: Yes, send and Not now replace Send).

- Copy: card "Send an invoice", "More lines", buttons "Send now" and "Save as draft". Lists "Waiting to be paid" and
  "Paid", summary "Monthly retainers". Confirm: "Send $249.00 to ann@x.example?" yes "Yes, send", no "Not now". "Not
  now" is a link to the invoice page without `confirm`, and sets the notice "Saved as a draft. Send it when you are
  ready." (through a `notice=draft` argument the page reads once). Resend: "Send invoice 1001 again to
  ann@x.example?" Void confirm: "Void invoice 1001? It can no longer be paid." yes "Yes, void". Notices as today
  ("Sent to ann@x.example.").
- After Add a client (`agency_client_new` POST without an account template) the redirect goes to `agency_setup` instead
  of `agency_client` for members who can set up, else `agency_client`. The account template redirect stays.

### 8.10 Sign in landing (Q2, `app.py` `login_page` and `_home_after_login`)

Today the GET renders `next=safe_redirect(request.args.get("next") or session.get("after_signup"),
default=_home_after_login())` into a hidden field, so the POST always carries `/workspace` (finding 1). Change:

```python
# GET
asked = request.args.get("next") or session.get("after_signup") or ""
nxt = auth_security.safe_redirect(asked, default="") if asked else ""
# POST, after the password check and the session rotation
explicit = request.form.get("next") or ""
nxt = auth_security.safe_redirect(explicit, default="") if explicit else ""
nxt = nxt or _landing_for(user)
```

`_landing_for(user)`: a connected agency domain gives `/app` (today); a member whose memberships are only `client`
gives `/app`; a member with another role gives `/agency/c/<id>` when `visible_clients` returns exactly one client
(not archived), else `/agency`; anyone else `/workspace`. If the membership lookup raises, the code logs at exception
level ("Sign in landing lookup failed") and uses `/workspace`; sign in never fails because of it. The "again" error
render keeps the posted `next` (empty or not).

Tests: GET `/login`, read the hidden `next` from the form (empty), post the form back with the password, and land on
`/agency` (several clients), `/agency/c/<id>` (one client), `/app` (client only); with `?next=/agency/c/5/billing` the
POST lands there; an unsafe `next` (`//evil.example`) lands on the computed landing.

### 8.11 AI agents (`agency_ai_agents`, restyled, new ops)

- `op=start` with `card`: `agents.make_agent(card=card, name="", prompt="", channel=CARDS[card]["channel"],
  approve=True)`; the agent starts on and approves each message. R12: when an automation with the card's title and
  trigger was made for this client in the last 60 seconds, it is returned instead.
- `op=on` with `workflow`: the id must be in `agents.agents(...)` for this client, else 404; calls
  `workflows.update_workflow(active=True)`.
- `op=off` with `workflow` (R19): new `agents.turn_off(crm, actor, agency_id, client_id, workflow_id) -> {"stopped": n,
  "held": m}`. Inside one `crm._run(..., "workflow.manage", client_id=...)` write: check the workflow is an agent of
  this client (else `NotFound`); select the ids of its `active` runs; set `workflows.active = 0`; set those runs to
  `stopped` with note `automation turned off` (the same SQL as `update_workflow`); call `engine._drop_queued(conn,
  run_id, "agent turned off")` for each and add up the rows it cancelled (`m`); `n` is the number of runs stopped; log
  "Turned off" with both counts. Waiting drafts of those runs are skipped by the existing `_sweep` ("the automation
  stopped").
- Copy: card list heading "Pick a job for an agent", each card's title and description as today, button "Start".
  Notice after Start, for cards whose trigger is not `list`: "Your agent is on. It asks you before each message." with
  link "Change it" (to `agency_automation`); for list cards (`win_back`): "Your agent is ready. Run it for a list on its
  page." with link "Open it". Agent rows: name, "On" or "Off", button "Turn off" or "Turn on", "3 drafts waiting".
  Turn off notice: "Turned off. 2 people it was working on were stopped and 1 waiting message did not go." (counts of
  zero drop their clause: "Turned off. Nobody was waiting."). Notice action "Turn back on" with the line "New people
  start again. The 2 stopped people do not."

### 8.12 Email a list (`agency_email_list`, restyled, new op)

- Tag choice becomes links (`?tag=<id>`) so the page knows the count before Send. Confirm disclosure: "Email 42 people
  with the tag Past customers now?" yes "Yes, send to 42". Past sends show "Sending", "Waiting for the morning" or
  "Done"; while any part waits, button "Stop sending".
- `op=stop` with `workflow`: `campaigns.stop(...)` (section 10).

### 8.13 Phone app

- Home data: `drafts.for_app(...)` (new, section 9), `list_conversations(unread_only=True)` (exists, first 5),
  `cap.appointments(show="upcoming")` filtered to today (exists).
- Copy: tabs "Home", "Messages", "Jobs". Cards "Okay to send?" (row "To Ann Lee", the full draft text in an editable box,
  buttons "Send" and "Skip"), "New messages", "Today". Empty: "Nothing to send.", "No new messages.", "No jobs today."
  Notices "Sent.", "Okay. It goes out at 8:00 am." (an agent draft held for the customer's hours, R24), "Skipped.",
  "This one was already sent or skipped."
- Jobs rows: "Done" button; `<details>` "More" with "No show", "Confirm" and "Call".

### 8.14 Public pages (phase 5)

Same routes, forms, tokens and limits. Booking gets one `<details>` per day (the existing `cp-day` pattern) so a phone
shows days first and times inside. Copy keeps today's words except headings: "Pick a day", "Pick a time", "Your
details", button "Book it". Pay: "Pay $249.00 by card". Join: "Join Starter for $99 a month".

## 9. The narrow client permission (Q6): `draft.decide`

### 9.1 Today's facts (from the code)

- `ROLE_ACTIONS["client"]` = `message.read`, `message.send`, `appointment.update`, `note.create`, `contact.create`,
  `contact.update`.
- `ai_replies.send_suggestion` checks `message.send` through `_may_send`; `ai_replies.dismiss` checks `message.send`
  through `crm._run(..., "message.send", apply=go)`, which already hands `go` the `Principal`. `agents.send_draft`,
  `agents.skip_draft` and `agents.drafts` check `message.send` and refuse outside agents (`agents._may_send`). So at the
  service layer a client login could already decide drafts; only the routes were missing (the agency routes send client
  logins to `/app`). This design closes that at the service layer while adding the narrow route.

### 9.2 Change

- `crm/access.py`: add `"draft.decide"` to `ACTIONS`; add it to `AGENT_NEVER` (so `AGENT_CHOICES` on the Agents page
  does not change, and `register_agent` and `update_agent` refuse it); add it to `ROLE_ACTIONS["client"]`. Staff
  unchanged. Owner and admin get the name through `ACTIONS` but no member path checks it.
- New module `src/gambit/messaging/drafts.py`:
  - `require_client_rule(conn, p, kind, job)`: when `p.role == "client"`: `"draft.decide"` must be in `p.allowed`, and
    the job must be approve each now: for `kind == "sol"`, `job["status"] == "suggested"` and the client's
    `ai_reply_settings.mode == "suggest"`; for `kind == "agent"`, `job["status"] == "draft"`, the workflow is active and
    `steps[job.step_index]` is an AI step with `approve` true (the same read `agents._write` uses). Otherwise
    `Forbidden("draft.decide")`. For any other role it does nothing.
  - `for_app(crm, actor, agency_id, client_id)`: both kinds waiting for this client, filtered by the same rule, newest
    first, each with `kind`, `id`, `conversation_id`, `first_name`, `last_name`, `channel`, `subject`, `text`.
  - `stored_text(crm, actor, agency_id, client_id, kind, job_id)`: the draft's stored body and subject, read under the
    same rule (for 9.3).
- Hook points: `ai_replies._may_send` and `agents._may_send` return the `Principal`; `send_suggestion`, `send_draft` and
  `skip_draft` call `drafts.require_client_rule` right after loading the job row, inside the same transaction.
  `ai_replies.dismiss` calls it inside its `go(conn, batch, p)` with the `p` it is given, after loading the job.
- `agents.send_draft` returns the queued row's `send_after` (read from `outbox` by the key
  `wf:{run_id}:{step}:{channel}` that `engine._send` uses), or `None` when nothing was queued. Existing callers ignore
  the value (R24).
- Own business: `crm._read(..., client_id=client_id)` already limits a client login to its `member_clients`; another
  business answers `NotFound`, which the app turns into 404.

### 9.3 Route `client_app_draft`

POST `/app/c/<client_id>/drafts/<kind>/<job_id>`; inside the existing `safely` wrapper (same origin, CSRF, `NotFound` and
`Forbidden` become 404, `Invalid` becomes the notice). `kind` must be `sol` or `agent` (else 404). Form `op` is `send`
or `skip` (else notice "Pick Send or Skip."). The form always shows the draft text in an editable box, so `body` is
normally posted. When the `body` key is absent, the route fills `body` (and `subject` for agent emails) from
`drafts.stored_text` before calling the send function, because `send_suggestion` passes the body to `msg.queue` and
`send_draft` raises "Write a message first." on empty text. A posted but empty `body` is refused with that same notice.
Sol chat drafts pass `app.config["CAPTURE"]`. After an agent send, when the returned `send_after` is 60 seconds or more
away, the notice is "Okay. It goes out at 8:00 am." (the customer's local time), else "Sent." Redirect to
`safe_back(back, home)`.

### 9.4 Tests (owner required)

1. A client login sends its own business's Sol draft in suggest mode: 302, job `sent`, one outbox row.
2. A client login skips its own business's approve each agent draft: job `skipped`, the run goes on, no outbox row.
3. Another business in the same agency and a business in another agency: 404, jobs unchanged.
4. A Sol job when the client's mode is `answer`: 404, unchanged. An agent job whose step was switched to send by itself
   or whose automation is off: 404, unchanged.
5. With `draft.decide` removed from the client role (monkeypatched), the service raises `Forbidden`.
6. Snapshot: `ROLE_ACTIONS["client"]` equals the six actions above plus `draft.decide`, nothing else;
   `ROLE_ACTIONS["staff"]` equals today's set; `AGENT_CHOICES` equals today's tuple.
7. A member (owner and staff) can still send and skip drafts on the agency pages exactly as today (existing tests).
8. The new POST refuses a missing CSRF token and a foreign origin.
9. Agency pages stay closed to client logins (existing `test_other_clients_and_agency_pages_stay_closed`).
10. The one named change to an existing permission test (R20): in `tests/test_crm_access.py`, `CLIENT_ALLOWED` gains
    `"draft.decide"` (old set: the six actions above; new set: the six plus `draft.decide`), so
    `test_role_matrix[draft.decide]` passes for the client role and every other case is unchanged. The ledger gets a
    `Ruling:` line naming the test and both sets.
11. `test_agent_never_even_if_listed` extends its assertion to `{"client.delete", "contact.delete", "contact.export",
    "draft.decide"} <= AGENT_NEVER`; a new test shows `register_agent(..., allowed_actions=["draft.decide"])` and
    `update_agent(..., allowed_actions=["draft.decide"])` raise `Invalid`.
12. An empty posted `body` gives the notice "Write a message first." and changes nothing; an absent `body` sends the
    stored text.
13. An agent draft sent at 10 pm customer time (fixed clock): the notice reads "Okay. It goes out at 8:00 am." and the
    outbox row's `send_after` is 8:00 am local.

## 10. Undo and confirm rules (Q8), from the queue code

What the code does today:

- `MessagingService._queue` sets `send_after = now` for a member's send, and `next_allowed(now, zone)` (8 am to 9 pm in
  the customer's zone) for automatic and agent sends.
- `agents.send_draft` sends through `engine._send`, which calls `msg._queue(..., automatic=True, ...)` with the key
  `wf:{run_id}:{step}:{channel}`. A member sending an agent draft at 10 pm therefore waits until 8 am.
- Sol's member send (`send_suggestion`) uses the member path (`send_after = now`); a chat answer is written to the chat
  window at once; invoice emails (`notify.queue_notice`) are `maintenance` rows with `send_after = now`.
- The worker (`messaging/worker.py`) ticks every 5 seconds; `outbox.claim_due` moves due `queued` rows to `sending` with
  `UPDATE ... WHERE status = 'queued' AND send_after <= now`. `send_one` puts automatic rows back to `queued` with a new
  `send_after` when it is outside allowed hours, and retries passing failures after 1, 5 and 30 minutes.
- Email a list (`campaigns.send`) makes an active list automation and enrolls runs; `engine.run_due` queues their
  emails as automatic sends with the `wf:` key. `update_workflow(active=False)` stops active runs but leaves already
  queued rows, and returns 0 for an `active` only change; `engine._drop_queued(conn, run_id, why)` cancels a run's
  `queued` message rows by key prefix.

Rules:

| Action | Rule | Why |
|---|---|---|
| Send a reply, send Sol's draft, chat answer | no Undo, no extra confirm; the button names the person ("Send to Ann"); notice "Sent." | member path, `send_after = now`; leaves within one 5 second tick; an Undo could not be honest |
| Send an agent's draft (agency pages) | no confirm; if the outbox row's `send_after` is 60 seconds or more away, notice "Waiting to send until 8:00 am." with the notice action "Stop it" (`agency_message_stop`), else "Sent." | automatic send held to the customer's hours (R24) |
| Send an agent's draft (phone app) | notice "Okay. It goes out at 8:00 am." or "Sent."; no Stop in the app | section 18 |
| A message still waiting (status `queued`, `send_after` 60 seconds or more away) | "Stop it" in its thread row on the conversation (`agency_message_stop`), scope below | the queue can still stop it |
| Email a list | confirm with the count before; "Stop sending" while any part waits | many people; the queue holds automatic sends |
| Send an invoice (new or again) | confirm "Send $249.00 to ann@x.example?"; no Undo | the email leaves within a tick; Void stays available |
| Archive a client or a contact | confirm; then the notice action "Undo" (posts `archived=0` to the same endpoint) | restore already exists |
| Delete a client, contact, tag or field; release a number | confirm in plain words; no Undo (client delete and number release keep their typed checks) | permanent |
| Void an invoice | confirm "Void invoice 1001? It can no longer be paid." | permanent |
| Cancel an appointment | confirm "Cancel Ann Lee's repair on Tue Nov 25? We will tell her." | the customer is told |
| Mark Done, No show, Confirm | no confirm (daily; can be changed again on the appointment page) | |
| Turn an agent off | no confirm; notice with counts and the action "Turn back on" (R19, 8.11) | stopped people do not restart, so the notice says so |
| Skip a draft, dismiss Sol | no confirm; the button says "Skip" | nothing is sent |

Stop it scope (finding 17): it applies to any `outbox` row of this client with `kind = 'message'`, `status = 'queued'`
and `send_after` 60 or more seconds away, whoever queued it (a member retry, an automation, an agent, an outside agent).
In practice that is mostly automatic rows held for the morning, and retries. `message.send` is enough, so staff may stop
an automation's message. The automation run is not changed: it has already moved past that step, and its later steps
still go. Activity logs "Text stopped" or "Email stopped" with the member as actor.

`MessagingService.stop_waiting(actor, agency_id, client_id, message_id)` (new): `crm._run(..., "message.send",
client_id=...)`; finds the `outbox` row with this `message_id`, `kind = 'message'` and this client (else `NotFound`);
runs `UPDATE outbox SET status = 'cancelled', error = 'stopped by a member' WHERE id = ? AND status = 'queued'`; if no
row changed, `Invalid("Too late. It already went out.")`; else marks the message `cancelled` (only when it is still
`queued`) and logs the activity. Exactly one of the worker's claim and this update wins, because both change only rows
that are still `queued` inside a write transaction. Notice on success: "Stopped. It will not go."

`campaigns.stop(crm, actor, agency_id, client_id, workflow_id)` (new): requires `workflow.manage`; the workflow must be a
page send of this client (list trigger, the `Email: ` name, one email step) else `NotFound`; in one transaction: turn
it off and stop its active runs (the same SQL as `update_workflow`), call `engine._drop_queued` for each of its runs,
and return `{"stopped": n, "gone": m}` where `n` = the outbox rows `_drop_queued` cancelled plus the runs stopped that
had not queued their email yet (no outbox row with their `wf:` key), and `m` = the runs whose email row is `sending` or
`sent`. Notice: "Stopped. 12 emails did not go. 30 had already gone." or, when `n` is 0, "Nothing was waiting. All of it
had gone."

## 11. Errors and validation (new inputs only; existing ones keep their rules)

| Input | Rules | On failure | Logged |
|---|---|---|---|
| `client_id`, `conversation_id`, `message_id`, `job_id`, `workflow`, `type`, `contact` ids | integers; `guarded` and `id_arg` refuse values above `MAX_ID` | 404 | no |
| `agency_setup` with no setup permission | `ui_nav` rule | 404 | no |
| `needs` on `agency`, `agency_client` | only `all` changes anything; any other value is ignored | normal page | no |
| `agency_find` `q` | required, 2 to 200 characters after trimming; posted; stored in `_SEARCHES` keyed by the session and client 0 | notice "Type at least 2 letters." | no (never the words) |
| `agency_book` `start` | an ISO time from the offered list; checked again by `_free_person` inside the write | page shows "That time was just taken. Pick another time." with typed values kept (rendered, 200, not a redirect) | no |
| `agency_book` `name`, `phone`, `email`, `note` | name required, at most 200; phone or email required; email by `normalize.email`; note at most 2,000 | same page, problem shown | no |
| `agency_book` with capture off, or a type of another client | | 404 | no |
| `agency_book` confirmation not queued (no channel ready, no consent) | not an error | the booking stands; notice "We could not send her the details, so tell her yourself." | no |
| `agency_message_stop` on a row not waiting | | notice "Too late. It already went out." | info: "Stop refused for message %s" (id only) |
| `agency_billing op=invoice_send` | `to_email` required (format by `create_invoice`); total from `lines_from_form` above $0; then the `create_invoice` rules | notice "Add the email to send it to." or "Add an amount." or the existing message; nothing created; page rendered with typed values | no |
| `agency_invoice confirm=send` on a paid or void invoice, or without an address or amount | | the panel is not shown | no |
| `agency_ai_agents op=start` `card` | must be a key of `agents.CARDS`; AI agents switch on | notice "Pick one of the agent jobs." or the existing switch message | no |
| `agency_ai_agents op=on`, `op=off` `workflow` | an agent of this client | 404 | info: "Agent %s turned off (%s stopped, %s held)" |
| `agency_email_list op=stop` `workflow` | a page send of this client | 404 | info: "List send %s stopped (%s held back)" |
| `agency_notice_undo` in the session | the whitelist in 4.1 | dropped, the notice words still show | info: "Notice action ignored" |
| `client_app_draft` `kind`, `op`, `body` | `kind` in `sol`, `agent` (else 404); `op` in `send`, `skip`; absent `body` filled from the stored draft; empty `body` refused; body length rules of the send functions | 404, or notice | no message text ever |
| Login `next` | optional; `safe_redirect` with an empty default | ignored, landing computed | no |
| Login landing lookup | | `/workspace` | exception: "Sign in landing lookup failed" |
| Top bar "N left" and Needs you on every page | computed in a context processor | on any exception: log at exception level ("Set up count failed"), draw "Set up" with no count; the page still renders | exception |
| `today.*` on Home and Today | | `NotFound` or `Forbidden` 404 (via `guarded`); any other error is a 500 like every page | exception (Flask) |

Who owns each invariant:

- Permission: the service layer (`CrmService` principal, `drafts.require_client_rule`, `Capture.book_for`,
  `campaigns.stop`, `agents.turn_off`, `stop_waiting`). `ui_nav` only hides links; a page test proves every shown link
  opens (section 15).
- Approve each for client logins: `messaging/drafts.py`, because both the app routes and any future caller must obey it.
- Reply window and consent for member bookings: `MessagingService._reply_state` and `send_confirmation`, because every
  later send (replies, automations, agents) reads the same state.
- Stop atomicity: the outbox's `WHERE status = 'queued'` predicate, shared with `claim_due`.
- Confirm before send to a list and invoice: the page (existing endpoints keep their contracts, R4); the server still
  has the 10 minute repeat guard for lists, and `op=invoice_send` refuses a missing address or amount.
- Notice actions: the frame's whitelist (4.1), because the session value is rendered as a form.
- Brand contrast: `brand.check_accent` at save.

## 12. Clicks before and after

Today's counts are from brainstorm.md (home there was `/workspace`, so they include "Clients" and the client name).
After counts are from the client Home and from Today (R1); both must be 3 or fewer.

| # | Task | Today desktop / phone | From Home, desktop and phone | Path from Home | From Today, desktop and phone | Path from Today |
|---|---|---|---|---|---|---|
| 1 | See who needs an answer and answer: a plain message, Sol and agents off (R27) | 5 / 6 per client | 2 | New message row "Answer" › "Send to Ann" | 2 | New message row (across clients) "Answer" › "Send to Ann" |
| 1 | The same with a Sol or agent draft waiting | 5 / 6 per client | 2 | Needs you row "Check and send" › "Send to Ann" | 2 | Needs you row (across clients) › "Send to Ann" |
| 2a | Today's and tomorrow's appointments | 1 to 3 / 2 to 4 | 1 | Calendar tile | 2 | client row › Calendar tile |
| 2b | Book one for a customer | 6 / 7 | 2 | Calendar tile › a time button (name and phone typed) | 3 | client row › Calendar tile › a time button |
| 3a | Add a customer | 4 / 5 | 2 | Customers tile › Add | 3 | client row › Customers tile › Add |
| 3b | Find a customer | 5 / 6 | 3 | Customers tile › Find › the name | 2 | Find › the name |
| 4a | Make an AI agent from a job card | 5 / 6 | 3 | Set up › AI agents step "Set up" or "Open" › Start | 3 | row shortcut "Set up" › AI agents step › Start |
| 4b | Turn it on or off | 5 / 6 | 3 | Set up › AI agents step "Open" › Turn off | 3 | row shortcut "Set up" › AI agents step "Open" › Turn off |
| 5a | Send an invoice | 6 / 7 | 3 | Money tile › Send now › Yes, send | 3 | row shortcut "Money" › Send now › Yes, send |
| 5b | See who paid | 3 / 4 per client | 1 | Money tile (Paid list) | 1 | row shortcut "Money" |
| 6a | Set up a new client | 3 / 4 | 3 | picker › Add a client › Add (lands on Set up) | 2 | Add a client › Add |
| 6b | See what is left | about 11 / 12 | 0 to 1 | the Home meter row and the top bar "N left"; Set up for the list | 0 to 1 | the row's "2 set up steps left"; row shortcut "Set up" for the list |
| 7 | This month's results (leads, booked, paid, reviews asked) | 3 / 4, plus 1 for paid | 0 | This month band; "See all results" for the full report | 1 | client row |
| 8a | App: see new messages | 0 | 0 | Home "New messages" | n/a | |
| 8b | App: approve Sol's and agents' drafts | not possible | 1 | Home "Okay to send?" › Send | n/a | |
| 8c | App: see today's jobs | 0 to 1 | 0 | Home "Today" | n/a | |

Phone equals desktop because the same four top bar items stay visible (bottom bar), the Today row shortcuts are 48 px
links that stay visible on phones, and nothing sits behind a hidden menu. Paths 4a and 4b work both before and after the
first agent exists, because every Set up step keeps its button (finding 4).

## 13. Main choices per screen

Counting rules: R22 (section 3).

| Screen | Top bar | Body main choices | Count |
|---|---|---|---|
| Today | picker, Home, More (3) | Needs you list, Find form, Clients list (rows with shortcuts), Add a client | 4 |
| Client Home | 4 | Answer, Calendar, Customers, Money tiles; Needs you list (with the Set up row) | 5 |
| Client Home, archived | 4 | Restore, the tiles (up to 4) | 5 |
| Set up | 4 | steps list, Next | 2 |
| Client More | 4 | 5 group disclosures | 5 |
| Agency More | 3 | 5 group disclosures | 5 |
| About this client | 4 | Details, Phone app, Sales steps, Template, Archive or delete | 5 |
| Answer | 4 | filter links, Waiting list, Everyone list | 3 |
| Conversation | 4 | thread list (Stop it inside rows), draft card (Send, Skip), reply form | 4 |
| Calendar | 4 | appointments list, Book a time (time buttons with the fields) | 2 |
| Book a time | 4 | kind links, time buttons with the fields | 2 |
| Customers | 4 | Add form, Find form (More ways to find inside), list (Change the ticked ones inside), More | 4 |
| Contact | 4 | Details, Book a time, Write to them, Notes, More | 5 |
| Money | 4 | Send an invoice (Send now, Save as draft), Waiting list, Paid list, Monthly retainers | 5 |
| Invoice | 4 | Send, Mark as paid, Change it, Void | 4 |
| Invoice with confirm | 4 | Yes, send; Not now; Mark as paid, Change it, Void below the panel | 5 |
| AI agents | 4 | job cards (Start), your agents (Turn on or off), drafts waiting | 3 |
| App Home | 3 tabs | Okay to send list, New messages list, Today list | 3 |
| App Messages | 3 tabs | list | 1 |
| App conversation | 3 tabs | draft card (Send, Skip), reply form, Call | 4 |
| App Jobs | 3 tabs | list (Done; More) | 1 |
| Public booking | none | day disclosures, time buttons, Book it | 3 |
| Public form, chat, pay, join | none | 1, 2, 1, 1 | at most 2 |

Setup pages (Messaging, Booking, Forms, Chat, Sol answers) and power pages (Automations, the automation builder,
Account templates, Rebilling, Plans, Health) keep their many fields; phase 3e and 3f group each into at most 5 cards with
one primary button each and move rare settings into `<details>` "More settings". Each such page's test asserts at most
5 main choices outside disclosures by `main_choices(html)`.

## 14. Accessibility, CSP and no JavaScript

- No inline script anywhere in the new templates; the only script on agency pages stays the nonce'd theme snippet in
  `_head.html` and `gambit.js`. No `on*` attributes. No service worker, no notification prompt (the manifest stays
  without one).
- Style attributes: only the brand custom property on `<body>` (allowed by today's `style-src 'self' 'unsafe-inline'`).
  The meter uses `<meter>`, not a width style.
- Every screen works without JavaScript: picker, More groups, confirms and "More" in rows are `<details>`; every action
  is a form post; search is a form post; the reply channel choice is radio buttons.
- Labels on every field; `aria-current="page"` in the top bar and tabs; one `h1` per page; a skip link; `role="status"`
  notices and the `role="alert"` suspended line; tiles' accessible names include the count; the unread dot has the name
  "New messages"; icons hidden from screen readers.
- Contrast 4.5:1 or better for all text on the backgrounds the token table allows; 3:1 for control borders; focus
  outline 3 px on every focusable element; 48 px minimum touch size (44 px is the floor).
- Keyboard: tab order follows the page; `<summary>` opens with Enter and Space.
- Tests: a template scan over the templates migrated so far (a list in the test that grows each phase) fails on
  `<script` without `src` or `nonce`, on `on[a-z]+=` attributes and on `style="` except the brand property. The scan
  skips text inside `<code>` and `<pre>` (the escaped embed snippets in `booking.html` and `forms.html`). A `ui.css` test
  checks the min size, focus rules and the contrast pairs exist.

## 15. Testing

Every change starts with a failing pytest test, fakes only (`AgencyEnv`, demo messaging, fake auth, fake Stripe, the
`conftest.py` guard on the real data folder).

- Unit (no Flask): `ui_nav` (for owner, admin, staff and client roles crossed with every `Features` mix, every returned
  endpoint is allowed by that role's set and the feature); `today.py` against a temp `crm.db` with a fixed clock (each
  count and each Needs you kind, ordering, the 5 row limit, the late rule with one undated and one overdue invoice, the
  missed call rule, Booked leaving out requested and cancelled, time zones at midnight); `drafts.require_client_rule`;
  `stop_waiting` (waiting, already claimed, wrong client, a staff member stopping an automation row with the run's
  status unchanged); `campaigns.stop` (the `n` and `m` counts); `agents.turn_off` (a morning held row is `cancelled`
  after Off, the stopped and held counts, Turn back on leaves stopped runs stopped); `Capture.book_for` (same times as
  `free_times`, taken time, notice window, Google busy, client role refused; after booking, `last_inbound_sms`,
  `last_inbound_email` and `unread` are unchanged; a contact with no text consent who never wrote gets no text; an
  email confirmation is queued when email is ready; `_reply_state` stays false after a manual appointment); access
  snapshots; the notice action whitelist (an unknown endpoint is ignored).
- The New message kind (R27) has its own unit test, `tests/test_crm_today.py::test_needs_you_new_message_kind`: an
  unread conversation with no waiting draft gives a New message row; with a waiting Sol suggestion or agent draft it
  gives that draft's row and no New message row; New message rows come before every other kind.
- Page tests (Flask test client): for each new or changed page, status, key words present, expected links present
  (built with `url_for`), no-store header, and every existing form action and `op` listed in section 8 still present.
- Q9 link test (finding 14): parametrized over roles {owner, admin, staff} crossed with feature sets {all on, messaging
  off, capture off, money off, `GAMBIT_AI_AGENTS` off, `GAMBIT_AI_REPLIES` off}. Every href in the top bar, tiles,
  Needs you, Today rows and their shortcuts, Set up, both More pages and About is fetched and must answer 200 or 302,
  never 403 or 404; every form `action` shown is posted with a valid CSRF token and an empty body and must not answer 403
  or 404. The client role on `/app`: every tab and the draft forms render, and every agency href answers the existing
  redirect to `/app`.
- Click path tests: one test per task in section 12, from Home and from Today, follows the links and forms in the test
  client and asserts the press count. Task 4b runs with an agent that already exists (Agents step Done). Task 1 also
  runs with `GAMBIT_AI_REPLIES` and `GAMBIT_AI_AGENTS` off, in
  `tests/test_ui_click_paths.py::test_task1_plain_message_sol_and_agents_off`, parametrized over `home` and `today`
  (demo messaging and an unread text from a customer): the text shows as a New message row, one press ("Answer")
  opens the conversation, the reply form's Send answers it (one queued outbox row), 3 or fewer presses in all.
- Sign in tests in 8.10.
- Copy tests: no dashes in template source text of `agency/`, `app/`, `capture/` and `_ui.html` after stripping Jinja
  and tags (R16); no paragraphs over 25 words on the new screens.
- Shared helpers in `tests/ui_helpers.py` (stdlib `html.parser`): `visible_text`, `hrefs(html, within)`,
  `forms(html)`, `main_choices(html)` and `text_links(html)` (the R22 rule, one unit test per clause in
  `tests/test_ui_helpers.py`).
- Screens: the phase 1 harness pattern (`.agents/tasks/solwise-ui-revamp/capture/`) renders "after" pages and
  screenshots outside `tests/` for the owner; it is not part of the suite.

## 16. Phases (each ships alone)

Each phase: brainstorm notes if anything is open, a plan in `docs/superpowers/plans/`, TDD, a ledger section with
`Ruling:` lines, an independent review on the most capable model, one fix pass, full suite green, then the owner's OK
before any commit, push or deploy. Before each deploy: backup, then the part 8 checks in `docs/deploy-lightsail.md`
(`docker compose ps`, logs with no errors, `/healthz` 200, the backup listed, a page check of `/agency` and `/app`).

| Phase | Ships | Main tests |
|---|---|---|
| 1. Design layer and Home | `ui.css`, `_ui.html`, new icons, `today.py`, `ui_nav.py`, client Home (`home.html`), Today body with row shortcuts, About page (`client.html` regrouped); the old 21 link menu stays (Overview becomes "Home", plus "About" until phase 2) | today unit tests, Home and Today page tests, About keeps every Overview form, archived Home, dashes, CSP scan |
| 2. Navigation and Set up | new agency frame (top bar, bottom bar on phones, picker with unread dot, suspended alert, notice link and notice action), Set up page, More pages, sign in landing, Add client to Set up | Q9 link test, click paths 1, 2a, 5b, 6, 7 from both screens, sign in tests, notice whitelist |
| 3a. Answer | inbox, conversation (one draft card, one reply form), Calls filter, Stop it | stop tests, path 1 |
| 3b. Calendar | Calendar page, Book a time, `book_for`, `_reply_state` and `send_confirmation` changes | booking parity and consent tests, path 2a, 2b |
| 3c. Customers | contacts, contact, import, tags and fields, deals, Find on Today, Email a list confirm and Stop sending | paths 3a, 3b, campaigns.stop, existing ops present |
| 3d. Money | billing, Send now, invoice confirm, agency Money | path 5a, 5b, invoice_send refusals, existing ops present |
| 3e. Set up pages | messaging, booking, forms, chat, Sol answers, AI agents (Start, on and off, `turn_off`), brand | paths 4a, 4b, R12, turn_off tests |
| 3f. The rest | automations, account templates, templates, activity, approvals, agents, usage, health, plans, rebilling, start; drop legacy sheets, delete `agency.css`, remove inline styles in `unmatched_email.html` | legacy class test empty, at most 5 main choices per page |
| 4. Phone app | `draft.decide`, `drafts.py`, `client_app_draft`, `send_draft` return value, Messages tab, Home, Jobs; delete `phone_app.css` | section 9.4 (including the named `CLIENT_ALLOWED` change), path 8 |
| 5. Public pages | booking, manage, form, chat, connect, pay, join, report abuse, not available; delete `capture.css`; remove inline styles in `report_abuse.html` | existing public tests, framing headers unchanged, brand applied |

## 17. Risks

- Copy tests churn: many existing tests assert page words. Mitigation R20, and route, status, permission and data
  assertions never change except the one named in R20.
- Legacy CSS clashes while both layers load (element rules in `product.css` and `workspace.css`). Mitigation: `ui-`
  prefixes, `ui.css` last, per phase screenshots.
- Today's queries grow with clients. Mitigation: one query per kind over the visible ids, `LIMIT` on rows; measured in
  a test with 200 clients.
- Wrong counts break trust (for example "Booked"). Mitigation: each count has a unit test with its exact definition, and
  the Results page keeps its own labels.
- Today's row shortcuts make each client row a little busier than a plain row (R1, confirmed by the owner on
  2026-11-24).
- The counting rule R22 excludes the top bar (confirmed by the owner on 2026-11-24).
- The Set up meter lives inside Needs you (R7), which differs a little from the mockup.
- Rare pages are one press deeper (More group disclosures). They are not daily.
- The new client permission is security sensitive. Mitigation: the service check, the snapshot tests and section 9.4.
- Member bookings touch the reply rules (R23). Mitigation: the change only narrows the rule (`source = 'booking'`), no
  `manual` rows exist today, and tests cover both sources.
- A Stop shown just as the worker claims the row. Mitigation: the 60 second display rule and the atomic update; the
  notice tells the truth.
- Headless Chrome cannot shoot narrower than about 500 px; phone checks also need a real phone before the owner signs off.

## 18. Out of scope

- The analyst product (`/workspace`, Explore, Reports, plans, outreach pages) and its 17 stylesheets; the public home
  page `/` and the sign in and sign up page looks (only the landing address changes). A later project can move them to
  `ui.css`.
- New features beyond the rulings: no new automations, no new AI behavior, no schema change (R15).
- Undo or Stop in the phone app; booking from the phone app; a theme switch on agency pages; dark theme for the app
  and public pages.
- Restarting people an agent was working on after it is turned back on.
- Real review counts from Google or Yelp.
- Any JavaScript enhancement (the pages must work without it; nothing is added).

## 19. Review responses (design review of the first pass, 2026-11-24)

Every finding is addressed in this pass; none is backlogged or ignored.

| # | Severity | Response | Where |
|---|---|---|---|
| 1 | HIGH | Addressed. The GET renders `next` only when asked for; the POST computes the landing when the posted `next` is empty; GET then POST tests for each landing. | 8.10, R14 |
| 2 | HIGH | Addressed, and widened: `book_for` calls `conversation_for` only, contact source "booked by a member", two notice variants. The code also counts any appointment as the customer reaching out in `_reply_state` and `send_confirmation` always passes `is_reply=True`, so both now follow the booking's source (R23). | 8.7, R6, R23, 15 |
| 3 | HIGH | Addressed with option (b) without the remembered client landing (that would contradict Q2): Today rows carry "Set up" and "Money" shortcuts, so every task is 3 or fewer from Today too. R1 and R22 are listed for the owner to confirm before planning. | 3, 8.1, 12 |
| 4 | HIGH | Addressed. Every shown step keeps its button ("Open" when done, "Set up" when left); click path test for 4b with an agent that exists. | 4.4, 6.2, 8.3, 15 |
| 5 | MEDIUM | Addressed. R20 names the one exception (`CLIENT_ALLOWED` gains `draft.decide` in phase 4 with a ledger line); `AGENT_NEVER` assertion extended; `register_agent` and `update_agent` refusal tests. | R20, 9.4 items 10 and 11 |
| 6 | MEDIUM | Addressed. Agent draft sends are split out (R24); `send_draft` returns `send_after`; notices for agency and app; 10 pm test. | 9.2, 9.3, 10, 9.4 item 13 |
| 7 | MEDIUM | Addressed. New `agents.turn_off` stops runs and cancels their queued rows in one transaction and returns both counts; copy and the Turn back on note; tests. | 8.11, R19, 15 |
| 8 | MEDIUM | Addressed. Late rule needs `due_date <> ''` (R26); test with undated and overdue invoices. | 7, R26, 15 |
| 9 | MEDIUM | Addressed. Template card holds Apply plus a "Save as a template" disclosure; archived client Home has the Restore card; page tests assert the forms. | 4.3, 4.6, 8.2, 8.5 |
| 10 | MEDIUM | Addressed. Every form and section of contacts, contact, billing and invoice has a named place; retainers at `#retainers`; page tests assert the ops and actions. | 8.8, 8.9 |
| 11 | MEDIUM | Addressed. Home has one combined "N more need you" link (to `needs=all`); late invoices past 5 show in the Money tile; the conversation shows one draft card at a time (R25) instead of a link to the owner only AI agents page (which staff cannot open); Stop it sits in thread rows; one reply form with a channel choice. | 4.3, 8.2, 8.6, 13 |
| 12 | MEDIUM | Addressed. R22 added with its cost, for the owner to confirm with R1. | 3, 13 |
| 13 | MEDIUM | Addressed. Workspace group is Overview, Explore, Reports, Assistant, Plans; Tasks is the Plans page tab; both tables match. | 4.5, 5 |
| 14 | MEDIUM | Addressed. The Q9 test is parametrized over owner, admin and staff and six feature sets, fetches hrefs and posts shown forms; client role app test added. | 15 |
| 15 | MEDIUM | Addressed. The frame keeps the suspended alert and notice link, adds the unread dot, and stores the notice action in `session["agency_notice_undo"]` with a whitelist; test for an unknown endpoint. | 4.1, 6.2, 11 |
| 16 | MEDIUM | Addressed. `op=invoice_send` refuses a missing email or a $0 total before creating anything; "Not now" keeps the draft with its notice. | 8.9, 11 |
| 17 | MEDIUM | Addressed. Stop it scope, permission, effect on the run and activity line stated; staff stop test. | 10, 15 |
| 18 | NIT | Addressed. Home is new `agency/home.html`; About reuses `agency/client.html`; other new templates named. | 4.2 to 4.6, 8.7 |
| 19 | NIT | Addressed. `setup_steps` and `client_counts` take `rt`. | 7 |
| 20 | NIT | Addressed. The booking step query is spelled out. | 4.4 |
| 21 | NIT | Addressed. The scan covers migrated templates, skips `<code>` and `<pre>`; legacy inline styles removed in 3f and 5. | 6.5, 14, 16 |
| 22 | NIT | Addressed. The token table lists allowed backgrounds; pills sit on `--ui-card`. | 6.1 |
| 23 | NIT | Addressed. "Plans you sell". | 4.5, 5 |
| 24 | NIT | Addressed. `n` and `m` defined. | 10 |
| 25 | NIT | Addressed. List cards get "Your agent is ready. Run it for a list on its page." | 8.11 |
| 26 | NIT | Addressed. Field names `title`, `to_email`, `due_date`, `desc_1`, `qty_1`, `unit_1` (lines 2 to 8 as today). | 8.9 |
| 27 | NIT | Addressed. Booked counts `booked`, `completed`, `no_show`; requested left out. | R11, 7 |
| 28 | NIT | Addressed. The route fills an absent body from the stored draft and refuses an empty one. | 9.3 |
| 29 | NIT | Addressed. "Archive or delete" link is owners and admins only. | 4.5 |

Also corrected from the review's notes: `ai_replies.dismiss` is hooked inside its own `crm._run` `go` (9.2), and
`send_confirmation`'s consent behavior was confirmed in code (it passes `is_reply=True`), which led to R23.

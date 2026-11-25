# Design review: UI revamp spec, second pass (2026-11-24)

Spec reviewed: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` (second pass, with the section 19 responses).
Checked against: the owner's three messages, `brainstorm.md` (inventory and Direction A mapping), `progress.md` (owner rulings and spec rulings), the first pass review, and the code on `feat/white-label`: `crm/access.py`, `web/app.py` (sign in), `web/agency_routes.py`, `web/client_app.py`, `web/messaging_routes.py`, `web/automation_pages.py`, `web/money_pages.py`, `web/account_template_pages.py`, `capture/booking.py`, `capture/chat.py`, `messaging/service.py`, `messaging/rules.py`, `messaging/ai_replies.py`, `automations/agents.py`, `automations/engine.py`, `automations/campaigns.py`, `results/report.py`, `crm/store.py`, `templates/base.html`, `templates/_head.html`, `templates/app/_layout.html`. No tests or builds were run.

Verdict: **CHANGES_REQUESTED** (1 HIGH, 9 MEDIUM, 11 NIT).

All 29 first pass findings are addressed in the text, and the fixes I checked against the code hold (sign in `next`, member booking consent, `draft.decide`, `turn_off`, the late rule, Stop it). The remaining blockers: task 1 is not 3 presses from Today for an ordinary unanswered message; several screens have no main choices count, and the counting rule cannot be applied mechanically; phase 1 links to endpoints that ship in later phases; and a few flows have missing data (agent drafts with no conversation, the Stop it action after an agent send, the sign in landing's membership pick, app tabs with a feature off, and the Q9 form test).

## Findings

### HIGH

**1. HIGH. Task 1 ("see who needs an answer and answer them") is 4 presses from Today for a plain unanswered message, but section 12 says 2.**
Where: sections 2 (ruling 1), 4.2, 7 (`today.needs_you`), 8.2, 12 (task 1).
Needs you holds only Sol replies, agent drafts, missed calls, approvals and late invoices. A customer text or email with no Sol or agent draft never appears in it. That is the most common case, because Sol and agents are behind `GAMBIT_AI_REPLIES` and `GAMBIT_AI_AGENTS` and are off for many clients. From Today the path is then client row › Answer tile › the person › Send to Ann = 4. The table's "Needs you row (across clients) › Send to Ann = 2" holds only when a draft exists. The brainstorm's verified problem "who needs an answer across clients: confirmed missing" also stays unsolved for plain messages. Today is the landing page for every agency with 2 or more clients (Q2), so this is the DONE rule failing for the first task.
Fix: add a "New message" kind to `today.needs_you`, placed first:
- Rule: conversations of the visible clients with `unread > 0` and no waiting Sol job (`ai_reply_jobs.status = 'suggested'`) or agent draft (`agent_jobs.status = 'draft'`) for that contact. A conversation with a draft shows once, as its draft row. Permission `message.read`. Oldest `last_message_at` first.
- Row: title is the customer's name, detail is the first 80 characters of their last inbound message, button "Answer" (to `agency_conversation`, anchor `#reply`).
- Path from Today and from Home: "Answer" › "Send to Ann" = 2.
- Add a unit test for the kind (unread, no draft; unread with a draft shows once) and a click path test for task 1 with Sol and agents off.
- Update ruling 1's row list in section 2 as a spec decision (`Ruling:` line), since it adds a row kind to the owner's Direction A list.

### MEDIUM

**2. MEDIUM. Section 13 gives no main choices count for about 30 screens.**
Where: section 13, and the DONE rule "no screen offers more than 5 main choices".
Counts exist for 23 screens. These have none: Find results (`agency_find`), Add a client (`agency_client_new`), Results (`agency_report`), Calls, Appointment detail, Import and its confirm step, Tags and fields, Deals (`agency_pipeline`), Email a list, Account template (client), Automations, the automation page, Messaging, Booking setup, Forms, Chat, Sol answers, Brand, Templates, Template edit, Activity, Approvals, Agents for other apps, Agent edit, Account templates (agency), Health, Unmatched email, agency Money, Plans you sell, Rebilling, both Usage pages, `start.html`, the app picker (`pick.html`), public manage (`cap_manage`), Google connect, report abuse, not available. The closing paragraph promises "at most 5 cards" for setup and power pages without saying which cards. Daily and weekly pages (Find results, Results, Calls, Appointment, Add a client) are covered by neither the table nor the promise. Some are clearly hard: Automations has 17 buttons today and Booking setup has 65 fields.
Fix: add a row to section 13 for every screen above, with its cards or body choices and the count, the same way as the rows that exist. Examples: "Find results | 4 | results list, Find form | 2"; "Appointment | 4 | Done, No show, Move (details), Cancel (confirm) | 4"; "Automations | 4 | ready templates list, Build (details), Describe (details), your automations list, Review link (details) | 5". Where a page's grouping is left to phase 3e or 3f, name the cards now so the plan has a target the test can check.

**3. MEDIUM. R22 does not say how controls nested inside a counted card or disclosure count. Read literally, it gives counts above 5 on screens section 13 lists at 4 or 5.**
Where: R22 (section 3), sections 8.5, 8.8, 8.9 and 13, and `main_choices(html)` in section 15.
R22 says "a form with its submit counts 1 and each further submit counts 1 more" and "a `<details>` disclosure counts 1". Under that reading:
- Customers: Add form 1, Find form with Find and Filter submits 2, "More ways to find" disclosure 1, list 1, "Change the ticked ones" disclosure 1, More disclosure 1, and "Show everyone" = 7 or 8. Section 13 says 4.
- Money: Send an invoice 2, "More lines" disclosure 1, Waiting list 1, Paid list plus the Payments list 2, retainers 1 = 7. Section 13 says 5.
- Contact: the Details form holds "Tags and more", and More holds 5 forms.

Section 8.5 uses an unstated rule ("counted as the card"). `main_choices(html)` is the test oracle, so it needs the exact rule.
Fix: add to R22: "A card (`ui-card`) or a top level `<details>` counts 1 plus 1 for each submit button visible outside a nested `<details>`. Controls inside a nested `<details>` do not count. Pager links (Previous, Next) are part of their list. Text links inside a closed disclosure are not counted against the 2 text link limit." Then recount every row in section 13 by that rule, and write `main_choices` to implement exactly that rule, with one unit test per clause.

**4. MEDIUM. Phase 1 ships links to endpoints that do not exist until phases 2 and 3c.**
Where: section 16 (phase 1 row), sections 4.2 and 8.1.
Phase 1 ships the "Today body with row shortcuts" and the Find a customer box. The "Set up" shortcut targets `agency_setup` (phase 2), and the Find form posts to `agency_find` (phase 3c, "Find on Today"). `url_for` on an endpoint that is not registered raises `BuildError`, so `/agency` would fail with a 500. If the links are written by hand instead, they 404. Either way phase 1 cannot ship alone, and it breaks Q9.
Fix: choose one of these.
- (a) Move `agency_setup` and `agency_find` into phase 1 with their tests.
- (b) Phase 1's Today omits the Set up shortcut and the Find box. Phase 2 adds the Set up shortcut and phase 3c adds Find. Each phase's Q9 test covers what it ships.

Recommend (b), because it keeps phase 1 small. Then the click path tests for 4a, 4b and 3b from Today belong to phases 2 and 3c.

**5. MEDIUM. An agent draft can exist for a contact with no conversation, and then the Needs you row, the one draft card (R25) and `drafts.for_app` have nowhere to point.**
Where: sections 7 (`needs_you` agent drafts, `tiles` answer count), 8.2 (row button to `agency_conversation#draft`), 8.6, 9.2 (`for_app` returns `conversation_id`).
`agents._job` inserts `agent_jobs` with a `contact_id` and never calls `conversation_for`. `agents.drafts` joins contacts, not conversations. A conversation is made only on first message or by `reached_out`. A "Quote follow up" (stage trigger) or "Win back" (list trigger) agent can therefore write a draft for an imported contact who never wrote in. That draft has no `agency_conversation` to open: the Needs you row has no target, the Answer count misses it, and the app row has a null `conversation_id`.
Fix: state the rule. The agent draft row links to `agency_conversation` when a conversation exists. Otherwise it links to a new GET target that needs no write. Preferred: `agency_contact` with anchor `#draft`, where the contact page shows the same single draft card (same Send and Skip forms posting to `agency_ai_agents` with `back`). The tile count counts drafts by contact, not by conversation. `for_app` returns `conversation_id` or `None`, and the app shows the draft card on Home only (no link) when it is `None`. Add a test: a stage triggered draft for a contact with no conversation shows in Needs you, opens, and sends.

**6. MEDIUM. The "Stop it" notice action after an agent draft send needs ids that `send_draft` does not return.**
Where: sections 4.1 (whitelist values `client_id`, `conversation_id`, `message_id`), 9.2 ("`send_draft` returns the queued row's `send_after`"), 10 (agent draft row).
`agency_message_stop` is `/agency/c/<id>/inbox/<conv>/messages/<msg>/stop`. To render the notice action, the `agency_ai_agents op=send` handler needs `message_id` and `conversation_id`. It gets only `send_after`. When the draft is sent from the AI agents page, there is no `conversation` form field either.
Fix: `send_draft` returns `{"send_after": str, "message_id": int, "conversation_id": int}` read from the outbox row with key `wf:{run_id}:{step}:{channel}` (`outbox.message_id`, then `messages.conversation_id`), or `None` when nothing was queued. The handler sets `session["agency_notice_undo"] = {"endpoint": "agency_message_stop", "values": {"client_id", "conversation_id", "message_id"}, "fields": {}, "word": "Stop it"}` only when `send_after` is 60 seconds or more away. Update 9.2, 9.3 (the app uses only `send_after`) and test 13.

**7. MEDIUM. The sign in landing does not say which membership decides it or how `app.py` reaches the CRM. A mixed member can land on a page that bounces.**
Where: section 8.10 (`_landing_for(user)`), R14.
- `login_submit` lives in `app.py`. Memberships and `visible_clients` come from `CrmService`, which `register_agency_routes` wires up. The spec names no seam.
- `session.clear()` runs before the redirect, so `session["agency_id"]` is gone. `context()` then uses `rows[0]`, and on a connected domain `client_app` uses `pick_membership(rows)`. If `rows[0]` is a `client` membership and a later row is `staff`, the rule "a member with another role gets `/agency`" sends them to `/agency`, and `context()` redirects them to `/app`.
- "Exactly one client" does not say in which agency.

Fix: `register_agency_routes` stores `app.extensions["agency_landing"] = landing_for(user) -> str | None`, the same pattern as `brief_lookup`, and `login_submit` calls it after the session is rotated. `landing_for` picks the membership the way the next request will: `pick_membership(rows)` on a connected domain, else `rows[0]`. If that row's role is `client`, the landing is `/app`. Otherwise it counts `visible_clients` (not archived) in that row's agency: exactly one gives `/agency/c/<id>`, anything else gives `/agency`. With no rows, or the hook missing, the landing is `_home_after_login()`. Add a test for a user whose first membership is `client` and second is `staff`.

**8. MEDIUM. Phone app tabs and sections lead to a 404 when capture or messaging is off, against Q9.**
Where: sections 4.7, 8.13, R9, 15 (Q9 test: "the client role on `/app`: every tab and the draft forms render", with all features on only).
`client_app_jobs` aborts 404 when `CAPTURE` is missing. `client_app_conversation` aborts 404 when the messaging runtime is missing, and the new `client_app_inbox` will too. Today's `app/_layout.html` always draws the Jobs tab. The spec keeps three fixed tabs and never hides one.
Fix: the tab bar shows Messages only with the messaging runtime and Jobs only with capture. Home hides "New messages" and "Okay to send?" without messaging, and hides "Today" without capture. When only Home is left, the tab bar is not drawn. Extend the Q9 test's client role case over the same feature sets (all on, messaging off, capture off, `GAMBIT_AI_REPLIES` off, `GAMBIT_AI_AGENTS` off), and assert every href on every app page answers 200 or 302.

**9. MEDIUM. The Q9 form test ("posted with a valid CSRF token and an empty body and must not answer 403 or 404") cannot pass on existing endpoints and would change data as it runs.**
Where: section 15, Q9 link test.
- Existing endpoints 404 on an empty body by design, and R4 keeps their contracts. `agency_ai_agents` with no `op` falls through to `job = 0` and aborts 404. `agency_sol_suggestion` 404s when the job is not in the conversation.
- An empty body is also destructive. `agency_client_archive` reads `archived` with default `"1"`, so an empty post archives the client and the later fetches change. `agency_contact_archive` does the same.

Fix: "Each shown form is submitted as the browser would send it: its rendered hidden inputs and default values, plus the CSRF token. Each submit runs in a fresh `AgencyEnv`. The answer must not be 403 or 404. A 302 or a 200 with a notice is a pass." Forms that need a typed value to do anything (delete with the typed name) still post their defaults and expect the refusal notice.

**10. MEDIUM. The missed call rule hides missed calls whenever the automatic text back (or an agent) sends.**
Where: section 7, `today.needs_you` missed calls: "no later outbound message or call in that conversation".
`phone_numbers.textback` is the missed call text back, an automatic outbound text sent seconds after the call. The "Missed call follow up" agent card sends one too. With either on, every missed call gets an outbound message at once and never shows in Needs you, though no person has called back.
Fix: "no later outbound call, and no later outbound message whose `messages.actor` is a member (`user:...`)". Text backs, Sol, agents and automations do not count as an answer. Add a unit test with a text back row.

### NIT

**11. NIT.** Section 8.10 names `login_page`. The functions in `app.py` are `login` (GET) and `login_submit` (POST). Use those names so the plan points at the right code.

**12. NIT.** "Needs you: at most 5 rows; ... the last row is the Set up meter" (4.3, R7) can be read two ways: 5 rows plus the Set up row, or 4 kind rows plus the Set up row. Pick one. Suggest "at most 4 kind rows plus the Set up row while steps are left, else 5 kind rows", and say whether `more` counts the rows pushed out by the Set up row.

**13. NIT.** The phase 2 frame stops extending `base.html` (4.1, 6.5) but does not list what it keeps or drops from it. Section 6.5 says legacy sheets stay loaded until the end of 3f, so state that the frame links `product.css`, `workspace.css` and `agency.css` in phases 2 to 3f. Also state what happens to base's footer (Privacy, Terms), the theme switch buttons, the demo banner, the billing banner (agency pages are not behind the paywall, so drop it) and `product.js`. Suggested: footer Privacy and Terms links move under More, You. The theme switch stays only on workspace pages (R18 follows the saved theme). The demo banner is kept.

**14. NIT.** `client_app_draft` sits inside `safely`, which unlike `guarded` does not refuse ids above `MAX_ID`. A huge `job_id` raises `OverflowError` in SQLite, which is a 500. Add `id_arg` or the `MAX_ID` check to the new route (section 11 implies it).

**15. NIT.** `stop_waiting` checks the message against the client but not against the `<conv>` in the path. Also require `messages.conversation_id = conv` (else `NotFound`), so a stale link cannot stop a message in another conversation of the same client.

**16. NIT.** Task 4b has two paths with different effects. AI agents `op=off` goes through `agents.turn_off`, which cancels held messages. The automation page's existing `op=toggle` still calls `update_workflow(active=False)`, which leaves them queued. State the difference in section 10, or route `op=toggle` for an agent workflow through `turn_off`. That second option changes an existing op's effect, so it needs its own `Ruling:` line.

**17. NIT.** The Calendar page's "Book a time" card (8.7) calls `member_free_times` on GET. The shared `free_times` path calls `_refresh_busy`, which reads Google busy times over the network on a page view (at most every 5 minutes per person). The public `/b` page already does this. State that the member Calendar page uses the same booking exception, or have the GET use cached busy times only and refresh on the `agency_book` POST.

**18. NIT.** The token table's stated ratios are near the limit. `--ui-muted` `#4b5563` on `--ui-bg` `#f5f6fa` computes to 6.997:1, not "7.0:1 or better", and `--ui-brand` on `--ui-bg` computes to 6.20:1. A test that asserts the table's numbers would fail. Have the `ui.css` contrast test assert the requirement (4.5:1 for text, 3:1 for `--ui-edge`), not the table's figures.

**19. NIT.** Section 8.9 does not name the action of "Yes, send" (say: POST `op=send` to `agency_invoice`). The `notice=draft` GET argument on `agency_invoice` is missing from the "New ops on existing endpoints" list in section 5. Add both.

**20. NIT.** The no dashes test (R16, section 15) strips tags, so copy in attributes (`aria-label`, `placeholder`, `title`, `alt`, `<summary>` built by macros) and HTML entities (`&ndash;`, `&mdash;`, `&#8211;`) are not checked. Scan attribute values that hold words, and decode entities before checking.

**21. NIT.** `today_for` (moving to `today.py`) uses `datetime.now(UTC)`. The `today.py` tests need "a fixed clock". Give `today_for(client, now=None)` a `now` parameter, or have callers pass `crm._now()`.

## Checks requested by the step

1. **Every template mapped, nothing deleted, routes, endpoints and permissions kept.** Yes. All 45 agency templates and 5 app templates map by endpoint in section 5. Every agency, app and public endpoint registered in `src/gambit/web/*.py` appears there (only the `hook_*` webhooks are not, and they have no page). Section 8 places the forms inside the restyled pages. The new endpoints are additive and join the existing module `ENDPOINTS` tuples, which also feed the paywall exemption. One gap: agent drafts with no conversation have no page (finding 5).
2. **Click table covers all 8 tasks, desktop and phone, 3 or fewer from home.** All tasks, including 8a, 8b and 8c, have counts from Home and from Today, with phone equal to desktop and a stated reason. Task 1 from Today is 4, not 2, for a plain unanswered message (finding 1). Phase 1 cannot ship the Today shortcuts that 4a and 4b rely on (finding 4).
3. **Main choices shown and at most 5.** Counts are missing for about 30 screens (finding 2). The counting rule is not mechanical for nested controls, and a literal reading puts Customers and Money above 5 (finding 3).
4. **Q6 narrow permission.** Sound. `draft.decide` is its own action, client role only, in `AGENT_NEVER`, enforced at the service layer by `drafts.require_client_rule` on all four functions (`send_suggestion`, `dismiss`, `send_draft`, `skip_draft`). Staff and `AGENT_CHOICES` are unchanged and pinned by snapshot tests, and 13 test obligations are listed, including the one named `CLIENT_ALLOWED` change. Net effect: it narrows what a client login could already do at the service layer.
5. **Undo and confirm grounded in the queue.** Yes. I checked each claim in section 10 against `service._queue` (`send_after = now` for members, `next_allowed` for automatic and agent sends), `engine._send` (`automatic=True`, key `wf:{run}:{step}:{channel}`), `engine._drop_queued`, `ai_replies.send_suggestion` (member path) and `chat.reply`. The Stop it atomic update shares the `status = 'queued'` predicate with the claim. One plumbing gap remains (finding 6).
6. **CSP and no inline script, no JavaScript needed, accessibility, white label, no new dependencies, no dashes.** Honored in design. The only script is the existing nonce'd `_head.html` snippet plus `gambit.js`. The only style attribute is the brand custom property, already used today as `--cp-primary`. `<details>`, `<meter>` and form posts carry all behavior. Labels, `aria-current`, focus 3 px, 48 px targets and a skip link are stated. `brand.check_accent` enforces 4.5:1 on white. No new dependency. No dashes found in any quoted copy. Gaps: findings 13, 18 and 20.
7. **Q9: no tile, step or More item leads to a 403 or 404.** Agency side: designed, with `ui_nav` rules matching the routes I checked (account templates need `workflow.manage`, Sol answers need `messaging.setup`, AI agents GET is open but the link is shown to owners and admins only). Gaps: app tabs (finding 8), the form test oracle (finding 9) and phase 1 links (finding 4).

## Verified assumptions

- `ROLE_ACTIONS["client"]` is exactly `message.read`, `message.send`, `appointment.update`, `note.create`, `contact.create`, `contact.update`. Staff lack `workflow.manage`, `billing.manage`, `capture.setup`, `messaging.setup`, `brand.manage` and `approval.decide`, and have `appointment.update`, `message.send` and `activity.read` (`crm/access.py`).
- `login` renders `next=safe_redirect(args.next or after_signup, default=_home_after_login())`. `login_submit` reads `form.next` with the same default and calls `session.clear()` before the redirect (`app.py` 1140 to 1190). The spec's fix addresses the first pass finding.
- `MessagingService._reply_state` returns `(False, False)` when the conversation has no inbound stamp, and counts any appointment (no `source` filter) for the 30 day text window and the email "wrote first" check. `appointments.source` CHECK allows `booking` and `manual`.
- `send_confirmation` uses a system principal and `is_reply=True`, and queues with `automatic=False` (`send_after = now`). `can_send` blocks a non-reply text without opt in and allows email unless opted out or undeliverable.
- `book` calls `match_or_create_contact(source="online booking")`, `conversation_for`, `reached_out`, inserts `source='booking'`, then `_to_google`, `_confirm` and `BOOKED_HOOKS`.
- `agents.send_draft` sends through `engine._send(...)` with no `appt`, so the key is exactly `wf:{run_id}:{step}:{channel}`. It returns `None` today and raises "Write a message first." on empty text.
- `agents._may_send` refuses outside agents and requires `message.send`. `ai_replies._may_send` checks only `message.send`. `ai_replies.dismiss` runs in `crm._run(..., "message.send", apply=go)` with `p`.
- Sol modes are `off`, `suggest` and `answer`. Sol drafts are `status = 'suggested'` in `ai_reply_jobs.draft`. Sol member sends go by text or chat only.
- `engine._drop_queued` cancels a run's queued `kind='message'` rows by key prefix, marks the messages cancelled, and returns a list of step numbers.
- `agents.CARDS` has 6 cards. `win_back` uses the `list` trigger and `quote_follow_up` the `stage` trigger. `make_agent` starts an agent on when it approves each message.
- `agency_ai_agents` existing ops are `make`, `send` and `skip`. Any other op falls through to the job check (404 for job 0). The automation page `op=toggle` uses `update_workflow`.
- `calls.outcome` allows `missed` and `voicemail`. `phone_numbers.status` is `active` or `released`. `email_domains` has `client_id` and `status = 'verified'`. `capture_settings.chat_on` exists. `agency_brand.display_name` exists. `ai_reply_settings` exists.
- `CrmService.list_contacts(..., q=..., page=...)` returns `(rows, total)`. `report.build` returns `numbers` with no extra permission, plus cost for `messaging.setup` holders. `report.preset` exists. `today_for(client)` lives in `results_pages.py`.
- `money_pages.lines_from_form` reads `desc_i`, `qty_i` and `unit_i` for i from 1 to 20. `billing.send_invoice` refuses paid or void invoices and invoices without `to_email`.
- Every module has an `ENDPOINTS` tuple feeding `PRIVATE_ENDPOINTS`, `_RETURN_AFTER_LOGIN` and the paywall exemption (`billing_routes.py`).
- `client_app.py` wraps routes in `safely` (same origin, CSRF, 404 for `NotFound` and `Forbidden`, notice for `Invalid`). The app `_layout.html` draws Inbox and Jobs tabs always and uses `style="--cp-primary: ..."` on `<body>`.
- `base.html` holds the sidebar, the billing banner, the footer with Privacy and Terms, the theme switch and `product.js`. `_head.html` holds the nonce'd theme script, `gambit.css` and `gambit.js`.
- `agency.css` is loaded only by `agency/_layout.html` and `agency/start.html`. `capture.css` is loaded by `capture/_page.html` and `app/_layout.html`, and `phone_app.css` only by `app/_layout.html`, so the deletion order in 6.5 works.

## Unverified or wrong assumptions

- **Wrong:** task 1 is 2 presses from Today. That holds only when a Sol or agent draft exists. Plain unread messages are not in Needs you (finding 1).
- **Wrong:** every agent draft has a conversation to open. `agent_jobs` rows are made without `conversation_for` (finding 5).
- **Wrong:** a missed call with "no later outbound message" still needs a person. The automatic text back is an outbound message (finding 10).
- **Wrong:** an empty POST to each shown form answers neither 403 nor 404. `agency_ai_agents` and `agency_sol_suggestion` 404 on missing ids, and archive endpoints default to archiving (finding 9).
- **Wrong:** phase 1 can ship Today's Set up shortcut and Find box. Their endpoints arrive in phases 2 and 3c (finding 4).
- **Wrong (minor):** "`--ui-muted` 7.0:1 or better" on `--ui-bg`. It computes to 6.997:1. It still passes 4.5:1 (finding 18).
- **Unverified:** that `_landing_for` can read memberships from `app.py`. No seam exists today (finding 7).
- **Unverified:** that `agents.send_draft`'s returned `send_after` is enough to build the Stop it action. It is not: `message_id` and `conversation_id` are also needed (finding 6).
- **Unverified:** the cost of `today.find` with 200 visible clients (one `list_contacts` call per client). Section 17 mentions a 200 client test for Today, but not for Find.

# Phase 1 review (task 1.18): design system and client Home

Reviewer: independent; not the author. Diff: tree 9c0f656 (HEAD 0bba5f5) -> 5cff690, read in full, with call sites checked in the worktree. Read only: nothing in the worktree, index or branches was changed. No test was run; the suite result (6348 passed, 1 skipped) comes from the ledger.

### Strengths

- `crm/today.py` is pure and every read goes through `crm._read`, so another agency's client or a hidden client is a 404 (spec 7). `needs_you` cross-checks `p.clients` and `agency_id`, and approvals are read with their own SELECT, so a Home GET writes nothing (plan 1.10).
- The R27 New message kind, the order ruling (P4), the 5 row cap with the Set up row inside the cap (finding 12, enforced in `needs_you`), the missed call rule (only `user:` actors count; cancelled, failed and undelivered sends do not) and the late rule (R26, each client's local date) all match the rulings and have unit tests.
- `tile_count` fails loudly when a shown tile has no count, so a tile can never quietly read "All answered" (P13). Tile accessible names carry the count.
- `back` handling reuses the existing `safe_back`, which already has hostile value tests (`test_phase2_back_after_invalid_stays_on_this_site`). A post without `back` behaves exactly as before.
- The CSP and accessibility rules hold on Home: no inline script, no `on*` attributes, no `style` attributes, a native `<meter>`, every svg `aria-hidden`, one `h1`, and a 3 px focus outline. The contrast test computes WCAG ratios instead of trusting the spec table (finding 18).
- R17 holds: agency pages set no `--ui-brand` style, and a test pins this with a brand saved.
- The role by feature set test fetches every Home href for owner, admin and staff across all 6 feature sets. It also walks the agent draft row to its Send and Skip forms.

### Issues

#### Critical

None.

#### Important

1. **The Home loads unbounded history into Python on every request.**
   - Where: `src/gambit/crm/today.py:193-205` (`_newest_from_customer`, called at :256 and :268), :294-300 (missed calls) and :327-331 (late invoices).
   - What is wrong:
     - `_newest_from_customer` reads every inbound message, chat message and call (bodies included) of every unread or Sol conversation. It needs only the newest one per conversation.
     - It does this for all such conversations, although only the first `limit` rows are drawn. A neglected client with 300 unread threads reads every message in all 300 on every Home load.
     - The missed call query reads every missed call the client ever had, then applies the 48 hour filter in Python. This was deferred at 1.9-1.10; it belongs here.
     - `calls` has no index on `client_id` or `conversation_id` (only `calls_sid`). So the missed call query, the "answered" query and the calls branch of `_newest_from_customer` each scan the whole calls table, for every agency, on every Home GET.
     - Late invoices run one contact query per invoice (N+1).
   - Why it matters: this is the named concern. The cost grows with history rather than with what is shown, and Home is the page members land on.
   - How to fix (each with a failing test or a timing assert first):
     1. Slice the kind rows first and work out detail lines only for rows that are shown.
     2. Get the newest item per conversation in SQL, using the existing `messages_conversation (conversation_id, at)` index with `ORDER BY at DESC LIMIT 1` per conversation.
     3. Prefilter missed calls in SQL with `substr(at, 1, 19) >= <cutoff minus 1 day>` and keep the exact Python check.
     4. Join the late invoice contact in one query.
     5. Optionally add a `calls (client_id, at)` index as a store migration.

2. **A missed call row can repeat a Sol reply or agent draft row for the same conversation.**
   - Where: `src/gambit/crm/today.py:242`, :258 and :299.
   - What is wrong: only New message rows add to `shown_conversations`. Take a customer whose call was missed and who then texted, so Sol made a suggestion. Their conversation is unread but has a waiting draft, so it is left out of New message (R27). It then shows twice: as a Sol reply row (or an agent draft row) and again as a Missed call row.
   - Why it matters: the owner ledger rules "one row per conversation". The duplicate also takes one of the 5 places.
   - How to fix: add each Sol job's conversation id, and each agent draft's `conversation_id` when it is not null, to `shown_conversations` before the missed call block. Add a unit test: a missed call 1 hour ago plus a Sol suggestion gives one Sol reply row and no Missed call row.

#### Minor

1. `src/gambit/web/templates/agency/home.html:44`: "1 more need you" is not good English. Spec 8.2 shows only the plural ("10 more need you"). Fix: "1 more needs you" when `more == 1`.
2. `home.html:5` and `client.html:3`: the browser tab titles are now "Home · Solwise" and "About · Solwise". The old Overview title carried the client name, so with several clients open the tabs can no longer be told apart. Fix: "{{ client.name }} · Solwise" and "About {{ client.name }} · Solwise".
3. `today.py:271`, :285/:288, :343 and `home.html:42`: the row icons differ from the owner's phase 1 icon ruling. That ruling says `i-sun` for Sol, `i-spark` for agent drafts, `i-check` for approvals and `i-ok` for empty states. The code uses `chat`, `mail` and `ok` for the rows and `i-check` for the empty state. Fix: follow the ruling, or record a Ruling line.
4. `_ui.html:71`: the `<meter>` has no accessible name, and screen readers hear "4 of 7 done" twice (once from the meter's text, once from the `<p>`). This was deferred at 1.3-1.5. Fix: `aria-hidden="true"` on the meter (the words carry the meaning, spec 6.2), or an `aria-label` with the `<p>` dropped.
5. `today.py` and `agency_routes.py`: copy made in Python is never scanned for dashes or exact words in a rendered page. This covers the tile counts, row details and the "Next: ..." button. `test_ui_templates.py` scans template source only. Fix: one Home test that renders every row kind and asserts that `visible_text` (minus customer data) has no `-`, en dash or em dash.
6. Home row buttons all read "Answer" or "Check and send", with no customer name in their accessible name. Fix (optional): `aria-describedby` pointing at the row title.
7. `agency_routes.py:475`: with `needs=all` and more than 100 rows, the "N more need you" link points back to the same page. This is an edge case. Fix: hide the link when `needs=all`.
8. `tests/test_ui_click_paths.py`:
   - `test_task1_plain_message_sol_and_agents_off` does not check that the text is the first Needs you row, which plan 1.16 asks for. This was deferred at 1.16.
   - `test_task2a_calendar_from_home` checks names on the Calendar page but not the tile's "1 today", and it uses the wall clock.
9. Spec 15 (Q9) says every form shown should be posted with an empty body (not 403 or 404), and About's hrefs should be fetched per role. Home's only form (Restore on an archived client) and About's links are not checked this way. Plan 1.15 did not require it, so it can wait for phase 2's link test.

### Plan checks 1 to 4

1. **Every Home link targets an existing endpoint with the right permission: pass.**
   - The tile endpoints `agency_inbox`, `agency_appointments`, `agency_contacts` and `agency_billing` all exist.
   - So do the row endpoints `agency_conversation`, `agency_ai_agents`, `agency_invoice` and `agency_approvals`, the Set up endpoints `agency_messaging` (with `#m-mail`), `agency_booking`, `agency_chat`, `agency_sol_replies`, `agency_ai_agents` and `agency_brand`, and the links to `agency_report`, `agency_client?needs=all` and `agency_client_archive`. I grepped each `endpoint=` registration.
   - The gates match each route: Money and invoices need `billing.manage` (owner and admin), approvals need `approval.decide`, Set up steps need their setup action, and draft rows need `message.send`.
   - `test_home_per_role_and_feature_set` fetches every body href for 3 roles × 6 feature sets.
2. **Every Overview form is on About with the same action and op: pass.**
   - These keep the same action and fields, plus `back`: restore (`archived=0`), phase, checklist tick, checklist add, apply and create (both posting to `agency_templates`), archive, invite (`op=invite_app`) and delete (with `confirm_name`).
   - The details and invite forms had no `action` before (so they posted to `/agency/c/<id>`). They now name `agency_client` explicitly, which is the same endpoint.
   - `test_about_page_keeps_every_overview_form` asserts each one.
3. **Every route, endpoint name and permission still works: pass.**
   - `ENDPOINTS` only gained `agency_client_about`, which reaches `PRIVATE_ENDPOINTS` through `AGENCY_ENDPOINTS` (asserted in a test).
   - No route was removed or renamed, and `results_pages.ENDPOINTS` is unchanged.
   - `crm/access.py` (`ROLE_ACTIONS`) and `web/app.py` are not in the diff.
   - The `agency_client` POST keeps both ops. Only its default redirect gains `safe_back`, which gives the same target when there is no `back`.
4. **R20 ledger lines exist and only fetch addresses changed: pass.**
   - The three ledger lines are under Task 1.13, with P18. Each pre-existing test diff changes one line, the fetch address (`/agency/c/<id>` to `/agency/c/<id>/about`), and nothing else:
     - `test_agency_web.py::test_create_client_with_default_template_shows_checklist`
     - `test_messaging_web.py::test_client_delete_page_releases_numbers`
     - `test_phase2_crm_fixes.py::test_phase2_staff_cannot_edit_agents_or_templates_but_may_apply`
   - The `test_old_agency_frame_is_marked` ruling is fine: it is a phase 1 test, so R20 does not bind it.

Other checks:
- Open redirect: none (only `safe_back`).
- Permission leaks: none found.
- Scoping across agencies and clients: correct.
- CSP: clean.
- Accessibility: see Minor 4 and 6.
- Page copy: US English and USD hold, and the template copy has no dashes.
- Tests with no assertions: none (an AST scan of all 8 new test files found no test without an assert).

### Deferred minors triage

**1.1-1.2 (test helpers)**
- Submit searches frame forms while `link()` skips the frame: can wait (phase 2 frame).
- Typed names not in the form are posted silently: can wait (worth fixing in phase 2, when click paths grow).
- `formaction`, `formmethod` and `form=` are ignored: can wait (no such markup yet).
- `link()` does not skip `mailto`, `tel` or `#`: can wait.
- `copy_text` unescapes twice; `plain_text` spacing around inline tags: can wait.
- Test gaps (`input type=button/reset`, nested owners, a pager in a list): can wait.
- `VOID` lacks area, base, col, embed, param and track: can wait.

**1.3-1.5 (design system)**
- Button parameter is named `icon_name`, not `icon` (it would clash with the `icon` macro): can wait; keep it.
- The meter fallback and the `<p>` both say "4 of 7 done": fix now (Minor 4, one attribute).
- The row picture decides icon or initials by the "i-" prefix: can wait.
- Form row buttons do not stretch on phones: can wait (Home has no form row actions).
- Missing argument errors read cryptic: can wait.

**1.6-1.8 (ui_nav)**
- `expected()` mirrors the rule table: can wait (phase 2 adds `top_bar` and `more_groups`; use a literal table then).
- `pytest.raises(Exception)` should be `FrozenInstanceError`: can wait.
- The owner and all-on assertion sits inside a 24x parametrized test: can wait.
- Trivial `stamp()` wrapper: can wait.

**1.9-1.10 (needs_you)**
- A member's website chat reply does not clear a missed call: can wait (rare; the row ages out after 48 h).
- The 48 h filter runs in Python over all missed calls: fix now (part of Important 1).
- Answer tile and list can differ by one (R25): can wait (accepted).
- Sol rows are hidden from agents: can wait (agents never see Home).

**1.11-1.12 (month and setup_steps)**
- `TEXTING_WORDS` differs from `A2P_LABELS`: can wait (Home passes `rt=None`, so it is never shown; fix with the phase 2 Set up page).
- The booking detail is wrong when only the slug is missing: can wait (not shown on Home; phase 2).
- The P9 wording in `test_setup_steps_done_rules`: can wait.
- `month` calls the private `report._period`: can wait.
- `setup_steps` calls `agents.agents` just to test for any active agent: can wait.
- An "undelivered" text clears a missed call: already fixed (`today.py` excludes undelivered, and a test exists).

**1.13 (About)**
- Dead `if False` expression in the `where` helper: can wait (test only; tidy it in the fix pass).
- Home and About GET bodies were identical until 1.14: resolved by 1.14.
- No hostile `back` test on the new handlers: can wait (they call the same `safe_back`, already parametrized against hostile values).
- `ENDPOINTS` line is too long: can wait.

**1.14 (Home)**
- `dollars()` with negative amounts: can wait (owed and paid sums are not negative today).
- `context()` and `get_client` run twice per GET; `svc._now()` is private: can wait (fold into the Important 1 pass if convenient).
- `AGENCY_WIDE` holds `agency_approvals`, which is unused: can wait.
- `href` literal not built with `url_for`: can wait.
- A test imports the private `_links`: can wait.
- The Set up meter sits inside a div in `ui-row-text`: can wait.

**1.15 (Home tests)**
- `pytest.raises((ValueError, AssertionError))` should pin `ValueError`: can wait.
- The log check could pass vacuously if nothing logs: can wait (strengthen with an assert that something was logged).
- The "agents off" set expects the Agent draft row without a comment: can wait (behavior is right per P1; add the comment).

**1.16 (click paths)**
- The plain message test does not assert the text is the first row: fix now (plan 1.16 asks for it; one line).
- The "Paid" check is weak: can wait (`billing.html` shows "Paid" only as an invoice status, so the check still means something).
- Long joined line at :75: can wait.
- `_hrefs` is defined after use, `import re` sits in a body, `monkeypatch` is unused: can wait.
- The agent test does not assert where Check and send lands: can wait (the per-role test asserts it lands on `agency_ai_agents`).

### Declined to judge

- P4 (late invoices before approvals, against spec 7): this is an owner ruling, which outranks the spec.
- P5 (the month band uses UTC midnights at the month turn): accepted by ruling, and it matches Results today.
- P20 (Remind without `confirm=send` until phase 3d): owner ruling.
- The Answer tile counting unread conversations of archived contacts: a controller ruling with a stated cost; it is consistent with the inbox.
- Agency-wide approvals (`client_id IS NULL`) on every client Home: spec 7 says "for these clients or agency wide".
- Visual quality and phone layout: the screenshots (1.17) were not part of this diff.

### Verdict: Needs fixes

No critical or security issues: links, forms, routes, permissions and R20 all check out. Two important issues should be fixed before the owner ships phase 1: the Home reads all history into Python on every load, and a missed call row can repeat a Sol or agent draft row against the "one row per conversation" ruling. Both are small, local changes to `today.py`, each with a unit test.

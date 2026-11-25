# UI revamp: summary for the owner's approval (2026-11-24)

Spec: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md`. Plan: `docs/superpowers/plans/2026-11-24-ui-revamp.md`.
Ledger: `.agents/tasks/solwise-ui-revamp/progress.md`. Nothing is built, committed, pushed or deployed.

## 1. The spec on one screen

What changes for the person using it:
- Each client gets a Home at its usual address. It has 4 big tiles with a count each: Answer, Calendar, Customers,
  Money. Below them, "Needs you" lists at most 5 things to do, one big button each: new messages first, then Sol's
  replies, agent drafts, missed calls, approvals and late invoices. A "This month" band shows Leads, Booked, Paid and
  Reviews asked. A Set up meter ("4 of 7 done") has one Next button.
- An agency with several clients lands on Today: Needs you across every client, a Find a customer box, and the client
  list, each row with two small shortcuts (Set up, Money). A one client agency lands on that client's Home.
- The 21 link client menu becomes a top bar of 4 choices: client picker, Home, Set up ("3 left"), More. On a phone it
  sits at the bottom, under the thumb.
- One Set up page lists 7 steps (phone, email, booking, chat, Sol, agents, brand), each Done or Left, each one button.
- More holds every other page in 5 plain groups. The workspace pages sit on a second More page.
- Daily pages get simpler: one draft at a time in a conversation and one reply box; a Book a time card on the
  Calendar; Send now on a new invoice; Start on an agent job card.
- The phone app gets 3 tabs (Home, Messages, Jobs) and an "Okay to send?" list on Home.

Design system: one stylesheet (`ui.css`) with color, space and size tokens (light, and dark for agency pages), one set
of building blocks (tile, list row, big button, empty state, setup step, meter, number), icons from the inline SVG set
the app already has. The old stylesheets retire one phase at a time.

New client permission: `draft.decide`. A business owner's app login may Send or Skip only "approve each" drafts (Sol's
and agents') of its own business. The service layer checks it; snapshot tests prove nothing else widens.

Confirm and undo: a plain words question before delete, archive, sending to a list and sending an invoice. Undo after
archive. "Stop it" on any message still waiting 60 seconds or more. "Stop sending" for Email a list. "Turn back on"
after an agent is turned off. No Undo on a normal reply: it leaves within 5 seconds.

What stays the same: every route, endpoint name and permission (plus the one narrow permission), the database, the
security rules (CSP, no inline script, no service worker), pages that work without JavaScript, the agency's brand on
the phone app and public pages, the analyst product, and no new dependency.

The bar: at most 5 main choices per screen by the exact rule R22, and every task 3 presses or fewer from Home and
from Today.

## 2. Presses before and after

Before: from `/workspace`, where sign in lands today (brainstorm.md). After: from the client Home and from Today. Phone
equals desktop after, because the same 4 choices stay on screen and nothing hides behind a menu button.

| # | Task | Before, desktop | Before, phone | After from Home, desktop | After from Home, phone | After from Today, desktop | After from Today, phone | Test lands in (Home / Today) |
|---|---|---|---|---|---|---|---|---|
| 1 | See who needs an answer and answer (a plain message with Sol and agents off, or a draft) | 5 per client | 6 per client | 2 | 2 | 2 | 2 | phase 1 / phase 2 |
| 2a | Today's and tomorrow's appointments | 1 to 3 | 2 to 4 | 1 | 1 | 2 | 2 | phase 1 / phase 2 |
| 2b | Book one for a customer | 6 | 7 | 2 | 2 | 3 | 3 | 3b / 3b |
| 3a | Add a customer | 4 | 5 | 2 | 2 | 3 | 3 | phase 1 / phase 2 |
| 3b | Find a customer | 5 | 6 | 3 | 3 | 2 | 2 | phase 1 / phase 2 |
| 4a | Make an AI agent from a job card | 5 | 6 | 3 | 3 | 3 | 3 | 3e / 3e |
| 4b | Turn it on or off | 5 | 6 | 3 | 3 | 3 | 3 | 3e / 3e |
| 5a | Send an invoice | 6 | 7 | 3 | 3 | 3 | 3 | 3d / 3d |
| 5b | See who paid | 3 per client | 4 | 1 | 1 | 1 | 1 | phase 1 / phase 2 |
| 6a | Set up a new client | 3 | 4 | 3 | 3 | 2 | 2 | phase 2 / phase 2 |
| 6b | See what is left | about 11 | about 12 | 0 to 1 | 0 to 1 | 0 to 1 | 0 to 1 | phase 1 / phase 2 |
| 7 | This month's results | 3, plus 1 for paid | 4, plus 1 | 0 | 0 | 1 | 1 | phase 1 / phase 2 |
| 8a | App: see new messages | 0 | 0 | 0 | 0 | n/a | n/a | phase 4 |
| 8b | App: approve Sol's and agents' drafts | not possible | not possible | 1 | 1 | n/a | n/a | phase 4 |
| 8c | App: see today's jobs | 0 to 1 | 0 to 1 | 0 | 0 | n/a | n/a | phase 4 |

Task 1 paths: a plain message is "Answer" on its New message row, then Send. With a draft it is "Check and send",
then Send. The same from Today, where the rows cover every client.

## 3. Phase 1 plan: the design system and the client Home

What ships: `ui.css`; the building blocks in `_ui.html` (tile, row, button, empty, step, meter, number); two new icons
(money, phone), reusing the existing ones for the rest; `crm/today.py` and `web/ui_nav.py`; the client Home at its
usual address with the 4 tiles, Needs you (new messages first), This month and the Set up row. Every Home link opens a
page that exists today. Today, its shortcuts and the Find box wait for phase 2.

Where today's Overview goes: the same page, look unchanged, at a new address `/agency/c/<id>/about`. The old client
menu stays in phase 1; its "Overview" item becomes "Home" and a new "About" item opens that page. All its forms
(details, sales steps, templates, archive, delete, phone app invite) work as today. The old 21 links stay on screen
above Home until phase 2 replaces them.

Tasks in order, each with its failing test first:
1. 1.0 Write the phase 1 rulings (the 7 settlements below) in the ledger.
2. 1.1 The R22 counter, `tests/test_ui_helpers.py`: `test_r22_1_counts_only_main_and_skips_the_frame`,
   `test_r22_2_fields_never_count_and_forms_count_their_buttons`,
   `test_r22_3_tiles_lists_and_sets_are_one_action_and_own_their_insides`,
   `test_r22_4_closed_details_count_one_and_open_details_are_plain`,
   `test_r22_5_cards_count_their_actions_or_fall_back_to_their_disclosure`,
   `test_r22_6_outside_cards_each_action_and_disclosure_counts_one`, `test_r22_7_text_links_are_listed_apart`,
   `test_r22_worked_examples`.
3. 1.2 Page and press helpers: `test_hrefs_and_visible_text_skip_the_frame`, `test_forms_send_what_a_browser_sends`,
   `test_copy_text_reads_attribute_words_and_decodes_entities`, `test_click_path_counts_presses_not_redirects`.
4. 1.3 `ui.css`, `tests/test_ui_css.py`: `test_ui_css_token_pairs_meet_contrast_light_and_dark`,
   `test_ui_css_selectors_are_ui_prefixed_or_root`, `test_ui_css_focus_and_touch_rules`,
   `test_ui_css_brand_hook_and_budget`, `test_ui_css_is_served`.
5. 1.4 Icons and building blocks, `tests/test_ui_components.py` and `tests/test_ui_templates.py`:
   `test_home_icons_exist_in_the_inline_sets`, `test_tile_is_one_link_named_with_its_count`,
   `test_row_has_one_big_button`, `test_button_shows_its_word_beside_the_icon`, `test_empty_state_is_one_short_sentence`,
   `test_step_draws_its_button_done_or_left`, `test_meter_is_a_native_meter_with_words`,
   `test_migrated_templates_have_no_dashes_in_copy`, `test_migrated_templates_have_no_inline_script_handlers_or_style`,
   `test_every_icon_a_migrated_template_uses_exists`.
6. 1.5 Load `ui.css` on agency pages and mark the old frame, `tests/test_ui_home.py`: `test_agency_pages_load_ui_css_last`,
   `test_old_agency_frame_is_marked`, `test_workspace_pages_do_not_load_ui_css`.
7. 1.6 Features and tiles shown, `tests/test_ui_nav.py`: `test_tiles_shown_per_role_and_feature`,
   `test_every_tile_shown_is_allowed_for_that_role`, `test_features_from_config`.
8. 1.7 Local date with a given clock, `tests/test_crm_today.py`: `test_today_for_uses_the_given_clock_and_the_clients_zone`.
9. 1.8 Tile counts: `test_tiles_count_what_each_tile_says`, `test_tiles_hide_what_the_member_cannot_use`,
   `test_tiles_of_a_hidden_client_are_not_found`.
10. 1.9 Needs you, conversation kinds: `test_needs_you_new_message_kind` (named in the spec),
    `test_needs_you_new_message_detail_lines`, `test_needs_you_draft_rows_open_the_draft`,
    `test_needs_you_follows_permissions_and_visibility`.
11. 1.10 Needs you, other kinds: `test_needs_you_missed_call_rule`, `test_needs_you_late_invoices_and_approvals`,
    `test_needs_you_order_limit_and_more`.
12. 1.11 This month: `test_month_numbers`, `test_month_paid_needs_billing_and_money`,
    `test_month_uses_the_clients_local_month`.
13. 1.12 Set up steps: `test_setup_steps_done_rules`, `test_setup_steps_shown_rules`,
    `test_setup_steps_phone_detail_needs_rt_and_setup_permission`.
14. 1.13 About page and the old menu: `test_about_page_keeps_every_overview_form`, `test_about_forms_come_back_to_about`,
    `test_about_is_private_and_scoped`, `test_old_menu_says_home_and_about`; three existing tests read the same words
    from About instead (R20, each with a ledger line): `test_create_client_with_default_template_shows_checklist`,
    `test_client_delete_page_releases_numbers`, `test_phase2_staff_cannot_edit_agents_or_templates_but_may_apply`.
15. 1.14 The Home: `test_home_shows_tiles_needs_you_this_month_and_set_up`,
    `test_home_new_message_row_comes_first_and_opens_the_conversation`, `test_home_needs_all_shows_every_row`,
    `test_home_set_up_next_opens_the_first_left_steps_page`, `test_home_archived_client`, `test_home_posts_unchanged`.
16. 1.15 Roles, links, choices, access, security, brand: `test_home_per_role_and_feature_set` (owner, admin, staff
    across 6 feature sets; every Home link answers 200 or 302), `test_home_sends_a_client_login_to_the_app`,
    `test_home_is_private_scoped_and_calls_nothing_outside`,
    `test_home_has_at_most_5_main_choices_and_2_text_links`, `test_home_reads_well_without_sight_or_a_mouse`,
    `test_home_keeps_the_csp_and_runs_no_inline_script`, `test_home_keeps_the_solwise_look_with_an_agency_brand`.
17. 1.16 Presses from Home, `tests/test_ui_click_paths.py`: `test_task1_plain_message_sol_and_agents_off[home]` (named
    in the spec), `test_task1_draft_from_home`, `test_task2a_calendar_from_home`, `test_task3a_add_customer_from_home`,
    `test_task3b_find_customer_from_home`, `test_task5b_who_paid_from_home`, `test_task6b_what_is_left_from_home`,
    `test_task7_this_month_from_home`.
18. 1.17 Screenshots for you (outside the suite). 1.18 End of phase (below).

Files: new `static/ui.css`, `templates/_ui.html`, `templates/agency/home.html`, `crm/today.py`, `web/ui_nav.py`,
`tests/ui_helpers.py`, `tests/ui_support.py` and 8 new test files; small changes to `_icons_app.html`, `base.html` (one
empty block), `agency/_layout.html`, `agency/client.html`, `agency/conversation.html` (two ids), `agency_routes.py`,
`results_pages.py`, and one address in each of 3 existing tests.

Second pass findings phase 1 owns, with the proposed settlement (written as ledger rulings in task 1.0):
- 4: no Today change in phase 1; every Home link opens a page that exists now; a test fetches them all.
- 5: an agent draft with no conversation opens the AI agents page, which already has Send and Skip; the Answer tile
  counts drafts by person.
- 10: a missed call stays in Needs you until a person calls or texts back; the automatic text back does not count.
- 12: at most 5 rows in all, so 4 plus the Set up row while steps are left; "N more" counts what was pushed out.
- 18: the contrast test checks the 4.5:1 and 3:1 rules with the real formula, not the spec's printed figures.
- 20: the no dashes test also reads button and label words in attributes and decodes `&mdash;` and the like.
- 21: the local date takes the clock as an input, so tests use the fake clock.
The other findings are listed by number under phases 2 to 5 in the plan (2, 7, 9, 11, 13 in phase 2; 6, 15 in 3a; 17
in 3b; 19 in 3d; 16 in 3e; 8, 14 in phase 4).

Review and gates: a separate reviewer (not the author) checks the phase against the plan and the spec; one fix pass;
full suite green. Before any deploy: a server backup, then the part 8 checks of `docs/deploy-lightsail.md` (app up and
healthy, logs clean, `/healthz` 200, backup listed, `/agency`, a client Home and `/app` open). Stop for the owner's OK
before any commit, push or deploy.

For your decision:
1. Approve the phase 1 plan, or tell me what to change.
2. Your brief listed the home page and the sign in page under phase 5; the spec keeps their look as is (section 18),
   so the plan only tests them. Say if you want them restyled too.
3. Phase 1 shows the old 21 link menu above the new Home until phase 2 lands. That is the price of shipping phase 1
   alone; the alternative is to ship phases 1 and 2 together.

## 4. Self check (points 1 and 2 only)

Point 1, New message:
- First in every list of kinds: ruling 1 in section 2, sections 4.2 and 4.3, R27, the `needs_you` order in section 7,
  the Home rows in 8.2. Pass.
- Defined as unread (`conversations.unread > 0`, the inbox's own mark, with the code that raises and clears it) with
  no waiting Sol suggestion or agent draft; a conversation with a draft keeps its draft row; a missed call is not
  listed twice. Pass.
- Recorded as ruling R27 in the spec and as `Ruling:` lines in the ledger. Pass.
- Section 12, task 1 with Sol and agents off: 2 presses from Home and 2 from Today, desktop and phone. Pass.
- Section 15 names `tests/test_crm_today.py::test_needs_you_new_message_kind` and
  `tests/test_ui_click_paths.py::test_task1_plain_message_sol_and_agents_off` (home and today). The plan has the unit
  test in task 1.9, the Home path in task 1.16 and the Today path in phase 2. Pass.

Point 2, R22:
- R22 is the exact rule in 7 clauses: scope and frame, pressable things, owners, disclosures, cards, outside cards,
  text links. Pass.
- It covers nesting in cards and disclosures, pagers, filter links, forms and buttons outside cards, and text links,
  so every pressable thing in `<main>` is counted once. Pass.
- It keeps your basics: the top bar is not counted, a list counts 1, a form with its submit counts 1. Pass.
- It has 3 worked examples (Home, About, outside cards). Pass.
- Each clause has one named unit test in task 1.1 (`test_r22_1` to `test_r22_7`), plus one for the examples;
  `main_choices` uses only the standard library. Pass.
- No screen was recounted: section 13 has no change. Pass.

Spec changes against `spec-second-pass.md` (`git diff --no-index`, 12 hunks, nothing else changed):
1. Status note: R1 and R22 confirmed, plan started, one line saying the other findings are settled per phase (point 4).
2. Section 2, ruling 1: new messages first in the Needs you list (point 1).
3. Section 3: "Confirmed by the owner" heading, your words on R1, R22 rewritten as the exact rule with your words
   (points 2 and 4).
4. Section 3: new ruling R27, New message (point 1).
5. Section 4.2: New message rows first on Today (point 1).
6. Section 4.3: New message rows first on Home (point 1).
7. Section 7: New message first in the `needs_you` kinds (point 1).
8. Section 8.2: the New message row's words and button (point 1).
9. Section 12: task 1 split into a plain message row and a draft row (point 1).
10. Section 15: the named New message unit test (point 1).
11. Section 15: the named task 1 click path test (point 1) and `text_links` in the helper list (point 2).
12. Section 17: the two risks about R1 and R22 now say confirmed (point 4).

`git status --short` shows nothing changed under `src/` or `tests/`.

## Checklist

- [x] Spec: New message added first everywhere (R27), with its two tests named
- [x] Spec: R22 is the exact counting rule; section 13 not recounted
- [x] Spec: R1 and R22 marked confirmed with your words
- [x] Ledger: rulings for the fixes, the phase 1 scope and the owner of each remaining finding
- [x] Plan: phase 1 in full, phases 2 to 5 as outlines
- [x] Self check on points 1 and 2 passed; nothing under `src/` or `tests/` changed
- [ ] Your approval of the phase 1 plan (nothing is built before it)

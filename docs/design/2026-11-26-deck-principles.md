# Design principles pass (2026-11-26)

Standard: course decks Topic 8.1 What is Design, 8.2 Design Patterns, 8.3 Design Principles. Rubric (12 criteria, 0 to 2 each, 24 points) in the shared notes folder `deck-rubric.md`. Pages rendered in pytest with the test fakes (scratchpad capture test), shot with headless Chrome at 1280 px and 390 px. Screenshots: notes folder `screens/before` and `screens/after`.

## Audit (before, score of 24)

| Page | Score | Worst problems against the decks |
|---|---|---|
| Today `/agency` | 17 | Hierarchy: Find had a full width primary button, the loudest thing on the page, louder than Answer. Proximity: a client's Money link fell to its own line. Consistency: plain links green, shortcuts blue. |
| Client Home | 19 | Consistency: See all results green. Otherwise clear tiles, one next step. |
| Leads `/work/outreach` | 14 | Input: fields in Adjust what the AI picked were a third as wide as the others. Hierarchy: full width Go. Output: Go says nothing about what it does. |
| Leads run (lead cards) | 12 | Affordance: Call opener, Text, Edit, Write it again, Won looked like headings with nothing under them (no disclosure marker). Feedback: Save 0 accepted looked live although disabled. |
| Agents | 18 | Consistency: agent name link green. |
| Phone app `/app` | 16 | Hierarchy: card headings page size with extra top space; an empty Okay to send? card takes the top. |
| Money | 19 | Orientation: no menu item marked (Money lives under More). |
| Results report | 13 | Hierarchy: the date form sat above the numbers; output belongs first. Output quality: "1 jobs booked online". Feedback: the disabled Email button looked live. |

## Rulings

- Ruling: fix what the screenshots show is broken across many pages first (affordance, consistency, hierarchy, feedback); leave page structure, routes, form fields, ops and permissions as they are.
- Ruling: every lead card disclosure (`.ui-lead-msg`, `.ui-lead-more`, new `.ui-lead-fold`) gets the same turning chevron as `.ui-more`. Bare `details` on the run page gain the class `ui-lead-fold` (ui.css may not name bare elements).
- Ruling: one link colour in the agency frame. `.ui-agency` sets `--accent` to `--ui-brand`, so gambit.css's `a` rule draws plain links blue; classed links keep their own colour.
- Ruling: a disabled `.ui-button` shows half strength and a not allowed cursor.
- Ruling: on screens 640 px and wider a button in `.ui-fields` fits its words; on phones it stays full width for the thumb. Fields inside a `.ui-more` fold in a form fill the form.
- Ruling: Today's Find button is soft, not primary; the page's primary is Add a client and the row actions.
- Ruling: Leads start button reads Find leads, not Go.
- Ruling: the report shows its numbers first; the From and Until form folds under Pick other dates after them (same GET fields `start` and `end`). The wins line uses the singular for 1.
- Ruling: phone app card headings are 20 px with no top margin.
- Ruling: not done here (follow ups): Money has no marked menu item; the workspace frame Leads page (non agency users) puts its heading flush left; the empty Okay to send? card on the phone app could sit lower or hide when empty (a test pins its words); the report could mute zero tiles.

## One sidebar everywhere (owner, 2026-11-26)

The owner asked for easier moving around from the main page and chose one sidebar everywhere over shortcuts on Today or a wider top bar.

- Ruling: `ui_nav.sidebar` is the one list of places (Today, Leads, Clients, Agents, Money; Your numbers: Your results, Reports, Explore; Plan and act: Assistant, Plans, Tasks, Calendar; Everything else, Help, Account), filtered by permission and feature as the top bar is. Inside a client its Home, Set up and More for this client come first.
- Ruling: the agency frame shows it on the left from 960 px and hides the top bar's tabs there; below 960 px nothing changes (bottom tabs on phones). The workspace frame's sidebar shows the same list for an agency member; people with no agency keep the old sidebar.
- Ruling (R20 ledger): `tests/test_ui_frame.py` `test_old_menu_is_gone` gains the sidebar's words in its allowed set (the old deep items must still be absent) and `test_topbar_order_is_the_same_on_every_width` expects the navs Main then Places. No other test changed.

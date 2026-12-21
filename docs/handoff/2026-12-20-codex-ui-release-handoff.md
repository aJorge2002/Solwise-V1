# Signed in UI release handoff

20 December 2026 UTC. Worktree `.worktrees/ui-release` on `codex/ui-release` from `origin/main` at `a3112d4`. Local main was 41 commits behind. All edits are uncommitted here. The original checkout, status note and untracked owner files are unchanged.

## Done

* [x] The desktop sidebar shows Home, Leads, Inbox, Calendar, Customers, Agents and remaining Set up steps according to access. The agency Customers link opens the existing list of visible clients with direct customer shortcuts. There is no combined customer list. Within a client, Inbox and Calendar use that client's pages when enabled. Members without an agency keep workspace destinations and the existing agency signup entry when available. The branded phone app retains its own permissions and tabs.
* [x] More uses native details with keyboard and pointer support, focus return, current links, a 180 ms animation and instant reduced motion. Phones retain the compact tab bar, with remaining daily links first in More. Both old directory routes work. Business profile and Resume are under You. Tasks remains a direct shortcut to the Plans tab.
* [x] Reviewed all 45 signed in checklist views and six additional views using fictional records. Fixed the phone header overlap, calendar overflow, titles, competing action styles, empty states, internal permission labels and activity names. Kept peer actions such as appointment slots equally weighted to avoid suggesting an arbitrary choice. No changes to sending, pricing, billing logic, access policy or storage.
* [x] [Screenshot index and checklist](../validation/ui-release-2026-12-20/README.md) includes 84 images. Light uses a browser override. The product still defaults to locked dark. The only time adjustment was in a test fixture, using 24 hours for tomorrow because 26 hours can skip tomorrow late at night.
* [x] Breadcrumbs and mobile back link on every nested signed in page (details below).

## Breadcrumbs and mobile back link

* **How it works.** `ui_nav.TRAIL_PARENT` maps each page's endpoint to its parent endpoint (`ui_nav.trail` walks it up to Home, with cycle protection). `ui_trail.build` links a parent only when the member's own resolved sidebar or More menu links that endpoint, so role, plan lock and feature checks are the menu's; a locked or hidden parent is skipped, never guessed. Labels come from the menu, not from hardcoded strings. Every sidebar item now carries its `endpoint`; a plan locked item carries none. `build` never raises: a failure logs and the page renders without a trail. Pages can keep context on the way back (`trail_hrefs`, used by the calendar event for its week and date, and by Explore pages for the chosen report and sales file) or add their own record's parent (`trail_extra`).
* **Where.** One component, `templates/_breadcrumbs.html`, included by `agency/_layout.html` (inside `.ui-main`, directly above the h1), `base.html` (top of main) and `app/_layout.html` (the phone app bar). Styles in `static/trail.css`. Codex's extra desktop padding rule, which put the trail 32px right of the heading, is gone; the trail now takes the same column rules as each page's heading.
* **No trail** on root pages: `/agency`, `/workspace`, phone app home, Messages and Jobs tabs.
* **Phones (under 640px).** Only a left chevron and the nearest parent, labelled "Back to X", at least 44 by 44px, with the existing 3px focus outline. In the phone app the back link sits in the brand bar beside the title and replaces the old unlabelled arrow, so there is one back control.
* **Duplicates removed.** Old page back links that went to the same place were removed: the calendar event and connections, plans, plan compare, build kits, saved idea, agent and template edit, unmatched email, agent outreach, the report check pages, batch, Help, Privacy, Terms, Your data, What you can upload, call list, proposal and résumé notes, and the old run page. The old page level crumbs (`_crumbs.html` on Explore, Pricing and Customer retention, and the four financial report templates) no longer show when signed in; signed out pages keep them. The "Back to your report" button on Explore pages stays because it carries the report the page was opened from.
* **Tests.** New `tests/test_ui_trail.py` (pure trail rules, roots, skipped locked parents, missing endpoints, cycles, a trail failure still renders the page, parents per page). Expectations that asserted the removed back links now assert exactly one breadcrumb and the same destination (`test_guided_pages`, `test_check_page_ux`, `test_report_navigation`, `test_ui_frame` and others), so coverage is equal or stronger.

## Verification

* Before breadcrumbs: `$env:PYTHONUTF8='1'` then `python scripts/run_tests.py --record`. Six shards, 8,635 passed, 21 skipped, zero failures. `node --test tests/js/*.cjs` passed all 16.
* After breadcrumbs (final, 20 December 2026): `python scripts/run_tests.py --record`, six shards, 8,668 passed, 20 skipped, zero failures; `node --test tests/js/*.cjs` 16 of 16; `git diff --check` clean; no em or en dashes in added source lines.
* Live browser validation: [breadcrumbs/MATRIX.md](../validation/ui-release-2026-12-20/breadcrumbs/MATRIX.md). 79 of 79 routes pass across an agency owner, a limited staff member, a workspace only member and the phone app login. Each route at 1440, 1280, 768, 375 and 320 in dark and light: one trail, aria-current on the current page and not a link, the expected parent, words, contrast at least 6.2:1, alignment with the h1 within 2px (measured 0px everywhere), no duplicate back control, no trail overflow; at phone widths one 44px labelled back link with bottom navigation and client picker intact. Tab reaches the trail with a visible 3px outline; every parent returns 200; the back link was clicked at 375 and with JavaScript disabled and landed on the parent each time. Isolated loopback server inside pytest with fictional data, outbound sockets refused, Chrome with a fresh temporary profile and all non loopback requests aborted. No message left the test environment and no paid API was called.
* Page overflow at 375 or 320 remains on two pages (Tasks tab and Proposal preview); the same overflow exists on production main, so it is page content, not the trail.
* Screenshots: the owner chose to review visually, so no new final captures were taken for this pass. Codex's static captures in `breadcrumbs/before` and `breadcrumbs/after` are kept as a baseline (the `after` set shows the old 32px misalignment). Captures from an intermediate live run, taken before the last fixes, were removed so they cannot be mistaken for the final look.

## Left for review

* [ ] Owner review of the branch in the browser. No commit, push, merge or deployment.
* [ ] Decide on naming: some parent labels come from the menu and differ from the page's own heading (More › Templates page vs "Client templates" as a parent, "Agents" vs "Agents for other apps", the client billing page titled Money vs the "Client invoices" parent). Aligning them means renaming a menu item or a heading.
* [ ] Decide on Home for agency members on Account and Help: those pages draw the workspace sidebar for every member (as on main), so their Home goes to `/workspace`, while other pages send agency members to `/agency`.
* [ ] Before a partner demo, choose a fictional demo account and confirm its available integrations. The screenshots use simulated providers and sample notices.

## Resume prompt

Open the Solwise V4 worktree .worktrees/ui-release on codex/ui-release. Read the repo rules and this handoff. Review the uncommitted changes and MATRIX.md with fictional data only. Keep tests sequential and do not commit, push, merge or deploy.

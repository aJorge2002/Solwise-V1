# Continue the overnight run (2026-11-28)

Paste everything below the line into a new Claude Code session opened in `C:\Users\ajorg\Solwise V4`, once the weekly
limit has reset (it resets 2026-12-01 about 04:00 Pacific) or there is room under 90%.

---

Run `git switch main` and `git pull --ff-only origin main` in `C:\Users\ajorg\Solwise V4` (stop and say why if it refuses).
Read `CLAUDE.md`, `docs/brain/00 Overview.md`, `docs/brain/01 Architecture Rules.md`, the top of
`docs/brain/03 Status.md` and `docs/handoff/2026-11-28-morning-report.md`. Never run `python run.py` or app code outside
pytest.

Then read and follow `docs/handoff/2026-11-27-overnight-everything.md` (the gate, the rules, the stages), starting here:

**Stage 1 (agency tiers), Task 6 step 2 onward.** Worktree `C:\Users\ajorg\Solwise V4\.worktrees\ui-design-principles`,
branch `feat/agency-tiers-build`. Tasks 1 to 5 are committed (`f829474`, `e2101dd`, `3d7457b`, `ec1752d`, `21dc785`);
the morning report says whether the first full suite was green and whether the branch is pushed. Left for Stage 1:
1. One fresh review on the most capable model, told to hunt lockouts and free access (plan
   `docs/superpowers/plans/2026-11-27-agency-tiers.md`, "Review Focus"; also check the rulings listed in the morning
   report). Fix Critical and Important, each with a failing test first.
2. Full suite again with the shard runner (one known evening failure: `test_ui_calendar.py::
   test_calendar_groups_today_tomorrow_later` fails on main too after the last bookable hour).
3. Push to `origin` and `backup`, open the PR to `main`. **Do not merge or deploy** (billing goes live only with the
   owner awake).

**Then Stage 2 (first run that wins)** and onward, each through the gate. Stage 2 builds on main, not on the tiers branch.

Usage: check `mcp__ccd_session_mgmt__get_usage` at the start of each stage; at 90% of the 5 hour or 95% of the weekly
limit, commit the task in hand on its branch, update this file with the exact stage and task, and stop.

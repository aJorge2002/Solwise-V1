# Continue: calmer lead cards (branch ui/lead-cards-calm)

Paste this into a new Claude Code session opened in `C:\Users\ajorg\Solwise V4`.

---

Read `CLAUDE.md`, `docs/brain/00 Overview.md`, `01 Architecture Rules.md` and the top of `docs/brain/03 Status.md` first.
Never run `python run.py` or app code outside pytest (it writes to the real data folder).

**State:** the owner said the lead cards on Leads ("it's just a lot") look overwhelming. A calmer card is built and
committed, not tested by the full suite, not pushed, not deployed, on branch `ui/lead-cards-calm` in the worktree
`C:\Users\ajorg\Solwise V4\.worktrees\ui-design-principles` (base: main `1e1d307`). Work there (`cd` into it); do not
switch branches in the main checkout.

What the branch changes (`src/gambit/web/templates/work_outreach_run_pro.html`, end of `src/gambit/web/static/ui.css`,
`tests/test_lead_cards_ui.py`):
- At rest a card shows: the name with Fit and status pills; one quiet meta line (rating, distance, what they do, short
  website link); "Why they need you" as a soft callout; "Call (number)" buttons and the email; the messages box with
  Email collapsed (its subject shown in the summary), Call opener, Follow ups, Text; then one footer row: Accept,
  Reject, Edit, Write it again, Won, make them a client, Details and sources.
- New "Details and sources" fold lists what they do, owner, since, hours, rating, phones, email and addresses, each with
  its source link (sources were moved out of the busy lines, none dropped).
- Same forms, fields, routes and permissions.

**To finish:**
1. Small fix: in `ui.css`, the rule `.ui-lead-meta > * + *::before { content: "\00B7"; ... }` needs
   `display: inline-block;` so the website link's underline does not reach the dot.
2. Run the targeted tests: `python -m pytest tests/test_lead_cards_ui.py tests/test_outreach_pro_web.py tests/test_outreach_web.py tests/test_ui_css.py -q -p no:cacheprovider`.
3. Full suite with the shard runner from the worktree:
   `python "C:\Users\ajorg\Solwise V4\.agents\tasks\solwise-ui-revamp\run_shards.py" <scratchpad dir> 6`
   (last green run on this branch, before the fold classes and the dot fix: 6996 passed, 0 failed).
4. Optional look: screenshots of the run page with the test fakes. The capture test and the headless Chrome shoot
   script are in the shared notes folder
   `C:\Users\ajorg\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_4f197114-2bff-4ff1-a811-01bf7605bfd1`
   (`test_capture_keypages.py`, `shoot.sh`; set `CAPTURE_OUT` and run under pytest only).
5. Ask the owner before pushing. On their OK: push to `origin` and `backup`, open a PR to `main`, merge (merge commit),
   back up the server and deploy the merge commit, health check, then a status line in `docs/brain/03 Status.md`
   (merging a notes PR also needs the owner's OK). The release steps and server commands are in
   `docs/handoff/2026-11-26-overnight-end-to-end.md` ("Releasing a stage").

**Also waiting (separate):** agency tiers. The owner creates Stripe prices ($49, $97, $197), then follow
`docs/handoff/2026-11-27-agency-tiers-prompt.md`.

# Finish UI revamp phase 2 (paste this into a new session)

You are finishing phase 2 of the Solwise UI revamp (code name Gambit, a Flask app). Tasks 2.1 to 2.9 are built, reviewed and clean. Task 2.10 is half done (see State at handoff). You finish 2.10 to 2.14.

## The owner's priority for this session: faster and cheaper
The owner wants this done **faster and using fewer credits**. So:
- **Do the work yourself** (superpowers:executing-plans), not one subagent per task. No per-task reviewer and no re-reviewer.
- Keep **exactly one independent review**: the final whole-branch review in 2.14, run once on the most capable model, followed by one fix pass. Fix the findings yourself, then rerun the tests. Do not do a second review round unless something Critical was found.
- Run the **full suite only twice**: once after 2.13 and once after the fix pass. Never run it while files are being edited; a run during edits gave 38 false failures. While working, run only the focused test files.
- Read only what each task needs: the task's section of the plan, and the preflight findings that name it. Don't re-read the whole spec or plan, and don't re-explore code the plan already pins.
- Keep replies short. No progress essays. One checklist at the end.
- Screenshots in 2.14: just the key pages (Today, client Home, Set up, More, About, Find), desktop and phone, using the existing harness.

## Owner rules (binding)
- Never commit, stage (git add), push, stash or deploy without the owner's OK in this session.
- Never run `python run.py` or any app or store code outside pytest (it touches the real data folder). Tests only in pytest with fakes.
- TDD: a failing test first, then code.
- Page copy: plain words, no dashes, US English, USD.
- No new dependency. Keep every route, endpoint name and permission.
- R20: a pre-existing test may change only its fetch address, and the change gets a ledger line.
- End every reply with a short checklist.

## Where everything is
- Worktree: `C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase2`, branch `ui-revamp/phase2`, based on live main `08a37e3`. All work is uncommitted.
- Plan: `C:\Users\ajorg\Solwise V4\docs\superpowers\plans\2026-11-25-ui-revamp-phase2.md` (tasks 2.10 to 2.14 are lines ~766 to 999). Spec: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md`.
- Ledger and briefs: `.worktrees\ui-revamp-phase2\.superpowers\sdd\2026-11-25-ui-revamp-phase2\`. Files in that folder:
  - `progress.md`: every ruling, the completed tasks, deferred minors, and "Carry to" notes. **Read it first.**
  - `preflight.md`: findings F1 to F20 and the controller rulings at the end.
  - `task-2.N-brief.md`: one brief per task.
  - `snap.sh`: prints a tree hash of the worktree without committing.
  - `pkg.sh BASE HEAD NAME`: writes a review diff.
- Phase 1 (live): `.worktrees\ui-revamp-phase1`. Its rulings P1 to P21 and R20 still bind.

## State at handoff
- Tree after 2.9: `06dc4ba`. Clean full suite on `2980b5c`: 6507 passed, 1 skipped.
- **Task 2.10** (About regrouped into 5 cards, with archive and delete confirms) is **half done**. Its builder was stopped on purpose partway through, and it left no report.
  - The uncommitted work it left is tree `30a839e`: a rewritten `src/gambit/web/templates/agency/client.html`, and a new `tests/test_ui_about.py`. The two files have 303 lines added and 93 removed.
  - Its last note said it still had to remove one stray line it had left in, and then run the tests to see them fail. That stray line is probably in one of those two files.
  - To see the diff: `bash pkg.sh 06dc4ba $(bash snap.sh) task-2.10`.
  - Read that diff first, then finish 2.10 from `task-2.10-brief.md`. Keep what's right and redo what isn't. Confirm the new tests fail without the template change. Don't use git to throw the work away; it is uncommitted and can't be recovered.
  - The 2.10 carry items are all in `progress.md`:
    - About carries `id="archive"`.
    - `test_archive_then_undo` goes through the About confirm.
    - The unclosed sqlite connection in `tests/test_ui_frame.py` is closed.
    - Public helpers replace `_form_of` and `walk._land`.
    - A web test checks that staff and another agency are refused when they post `archived=0`.
- Then build:
  - 2.11, the sign in landing. Preflight F16: follow spec 8.10, decide by the first non-client membership, and send only client-only members to `/app`.
  - 2.12, the link, form and page scans, plus the `app.css` class test. Preflight F14 and F15 apply.
  - 2.13, the click paths. F19 applies.
  - 2.14, the end of the phase.

## Must fix in the 2.14 fix pass (already ruled)
- Put the billing banner ("Payment needed" / "No active plan", from `billing_nav`) back into the agency frame. 2.7 dropped it.
- Hide the top bar's "Set up, N left" for archived clients.
- Triage the deferred minors listed in `progress.md`. Fix the cheap ones and leave the rest as Ruling lines.

## Things the owner should see at the end
- `test_email_list.py` changed one assertion. It now checks the Email a list link on the client More page, because the old tab "you are here" mark no longer exists.
- Copy that was written without spec text:
  - "Your progress" on Set up.
  - The Find result words.
  - "No clients yet. Ask an owner to add one."
- The Needs you count pill is hidden at 0.
- `app.css` stays on agency pages until phase 3. 7 classes are still used, and a test pins that list so it can only shrink.

## Finish
After 2.14:
- Update `03 Status.md` with one line (under 10 lines total).
- Tell the owner what changed, the rulings to look at, and the test count.
- Ask once for the OK to commit and deploy. The deploy goes through the plan's pre-deploy gate: backup, copy the code, `docker compose up -d --build`, health and page checks.

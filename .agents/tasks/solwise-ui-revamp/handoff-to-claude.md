# UI revamp: handoff from Kiro to Claude Code

Date: 2026-11-24, late evening.
Repo: C:\Users\ajorg\Solwise V4, branch feat/white-label (live on solwise.org).
Rule above all: never commit, push or deploy without the owner's OK in that session.

## a. Where things stand

Files (all untracked in the main checkout, not in the worktree):
- Spec: docs/superpowers/specs/2026-11-24-ui-revamp-design.md
- Plan: docs/superpowers/plans/2026-11-24-ui-revamp.md
- Approval summary: .agents/tasks/solwise-ui-revamp/approval-summary.md
- Ledger: .agents/tasks/solwise-ui-revamp/progress.md
- Audit and click counts today: .agents/tasks/solwise-ui-revamp/brainstorm.md
- Second pass design review: .agents/tasks/solwise-ui-revamp/design-review.md
- Spec copies: spec-second-pass.md (what the second review read), spec-third-pass-partial.md (a stopped pass, reference only)
- Screenshots of today: .agents/tasks/solwise-ui-revamp/screens/before/
- Screenshot harness (outside the suite): .agents/tasks/solwise-ui-revamp/capture/

Phase and task:
- Phase 1 (design system and client Home), plan section "Phase 1: the design system and the client Home (full detail)".
- No phase 1 task was started. The build run was in its setup step (make the worktree, check the import path, run a baseline).
- Task 1.0 (write the seven settlement Ruling lines) is next.

Worktree:
- .worktrees/ui-revamp-phase1, branch ui-revamp/phase1, made from feat/white-label at 0bba5f5.
- Clean. No commits beyond the base.
- .worktrees/ is listed in .git/info/exclude (local only).

## b. Done

Phase 1 tasks finished: none.

Work finished before phase 1 (documents only, no code):
- Audit with 108 screenshots and click counts today (brainstorm.md).
- Spec, owner fixes applied (New message kind R27, exact R22 rule, R1 and R22 confirmed).
- Plan: phase 1 in full, phases 2 to 5 as outlines, each second pass finding listed under its phase.
- One plan edit by Kiro after approval: test_home_per_role_and_feature_set now includes an agent draft
  for a contact with no conversation, so the staff case proves the row opens (finding 5, decision 2).

Phase 1 test names (planned, none written yet): see approval-summary.md part 3 and the plan.

Last pytest result:
- Run by the stopped setup step, in the worktree C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase1, at 11:10 PM.
- The step was stopped before it reported, so the command and the pass count were not captured.
- What the cache shows: 6186 test ids collected (.pytest_cache/v/cache/nodeids), and no lastfailed file,
  so no failures were recorded.
- Kiro did not run pytest itself. Treat the baseline as unconfirmed and run it again.

## c. Half done

- No file changed in the worktree (git status: clean).
- No file under src/ or tests/ changed in the main checkout.
- No test is red on purpose.
- Nothing half done.

## d. Owner answers and approvals (quoted)

From the first brief:
- "Never commit, push or deploy without the owner's OK in that session."
- "keep every route, endpoint name and permission (tests and links depend on them; add new pages, redirect old
  ones only with tests)"
- "plain words, no dashes in copy; US English; USD." "no new dependencies without asking"

After the audit:
- "Direction A. Yes to all your recommendations on questions 2 to 9. For question 6: client logins may Send or Skip
  only "approve each" drafts (Sol's suggestions and agent drafts) for their own business; add it as its own narrow
  permission with tests, and do not widen any other client login permission. The set-agency-stripe.sh loose end is
  cleared: content was identical to the commit (line endings only), restored from git, nothing to do."

After the second design review:
- "Stop the review loop. No third design review."
- "1. Fix the second pass HIGH finding (task 1): add a "New message" kind to Needs you, first in the list, for unread
  conversations with no waiting Sol or agent draft. Add its unit test and a click path test for task 1 with Sol and
  agents off."
- "2. Fix finding 3 only: write the exact main choices counting rule into R22 so main_choices(html) can test it. Do
  not recount every screen now."
- "3. Every other second pass finding: do not change the spec for it. Each phase settles the findings for the screens
  it touches, as Ruling: lines in the ledger. List them by number in the plan under the phase that owns each one."
- "4. ... yes, count presses from both Home and Today with the Set up and Money shortcuts on Today rows; yes, use your
  main choices counting rule (top bar not counted, a list counts 1, a form with its submit counts 1)."
- "Build nothing before I approve the plan. Never commit, push or deploy without my OK."

On the phase 1 plan:
- The owner replied "continue" to "Approve the phase 1 plan, or tell me what to change."
- Kiro took that as approval with its recommendations on decisions 2 to 5. Not confirmed in words. See part e.

Handover:
- "Stop work on the UI revamp now and hand it over to another agent (Claude Code). ... Never commit, push or deploy."

Ruling lines not yet in progress.md before this handoff: two. Both are now added at its end:
- Ruling: the owner stopped Kiro's work on the UI revamp and handed it to Claude Code. The phase 1 build run
  (wf_87974e7de2ce6f6d) was stopped during its setup step, before task 1.0. The worktree is left exactly as it was:
  clean, no commits.
- Ruling: the "Who" column in brainstorm.md's inventory came from the menu rules, not the routes. At least one entry
  is wrong: agency_ai_agents opens for any member with access to the client (drafts, Send and Skip need
  message.send; only making an agent needs owner or admin). Check routes, not that column.

Every other ruling (Direction A, Q2 to Q9, R1, R22, R27, decisions 2 to 5, the worktree rule) is already in
progress.md, in the blocks dated 2026-11-24.

## e. Unsure, surprises, open questions

Unsure:
- Phase 1 approval rests on the word "continue". Ask the owner to confirm before building.
- Decision 4 is open: ship phase 1 alone (the old 21 link menu stays above the new Home until phase 2),
  or wait and ship phases 1 and 2 together. The owner decides at the phase 1 deploy gate.

Surprises in the code and the docs:
- Staff can open the AI agents page (messaging_routes.py, agency_ai_agents; agents._may_send needs message.send).
  The brainstorm inventory and the first pass spec response 11 said owner and admin only. That was wrong.
  Spec text built on that belief (around R25 and section 8.6) was not revised, by the owner's order.
- A stopped third design pass had edited the spec. Kiro put the spec back to the exact text the second review read
  (from Kiro's local history, saved 4:47 PM), then applied only the owner's fixes. Both copies are in the task folder.
- pyproject.toml sets pytest pythonpath = ["src"], so pytest run from the worktree imports the worktree's src.
  Confirm with a print of gambit.__file__ before trusting results.
- The local server signs in through Supabase with the owner's password and opens the real crm.db at
  %LOCALAPPDATA%\Gambit. The audit rendered pages in pytest with fakes instead (capture/test_capture_before.py).
- Headless Chrome will not go below about 500 px wide, so phone shots are 500 px pages cropped to 390.
- docs/handoff/2026-11-24-ui-revamp-verify-prompt.md is the owner's own file. Kiro did not write it. Leave it.
- Other worktrees exist under .claude/worktrees/ on other branches. They are not part of this work.

About to ask the owner:
- Confirm the phase 1 approval in words.
- Ship phase 1 alone or with phase 2 (at the deploy gate).

## f. First three things for the next agent

1. Read this file, the plan's phase 1 section, approval-summary.md and the end of progress.md.
   Then ask the owner to confirm, in words, that the phase 1 plan is approved.
2. In C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase1, check that gambit imports from the worktree's src,
   then run the full suite (python -m pytest -q, with the interpreter CLAUDE.md names).
   Record the command and the pass and fail counts in progress.md.
3. Once the owner confirms, start task 1.0 (the seven settlement Ruling lines for findings 4, 5, 10, 12, 18, 20, 21),
   then task 1.1 with its failing tests first (tests/test_ui_helpers.py). No commit without the owner's OK.

## git status at handoff

Main checkout (git -C "C:\Users\ajorg\Solwise V4" status):

```text
On branch feat/white-label
Untracked files:
  (use "git add <file>..." to include in what will be committed)
	.agents/tasks/solwise-ui-revamp/
	docs/handoff/2026-11-24-ui-revamp-verify-prompt.md
	docs/superpowers/plans/2026-11-24-ui-revamp.md
	docs/superpowers/specs/2026-11-24-ui-revamp-design.md

nothing added to commit but untracked files present (use "git add" to track)
```

Worktree (git -C "C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase1" status):

```text
On branch ui-revamp/phase1
nothing to commit, working tree clean
```


# Continue the UI revamp, phase 1 (prompt, 2026-11-25)

Copy everything in the box into a new session.

```text
You are continuing phase 1 of the Solwise UI revamp, mid build. Solwise (code name Gambit) is a Flask app in
C:\Users\ajorg\Solwise V4. The owner approved phase 1 in words on 2026-11-25 ("Yes, build phase 1"). Phase 1 is the
design system and the client Home (Direction A: 4 big tiles Answer, Calendar, Customers, Money; a Needs you list; a
This month band; a Set up row).

OWNER RULES (binding): never commit, stage (git add), push, stash or deploy without the owner's OK in this session.
Never run python run.py or any app or store code outside pytest (it touches the real data folder). Tests only in pytest
with fakes. TDD: a failing test first, then code. Page copy: plain words, no dashes, US English, USD. No new
dependency. Keep every route, endpoint name and permission. End every reply with a short checklist.

WHERE EVERYTHING IS
- Build folder: C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase1 (git worktree, branch ui-revamp/phase1, base
  0bba5f5). All work is uncommitted there. Run every command from there. pytest imports that folder's src.
- Plan: C:\Users\ajorg\Solwise V4\docs\superpowers\plans\2026-11-24-ui-revamp.md (phase 1 tasks 1.0 to 1.18).
- Spec (authority): C:\Users\ajorg\Solwise V4\docs\superpowers\specs\2026-11-24-ui-revamp-design.md.
- Owner ledger: C:\Users\ajorg\Solwise V4\.agents\tasks\solwise-ui-revamp\progress.md (owner decisions, Ruling: lines).
- Build ledger (read it first, it is the source of truth for what is done):
  .worktrees\ui-revamp-phase1\.superpowers\sdd\2026-11-24-ui-revamp\progress.md. The same folder holds:
  constraints.md (the block every helper reads), preflight.md (21 plan findings; rulings P1 to P21 are in the ledger),
  task-N-brief.md for every task, task-N-report.md from each helper, and the review diffs.
- No commits means per task diffs come from tree snapshots: snap.sh in that folder prints a tree hash of the worktree
  (it uses a private index, never the real one); pkg.sh BASE_TREE HEAD_TREE NAME writes a review diff file. Each
  ledger line "Tree after ..." gives the tree hash a task ended at.

DONE AND REVIEWED (each by a separate reviewer, all findings fixed or recorded):
- 1.0 rulings; 1.1 and 1.2 test helpers (tests/ui_helpers.py); 1.3 to 1.5 ui.css, _ui.html macros, two icons,
  ui.css loaded last on agency pages; 1.6 to 1.8 Features, ui_nav.tiles_shown, today.today_for, today.tiles;
  1.9 and 1.10 today.needs_you. Baseline before phase 1: 6185 passed, 1 skipped.

ALSO DONE AND REVIEWED: 1.11 and 1.12 (today.month, today.setup_steps) plus four needs_you fixes. Last tree
ffcd53d702c38eb073981466df3c2608943413c7; full suite 6308 passed, 1 skipped. Nothing is in flight. Use that tree as
the base for Task 1.13's review diff. Carry into 1.14: the Home passes limit=5 with the Set up row; an 'undelivered'
member text must not clear a missed call (small today.py fix, test first); align TEXTING_WORDS with A2P_LABELS.

STILL TO DO: 1.13 About page and the old menu (Home and About items; three existing tests change one fetch address
each, ledger line per test); 1.14 the client Home (agency/home.html; tiles must pass whole phrases like "3 waiting",
"$498 owed", the tile macro no longer adds "waiting"); 1.15 Home per role, links, choices, accessibility, CSP, brand;
1.16 click paths from Home (add test_task1_agent_draft_from_home, ruling P19; assert id="reply" and id="draft" on the
conversation page, P11); 1.17 screenshots for the owner (outside the suite; never touch the real data folder);
1.18 end of phase 1: full suite, an independent whole branch review, then show the owner and wait. Do not deploy.
Deferred minor findings are listed in the build ledger as "minor (deferred)"; the final review triages them.

HOW TO WORK: use the superpowers subagent-driven-development skill. One helper per task or small related batch
(the briefs are already written); give each helper constraints.md, its brief paths, the P rulings that touch it,
and a report file path; tell it not to commit, stage, dispatch subagents or kill processes, and to run the full suite
once at the end. After each helper: snapshot, package the diff, a separate reviewer, a fix round if it finds Critical
or Important issues, then a ledger line "Task N: complete (tree a..b, review clean)". Write every decision you make as
a Ruling: line with why and what it costs if wrong. Start by reading the build ledger and git status, then say in
three lines where things stand.
```

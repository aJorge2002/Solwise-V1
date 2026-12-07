# Handoff: agent skills build (2026-12-04)

**State (2026-12-05, DONE):** all 8 tasks plus the final-review fix wave are built, reviewed and **staged (not committed)** on
branch `feat/agent-skills` (from `main` dd055dc): 33 files, +1,811 / -95. Final whole-branch review (opus) found 3 Important
issues (replies-0 agents acting on actions; Sol silenced by turn-0 drafts; builder missing the two fields): all fixed, scoped
re-review approved. Full suite: 7348 passed, 1 skipped, only the 10 pre-existing `test_monthly_results.py` failures.
Nothing is committed, pushed or deployed (owner rule: commit only on the owner's OK).

- Spec (approved): `docs/superpowers/specs/2026-12-04-agent-skills-design.md`
- Plan: `docs/superpowers/plans/2026-12-04-agent-skills.md`
- Ledger (every ruling, finding and parked minor): `.superpowers/sdd/2026-12-04-agent-skills/progress.md` (git-ignored; task briefs, reports and review diffs are in the same folder)
- Decisions recorded: `docs/brain/02 Decisions.md` (2026-12-04 entry), rule widened in `docs/brain/01 Architecture Rules.md`
- `docs/brain/03 Status.md` has older unrelated uncommitted edits: leave them unstaged unless the owner says otherwise.

## Where it stands

```mermaid
flowchart TD
    S[Spec approved 2026-12-04] --> P[Plan: 8 tasks]
    P --> T1[T1 crm.db v17: agent_jobs listening ✅]
    T1 --> T2[T2 replies + listen_days, Keep the conversation going ✅]
    T2 --> T3[T3 listen after send, per-turn outbox key ✅]
    T3 --> T4[T4 text/email reply wakes agent, opt out words ✅]
    T4 --> T5[T5 schema actions + sales guide + turn context ✅]
    T5 --> T6[T6 apply label / deal / hand over / no contact ✅]
    T6 --> T7[T7 drafts carry actions; Skip on reply hands over ✅]
    T7 --> T8[T8 Sol quiet on texts; chat note; handed-over count ✅]
    T8 --> R[Whole-branch review + fixes + full suite ✅]
    R --> O[Owner: review, commit, PR, release ⏳]

    subgraph Runtime flow being built
      A[Agent sends message] --> L[Listening row, up to 3 days]
      L -->|customer texts or emails| W[on_inbound: queued, turn+1]
      L -->|no reply| N[done: no reply, run moves on]
      W --> C{Before Claude}
      C -->|turn > replies / member wrote / no channel| H[Hand over to a person]
      C --> Q[One Claude call: message + label + deal + hand_over + no_contact]
      Q -->|no_contact| X[Opt out text and email, stop]
      Q -->|hand_over| H
      Q -->|send by itself| SND[Send, then label/deal, then listen again]
      Q -->|approve each| D[Draft shows actions; Send applies, Skip hands over]
      SND -->|Not interested or lost| E[Run stops: they said no]
    end
```

## Open items for the owner
1. **Commit:** all work is staged on `feat/agent-skills`; nothing committed.
2. **Decided 2026-12-05 ("Yes, team can undo"):** `no_contact` now records source `agent` on text and email, so a member can opt the contact back in with evidence. Staged with a test.
3. **Pre-existing failures:** 2 failed + 8 errors in `tests/test_monthly_results.py` (fixture IndexError, line 151) fail without these changes too; likely date-dependent. Separate fix.
4. Parked minors are listed in the ledger for the final review to triage.

## How the build runs (rules for whoever continues)
- Skill: superpowers:subagent-driven-development. One fresh implementer per task (model sonnet), then a task reviewer (sonnet; opus for risky tasks), fix loop by resuming the implementer.
- Implementers **never commit or stage**. After a clean review the controller runs `git add -- src tests`. Review package = `git add -N <new files>; git diff -U10 -- src tests > <workspace>/task-N-review.diff` (working tree vs index = that task only).
- Implementers run only focused test files; the full suite (49 min) runs once at the final review.
- Task briefs: `bash <skill>/scripts/task-brief <plan> N` (Task 7 and 8 briefs already exist in the workspace).
- Stop at 95% of the 5-hour usage window and update this file.

## Copy-paste prompt to continue (another account or session)

```
Continue the Solwise "agent skills" build in C:\Users\ajorg\Solwise V4 on branch feat/agent-skills.
Read first, in order: CLAUDE.md; docs/handoff/2026-12-04-agent-skills-handoff.md (this state, rules and open items);
.superpowers/sdd/2026-12-04-agent-skills/progress.md (the ledger: every ruling and parked finding);
docs/superpowers/plans/2026-12-04-agent-skills.md and docs/superpowers/specs/2026-12-04-agent-skills-design.md.
All 8 tasks are done, reviewed and STAGED (not committed). Remaining: (1) the full suite (python -m pytest -q, ~49 min;
the 10 failures in tests/test_monthly_results.py predate this work) — check .superpowers/sdd/2026-12-04-agent-skills/
full-suite.txt first, re-run only if it is missing or incomplete; (2) a final whole-branch review on the most capable
model of `git diff --cached` against the spec, triaging the deferred minors in the ledger; fix Critical/Important
findings with a fresh implementer plus a scoped re-review (superpowers:subagent-driven-development fix loop);
(3) update docs/brain/03 Status.md (CURRENT line, under 10 lines; that file also has older owner edits: keep them).
Rules: implementers never commit or stage; the controller stages after each clean review; never commit, push or
deploy without the owner's OK; pytest only with temp folders; check usage between tasks and stop at 95% of the
5-hour window, updating the handoff file. When done, report to the owner with a short
checklist and ask the open decision about no_contact's opt-out source.
```

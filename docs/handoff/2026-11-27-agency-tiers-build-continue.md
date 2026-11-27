# Continue: build agency tiers (branch feat/agency-tiers-build)

Paste this into a Claude Code session opened in `C:\Users\ajorg\Solwise V4`.

---

Read `CLAUDE.md`, `docs/brain/00 Overview.md`, `01 Architecture Rules.md` and the top of `docs/brain/03 Status.md` first.
Never run `python run.py` or app code outside pytest (it writes to the real data folder).

**Approved by the owner (2026-11-26, "Yes, build it"):** the plan `docs/superpowers/plans/2026-11-27-agency-tiers.md`.
Build it natively (superpowers:executing-plans), task by task, test first, in the worktree
`C:\Users\ajorg\Solwise V4\.worktrees\ui-design-principles` on branch `feat/agency-tiers-build` (do not switch branches in
the main checkout). Check `git log origin/main..HEAD` to see which tasks are already committed and start at the next one.

**Facts already settled:**
- Stripe prices exist (live, monthly USD) and are on the server: `STRIPE_PRICE_LEADS_MONTHLY`,
  `STRIPE_PRICE_AGENCY_MONTHLY`, `STRIPE_PRICE_AGENCY_PRO_MONTHLY`.
- 14 day free trial with a card (owner). One trial per account.
- Server has 0 subscriptions and 1 agency (the owner's). The owner's account gets a permanent Agency Pro grant
  (recommended default; the owner did not object when approving the plan).
- Full suite: `python "C:\Users\ajorg\Solwise V4\.agents\tasks\solwise-ui-revamp\run_shards.py" <scratchpad dir> 6`
  (last green on main: 7038 passed). Never edit source files while it runs.

**Release (Task 6):** suite, one fresh review told to hunt lockouts and free access, fix pass, suite, then ask the owner
before pushing. On OK: PR to main, merge, server backup, deploy, health check, run the owner grant on the server, check
the owner's agency pages open, status and decision lines (steps in `docs/handoff/2026-11-26-overnight-end-to-end.md`,
"Releasing a stage").

Usage: check `mcp__ccd_session_mgmt__get_usage`; at 90% of the 5 hour limit commit the task in hand and update this file
with the next task.

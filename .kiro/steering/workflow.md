---
inclusion: always
---

# Solwise working rules (Gambit in code)

Python 3.13 / Flask app. Repository `aJorge2002/Solwise-V1`, production **solwise.org**. Solo student founder with
little money: reliability, honest output and low running cost come before features. **Feature expansion is paused:
depth over breadth.**

## Autonomy
Complete routine local work without asking: read files, edit code, run local builds and tests, fix failures, and
commit locally on a feature branch once the checks below pass.

Ask before consequential external or irreversible actions: deploying, pushing to remote repositories, merging a PR,
rewriting existing history (rebase of pushed commits, amend, reset, force push), deleting user data, changing
production systems, sending messages, or anything that incurs new charges.

## Read first
1. `CLAUDE.md`, `HANDOFF.md`.
2. `docs/brain/00 Overview.md`, `03 Status.md` (top entries = current state), `01 Architecture Rules.md`,
   `02 Decisions.md` (check before changing how anything works; add a dated line for every decision).
3. `docs/audit/2026-12-08-outreach-focus/README.md` (focus, competitors, rubric, scorecard).
4. `docs/audit/2026-12-08-phase2/REPORT.md` (integration and security work, remaining debt).
5. `docs/benchmarks/README.md` (how to measure; history to compare against).

The owner's main checkout may hold uncommitted work on another branch, and its local `main` may be behind
`origin/main`. Read, test and branch from `origin/main` in a separate worktree, never in the owner's checkout.

## Focus
Freelancers and small agencies selling websites, local SEO, answering or review services to local service businesses
in the western US. Core job: "10 local businesses I can contact today that need what I sell, with the proof and a
message I'd send." Deepen: the Outreach Pro run and the free client report. Freeze (keep working, no new work):
financial analytics, agency CRM, messaging, agents, "Anywhere" runs.

## How to work
- **Tests:** `python scripts/run_tests.py` (6 time-balanced shards, about 6.5 min). Never run other test batches at
  the same time. Use `--record` after adding or speeding up tests. 0 failed before any merge.
- **Free benchmark:** `python scripts/benchmark.py --label "what changed"` appends to `docs/benchmarks/history.jsonl`.
  Run it when a change could affect performance or the critical paths, and compare with the history. A full pass
  only shows those checks passed; it is not proof of quality.
- **Live evaluation costs money:** ask the owner for a budget first. Use
  `docs/audit/2026-12-08-outreach-focus/eval/eval_runs.py` in the app container against a throwaway data folder and
  record each run with its sample size in `docs/benchmarks/live_evals.jsonl`.
- **Git:** branch from `origin/main`. Commit locally after the checks that fit the change:
  - Code commits: the relevant tests pass, `git diff --check` is clean, and the diff has no secrets or customer data.
  - Run the benchmark when a change could affect performance.
  - Run the full required test suite (`python scripts/run_tests.py`) before marking a PR ready for review.
  - Docs-only commits: `git diff --check` and a secrets review of the diff.
  Ask before push, opening or merging a PR, and any history rewrite. End every reply with a short checklist for the
  owner.
- **Deploy (only with the owner's yes):** back up first, deploy the merged commit, check `/healthz`, `/`, `/login`,
  `/signup`, `/pricing` return 200 and the app log has 0 ERROR lines, then add a RELEASED line at the top of
  `docs/brain/03 Status.md`. Server access details stay in the owner's notes.

## Hard rules
- Never print or commit secrets, keys, customer data or message contents. Logs use ids and counts only.
- No new customer-facing features, infrastructure or dependencies without the owner's explicit approval.
- No paid API calls beyond an approved budget. Every paid AI call goes through the AI ledger
  (`src/gambit/insights/ledger.py`).
- Never send real outreach or modify customer records while testing. Use fakes, demo mode or throwaway data.
- Report honestly: label results verified, estimated or unknown. Never claim a rate from one run. Never change a
  benchmark group to make it pass.
- Do not touch the owner's uncommitted `feat/shared-sending-domain` work.
- Ask before starting each item on the engineering list in `docs/brain/03 Status.md` (NEXT lines) and include its
  test plan.

## Temporary: production freeze (until the owner's VC pitch, about 2026-12-11)
No deploys, no `.env` changes and no database changes on the server. Local branches and PRs are fine. Merge and deploy
only after the pitch and with the owner's yes. Remove this section when the owner lifts the freeze.

# Gambit

Local Flask app for evidence-based business opportunity discovery. Run: `python run.py`. Test: `python -m pytest -q`.

## Handoff
**Latest work: overnight easier automations build on branch `feat/easier-automations` (2026-11-24, not deployed); next session starts from `docs/handoff/2026-11-24-easier-automations-release.md`. Before that: go-live (2026-11-23), `docs/handoff/2026-11-24-switch-on-email.md`. Earlier: simpler results journey (`ea4100f`). Calendar OAuth settings are still not added (see the `ce44efe` line). The dashboard tab is finished; its ledger is `.agents/tasks/dashboard-tab/progress.md`.**
This is **Solwise V4**, a copy of Solwise V3 made 2026-11-17 (V3 was copied from V2 on 2026-10-19) (the code and notes still say Gambit). Read `HANDOFF.md` for the working rules and history; the current state is the CURRENT line at the top of `docs/brain/03 Status.md`.

## Project brain
Notes live in `docs/brain/`.
At the start of every session:
1. Read `00 Overview.md` and `03 Status.md` before exploring the code.
2. Check `01 Architecture Rules.md` and `02 Decisions.md` before changing how things work.
3. Do not re-explore the codebase for facts already in these notes.

## Before ending a session
When I say "wrap up":
- Update `03 Status.md`: what we did, what is half done, next step.
- Add any decision we made to `02 Decisions.md` with the date and why.
- Keep each update under 10 lines.

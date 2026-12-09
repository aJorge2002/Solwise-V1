# Gambit

Local Flask app for evidence-based business opportunity discovery. Run: `python run.py`. Test: `python scripts/run_tests.py` (whole suite in 6 time-balanced shards, about 6.5 min; serial `python -m pytest -q` takes 20+ min). After adding or speeding up tests: `python scripts/run_tests.py --record`.

## Handoff
**Latest work (2026-11-26): everything is live through PR #21 (Outreach Pro, UI phases 3f and 4, one product, Agents, value lift, follow ups, Google listings on, client ready). Before a client: `docs/handoff/client-readiness.md`. History: `docs/handoff/2026-11-27-morning-report.md`. Calendar OAuth settings are still not added (see the `ce44efe` line).**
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

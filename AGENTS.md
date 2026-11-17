# Agents (Codex and others)

Same rules as `CLAUDE.md` (read it). Project name in code: Gambit; product: Solwise. This folder is Solwise V4 (copied from Solwise V3 on 2026-11-17; V3 came from V2 on 2026-10-19).

**Latest work:** post-login redesign, Workspace and Google Calendar/Calendly connections (released `ce44efe`; OAuth settings not added yet). Before doing anything, read the top LATEST line of `docs/brain/03 Status.md`. The dashboard tab is finished; its ledger is `.agents/tasks/dashboard-tab/progress.md`.

Never commit or push without the owner's yes. Run tests with `python -m pytest -q -p no:cacheprovider` and `node --test tests/js/*.cjs` (Node 24 needs the file pattern).

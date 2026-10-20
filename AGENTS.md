# Agents (Codex and others)

Same rules as `CLAUDE.md` (read it). Project name in code: Gambit; product: Solwise. This folder is Solwise V3 (copied from Solwise V2 on 2026-10-19).

**Latest work:** document ingestion (committed through 1e0118e, not pushed). Before doing anything, read the top LATEST line of `docs/brain/03 Status.md`. The dashboard tab is finished; its ledger is `.agents/tasks/dashboard-tab/progress.md`.

Never commit or push without the owner's yes. Run tests with `python -m pytest -q -p no:cacheprovider` and `node --test tests/js/*.cjs` (Node 24 needs the file pattern).

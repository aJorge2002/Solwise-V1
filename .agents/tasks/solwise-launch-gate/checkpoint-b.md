# Checkpoint B: rate limits, paused routes, isolation (2026-10-12, Claude)

- New: `src/gambit/web/upload_limits.py`; tests `test_upload_rate_limit.py`, `test_paused_routes.py`, `test_launch_isolation.py`.
- Changed: `web/app.py` (limiter on the app state; pause checks on 4 POST routes and GET /deep-research), `web/financials.py` (limit before the file is read).
- Full suite 3,349 passed + 1 skipped; Node 10. Mutations M4, M5, M6 caught.
- Deviation: no "reserved ledger row" client factory over an unpaused app (website research is unmetered by design); the SEARCH_PAUSED tripwire stands in.

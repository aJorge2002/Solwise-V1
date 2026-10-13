# Tasks: Solwise launch-gate fixes

Start only after the owner approves `design.md` (D1-D7). Test first: write each test, see it fail, then implement.
Synthetic data only; never print or commit `GROQ_API_KEY` or any secret; only the Supabase publishable key.
Single pass, no loops or polling. No commits, pushes or deploys. Do not touch the owner's running `python run.py`.
Progress ledger: `.agents/tasks/solwise-launch-gate/progress.md`, one line per task (tests run, result, mutations).
Stop and ask if a task needs anything not in D1-D7 (for example a `books_store` change or a dependency).

- [ ] 0. Baseline. `python -m pytest -q` (expect 3,281 passed, 1 skipped), then `node --test tests/js/public.test.cjs`
  (10). Different -> stop and report. Create the progress ledger.

## Part A: sessions and cookie

- [ ] 1. `SQLiteSessionStore` (`src/gambit/auth/session_db.py`). Tests `tests/test_session_db.py`: create/get
  round trip across two store instances on one file; file holds `sha256(sid)`, never the sid, never a token string;
  idle expiry at 12 h and absolute expiry at 7 days (injected clock: alive at 11 h 59 m idle, gone at 12 h; a session
  used every few hours is still gone at 7 days) delete the row; the in-memory `SessionStore` uses the same constants; `last_seen` written at most once a minute; 5 per account
  and 1,000 overall caps drop the oldest; `destroy`, `destroy_user`; foreign `user_version` refused untouched;
  `secure_delete` is 1; OneDrive path refused.
- [ ] 2. Wire it in. `create_app` builds it when accounts are on and none is injected; `tests/conftest.py` sets
  `GAMBIT_SESSIONS_DB_PATH`; drop token fields from `Session`/`SessionStore`; `current_user` reads the stored
  session; `logout` destroys only; reset password ends the account's sessions. Tests `tests/test_sessions_persist.py`:
  sign in on app 1, same cookie on app 2 (same paths and secret) reaches `/workspace`; sign out on app 1 -> app 2
  redirects to login; reset ends other sessions; a Supabase outage does not sign a live session out; no request
  after login calls `get_user`. Rewrite the two tests named in design section 1 and say so in the report.
- [ ] 3. Production mode. `GAMBIT_ENV`, `DeploymentConfigurationError`, `src/gambit/web/wsgi.py`. Tests
  `tests/test_production_settings.py`: production Set-Cookie has `Secure`, `HttpOnly`, `SameSite=Lax`; local without
  proxy has `HttpOnly`, `SameSite=Lax`, no `Secure`; local with `GAMBIT_TRUST_PROXY=1` has `Secure`; production with
  accounts off refuses to start; `GAMBIT_ENV=staging` refuses; importing `wsgi` with a fake auth env builds a
  production app. Keep `tests/test_trusted_proxy.py` green.
- [ ] 4. Held uploads after a restart: wording in `check_gone.html`; test in `test_sessions_persist.py`: upload on
  app 1, open the check on app 2 -> 404 page with "upload the file again"; nothing for that file on disk.
- [ ] 5. Focused run (`tests/test_session_db.py tests/test_sessions_persist.py tests/test_production_settings.py
  tests/test_auth.py tests/test_auth_recovery.py tests/test_trusted_proxy.py`) and mutations M1-M3.

**CHECKPOINT A: report files, test counts, mutations M1-M3; wait for the owner.**

## Part B: rate limits, research, isolation

- [ ] 6. `UploadRateLimit` (`src/gambit/web/upload_limits.py`) wired into `financials_upload`. Tests
  `tests/test_upload_rate_limit.py`: 20th upload in an hour accepted, 21st -> 429 with `Retry-After` and the message,
  file not read (a stream that fails if read); refused files count; P&L and sales share one count; the day limit
  (61st in 24 h, injected clock); the hour window slides; Bob unaffected by Alice; 413/CSRF failures do not count.
- [ ] 7. Paused paid and network routes. Tests `tests/test_paused_routes.py`: with `search_paused=True` and a signed-in
  user, POST `/research/<id>`, POST `/website/<id>`, POST `/deep-research`, POST `/owner/find` show the paused page,
  with no fetch, Groq call, OSM call, ledger row or new `gambit.db` row; GET `/deep-research` shows the paused page.
  Extend `tests/test_paid_endpoints_closed.py`: a client factory that fails without a `reserved` row for the signed-in
  account, exercised over every POST route of an unpaused app; `SEARCH_PAUSED is True` tripwire. Add the new POST
  routes (account deletion) to its reviewed lists.
- [ ] 8. Isolation tests `tests/test_launch_isolation.py`: Alice and Bob each upload a P&L (check, analyse, explain
  with fake Groq) and a sales file (overview); Bob gets 404 or "not available" on each of Alice's report, sales,
  check and Deep Research ids and his pages contain none of Alice's markers; `gambit.db`, `websites/`, `discovery/`
  and geocode files contain no account id, email or marker after the whole flow. Review logging calls in `web/` and
  `insights/` for file content or emails; fix any found with a regression test.
- [ ] 9. Focused run and mutations M4-M6.

**CHECKPOINT B: report; wait for the owner.**

## Part C: deletion and privacy page

- [ ] 10. Store methods. Tests `tests/test_account_deletion_stores.py`: `SalesStore.delete_all_for_owner` (Bob's rows
  untouched), `AiLedger.delete_owner_history` (interpretations gone, cost rows kept with `report_id` NULL, the
  account's spend and credits unchanged by deletion), `AiLedger` connections have `secure_delete` on,
  `deep_research.store.delete_for_owner` (more than 50 files; another owner's kept; a tampered file skipped),
  `HeldUploads.discard_owner`, `SQLiteSessionStore.destroy_user`.
- [ ] 11. `web/account_data.py` and the routes. Tests `tests/test_account_deletion_web.py`: Account page has the
  button; confirm page lists what goes; POST without the box -> 400, nothing deleted; without CSRF -> 403; with it ->
  `/account/deleted`, signed out, every store empty for Alice and Bob's data intact; the bytes of `books.db`,
  `sales.db`, `ai_usage.db`, `sessions.db` (and any `-journal`/`-wal`) contain none of the markers (business label,
  line label, customer name, AI text, email); research and Deep Research files gone; a step made to fail -> 500,
  still signed in, a second press finishes; spend limit after deletion equals before.
- [ ] 12. Privacy page. Tests `tests/test_privacy_page.py`: `/privacy` is 200 signed out with accounts on and off;
  states each store, retention, the Groq lines (and "never a file, a text cell, a customer name or your email"), the
  cookie, how to delete; linked from `/`, `/login`, `/workspace` (signed in) and `/start`. Update
  `tests/test_solwise_declutter.py` footer test deliberately (the new link is allowed).
- [ ] 13. Browser pass (fake sign-in launcher, synthetic files, scratch data folder) at 1280 and 375: Account ->
  Delete my data -> confirm without the box (error) -> with it -> deleted page; signed out; dashboard empty after
  signing in again; privacy page from both footers. Record widths, clicks, overflow measurements.
- [ ] 14. Focused run and mutations M7-M9.

**CHECKPOINT C: report; wait for the owner.**

## Part D: hosting prep and wrap-up

- [ ] 15. `docs/hosting.md` (checklist, env var table: names and purpose only). Tests `tests/test_hosting_prep.py`
  and `tests/test_no_secrets_in_code.py` (design section 7); mutation M10.
- [ ] 16. Full `python -m pytest -q`, then `node --test tests/js/public.test.cjs`, sequentially. Secrets scan of every
  changed file (the new test plus a manual grep for `gsk_`, `eyJ`, `PRIVATE KEY`); trailing-whitespace check.
- [ ] 17. Docs: `docs/brain/03 Status.md` (under 10 lines), `02 Decisions.md` (D1-D7, dated, with why), `00
  Overview.md` (sessions, `/privacy`, `/account/delete`, env vars), `HANDOFF.md` open item 7 and
  `kiro-handoff.md` section 5 (mark what is done, what remains: deploy, WSGI, HTTPS, disk, metering, gambit.db).
- [ ] 18. Final report: full suite count (new tests, Python, Node), files created and changed, mutation table, browser
  run, bugs fixed with their tests, deviations and why, tests rewritten, what is not done or not verified live.

**CHECKPOINT D (end): stop.**

## Mutation checks (revert each after it is caught)

| # | Mutation | Must be caught by |
|---|---|---|
| M1 | App 2 uses the in-memory store | `test_sessions_persist.py` restart test |
| M2 | Store the raw sid instead of its hash | `test_session_db.py` file-bytes test |
| M3 | Drop `SESSION_COOKIE_SECURE` in production | `test_production_settings.py` |
| M4 | Upload limit 21 per hour, or counted after the file is read | `test_upload_rate_limit.py` |
| M5 | Remove the owner check in `SalesStore`'s upload read (never in `books_store`) | `test_launch_isolation.py` |
| M6 | Remove the pause check from `research_run` | `test_paused_routes.py`, `test_paid_endpoints_closed.py` |
| M7 | Skip the sales step in `delete_account_data` | `test_account_deletion_web.py` |
| M8 | Turn `secure_delete` off in the ledger | file-bytes test in `test_account_deletion_web.py` |
| M9 | Delete cost rows too | spend-limit test in `test_account_deletion_stores.py` |
| M10 | Put a fake 52-character `gsk_` key in a scratch source file | `test_no_secrets_in_code.py` |

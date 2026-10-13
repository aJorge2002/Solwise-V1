# Design: Solwise launch-gate fixes

Stack (locked): Python 3.13, Flask 3.1.3, SQLite, standard library only. No new dependency. [V] = verified in code
on 2026-10-12, [A] = assumed or not verifiable here. Approving this spec approves only the items in the table below.
**Approved by the owner 2026-10-12: D1-D7 as written, except D2's session lifetime: idle 12 h, absolute 7 days.**

## Decisions for the owner (stop-and-ask items)

| # | Item | Kind | Recommendation | Alternative |
|---|---|---|---|---|
| D1 | `sessions.db`, a new SQLite file (`GAMBIT_SESSIONS_DB_PATH`, default beside `gambit.db`) | New storage | Yes: its own file like `sales.db` and `ai_usage.db`; nothing else changes shape | A table in `ai_usage.db` (a ledger migration, mixes concerns) |
| D2 | After a Supabase-checked sign-in, Solwise's own server session is the authority; Supabase tokens are dropped at sign-in and never stored. Session lifetime: idle 12 h, absolute 7 days (owner's change, approved 2026-10-12) | Auth architecture | Yes: no token on disk, no homemade encryption, no Supabase call per page | Store the tokens encrypted with a keystream built from HMAC-SHA256 (homemade crypto; the standard library has no AES) |
| D3 | Production = `GAMBIT_ENV=production` or the new entry `gambit.web.wsgi:app`; production requires accounts on | Auth/config | Yes: explicit, testable, fails closed | Guess from `GAMBIT_TRUST_PROXY` or the bind address (silently wrong on some hosts) |
| D4 | While `SEARCH_PAUSED`: website research, website check, Deep Research and the owner-flow map search are refused | Paid calls closed | Yes: the beta flow (upload) needs none of them | Meter website research through the ledger now (M1.5B work; user id through `workflow`) |
| D5 | Upload rate limit kept in memory: 20 an hour, 60 a day, P&L and sales together | (no storage) | Yes: lost on restart, which owners cannot trigger | Count saved rows in `books.db`/`sales.db` (misses refused files; deleting resets it) or new storage |
| D6 | Data deletion: new owner-wide delete methods in `sales_store`, `AiLedger` (+ `secure_delete` on), `deep_research.store`, `HeldUploads`, session stores; books via EXISTING `BooksService.list_workspaces` + `delete_workspace` (no `books_store` change); AI cost rows kept | Deletion scope | Yes | Also delete cost rows (resets spend limits: delete, get a fresh budget) |
| D7 | `gambit.db`, website and discovery files and the geocoding cache stay shared for the beta: public listing data, no new writes while paused, tests prove no account data in them | Isolation | Yes | Owner-scope `gambit.db` now (a migration; better done with M7 Google Places) |

## 1. Sessions and cookie (R1)

Current state [V]: `auth/sessions.py` `SessionStore` keeps `Session(user_id, email, email_confirmed, access_token,
refresh_token, created_at, last_seen, token_expires_at)` in process memory, keyed by a 256-bit `secrets.token_urlsafe`
id; idle 1 h, absolute 12 h, 1,000 sessions, `time.time` clock. `web/app.py` `login_submit` creates then `rotate`s the
id and stores `sid` and `csrf` in Flask's signed cookie `gambit_session` (HttpOnly, SameSite=Lax; Secure and ProxyFix
only with `GAMBIT_TRUST_PROXY`). `current_user()` calls Supabase `get_user` on every private request, refreshes once on
an invalid token, and fails closed when Supabase is down. `logout` calls Supabase `sign_out` then `destroy`.

Design (D1, D2):
- New `src/gambit/auth/session_db.py` `SQLiteSessionStore(path, idle_ttl, absolute_ttl, max_sessions, max_per_user,
  clock)`, same methods as `SessionStore` plus `destroy_user(user_id) -> int`. Lifetime (owner, 2026-10-12): idle
  12 h (`idle_ttl=12 * 3600`), absolute 7 days (`absolute_ttl=7 * 24 * 3600`), for both the SQLite store and the
  in-memory `SessionStore`, set in one place (shared constants) so they cannot drift. Path via `resolve_db_path` (refuses
  OneDrive). One table, `user_version = 1`, `PRAGMA secure_delete = ON`, rollback journal, connection per call:
  `sessions(id_hash TEXT PRIMARY KEY CHECK(length(id_hash)=64), user_id TEXT NOT NULL, email TEXT NOT NULL,
  email_confirmed INTEGER NOT NULL, created_at REAL NOT NULL, last_seen REAL NOT NULL) STRICT`, index on `user_id`.
- `id_hash = sha256(sid)`: the cookie holds the only copy of the id, so a copied `sessions.db` cannot be replayed.
  No salt needed (the id has 256 bits of entropy).
- `get`: expired rows are deleted and give None; `last_seen` is written only when 60 s or more have passed (fewer
  writes). `create` sweeps expired rows, keeps at most 5 sessions per account and 1,000 overall (oldest go first).
- Tokens: `create(user, tokens=None)` ignores tokens; `Session` loses the token fields; `update_tokens` is removed.
  The in-memory `SessionStore` gets the same contract (tests inject it).
- `current_user()` returns `AuthUser(id, email, email_confirmed)` from the stored session; no Supabase call.
  `logout` destroys the record only. `reset_password_submit`, after `update_password` succeeds, calls `get_user(token)`
  once and `destroy_user(id)`; if that call fails the reset still succeeds and the other sessions end at their limits.
- `create_app`: with accounts on and no injected store, build `SQLiteSessionStore`; `tests/conftest.py` points
  `GAMBIT_SESSIONS_DB_PATH` at a temp path. Sessions survive only while `GAMBIT_FLASK_SECRET_KEY` stays the same.
- Trade-offs (D2): a Supabase outage no longer signs people out; a user deleted or banned in Supabase keeps a live
  Solwise session until idle (12 h) or absolute (7 days) expiry, whichever comes first; the
  only earlier way to end it is sign-out, a password reset, or account data deletion. This reverses the 2026-10 note "identity confirmed
  with Supabase" for each request; `test_auth_outage_fails_closed_on_protected_route` and
  `test_token_refresh_rotates_when_access_token_is_invalid` are rewritten to the new contract (said in the report).

Production mode (D3): `create_app` reads `GAMBIT_ENV` (`local` default, `production`; anything else raises
`DeploymentConfigurationError`, exit 2 like `AuthConfigurationError`). New `src/gambit/web/wsgi.py`:
`app = create_app(search_paused=SEARCH_PAUSED, production=True)`. Production: `SESSION_COOKIE_SECURE=True`, HttpOnly,
SameSite=Lax, accounts required (accounts off would leave every private page open). ProxyFix still only with
`GAMBIT_TRUST_PROXY=1` (the checklist says hosts terminating HTTPS need it). `run.py` stays local.

Held uploads (R1.8) [V]: `web/held_uploads.py` is memory-only and `check_gone.html` already answers an unknown id with
404 "This check isn't available". Keep files in memory (decision 2026-10-11); add "or Solwise was restarted" to the
wording; test it across two app instances.

Edge cases: a tampered cookie fails Flask's signature check and is signed out; a valid cookie whose row expired or was
destroyed is signed out; a `sessions.db` with a foreign `user_version` stops startup (like the ledger); two tabs share
one session; clock moved back makes `last_seen` newer than now, treated as fresh (bounded by absolute TTL).
Errors: `sqlite3.Error` on `get` -> logged at ERROR (type only), the request is treated as signed out (fail closed);
on `create` -> the login page says "Sign-in is not available right now" (503), nothing stored.

## 2. Upload rate limit (R2, D5)

Current state [V]: one route, `POST /financials/upload` (`web/financials.py`), takes both kinds; totals are capped at
50 saved P&L reports (`MAX_REPORTS_PER_USER`) and 50 sales uploads (`MAX_UPLOADS_PER_OWNER`); no rate limit.
Design: new `src/gambit/web/upload_limits.py` `UploadRateLimit(clock=time.monotonic, per_hour=20, per_day=60)` with
`check(owner_id) -> int | None` (seconds until allowed) and `record(owner_id)`; a lock, one deque per account trimmed
to 24 h, at most 60 entries each. Held on `_State`, injectable through `create_app(upload_limit=...)`. In
`financials_upload`, right after `check_csrf()` and before `request.files` is read: if limited, `render_back(...,
429)` with a `Retry-After` header; otherwise `record`. Message: "You have uploaded 20 files in the last hour, the most
Solwise takes for now. You can upload again in about N minutes. Nothing was saved." (day: "60 files today ... in about
N hours"). Sheet switching, answers and AI suggestion are not counted (the file is already held; AI is ledger-capped).
Edge: restart clears counts (documented); single process only (as sessions and held uploads).

## 3. Data isolation audit (R3, D7)

| Store or cache | Keyed by | Can it leak? | Fix or proof |
|---|---|---|---|
| `books.db` [V] | `owner_id` in every query | No | Existing tests + `test_launch_isolation.py` |
| `sales.db` [V] | `owner_id` | No | Same |
| `ai_usage.db` interpretations [V] | (owner, report, cache_key) | No | Same; add `secure_delete` |
| `ai_usage.db` cost rows [V] | owner; app totals are sums | No content | Kept (D6) |
| Held uploads [V] | `owner_id` checked on every call | No | Existing `test_held_uploads.py` |
| Website research files [V] | folder `sha256(user id)[:32]` | No | Existing `test_security_access.py` |
| Deep Research files [V] | `owner_id` inside each file | No; but its form lists all of `gambit.db` | Closed while paused (D4) |
| `state.last`, `research_notes`, `website_notes` [V] | (viewer, ...) | No | Cleared on deletion |
| `gambit.db` businesses [V] | shared | Shows which businesses any account searched (`/businesses`, Deep Research picker, public `/owner/find` matches) | Writes closed while paused: `discover` already; `POST /owner/find` is NOT paused today [V] and will be; test: no route adds a row while paused; no account id, email or marker in the file's bytes |
| Website files `websites/` [V] | shared, no owner field | One account's attested website shows for all | `website_submit` closed while paused |
| Discovery files `discovery/` [V] | shared, no owner field | A paid search result reused across accounts | `research_run` closed while paused |
| Geocoding cache [V] | shared, public places | No account data | None needed |
| Login throttle [V] | email, memory | No data; can delay a victim's sign-in 60 s | Noted, not changed |
| Sessions, rate counts | hashed id / owner | No | New tests |
| Server logs [A] | - | Not fully audited | Task 7 greps `log.*(` calls for file content or emails |

## 4. Paid calls (R4, D4)

Current state [V]: `research_run` (`POST /research/<id>`, up to 2 Groq requests, global lock only, not metered),
`website_submit` (fetches sites), `deep_research_start` (metered), `owner_find_on_map` (OSM) do not check
`state.search_paused`; P&L explanation and sales AI suggestion reserve through `AiLedger`.
Design: one helper `paused_response()` renders `search_paused.html` (200, no network) at the top of those four POST
routes when `state.search_paused`; `GET /deep-research` shows the same page. Guard tests: (a) with the app paused and a
signed-in user, POST every route with a fake Groq factory and fake fetchers: no call, no ledger row; (b) a wrapped
client factory fails the test if any Groq call happens without a `reserved` ledger row for the signed-in account;
(c) `assert SEARCH_PAUSED is True`, message "meter website research (M1.5B) before unpausing".

## 5. Account data deletion (R5, D6)

Routes (in `PRIVATE_ENDPOINTS`, `no-store`): `GET /account/delete` (`account_delete`) shows counts and the list;
`POST /account/delete` (`account_delete_submit`): same origin, CSRF, form field `confirm=yes` (a checkbox) else 400
with the page again; `GET /account/deleted` (public, `account_deleted`). New module `src/gambit/web/account_data.py`
`delete_account_data(owner_id, *, books, sales, ledger, held, research_dir, deep_dir, state, sessions) -> DeletionReport`.
Order, each step idempotent:
1. `held.discard_owner(owner_id)` (new).
2. Books: for each `books.list_workspaces(owner)`: `books.delete_workspace(owner, id)` (existing; secure_delete on [V]).
3. `ledger.delete_owner_history(owner)` (new): delete all `ai_interpretations` for the owner; set `report_id = NULL`
   on the owner's `ai_usage` rows; keep cost, tokens, purpose, dates. `_open` gains `PRAGMA secure_delete = ON` [V:
   missing today].
4. `sales.delete_all_for_owner(owner)` (new): one `BEGIN IMMEDIATE`; uploads (lines cascade [V]) and customers.
5. Website research: `shutil.rmtree` of `research_dir/accounts/<hash>` after checking the resolved path is inside it.
6. `deep_research.store.delete_for_owner(owner, dir)` (new): every file whose `owner_id` matches (no 50 limit).
7. Pop the owner's keys from `state.last`, `research_notes`, `website_notes`; drop the owner's rate-limit entry.
8. `sessions.destroy_user(owner)`, clear the cookie, redirect to `/account/deleted`.
After each SQLite step: `PRAGMA wal_checkpoint(TRUNCATE)` (no-op in rollback-journal mode, kept for safety).
Errors: any exception stops the run; log at ERROR the step name and exception type only; show 500 "Deletion did not
finish. Press Delete again to finish." The session is kept so the owner can retry; finished steps are not repeated
harmfully. Not deleted (said on both pages and the privacy page): the Supabase sign-in account (Solwise holds only the
publishable key; the owner removes the user in Supabase, Authentication > Users, when asked; the page says "ask the
person who invited you"), AI cost rows, shared listing data, host logs and host backups [A].
Edge cases: nothing to delete -> same success page; a second tab with an old cookie is signed out; a held upload in
another tab -> "not available"; deletion during an analyse -> the analyse either saved before step 2 (deleted) or
fails with the existing "not available" page.

## 6. Privacy page (R6)

`GET /privacy` (`privacy`, public, extends `_public_base.html`); link "Privacy" in the `_public_base.html` footer nav,
the `base.html` footer `foot-links`, and `start.html`'s own footer. Sections, plain words:
- Stored by Solwise, on its server: saved P&L analyses (line names, amounts, periods, business name) and sales uploads
  (lines, customer names; no emails, phones or addresses): until you delete them. AI explanations: until the report
  or your data is deleted. AI cost records (date, purpose, tokens, cost; no content): kept to enforce spend limits.
  Sign-in records (hashed id, account id, email, times): until sign-out, 12 hours without use, or 7 days at most. Uploaded files: memory only, at
  most 15 minutes, never on disk.
- Supabase: your email and password (Supabase stores the password; Solwise never sees it stored).
- Groq (with your click): for an AI explanation, calculated totals and expense category names; for a column
  suggestion, column descriptions only. Never a file, a text cell, a customer name or your email. Groq's own terms
  apply [A: their retention not checked].
- Cookies: one sign-in cookie; no tracking or analytics. Browser storage keeps welcome answers on your device.
- How to delete: Account > Delete my data; to remove the sign-in account, ask the person who invited you.

## 7. Hosting prep (R7)

`docs/hosting.md`: checklist (`GAMBIT_ENV=production`; entry `gambit.web.wsgi:app`; exactly one process; HTTPS at the
host plus `GAMBIT_TRUST_PROXY=1`; a persistent disk with every `*_DB_PATH` and the research folders on it; secrets in
the host's settings; Supabase Site URL and Redirect URLs set to the real address; `SEARCH_PAUSED` stays on; backups
keep deleted data until they expire) and the env var table (name, purpose, required or optional, secret or not).
Tests: `tests/test_hosting_prep.py` (every `GAMBIT_*`/`SUPABASE_*`/`GROQ_*` literal in `src/` is in the table; the doc
has no values); `tests/test_no_secrets_in_code.py` (patterns `gsk_[A-Za-z0-9]{40,}`, `eyJ[\w-]{10,}\.eyJ[\w-]{10,}`,
`-----BEGIN [A-Z ]*PRIVATE KEY-----`, `sb_secret_`, `service_role`; plus the current values of `GROQ_API_KEY`,
`GAMBIT_FLASK_SECRET_KEY`, `SUPABASE_PUBLISHABLE_KEY` if set; failures name the file only).
NOT done: deploy, WSGI server (gunicorn or waitress: a new dependency), HTTPS, disks, Supabase settings on a host.

## Testability

Unit: session stores, rate limiter, each delete method, production config. Integration (Flask test client, fake
auth, temp paths): restart across two `create_app` instances, cookie headers, 429, cross-account 404s, deletion with
file-byte scans, paused routes. Production-mode tests use `base_url="https://localhost"` so Secure cookies are sent.

## Not verifiable here
Browser handling of Secure cookies on `http://127.0.0.1`; Groq's retention terms; host log retention and backups;
GoTrue behaviour for a user deleted while a Solwise session lives (by design no longer checked).

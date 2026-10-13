# Requirements: Solwise launch-gate fixes

Draft for the owner's approval (2026-10-12). Goal: 3-5 real beta owners the owner knows can use Solwise safely.
Baseline: 3,281 Python passed + 1 opt-in skip; Node 10. Visible brand Solwise; internals keep `gambit`.
"Production" below means the mode defined in design D3 (`GAMBIT_ENV=production` or the `gambit.web.wsgi` entry).

## R1 Sessions survive a restart; safe cookie
Story: as a beta owner, I stay signed in when Solwise restarts, and my sign-in cookie cannot be read or sent insecurely.
- R1.1 WHEN a signed-in owner's next request reaches a restarted server (same secret key, same sessions file) THE SYSTEM SHALL treat them as signed in, until the idle (12 hours without a request) or absolute (7 days after sign-in) limit (owner, 2026-10-12).
- R1.2 THE SYSTEM SHALL store no session id in the clear and no Supabase access or refresh token on disk.
- R1.3 WHEN the owner signs out THE SYSTEM SHALL delete that session's record, so the old cookie no longer works, also after a restart.
- R1.4 WHEN a password reset succeeds or account data is deleted THE SYSTEM SHALL end every session of that account.
- R1.5 WHEN running in production THE SYSTEM SHALL always send the session cookie with `Secure`, `HttpOnly` and `SameSite=Lax`.
- R1.6 WHEN running locally THE SYSTEM SHALL send `HttpOnly` and `SameSite=Lax`, plus `Secure` when `GAMBIT_TRUST_PROXY` is on (today's behaviour).
- R1.7 WHEN production is asked for with accounts off, or `GAMBIT_ENV` has an unknown value, THE SYSTEM SHALL refuse to start.
- R1.8 WHEN a held upload's check page is opened after a restart THE SYSTEM SHALL show "this check is no longer available, upload the file again" (files are never written to disk).

## R2 Upload rate limits per account
Story: as the operator, I can stop one account from flooding the server with uploads.
- R2.1 WHEN an account has made 20 upload attempts (P&L and sales together) in the last 60 minutes, or 60 in the last 24 hours, THE SYSTEM SHALL refuse the next one before reading the file, with HTTP 429 and a `Retry-After` header.
- R2.2 The refusal SHALL say which limit was reached, roughly when uploading works again, and that nothing was saved.
- R2.3 Every upload POST that passes sign-in, same-origin and CSRF checks SHALL count, including refused files.
- R2.4 One account's count SHALL never affect another account.

## R3 One owner's data is never visible to another
Story: as a beta owner, nothing I upload, save or research can be seen by another account.
- R3.1 THE SYSTEM SHALL keep every private store and cache keyed by the signed-in account (design D7 table).
- R3.2 WHEN account B asks for any of account A's report, sales upload, held check, AI explanation, research or Deep Research id THE SYSTEM SHALL answer as if it does not exist (404 or the "not available" page).
- R3.3 Shared stores (business listings, website and discovery files, geocoding cache) SHALL hold no account id, email or uploaded content, and SHALL get no new rows from any route while search is paused.

## R4 No paid call without a cap
Story: as the operator, no click can spend money without a hard limit.
- R4.1 WHILE `SEARCH_PAUSED` is on THE SYSTEM SHALL refuse website research, website checks, Deep Research and the owner-flow map search, with a "paused" page and no fetch, model call or ledger row.
- R4.2 Every Groq request any route can make SHALL be reserved in the AI ledger, for the signed-in account, before it is sent.
- R4.3 A test SHALL fail if `SEARCH_PAUSED` is turned off while website research is still unmetered.

## R5 Account data deletion
Story: as a beta owner, one button deletes everything Solwise keeps about my use of it.
- R5.1 The Account page SHALL offer "Delete my data", leading to a confirmation page that lists what will be deleted and needs a ticked box.
- R5.2 WHEN confirmed THE SYSTEM SHALL delete, for that account only: saved P&L reports and workspaces, sales uploads, lines and customer names, AI explanations, website research and Deep Research reports, the held upload, in-memory notices, and all its sessions.
- R5.3 THE SYSTEM SHALL keep AI cost rows (no content) so spend limits cannot be reset by deleting, and SHALL say so.
- R5.4 Tests SHALL prove that after deletion no record of the account remains in any store except cost rows, and that synthetic marker text is absent from every database file's bytes (and any journal file).
- R5.5 WHEN a step fails THE SYSTEM SHALL stop, say deletion did not finish, keep the owner signed in, and finish the job on the next press.
- R5.6 The page SHALL say the sign-in account itself (email, password at Supabase) is not deleted here, and how to have it removed.

## R6 Privacy page
Story: as a beta owner, I can read in plain words what Solwise keeps and sends.
- R6.1 `/privacy` SHALL be public and state: what is stored, where, for how long, what goes to Groq (and what never does), what Supabase holds, cookies, and how to delete.
- R6.2 The public footer and the signed-in footer SHALL link to it.

## R7 Hosting prep (no deploy)
- R7.1 `docs/hosting.md` SHALL hold a production settings checklist and every environment variable's name and purpose, never a value.
- R7.2 A test SHALL fail if an environment variable read in `src/` is missing from that list.
- R7.3 A test SHALL fail if a secret-looking value (Groq key, JWT, private key, Supabase secret key) or the value of a secret env var set on the test machine appears in any project file; it SHALL never print the value.
- R7.4 Nothing is deployed; no WSGI server dependency is added.

## Out of scope
Deploying, a WSGI server (new dependency), HTTPS and disks; owner-scoping `gambit.db` (needs a migration, M7); metering
website research (M1.5B, before search returns); deleting the Supabase account from Solwise (needs a service-role key);
multi-process hosting; Clover/Xero layouts; any change to `books`, `books_import`, `books_store`.

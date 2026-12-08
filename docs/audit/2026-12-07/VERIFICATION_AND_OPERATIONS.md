# Verification and operations (2026-12-07)

## 1. Setup and verification commands

```powershell
python run.py                                   # local app on 127.0.0.1:5000 (data under %LOCALAPPDATA%\Gambit)
python -m pytest -q                             # whole suite, serial (20+ minutes)
python "C:\Users\ajorg\Solwise V4\.agents\tasks\solwise-ui-revamp\run_shards.py" <out_dir> 6   # 6 parallel shards
python -m pytest -q tests/test_auth.py tests/test_outreach_runs.py tests/test_messaging_email.py tests/test_messaging_outbox.py tests/test_outreach_pro_places.py tests/test_logging_setup.py   # this audit's tests
```

No linter, type checker or build step is configured in the repository (`pyproject.toml` has pytest only; no CI).

## 2. Baseline and final results

| Run | Tree | Result | Wall time |
|---|---|---|---|
| Baseline | `origin/main` `25c2829` (clean worktree) | **7,403 passed, 0 failed, 1 skipped** | 17 min (6 shards; the machine was also running review agents) |
| After fixes | `audit/2026-12-07-fixes` | **7,418 passed, 1 failed, 1 skipped** (7,404 before + 16 new tests = 7,420; the 1 failure is the pre-existing evening test below) | 13 min |

Shard logs: `%TEMP%\claude\s\921627873245\scratchpad\baseline\` and `...\after\` (session scratch, not kept).
Pre-existing failures: `tests/test_ui_calendar.py::test_calendar_groups_today_tomorrow_later` fails in the evening on
**both** trees (re-run on unmodified `25c2829` at 22:05 Pacific: fails). It builds appointment times from UTC "now", so
after about 4 pm Pacific its "Tomorrow" group is empty. It passed in the baseline run only because that ran in the
afternoon. Already recorded in `03 Status.md` (2026-11-27). Test-only; not fixed here. The skip is pre-existing.

New tests (all fail on `25c2829`, pass on the fix branch; failures shown before each fix was written):

| Test | Reproduces |
|---|---|
| `test_auth.py::test_safe_redirect_only_allows_local_paths[/\t/evil.test …]` (+ `\n`, `\r`, `\x7f`) | F1 open redirect |
| `test_outreach_runs.py::test_crash_before_the_main_loop_still_ends_the_run` | F2: area lookup error left the run `running`, and the next `create_run` raised `RunActive` |
| `test_outreach_runs.py::test_crash_while_saving_the_result_still_ends_the_run` | F2: the final save fails once |
| `test_messaging_email.py::test_email_that_went_out_is_sent_even_if_bookkeeping_write_fails` | F3: the row stayed `sending` after SES accepted |
| `test_messaging_outbox.py::test_sms_finder_ignores_an_identical_text_sent_earlier_that_day` | F4 |
| `test_messaging_outbox.py::test_sms_finder_ignores_a_sid_another_message_already_has` | F4 |
| `test_messaging_outbox.py::test_sms_finder_still_finds_the_text_sent_after_the_claim` | F4: guards against over-correcting (passed before and after) |
| `test_messaging_outbox.py::test_worker_beats_between_tick_jobs` | F5: the heartbeat stayed at 18:00 after a 3-minute job |
| `test_logging_setup.py` (3) | F6 |
| `test_outreach_pro_places.py::test_app_wide_daily_limit_across_owners`, `..._from_env` | F7 |

## 3. End-to-end workflows exercised

Through the existing suite, with provider fakes (Twilio, SES, Claude, Stripe and Google are all faked; no network):
sign-up and sign-in flows, agency CRM, inbox send/receive, outbox claim/send/recover, automations, agents and their
reply turns, Sol replies, outreach runs (demo fixtures), booking, forms, chat, invoices and Stripe hooks, financial
uploads, backups. **Not exercised live in this audit:** any real provider call, any page on solwise.org, any paid AI call.
The owner's own notes record live checks up to 2026-12-08 05:30 UTC (email agent reply, hand over and alert); those were
not repeated.

In-process smoke (Flask test client, throwaway data folder in the session scratchpad, all provider variables removed,
no network), accounts off: `/healthz`, `/`, `/pricing`, `/about`, `/privacy` return 200; `/login`, `/signup`, `/agency`,
`/work/outreach` return 404 as designed when accounts are off. `safe_redirect("/	/evil.test")` returns the target
unchanged on `25c2829` and `/account` on the fix branch.

## 4. Performance

Same script, 40 requests per route, both trees, one after the other:

| Route | `25c2829` median / p95 | fix branch median / p95 |
|---|---|---|
| `/healthz` | 1.0 / 2.0 ms | 1.0 / 1.8 ms |
| `/` | 0.9 / 1.7 ms | 0.9 / 1.3 ms |
| `/pricing` | 1.0 / 1.4 ms | 1.0 / 1.5 ms |
| `/privacy` | 0.8 / 1.2 ms | 0.8 / 1.4 ms |

These are in-process timings on a busy laptop. They show that public pages render without errors and the fixes add no
measurable cost to them. They are **not** production latency, and they make no capacity claim. Not measured: AI first
token and completion latency (needs paid calls), query counts, queue delay on the live worker, production error rates.

## 5. Deployment, migration and rollback (for the fixes, when approved)

No schema change and no new dependency, so there is no migration. Following the project's release routine (`03 Status.md`):

1. Merge `audit/2026-12-07-fixes` into `main` through a PR, after re-running the suite on the merge.
2. On the server, back up first: `sudo docker compose exec -T app python -m gambit.backup create --keep 14`.
3. Deploy as usual (`git pull` in `/opt/solwise`, then `sudo docker compose up -d --build` in `/opt/solwise/deploy`).
4. Optional settings in `/opt/solwise/deploy/.env`: `GAMBIT_GOOGLE_PLACES_APP_DAILY` (default 150), `GAMBIT_LOG_LEVEL`
   (default INFO).
5. Check: `/healthz` 200, `/`, `/login`, `/signup` 200, and `docker compose logs app --since 10m`. Log lines now begin with a
   timestamp, level and logger name. 0 ERROR lines expected.
6. Rollback: redeploy the previous commit (`25c2829`). No data was changed, so the backup is only a precaution.

Expected log volume change: INFO lines now reach the container log, about 33 call sites, mostly per run or per failure.
The `local` log driver keeps 3 × 10 MB.

## 6. Operations readiness

| Area | State | Evidence | Gap |
|---|---|---|---|
| Health check | `/healthz`: main DB `SELECT 1` plus a worker heartbeat (live messaging only); Docker HEALTHCHECK every 30 s | `web/public_routes.py:31-32`, `Dockerfile` | Does not notice tick jobs failing every tick, dead outreach threads or crm.db problems (F16) |
| Logs | Timestamped and leveled after this audit; no PII in logger calls (reviewed) | F6 | No request or job correlation ids; some handlers log only the exception type |
| Error reporting | Error alerts by email to an agency (`GAMBIT_ERROR_ALERTS_AGENCY`), worker watchdog alerts | `messaging/alerts.py` | No external error tracker; alerts depend on email working |
| Config validation | Half-set AI, auth, integration and deployment settings stop startup | `web/app.py` (`*ConfigurationError`) | The ledger's default caps are silently very low ($20 a month for the app) if unset |
| Graceful shutdown | `stop_grace_period: 30s`; outbox rows in `sending` are recovered by asking the provider; outreach runs marked interrupted at start | `compose.yml`, `outbox.py`, `runs.py:recover` | Emails can't be checked with SES (F9) |
| Backups | Nightly SQLite backup API + `integrity_check`, keep 14; `ops_check` after; nightly encrypted, restore-checked export to S3 (90-day lifecycle); Lightsail daily snapshots | `backup.py`, `deploy/*.cron`, `03 Status.md` | **No restore of a real backup from S3 onto a fresh server has been recorded.** The export's own restore check is not a disaster-recovery drill |
| Migrations | Forward-only, per store, at open; backup before every deploy is the rollback | brain rules | Rollback of a schema change means restoring the backup (data written after it is lost) |
| Monitoring | None outside the app (no uptime probe, no metrics) | — | An external uptime check on `https://solwise.org/healthz` would catch a dead tunnel, which the app cannot report itself |

Passing tests do not show that production is healthy. A configured backup does not show that recovery works.

## 7. Recommended next checks (need the owner)

1. Read-only server check: deployed commit, live AI caps, ledger and Places aggregates (COST_AUDIT §6).
2. A restore drill: download last night's `.enc` from S3, decrypt and restore on a scratch machine, then open the app on it.
3. An external uptime probe on `/healthz`.

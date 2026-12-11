# Shared Sending Domain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A client with no verified email domain of its own sends right away from the agency's shared domain
(`send.solwise.org`), capped at 200 a day. The client's own verified domain always wins once it exists.

**Architecture:** One new choice point, `email_send.sender_for(conn, client_id)`, decides the From address (the
client's own verified domain, else the agency's verified shared domain, else none). `channel_ready` and `send_row`
both use it. The outbox holds shared sends past the daily cap until the next UTC day and marks each shared send
`via = 'shared'`. A new module `messaging/shared_domain.py` creates and checks the SES identity. A new admin command
runs it.

**Tech Stack:** Python 3.13, SQLite (`crm.db` v17 to v18), Flask/Jinja, Amazon SES v2 via the existing `AwsApi`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-shared-sending-domain-design.md`

## Global Constraints

- Shared domain on live: `send.solwise.org`. Never send client email from `solwise.org` itself.
- From address on the shared domain: `"<client name>" <<slug>-<client id>@<shared domain>>`. Slug: lowercase letters,
  digits and hyphens, at most 30 characters, `client` when the name gives nothing usable.
- Daily cap: `SHARED_DAILY_CAP = 200` emails per client per UTC day from the shared domain. Own domain: no cap.
- Held-over-cap reason, exact: `shared sending limit reached for today (200); add your own domain to send more`
- Page line, exact: `Emails go out now as {name} <{address}>. Add your own domain for better delivery.`
- Empty `shared_domain`, or one not verified, means today's behaviour, with the reason "email domain not verified".
- Reply-To, the postal address footer and List-Unsubscribe are unchanged.
- Never commit, push or deploy without the owner's OK (project rule). The "Commit" steps below are run only after
  the owner says yes.

## Review Focus

1. A client verifies its own domain while shared emails are queued: the next send uses the own domain, without the cap (Task 3 test).
2. A client name with no letters or digits, such as "(((" or emoji: the address is `client-<id>@…` (Task 2 test).
3. The shared domain is set but still pending: sends stay blocked with "email domain not verified" (Task 3 test).
4. Two clients with the same name: their From addresses differ by id (Task 2 test).
5. The 201st email of a day is held, not cancelled, and goes out the next UTC day. Earlier days' sends don't count (Task 3 test).

---

### Task 1: Schema v18 (shared domain settings and outbox `via`)

**Files:**
- Modify: `src/gambit/crm/store.py` (`SCHEMA_VERSION`, the `agency_messaging` and `outbox` CREATE statements, a
  `_V18_COLUMNS` tuple, a `TABLES_V17 = TABLES` alias and the `version == 17` upgrade step after the v17 one at ~line 1222)
- Test: `tests/test_shared_sending_domain.py` (new)

**Interfaces:**
- Produces: columns `agency_messaging.shared_domain TEXT NOT NULL DEFAULT ''`,
  `agency_messaging.shared_status TEXT NOT NULL DEFAULT ''` ('' / 'pending' / 'verified' / 'failed'),
  `agency_messaging.shared_records TEXT NOT NULL DEFAULT '[]'`, `outbox.via TEXT NOT NULL DEFAULT ''` ('' or 'shared').

- [ ] **Step 1: Write the failing tests** `test_new_store_has_v18_columns` (a fresh `CrmStore` reports
  `PRAGMA user_version == 18`, and all four columns exist) and `test_v17_file_upgrades_to_v18` (build a v17 file the
  way the existing upgrade tests in `tests/test_messaging_store.py` build older versions, open it, and assert version 18 and the
  four columns with their defaults on an existing `agency_messaging` row).
- [ ] **Step 2: Run** `python -m pytest -q tests/test_shared_sending_domain.py`. Expected: 2 failed.
- [ ] **Step 3: Implement.** Use `SCHEMA_VERSION = 18`. Add the columns to the CREATE statements. Add the upgrade step using the
  `_V15_COLUMNS` pattern (add each column only if missing, then `PRAGMA user_version = 18`).
- [ ] **Step 4: Run** the new tests and `python -m pytest -q tests/test_messaging_store.py tests/test_crm_store.py`
  (or the store tests that exist). Expected: all pass.
- [ ] **Step 5: Commit (after the owner's OK)** `feat: crm.db v18 shared sending domain columns`

### Task 2: Shared domain module and From address choice

**Files:**
- Create: `src/gambit/messaging/shared_domain.py`
- Modify: `src/gambit/messaging/email_send.py`
- Test: `tests/test_shared_sending_domain.py`

**Interfaces:**
- Consumes: Task 1 columns. `AwsApi.create_identity/get_identity/put_mail_from`, `email_domains.records_for`.
- Produces:
  - `shared_domain.local_part(client_name: str, client_id: int) -> str`
  - `shared_domain.setup(aws: Any, crm: CrmService, agency_id: int, domain: str) -> list[dict[str, str]]`: validates
    with `email_domains._DOMAIN`. It calls `create_identity(domain)` and `put_mail_from(domain, f"mail.{domain}")`, then stores
    `shared_domain`, `shared_status = 'pending'` and `shared_records` (via `records_for` with the DKIM tokens). Returns the records.
  - `shared_domain.check(aws: Any, crm: CrmService, agency_id: int) -> str`: the same status mapping as
    `email_domains.check`. Stores `shared_status`. Raises `NotFound` when no shared domain is set.
  - `email_send.Sender` (NamedTuple: `from_name: str`, `address: str`, `shared: bool`)
  - `email_send.sender_for(conn: sqlite3.Connection, client_id: int) -> Sender | None`: own verified `email_domains`
    row first (`from_name or client name`, `local_part@domain`, `shared=False`). Otherwise the client's agency
    `agency_messaging` row with `shared_status = 'verified'` and a non-empty `shared_domain`
    (`client name`, `local_part(name, id)@shared_domain`, `shared=True`). Otherwise `None`.

- [ ] **Step 1: Write the failing tests:**
  - `test_local_part_rules`: `local_part("Lyre Test (agent test)", 3) == "lyre-test-agent-test-3"`,
    `local_part("(((", 7) == "client-7"`, `local_part("Ünïcode Plumbing & Co", 9) == "unicode-plumbing-co-9"` (accents dropped by NFKD),
    `len(local_part("x" * 80, 12)) == 33`, and two clients both named "Valley Plumbing" (ids 1 and 2) get different results.
  - `test_setup_stores_pending_and_records`: uses the fake AWS from the `w` fixture pattern in
    `tests/test_messaging_email.py`. `setup(...)` returns a DKIM CNAME `tok1._domainkey.send.solwise.example` and the MX
    `mail.send.solwise.example`, and the row has `shared_status == 'pending'`. A bad domain raises `Invalid`.
  - `test_sender_for_prefers_own_domain`: with no domain anywhere it returns `None`. With the shared domain verified
    (set `shared_status='verified'` directly) it returns `Sender("Valley Plumbing", "valley-plumbing-<id>@send.solwise.example", True)`.
    After the client's own domain is verified it returns the own address with `shared=False`.
  - `test_sender_for_ignores_pending_shared`: shared domain set but `shared_status='pending'` gives `None`.
- [ ] **Step 2: Run** `python -m pytest -q tests/test_shared_sending_domain.py`. Expected: the 4 new tests fail.
- [ ] **Step 3: Implement** the functions above. For `local_part`: NFKD-normalise, keep ASCII, lowercase, replace runs of
  non `[a-z0-9]` with `-`, strip `-`, cut to 30, strip `-` again, `client` when empty, then `f"{slug}-{client_id}"`.
- [ ] **Step 4: Run** the file. Expected: all pass.
- [ ] **Step 5: Commit (after the owner's OK)** `feat: shared sending domain setup and From choice`

### Task 3: Sending through the shared domain, the daily cap and `via`

**Files:**
- Modify: `src/gambit/messaging/service.py` (`channel_ready`, email branch)
- Modify: `src/gambit/messaging/email_send.py` (`send_row` uses `sender_for`)
- Modify: `src/gambit/messaging/outbox.py` (cap check and `via` in the claim transaction, after `send_problem` passes)
- Test: `tests/test_shared_sending_domain.py`

**Interfaces:**
- Consumes: `email_send.sender_for`, `Sender`.
- Produces: `email_send.SHARED_DAILY_CAP = 200`, `email_send.SHARED_CAP_REASON` (exact text from Global Constraints),
  `email_send.shared_sent_today(conn, client_id: int, day: str) -> int`. It counts `outbox` rows with `channel='email'`,
  `via='shared'`, `status IN ('sending','sent')` and `claimed_at` starting with `day` (`YYYY-MM-DD`, UTC).

- [ ] **Step 1: Write the failing tests** (Worker ticks as in `test_message_has_reply_to_token_footer_and_list_unsubscribe`):
  - `test_shared_send_goes_out`: shared verified, no own domain. `w.msg.queue(... channel="email" ...)` then a tick gives a
    `From` of `Valley Plumbing <valley-plumbing-<id>@send.solwise.example>`. Reply-To still ends with `@reply.solwise.example`.
    The footer still has the postal address. The outbox row has `via == 'shared'`.
  - `test_pending_shared_still_blocks`: shared `pending`, so `queue` raises `Invalid` with "email domain not verified".
  - `test_own_domain_wins_mid_queue`: queue on shared, verify the own domain before the tick. The mail is From `hello@valleyplumbing.example` and `via == ''`.
  - `test_cap_holds_201st_until_next_day`: insert 200 `sent` shared outbox rows claimed today. Queue one more and tick.
    The row is `queued`, `error == SHARED_CAP_REASON`, `send_after` is the next UTC midnight, and nothing was sent.
    Advance the clock a day and tick: it is sent. Rows claimed yesterday don't count toward today.
  - `test_own_domain_has_no_cap`: 200 sent rows with `via=''` don't hold an own-domain send.
- [ ] **Step 2: Run.** Expected: the 5 new tests fail.
- [ ] **Step 3: Implement.** In `channel_ready`, email: `email_send.sender_for(conn, client_id) is not None`. In
  `send_row`: use `sender_for` for From and the from name, and keep everything else. In the outbox claim transaction, for
  `kind == 'message'` and `channel == 'email'`: call `sender_for`. If it's shared and `shared_sent_today(...) >= SHARED_DAILY_CAP`,
  set the row to `queued` with `claimed_at = ''`, `send_after` = the next UTC midnight (with `stamp(...)`) and `error = SHARED_CAP_REASON`, then return.
  If it's shared, set `via = 'shared'` on the row before sending.
- [ ] **Step 4: Run** the new tests plus `python -m pytest -q tests/test_messaging_email.py tests/test_messaging_outbox.py
  tests/test_phase2_messaging_sends.py`. Expected: all pass.
- [ ] **Step 5: Commit (after the owner's OK)** `feat: send from the shared domain with a daily cap`

### Task 4: Phone and email page line

**Files:**
- Modify: `src/gambit/web/messaging_routes.py` (~line 174: pass `shared_sender`)
- Modify: `src/gambit/web/templates/agency/messaging.html` (step 5 section)
- Test: `tests/test_shared_sending_domain.py`

**Interfaces:**
- Consumes: `email_send.sender_for`.

- [ ] **Step 1: Write the failing tests** `test_page_shows_shared_line` (shared verified and no own domain: the GET of
  `/agency/c/<id>/messaging` shows `Emails go out now as Valley Plumbing <valley-plumbing-<id>@send.solwise.example>. Add your own domain for better delivery.`
  and still shows the "Set up email" form) and `test_page_hides_shared_line_with_own_domain` (own domain verified: the line is absent).
  Use the web client pattern from `tests/test_messaging_web.py`.
- [ ] **Step 2: Run.** Expected: 2 fail.
- [ ] **Step 3: Implement.** Pass `shared_sender = sender_for(...)` only when it is `shared`. Render the exact line at the top of
  the step 5 card, escaped as the existing line is.
- [ ] **Step 4: Run** the new tests and `python -m pytest -q tests/test_messaging_web.py tests/test_a11y_scan.py`. Expected: pass.
- [ ] **Step 5: Commit (after the owner's OK)** `feat: show the shared sending address on the messaging page`

### Task 5: Admin command `shared-domain`

**Files:**
- Modify: `src/gambit/crm/admin.py` (a new subparser and a branch in `main`)
- Test: `tests/test_shared_sending_domain.py`

**Interfaces:**
- Consumes: `shared_domain.setup`, `shared_domain.check`. The AWS client comes from
  `MessagingRuntime(MessagingConfig.from_env(os.environ), svc, start_worker=False).providers(agency).aws`.

- [ ] **Step 1: Write the failing test** `test_admin_shared_domain_prints_records_then_status`.
  `main(["shared-domain", "--agency", "<a>", "--domain", "send.solwise.example"])` in demo mode prints each record as
  `TYPE name value` lines and returns 0. Then `main(["shared-domain", "--agency", "<a>"])` prints `Shared domain send.solwise.example: pending`
  and returns 0. With no domain ever set, it prints an error to stderr and returns 1. Set env as the existing admin tests do (look in
  `tests/` for `admin.main(` callers and copy how they point at the store and set the integrations key).
- [ ] **Step 2: Run.** Expected: it fails.
- [ ] **Step 3: Implement.** `--domain` given: run `setup` and print the records. Not given: run `check` and print the status line.
- [ ] **Step 4: Run** the test and the existing admin tests. Expected: pass.
- [ ] **Step 5: Commit (after the owner's OK)** `feat: admin shared-domain command`

### Task 6: Full check and notes

- [ ] **Step 1: Run** `python -m pytest -q` (the full suite, in the background, since it's long). Expected: no new failures
  compared with main.
- [ ] **Step 2: Update** `docs/brain/03 Status.md` (what was built, not deployed, the rollout steps from the spec) and
  `docs/brain/02 Decisions.md` (2026-12-07: shared sending domain as a subdomain of solwise.org, owner's pick; 200 a day per client; own
  domain always wins), each under 10 lines.
- [ ] **Step 3:** Ask the owner before committing, pushing, deploying, or running the live admin command and adding DNS.

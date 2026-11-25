# Agency and client accounts + CRM (project 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An Agency area in Solwise where agency members (and, through one service layer, AI agents) manage client accounts, their contacts, tags, custom fields, notes, consent, the 5-phase checklist and templates, with every change logged.

**Architecture:** New package `src/gambit/crm/` with a SQLite store (`crm.db`), a pure permission module, and a service layer that every caller (pages, admin command, tests, future agents) goes through. Each service call takes an `Actor`, checks permission, does the work and writes `activity` rows in one transaction. New Flask routes under `/agency` in `web/agency_routes.py`, registered like `web/outreach_routes.py`.

**Tech Stack:** Python 3.13, Flask 3.1.3, sqlite3 (stdlib), csv (stdlib), Jinja templates, pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-22-crm-foundation-design.md` (read it first; this plan does not repeat its tables or rules).

## Global Constraints

- No new dependencies. Stdlib only inside `src/gambit/crm/`.
- `crm.db` beside the other databases; `GAMBIT_CRM_DB_PATH` overrides. `PRAGMA user_version = 1`. On open: `journal_mode = WAL`, `busy_timeout = 15000`, `secure_delete = ON`, `foreign_keys = ON`. A file with another version or missing tables raises `CrmStoreError` and is not changed.
- Every query below `agencies` filters by `agency_id`. Not-yours and missing raise the same `NotFound`; routes turn it into 404.
- Contact details never go to logs, error pages or any outside service. `log.*` calls in `crm/` and `agency_routes.py` name ids and counts only.
- All `/agency*` endpoints go in `PRIVATE_ENDPOINTS` and in the billing `EXEMPT_ENDPOINTS` (members are not behind the paywall). POSTs: `require_same_origin()` then `check_csrf()`. Responses `Cache-Control: no-store`.
- Accounts off (`state.auth_on` false): every `/agency*` route 404s and the nav item is hidden.
- Nothing in project 1 calls an outside service.
- Phases: working `free_week`, `get_found`, `never_lose`, `ai_calls_chat`, `retainer`; holding `prospect`, `paused`, `ended`.
- Agent bulk threshold: more than **25** contacts. Approval expiry: **7 days**. Import cap: **10,000** rows. List page size: **50**.
- Tests: pytest only, every store at a `tmp_path` file (conftest refuses the real data folder). Run with `python -m pytest -q`.
- **Do not commit.** The owner reviews before any commit (standing instruction). Each task ends with the suite green and changes left uncommitted; the "Commit" step is replaced by "Stage nothing; report the task done".
- Owner copy rule: less text, more direction. No dashes (" - ", "—") in page copy (the outreach text rules check this; follow the same style).

## Review Focus

1. **CSV files from real tools**: Excel's UTF-8 BOM, Windows-1252 bytes, a header row with odd spacing/case, duplicate rows inside the same file, phones like `(559) 555-0101`, `559.555.0101 x23`, `+1 559 555 0101`. Expect: BOM stripped, cp1252 decoded when UTF-8 fails, headers matched case- and space-insensitively, in-file duplicates merged and shown in the preview, extension kept with `phone_ok = 0`. Tests in Task 8.
2. **CSV export opened in Excel**: a value starting with `=`, `+`, `-`, `@` must be written with a leading `'` so it is not run as a formula. Test in Task 8.
3. **An approval whose target changed**: an agent's queued bulk update or opt-in where a contact was deleted or archived before a member approves. Expect: approving applies to what still exists, skips the rest, and the decision note says how many were skipped; never an error page. Test in Task 6.
4. **A member losing access mid-session**: the switcher remembers a client the member can no longer see (removed, limited, client archived). Expect: `/agency` shows the list instead of a 404 loop, and the remembered client is cleared. Test in Task 10.
5. **Same email or phone typed differently**: `Ann@X.com ` vs `ann@x.com`, `559-555-0101` vs `+15595550101` on create/update. Expect: one contact; the second save is refused with "A contact with this email/phone already exists" and a link to it. Test in Task 4.

---

### Task 1: The `crm.db` store

**Files:**
- Create: `src/gambit/crm/__init__.py`, `src/gambit/crm/store.py`
- Test: `tests/test_crm_store.py`

**Interfaces:**
- Produces: `CrmStore(path: str | os.PathLike | None = None, *, clock: Callable[[], str] = utc_now_text)`; `CrmStore.connect() -> sqlite3.Connection` (row factory `sqlite3.Row`, `isolation_level=None`, pragmas above); `CrmStore.clock() -> str`; `CrmStoreError(Exception)`; constants `DB_FILENAME = "crm.db"`, `DB_PATH_ENV_VAR = "GAMBIT_CRM_DB_PATH"`, `SCHEMA_VERSION = 1`, `TABLES` (tuple of the 16 table names below).
- Tables exactly as the spec's "Data" section, with the builder-check columns: `agencies, members, member_clients, agent_clients, client_accounts, checklist_items, contacts, tags, contact_tags, custom_fields, field_values, notes, consents, templates, agents, activity, approvals` (the spec's `contacts` also has `phone_ok INTEGER NOT NULL DEFAULT 1`). CHECK constraints for every enum (`kind`, `role`, `phase`, `type`, `channel`, `status`). Unique indexes: `members(agency_id, email)`; `contacts(client_id, email) WHERE email <> ''`; `contacts(client_id, phone) WHERE phone_ok = 1 AND phone <> ''`; `tags(client_id, lower(name))`; `custom_fields(client_id, key)`. Activity indexes per the spec.

- [ ] **Step 1: Write failing tests** in `tests/test_crm_store.py`:
  - `test_new_file_gets_schema_v1`: `CrmStore(tmp_path/"crm.db")`; `PRAGMA user_version` == 1; every name in `TABLES` exists; `PRAGMA journal_mode` == `"wal"`.
  - `test_reopen_keeps_data`: insert an agency row, reopen, row still there.
  - `test_foreign_file_refused_unchanged`: a file with `CREATE TABLE x(a)` and `user_version = 7`; `CrmStore(path)` raises `CrmStoreError`; file bytes unchanged.
  - `test_env_var_path`: `monkeypatch.setenv("GAMBIT_CRM_DB_PATH", str(tmp_path/"a.db"))`; `CrmStore().path` ends with `a.db`.
  - `test_enum_checks`: inserting `client_accounts.phase = "build"` raises `sqlite3.IntegrityError`.
- [ ] **Step 2:** `python -m pytest tests/test_crm_store.py -q` → fails (module missing).
- [ ] **Step 3:** Implement `store.py`, following `outreach/store.py` (path resolution via `gambit.db.connection.resolve_db_path/default_db_path`, schema created inside one `BEGIN … COMMIT` when the file is empty).
- [ ] **Step 4:** Tests pass; full suite `python -m pytest -q` still green.
- [ ] **Step 5:** Stage nothing; report the task done.

### Task 2: Actors and permissions (pure)

**Files:**
- Create: `src/gambit/crm/access.py`
- Test: `tests/test_crm_access.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Actor: kind: Literal["user", "agent"]; id: str` with `Actor.user(id)`, `Actor.agent(id)`, `str(actor)` → `"user:<id>"` / `"agent:<id>"`.
  - `ACTIONS: frozenset[str]`: the spec's catalog with `tag.*` expanded to `tag.create, tag.update, tag.delete, tag.assign` and `field.*` to `field.create, field.update, field.delete, field.set_value`; plus `member.manage`, `agent.manage`, `approval.decide`, `activity.read`.
  - `ROLE_ACTIONS: dict[str, frozenset[str]]` for `owner`, `admin`, `staff`, `client` (`client` = empty set for now), exactly the spec's role matrix. `admin` = owner minus nothing at action level (the "cannot change the owner" rule is checked in the service).
  - `AGENT_NEVER = frozenset({"client.delete", "contact.delete", "contact.export", "member.manage", "agent.manage", "approval.decide"})`.
  - `def needs_approval(action: str, *, count: int = 1, consent_status: str | None = None) -> bool` → True for `contact.import`, `client.archive`, `consent.record` with `opted_in`, and any action with `count > 25`.
  - `def decide(role_or_agent: str | frozenset[str], action: str, *, is_agent: bool, count: int = 1, consent_status: str | None = None) -> Literal["allow", "queue", "deny"]`. Members: allow if in their role set, else deny. Agents: deny if in `AGENT_NEVER` or not in their allowed set; queue if `needs_approval`; else allow.

- [ ] **Step 1: Write failing tests:** parametrized `test_role_matrix` over every (role, action) pair against a literal expected table copied from the spec (staff allowed: `client.update, client.set_phase, checklist.update, contact.create, contact.update, contact.archive, contact.bulk_update, contact.import, tag.*, field.*, note.create, consent.record, template.apply, activity.read`); `test_agent_never_even_if_listed` (`contact.delete` in allowed set → `"deny"`); `test_agent_bulk_26_queues_25_allows`; `test_agent_opt_in_queues_opt_out_allows`; `test_agent_import_queues`.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement `access.py` (no I/O).
- [ ] **Step 4:** Tests pass.
- [ ] **Step 5:** Report done.

### Task 3: Service core: agencies, members, client accounts, phases, checklist, activity

**Files:**
- Create: `src/gambit/crm/service.py`, `src/gambit/crm/phases.py`
- Test: `tests/test_crm_service_core.py`

**Interfaces:**
- Consumes: `CrmStore`, `Actor`, `decide`.
- Produces (all in `service.py`, class `CrmService(store: CrmStore)`):
  - Errors: `NotFound(Exception)`, `Forbidden(Exception)` (routes map both to 404), `Invalid(Exception)` with a user-facing message, `Queued(Exception)` carrying `approval_id: int`.
  - `create_agency(name: str, owner_email: str, kind: str = "agency") -> int` (admin-command only, no actor; seeds the default template, Task 7).
  - `add_member(agency_id: int, email: str, role: str) -> int`; `remove_member(agency_id: int, email: str) -> None` (refuses the last owner with `Invalid`); `limit_member(agency_id: int, email: str, client_ids: list[int]) -> None` (empty list = all).
  - `memberships_for(user_id: str, email: str, email_confirmed: bool) -> list[dict]`: claims unclaimed rows whose email matches (lowercased) when `email_confirmed`, sets `user_id` and `joined_at`, returns `[{agency_id, agency_name, role}]`.
  - `visible_clients(actor: Actor, agency_id: int, *, include_archived: bool = False) -> list[dict]` with `contact_count`, `open_items`, `days_in_phase`.
  - `create_client(actor, agency_id, *, name, website="", phone="", address="", timezone="America/Los_Angeles", phase="prospect", template_id: int | None = None) -> int`.
  - `get_client(actor, agency_id, client_id) -> dict`; `update_client(actor, agency_id, client_id, **fields) -> None`; `set_phase(actor, agency_id, client_id, phase: str) -> None` (sets `phase_started_at`); `archive_client(...)`; `delete_client(actor, agency_id, client_id, confirm_name: str)` (`Invalid` unless `confirm_name` equals the name).
  - `checklist(actor, agency_id, client_id) -> dict[str, list[dict]]` keyed by working phase in order; `set_item_done(actor, agency_id, client_id, item_id: int, done: bool) -> None`.
  - `activity(actor, agency_id, *, client_id=None, actor_filter=None, action=None, limit=100) -> list[dict]`.
  - Internal helper used by every later task: `_run(actor, agency_id, action, *, client_id=None, count=1, consent_status=None, payload=None, apply: Callable[[sqlite3.Connection, str], T]) -> T` — resolves the actor's role or agent record (+ client limits), calls `decide`, on `"queue"` inserts an `approvals` row and raises `Queued`, on `"deny"` raises `Forbidden`, on `"allow"` opens `BEGIN IMMEDIATE`, calls `apply(conn, batch_id)`, commits. `apply` writes activity through `_log(conn, *, agency_id, client_id, batch_id, actor, action, target_type, target_id, summary, changes: dict | None)`.
- `phases.py`: `WORKING = ("free_week", "get_found", "never_lose", "ai_calls_chat", "retainer")`, `HOLDING = ("prospect", "paused", "ended")`, `LABELS: dict[str, str]` ("Free week", "Get found and booked", "Never lose a lead", "AI on calls and chat", "Monthly retainer", "Prospect", "Paused", "Ended").

- [ ] **Step 1: Write failing tests:**
  - `test_other_agency_client_is_not_found`: two agencies; owner of A calling `get_client` for B's client raises `NotFound`; same for `update_client`, `set_phase`, `checklist`.
  - `test_limited_staff_sees_only_their_clients`: `limit_member(..., [c1])`; `visible_clients` returns only c1; `get_client(c2)` raises `NotFound`.
  - `test_staff_cannot_create_or_delete_client` (`Forbidden`).
  - `test_last_owner_cannot_be_removed`.
  - `test_membership_claimed_on_confirmed_email_only`: unconfirmed → `[]`, `user_id` still empty; confirmed with `ANN@x.com` → claimed.
  - `test_every_change_logs_one_row`: `create_client`, `update_client`, `set_phase`, `set_item_done` each add exactly one `activity` row with the right `action` and `actor`.
  - `test_delete_client_needs_typed_name`.
  - `test_set_phase_rejects_unknown` (`Invalid` for `"build"`).
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement `phases.py` and the core of `service.py`.
- [ ] **Step 4:** Tests pass.
- [ ] **Step 5:** Report done.

### Task 4: Contacts, tags, custom fields, notes

**Files:**
- Create: `src/gambit/crm/normalize.py`
- Modify: `src/gambit/crm/service.py`
- Test: `tests/test_crm_contacts.py`

**Interfaces:**
- `normalize.py`: `email(value: str) -> str` (trim, lowercase; `Invalid` unless one `@` with a dot after it, or empty); `phone(value: str) -> tuple[str, bool]` → (`"+1XXXXXXXXXX"`, True) for 10 digits, or 11 starting with 1, after stripping punctuation and a trailing extension (`x`, `ext`); otherwise (trimmed original, False).
- `CrmService` adds: `create_contact(actor, agency_id, client_id, *, first_name="", last_name="", company="", email="", phone="", source="manual") -> int` (needs a name, email or phone; duplicate → `Invalid("A contact with this email already exists.")` with `.existing_id`); `get_contact(...) -> dict` (with tags, field values, current consent per channel, consent history, notes, activity); `update_contact(actor, agency_id, client_id, contact_id, **fields)`; `archive_contact(...)`; `delete_contact(...)` (removes contact, tags links, values, notes, consents; sets `summary = "Contact deleted"` and `changes = NULL` on its activity rows); `list_contacts(actor, agency_id, client_id, *, q="", tag_id=None, consent=None, page=1) -> tuple[list[dict], int]` (50 per page, total count; `q` matches name, email, phone digits, company with LIKE); `bulk_update(actor, agency_id, client_id, contact_ids: list[int], *, add_tags=(), remove_tags=(), archive=False) -> int` (count passed to `_run`; one activity row per contact, shared `batch_id`); `create_tag/update_tag/delete_tag`; `create_field(actor, agency_id, client_id, *, key, label, type, choices=())`, `set_field_value(...)` (`Invalid` when the value does not fit the type: number parses as `Decimal`, date `YYYY-MM-DD`, choice in choices, yes_no in `("yes", "no")`); `add_note(...) -> int`.

- [ ] **Step 1: Write failing tests:** `test_phone_normalize` table (`"(559) 555-0101"`→`("+15595550101", True)`, `"559.555.0101 x23"`→`("+15595550101", True)`, `"+1 559 555 0101"`→same, `"+44 20 7946 0958"`→(as typed, False)); `test_duplicate_email_case_and_space` (Review Focus 5); `test_duplicate_phone_formats`; `test_contact_needs_something`; `test_field_value_type_checks`; `test_bulk_update_one_row_per_contact_shared_batch`; `test_delete_contact_leaves_no_details` (after delete, search every text column of every table in `crm.db` for the contact's email and phone: no match); `test_search_by_phone_digits`; `test_page_size_50`.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests pass.
- [ ] **Step 5:** Report done.

### Task 5: Consent history

**Files:**
- Modify: `src/gambit/crm/service.py`
- Test: `tests/test_crm_consent.py`

**Interfaces:**
- `record_consent(actor, agency_id, client_id, contact_id, *, channel: str, status: str, source: str, evidence: str = "") -> None` (`Invalid` for `opted_in` without evidence; passes `consent_status=status` to `_run`); `current_consent(actor, agency_id, client_id, contact_id) -> dict[str, str]` returning all three channels (missing = `"unknown"`).

- [ ] **Step 1: Write failing tests:** `test_latest_row_wins`; `test_no_rows_means_unknown`; `test_opt_in_needs_evidence`; `test_agent_opt_in_is_queued_opt_out_is_immediate`; `test_history_is_append_only` (two records → two rows, nothing updated).
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 6: Agents and approvals

**Files:**
- Create: `src/gambit/crm/agents.py`
- Modify: `src/gambit/crm/service.py`
- Test: `tests/test_crm_agents.py`

**Interfaces:**
- `CrmService`: `register_agent(actor, agency_id, *, name, purpose, allowed_actions: list[str], client_ids: list[int] = ()) -> int` (`Invalid` for unknown actions; `AGENT_NEVER` entries refused); `set_agent_status(actor, agency_id, agent_id, status: Literal["active", "paused"])`; `list_agents(...)`; `pending_approvals(actor, agency_id) -> list[dict]` (expires anything older than 7 days first); `decide_approval(actor, agency_id, approval_id, approve: bool) -> str` (returns the decision note).
- `agents.py`: `DISPATCH: dict[str, Callable[[CrmService, Actor, int, dict], Any]]` mapping each queueable action to the service method, used when an approval is approved. On approve, the call runs **as the approving member** with the original agent recorded in the activity `summary` ("Approved request from agent:<id>"). Missing or archived targets are skipped and counted (Review Focus 3).

- [ ] **Step 1: Write failing tests:** `test_agent_bulk_over_25_queued_then_approved_runs`; `test_rejected_does_nothing`; `test_expired_after_7_days` (inject `clock`); `test_paused_agent_refused_and_logged`; `test_agent_outside_its_clients_not_found`; `test_approve_skips_deleted_contacts` (queue bulk tag on 30, delete 2, approve → note says 2 skipped, 28 tagged); `test_staff_cannot_decide`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 7: Templates and the 5-phase default

**Files:**
- Create: `src/gambit/crm/templates.py`
- Modify: `src/gambit/crm/service.py` (`create_agency` seeds it; `create_client(template_id=…)` applies it)
- Test: `tests/test_crm_templates.py`

**Interfaces:**
- `templates.py`: `DEFAULT_NAME = "AI consulting (5 phases)"`; `DEFAULT_BODY: dict` with `"tags": []`, `"fields": []`, `"checklist": [{"phase", "title", "tool"}, …]`: the 24 items in the spec's "The 5-phase checklist" section, in order, tools as on the owner's board (e.g. `("free_week", "AI receptionist on missed calls", "Retell AI + call forwarding")`, `("never_lose", "Missed-call text-back", "GoHighLevel (needs A2P approval)")`).
- `CrmService`: `create_template_from_client(actor, agency_id, client_id, name) -> int`; `update_template(actor, agency_id, template_id, *, name, body)`; `list_templates(...)`; `apply_template(actor, agency_id, client_id, template_id) -> dict[str, int]` (counts added per kind; adds missing tags by name, fields by key, checklist items by (phase, title); never removes or changes existing).

- [ ] **Step 1: Write failing tests:** `test_new_agency_has_default_template` (24 items, 5 phases, first item title `"AI receptionist on missed calls"`); `test_apply_is_additive_and_idempotent` (second apply returns all zeros); `test_create_from_client_round_trips`; `test_staff_can_apply_cannot_create`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 8: CSV import and export

**Files:**
- Create: `src/gambit/crm/csvio.py`
- Modify: `src/gambit/crm/service.py`
- Test: `tests/test_crm_csv.py`

**Interfaces:**
- `csvio.py`: `read_csv(data: bytes) -> tuple[list[str], list[list[str]]]` (strip UTF-8 BOM; decode UTF-8, fall back to cp1252; sniff `,`/`;`/tab; `Invalid` over 10,000 data rows); `guess_mapping(headers) -> dict[int, str]` (case/space-insensitive: first/first name, last/last name, name → split, email/e-mail, phone/mobile/cell, company/business, tags (`;`-separated), `email consent`/`sms consent` columns, anything else → offered as a custom field); `safe_cell(value: str) -> str` (prefix `'` when it starts with `= + - @`); `write_csv(rows: list[dict], columns: list[str]) -> bytes` (UTF-8 with BOM so Excel opens it).
- `CrmService`: `preview_import(actor, agency_id, client_id, data: bytes, mapping: dict[int, str] | None) -> dict` (`new`, `matches`, `in_file_duplicates`, `problems` lists; no writes); `run_import(actor, agency_id, client_id, data, mapping, *, overwrite: bool, consent_confirmed: bool, file_name: str) -> dict` (one batch; matches on email then phone; fills empty fields only unless `overwrite`; consent from mapped columns only when `consent_confirmed`, source `"import"`, evidence = file name; agents always queue); `export_contacts(actor, agency_id, client_id) -> bytes` (owner/admin; one activity row `contact.export` with the count, no details).

- [ ] **Step 1: Write failing tests:** `test_bom_and_cp1252` (Review Focus 1); `test_semicolon_file`; `test_header_guessing`; `test_in_file_duplicates_merged_and_reported`; `test_match_fills_empty_only_unless_overwrite`; `test_consent_column_ignored_without_confirmation`; `test_10001_rows_refused`; `test_export_escapes_formulas` (Review Focus 2: `"=HYPERLINK(…)"` → `"'=HYPERLINK(…)"`); `test_staff_cannot_export`; `test_import_is_one_batch`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 9: Admin command

**Files:**
- Create: `src/gambit/crm/admin.py` (run as `python -m gambit.crm.admin`)
- Test: `tests/test_crm_admin.py`

**Interfaces:**
- `main(argv: list[str] | None = None) -> int`, argparse like `gambit/billing/admin.py`, `--db` option. Subcommands: `new-agency --name --owner-email [--kind agency|business]`, `add-member --agency --email --role`, `remove-member --agency --email`, `limit-member --agency --email --clients 3,7` (empty = all), `list` (agencies, members with joined yes/no, client counts; never contact details), `add-agent --agency --name --purpose --actions a,b [--clients]`, `act-as-agent --agency --agent <id> --action <name> --json '<payload>'` (dispatches through `agents.DISPATCH`; prints "Done", "Queued for approval #N" or the refusal). Docstring shows the server form: `sudo docker compose exec app python -m gambit.crm.admin new-agency …`.

- [ ] **Step 1: Write failing tests** calling `main([...])` with `--db tmp_path/"crm.db"` and `capsys`: `test_new_agency_then_list`; `test_act_as_agent_bulk_queues`; `test_remove_last_owner_refused_exit_1`; `test_unknown_action_exit_2`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 10: Agency pages, nav, switcher, paywall exemption, notes

**Files:**
- Create: `src/gambit/web/agency_routes.py`; templates `src/gambit/web/templates/agency/` (`index.html`, `client_new.html`, `client.html`, `contacts.html`, `contact.html`, `import.html`, `settings.html`, `templates.html`, `activity.html`, `approvals.html`, `agents.html`, `_switcher.html`); `src/gambit/web/static/agency.css` if the shared CSS is not enough.
- Modify: `src/gambit/web/app.py` (import `ENDPOINTS as AGENCY_ENDPOINTS`, add to `PRIVATE_ENDPOINTS` and `_RETURN_AFTER_LOGIN` → `/agency`, lazy `crm_service()` like `outreach_store()`, call `register_agency_routes(...)`, put `agency_nav: bool` in the template context from `memberships_for`); `src/gambit/web/billing_routes.py` (`EXEMPT_ENDPOINTS` gains the agency endpoints); `src/gambit/web/templates/base.html` (an "Agency" nav item above "Plan and act" when `agency_nav`, `nav_here = 'agency'` for `ep.startswith('agency')`, an `i-users` icon in the sprite if none fits).
- Modify notes: `docs/brain/00 Overview.md` (module row for `crm`, routes line), `docs/brain/01 Architecture Rules.md` (one bullet: the `crm.db` contact-details exception and the agent approval rule), `docs/deploy-lightsail.md` (create the agency with the admin command after release).
- Test: `tests/test_crm_web.py` (reuse `OutEnv`-style setup from `tests/test_outreach_web.py` with `FakeAuthClient`, plus `GAMBIT_CRM_DB_PATH=tmp_path/"crm.db"`).

**Interfaces:**
- `register_agency_routes(app, *, auth_on: Callable[[], bool], ensure_csrf, check_csrf, require_same_origin, service: Callable[[], CrmService]) -> None`; `ENDPOINTS` tuple of endpoint names all starting with `agency`.
- Routes (spec "Pages"): `GET /agency` (`agency`), `GET|POST /agency/clients/new` (`agency_client_new`), `GET|POST /agency/c/<int:client_id>` (`agency_client`), `POST /agency/c/<int:client_id>/phase`, `POST /agency/c/<int:client_id>/checklist/<int:item_id>`, `POST /agency/c/<int:client_id>/archive`, `POST /agency/c/<int:client_id>/delete`, `GET|POST /agency/c/<int:client_id>/contacts` (POST = bulk), `GET|POST /agency/c/<int:client_id>/contacts/new`, `GET|POST /agency/c/<int:client_id>/contacts/<int:contact_id>` (+ `/note`, `/consent`, `/archive`, `/delete`), `GET|POST /agency/c/<int:client_id>/import` (upload → preview held in the session store by a random id, max 5 MB, then confirm), `GET /agency/c/<int:client_id>/export`, `GET|POST /agency/c/<int:client_id>/settings`, `GET|POST /agency/templates`, `GET /agency/activity`, `GET|POST /agency/approvals`, `GET|POST /agency/agents`.
- Guard: auth off → 404; no membership → 404; `NotFound`/`Forbidden` → 404; `Invalid` → the same page with the message; `Queued` → notice "Waiting for approval". The actor is `Actor.user(g.user.id)`; the agency is the user's single membership (if several, the switcher also lists agencies; `session["agency_id"]`).
- Switcher: `session["agency_client"]` per agency; a remembered client the member cannot see is cleared and `/agency` shows the list (Review Focus 4).

- [ ] **Step 1: Write failing tests:** `test_hidden_and_404_without_membership` (nav has no "Agency"; `/agency` 404); `test_404_with_accounts_off`; `test_member_sees_nav_and_list`; `test_other_agency_client_404_on_every_route` (loop over the GET routes); `test_post_needs_csrf` (403 without); `test_create_client_with_default_template_shows_checklist`; `test_contact_create_duplicate_message`; `test_import_preview_then_confirm`; `test_export_staff_404_owner_csv` (`text/csv`, BOM present); `test_not_behind_paywall` (paywall on via `GAMBIT_PAYWALL=1`, unpaid member gets 200 on `/agency`); `test_stale_switcher_client_cleared`; `test_no_store_header`; `test_existing_owner_pages_unchanged` (a non-member's `/workspace` HTML has no "Agency").
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement routes, templates, nav and note changes. Pages follow the current design (`gambit.css`, cards, pill buttons), short copy.
- [ ] **Step 4:** `python -m pytest -q` full suite green. Then run the app with accounts on (`scripts/run_with_signin.ps1`), create an agency with the admin command for the signed-in email, and check in the browser at desktop and phone width: create a client from the template, add and import contacts, tag in bulk, record consent, `act-as-agent` a 30-contact bulk tag and approve it, see both in Activity.
- [ ] **Step 5:** Report done with screenshots; nothing committed.

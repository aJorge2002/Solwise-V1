# gambit.books_store: books.db v2 and the integration contract

Owner-scoped SQLite persistence for the offline financial engine (`gambit.books`). Synthetic data
only until encryption at rest and the upload workflow are approved.

| File | Role |
| --- | --- |
| `schema_v2.sql` | The current schema, used for a fresh file: 9 STRICT tables, 10 triggers, `user_version = 2` |
| `schema_v1.sql` | The frozen v1 schema. Never edited: it is what an existing v1 file is upgraded from, and what the tests build v1 files with |
| `repository.py` | Database-neutral contract: errors, DTOs, `DeletionScope`, `BooksRepository` protocol |
| `records.py` | Analysis to plain rows, plus `verify_report`, the check run before anything is served |
| `sqlite_repository.py` | `SQLiteBooksRepository`. All SQL for books.db lives here and nowhere else |
| `service.py` | `BooksService`, the interface a Flask route calls. Imports no web code and no database driver |

## Location

`%LOCALAPPDATA%\Gambit\books.db`. Set `GAMBIT_BOOKS_DB_PATH` to use another file. The path is
opened through `gambit.db.connection.connect`, so foreign keys are on and OneDrive folders are
refused. The main `gambit.db`, its schema and its `user_version` are never touched, and pointing
books.db at the main database file is refused. Opening a file that is not books.db v2, or a v1 file this code can
upgrade, raises `BooksSchemaVersionError`. The file is never modified in that case.

## Integration contract (for a future Flask route)

```python
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository

books = BooksService(SQLiteBooksRepository())  # once at app start; connections open per call
outcome = books.analyze_and_save(user.id, workspace_id, csv_bytes, business_label=label)
```

The route must:
- require a verified user and pass that user's id as `owner_id`
- check CSRF and same-origin on POST
- cap the request size
- send `Cache-Control: no-store`
- be listed in `PRIVATE_ENDPOINTS`

The service does none of this itself.

| Call | Returns | Not found or not yours |
| --- | --- | --- |
| `create_workspace(owner_id, name)` | `WorkspaceRecord` | n/a |
| `list_workspaces(owner_id)` | `list[WorkspaceRecord]` | `[]` |
| `analyze_and_save(owner_id, workspace_id, csv_bytes, business_label=...)` | `SaveOutcome(saved, duplicate, report_id, workspace_id, result_status, report)` | `None` |
| `get_report(owner_id, report_id)` / `get_report_json(...)` | verified report dict, or the exact stored JSON text | `None` |
| `list_reports(owner_id, workspace_id=None)` | `list[ReportSummary]` (metadata only) | `[]` |
| `get_evidence(owner_id, report_id, metric_id)` | `tuple[EvidenceLine, ...]` with exact `Money` amounts | `None` |
| `delete_report(owner_id, report_id, scope=ORIGINAL_AND_DERIVED)` | `DeletionResult` | `found=False` |
| `delete_workspace(owner_id, workspace_id)` | `DeletionResult` | `found=False` |

Suggested HTTP mapping:
- `None` or `found=False` is a 404. Not-found and not-yours give the same answer.
- `ValueError` (bad owner id, empty workspace name) is a 400.
- `TypeError` (input that is not bytes) is a 400.
- `BooksIntegrityError` is a generic 500. Log the report id only, and never return the report.

A blocked analysis comes back with `saved=False` and `report_id=None` and is never stored.
Identical content uploaded again to the same workspace returns the existing report with
`duplicate=True`.

## Storage rules

- **What is stored.** Only `complete` and `partial` analyses, enforced in code and by CHECK constraints. Original uploads are never stored in v1.
- **Money.** Stored as `INTEGER` minor units in STRICT columns, so a REAL value is rejected by the database. An amount that the engine cannot represent exactly (more decimals than the currency allows) is never rounded. That line is blocked, its value is stored as `NULL`, and its period is not calculated.
- **Zero versus missing.** `NULL` means no value and is never zero. An explicit `0` is stored as `0` with `value_state = 'explicit_zero'`. CHECK constraints refuse a blank stored as 0, a present amount of 0, and a missing metric that carries a number.
- **Ratios.** The exact value is kept as `ratio_numerator / ratio_denominator` in minor units, and the report carries it as `value_exact`, for example `"6000000/9500000"`.
  - `ratio_rounded_micros` is a rounded projection: the exact fraction rounded to 6 places (half-even), times 10^6. It is the same number as the report's `value` (`"0.631579"`).
  - The projection is for display and sorting only. On both save and load it is checked against the exact fraction.
- **Ownership.** Every table carries `owner_id`, and composite foreign keys `(parent_id, owner_id)` stop any row from attaching to another owner's workspace or snapshot. Workspaces are the ownership root.
- **Immutability.** Rows are written once in a single `BEGIN IMMEDIATE` transaction, and triggers block every `UPDATE`.
- **Owner confirmation.** `owner_confirmation` is always `'not_confirmed'`. Recording real confirmation will be a v2 migration.

## Verification before serving

Every read of a report or its evidence runs `verify_report`. It checks that:
- the canonical JSON's SHA-256 matches the stored hash;
- the JSON parses as a v1 report;
- the snapshot identity, source provenance, periods, every source line, every metric (value, exact fraction, rounded projection, status, reason, evidence references) and every finding equal the stored rows;
- no evidence reference is invented or dangling.

Any difference raises `BooksIntegrityError` and nothing is returned. Error messages name the check that failed, never amounts or labels.

## Deletion

`delete_report` (scope `ORIGINAL_AND_DERIVED`) and `delete_workspace` each delete in one transaction:
- they cascade to every dependent row;
- they verify that nothing remains, and roll back otherwise;
- they return per-table counts.

Evidence that a metric or finding depends on cannot be deleted on its own. A finding can therefore never outlive its evidence, so it can never be presented as verified without it.

`DeletionScope.ORIGINAL_ONLY` exists for the retention work. In v1 there is no stored original, so it deletes nothing and keeps the analysis. `DeletionResult.original_file` is `"not_stored"`.

No foreign key uses `SET NULL` or `SET DEFAULT`. A future `source_artifacts` table will reference snapshots, so originals can be removed without touching the immutable analysis.

**`secure_delete` is not complete erasure.** Each connection sets `PRAGMA secure_delete = ON`, which overwrites deleted content in the database file's freed pages. That is all it does. It does not erase:
- copies in a rollback journal or WAL file while one exists;
- file-system or SSD remapped blocks;
- backups;
- any other copy of the file.

## Migrations and PostgreSQL

`schema_v2.sql` is applied only to an empty file. A **v1 file is upgraded in place, automatically, the first time it is opened**
by this code (`sqlite_repository._migrate_v1_to_v2`). Anything else that is not v2 is refused and left untouched. Future changes
follow the same rule: numbered, forward-only, additive, each in one transaction.

### v1 to v2 (M2.2A): `workspaces.business_ref`

| Added | Detail |
| --- | --- |
| `workspaces.business_ref TEXT` | Nullable. `NULL` = a standalone workspace, which every v1 workspace is. Otherwise the id of a saved business in `gambit.db` (a different file, so it cannot be a foreign key; the web layer checks the business exists). 1 to 64 of `A-Za-z0-9_-`, enforced by a `CHECK` and by `clean_business_ref` |
| `ux_workspaces_business` | `UNIQUE (owner_id, business_ref) WHERE business_ref IS NOT NULL`: an owner has at most one workspace per business. Many unlinked workspaces are fine, and two owners may link the same business |
| `workspaces_business_fixed` | A link is permanent: it cannot be changed, cleared or added to an existing workspace. Deleting the workspace deletes the link with it |

Nothing existing is rewritten: no row, no column, no report changes. The upgrade is one `BEGIN IMMEDIATE` transaction (the write
lock first, then the version is read again, so two processes starting together upgrade once). The version number is part of the
same transaction, so the file is entirely v1 or entirely v2: a failed step or a crash mid-upgrade leaves the v1 file as it was.
The file must really be a v1 books.db (same nine tables, same four `workspaces` columns) or nothing is changed.

**It is one-way.** Code that expects v1 refuses a v2 file. Gambit does not copy the file for you (a hidden backup would keep
deleted financial data alive), so **copy `books.db` yourself before the first run of this version against real data**; a
pre-upgrade copy stays a valid v1 file and can be restored and upgraded again.

`business_ref` only stores the link. `BooksService.find_workspace_for_business` looks one up (never creates);
`workspace_for_business` gets or creates it once, safely under concurrent requests. Both are scoped to the owner.

A PostgreSQL store implements `BooksRepository` with the same records and `verify_report`, and must pass the same tests. Type and feature mapping:

| SQLite | PostgreSQL |
| --- | --- |
| `INTEGER` money and ratio parts | `bigint` |
| Dates stored as `TEXT` | `date` |
| Timestamps stored as `TEXT` | `timestamptz` |
| `GLOB` checks | regular expressions |
| `(x IS NOT NULL) + …` | `num_nonnulls(…)` |
| Update-blocking triggers | plpgsql triggers or revoked `UPDATE` |
| `owner_id` filtering in code | row-level security as well |
| `PRAGMA user_version` | a migrations table |

## Not done here

- Encryption at rest. Required before any real customer data.
- Upload handling and original-file retention.
- Owner confirmation.
- Flask routes and UI.
- Any AI processing.

"""SQLite implementation of :class:`~gambit.books_store.repository.BooksRepository`.

This is the only module that contains SQL for books.db. Everything else talks to the
``BooksRepository`` protocol, so a PostgreSQL implementation can replace this file without
touching the engine, the records, the integrity check or the service.

Connections are opened per operation (safe for a threaded Flask server) through the existing
``gambit.db.connection.connect``, which turns on foreign keys and refuses OneDrive locations.
Each connection also sets ``PRAGMA secure_delete = ON`` so deleted content is overwritten in
the database file's freed pages. That is not a guarantee of erasure: copies can remain in a
rollback journal or WAL file while it exists, in file-system or SSD remapped blocks, in backups
or in any other copy of the file.

Writes use ``BEGIN IMMEDIATE`` and commit only when every statement succeeded; reads run inside
one transaction so they see a consistent snapshot.
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from gambit.books.report import Analysis, utc_now_text
from gambit.books_store.records import (
    AnalysisRecords,
    FindingRecord,
    LineRecord,
    MetricRecord,
    PeriodRecord,
    ReportRecord,
    SnapshotRecord,
    records_from_analysis,
    verify_report,
)
from gambit.books_store.repository import (
    BooksIntegrityError,
    BooksSchemaVersionError,
    BooksStoreError,
    DeletionResult,
    DeletionScope,
    ReportSummary,
    SavedReport,
    WorkspaceRecord,
    clean_business_ref,
    clean_workspace_name,
    is_record_id,
    require_owner_id,
)
from gambit.db.connection import connect, default_db_path, resolve_db_path

BOOKS_SCHEMA_VERSION = 2
BOOKS_DB_PATH_ENV_VAR = "GAMBIT_BOOKS_DB_PATH"
BOOKS_DB_FILENAME = "books.db"
SCHEMA_FILE = Path(__file__).with_name("schema_v2.sql")  # a fresh file; schema_v1.sql is the frozen v1 contract
# An existing v1 file is upgraded by these steps, all inside one transaction (see _migrate_v1_to_v2). The
# column, index and trigger text is the same as in schema_v2.sql; tests prove the two end up identical.
_V1_TO_V2_STEPS = (
    "ALTER TABLE workspaces ADD COLUMN business_ref TEXT CHECK (business_ref IS NULL OR "
    "(length(business_ref) BETWEEN 1 AND 64 AND business_ref NOT GLOB '*[^A-Za-z0-9_-]*'))",
    "CREATE UNIQUE INDEX ux_workspaces_business ON workspaces (owner_id, business_ref) WHERE business_ref IS NOT NULL",
    "CREATE TRIGGER workspaces_business_fixed BEFORE UPDATE OF business_ref ON workspaces "
    "BEGIN SELECT RAISE(ABORT, 'a workspace business link is immutable'); END",
    "PRAGMA user_version = 2",
)
_V1_WORKSPACE_COLUMNS = ("id", "owner_id", "name", "created_at")
_V2_LINK_OBJECTS = frozenset({"ux_workspaces_business", "workspaces_business_fixed"})
TABLES = (
    "workspaces", "snapshots", "snapshot_periods", "snapshot_lines", "metrics", "metric_inputs",
    "findings", "finding_refs", "reports",
)
_SNAPSHOT_TABLES = TABLES[1:]  # every table whose rows belong to one snapshot
_ID_BATCH = 500


# --------------------------------------------------------------------------- location


def default_books_db_path() -> Path:
    """``%LOCALAPPDATA%\\Gambit\\books.db``: next to gambit.db, never the same file."""
    return default_db_path().with_name(BOOKS_DB_FILENAME)


def resolve_books_db_path(path: str | os.PathLike[str] | None = None) -> Path:
    """The books.db path: argument, then GAMBIT_BOOKS_DB_PATH, then the default.

    OneDrive locations are refused, and so is the main application's database file.
    """
    chosen = path or os.environ.get(BOOKS_DB_PATH_ENV_VAR) or default_books_db_path()
    resolved = resolve_db_path(chosen)
    try:
        main = resolve_db_path()
    except (ValueError, OSError):
        main = None
    if main is not None and resolved == main:
        raise BooksStoreError("books.db must be a separate file from the main gambit.db.")
    return resolved


# --------------------------------------------------------------------------- schema


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {row[0] for row in rows}


def _version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _workspace_columns(conn: sqlite3.Connection) -> tuple[str, ...]:
    return tuple(row[1] for row in conn.execute("PRAGMA table_info(workspaces)"))


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """Upgrade a v1 file in place. Purely additive: one nullable column, one index, one trigger.

    Everything, including the version number, happens in ONE write transaction, so the file is either
    entirely v1 or entirely v2: a failed step, a crash or a power cut leaves the v1 file exactly as it was
    (SQLite's journal rolls the partial work back the next time the file is opened). The write lock is taken
    first and the version is read again under it, so two processes starting together upgrade it only once.
    The file must really be a v1 books.db (same tables, same workspaces columns) or nothing is touched.
    """
    try:
        conn.execute("BEGIN IMMEDIATE")
        if _version(conn) == 1:  # still v1 now that we hold the write lock
            if _table_names(conn) != set(TABLES) or _workspace_columns(conn) != _V1_WORKSPACE_COLUMNS:
                raise BooksSchemaVersionError(
                    "The database has schema version 1 but not the books.db v1 structure, so it was not upgraded."
                )
            for step in _V1_TO_V2_STEPS:
                conn.execute(step)
        conn.execute("COMMIT")
    except BaseException as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if isinstance(exc, sqlite3.Error):
            raise BooksStoreError(
                "The books.db upgrade to schema v2 failed and was rolled back. Nothing was changed."
            ) from None
        raise


def _require_v2_structure(conn: sqlite3.Connection) -> None:
    if _table_names(conn) != set(TABLES) or "business_ref" not in _workspace_columns(conn):
        raise BooksSchemaVersionError("The database does not have the books.db v2 tables.")
    objects = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('index', 'trigger')")}
    if not _V2_LINK_OBJECTS <= objects:  # without the index, one workspace per business would silently stop holding
        raise BooksSchemaVersionError("The database is missing the books.db v2 business-link index or trigger.")


def _initialise(conn: sqlite3.Connection) -> None:
    """Create schema v2 in an empty file, upgrade a v1 file in place, accept a v2 file, refuse anything else."""
    version = _version(conn)
    if version == 1:
        _migrate_v1_to_v2(conn)
        version = _version(conn)
    if version == 0:
        if _table_names(conn):
            raise BooksSchemaVersionError(
                "The file already contains tables and is not a books.db database."
            )
        try:
            conn.executescript(
                "BEGIN IMMEDIATE;\n" + SCHEMA_FILE.read_text(encoding="utf-8") + "\nCOMMIT;"
            )
        except sqlite3.Error:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if _version(conn) != BOOKS_SCHEMA_VERSION:  # another process may have created it
                raise
        version = _version(conn)
    if version != BOOKS_SCHEMA_VERSION:
        raise BooksSchemaVersionError(
            f"The database has schema version {version}; books.db v{BOOKS_SCHEMA_VERSION} is "
            "expected (a v1 file is upgraded automatically; anything else is refused)."
        )
    _require_v2_structure(conn)


# --------------------------------------------------------------------------- helpers


def _dump_list(values: Sequence[str]) -> str:
    return json.dumps(list(values), separators=(",", ":"), ensure_ascii=False)


def _load_list(text: str) -> tuple[str, ...]:
    try:
        value = json.loads(text)
    except ValueError:
        raise BooksIntegrityError("A stored list could not be read.") from None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise BooksIntegrityError("A stored list could not be read.")
    return tuple(value)


def _split(ref: str) -> tuple[str, str]:
    kind, _, value = ref.partition(":")
    return kind, value


def _batches(ids: Sequence[str]) -> Iterator[Sequence[str]]:
    for start in range(0, len(ids), _ID_BATCH):
        yield ids[start : start + _ID_BATCH]


def _count_rows(conn: sqlite3.Connection, snapshot_ids: Sequence[str]) -> dict[str, int]:
    counts = dict.fromkeys(_SNAPSHOT_TABLES, 0)
    for batch in _batches(snapshot_ids):
        marks = ",".join("?" * len(batch))
        for table in _SNAPSHOT_TABLES:
            column = "id" if table == "snapshots" else "snapshot_id"
            # table and column names come from the constants above, never from input
            counts[table] += conn.execute(
                f"SELECT count(*) FROM {table} WHERE {column} IN ({marks})", tuple(batch)
            ).fetchone()[0]
    return counts


def _require_gone(conn: sqlite3.Connection, snapshot_ids: Sequence[str]) -> None:
    if any(_count_rows(conn, snapshot_ids).values()):
        raise BooksStoreError("Deletion did not remove every dependent row.")


# --------------------------------------------------------------------------- repository


class SQLiteBooksRepository:
    """Owner-scoped books.db storage. Construct once; it opens a connection per operation."""

    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        clock: Callable[[], str] | None = None,
    ) -> None:
        self.path = resolve_books_db_path(path)
        self._clock = clock or utc_now_text
        conn = self._open()
        try:
            _initialise(conn)
        finally:
            conn.close()

    # ---- connections

    def _open(self) -> sqlite3.Connection:
        conn = connect(self.path)
        try:
            conn.isolation_level = None  # transactions are explicit below
            conn.execute("PRAGMA secure_delete = ON")
            if conn.execute("PRAGMA secure_delete").fetchone()[0] != 1:
                raise BooksStoreError("SQLite did not enable secure_delete.")
        except BaseException:
            conn.close()
            raise
        return conn

    @contextmanager
    def _transaction(self, *, write: bool) -> Iterator[sqlite3.Connection]:
        conn = self._open()
        try:
            if _version(conn) != BOOKS_SCHEMA_VERSION:
                raise BooksSchemaVersionError(f"The database is not books.db schema v{BOOKS_SCHEMA_VERSION}.")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield conn
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT" if write else "ROLLBACK")
        finally:
            conn.close()

    # ---- workspaces

    def create_workspace(self, owner_id: str, name: str, business_ref: str | None = None) -> WorkspaceRecord:
        owner = require_owner_id(owner_id)
        ref = None if business_ref is None else clean_business_ref(business_ref)
        record = WorkspaceRecord(secrets.token_hex(16), clean_workspace_name(name), self._clock(), ref)
        try:
            with self._transaction(write=True) as conn:
                self._insert_workspace(conn, owner, record)
        except sqlite3.IntegrityError:
            if ref is None:
                raise
            raise BooksStoreError("This business already has a financial workspace.") from None
        return record

    @staticmethod
    def _insert_workspace(conn: sqlite3.Connection, owner: str, record: WorkspaceRecord) -> None:
        conn.execute(
            "INSERT INTO workspaces (id, owner_id, name, created_at, business_ref) VALUES (?, ?, ?, ?, ?)",
            (record.workspace_id, owner, record.name, record.created_at, record.business_ref),
        )

    @staticmethod
    def _workspace(row: sqlite3.Row) -> WorkspaceRecord:
        return WorkspaceRecord(row["id"], row["name"], row["created_at"], row["business_ref"])

    def get_workspace_for_business(self, owner_id: str, business_ref: str) -> WorkspaceRecord | None:
        owner, ref = require_owner_id(owner_id), clean_business_ref(business_ref)
        with self._transaction(write=False) as conn:
            row = conn.execute(
                "SELECT id, name, created_at, business_ref FROM workspaces WHERE owner_id = ? AND business_ref = ?",
                (owner, ref),
            ).fetchone()
        return None if row is None else self._workspace(row)

    def get_or_create_workspace_for_business(self, owner_id: str, business_ref: str, name: str) -> WorkspaceRecord:
        owner, ref, clean_name = require_owner_id(owner_id), clean_business_ref(business_ref), clean_workspace_name(name)
        try:
            with self._transaction(write=True) as conn:  # one write transaction: look, and create only if absent
                row = conn.execute(
                    "SELECT id, name, created_at, business_ref FROM workspaces WHERE owner_id = ? AND business_ref = ?",
                    (owner, ref),
                ).fetchone()
                if row is not None:
                    return self._workspace(row)
                record = WorkspaceRecord(secrets.token_hex(16), clean_name, self._clock(), ref)
                self._insert_workspace(conn, owner, record)
                return record
        except sqlite3.IntegrityError:
            raise BooksStoreError("This business already has a financial workspace.") from None

    def get_workspace(self, owner_id: str, workspace_id: str) -> WorkspaceRecord | None:
        owner = require_owner_id(owner_id)
        if not is_record_id(workspace_id):
            return None
        with self._transaction(write=False) as conn:
            row = conn.execute(
                "SELECT id, name, created_at, business_ref FROM workspaces WHERE id = ? AND owner_id = ?",
                (workspace_id, owner),
            ).fetchone()
        return None if row is None else self._workspace(row)

    def list_workspaces(self, owner_id: str) -> list[WorkspaceRecord]:
        owner = require_owner_id(owner_id)
        with self._transaction(write=False) as conn:
            rows = conn.execute(
                "SELECT id, name, created_at, business_ref FROM workspaces WHERE owner_id = ? "
                "ORDER BY created_at, id",
                (owner,),
            ).fetchall()
        return [self._workspace(row) for row in rows]

    # ---- saving

    def find_report_id(self, owner_id: str, workspace_id: str, content_hash: str) -> str | None:
        owner = require_owner_id(owner_id)
        if not is_record_id(workspace_id) or not isinstance(content_hash, str):
            return None
        with self._transaction(write=False) as conn:
            return self._find_report_id(conn, owner, workspace_id, content_hash)

    @staticmethod
    def _find_report_id(
        conn: sqlite3.Connection, owner: str, workspace_id: str, content_hash: str
    ) -> str | None:
        row = conn.execute(
            "SELECT r.id FROM reports r JOIN snapshots s "
            "ON s.id = r.snapshot_id AND s.owner_id = r.owner_id "
            "WHERE s.owner_id = ? AND s.workspace_id = ? AND s.content_hash = ?",
            (owner, workspace_id, content_hash),
        ).fetchone()
        return None if row is None else row["id"]

    def save_analysis(
        self, owner_id: str, workspace_id: str, analysis: Analysis, report_json: str
    ) -> SavedReport | None:
        owner = require_owner_id(owner_id)
        if not is_record_id(workspace_id):
            return None
        records = records_from_analysis(analysis, report_json)  # validates; raises before any write
        snapshot_id, report_id, now = secrets.token_hex(16), secrets.token_hex(16), self._clock()
        try:
            with self._transaction(write=True) as conn:
                owned = conn.execute(
                    "SELECT 1 FROM workspaces WHERE id = ? AND owner_id = ?", (workspace_id, owner)
                ).fetchone()
                if owned is None:
                    return None
                existing = self._find_report_id(conn, owner, workspace_id, records.snapshot.content_hash)
                if existing is not None:
                    return SavedReport(existing, workspace_id, created=False)
                self._insert(conn, owner, workspace_id, snapshot_id, report_id, records, now)
        except (sqlite3.Error, OverflowError) as exc:
            raise BooksStoreError("The analysis could not be stored. Nothing was saved.") from exc
        return SavedReport(report_id, workspace_id, created=True)

    @staticmethod
    def _insert(
        conn: sqlite3.Connection,
        owner: str,
        workspace_id: str,
        snapshot_id: str,
        report_id: str,
        records: AnalysisRecords,
        now: str,
    ) -> None:
        s = records.snapshot
        conn.execute(
            "INSERT INTO snapshots (id, owner_id, workspace_id, snapshot_key, content_hash, "
            "schema_version, parser_version, validation_state, currency, unit_scale, source_kind, "
            "source_sha256, record_count, owner_confirmation, unrecognized_columns, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (snapshot_id, owner, workspace_id, s.snapshot_key, s.content_hash, s.schema_version,
             s.parser_version, s.validation_state, s.currency, s.unit_scale, s.source_kind,
             s.source_sha256, s.record_count, s.owner_confirmation,
             _dump_list(s.unrecognized_columns), now),
        )
        conn.executemany(
            "INSERT INTO snapshot_periods (snapshot_id, owner_id, period_id, seq, start_date, "
            "end_date, period_type, accounting_basis, status, blocked_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(snapshot_id, owner, p.period_id, p.seq, p.start_date, p.end_date, p.period_type,
              p.accounting_basis, p.status, _dump_list(p.blocked_by)) for p in records.periods],
        )
        conn.executemany(
            "INSERT INTO snapshot_lines (snapshot_id, owner_id, line_id, period_id, source_ref, "
            "source_id, account_label, original_category_label, category, subcategory, "
            "suggested_categories, mapping_status, line_role, validation_status, value_state, "
            "amount_minor, currency) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(snapshot_id, owner, l.line_id, l.period_id, l.source_ref, l.source_id,
              l.account_label, l.original_category_label, l.category, l.subcategory,
              _dump_list(l.suggested_categories), l.mapping_status, l.line_role,
              l.validation_status, l.value_state, l.amount_minor, l.currency)
             for l in records.lines],
        )
        conn.executemany(
            "INSERT INTO metrics (snapshot_id, owner_id, metric_id, seq, formula_id, value_kind, "
            "status, unit, period_id, comparison_period_id, subject, value_minor, ratio_numerator, "
            "ratio_denominator, ratio_rounded_micros, value_flag, reason, missing) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(snapshot_id, owner, m.metric_id, m.seq, m.formula_id, m.value_kind, m.status, m.unit,
              m.period_id, m.comparison_period_id, m.subject, m.value_minor, m.ratio_numerator,
              m.ratio_denominator, m.ratio_rounded_micros,
              None if m.value_flag is None else int(m.value_flag), m.reason, _dump_list(m.missing))
             for m in records.metrics],
        )
        input_rows = []
        for m in records.metrics:
            for seq, ref in enumerate(m.inputs):
                kind, value = _split(ref)
                input_rows.append((
                    snapshot_id, owner, m.metric_id, seq,
                    value if kind == "line" else None,
                    value if kind == "metric" else None,
                    value if kind == "period" else None,
                ))
        conn.executemany(
            "INSERT INTO metric_inputs (snapshot_id, owner_id, metric_id, seq, line_id, "
            "input_metric_id, period_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            input_rows,
        )
        conn.executemany(
            "INSERT INTO findings (snapshot_id, owner_id, finding_id, seq, classification, status, "
            "text, limitations) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(snapshot_id, owner, f.finding_id, f.seq, f.classification, f.status, f.text,
              _dump_list(f.limitations)) for f in records.findings],
        )
        ref_rows = []
        for f in records.findings:
            for seq, metric_id in enumerate(f.metric_ids):
                ref_rows.append((snapshot_id, owner, f.finding_id, "metric", seq, metric_id, None, None))
            for seq, ref in enumerate(f.evidence_refs):
                kind, value = _split(ref)
                ref_rows.append((
                    snapshot_id, owner, f.finding_id, "evidence", seq, None,
                    value if kind == "line" else None,
                    value if kind == "period" else None,
                ))
        conn.executemany(
            "INSERT INTO finding_refs (snapshot_id, owner_id, finding_id, role, seq, metric_id, "
            "line_id, period_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ref_rows,
        )
        r = records.report
        conn.execute(
            "INSERT INTO reports (id, owner_id, snapshot_id, schema_version, business_label, "
            "generated_at, result_status, report_json, report_sha256, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (report_id, owner, snapshot_id, r.schema_version, r.business_label, r.generated_at,
             r.result_status, r.report_json, r.report_sha256, now),
        )

    # ---- reading

    def load_records(self, owner_id: str, report_id: str) -> AnalysisRecords | None:
        owner = require_owner_id(owner_id)
        if not is_record_id(report_id):
            return None
        try:
            with self._transaction(write=False) as conn:
                records = self._read_records(conn, owner, report_id)
        except sqlite3.Error as exc:
            raise BooksStoreError("Stored records could not be read.") from exc
        if records is not None:
            verify_report(records)  # never return content that fails verification
        return records

    @staticmethod
    def _read_records(conn: sqlite3.Connection, owner: str, report_id: str) -> AnalysisRecords | None:
        head = conn.execute(
            "SELECT r.snapshot_id, r.schema_version AS report_schema, r.business_label, "
            "r.generated_at, r.result_status, r.report_json, r.report_sha256, s.snapshot_key, "
            "s.content_hash, s.schema_version, s.parser_version, s.validation_state, s.currency, "
            "s.unit_scale, s.source_kind, s.source_sha256, s.record_count, s.owner_confirmation, "
            "s.unrecognized_columns FROM reports r JOIN snapshots s "
            "ON s.id = r.snapshot_id AND s.owner_id = r.owner_id "
            "WHERE r.id = ? AND r.owner_id = ?",
            (report_id, owner),
        ).fetchone()
        if head is None:
            return None
        key = (head["snapshot_id"], owner)

        periods = tuple(
            PeriodRecord(row["period_id"], row["seq"], row["start_date"], row["end_date"],
                         row["period_type"], row["accounting_basis"], row["status"],
                         _load_list(row["blocked_by"]))
            for row in conn.execute(
                "SELECT period_id, seq, start_date, end_date, period_type, accounting_basis, status, "
                "blocked_by FROM snapshot_periods WHERE snapshot_id = ? AND owner_id = ? ORDER BY seq",
                key,
            )
        )
        lines = tuple(
            LineRecord(row["line_id"], row["period_id"], row["source_ref"], row["source_id"],
                       row["account_label"], row["original_category_label"], row["category"],
                       row["subcategory"], _load_list(row["suggested_categories"]),
                       row["mapping_status"], row["line_role"], row["validation_status"],
                       row["value_state"], row["amount_minor"], row["currency"])
            for row in conn.execute(
                "SELECT line_id, period_id, source_ref, source_id, account_label, "
                "original_category_label, category, subcategory, suggested_categories, "
                "mapping_status, line_role, validation_status, value_state, amount_minor, currency "
                "FROM snapshot_lines WHERE snapshot_id = ? AND owner_id = ? "
                "ORDER BY length(line_id), line_id",
                key,
            )
        )
        inputs: dict[str, list[str]] = defaultdict(list)
        for row in conn.execute(
            "SELECT metric_id, line_id, input_metric_id, period_id FROM metric_inputs "
            "WHERE snapshot_id = ? AND owner_id = ? ORDER BY metric_id, seq",
            key,
        ):
            if row["line_id"] is not None:
                inputs[row["metric_id"]].append(f"line:{row['line_id']}")
            elif row["input_metric_id"] is not None:
                inputs[row["metric_id"]].append(f"metric:{row['input_metric_id']}")
            else:
                inputs[row["metric_id"]].append(f"period:{row['period_id']}")
        metrics = tuple(
            MetricRecord(row["metric_id"], row["seq"], row["formula_id"], row["value_kind"],
                         row["status"], row["unit"], row["period_id"], row["comparison_period_id"],
                         row["subject"], row["value_minor"], row["ratio_numerator"],
                         row["ratio_denominator"], row["ratio_rounded_micros"],
                         None if row["value_flag"] is None else bool(row["value_flag"]),
                         row["reason"], _load_list(row["missing"]),
                         tuple(inputs.get(row["metric_id"], ())))
            for row in conn.execute(
                "SELECT metric_id, seq, formula_id, value_kind, status, unit, period_id, "
                "comparison_period_id, subject, value_minor, ratio_numerator, ratio_denominator, "
                "ratio_rounded_micros, value_flag, reason, missing FROM metrics "
                "WHERE snapshot_id = ? AND owner_id = ? ORDER BY seq",
                key,
            )
        )
        metric_refs: dict[str, list[str]] = defaultdict(list)
        evidence_refs: dict[str, list[str]] = defaultdict(list)
        for row in conn.execute(
            "SELECT finding_id, role, metric_id, line_id, period_id FROM finding_refs "
            "WHERE snapshot_id = ? AND owner_id = ? ORDER BY finding_id, role, seq",
            key,
        ):
            if row["role"] == "metric":
                metric_refs[row["finding_id"]].append(row["metric_id"])
            elif row["line_id"] is not None:
                evidence_refs[row["finding_id"]].append(f"line:{row['line_id']}")
            else:
                evidence_refs[row["finding_id"]].append(f"period:{row['period_id']}")
        findings = tuple(
            FindingRecord(row["finding_id"], row["seq"], row["classification"], row["status"],
                          row["text"], _load_list(row["limitations"]),
                          tuple(metric_refs.get(row["finding_id"], ())),
                          tuple(evidence_refs.get(row["finding_id"], ())))
            for row in conn.execute(
                "SELECT finding_id, seq, classification, status, text, limitations FROM findings "
                "WHERE snapshot_id = ? AND owner_id = ? ORDER BY seq",
                key,
            )
        )
        snapshot = SnapshotRecord(
            head["snapshot_key"], head["content_hash"], head["schema_version"],
            head["parser_version"], head["validation_state"], head["currency"], head["unit_scale"],
            head["source_kind"], head["source_sha256"], head["record_count"],
            head["owner_confirmation"], _load_list(head["unrecognized_columns"]),
        )
        report = ReportRecord(
            head["report_schema"], head["business_label"], head["generated_at"],
            head["result_status"], head["report_json"], head["report_sha256"],
        )
        return AnalysisRecords(snapshot, periods, lines, metrics, findings, report)

    def list_reports(self, owner_id: str, workspace_id: str | None = None) -> list[ReportSummary]:
        owner = require_owner_id(owner_id)
        sql = (
            "SELECT r.id, s.workspace_id, r.business_label, r.generated_at, r.result_status, "
            "r.created_at FROM reports r JOIN snapshots s "
            "ON s.id = r.snapshot_id AND s.owner_id = r.owner_id WHERE r.owner_id = ?"
        )
        params: tuple[str, ...] = (owner,)
        if workspace_id is not None:
            if not is_record_id(workspace_id):
                return []
            sql += " AND s.workspace_id = ?"
            params += (workspace_id,)
        with self._transaction(write=False) as conn:
            rows = conn.execute(sql + " ORDER BY r.created_at, r.id", params).fetchall()
        return [
            ReportSummary(row["id"], row["workspace_id"], row["business_label"],
                          row["generated_at"], row["result_status"], row["created_at"])
            for row in rows
        ]

    # ---- deletion

    def delete_report(
        self,
        owner_id: str,
        report_id: str,
        scope: DeletionScope = DeletionScope.ORIGINAL_AND_DERIVED,
    ) -> DeletionResult:
        owner = require_owner_id(owner_id)
        scope = DeletionScope(scope)
        if not is_record_id(report_id):
            return DeletionResult(found=False, scope=scope)
        try:
            with self._transaction(write=True) as conn:
                row = conn.execute(
                    "SELECT snapshot_id FROM reports WHERE id = ? AND owner_id = ?", (report_id, owner)
                ).fetchone()
                if row is None:
                    return DeletionResult(found=False, scope=scope)
                if scope is DeletionScope.ORIGINAL_ONLY:
                    # v1 never stores originals: nothing to delete, and the analysis is kept.
                    return DeletionResult(found=True, scope=scope)
                snapshot_ids = [row["snapshot_id"]]
                counts = _count_rows(conn, snapshot_ids)
                conn.execute(
                    "DELETE FROM snapshots WHERE id = ? AND owner_id = ?", (snapshot_ids[0], owner)
                )
                _require_gone(conn, snapshot_ids)
        except sqlite3.Error as exc:
            raise BooksStoreError("The report could not be deleted. Nothing was deleted.") from exc
        return DeletionResult(found=True, scope=scope, derived_rows_deleted=counts)

    def delete_workspace(self, owner_id: str, workspace_id: str) -> DeletionResult:
        owner = require_owner_id(owner_id)
        scope = DeletionScope.ORIGINAL_AND_DERIVED
        if not is_record_id(workspace_id):
            return DeletionResult(found=False, scope=scope)
        try:
            with self._transaction(write=True) as conn:
                owned = conn.execute(
                    "SELECT 1 FROM workspaces WHERE id = ? AND owner_id = ?", (workspace_id, owner)
                ).fetchone()
                if owned is None:
                    return DeletionResult(found=False, scope=scope)
                snapshot_ids = [
                    row["id"] for row in conn.execute(
                        "SELECT id FROM snapshots WHERE workspace_id = ? AND owner_id = ?",
                        (workspace_id, owner),
                    )
                ]
                counts = {"workspaces": 1, **_count_rows(conn, snapshot_ids)}
                conn.execute(
                    "DELETE FROM workspaces WHERE id = ? AND owner_id = ?", (workspace_id, owner)
                )
                if conn.execute("SELECT count(*) FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()[0]:
                    raise BooksStoreError("Deletion did not remove the workspace.")
                _require_gone(conn, snapshot_ids)
        except sqlite3.Error as exc:
            raise BooksStoreError("The workspace could not be deleted. Nothing was deleted.") from exc
        return DeletionResult(found=True, scope=scope, derived_rows_deleted=counts)

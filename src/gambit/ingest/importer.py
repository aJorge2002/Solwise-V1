"""Import business records from a JSON file into SQLite.

Two boundaries keep the import safe:

1. Python validation comes first and never touches the database. A malformed document is
   rejected whole. An invalid record is reported and skipped, and the others continue.
2. SQL changes happen in one transaction per business. The business, its identifier, its
   observation and any review items commit together or not at all.

An accepted business is never edited. A record that disagrees with one is stored as an
observation plus a pending review item. A record that might be the same business as
another is inserted separately and flagged. Nothing is merged or guessed.

Reports contain counts, record positions, field names and error codes, never record values.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any

from .records import (
    COMPARED_FIELDS,
    Candidate,
    DocumentError,
    RecordError,
    comparison_key,
    parse_document,
    validate_record,
)

MAX_ATTEMPTS = 3  # tries per business when the database is busy or locked
RETRY_BASE_DELAY = 0.05  # seconds; doubled after each failed try
_BUSY_CODES = {5, 6}  # SQLITE_BUSY, SQLITE_LOCKED

_DB_MESSAGES = {
    "db_integrity_error": "The record broke a database rule and was rolled back.",
    "db_busy": "The database stayed locked after retries and the record was rolled back.",
    "db_error": "A database error occurred and the record was rolled back.",
}

# Advisory lookup used to flag possible duplicates: field -> normalised value -> business ids.
Index = dict[str, dict[str, list[str]]]


@dataclass
class ImportReport:
    """Structured result of one import run. Counts reconcile: see reconciles()."""

    run_id: str
    source_file: str
    status: str = "completed"  # completed | rejected (document unusable) | aborted (stopped early)
    total_received: int = 0
    inserted: int = 0
    duplicates_skipped: int = 0
    invalid: int = 0
    conflicts: int = 0
    failed: int = 0
    not_processed: int = 0  # records after an aborted run stopped
    possible_duplicates_flagged: int = 0  # informational: these records are also in 'inserted'
    pending_review_items: int = 0  # informational: unresolved items in the whole database
    document_error: dict[str, str] | None = None
    problems: list[dict[str, Any]] = field(default_factory=list)

    def reconciles(self) -> bool:
        handled = (
            self.inserted
            + self.duplicates_skipped
            + self.invalid
            + self.conflicts
            + self.failed
            + self.not_processed
        )
        return self.total_received == handled

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "reconciles": self.reconciles()}


@dataclass
class _Result:
    outcome: str  # inserted | duplicate | conflict
    business_id: str | None = None
    fields: list[str] = field(default_factory=list)  # fields in conflict or flagged as similar


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise DocumentError("invalid_json", "The file is not valid UTF-8 text.") from None
    except OSError:
        raise DocumentError("file_unreadable", "The file could not be read.") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise DocumentError(
            "invalid_json", f"Not valid JSON (line {error.lineno}, column {error.colno})."
        ) from None


def _require_ready_connection(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        raise RuntimeError(
            "Foreign key enforcement is off. Open the database with gambit.db.connection.connect()."
        )
    if conn.in_transaction:
        raise RuntimeError("The connection already has an open transaction.")


def _remember(index: Index, business_id: str, keys: dict[str, str | None]) -> None:
    for column in ("name", "primary_domain"):
        if keys[column]:
            index[column].setdefault(keys[column], []).append(business_id)


def _load_index(conn: sqlite3.Connection) -> Index:
    index: Index = {"name": {}, "primary_domain": {}}
    for business_id, name, domain in conn.execute("SELECT id, name, primary_domain FROM businesses"):
        _remember(
            index,
            business_id,
            {
                "name": comparison_key("name", name),
                "primary_domain": comparison_key("primary_domain", domain),
            },
        )
    return index


def _insert_observation(
    conn: sqlite3.Connection,
    candidate: Candidate,
    run_id: str,
    source_file: str,
    business_id: str,
    outcome: str,
) -> str:
    observation_id = _new_id("obs")
    conn.execute(
        "INSERT INTO import_observations (id, run_id, record_hash, provider, external_id, "
        "source_url, retrieved_at, source_file, raw_json, business_id, outcome, received_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            observation_id,
            run_id,
            candidate.record_hash,
            candidate.provider,
            candidate.external_id,
            candidate.source_url,
            candidate.retrieved_at,
            source_file,
            json.dumps(candidate.raw, ensure_ascii=False),
            business_id,
            outcome,
            _now(),
        ),
    )
    return observation_id


def _insert_review_item(
    conn: sqlite3.Connection,
    kind: str,
    business_id: str,
    related_business_id: str | None,
    observation_id: str,
    column: str,
    existing_value: str | None,
    incoming_value: str | None,
    incoming_key: str | None,
) -> None:
    # DO NOTHING: an identical pending question already exists, so do not open another.
    conn.execute(
        "INSERT INTO import_review_items (id, kind, business_id, related_business_id, "
        "observation_id, field, existing_value, incoming_value, incoming_key, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        (
            _new_id("rev"),
            kind,
            business_id,
            related_business_id,
            observation_id,
            column,
            existing_value,
            incoming_value,
            incoming_key,
            _now(),
        ),
    )


def _compare_with_accepted(
    conn: sqlite3.Connection, candidate: Candidate, run_id: str, source_file: str, business_id: str
) -> _Result:
    """The record names a known business. Keep the accepted values and queue any difference."""
    row = conn.execute(
        "SELECT name, primary_domain, industry, location FROM businesses WHERE id = ?",
        (business_id,),
    ).fetchone()
    accepted = dict(zip(COMPARED_FIELDS, row))
    # Only values the record actually supplies can disagree. A blank never overrides or
    # conflicts, and a supplied value for a blank accepted field is queued, not filled in.
    differing = [
        column
        for column in COMPARED_FIELDS
        if candidate.keys[column] is not None
        and candidate.keys[column] != comparison_key(column, accepted[column])
    ]
    if not differing:
        return _Result("duplicate", business_id)
    observation_id = _insert_observation(conn, candidate, run_id, source_file, business_id, "conflict")
    for column in differing:
        _insert_review_item(
            conn,
            "field_conflict",
            business_id,
            None,
            observation_id,
            column,
            accepted[column],
            candidate.original[column],
            candidate.keys[column],
        )
    return _Result("conflict", business_id, differing)


def _flag_possible_duplicates(
    conn: sqlite3.Connection, candidate: Candidate, new_id: str, observation_id: str, index: Index
) -> list[str]:
    """Queue a review item for each existing business sharing a normalised name or domain."""
    flagged: list[str] = []
    for column in ("name", "primary_domain"):
        key = candidate.keys[column]
        for existing_id in index[column].get(key, []) if key else []:
            row = conn.execute(
                "SELECT name, primary_domain FROM businesses WHERE id = ?", (existing_id,)
            ).fetchone()
            existing_value = dict(zip(("name", "primary_domain"), row))[column]
            _insert_review_item(
                conn,
                "possible_duplicate",
                existing_id,
                new_id,
                observation_id,
                column,
                existing_value,
                candidate.original[column],
                key,
            )
            if column not in flagged:
                flagged.append(column)
    return flagged


def _apply(
    conn: sqlite3.Connection, candidate: Candidate, run_id: str, source_file: str, index: Index
) -> _Result:
    """All reads and writes for one business. Runs inside a single transaction."""
    already_ingested = conn.execute(
        "SELECT 1 FROM import_observations WHERE record_hash = ?", (candidate.record_hash,)
    ).fetchone()
    if already_ingested:
        return _Result("duplicate")

    if candidate.external_id:
        known = conn.execute(
            "SELECT business_id FROM business_identifiers WHERE provider = ? AND external_id = ?",
            (candidate.provider, candidate.external_id),
        ).fetchone()
        if known:
            return _compare_with_accepted(conn, candidate, run_id, source_file, known[0])

    business_id = _new_id("biz")
    now = _now()
    conn.execute(
        "INSERT INTO businesses (id, name, primary_domain, industry, location, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (business_id, *(candidate.values[column] for column in COMPARED_FIELDS), now),
    )
    if candidate.external_id:
        conn.execute(
            "INSERT INTO business_identifiers (provider, external_id, business_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (candidate.provider, candidate.external_id, business_id, now),
        )
    observation_id = _insert_observation(conn, candidate, run_id, source_file, business_id, "inserted")
    flagged = _flag_possible_duplicates(conn, candidate, business_id, observation_id, index)
    return _Result("inserted", business_id, flagged)


def _process(
    conn: sqlite3.Connection, candidate: Candidate, run_id: str, source_file: str, index: Index
) -> _Result:
    """The transaction boundary: commit everything for this business, or roll all of it back."""
    conn.execute("BEGIN IMMEDIATE")  # take the write lock up front
    try:
        result = _apply(conn, candidate, run_id, source_file, index)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return result


def _is_busy(error: sqlite3.Error) -> bool:
    code = getattr(error, "sqlite_errorcode", None)
    return isinstance(error, sqlite3.OperationalError) and code is not None and (code & 0xFF) in _BUSY_CODES


def _with_retry(action: Callable[[], _Result], sleep: Callable[[float], None]) -> _Result:
    """Retry only a busy or locked database, a bounded number of times."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return action()
        except sqlite3.OperationalError as error:
            if not _is_busy(error) or attempt == MAX_ATTEMPTS:
                raise
            sleep(RETRY_BASE_DELAY * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


def _error_code(error: sqlite3.Error) -> str:
    if isinstance(error, sqlite3.IntegrityError):
        return "db_integrity_error"
    return "db_busy" if _is_busy(error) else "db_error"


def _finish(conn: sqlite3.Connection, report: ImportReport) -> ImportReport:
    report.pending_review_items = conn.execute(
        "SELECT COUNT(*) FROM import_review_items WHERE status = 'pending_review'"
    ).fetchone()[0]
    return report


def import_file(
    conn: sqlite3.Connection,
    path: str | Path,
    *,
    run_id: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> ImportReport:
    """Import one JSON file. Data problems are reported, not raised.

    ``conn`` must come from gambit.db.connection.connect() on an initialised database.
    """
    _require_ready_connection(conn)
    path = Path(path)
    try:
        document = _read_json(path)
    except DocumentError as error:
        report = ImportReport(run_id=run_id or _new_id("run"), source_file=path.name)
        report.status = "rejected"
        report.document_error = {"code": error.code, "message": str(error)}
        return _finish(conn, report)
    return import_document(conn, document, source_name=path.name, run_id=run_id, sleep=sleep)


def import_document(
    conn: sqlite3.Connection,
    document: Any,
    *,
    source_name: str,
    run_id: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> ImportReport:
    """Import an already-parsed document under exactly the rules of import_file.

    ``source_name`` is a short label, such as a file name, stored with each observation.
    """
    _require_ready_connection(conn)
    report = ImportReport(run_id=run_id or _new_id("run"), source_file=source_name)
    try:
        header = parse_document(document)
    except DocumentError as error:
        report.status = "rejected"
        report.document_error = {"code": error.code, "message": str(error)}
        return _finish(conn, report)

    report.total_received = len(header.records)
    index = _load_index(conn)
    for position, raw in enumerate(header.records):
        checked = validate_record(raw, header)
        if isinstance(checked, RecordError):  # deterministic failure: never retried
            report.invalid += 1
            report.problems.append(
                {
                    "index": position,
                    "outcome": "invalid",
                    "code": checked.code,
                    "field": checked.field,
                    "message": checked.message,
                }
            )
            continue

        try:
            result = _with_retry(
                partial(_process, conn, checked, report.run_id, report.source_file, index), sleep
            )
        except sqlite3.Error as error:
            code = _error_code(error)
            report.failed += 1
            report.problems.append(
                {"index": position, "outcome": "failed", "code": code, "message": _DB_MESSAGES[code]}
            )
            if isinstance(error, sqlite3.IntegrityError):
                continue  # isolated to this record: the business was rolled back, carry on
            report.status = "aborted"  # busy, I/O or corruption: not safe to keep going
            report.not_processed = report.total_received - position - 1
            break

        if result.outcome == "duplicate":
            report.duplicates_skipped += 1
        elif result.outcome == "conflict":
            report.conflicts += 1
            report.problems.append(
                {
                    "index": position,
                    "outcome": "conflict",
                    "code": "field_conflict",
                    "business_id": result.business_id,
                    "fields": result.fields,
                    "message": "Incoming values differ from the accepted record. The accepted "
                    "record was kept and the difference queued for review.",
                }
            )
        else:
            report.inserted += 1
            _remember(index, result.business_id, checked.keys)
            if result.fields:
                report.possible_duplicates_flagged += 1
                report.problems.append(
                    {
                        "index": position,
                        "outcome": "possible_duplicate",
                        "code": "possible_duplicate",
                        "business_id": result.business_id,
                        "fields": result.fields,
                        "message": "A business with a matching name or domain already exists. "
                        "Both were kept and the match queued for review.",
                    }
                )
    return _finish(conn, report)

"""The cells and choices behind each saved report (owner decision 2026-10-15): ``sources.db``, a small SQLite file of its own beside the
other databases (``GAMBIT_SOURCES_DB_PATH`` overrides it, like ``documents.db``).

Kept: one row per saved report, owned by one account: the cells of the file as it was read (contact columns blank), the sheet used and the
choices and assumptions the reader made, so the owner can change how the file was read without uploading it again. Deleted with the report.
Never kept: the workbook's other sheets, contact details (emails, phones, addresses, card digits). Every statement filters by owner.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass

from gambit.db.connection import default_db_path, resolve_db_path
from gambit.insights.ledger import utc_now_text

SOURCES_DB_FILENAME = "sources.db"
SOURCES_DB_PATH_ENV_VAR = "GAMBIT_SOURCES_DB_PATH"
SCHEMA_VERSION = 3
KINDS = ("sales", "pl", "balance", "pipeline", "targets", "cashflow", "stock", "receivables", "payables")
MAX_BYTES = 20 * 1024 * 1024  # the sales upload limit

_SCHEMA = f"""
CREATE TABLE sources (
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    report_kind TEXT NOT NULL CHECK (report_kind IN ({", ".join(repr(k) for k in KINDS)})),
    report_id TEXT NOT NULL CHECK (length(report_id) >= 8),
    filename TEXT NOT NULL,
    sheet_index INTEGER NOT NULL,
    data BLOB NOT NULL,
    options_json TEXT NOT NULL,
    assumptions_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, report_kind, report_id)
) STRICT;
PRAGMA user_version = {SCHEMA_VERSION};
"""


class SourceStoreError(Exception):
    """The file is not a sources store this code understands. It is left untouched."""


@dataclass(frozen=True)
class SavedSource:
    report_kind: str
    report_id: str
    filename: str
    sheet_index: int
    data: bytes
    options_json: str
    assumptions_json: str
    created_at: str


def _owner(owner_id: object) -> str:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("An owner id is required.")
    return owner_id


def _kind(report_kind: object) -> str:
    if report_kind not in KINDS:
        raise ValueError("Unknown report kind.")
    return report_kind  # type: ignore[return-value]


class SourceStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text) -> None:
        chosen = path or os.environ.get(SOURCES_DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name(SOURCES_DB_FILENAME))
        self._clock = clock
        with closing(self._open()) as conn:
            try:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
            except sqlite3.DatabaseError as error:
                raise SourceStoreError("This file is not a sources store this version understands.") from error
            if version == 0 and tables == 0:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.executescript(_SCHEMA)
            elif version in (1, 2) and tables:
                self._upgrade(conn)
            elif version != SCHEMA_VERSION:
                raise SourceStoreError("This file is not a sources store this version understands.")

    @staticmethod
    def _upgrade(conn: sqlite3.Connection) -> None:
        """Version 1 had no stock reports, version 2 allows them, version 3 adds receivables and payables aging (2026-10-19). Every saved
        row is copied across unchanged."""
        conn.executescript("BEGIN IMMEDIATE; ALTER TABLE sources RENAME TO sources_v1;" + _SCHEMA.replace(f"PRAGMA user_version = {SCHEMA_VERSION};", "") + f"""
            INSERT INTO sources SELECT * FROM sources_v1;
            DROP TABLE sources_v1;
            PRAGMA user_version = {SCHEMA_VERSION};
            COMMIT;
        """)

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    def save(self, owner_id: str, report_kind: str, report_id: str, *, filename: str, sheet_index: int, data: bytes,
             options_json: str, assumptions_json: str) -> None:
        owner, kind = _owner(owner_id), _kind(report_kind)
        if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
            raise ValueError("The cells are missing or larger than the upload limit.")
        with closing(self._open()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO sources VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (owner, kind, report_id, filename, int(sheet_index), bytes(data), options_json, assumptions_json, self._clock()))

    def get(self, owner_id: str, report_kind: str, report_id: str) -> SavedSource | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM sources WHERE owner_id = ? AND report_kind = ? AND report_id = ?",
                               (_owner(owner_id), report_kind, report_id)).fetchone()
        if row is None:
            return None
        return SavedSource(row["report_kind"], row["report_id"], row["filename"], row["sheet_index"], bytes(row["data"]),
                           row["options_json"], row["assumptions_json"], row["created_at"])

    def set_assumptions(self, owner_id: str, report_kind: str, report_id: str, assumptions_json: str) -> bool:
        """Change only the owner's saved choices, preserving cells, options and creation time."""
        with closing(self._open()) as conn, conn:
            return conn.execute("UPDATE sources SET assumptions_json = ? WHERE owner_id = ? AND report_kind = ? AND report_id = ?",
                                (assumptions_json, _owner(owner_id), _kind(report_kind), report_id)).rowcount > 0

    def delete(self, owner_id: str, report_kind: str, report_id: str) -> bool:
        with closing(self._open()) as conn, conn:
            return conn.execute("DELETE FROM sources WHERE owner_id = ? AND report_kind = ? AND report_id = ?",
                                (_owner(owner_id), report_kind, report_id)).rowcount > 0

    def delete_owner(self, owner_id: str) -> int:
        """Every saved source of one owner (the account-wide delete). Returns how many were removed."""
        with closing(self._open()) as conn, conn:
            return conn.execute("DELETE FROM sources WHERE owner_id = ?", (_owner(owner_id),)).rowcount

    def move(self, owner_id: str, report_kind: str, old_id: str, new_id: str) -> None:
        with closing(self._open()) as conn, conn:
            conn.execute("UPDATE sources SET report_id = ? WHERE owner_id = ? AND report_kind = ? AND report_id = ?",
                         (new_id, _owner(owner_id), _kind(report_kind), old_id))

"""Saved CRM pipeline and sales-targets reports (owner decision 2026-10-13): ``documents.db``, a small SQLite file of its own beside the
other databases (``GAMBIT_DOCUMENTS_DB_PATH`` overrides it, like ``balance.db``).

Kept: one row per saved report, owned by one account: the plain JSON the analysis produced (figures, interpretations, findings, data-quality
rows). For a targets sheet that includes the rep names (visible only to the owner, deleted with the report). Never the uploaded file, never
the Notes or Start date columns. Written once (no UPDATE); removed only by its owner. Every query filters by owner AND id.
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
from collections.abc import Callable
from contextlib import closing
from typing import Any

from gambit.db.connection import default_db_path, resolve_db_path
from gambit.insights.ledger import utc_now_text

DOCUMENTS_DB_FILENAME = "documents.db"
DOCUMENTS_DB_PATH_ENV_VAR = "GAMBIT_DOCUMENTS_DB_PATH"
SCHEMA_VERSION = 4
MAX_REPORTS_PER_OWNER = 50
KINDS = ("pipeline", "targets", "cashflow", "stock", "receivables", "payables")

_SCHEMA = f"""
CREATE TABLE documents (
    doc_id TEXT PRIMARY KEY CHECK (length(doc_id) >= 16),
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    kind TEXT NOT NULL CHECK (kind IN ({', '.join(repr(k) for k in KINDS)})),
    label TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    report_json TEXT NOT NULL
) STRICT;
CREATE INDEX documents_by_owner ON documents (owner_id, kind, created_at);
CREATE TRIGGER documents_are_written_once BEFORE UPDATE ON documents
BEGIN SELECT RAISE(ABORT, 'a saved report is never changed'); END;
PRAGMA user_version = {SCHEMA_VERSION};
"""


class DocumentStoreError(Exception):
    """The file is not a documents store this code understands. It is left untouched."""


class DocumentLimitReached(Exception):
    """The owner already has the most saved reports."""


def _owner(owner_id: object) -> str:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("An owner id is required.")
    return owner_id


class DocumentStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text) -> None:
        chosen = path or os.environ.get(DOCUMENTS_DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name(DOCUMENTS_DB_FILENAME))
        self._clock = clock
        with closing(self._open()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
            if version == 0 and tables == 0:
                conn.executescript(_SCHEMA)
            elif version in (1, 2, 3) and tables:
                self._upgrade(conn)
            elif version != SCHEMA_VERSION:
                raise DocumentStoreError("This file is not a documents store this version understands.")

    @staticmethod
    def _upgrade(conn: sqlite3.Connection) -> None:
        """Version 1 allowed pipeline and targets, version 2 added cash flow, version 3 stock, version 4 receivables and payables aging
        (2026-10-19). Every saved report is copied across unchanged."""
        conn.executescript("""
            BEGIN IMMEDIATE;
            ALTER TABLE documents RENAME TO documents_old;
            DROP INDEX documents_by_owner;
            DROP TRIGGER documents_are_written_once;
        """ + _SCHEMA.replace(f"PRAGMA user_version = {SCHEMA_VERSION};", "") + f"""
            INSERT INTO documents SELECT * FROM documents_old;
            DROP TABLE documents_old;
            PRAGMA user_version = {SCHEMA_VERSION};
            COMMIT;
        """)

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    def save(self, owner_id: str, kind: str, label: str, source_sha256: str, report: dict[str, Any]) -> str:
        owner = _owner(owner_id)
        if kind not in KINDS:
            raise ValueError("Unknown kind.")
        doc_id = secrets.token_urlsafe(16)
        with closing(self._open()) as conn, conn:
            if conn.execute("SELECT COUNT(*) FROM documents WHERE owner_id = ?", (owner,)).fetchone()[0] >= MAX_REPORTS_PER_OWNER:
                raise DocumentLimitReached
            conn.execute("INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (doc_id, owner, kind, label[:80], source_sha256, self._clock(), json.dumps(report, separators=(",", ":"))))
        return doc_id

    def get(self, owner_id: str, doc_id: str) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM documents WHERE owner_id = ? AND doc_id = ?", (_owner(owner_id), doc_id)).fetchone()
        if row is None:
            return None
        return {"doc_id": row["doc_id"], "kind": row["kind"], "label": row["label"], "created_at": row["created_at"],
                "report": json.loads(row["report_json"])}

    def find_same(self, owner_id: str, kind: str, source_sha256: str) -> dict[str, str] | None:
        """The owner's newest saved report of this kind made from exactly the same file (read only; 2026-10-19), or None."""
        with closing(self._open()) as conn:
            row = conn.execute("SELECT doc_id, created_at FROM documents WHERE owner_id = ? AND kind = ? AND source_sha256 = ? "
                               "ORDER BY created_at DESC, rowid DESC LIMIT 1", (_owner(owner_id), kind, source_sha256)).fetchone()
        return dict(row) if row is not None else None

    def list_reports(self, owner_id: str, kind: str | None = None) -> list[dict[str, str]]:
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT doc_id, kind, label, created_at FROM documents WHERE owner_id = ? AND (? IS NULL OR kind = ?) "
                                "ORDER BY created_at DESC, rowid DESC", (_owner(owner_id), kind, kind)).fetchall()
        return [dict(row) for row in rows]

    def delete(self, owner_id: str, doc_id: str) -> bool:
        with closing(self._open()) as conn, conn:
            return conn.execute("DELETE FROM documents WHERE owner_id = ? AND doc_id = ?", (_owner(owner_id), doc_id)).rowcount > 0

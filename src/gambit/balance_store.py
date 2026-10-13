"""Saved balance sheet reports (BS-2, approved 2026-10-13): ``balance.db``, a small SQLite file of its own beside the other
databases (``GAMBIT_BALANCE_DB_PATH`` overrides it, like ``chat.db``).

Kept: one row per saved report, owned by one account: the plain JSON the engine produced (``api.to_dict``: figures, the
file rows they came from, findings, issues, the rows left out with their text). Never the uploaded bytes. A report is
written once (no UPDATE) and removed only by its owner. Every query filters by owner AND id, so another account's id
finds nothing. ``secure_delete`` overwrites deleted rows in the file's freed pages. One connection per call.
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

BALANCE_DB_FILENAME = "balance.db"
BALANCE_DB_PATH_ENV_VAR = "GAMBIT_BALANCE_DB_PATH"
SCHEMA_VERSION = 1
MAX_REPORTS_PER_OWNER = 50

_SCHEMA = f"""
CREATE TABLE balance_reports (
    report_id TEXT PRIMARY KEY CHECK (length(report_id) >= 16),
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    label TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    report_json TEXT NOT NULL
) STRICT;
CREATE INDEX balance_by_owner ON balance_reports (owner_id, created_at);
CREATE TRIGGER balance_reports_are_written_once BEFORE UPDATE ON balance_reports
BEGIN SELECT RAISE(ABORT, 'a saved balance sheet report is never changed'); END;
PRAGMA user_version = {SCHEMA_VERSION};
"""


class BalanceStoreError(Exception):
    """The file is not a balance store this code understands. It is left untouched."""


class BalanceLimitReached(Exception):
    """The owner already has the most saved balance sheet reports."""


def _owner(owner_id: object) -> str:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("An owner id is required.")
    return owner_id


class BalanceStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text) -> None:
        chosen = path or os.environ.get(BALANCE_DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name(BALANCE_DB_FILENAME))
        self._clock = clock
        with closing(self._open()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
            if version == 0 and tables == 0:
                conn.executescript(_SCHEMA)
            elif version != SCHEMA_VERSION:
                raise BalanceStoreError("This file is not a balance sheet store this version understands.")

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    def save(self, owner_id: str, label: str, source_sha256: str, report: dict[str, Any]) -> str:
        owner = _owner(owner_id)
        report_id = secrets.token_urlsafe(16)
        with closing(self._open()) as conn, conn:
            if conn.execute("SELECT COUNT(*) FROM balance_reports WHERE owner_id = ?", (owner,)).fetchone()[0] >= MAX_REPORTS_PER_OWNER:
                raise BalanceLimitReached
            conn.execute("INSERT INTO balance_reports VALUES (?, ?, ?, ?, ?, ?)",
                         (report_id, owner, label[:80], source_sha256, self._clock(), json.dumps(report, separators=(",", ":"))))
        return report_id

    def get(self, owner_id: str, report_id: str) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM balance_reports WHERE owner_id = ? AND report_id = ?",
                               (_owner(owner_id), report_id)).fetchone()
        if row is None:
            return None
        return {"report_id": row["report_id"], "label": row["label"], "created_at": row["created_at"],
                "report": json.loads(row["report_json"])}

    def list_reports(self, owner_id: str) -> list[dict[str, str]]:
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT report_id, label, created_at FROM balance_reports WHERE owner_id = ? "
                                "ORDER BY created_at DESC, rowid DESC", (_owner(owner_id),)).fetchall()
        return [dict(row) for row in rows]

    def delete(self, owner_id: str, report_id: str) -> bool:
        with closing(self._open()) as conn, conn:
            return conn.execute("DELETE FROM balance_reports WHERE owner_id = ? AND report_id = ?",
                                (_owner(owner_id), report_id)).rowcount > 0

"""Saved report conversations (D4, design D6, approved 2026-10-12): ``chat.db``, a small SQLite file of its own beside
the other databases (``GAMBIT_CHAT_DB_PATH`` overrides it, like ``sales.db``).

What is kept: for each report, its owner's last 20 messages (questions as cleaned, and Solwise's checked answers as
JSON with engine metric ids), so the conversation survives a restart and an identical question can reuse its answer.
Never a prompt, a raw model reply or anything else about the conversation. Every query filters by owner AND report,
so another account's id finds nothing; the route's owner check on the report is the second lock. Deleting the report
deletes its conversation. ``secure_delete`` is on, so deleted messages are overwritten in the file's freed pages (not a
guarantee for copies in journals, backups or the disk's remapped blocks). One connection per call, closed after use.
Since 2026-10-13 (version 2) the same file also holds Sol's consent and each owner's last 20 Sol messages, owner-only,
cleared on request.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from typing import Any

from gambit.db.connection import default_db_path, resolve_db_path
from gambit.insights.ledger import utc_now_text

CHAT_DB_FILENAME = "chat.db"
CHAT_DB_PATH_ENV_VAR = "GAMBIT_CHAT_DB_PATH"
SCHEMA_VERSION = 2
MAX_ROWS_PER_REPORT = 20
MAX_SOL_ROWS = 20

_REPORT_CHAT_SCHEMA = """
CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    report_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner', 'solwise')),
    body TEXT NOT NULL,
    question_key TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX chat_by_report ON chat_messages (owner_id, report_id, id);
"""
_SOL_SCHEMA = """
CREATE TABLE sol_consent (
    owner_id TEXT PRIMARY KEY CHECK (length(owner_id) > 0),
    version INTEGER NOT NULL,
    accepted_at TEXT NOT NULL
);
CREATE TABLE sol_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    role TEXT NOT NULL CHECK (role IN ('owner', 'sol')),
    body TEXT NOT NULL,
    question_key TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX sol_by_owner ON sol_messages (owner_id, id);
"""
_SCHEMA = f"{_REPORT_CHAT_SCHEMA}\n{_SOL_SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};"
_MIGRATE_1_TO_2 = f"{_SOL_SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};"


class ChatStoreError(Exception):
    """The file is not a chat store this code understands, or SQLite refused a safety setting. It is left untouched."""


def _owner(owner_id: object) -> str:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("An owner id is required.")
    return owner_id


class ChatStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text) -> None:
        chosen = path or os.environ.get(CHAT_DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name(CHAT_DB_FILENAME))
        self._clock = clock
        with closing(self._open()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if version == 0 and not tables:
                conn.executescript("BEGIN;\n" + _SCHEMA + "\nCOMMIT;")
            elif version == 1 and "chat_messages" in tables and tables <= {"chat_messages", "sqlite_sequence"}:
                conn.executescript("BEGIN IMMEDIATE;\n" + _MIGRATE_1_TO_2 + "\nCOMMIT;")  # additive, forward-only, one transaction
            elif version != SCHEMA_VERSION:
                raise ChatStoreError(f"This file is not a Solwise chat store (version {version}). It was not changed.")

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)  # transactions are explicit below
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA secure_delete = ON")
            if conn.execute("PRAGMA secure_delete").fetchone()[0] != 1:
                raise ChatStoreError("SQLite did not enable secure_delete.")
        except BaseException:
            conn.close()
            raise
        return conn

    def history(self, owner_id: str, report_id: str) -> list[dict[str, Any]]:
        """This owner's messages about this report, oldest first."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            rows = conn.execute(
                "SELECT id, role, body, question_key, created_at FROM chat_messages WHERE owner_id = ? AND report_id = ? "
                "ORDER BY id", (owner, report_id)).fetchall()
        return [dict(row) for row in rows]

    def add_exchange(self, owner_id: str, report_id: str, question: str, answer: str, question_key: str) -> None:
        """Save a question and its checked answer, then keep only the report's newest rows, in one transaction."""
        owner = _owner(owner_id)
        now = self._clock()
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("INSERT INTO chat_messages (owner_id, report_id, role, body, question_key, created_at) "
                             "VALUES (?, ?, 'owner', ?, NULL, ?)", (owner, report_id, question, now))
                conn.execute("INSERT INTO chat_messages (owner_id, report_id, role, body, question_key, created_at) "
                             "VALUES (?, ?, 'solwise', ?, ?, ?)", (owner, report_id, answer, question_key, now))
                conn.execute(
                    "DELETE FROM chat_messages WHERE owner_id = ? AND report_id = ? AND id NOT IN (SELECT id FROM "
                    "chat_messages WHERE owner_id = ? AND report_id = ? ORDER BY id DESC LIMIT ?)",
                    (owner, report_id, owner, report_id, MAX_ROWS_PER_REPORT))
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def find_answer(self, owner_id: str, report_id: str, question_key: str) -> str | None:
        """The newest saved answer for exactly this question and figures, or None."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            row = conn.execute(
                "SELECT body FROM chat_messages WHERE owner_id = ? AND report_id = ? AND role = 'solwise' AND "
                "question_key = ? ORDER BY id DESC LIMIT 1", (owner, report_id, question_key)).fetchone()
        return None if row is None else str(row["body"])

    def delete_for_report(self, owner_id: str, report_id: str) -> int:
        """Delete this owner's conversation about this report; the number of rows removed."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                count = conn.execute("DELETE FROM chat_messages WHERE owner_id = ? AND report_id = ?",
                                     (owner, report_id)).rowcount
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return count

    # ---- Sol (version 2): one conversation per owner, across pages

    def sol_consent(self, owner_id: str, version: int = 1) -> bool:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            row = conn.execute("SELECT version FROM sol_consent WHERE owner_id = ?", (owner,)).fetchone()
        return row is not None and int(row["version"]) >= version

    def accept_sol_consent(self, owner_id: str, version: int) -> None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("INSERT INTO sol_consent (owner_id, version, accepted_at) VALUES (?, ?, ?) "
                         "ON CONFLICT(owner_id) DO UPDATE SET version = excluded.version, accepted_at = excluded.accepted_at",
                         (owner, version, self._clock()))

    def sol_history(self, owner_id: str) -> list[dict[str, Any]]:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT id, role, body, question_key, created_at FROM sol_messages WHERE owner_id = ? ORDER BY id",
                                (owner,)).fetchall()
        return [dict(row) for row in rows]

    def add_sol_exchange(self, owner_id: str, question: str, answer_json: str, question_key: str) -> None:
        """Save a question and Sol's checked answer, then keep only this owner's newest rows, in one transaction."""
        owner = _owner(owner_id)
        now = self._clock()
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("INSERT INTO sol_messages (owner_id, role, body, question_key, created_at) VALUES (?, 'owner', ?, NULL, ?)",
                             (owner, question, now))
                conn.execute("INSERT INTO sol_messages (owner_id, role, body, question_key, created_at) VALUES (?, 'sol', ?, ?, ?)",
                             (owner, answer_json, question_key or None, now))
                conn.execute("DELETE FROM sol_messages WHERE owner_id = ? AND id NOT IN "
                             "(SELECT id FROM sol_messages WHERE owner_id = ? ORDER BY id DESC LIMIT ?)", (owner, owner, MAX_SOL_ROWS))
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def find_sol_answer(self, owner_id: str, question_key: str) -> str | None:
        owner = _owner(owner_id)
        if not question_key:
            return None
        with closing(self._open()) as conn:
            row = conn.execute("SELECT body FROM sol_messages WHERE owner_id = ? AND role = 'sol' AND question_key = ? "
                               "ORDER BY id DESC LIMIT 1", (owner, question_key)).fetchone()
        return None if row is None else str(row["body"])

    def delete_owner(self, owner_id: str) -> int:
        """Every report conversation, Sol conversation and Sol consent of one owner (the account-wide delete)."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                count = sum(conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (owner,)).rowcount
                            for table in ("chat_messages", "sol_messages", "sol_consent"))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return count

    def clear_sol(self, owner_id: str) -> int:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                count = conn.execute("DELETE FROM sol_messages WHERE owner_id = ?", (owner,)).rowcount
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return count

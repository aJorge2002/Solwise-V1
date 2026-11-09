"""drafts.db: setup answers and briefs, kept on the server and found by an opaque cookie.

The cookie holds a random token; only its SHA-256 is stored, so a copy of this file cannot be used to claim a brief.
Anonymous drafts expire after 24 hours and are deleted when touched or swept. Signing in claims a draft for that account
once (an atomic update that only succeeds while nobody owns it). AI calls are reserved here too: per draft (one
follow-up, two briefs) and per day for the whole server, each in one ``BEGIN IMMEDIATE`` so parallel requests cannot
overrun them. ``GAMBIT_DRAFTS_DB_PATH`` overrides the location (default beside gambit.db)."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from gambit.db.connection import resolve_db_path

DB_FILENAME = "drafts.db"
DB_PATH_ENV_VAR = "GAMBIT_DRAFTS_DB_PATH"
SCHEMA_VERSION = 1
ANONYMOUS_SECONDS = 24 * 60 * 60

_SCHEMA = """
CREATE TABLE drafts (
    token_hash TEXT PRIMARY KEY,
    owner_id TEXT,
    revision INTEGER NOT NULL DEFAULT 0,
    answers TEXT NOT NULL DEFAULT '{}',
    brief TEXT,
    brief_key TEXT,
    clarify_calls INTEGER NOT NULL DEFAULT 0,
    brief_calls INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    expires_at REAL
);
CREATE INDEX drafts_by_owner ON drafts (owner_id, updated_at);
CREATE TABLE ai_days (day TEXT PRIMARY KEY, calls INTEGER NOT NULL DEFAULT 0);
"""


class StaleDraft(Exception):
    """Another tab saved a newer version of these answers first."""


@dataclass(frozen=True)
class Draft:
    token_hash: str
    owner_id: str | None
    revision: int
    answers: dict[str, Any]
    brief: dict[str, Any] | None
    brief_key: str | None
    clarify_calls: int
    brief_calls: int
    expires_at: float | None


def _hash(token: str) -> str:
    return hashlib.sha256(("solwise-draft:" + token).encode("utf-8")).hexdigest()


def _draft(row: sqlite3.Row | None) -> Draft | None:
    if row is None:
        return None
    return Draft(row["token_hash"], row["owner_id"], row["revision"], json.loads(row["answers"]),
                 json.loads(row["brief"]) if row["brief"] else None, row["brief_key"], row["clarify_calls"],
                 row["brief_calls"], row["expires_at"])


class DraftStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], float] = time.time) -> None:
        chosen = path or os.environ.get(DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(resolve_db_path(None).with_name(DB_FILENAME))
        self.clock = clock
        with closing(self._connect()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if version == 0 and not tables:
                conn.executescript(f"BEGIN;\n{_SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            elif version != SCHEMA_VERSION:
                raise RuntimeError(f"{self.path.name} has schema version {version}; expected {SCHEMA_VERSION}.")

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    def sweep(self) -> int:
        """Delete anonymous drafts past their expiry."""
        with self._write() as conn:
            return conn.execute("DELETE FROM drafts WHERE owner_id IS NULL AND expires_at <= ?", (self.clock(),)).rowcount

    def create(self) -> tuple[str, Draft]:
        """A new anonymous draft; returns the cookie token (never stored) and the draft."""
        self.sweep()
        token = secrets.token_urlsafe(32)
        now = self.clock()
        with self._write() as conn:
            conn.execute("INSERT INTO drafts (token_hash, created_at, updated_at, expires_at) VALUES (?, ?, ?, ?)",
                         (_hash(token), now, now, now + ANONYMOUS_SECONDS))
            draft = _draft(conn.execute("SELECT * FROM drafts WHERE token_hash = ?", (_hash(token),)).fetchone())
        assert draft is not None
        return token, draft

    def get(self, token: str | None) -> Draft | None:
        """The draft for this cookie, unless it expired (an expired one is deleted)."""
        if not token or len(token) > 100:
            return None
        with closing(self._connect()) as conn:
            draft = _draft(conn.execute("SELECT * FROM drafts WHERE token_hash = ?", (_hash(token),)).fetchone())
        if draft is not None and draft.owner_id is None and draft.expires_at is not None and draft.expires_at <= self.clock():
            self.delete(token)
            return None
        return draft

    def get_by_hash(self, token_hash: str) -> Draft | None:
        with closing(self._connect()) as conn:
            return _draft(conn.execute("SELECT * FROM drafts WHERE token_hash = ?", (token_hash,)).fetchone())

    def for_owner(self, owner_id: str) -> Draft | None:
        with closing(self._connect()) as conn:
            return _draft(conn.execute("SELECT * FROM drafts WHERE owner_id = ? ORDER BY updated_at DESC LIMIT 1",
                                       (owner_id,)).fetchone())

    def save(self, token_hash: str, revision: int, answers: dict[str, Any], *, clear_brief: bool) -> Draft:
        """Store new answers only if nobody saved since ``revision`` (stale tabs cannot overwrite newer answers)."""
        now = self.clock()
        with self._write() as conn:
            sets = "answers = ?, revision = revision + 1, updated_at = ?" + (", brief = NULL, brief_key = NULL" if clear_brief else "")
            changed = conn.execute(f"UPDATE drafts SET {sets} WHERE token_hash = ? AND revision = ?",
                                   (json.dumps(answers), now, token_hash, revision)).rowcount
            if changed != 1:
                raise StaleDraft()
            draft = _draft(conn.execute("SELECT * FROM drafts WHERE token_hash = ?", (token_hash,)).fetchone())
        assert draft is not None
        return draft

    def save_brief(self, token_hash: str, brief: dict[str, Any], key: str) -> None:
        with self._write() as conn:
            conn.execute("UPDATE drafts SET brief = ?, brief_key = ?, updated_at = ? WHERE token_hash = ?",
                         (json.dumps(brief), key, self.clock(), token_hash))

    def reserve_call(self, token_hash: str, kind: str, limit: int, daily_limit: int) -> bool:
        """Hold one AI call for this draft ("clarify" or "brief") if both its own and the server's daily limit allow."""
        column = {"clarify": "clarify_calls", "brief": "brief_calls"}[kind]
        day = datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y-%m-%d")
        with self._write() as conn:
            row = conn.execute(f"SELECT {column} FROM drafts WHERE token_hash = ?", (token_hash,)).fetchone()
            used_today = conn.execute("SELECT calls FROM ai_days WHERE day = ?", (day,)).fetchone()
            if row is None or row[0] >= limit or (used_today and used_today[0] >= daily_limit):
                return False
            conn.execute(f"UPDATE drafts SET {column} = {column} + 1 WHERE token_hash = ?", (token_hash,))
            conn.execute("INSERT INTO ai_days (day, calls) VALUES (?, 1) ON CONFLICT (day) DO UPDATE SET calls = calls + 1", (day,))
            return True

    def claim(self, token: str, owner_id: str) -> bool:
        """Give this draft to the signed-in account. Succeeds once; another account can never take it."""
        with self._write() as conn:
            return conn.execute("UPDATE drafts SET owner_id = ?, expires_at = NULL, updated_at = ? WHERE token_hash = ? "
                                "AND (owner_id IS NULL OR owner_id = ?) AND (expires_at IS NULL OR expires_at > ?)",
                                (owner_id, self.clock(), _hash(token), owner_id, self.clock())).rowcount == 1

    def delete(self, token: str) -> None:
        with self._write() as conn:
            conn.execute("DELETE FROM drafts WHERE token_hash = ?", (_hash(token),))

    def delete_owner(self, owner_id: str) -> None:
        """Account data deletion: every brief this account saved."""
        with self._write() as conn:
            conn.execute("DELETE FROM drafts WHERE owner_id = ?", (owner_id,))

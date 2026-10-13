"""Sign-in sessions in their own SQLite file, so a restart does not sign owners out (launch gate D1, D2).

``sessions.db`` (``GAMBIT_SESSIONS_DB_PATH``, default beside ``gambit.db``, never in OneDrive) holds one row per
sign-in: sha256 of the session id, the account id and email, and two times. The cookie holds the only copy of the id,
so a copied file cannot be replayed; the id has 256 bits of entropy, so no salt is needed. No Supabase token is ever
stored. ``secure_delete`` is on, so ended sessions are overwritten in the file's freed pages (not a guarantee for
copies in backups or the disk's remapped blocks). Rollback journal; one connection per call, closed after use.

Same contract and lifetime as the in-memory ``SessionStore`` (constants in ``gambit.auth.sessions``), plus
``destroy_user``. ``last_seen`` is written at most once a minute, so most requests only read.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Callable

from gambit.auth.client import AuthTokens, AuthUser
from gambit.auth.sessions import (
    DEFAULT_ABSOLUTE_TTL_SECONDS,
    DEFAULT_IDLE_TTL_SECONDS,
    DEFAULT_MAX_PER_USER,
    DEFAULT_MAX_SESSIONS,
    Session,
    is_expired,
    new_session_id,
)
from gambit.db.connection import default_db_path, resolve_db_path

SESSIONS_DB_PATH_ENV_VAR = "GAMBIT_SESSIONS_DB_PATH"
SESSIONS_DB_FILENAME = "sessions.db"
SCHEMA_VERSION = 1
TOUCH_INTERVAL_SECONDS = 60  # last_seen is rewritten only when at least this much time has passed

_SCHEMA = f"""
CREATE TABLE sessions (
    id_hash TEXT PRIMARY KEY CHECK (length(id_hash) = 64),
    user_id TEXT NOT NULL,
    email TEXT NOT NULL,
    email_confirmed INTEGER NOT NULL,
    created_at REAL NOT NULL,
    last_seen REAL NOT NULL
) STRICT;
CREATE INDEX sessions_by_user ON sessions (user_id);
PRAGMA user_version = {SCHEMA_VERSION};
"""


class SessionStoreError(Exception):
    """The file is not a Solwise sessions file this code understands. It is left untouched."""


def _hash(sid: str) -> str:
    return hashlib.sha256(sid.encode("utf-8")).hexdigest()


def _session(row: sqlite3.Row) -> Session:
    return Session(user_id=row["user_id"], email=row["email"], email_confirmed=bool(row["email_confirmed"]),
                   created_at=row["created_at"], last_seen=row["last_seen"])


class SQLiteSessionStore:
    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        idle_ttl: float = DEFAULT_IDLE_TTL_SECONDS,
        absolute_ttl: float = DEFAULT_ABSOLUTE_TTL_SECONDS,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
        max_per_user: int = DEFAULT_MAX_PER_USER,
        clock: Callable[[], float] = time.time,
    ) -> None:
        chosen = path or os.environ.get(SESSIONS_DB_PATH_ENV_VAR)
        self.path: Path = (resolve_db_path(chosen) if chosen
                           else resolve_db_path(default_db_path().with_name(SESSIONS_DB_FILENAME)))
        self._idle_ttl = idle_ttl
        self._absolute_ttl = absolute_ttl
        self._max = max_sessions
        self._max_per_user = max_per_user
        self._clock = clock
        self._write_lock = threading.Lock()  # one sign-in at a time in this process; SQLite locks across processes
        with closing(self._open()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
            if version == 0 and tables == 0:
                conn.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA + "\nCOMMIT;")
            elif version != SCHEMA_VERSION:
                raise SessionStoreError(
                    f"This file is not a Solwise sessions database (version {version}). It was not changed.")

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)  # we issue BEGIN ourselves
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA secure_delete = ON")
            if conn.execute("PRAGMA secure_delete").fetchone()[0] != 1:
                raise SessionStoreError("SQLite did not enable secure_delete.")
        except BaseException:
            conn.close()
            raise
        return conn

    def create(self, user: AuthUser, tokens: AuthTokens | None = None) -> str:
        """Store a new session for a freshly authenticated user; return its opaque id. ``tokens`` is ignored: Supabase
        tokens are never stored (D2). Expired rows are swept; the account keeps at most ``max_per_user`` sessions and
        the file at most ``max_sessions`` (the oldest sign-ins go first)."""
        now = self._clock()
        sid = new_session_id()
        with self._write_lock, closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM sessions WHERE last_seen <= ? OR created_at <= ?",
                             (now - self._idle_ttl, now - self._absolute_ttl))
                mine = [r[0] for r in conn.execute(
                    "SELECT id_hash FROM sessions WHERE user_id = ? ORDER BY created_at, rowid", (user.id,))]
                for id_hash in mine[:max(0, len(mine) - (self._max_per_user - 1))]:
                    conn.execute("DELETE FROM sessions WHERE id_hash = ?", (id_hash,))
                excess = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] - (self._max - 1)
                if excess > 0:
                    conn.execute("DELETE FROM sessions WHERE id_hash IN "
                                 "(SELECT id_hash FROM sessions ORDER BY created_at, rowid LIMIT ?)", (excess,))
                conn.execute("INSERT INTO sessions (id_hash, user_id, email, email_confirmed, created_at, last_seen) "
                             "VALUES (?, ?, ?, ?, ?, ?)",
                             (_hash(sid), user.id, user.email, int(bool(user.email_confirmed)), now, now))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return sid

    def get(self, sid: str | None) -> Session | None:
        """Return a live session for an id, or None if missing or expired (an expired row is deleted)."""
        if not sid:
            return None
        now = self._clock()
        id_hash = _hash(sid)
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id_hash = ?", (id_hash,)).fetchone()
            if row is None:
                return None
            session = _session(row)
            if is_expired(session.created_at, session.last_seen, now,
                          idle_ttl=self._idle_ttl, absolute_ttl=self._absolute_ttl):
                conn.execute("DELETE FROM sessions WHERE id_hash = ?", (id_hash,))
                return None
            if now - session.last_seen >= TOUCH_INTERVAL_SECONDS:
                conn.execute("UPDATE sessions SET last_seen = ? WHERE id_hash = ?", (now, id_hash))
                session.last_seen = now
            return session

    def rotate(self, sid: str) -> str | None:
        """Move a session to a brand-new id (session-fixation defense after login). None if the old id was unknown."""
        if not sid:
            return None
        new_sid = new_session_id()
        with self._write_lock, closing(self._open()) as conn:
            changed = conn.execute("UPDATE sessions SET id_hash = ? WHERE id_hash = ?", (_hash(new_sid), _hash(sid))).rowcount
        return new_sid if changed == 1 else None

    def destroy(self, sid: str | None) -> Session | None:
        """End one session (sign-out). Returns the removed session, if any."""
        if not sid:
            return None
        with self._write_lock, closing(self._open()) as conn:
            rows = conn.execute("DELETE FROM sessions WHERE id_hash = ? RETURNING *", (_hash(sid),)).fetchall()
        return _session(rows[0]) if rows else None

    def destroy_user(self, user_id: str) -> int:
        """End every session of one account (password reset, data deletion). Returns how many ended."""
        with self._write_lock, closing(self._open()) as conn:
            return conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,)).rowcount

    def __len__(self) -> int:
        with closing(self._open()) as conn:
            return conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]

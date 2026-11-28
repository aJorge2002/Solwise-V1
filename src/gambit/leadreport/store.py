"""reports.db: free client reports and the 24 hour market cache (2026-11-28).

A report is found by a cookie token (only its hash is kept) and becomes the signed in visitor's on their first signed in
view. It holds only what the visitor chose (what they sell, one place, one kind) and public facts about public businesses.
Anonymous reports and cached markets are swept after 30 days and 24 hours. ``GAMBIT_REPORTS_DB_PATH`` overrides the
location (default beside gambit.db)."""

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
from typing import Any

from gambit.db.connection import resolve_db_path

DB_FILENAME = "reports.db"
DB_PATH_ENV_VAR = "GAMBIT_REPORTS_DB_PATH"
SCHEMA_VERSION = 1
KEEP_SECONDS = 30 * 24 * 3600
CACHE_SECONDS = 24 * 3600
STUCK_SECONDS = 180          # a report still "running" after this was lost (a restart): shown as failed

_SCHEMA = """
CREATE TABLE reports (
  token_hash TEXT PRIMARY KEY,
  owner_id TEXT,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('running', 'done', 'failed')),
  stage TEXT NOT NULL DEFAULT '',
  inputs TEXT NOT NULL,
  result TEXT
);
CREATE INDEX reports_by_owner ON reports (owner_id, created_at);
CREATE TABLE markets (key TEXT PRIMARY KEY, created_at REAL NOT NULL, market TEXT NOT NULL);
CREATE TABLE days (day TEXT PRIMARY KEY, reports INTEGER NOT NULL DEFAULT 0);
"""


def _hash(token: str) -> str:
    return hashlib.sha256(("report:" + token).encode()).hexdigest()


@dataclass(frozen=True)
class Report:
    token_hash: str
    owner_id: str | None
    created_at: float
    updated_at: float
    status: str
    stage: str
    inputs: dict[str, Any]
    result: dict[str, Any] | None


def _report(row: sqlite3.Row | None) -> Report | None:
    if row is None:
        return None
    return Report(row["token_hash"], row["owner_id"], row["created_at"], row["updated_at"], row["status"], row["stage"],
                  json.loads(row["inputs"]), json.loads(row["result"]) if row["result"] else None)


class ReportStore:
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

    def sweep(self) -> None:
        now = self.clock()
        with self._write() as conn:
            conn.execute("DELETE FROM reports WHERE owner_id IS NULL AND created_at <= ?", (now - KEEP_SECONDS,))
            conn.execute("DELETE FROM markets WHERE created_at <= ?", (now - CACHE_SECONDS,))

    # ------------------------------------------------------------------ reports
    def create(self, inputs: dict[str, Any], owner_id: str | None = None) -> str:
        """A new running report; returns its cookie token (never stored)."""
        self.sweep()
        token, now = secrets.token_urlsafe(32), self.clock()
        with self._write() as conn:
            conn.execute("INSERT INTO reports (token_hash, owner_id, created_at, updated_at, status, inputs) VALUES (?, ?, ?, ?, 'running', ?)",
                         (_hash(token), owner_id, now, now, json.dumps(inputs)))
        return token

    def get(self, token: str | None) -> Report | None:
        if not token or len(token) > 100:
            return None
        return self.by_hash(_hash(token))

    def by_hash(self, token_hash: str) -> Report | None:
        with closing(self._connect()) as conn:
            found = _report(conn.execute("SELECT * FROM reports WHERE token_hash = ?", (token_hash,)).fetchone())
        if found is not None and found.status == "running" and self.clock() - found.updated_at > STUCK_SECONDS:
            self.finish(found.token_hash, None)
            return self.by_hash(token_hash)
        return found

    def latest_for(self, owner_id: str) -> Report | None:
        with closing(self._connect()) as conn:
            return _report(conn.execute("SELECT * FROM reports WHERE owner_id = ? ORDER BY created_at DESC LIMIT 1",
                                        (owner_id,)).fetchone())

    def stage(self, token_hash: str, text: str) -> None:
        with self._write() as conn:
            conn.execute("UPDATE reports SET stage = ?, updated_at = ? WHERE token_hash = ? AND status = 'running'",
                         (text[:160], self.clock(), token_hash))

    def finish(self, token_hash: str, result: dict[str, Any] | None) -> None:
        with self._write() as conn:
            conn.execute("UPDATE reports SET status = ?, result = ?, updated_at = ? WHERE token_hash = ?",
                         ("done" if result is not None else "failed", json.dumps(result) if result is not None else None,
                          self.clock(), token_hash))

    def claim(self, token: str, owner_id: str) -> bool:
        with self._write() as conn:
            return conn.execute("UPDATE reports SET owner_id = ? WHERE token_hash = ? AND owner_id IS NULL",
                                (owner_id, _hash(token))).rowcount == 1

    def delete_owner(self, owner_id: str) -> None:
        with self._write() as conn:
            conn.execute("DELETE FROM reports WHERE owner_id = ?", (owner_id,))

    # ------------------------------------------------------------------ the market cache and the daily cap
    def cached_market(self, key: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT market, created_at FROM markets WHERE key = ?", (key,)).fetchone()
        if row is None or self.clock() - row["created_at"] > CACHE_SECONDS:
            return None
        return json.loads(row["market"])

    def save_market(self, key: str, market: dict[str, Any]) -> None:
        with self._write() as conn:
            conn.execute("INSERT INTO markets (key, created_at, market) VALUES (?, ?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET created_at = excluded.created_at, market = excluded.market",
                         (key, self.clock(), json.dumps(market)))

    def take_daily(self, limit: int) -> bool:
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        with self._write() as conn:
            row = conn.execute("SELECT reports FROM days WHERE day = ?", (day,)).fetchone()
            if row is not None and row["reports"] >= limit:
                return False
            conn.execute("INSERT INTO days (day, reports) VALUES (?, 1) ON CONFLICT(day) DO UPDATE SET reports = reports + 1", (day,))
            conn.execute("DELETE FROM days WHERE day < ?", (time.strftime("%Y-%m-%d", time.gmtime(self.clock() - 7 * 86400)),))
            return True

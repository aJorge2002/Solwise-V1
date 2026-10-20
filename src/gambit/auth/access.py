"""The beta access code (2026-10-20, owner): one shared code, sent to testers by email and set as GAMBIT_ACCESS_CODE.

Anyone may create an account; its first sign-in asks for the code, and an account without one joins the waitlist. Which
accounts are let in is kept here, on Solwise's own server, not in Supabase: the app holds only Supabase's public key, so a
flag kept there could be set by the user. The gate's start time is fixed the first time this file is made, so accounts
from before the gate keep signing in as before."""

from __future__ import annotations

import hmac
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

CODE_ENV_VAR = "GAMBIT_ACCESS_CODE"
MAX_CODE_CHARS = 200


def _normal(code: str | None) -> str:
    return (code or "").strip().casefold()[:MAX_CODE_CHARS]


def code_matches(typed: str | None, expected: str | None) -> bool:
    """True when ``typed`` is the access code, ignoring case and surrounding spaces. No code set opens nothing."""
    want = _normal(expected)
    if not want:
        return False
    return hmac.compare_digest(_normal(typed).encode("utf-8"), want.encode("utf-8"))


class AccessStore:
    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()
        self._started: float | None = None

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS unlocked (user_id TEXT PRIMARY KEY, how TEXT NOT NULL, at TEXT NOT NULL)")
        return conn

    def started_at(self) -> float:
        """Unix seconds when the gate first ran on this server; fixed from then on."""
        if self._started is None:
            with self._lock, closing(self._open()) as conn, conn:
                conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('started_at', ?)", (repr(self._clock()),))
                self._started = float(conn.execute("SELECT value FROM meta WHERE key = 'started_at'").fetchone()[0])
        return self._started

    def is_unlocked(self, user_id: str) -> bool:
        with closing(self._open()) as conn:
            return conn.execute("SELECT 1 FROM unlocked WHERE user_id = ?", (user_id,)).fetchone() is not None

    def unlock(self, user_id: str, how: str) -> None:
        """Let this account in for good. ``how`` records why: 'code', 'existing account' or 'existing sign-in'."""
        with self._lock, closing(self._open()) as conn, conn:
            conn.execute("INSERT OR IGNORE INTO unlocked (user_id, how, at) VALUES (?, ?, ?)",
                         (user_id, how, datetime.now(timezone.utc).isoformat(timespec="seconds")))

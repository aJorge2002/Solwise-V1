"""The landing-page waitlist (2026-10-12, owner's request): email addresses only, in their own small database, once
per address. Never shown to visitors; read only by the owner. A per-visitor limit (memory) and a hidden spam field
keep it clean."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

MAX_EMAIL_CHARS = 254
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
PER_HOUR = 5


def clean_email(raw: str) -> str | None:
    email = (raw or "").strip().lower()
    if not email or len(email) > MAX_EMAIL_CHARS or not _EMAIL.fullmatch(email):
        return None
    return email


class Waitlist:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._seen: dict[str, list[float]] = {}

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("CREATE TABLE IF NOT EXISTS waitlist (email TEXT PRIMARY KEY, joined_at TEXT NOT NULL)")
        return conn

    def allow(self, visitor: str, now: float | None = None) -> bool:
        """At most PER_HOUR sign-ups an hour from one visitor (by address); counts are kept in memory only."""
        now = time.monotonic() if now is None else now
        with self._lock:
            recent = [t for t in self._seen.get(visitor, []) if now - t < 3600]
            if len(recent) >= PER_HOUR:
                self._seen[visitor] = recent
                return False
            recent.append(now)
            self._seen[visitor] = recent
            return True

    def add(self, email: str) -> None:
        with self._lock, closing(self._open()) as conn, conn:
            conn.execute("INSERT OR IGNORE INTO waitlist (email, joined_at) VALUES (?, ?)",
                         (email, datetime.now(timezone.utc).isoformat(timespec="seconds")))

    def count(self) -> int:
        if not self.path.exists():
            return 0
        with closing(self._open()) as conn:
            return conn.execute("SELECT COUNT(*) FROM waitlist").fetchone()[0]

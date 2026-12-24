"""What one person keeps on Discover (``discover.db``, 2026-12-23): saved opportunities and their matching choices.

Apart from the public catalogue, so rebuilding that never touches this and deleting a person never touches that. Every query is
by owner. A saved opportunity keeps its title, organization and link, so it is still shown when the catalogue drops it or cannot
be read.
The résumé's words are not copied here: only the names of skills the person removed or added."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from gambit.opportunities.taxonomy import BY_KEY, DEGREES

FILENAME = "discover.db"
MAX_SAVED = 500
_SCHEMA = """
CREATE TABLE IF NOT EXISTS prefs (owner_id TEXT PRIMARY KEY CHECK (length(owner_id) > 0), matching INTEGER NOT NULL DEFAULT 0, removed TEXT NOT NULL DEFAULT '[]',
  added TEXT NOT NULL DEFAULT '[]', goals TEXT NOT NULL DEFAULT '[]', degree TEXT NOT NULL DEFAULT '', student TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
  subject TEXT NOT NULL DEFAULT '', study TEXT NOT NULL DEFAULT '', level_read TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS saved (owner_id TEXT NOT NULL CHECK (length(owner_id) > 0), opportunity_id TEXT NOT NULL, title TEXT NOT NULL, org TEXT NOT NULL,
  url TEXT NOT NULL, saved_at TEXT NOT NULL, stage TEXT NOT NULL DEFAULT 'saved', note TEXT NOT NULL DEFAULT '', removed_at TEXT NOT NULL DEFAULT '', PRIMARY KEY (owner_id, opportunity_id));
CREATE TABLE IF NOT EXISTS searches (id INTEGER PRIMARY KEY, owner_id TEXT NOT NULL CHECK (length(owner_id) > 0), name TEXT NOT NULL, query TEXT NOT NULL, looked_at TEXT NOT NULL,
  created_at TEXT NOT NULL, UNIQUE (owner_id, query));
"""
MAX_SEARCHES = 20
KEPT_DAYS = 30
MAX_NOTE = 1000
MAX_SUBJECT = 80
# How far one has come, set by the person. Solwise never says an application was sent: it cannot know.
STAGES = {"saved": "Saved", "preparing": "Preparing", "applied": "Applied", "review": "In review", "offer": "Offer or award", "closed": "Not this time"}
FINISHED = ("applied", "review", "offer", "closed")   # its closing date no longer matters


@dataclass(frozen=True)
class Prefs:
    matching: bool = False
    removed: tuple[str, ...] = ()
    added: tuple[str, ...] = ()
    goals: tuple[str, ...] = ()
    degree: str = ""        # "" follows the résumé
    student: str = ""       # "" follows the résumé, "no" is not a student
    subject: str = ""       # what the finished degree is in; "" follows the résumé
    study: str = ""         # what they are studying now; "" follows the résumé
    level_read: str = ""    # which reading of their résumé they said is right, or corrected (``profile.reading``)


def _keys(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(k for k in dict.fromkeys(values) if k in BY_KEY)


class DiscoverStore:
    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = path
        with closing(self._open()) as conn:
            conn.executescript(_SCHEMA)
            for table, column, kind in (("saved", "stage", "TEXT NOT NULL DEFAULT 'saved'"), ("saved", "note", "TEXT NOT NULL DEFAULT ''"), ("saved", "removed_at", "TEXT NOT NULL DEFAULT ''"),
                                        ("prefs", "subject", "TEXT NOT NULL DEFAULT ''"), ("prefs", "study", "TEXT NOT NULL DEFAULT ''"), ("prefs", "level_read", "TEXT NOT NULL DEFAULT ''")):   # added 2026-12-23; only ever added
                if column not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    @staticmethod
    def _owner(owner: str) -> str:
        if not isinstance(owner, str) or not owner:
            raise ValueError("An owner id is required.")
        return owner

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def prefs(self, owner: str) -> Prefs:
        with closing(self._open()) as conn:
            return self._prefs(conn, owner)

    def _prefs(self, conn: sqlite3.Connection, owner: str) -> Prefs:
        r = conn.execute("SELECT * FROM prefs WHERE owner_id = ?", (self._owner(owner),)).fetchone()
        if r is None:
            return Prefs()
        return Prefs(bool(r["matching"]), *(_keys(json.loads(r[k])) for k in ("removed", "added", "goals")), r["degree"], r["student"], r["subject"], r["study"], r["level_read"])

    def set_prefs(self, owner: str, prefs: Prefs) -> None:
        self.change_prefs(owner, lambda _: prefs)

    def change_prefs(self, owner: str, change: Callable[[Prefs], Prefs]) -> Prefs:
        """Read, changed and written as one step, so two presses at the same moment both count."""
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                new = change(self._prefs(conn, owner))
                degree = new.degree if new.degree in DEGREES else ""
                student = new.student if new.student in ("undergraduate", "graduate", "no") else ""
                conn.execute("INSERT OR REPLACE INTO prefs (owner_id, matching, removed, added, goals, degree, student, updated_at, subject, study, level_read) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (self._owner(owner), int(new.matching), *(json.dumps(_keys(v)) for v in (new.removed, new.added, new.goals)), degree, student, self._now(), *(" ".join(str(v or "").split())[:MAX_SUBJECT] for v in (new.subject, new.study)), str(new.level_read or "")[:40]))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return new

    def saved(self, owner: str) -> list[dict[str, Any]]:
        with closing(self._open()) as conn:
            return [dict(r) for r in conn.execute("SELECT opportunity_id, title, org, url, saved_at, stage, note FROM saved WHERE owner_id = ? AND removed_at = '' ORDER BY saved_at DESC, rowid DESC", (self._owner(owner),))]

    def find_saved(self, owner: str, words: str, limit: int) -> list[dict[str, Any]]:
        """Saved ones whose title or organization has the words, newest first."""
        like = "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        with closing(self._open()) as conn:
            return [dict(r) for r in conn.execute("SELECT opportunity_id, title, org FROM saved WHERE owner_id = ? AND removed_at = '' AND (title LIKE ? ESCAPE '\\' OR org LIKE ? ESCAPE '\\') ORDER BY saved_at DESC, rowid DESC LIMIT ?",
                                                  (self._owner(owner), like, like, limit))]

    def saved_ids(self, owner: str) -> frozenset[str]:
        with closing(self._open()) as conn:
            return frozenset(r[0] for r in conn.execute("SELECT opportunity_id FROM saved WHERE owner_id = ? AND removed_at = ''", (self._owner(owner),)))

    def save(self, owner: str, o: dict[str, Any]) -> bool:
        """False when the list is full. Saving twice changes nothing; one removed within 30 days comes back with its note and stage."""
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            full = conn.execute("SELECT count(*) FROM saved WHERE owner_id = ? AND removed_at = ''", (self._owner(owner),)).fetchone()[0] >= MAX_SAVED
            if not full:
                conn.execute("INSERT OR IGNORE INTO saved (owner_id, opportunity_id, title, org, url, saved_at) VALUES (?, ?, ?, ?, ?, ?)", (owner, o["id"], o["title"], o["org"], o["url"], self._now()))
                conn.execute("UPDATE saved SET removed_at = '' WHERE owner_id = ? AND opportunity_id = ?", (owner, o["id"]))
            conn.execute("COMMIT")
        return not full

    def unsave(self, owner: str, oid: str) -> None:
        """Out of the list at once. Its note and stage are kept for 30 days, so one press can be taken back."""
        old = (datetime.now(timezone.utc) - timedelta(days=KEPT_DAYS)).isoformat(timespec="seconds")
        with closing(self._open()) as conn:
            conn.execute("UPDATE saved SET removed_at = ? WHERE owner_id = ? AND opportunity_id = ? AND removed_at = ''", (self._now(), self._owner(owner), oid))
            conn.execute("DELETE FROM saved WHERE removed_at <> '' AND removed_at < ?", (old,))

    def set_stage(self, owner: str, oid: str, stage: str, note: str) -> bool:
        """False when it is not one of the owner's saved ones, or not a stage."""
        if stage not in STAGES:
            return False
        with closing(self._open()) as conn:
            return conn.execute("UPDATE saved SET stage = ?, note = ? WHERE owner_id = ? AND opportunity_id = ? AND removed_at = ''", (stage, str(note or "").strip()[:MAX_NOTE], self._owner(owner), oid)).rowcount == 1

    def searches(self, owner: str) -> list[dict[str, Any]]:
        with closing(self._open()) as conn:
            return [dict(r) for r in conn.execute("SELECT id, name, query, looked_at, created_at FROM searches WHERE owner_id = ? ORDER BY id", (self._owner(owner),))]

    def keep_search(self, owner: str, name: str, query: str, today: str) -> int:
        """The id of the kept search; the same search is kept once. 0 when the list is full."""
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT id FROM searches WHERE owner_id = ? AND query = ?", (self._owner(owner), query)).fetchone()
            if row is None and conn.execute("SELECT count(*) FROM searches WHERE owner_id = ?", (owner,)).fetchone()[0] < MAX_SEARCHES:
                conn.execute("INSERT INTO searches (owner_id, name, query, looked_at, created_at) VALUES (?, ?, ?, ?, ?)", (owner, " ".join(name.split())[:120], query, today, self._now()))
                row = conn.execute("SELECT id FROM searches WHERE owner_id = ? AND query = ?", (owner, query)).fetchone()
            conn.execute("COMMIT")
        return row["id"] if row else 0

    def looked(self, owner: str, search_id: int, today: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("UPDATE searches SET looked_at = ? WHERE owner_id = ? AND id = ?", (today, self._owner(owner), search_id))

    def drop_search(self, owner: str, search_id: int) -> bool:
        with closing(self._open()) as conn:
            return conn.execute("DELETE FROM searches WHERE owner_id = ? AND id = ?", (self._owner(owner), search_id)).rowcount == 1

    def delete_owner(self, owner: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            for table in ("prefs", "saved", "searches"):
                conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (self._owner(owner),))   # noqa: S608 - fixed names
            conn.execute("COMMIT")

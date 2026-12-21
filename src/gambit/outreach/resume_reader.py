"""The first résumé reader (2026-12-18): a pasted résumé, its experience bullets as exact excerpts, and the user's
decision on each.

Nothing is fetched or sent to an AI: the user pastes text, or uploads a PDF or Word file whose text is read on this
computer and shown for review first (resume_upload.py), and ``find_excerpts`` marks short bullet lines locally. An excerpt is always the exact characters of the paste
(``text[start:end]``), wording and punctuation unchanged, shown beside the lines around it so the user can check it.

Only an explicit Approve turns an excerpt into a sender fact (the route adds it to the existing sender facts, once:
approving it again adds nothing). Pending and rejected excerpts stay here and never reach the draft writer, which
reads only the sender's approved facts.

The store (``resume_reader.db`` beside ``outreach.db``) keeps one résumé per owner with its excerpts; every query
filters by owner, and ``delete_owner`` is part of Delete all data. Deleting the résumé removes the pasted text and every
excerpt row; an approved excerpt lives on as a sender fact until the user removes it.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

__all__ = ["MAX_RESUME_CHARS", "RESUME_DB_FILENAME", "Excerpt", "ResumeStore", "find_excerpts"]

RESUME_DB_FILENAME = "resume_reader.db"
MAX_RESUME_CHARS = 20_000
MAX_EXCERPT_CHARS = 240   # the sender fact limit: an excerpt is offered only when it fits whole
MIN_EXCERPT_WORDS = 3
# A bullet line: optional indent, a bullet mark (or "1." / "1)"), a space, then the excerpt up to the line's end.
# 2026-12-18: PDFs exported from word processors often use the filled circle U+25CF and a nonbreaking space U+00A0
# after the mark. The mark and that spacing only locate the excerpt; the excerpt is still the exact slice after them.
_BULLET = re.compile(r"^[ \t]*(?:[-*•‣◦·–—\u25cf]|\d{1,2}[.)])[ \t\u00a0]+(?P<body>\S[^\r\n]*?)[ \t]*\r?$", re.M)


@dataclass(frozen=True)
class Excerpt:
    start: int
    end: int
    text: str       # exactly text[start:end] of the paste
    context: str    # the nearest line above that is not a bullet, through the excerpt's own line

    @property
    def id(self) -> str:
        return hashlib.sha256(f"{self.start}:{self.end}:{self.text}".encode("utf-8")).hexdigest()[:12]


def _line_bounds(text: str, at: int) -> tuple[int, int]:
    start = text.rfind("\n", 0, at) + 1
    end = text.find("\n", at)
    return start, len(text) if end < 0 else end


def find_excerpts(text: str) -> list[Excerpt]:
    """Short experience bullets in ``text``, each as the exact characters of the paste, in order."""
    out: list[Excerpt] = []
    for match in _BULLET.finditer(text):
        start, end = match.span("body")
        body = text[start:end]
        if len(body) > MAX_EXCERPT_CHARS or len(body.split()) < MIN_EXCERPT_WORDS:
            continue
        line_start, line_end = _line_bounds(text, start)
        context_start, pos = line_start, line_start
        while pos > 0:   # back to the nearest non-blank line that is not itself a bullet (a heading, a job title)
            above_start = text.rfind("\n", 0, pos - 1) + 1
            above = text[above_start:pos - 1].rstrip("\r")
            if above.strip() and not _BULLET.match(above):
                context_start = above_start
                break
            pos = above_start
        out.append(Excerpt(start, end, body, text[context_start:line_end].rstrip("\r")))
    return out


class ResumeStore:
    """One pasted résumé per owner and the user's decision on each excerpt. Nothing else is kept here."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = path
        with closing(self._open()) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS resumes (owner_id TEXT PRIMARY KEY CHECK (length(owner_id) > 0), "
                         "resume_id TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS excerpts (owner_id TEXT NOT NULL CHECK (length(owner_id) > 0), "
                         "resume_id TEXT NOT NULL, excerpt_id TEXT NOT NULL, position INTEGER NOT NULL, "
                         "start INTEGER NOT NULL, end INTEGER NOT NULL, text TEXT NOT NULL, context TEXT NOT NULL, "
                         "status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')), "
                         "decided_at TEXT NOT NULL DEFAULT '', PRIMARY KEY (owner_id, resume_id, excerpt_id))")

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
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
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def get(self, owner: str) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM resumes WHERE owner_id = ?", (self._owner(owner),)).fetchone()
            if row is None:
                return None
            rows = conn.execute("SELECT * FROM excerpts WHERE owner_id = ? AND resume_id = ? ORDER BY position",
                                (owner, row["resume_id"])).fetchall()
        return {"id": row["resume_id"], "text": row["text"], "created_at": row["created_at"],
                "excerpts": [{"id": r["excerpt_id"], "start": r["start"], "end": r["end"], "text": r["text"],
                              "context": r["context"], "status": r["status"], "decided_at": r["decided_at"]}
                             for r in rows]}

    def add(self, owner: str, text: str) -> bool:
        """Save the owner's one résumé and its excerpts. False (nothing changed) when they already have one."""
        resume_id = secrets.token_hex(6)
        found = find_excerpts(text)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("INSERT OR IGNORE INTO resumes (owner_id, resume_id, text, created_at) VALUES (?, ?, ?, ?)",
                               (self._owner(owner), resume_id, text, self._now()))
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                return False
            conn.executemany("INSERT INTO excerpts (owner_id, resume_id, excerpt_id, position, start, end, text, context) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                             [(owner, resume_id, e.id, i, e.start, e.end, e.text, e.context) for i, e in enumerate(found)])
            conn.execute("COMMIT")
        return True

    def replace(self, owner: str, resume_id: str, text: str) -> bool:
        """Swap the owner's résumé ``resume_id`` for ``text`` in one transaction (2026-12-18, uploads): the old text and
        every one of its excerpt rows go, the new text's excerpts start pending. False (nothing changed) when
        ``resume_id`` is no longer the owner's résumé. Sender facts approved from the old one are not touched."""
        new_id = secrets.token_hex(6)
        found = find_excerpts(text)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("DELETE FROM resumes WHERE owner_id = ? AND resume_id = ?", (self._owner(owner), resume_id))
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                return False
            conn.execute("DELETE FROM excerpts WHERE owner_id = ? AND resume_id = ?", (owner, resume_id))
            conn.execute("INSERT INTO resumes (owner_id, resume_id, text, created_at) VALUES (?, ?, ?, ?)",
                         (owner, new_id, text, self._now()))
            conn.executemany("INSERT INTO excerpts (owner_id, resume_id, excerpt_id, position, start, end, text, context) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                             [(owner, new_id, e.id, i, e.start, e.end, e.text, e.context) for i, e in enumerate(found)])
            conn.execute("COMMIT")
        return True

    def remember_passage(self, owner: str, resume_id: str, passage: dict[str, Any]) -> None:
        """Keep a dynamically matched passage only when the owner acts on it, against the same résumé."""
        with closing(self._open()) as conn:
            conn.execute("INSERT OR IGNORE INTO excerpts (owner_id, resume_id, excerpt_id, position, start, end, text, context) "
                         "SELECT owner_id, resume_id, ?, ?, ?, ?, ?, ? FROM resumes WHERE owner_id = ? AND resume_id = ? "
                         "AND substr(text, ?, ?) = ?",
                         (passage["id"], passage["start"], passage["start"], passage["end"], passage["text"],
                          passage["context"], self._owner(owner), resume_id, passage["start"] + 1,
                          passage["end"] - passage["start"], passage["text"]))

    def excerpt(self, owner: str, resume_id: str, excerpt_id: str) -> dict[str, Any] | None:
        """The excerpt, only while it belongs to the owner's current résumé ``resume_id``."""
        with closing(self._open()) as conn:
            row = conn.execute("SELECT e.* FROM excerpts e JOIN resumes r ON r.owner_id = e.owner_id AND "
                               "r.resume_id = e.resume_id WHERE e.owner_id = ? AND e.resume_id = ? AND e.excerpt_id = ?",
                               (self._owner(owner), resume_id, excerpt_id)).fetchone()
        return None if row is None else {"id": row["excerpt_id"], "text": row["text"], "status": row["status"]}

    def decide(self, owner: str, resume_id: str, excerpt_id: str, status: str) -> bool:
        """Record ``status`` (approved, rejected or pending) on one excerpt of the owner's current résumé."""
        if status not in ("approved", "rejected", "pending"):
            raise ValueError(status)
        with closing(self._open()) as conn:
            cur = conn.execute("UPDATE excerpts SET status = ?, decided_at = ? WHERE owner_id = ? AND resume_id = ? "
                               "AND excerpt_id = ? AND EXISTS (SELECT 1 FROM resumes r WHERE r.owner_id = ? AND "
                               "r.resume_id = ?)",
                               (status, self._now() if status != "pending" else "", self._owner(owner), resume_id,
                                excerpt_id, owner, resume_id))
        return cur.rowcount == 1

    def delete(self, owner: str, resume_id: str) -> bool:
        """Remove the owner's résumé ``resume_id`` and every excerpt row. False when it is no longer that one."""
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("DELETE FROM resumes WHERE owner_id = ? AND resume_id = ?", (self._owner(owner), resume_id))
            conn.execute("DELETE FROM excerpts WHERE owner_id = ? AND resume_id = ?", (owner, resume_id))
            conn.execute("COMMIT")
        return cur.rowcount == 1

    def delete_owner(self, owner: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM resumes WHERE owner_id = ?", (self._owner(owner),))
            conn.execute("DELETE FROM excerpts WHERE owner_id = ?", (owner,))
            conn.execute("COMMIT")

"""Shared research cache (2026-12-08, owner: "add caching like Explee" — quality and quantity at little cost).

Public facts about public businesses are worth keeping: a research brief or a list of businesses found by web search is
the same for every Solwise user who asks the same question within a few weeks. This store keeps them in
``outreach_cache.db`` beside the other stores, shared by all owners, so a repeat costs no AI call.

What is kept (nothing else): for a brief, the answer lines and the page text that supported them, keyed by the business
(its website's domain, else its name and area) and the offer being sold; for a search, the businesses found (name,
website, listing page, phone and address as cited), keyed by the search request without the "already found" list. No
owner id, user, run, contact choice, draft, send or suppression is ever stored here; those stay in ``outreach.db``.
Entries expire (briefs after ``BRIEF_DAYS``, searches after ``SEARCH_DAYS``) and are purged on open.
``GAMBIT_OUTREACH_CACHE=off`` turns the cache off."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gambit.db.connection import default_db_path, resolve_db_path

DB_FILENAME = "outreach_cache.db"
SWITCH_VAR = "GAMBIT_OUTREACH_CACHE"
BRIEF_DAYS = 30
SEARCH_DAYS = 14
MAX_PAYLOAD = 400_000   # bytes per entry
_DAY = 86_400

_SCHEMA = """
CREATE TABLE IF NOT EXISTS briefs (key TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS searches (key TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL NOT NULL);
"""


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def _hash(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def business_key(name: str, domain: str, place: str) -> str:
    """A business is its website's domain; without one, its name in its area."""
    return f"site:{domain.lower()}" if domain else f"name:{_words(name)}|{_words(place)}"


def offer_key(service: str) -> str:
    """The offer, ignoring case, punctuation and word order ("Web design" == "design, web")."""
    return " ".join(sorted(set(_words(service).split())))


class ResearchCache:
    def __init__(self, path: str | Path | None = None, *, clock: Any = time.time) -> None:
        self.path = resolve_db_path(path) if path else resolve_db_path(default_db_path().with_name(DB_FILENAME))
        self._clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(_SCHEMA)
            now = self._clock()
            conn.execute("DELETE FROM briefs WHERE created < ?", (now - BRIEF_DAYS * _DAY,))
            conn.execute("DELETE FROM searches WHERE created < ?", (now - SEARCH_DAYS * _DAY,))

    @classmethod
    def from_env(cls, environ: Mapping[str, str], path: str | Path | None = None) -> ResearchCache | None:
        if str(environ.get(SWITCH_VAR) or "").strip().lower() in ("off", "0", "no", "false"):
            return None
        return cls(path)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def _get(self, table: str, key: str, days: int) -> tuple[Any, float] | None:
        try:
            with self._conn() as conn:
                row = conn.execute(f"SELECT payload, created FROM {table} WHERE key = ?", (key,)).fetchone()  # noqa: S608
        except sqlite3.Error:
            return None   # a cache problem never stops a run: it just pays for the call
        if row is None or row[1] < self._clock() - days * _DAY:
            return None
        try:
            return json.loads(row[0]), float(row[1])
        except ValueError:
            return None

    def _put(self, table: str, key: str, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False)
        if len(payload.encode("utf-8")) > MAX_PAYLOAD:
            return
        try:
            with self._conn() as conn:
                conn.execute(f"INSERT OR REPLACE INTO {table} (key, payload, created) VALUES (?, ?, ?)",  # noqa: S608
                             (key, payload, self._clock()))
        except sqlite3.Error:
            pass

    # ---- briefs: {"text": answer lines, "citations": [{url, title, cited_text}]}
    def get_brief(self, business: str, service: str) -> dict[str, Any] | None:
        got = self._get("briefs", _hash(business, offer_key(service)), BRIEF_DAYS)
        return got[0] if got and isinstance(got[0], dict) else None

    def put_brief(self, business: str, service: str, raw: dict[str, Any]) -> None:
        text = str(raw.get("text") or "")
        if not text.strip():
            return   # a failed or empty answer is never kept: the next run may do better
        citations = [{"url": str(c.get("url") or ""), "title": str(c.get("title") or ""),
                      "cited_text": str(c.get("cited_text") or "")} for c in raw.get("citations") or [] if isinstance(c, dict)]
        self._put("briefs", _hash(business, offer_key(service)), {"text": text, "citations": citations})

    # ---- searches: a list of candidate dicts (name, website, source, phone, address, listing_url)
    def get_search(self, query: str) -> list[dict[str, Any]] | None:
        got = self._get("searches", _hash(_words(query)), SEARCH_DAYS)
        return [c for c in got[0] if isinstance(c, dict)] if got and isinstance(got[0], list) else None

    def put_search(self, query: str, candidates: list[dict[str, Any]]) -> None:
        if candidates:
            self._put("searches", _hash(_words(query)), candidates)

    def counts(self) -> dict[str, int]:
        with self._conn() as conn:
            return {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in ("briefs", "searches")}  # noqa: S608

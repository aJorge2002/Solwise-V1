"""Public website pages read for a Leads search, kept for a week and shared by every search (2026-12-21).

Reading websites is nearly all the time a free search takes. The pages of a business that was read in the last
``DAYS`` days are reused, so a repeat or an overlapping search answers in seconds. Kept: the page address and its HTML,
exactly what the safe reader returned after robots.txt allowed it. Never kept: owners, searches, decisions, drafts, or
a site that could not be read (it is tried again). Judging always runs afresh on the pages, so a rule change applies at
once. ``pages.db`` can be deleted at any time; ``GAMBIT_PAGE_CACHE=off`` turns it off."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import zlib
from collections.abc import Callable, Mapping
from contextlib import closing
from pathlib import Path

from gambit.research.safe_fetch import FetchedPage

log = logging.getLogger(__name__)
DB_FILENAME = "outreach_pages.db"
SWITCH_VAR = "GAMBIT_PAGE_CACHE"
DAYS = 7
MAX_SITES = 20_000        # about 1 to 2 GB at most; the oldest go first
MAX_BYTES = 1_000_000     # compressed, per site
_TRIM_EVERY = 200


class PageCache:
    def __init__(self, path: str | Path, *, clock: Callable[[], float] = time.time, max_sites: int = MAX_SITES) -> None:
        self.path, self._clock, self.max_sites, self._puts = Path(path), clock, max_sites, 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._open()) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS sites (url TEXT PRIMARY KEY, pages BLOB NOT NULL, created REAL NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS sites_created ON sites (created)")
            conn.execute("DELETE FROM sites WHERE created < ?", (self._clock() - DAYS * 86_400,))

    @classmethod
    def from_env(cls, environ: Mapping[str, str], path: str | Path) -> PageCache | None:
        if str(environ.get(SWITCH_VAR) or "").strip().lower() in ("off", "0", "no", "false"):
            return None
        try:
            return cls(path)
        except (OSError, sqlite3.Error):   # a cache problem never stops a search
            log.warning("The website page cache could not be opened")
            return None

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    def get(self, url: str) -> list[FetchedPage] | None:
        try:
            with closing(self._open()) as conn:
                row = conn.execute("SELECT pages FROM sites WHERE url = ? AND created >= ?",
                                   (url, self._clock() - DAYS * 86_400)).fetchone()
            return [FetchedPage(url=u, html=h) for u, h in json.loads(zlib.decompress(row[0]))] if row else None
        except (sqlite3.Error, ValueError, zlib.error):
            return None

    def put(self, url: str, pages: list[FetchedPage]) -> None:
        blob = zlib.compress(json.dumps([[p.url, p.html] for p in pages], ensure_ascii=False).encode("utf-8", "replace"), 3)
        if not pages or len(blob) > MAX_BYTES:
            return
        try:
            with closing(self._open()) as conn, conn:
                conn.execute("INSERT OR REPLACE INTO sites VALUES (?, ?, ?)", (url, blob, self._clock()))
                self._puts += 1
                if self._puts % _TRIM_EVERY == 0 or self.max_sites < _TRIM_EVERY:
                    conn.execute("DELETE FROM sites WHERE rowid IN (SELECT rowid FROM sites ORDER BY created DESC, rowid DESC "
                                 "LIMIT -1 OFFSET ?)", (self.max_sites,))
        except sqlite3.Error:
            log.info("A website's pages could not be saved")

    def count(self) -> int:
        with closing(self._open()) as conn:
            return int(conn.execute("SELECT count(*) FROM sites").fetchone()[0])


class Recording:
    """A site reader that remembers the pages it returned, in order."""

    def __init__(self, inner: object) -> None:
        self.inner, self.got = inner, []
        if hasattr(inner, "outreach_start"):
            self.outreach_start = self._start

    def same_site(self, url: str) -> bool:
        return self.inner.same_site(url)   # type: ignore[attr-defined]

    def fetch_page(self, url: str) -> FetchedPage:
        page = self.inner.fetch_page(url)   # type: ignore[attr-defined]
        self.got.append(page)
        return page

    def _start(self, url: str) -> tuple[FetchedPage, bool]:
        page, large = self.inner.outreach_start(url)   # type: ignore[attr-defined]
        self.got.append(page)
        return page, large


def read_site(fetcher_factory: Callable[[str], object], url: str, pages: PageCache | None) -> list:
    """A business's parsed pages: the saved ones when it was read this week, else read now and saved."""
    from gambit.outreach.htmlparse import parse
    from gambit.outreach.sources import collect_pages
    saved = pages.get(url) if pages is not None else None
    if saved:
        return [parse(p.url, p.html) for p in saved]
    fetcher = Recording(fetcher_factory(url)) if pages is not None else fetcher_factory(url)
    out = collect_pages(fetcher, url, outreach=True)
    if pages is not None:
        pages.put(url, fetcher.got)
    return out

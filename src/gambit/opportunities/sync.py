"""Bring the catalogue up to date: ``python -m gambit.opportunities.sync`` (2026-12-23). Free and official sources only.

Each unit is read and saved on its own, so one that fails stops nobody and closes nothing. A partial or odd answer is a failure:
an empty list, a list cut short, more than a few unreadable postings, or most of a list gone at once (believed on a second day).
Run it once a day at most: never more than four requests at the same moment. An item's own page is asked for only when it is new,
its line in the list changed, or two weeks have passed; what it said is kept, and read again each time with today's rules."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from typing import Any

from gambit.opportunities import sources, tagging
from gambit.opportunities.catalog import Catalog, CatalogUnreadable, configured_path, local_day

WORKERS = 4             # polite: four requests at once at most, whatever is being read
MOST_REQUESTS = 6_000   # in one run; a first run took about 2,200 on 2026-12-23
REREAD_DAYS = 14
GRANTS = "grants_gov"


@dataclass
class UnitReport:
    unit: str
    ok: bool
    listed: int = 0
    kept: int = 0
    skipped: int = 0
    bad: int = 0
    message: str = ""


def _digest(*values: Any) -> str:
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:16]


_MANY = "most of what it listed is gone at once; waiting for a second day before closing any"


def _believe(cat: Catalog, unit: str, today: str, listed: int, still: set[str], unreadable: int) -> None:
    """Raise when an answer is not to be trusted: what is open stays open until a source clearly says otherwise. ``still`` are the ids
    of our records that the source still lists."""
    live = cat.live(unit)
    if not listed and live:
        raise sources.SourceError("it answered with nothing; nothing was changed")
    if unreadable > max(2, listed // 10) or (unreadable and unreadable == listed):
        raise sources.SourceError(f"{unreadable} of {listed} postings could not be read; nothing was changed")
    gone = live - still
    if len(gone) >= 5 and 2 * len(gone) > len(live):
        last = cat.last_run(unit)
        if not (last and not last["ok"] and last["message"] == _MANY and last["at"] < today):
            raise sources.SourceError(_MANY)


def _board(cat: Catalog, http: Any, today: str, system: str, board: str, org: str) -> UnitReport:
    unit = f"{system}:{board}"
    if system == "smartrecruiters":
        return _smart(cat, http, today, unit, board, org)
    held = cat.members(unit)
    read = sources.read_board(http, system, board, org, today, held)
    seen = {r["external_id"] for r in read.records} | {held.get(i, i) for i in read.unread}
    left = {held.get(i, i) for i in read.left_out}
    _believe(cat, unit, today, read.listed, seen | left, read.bad)
    cat.save(unit, read.records, seen=seen, today=today, run=(read.listed, len(read.records), read.skipped, read.bad), left_out=left - seen)
    return UnitReport(unit, True, read.listed, len(read.records), read.skipped, read.bad)


def _pages(cat: Catalog, http: Any, unit: str, today: str, listed: dict[str, Any], line: Callable[[Any], str], fetch: Callable[[Any], Any]) -> tuple[dict[str, Any], int]:
    """(what each listed item's page says, how many could not be read today). One that fails keeps its last page, or waits for the
    next run when it never had one."""
    kept = cat.pages(unit)

    def due(i: str) -> bool:
        old = kept.get(i)
        return old is None or old[0] != line(listed[i]) or (date.fromisoformat(today) - date.fromisoformat(old[1])).days >= REREAD_DAYS

    def read(i: str) -> Any:
        try:
            return fetch(listed[i])
        except (sources.SourceError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
            return None
    wanted = [i for i in listed if due(i)]
    with ThreadPoolExecutor(WORKERS) as pool:
        new = {i: page for i, page in zip(wanted, pool.map(read, wanted)) if page is not None}
    cat.keep_pages(unit, {i: (line(listed[i]), page) for i, page in new.items()}, listed, today)
    return {i: new[i] if i in new else kept[i][2] for i in listed if i in new or i in kept}, len(wanted) - len(new)


def _smart(cat: Catalog, http: Any, today: str, unit: str, board: str, org: str) -> UnitReport:
    """The list says what is open; each posting's text is on its own page."""
    rows, held = sources.list_smart(http, board), cat.members(unit)
    listed = {str(r["id"]): r for r in rows if r.get("id")}
    _believe(cat, unit, today, len(rows), {held[i] for i in listed if i in held}, len(rows) - len(listed))
    wanted = {i: r for i, r in listed.items() if tagging.role_kind(str(r.get("name") or ""), (r.get("function") or {}).get("label") or "")}
    pages, bad = _pages(cat, http, unit, today, wanted, lambda r: _digest(r.get("name"), r.get("releasedDate"), r.get("location")), lambda r: sources.fetch_smart(http, board, r, today))
    lines = {i: [tuple(x) for x in page[1]] for i, page in pages.items()}
    shared = sources.shared_lines([(pages[i][0]["title"], lines[i]) for i in pages])
    jobs, unread = [], [i for i in wanted if i not in pages]
    for i, (raw, _) in pages.items():
        try:
            made = sources.make_smart(org, raw, lines[i], shared)
        except ValueError:
            unread.append(i)
            continue
        if made:
            jobs.append(made)
    good = sources.merge_places(jobs, held)
    seen = {r["external_id"] for r in good} | {held.get(i, i) for i in unread}
    skipped = len(listed) - len(jobs) - len(unread)
    cat.save(unit, good, seen=seen, today=today, run=(len(rows), len(good), skipped, bad), left_out={held[i] for i in listed if i in held} - seen)
    return UnitReport(unit, True, len(rows), len(good), skipped, bad)


def _grants(cat: Catalog, http: Any, today: str) -> UnitReport:
    hits = sources.list_grants(http)
    _believe(cat, GRANTS, today, len(hits), set(hits), 0)
    pages, bad = _pages(cat, http, GRANTS, today, hits, lambda h: _digest(*(h.get(k) for k in ("title", "closeDate", "openDate", "oppStatus", "docType"))), lambda h: sources.fetch_grant(http, h))
    good, left = [], []
    for i, page in pages.items():
        try:
            made = sources.make_grant(hits[i], page)
            if made is None:
                left.append(i)
            else:
                good.append(made)
        except (KeyError, TypeError, ValueError, AttributeError):
            bad += 1
    cat.save(GRANTS, good, seen=set(hits) - set(left), today=today, run=(len(hits), len(good), len(left), bad), left_out=left)
    return UnitReport(GRANTS, True, len(hits), len(good), len(left), bad)


def _polite(http: Any, stop: Callable[[], bool]) -> Any:
    """The same call with one shared limit: four at a time over every source, and a ceiling for the whole run."""
    gate = threading.BoundedSemaphore(WORKERS)

    def call(url: str, body: dict | None = None) -> Any:
        with gate:
            if stop():
                raise sources.SourceError("too many requests in one run; the rest waits for the next one")
            return http(url, body)
    return call


def run(cat: Catalog, http: Any = sources.get_json, *, today: str | None = None, boards: Iterable[tuple[str, str, str]] = sources.BOARDS,
        only: str | None = None) -> list[UnitReport]:
    today, count, lock = today or local_day(), [0], threading.Lock()

    def full() -> bool:
        with lock:
            count[0] += 1
            return count[0] > MOST_REQUESTS
    http = _polite(http, full)
    jobs = [] if only == GRANTS else [(f"{s}:{b}", lambda s=s, b=b, o=o: _board(cat, http, today, s, b, o)) for s, b, o in boards]
    if only != "boards":
        jobs.append((GRANTS, lambda: _grants(cat, http, today)))

    def one(job: tuple[str, Any]) -> UnitReport:
        unit, work = job
        try:
            return work()
        except sources.SourceError as e:
            message = str(e)
        except Exception as e:   # noqa: BLE001 - one source's surprise never stops the others
            message = f"unexpected answer ({type(e).__name__})"
        try:
            cat.failed(unit, today, message)
        except sqlite3.Error:   # the file is busy or full: the report below still says what went wrong
            pass
        return UnitReport(unit, False, message=message)

    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(one, jobs))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", help="the catalogue file (default: GAMBIT_OPPORTUNITIES_DB)")
    parser.add_argument("--only", choices=("boards", GRANTS))
    args = parser.parse_args(argv)
    path = args.path or configured_path(os.environ)
    if not path:
        parser.error("name a file, or set GAMBIT_OPPORTUNITIES_DB")
    try:
        cat = Catalog(path)
    except CatalogUnreadable as e:
        print(e)
        return 2
    reports = run(cat, only=args.only)
    for r in reports:
        print(f"{'ok  ' if r.ok else 'FAIL'} {r.unit:45} listed {r.listed:5}  kept {r.kept:5}  not science {r.skipped:4}  unreadable {r.bad:3}  {r.message}")
    print(f"{sum(r.kept for r in reports)} records read, {sum(not r.ok for r in reports)} of {len(reports)} sources failed")
    return 1 if any(not r.ok for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())

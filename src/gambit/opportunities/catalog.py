"""The public catalogue of opportunities (``opportunities.db``, 2026-12-23). Built by ``sync``, a command; pages only read it.

It holds public facts from official sources and no person's data. A record keeps when it was first and last seen, so its
status is worked out for today and never frozen: *open* while its source still lists it, *unconfirmed* when the source has not
been read for a week, *closed* when its deadline passed, the source took it down, or nobody has seen it there for two months.
Sources that give a list and then one page for each item have those pages kept too (``pages``): every run reads them all again
with today's rules, and asks the source only for what is new, changed or two weeks old.
What a source sends is cleaned once, here, before it is kept: a page can show any record without checking it again."""

from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from gambit.opportunities.taxonomy import APPLICANTS, BY_KEY, CAREERS, SHORT_NAMES, SUBJECTS

DB_VAR = "GAMBIT_OPPORTUNITIES_DB"
SHAPE = "4"          # raise it when a table changes: a file of another shape is not read, and the sync asks for a new one
STALE_DAYS = 7
GONE_DAYS = 60       # an employer that emptied or left its board is never read again: closed after this long unseen
OLD_DAYS = 3 * 365   # a notice this old with no closing date is asked about, not called open
LEFT_OUT = "left_out"   # source_status of one still listed there that is no longer a science role, or asks only for information
_COLUMNS = ("source", "external_id", "unit", "type", "title", "org", "url", "place", "work", "posted", "deadline", "source_status", "pay_min", "pay_max",
            "pay_currency", "pay_period", "award_min", "award_max", "summary", "body")
_TRACKED = ("title", "deadline", "source_status")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS opportunities (id TEXT PRIMARY KEY, source TEXT NOT NULL, external_id TEXT NOT NULL, unit TEXT NOT NULL, type TEXT NOT NULL,
  title TEXT NOT NULL, org TEXT NOT NULL, url TEXT NOT NULL, place TEXT NOT NULL, work TEXT NOT NULL, posted TEXT NOT NULL, deadline TEXT NOT NULL,
  source_status TEXT NOT NULL, pay_min REAL, pay_max REAL, pay_currency TEXT NOT NULL, pay_period TEXT NOT NULL, award_min REAL, award_max REAL,
  summary TEXT NOT NULL, body TEXT NOT NULL, states TEXT NOT NULL, facts TEXT NOT NULL, tags TEXT NOT NULL, hash TEXT NOT NULL,
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, read_at TEXT NOT NULL, gone_at TEXT NOT NULL DEFAULT '', UNIQUE (source, external_id));
CREATE INDEX IF NOT EXISTS opportunities_unit ON opportunities (unit);
CREATE INDEX IF NOT EXISTS opportunities_org ON opportunities (org);
CREATE TABLE IF NOT EXISTS tags (id TEXT NOT NULL, facet TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (facet, value, id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS tags_id ON tags (id);
CREATE TABLE IF NOT EXISTS revisions (id TEXT NOT NULL, at TEXT NOT NULL, field TEXT NOT NULL, old TEXT NOT NULL, new TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS revisions_id ON revisions (id);
CREATE TABLE IF NOT EXISTS runs (unit TEXT NOT NULL, at TEXT NOT NULL, ok INTEGER NOT NULL, listed INTEGER NOT NULL, kept INTEGER NOT NULL, skipped INTEGER NOT NULL,
  bad INTEGER NOT NULL, message TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS pages (unit TEXT NOT NULL, external_id TEXT NOT NULL, list_hash TEXT NOT NULL, read_at TEXT NOT NULL, page TEXT NOT NULL, PRIMARY KEY (unit, external_id));
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5 (id UNINDEXED, title, org, topics, body, tokenize = 'porter unicode61 remove_diacritics 2');
"""


class CatalogMissing(RuntimeError):
    """No catalogue has been built on this computer yet."""


class CatalogUnreadable(CatalogMissing):
    """The file is damaged, empty, or was made by another version. It holds only public facts: move it away and run the sync."""


def local_day(now: datetime | None = None) -> str:
    """Today in California, where Solwise is, so a notice stays until its closing day is over in every US state but Hawaii."""
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()


def a_day(value: Any) -> str:
    """The date when it is a real one, else ""."""
    try:
        day = date.fromisoformat(str(value or ""))
    except ValueError:
        return ""
    return day.isoformat() if 1990 <= day.year <= 2150 else ""


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 < value < 1e12 else None


def _safe(value: Any) -> Any:
    """Half a character (a broken emoji) cannot be stored or sent: it becomes "?"."""
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode()
    if isinstance(value, Mapping):
        return {_safe(k): _safe(v) for k, v in value.items()}
    return [_safe(v) for v in value] if isinstance(value, (list, tuple)) else value


_PAY_RANGE = {"hour": (5, 2_000), "month": (100, 200_000), "year": (1_000, 5_000_000)}   # outside this it is a slip in the form
_LONGEST = {"title": 300, "org": 200, "place": 2_000, "url": 2_000, "summary": 700, "body": 30_000}


def clean(rec: Mapping[str, Any]) -> dict[str, Any]:
    """One record as it may be kept: real dates, finite numbers, whole characters and no field long enough to swamp a page."""
    out = {k: v if k == "tags" else _safe(v) for k, v in rec.items()}
    for key, most in _LONGEST.items():
        out[key] = str(out.get(key) or "")[:most]
    for key in ("posted", "deadline"):
        out[key] = a_day(out.get(key))
    for key in ("pay_min", "pay_max", "award_min", "award_max"):
        out[key] = _number(out.get(key))
    pay = [out[k] for k in ("pay_min", "pay_max") if rec.get(k) is not None]   # one odd half makes the other doubtful too
    least, most = _PAY_RANGE.get(out.get("pay_period") or "", (0, 0))
    if not pay or None in pay or pay != sorted(pay) or not least <= pay[-1] <= most:
        out |= {"pay_min": None, "pay_max": None, "pay_currency": "", "pay_period": ""}
    facts = out["facts"]
    for key in ("team", "commitment"):
        facts[key] = str(facts.get(key) or "")[:200]
    for key in ("opens", "due"):
        if key in facts:
            facts[key] = a_day(facts[key])
    out["tags"] = [type(t)(t.facet, t.value, t.strength, _safe(t.quote)) for t in rec["tags"]]
    return out


def configured_path(environ: Mapping[str, str], beside: Path | None = None) -> Path | None:
    raw = str(environ.get(DB_VAR) or "").strip()
    return Path(raw) if raw else beside.with_name("opportunities.db") if beside else None


def make_id(source: str, external_id: str) -> str:
    return hashlib.sha256(f"{source}:{external_id}".encode()).hexdigest()[:14]


def status_on(o: Mapping[str, Any], today: str) -> str:
    if o["gone_at"] or (o["deadline"] and o["deadline"] < today):
        return "closed"
    unseen = (date.fromisoformat(today) - date.fromisoformat(o["last_seen"])).days
    if unseen > STALE_DAYS:
        return "closed" if unseen > GONE_DAYS else "unconfirmed"
    if not o["deadline"] and o["posted"] and (date.fromisoformat(today) - date.fromisoformat(o["posted"])).days > OLD_DAYS:
        return "unconfirmed"
    return "forecast" if o["source_status"] == "forecast" else "open"


_VALUES = {"career": CAREERS, "applicant": APPLICANTS, "studies": SUBJECTS}


def known_tags(tags: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Without names the registry no longer has: a file made before a rename still reads until the next sync."""
    return [t for t in tags if t["value"] in _VALUES.get(t["facet"], BY_KEY)]


def _row(r: sqlite3.Row) -> dict[str, Any]:
    out = dict(r)
    try:
        for key in ("states", "facts", "tags"):
            out[key] = json.loads(out[key])
    except (KeyError, ValueError):
        raise sqlite3.DatabaseError("a record in the catalogue could not be read") from None
    out["tags"] = known_tags(out["tags"])
    return out


class Catalog:
    def __init__(self, path: str | os.PathLike[str], *, read_only: bool = False) -> None:
        self.path, self.read_only = Path(path), read_only
        if read_only:
            if not self.path.is_file():
                raise CatalogMissing(str(self.path))
            self._check()
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_file() and self.path.stat().st_size:
            self._check()
        with closing(self.connect()) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(_SCHEMA)
            conn.executemany("INSERT OR IGNORE INTO meta VALUES (?, ?)", [("build", secrets.token_hex(8)), ("shape", SHAPE)])

    def _check(self) -> None:
        try:
            with closing(self.connect()) as conn:
                row = conn.execute("SELECT value FROM meta WHERE key = 'shape'").fetchone()
        except sqlite3.DatabaseError:
            row = None
        if row is None or row[0] != SHAPE:
            raise CatalogUnreadable(f"{self.path.name} is damaged or was made by another version. Move it away and run this again: it is built from public sources.")

    @classmethod
    def reader(cls, path: str | os.PathLike[str]) -> Catalog:
        return cls(path, read_only=True)

    def connect(self) -> sqlite3.Connection:
        conn = (sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=15) if self.read_only
                else sqlite3.connect(self.path, timeout=180, isolation_level=None))
        conn.row_factory = sqlite3.Row
        return conn

    def version(self) -> tuple[str, int, int]:
        """(which file this is, how often it was brought up to date). Changes when the catalogue does, so a page may keep what it
        worked out; a file built again from nothing is another one even after as many runs."""
        with closing(self.connect()) as conn:
            return tuple(conn.execute("SELECT coalesce((SELECT value FROM meta WHERE key = 'build'), ''), count(*), coalesce(max(rowid), 0) FROM runs").fetchone())

    def get(self, oid: str) -> dict[str, Any] | None:
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM opportunities WHERE id = ?", (oid,)).fetchone()
        return _row(row) if row else None

    def many(self, ids: Iterable[str]) -> list[dict[str, Any]]:
        ids = list(ids)
        with closing(self.connect()) as conn:
            found = {r["id"]: _row(r) for i in range(0, len(ids), 400)
                     for r in conn.execute(f"SELECT * FROM opportunities WHERE id IN ({','.join('?' * len(ids[i:i + 400]))})", ids[i:i + 400])}
        return [found[i] for i in ids if i in found]

    def all(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn:
            return [_row(r) for r in conn.execute("SELECT * FROM opportunities ORDER BY id")]

    def all_from(self, source: str) -> list[dict[str, Any]]:
        """Every record one source still lists."""
        with closing(self.connect()) as conn:
            return [_row(r) for r in conn.execute("SELECT * FROM opportunities WHERE source = ? AND gone_at = '' ORDER BY id", (source,))]

    def revisions(self, oid: str) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn:
            return [dict(r) for r in conn.execute("SELECT at, field, old, new FROM revisions WHERE id = ? ORDER BY rowid", (oid,))]

    def facets_of(self, oid: str) -> list[tuple[str, str]]:
        with closing(self.connect()) as conn:
            return [tuple(r) for r in conn.execute("SELECT facet, value FROM tags WHERE id = ? ORDER BY facet, value", (oid,))]

    def same_org(self, org: str, but: str, today: str, limit: int = 12) -> list[dict[str, Any]]:
        """Other open records from the same organization, newest first."""
        with closing(self.connect()) as conn:
            rows = [_row(r) for r in conn.execute("SELECT * FROM opportunities WHERE org = ? AND id <> ? AND gone_at = '' ORDER BY posted DESC, id LIMIT ?", (org, but, limit))]
        return [o for o in rows if status_on(o, today) != "closed"]

    def coverage(self) -> dict[str, Any]:
        """What the list holds, for the foot of the page: units read, how many failed last time, and the last day read."""
        runs = self.last_runs()
        with closing(self.connect()) as conn:
            by_source = dict(conn.execute("SELECT source, count(*) FROM opportunities WHERE gone_at = '' GROUP BY source").fetchall())
            orgs = conn.execute("SELECT count(DISTINCT org) FROM opportunities WHERE gone_at = '' AND source <> 'grants_gov'").fetchone()[0]
        return {"by_source": by_source, "employers": orgs, "last": max((r["at"] for r in runs if r["ok"]), default=""), "failed": sum(not r["ok"] for r in runs)}

    def live(self, unit: str) -> set[str]:
        """The ids one unit's records are kept under, for those not closed."""
        with closing(self.connect()) as conn:
            return {r[0] for r in conn.execute("SELECT external_id FROM opportunities WHERE unit = ? AND gone_at = ''", (unit,))}

    def members(self, unit: str) -> dict[str, str]:
        """The source's id of every posting behind a record -> the id that record is kept under."""
        with closing(self.connect()) as conn:
            rows = conn.execute("SELECT external_id, facts FROM opportunities WHERE unit = ? AND gone_at = ''", (unit,)).fetchall()
        return {i: r[0] for r in rows for i in (r[0], *(json.loads(r[1]).get("ids") or ()))}

    def pages(self, unit: str) -> dict[str, tuple[str, str, Any]]:
        """external id -> (what its line in the list was then, the day its page was read, what the page said)."""
        with closing(self.connect()) as conn:
            return {r[0]: (r[1], r[2], json.loads(r[3])) for r in conn.execute("SELECT external_id, list_hash, read_at, page FROM pages WHERE unit = ?", (unit,))}

    def keep_pages(self, unit: str, new: Mapping[str, tuple[str, Any]], listed: Iterable[str], today: str) -> None:
        """Pages read today, and nothing of what the source no longer lists."""
        listed = set(listed)
        with closing(self.connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?, ?)", [(unit, i, h, today, json.dumps(_safe(page), separators=(",", ":"))) for i, (h, page) in new.items()])
            old = [r[0] for r in conn.execute("SELECT external_id FROM pages WHERE unit = ?", (unit,)) if r[0] not in listed]
            conn.executemany("DELETE FROM pages WHERE unit = ? AND external_id = ?", [(unit, i) for i in old])
            conn.execute("COMMIT")

    def last_runs(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn:
            return [dict(r) for r in conn.execute("SELECT *, max(rowid) FROM runs GROUP BY unit ORDER BY unit")]

    def last_run(self, unit: str) -> dict[str, Any] | None:
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM runs WHERE unit = ? ORDER BY rowid DESC LIMIT 1", (unit,)).fetchone()
        return dict(row) if row else None

    def save(self, unit: str, records: list[dict[str, Any]], *, seen: Iterable[str], today: str, run: tuple[int, int, int, int], left_out: Iterable[str] = ()) -> None:
        """One unit (an employer's board, or Grants.gov) in one transaction: new and changed records, what is still listed, and
        what the source took down. ``seen`` are the ids listed today, whether or not they could be read; ``left_out`` those listed
        but no longer a science role."""
        source = unit.split(":")[0]
        records = [clean(r) for r in records]
        with closing(self.connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for rec in records:
                    self._put(conn, unit, rec, today)
                conn.execute("CREATE TEMP TABLE IF NOT EXISTS listed (external_id TEXT PRIMARY KEY)")
                conn.execute("DELETE FROM listed")
                conn.executemany("INSERT OR IGNORE INTO listed VALUES (?)", [(s,) for s in seen])
                conn.execute("UPDATE opportunities SET last_seen = ?, gone_at = '' WHERE source = ? AND unit = ? AND external_id IN (SELECT external_id FROM listed)", (today, source, unit))
                conn.execute("UPDATE opportunities SET gone_at = ? WHERE source = ? AND unit = ? AND gone_at = '' AND external_id NOT IN (SELECT external_id FROM listed)", (today, source, unit))
                conn.executemany("UPDATE opportunities SET source_status = ? WHERE source = ? AND unit = ? AND external_id = ? AND gone_at <> ''", [(LEFT_OUT, source, unit, i) for i in left_out])
                conn.execute("INSERT INTO runs VALUES (?, ?, 1, ?, ?, ?, ?, '')", (unit, today, *run))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    def failed(self, unit: str, today: str, message: str) -> None:
        with closing(self.connect()) as conn:
            conn.execute("INSERT INTO runs VALUES (?, ?, 0, 0, 0, 0, 0, ?)", (unit, today, message[:200]))

    @staticmethod
    def _put(conn: sqlite3.Connection, unit: str, rec: dict[str, Any], today: str) -> None:
        oid = make_id(rec["source"], rec["external_id"])
        tags = [{"facet": t.facet, "value": t.value, "strength": t.strength, "quote": t.quote} for t in rec["tags"]]
        values = {**{c: rec.get(c) for c in _COLUMNS}, "unit": unit, "states": json.dumps(rec["states"]), "facts": json.dumps(rec["facts"]), "tags": json.dumps(tags)}
        digest = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
        old = conn.execute("SELECT * FROM opportunities WHERE id = ?", (oid,)).fetchone()
        if old is not None and old["hash"] == digest:
            conn.execute("UPDATE opportunities SET read_at = ? WHERE id = ?", (today, oid))
            return
        if old is not None:
            conn.executemany("INSERT INTO revisions VALUES (?, ?, ?, ?, ?)", [(oid, today, f, str(old[f] or ""), str(values[f] or "")) for f in _TRACKED if (old[f] or "") != (values[f] or "")])
        values |= {"id": oid, "hash": digest, "first_seen": old["first_seen"] if old is not None else today, "last_seen": today, "read_at": today, "gone_at": ""}
        conn.execute(f"INSERT OR REPLACE INTO opportunities ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
        conn.execute("DELETE FROM tags WHERE id = ?", (oid,))
        facets = {(t["facet"], t["value"]) for t in tags if t["value"] != "other"} | {("type", rec["type"])} | {("state", s) for s in rec["states"]} | {("work", w) for w in rec["facts"].get("works") or [rec["work"]] if w}
        conn.executemany("INSERT INTO tags VALUES (?, ?, ?)", [(oid, f, v) for f, v in facets])
        number = int(oid, 16)   # its row in the word index, so a change finds it without reading the whole index
        conn.execute("DELETE FROM words WHERE rowid = ?", (number,))
        topics = " ".join(BY_KEY[t["value"]].label for t in tags if t["value"] in BY_KEY and t["facet"] != "studies")
        named = f"{rec['org']} {rec['title']} {rec['body']}"
        short = " ".join(s for name, s in SHORT_NAMES.items() if name in named)
        conn.execute("INSERT INTO words (rowid, id, title, org, topics, body) VALUES (?, ?, ?, ?, ?, ?)", (number, oid, rec["title"], f"{rec['org']} {short}".strip(), topics, rec["body"]))

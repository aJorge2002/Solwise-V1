"""Regional index of official-website candidates from Overture Maps Places (2026-12-19, contact intelligence).

Why a separate file: Overture's places theme is CDLA-Permissive-2.0 / Apache-2.0 / CC0 depending on the source and holds
no OpenStreetMap data, so it is kept apart from the OpenStreetMap business list (``local_places``) and never merged into
it. Only places that publish at least one usable website are kept, which keeps the file small.

Build (offline, standard library): the input is a GeoJSON text sequence or JSON lines of Overture place records, for
example the output of ``overturemaps download --bbox=W,S,E,N -f geojsonseq --type=place`` run in a throwaway
environment (see ``deploy/build-sites.sh``). The app never downloads Parquet files and needs no extra package.

    python -m gambit.discovery.website_index places.geojsonseq /data/places/sites.sqlite --release 2026-12-17.0

Read: ``nearby(path, listing)`` returns at most ``MAX_ROWS`` candidate records that share a phone number, a street
number with the same ZIP or city, or a position within ``RADIUS_M`` metres. The file is opened read only per call (no
memory held between searches); every query is an indexed lookup. Nothing typed by a user reaches SQL unbound.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import sys
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DB_VAR = "GAMBIT_SITES_DB"
SCHEMA_VERSION = 1
SOURCE = "Overture Maps Places"
LICENSE_NOTE = "Overture Maps Foundation, overturemaps.org (CDLA-Permissive-2.0, Apache-2.0 or CC0 by source)"
RADIUS_M = 120
MAX_ROWS = 40
MAX_CHANGE = 0.30

_ABBR = dict(zip(
    "northwest southwest northeast southeast north south east west avenue street highway road boulevard drive court "
    "lane place parkway suite terrace circle square way".split(),
    "nw sw ne se n s e w ave st hwy rd blvd dr ct ln pl pkwy ste ter cir sq way".split()))

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE site (rowid INTEGER PRIMARY KEY, source_id TEXT NOT NULL UNIQUE, name TEXT NOT NULL, record TEXT NOT NULL,
                   lat REAL, lon REAL);
CREATE TABLE site_phone (site INTEGER NOT NULL, phone TEXT NOT NULL);
CREATE TABLE site_addr (site INTEGER NOT NULL, house TEXT NOT NULL, postcode TEXT NOT NULL, locality TEXT NOT NULL);
CREATE VIRTUAL TABLE site_box USING rtree(id, min_lat, max_lat, min_lon, max_lon);
"""


class BuildError(Exception):
    pass


def configured_path(environ: Mapping[str, str]) -> Path | None:
    raw = str(environ.get(DB_VAR) or "").strip()
    return Path(raw) if raw else None


def phone10(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


def street_key(value: Any) -> str:
    words = re.findall(r"[a-z0-9]+", str(value or "").lower())
    return " ".join(_ABBR.get(w, w) for w in words)


def key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _decoded(value: Any) -> Any:
    """GeoJSON writers may encode nested columns as JSON text."""
    if isinstance(value, str) and value[:1] in "[{":
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _strings(value: Any, limit: int = 5) -> list[str]:
    value = _decoded(value)
    if isinstance(value, str):
        value = [value]
    return [str(v).strip()[:300] for v in (value or [])[:limit] if isinstance(v, str) and v.strip()] \
        if isinstance(value, list) else []


def _position(item: dict[str, Any], props: dict[str, Any]) -> tuple[float | None, float | None]:
    geometry = item.get("geometry")
    if isinstance(geometry, dict) and geometry.get("type") == "Point":
        coords = geometry.get("coordinates")
        if isinstance(coords, list) and len(coords) >= 2 and all(isinstance(c, (int, float)) for c in coords[:2]):
            return float(coords[1]), float(coords[0])
    box = _decoded(props.get("bbox") or item.get("bbox"))
    if isinstance(box, dict) and all(isinstance(box.get(k), (int, float)) for k in ("xmin", "xmax", "ymin", "ymax")):
        return (box["ymin"] + box["ymax"]) / 2, (box["xmin"] + box["xmax"]) / 2
    return None, None


def record_of(item: Any) -> dict[str, Any] | None:
    """A compact place record, or None when the place has no name or no usable website."""
    from gambit.outreach.website_match import usable_website

    if not isinstance(item, dict):
        return None
    props = item.get("properties") if isinstance(item.get("properties"), dict) else item
    names = _decoded(props.get("names"))
    name = names.get("primary") if isinstance(names, dict) else props.get("names.primary")
    if not isinstance(name, str) or not name.strip():
        return None
    websites = [u for u in _strings(props.get("websites")) if usable_website(u)]
    if not websites:
        return None
    common = names.get("common") if isinstance(names, dict) else None
    other = [v for v in (common.values() if isinstance(common, dict) else []) if isinstance(v, str)][:5]
    brand = _decoded(props.get("brand"))
    brand_names = brand.get("names") if isinstance(brand, dict) else None
    brand_name = brand_names.get("primary") if isinstance(brand_names, dict) else None
    addresses = []
    for a in (_decoded(props.get("addresses")) or [])[:3]:
        if isinstance(a, dict):
            addresses.append({k: str(a.get(k) or "")[:200] for k in ("freeform", "locality", "postcode", "region", "country")})
    category = ""
    for field in ("basic_category", "taxonomy", "categories"):
        value = _decoded(props.get(field))
        if isinstance(value, str):
            category = value
        elif isinstance(value, dict) and isinstance(value.get("primary"), str):
            category = value["primary"]
        if category:
            break
    lat, lon = _position(item, props)
    confidence = props.get("confidence")
    place_id = props.get("id") or item.get("id")   # 2026-12-19: GeoJSON features carry the id beside properties
    return {"id": str(place_id or "")[:80], "name": name.strip()[:200], "other_names": other,
            "brand": brand_name.strip()[:200] if isinstance(brand_name, str) else "",
            "websites": websites, "phones": _strings(props.get("phones")), "emails": _strings(props.get("emails"), 3),
            "addresses": addresses, "category": category[:80],
            "operating_status": str(props.get("operating_status") or "")[:40],
            "confidence": float(confidence) if isinstance(confidence, (int, float)) else None,
            "lat": lat, "lon": lon}


def features(lines: Iterable[str]) -> Iterator[Any]:
    for line in lines:
        text = line.strip().lstrip("\x1e").strip()
        if not text:
            continue
        try:
            yield json.loads(text)
        except ValueError:
            continue


def write(items: Iterable[Any], target: Path, *, meta: dict[str, str]) -> int:
    if target.exists():
        raise BuildError(f"{target} already exists")
    conn = sqlite3.connect(target)
    try:
        conn.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;" + SCHEMA)
        count = 0
        for item in items:
            rec = record_of(item)
            if rec is None or not rec["id"]:
                continue
            compact = {k: v for k, v in rec.items() if v not in ("", [], None) and k not in ("lat", "lon")}
            for a in compact.get("addresses", []):
                for k in ("region", "country"):
                    a.pop(k, None)
            cur = conn.execute("INSERT OR IGNORE INTO site (source_id, name, record, lat, lon) VALUES (?, ?, ?, ?, ?)",
                               (rec["id"], rec["name"], json.dumps(compact, ensure_ascii=False, separators=(",", ":")),
                                rec["lat"], rec["lon"]))
            if not cur.rowcount:
                continue
            rowid = cur.lastrowid
            if rec["lat"] is not None:
                conn.execute("INSERT INTO site_box VALUES (?, ?, ?, ?, ?)", (rowid, rec["lat"], rec["lat"], rec["lon"], rec["lon"]))
            conn.executemany("INSERT INTO site_phone VALUES (?, ?)",
                             [(rowid, p) for p in {phone10(x) for x in rec["phones"]} if p])
            rows = set()
            for a in rec["addresses"]:
                first = street_key(a["freeform"]).split(" ")[0]
                if first[:1].isdigit():
                    rows.add((rowid, first, a["postcode"][:5], key(a["locality"])))
            conn.executemany("INSERT INTO site_addr VALUES (?, ?, ?, ?)", sorted(rows))
            count += 1
        conn.execute("CREATE INDEX site_phone_k ON site_phone (phone)")
        conn.execute("CREATE INDEX site_addr_k ON site_addr (house, postcode)")
        conn.execute("CREATE INDEX site_addr_l ON site_addr (house, locality)")
        rows = {**meta, "schema_version": str(SCHEMA_VERSION), "row_count": str(count), "source": SOURCE,
                "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        conn.executemany("INSERT INTO meta VALUES (?, ?)", sorted(rows.items()))
        conn.commit()
        return count
    finally:
        conn.close()


def _sync(path: Path) -> None:
    """fsync a file, or a folder so a rename in it survives a power cut (POSIX; a folder cannot be opened on Windows)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


@contextmanager
def _one_build(target: Path) -> Iterator[None]:
    """review (2026-12-19): two builds of one file would delete each other's ``.new``. An OS lock on ``<target>.lock``
    is released when the process ends, so a killed build never blocks the next one."""
    handle = open(target.with_name(target.name + ".lock"), "a+b")
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise BuildError("another build of this file is running") from error
        yield
    finally:
        handle.close()


def build(lines: Iterable[str], target: Path, *, meta: dict[str, str], min_rows: int = 1) -> int:
    """Write ``<target>.new``, check it, then swap it in with one rename. The old file stays on any failure."""
    with _one_build(target):
        return _build(lines, target, meta=meta, min_rows=min_rows)


def _build(lines: Iterable[str], target: Path, *, meta: dict[str, str], min_rows: int) -> int:
    fresh = target.with_name(target.name + ".new")
    fresh.unlink(missing_ok=True)
    try:
        count = write(features(lines), fresh, meta=meta)
        previous = None
        if target.is_file():
            try:
                previous = int(info(target).get("row_count") or 0) or None
            except LookupError:
                previous = None
        if count < min_rows:
            raise BuildError(f"only {count} places with a website (at least {min_rows} expected)")
        if previous and abs(count - previous) > previous * MAX_CHANGE:
            raise BuildError(f"{count} places against {previous} last time: more than a {MAX_CHANGE:.0%} change")
        check = sqlite3.connect(fresh)
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BuildError("integrity check failed")
        finally:
            check.close()
        _sync(fresh)   # review (2026-12-19): written with synchronous=OFF, so flush before the rename makes it live
        os.replace(fresh, target)
        _sync(target.parent)
        return count
    except BaseException:
        fresh.unlink(missing_ok=True)
        raise


def _connect(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise LookupError("website index unavailable")
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=3)
        version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except sqlite3.Error:
        raise LookupError("website index unavailable") from None
    if version is None or str(version[0]) != str(SCHEMA_VERSION):
        conn.close()
        raise LookupError("website index has another version")
    return conn


def info(path: Path) -> dict[str, str]:
    conn = _connect(path)
    try:
        return {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM meta")}
    finally:
        conn.close()


def nearby(path: Path, *, phone: str = "", house: str = "", postcode: str = "", locality: str = "",
           lat: float | None = None, lon: float | None = None) -> list[dict[str, Any]]:
    """Candidate records sharing a location detail with the listing. Raises LookupError when the file is unusable."""
    conn = _connect(path)
    ids: dict[int, None] = {}
    try:
        p = phone10(phone)
        if p:
            ids.update((r[0], None) for r in conn.execute("SELECT site FROM site_phone WHERE phone = ? LIMIT ?", (p, MAX_ROWS)))
        h = street_key(house).split(" ")[0] if house else ""
        if h[:1].isdigit():
            if postcode[:5]:
                ids.update((r[0], None) for r in conn.execute(
                    "SELECT site FROM site_addr WHERE house = ? AND postcode = ? LIMIT ?", (h, postcode[:5], MAX_ROWS)))
            if key(locality):
                ids.update((r[0], None) for r in conn.execute(
                    "SELECT site FROM site_addr WHERE house = ? AND locality = ? LIMIT ?", (h, key(locality), MAX_ROWS)))
        if lat is not None and lon is not None and math.isfinite(lat) and math.isfinite(lon):
            dlat = RADIUS_M / 111_320
            dlon = RADIUS_M / (111_320 * max(math.cos(math.radians(lat)), 0.01))
            ids.update((r[0], None) for r in conn.execute(
                "SELECT id FROM site_box WHERE min_lat <= ? AND max_lat >= ? AND min_lon <= ? AND max_lon >= ? LIMIT ?",
                (lat + dlat, lat - dlat, lon + dlon, lon - dlon, MAX_ROWS)))
        picked = list(ids)[:MAX_ROWS]
        if not picked:
            return []
        marks = ",".join("?" for _ in picked)
        rows = conn.execute(f"SELECT record, lat, lon FROM site WHERE rowid IN ({marks})", picked).fetchall()
    except sqlite3.Error:
        raise LookupError("website index unavailable") from None
    finally:
        conn.close()
    out = []
    for text, lat, lon in rows:
        try:
            rec = json.loads(text)
        except ValueError:
            continue
        rec.update(lat=lat, lon=lon)
        out.append(rec)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.discovery.website_index", description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="GeoJSON text sequence or JSON lines of Overture places")
    parser.add_argument("target", type=Path)
    parser.add_argument("--release", default="", help="the Overture release, shown with results")
    parser.add_argument("--bbox", default="", help="the extract's west,south,east,north")
    parser.add_argument("--min-rows", type=int, default=1000)
    args = parser.parse_args(argv)
    try:
        with args.source.open(encoding="utf-8", errors="replace") as lines:
            count = build(lines, args.target, meta={"release": args.release, "bbox": args.bbox, "license": LICENSE_NOTE},
                          min_rows=args.min_rows)
    except (BuildError, OSError, sqlite3.Error) as error:
        print(f"website_index: FAILED, the old file was kept: {error}", file=sys.stderr)
        return 1
    print(f"website_index: ok, {count} places with a website in {args.target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

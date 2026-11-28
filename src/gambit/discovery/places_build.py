"""Build Solwise's business list file from an OpenStreetMap export (2026-11-28, owner approved; standard library only).

Input: the GeoJSON text sequence ``osmium export -f geojsonseq -a type,id`` writes after ``osmium tags-filter`` (see
``deploy/build-places.sh``). Each feature is one node, way or relation with its tags as properties and ``@type`` /
``@id`` attributes. Only features with a name and one of the business keys Solwise searches are kept. A way or relation
is placed at the centre of its bounding box, as Overpass's ``out center`` does.

Output: one SQLite file read by ``local_places`` (schema version ``local_places.SCHEMA_VERSION``). It is written next
to the target as ``<name>.new`` and checked (rows, integrity, the change from the previous file, optional probes); only
a file that passes replaces the target, in one rename. A failed build exits non-zero and leaves the old file in place.

    python -m gambit.discovery.places_build businesses.geojsonseq /data/places/places.sqlite \\
        --source-url https://download.geofabrik.de/north-america/us-west-latest.osm.pbf --extract-date 2026-11-27
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gambit.discovery.local_places import SCHEMA_VERSION, cell_of
from gambit.discovery.overpass import NAME_SEARCH_KEYS

OSM_TYPES = ("node", "way", "relation")
MAX_CHANGE = 0.20  # a new file may differ from the last one by at most 20% in rows
MAX_TAGS_BYTES = 8_000  # a listing with more tag text than this is kept without its extra tags


class BuildError(Exception):
    pass


def features(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    """Each feature of a GeoJSON text sequence (record separators and blank lines ignored; broken lines skipped)."""
    for line in lines:
        text = line.strip().lstrip("\x1e").strip()
        if not text:
            continue
        try:
            item = json.loads(text)
        except ValueError:
            continue
        if isinstance(item, dict):
            yield item


def _points(coords: Any) -> Iterator[tuple[float, float]]:
    if isinstance(coords, (list, tuple)) and len(coords) >= 2 and all(isinstance(c, (int, float)) for c in coords[:2]):
        yield float(coords[0]), float(coords[1])
    elif isinstance(coords, (list, tuple)):
        for part in coords:
            yield from _points(part)


def centre(geometry: Any) -> tuple[float, float] | None:
    """(lat, lon) of a point, or the centre of a shape's bounding box; None when there is no usable position."""
    if not isinstance(geometry, dict):
        return None
    if geometry.get("type") == "GeometryCollection":
        pts = [p for g in geometry.get("geometries") or [] if isinstance(g, dict) for p in _points(g.get("coordinates"))]
    else:
        pts = list(_points(geometry.get("coordinates")))
    if not pts:
        return None
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    lat, lon = (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def listing(feature: dict[str, Any]) -> tuple[str, int, float, float, str, dict[str, str]] | None:
    """(type, id, lat, lon, name, tags) for a business feature, or None when it is not one Solwise can list."""
    props = feature.get("properties")
    if not isinstance(props, dict):
        return None
    osm_type, raw_id = props.get("@type"), props.get("@id")
    if osm_type not in OSM_TYPES:
        return None
    try:
        osm_id = int(raw_id)
    except (TypeError, ValueError):
        return None
    tags = {str(k): str(v) for k, v in props.items() if not str(k).startswith("@") and isinstance(v, (str, int, float))}
    name = tags.get("name", "").strip()
    if not name or not any(tags.get(key, "").strip() for key in NAME_SEARCH_KEYS):
        return None
    position = centre(feature.get("geometry"))
    if position is None:
        return None
    if len(json.dumps(tags, ensure_ascii=False)) > MAX_TAGS_BYTES:
        keep = {"name", *NAME_SEARCH_KEYS, "website", "contact:website", "url", "phone", "contact:phone"}
        tags = {k: v for k, v in tags.items() if k in keep or k.startswith("addr:")}
    return osm_type, osm_id, position[0], position[1], name, tags


SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE place (rowid INTEGER PRIMARY KEY, osm_type TEXT NOT NULL, osm_id INTEGER NOT NULL, lat REAL NOT NULL,
                    lon REAL NOT NULL, name TEXT NOT NULL, tags TEXT NOT NULL, UNIQUE (osm_type, osm_id));
CREATE TABLE place_tag (place INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL);
CREATE VIRTUAL TABLE place_box USING rtree(id, min_lat, max_lat, min_lon, max_lon);
CREATE TABLE cell (lat_i INTEGER NOT NULL, lon_i INTEGER NOT NULL, PRIMARY KEY (lat_i, lon_i)) WITHOUT ROWID;
"""


def write(items: Iterable[dict[str, Any]], target: Path, *, meta: dict[str, str]) -> int:
    """Write a fresh file at ``target`` (which must not exist) and return how many listings it holds."""
    if target.exists():
        raise BuildError(f"{target} already exists")
    conn = sqlite3.connect(target)
    try:
        conn.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;" + SCHEMA)
        count, cells = 0, set()
        for feature in items:
            row = listing(feature)
            if row is None:
                continue
            osm_type, osm_id, lat, lon, name, tags = row
            cur = conn.execute("INSERT OR IGNORE INTO place (osm_type, osm_id, lat, lon, name, tags) VALUES (?, ?, ?, ?, ?, ?)",
                               (osm_type, osm_id, lat, lon, name, json.dumps(tags, ensure_ascii=False, sort_keys=True)))
            if not cur.rowcount:
                continue   # the same listing twice: kept once
            rowid = cur.lastrowid
            conn.execute("INSERT INTO place_box VALUES (?, ?, ?, ?, ?)", (rowid, lat, lat, lon, lon))
            conn.executemany("INSERT INTO place_tag VALUES (?, ?, ?)",
                             [(rowid, key, tags[key]) for key in NAME_SEARCH_KEYS if tags.get(key)])
            cells.add(cell_of(lat, lon))
            count += 1
        conn.executemany("INSERT INTO cell VALUES (?, ?)", sorted(cells))
        conn.execute("CREATE INDEX place_tag_kv ON place_tag (key, value, place)")
        rows = {**meta, "schema_version": str(SCHEMA_VERSION), "row_count": str(count),
                "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        conn.executemany("INSERT INTO meta VALUES (?, ?)", sorted(rows.items()))
        conn.commit()
        return count
    finally:
        conn.close()


def previous_count(path: Path) -> int | None:
    if not path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'row_count'").fetchone()
        finally:
            conn.close()
        return int(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None


def check(path: Path, *, count: int, previous: int | None, min_rows: int, probes: list[tuple[str, float, float]]) -> None:
    """Raise BuildError unless the new file is sound enough to replace the old one."""
    from gambit.discovery import local_places, overpass

    if count < min_rows:
        raise BuildError(f"only {count} listings (at least {min_rows} expected)")
    if previous and abs(count - previous) > previous * MAX_CHANGE:
        raise BuildError(f"{count} listings against {previous} last time: more than a {MAX_CHANGE:.0%} change")
    conn = sqlite3.connect(path)
    try:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BuildError("integrity check failed")
    finally:
        conn.close()
    for key, lat, lon in probes:
        area = overpass.area_around(lat, lon, 10, key="probe", label="probe")
        if not local_places.fetch_elements(overpass.CATEGORIES[key], area, path=path):
            raise BuildError(f"probe {key} near {lat},{lon} found nothing")


def _probe(text: str) -> tuple[str, float, float]:
    from gambit.discovery import overpass

    key, lat, lon = text.split(",")
    if key not in overpass.CATEGORIES:
        raise argparse.ArgumentTypeError(f"unknown category {key}")
    return key, float(lat), float(lon)


def build(source: Path, target: Path, *, meta: dict[str, str], min_rows: int, probes: list[tuple[str, float, float]]) -> int:
    """Build, check and swap in the new file; return its listing count. The old file stays on any failure."""
    fresh = target.with_name(target.name + ".new")
    fresh.unlink(missing_ok=True)
    try:
        with source.open(encoding="utf-8", errors="replace") as lines:
            count = write(features(lines), fresh, meta=meta)
        check(fresh, count=count, previous=previous_count(target), min_rows=min_rows, probes=probes)
        os.replace(fresh, target)
        return count
    except BaseException:
        fresh.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.discovery.places_build", description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="GeoJSON text sequence from osmium export")
    parser.add_argument("target", type=Path, help="the business list file to replace")
    parser.add_argument("--source-url", default="")
    parser.add_argument("--extract-date", default="", help="the extract's date (YYYY-MM-DD), shown with results")
    parser.add_argument("--min-rows", type=int, default=50_000)
    parser.add_argument("--probe", type=_probe, action="append", default=[], metavar="CATEGORY,LAT,LON",
                        help="a search that must find something, e.g. cafe,45.52,-122.68")
    args = parser.parse_args(argv)
    try:
        count = build(args.source, args.target, meta={"source_url": args.source_url, "extract_date": args.extract_date},
                      min_rows=args.min_rows, probes=args.probe)
    except (BuildError, OSError, sqlite3.Error) as error:
        print(f"places_build: FAILED, the old file was kept: {error}", file=sys.stderr)
        return 1
    print(f"places_build: ok, {count} listings in {args.target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Business search from Solwise's own copy of OpenStreetMap's businesses (2026-11-28, owner approved).

The public Overpass servers now refuse automated use, so the server keeps one SQLite file of named businesses for the
western United States, rebuilt each week from Geofabrik's extract (``places_build``, ``deploy/build-places.sh``). This
module answers the same two searches the Overpass template asks (an exact tag from a fixed category, or the strict name
pattern from ``overpass.clean_name_query``) inside a box, and returns elements in Overpass's own shape (``type``,
``id``, ``tags``, ``lat``, ``lon``), so every caller after the fetch is unchanged.

Nothing typed reaches SQL: tag pairs come from the fixed category list and are bound as parameters; the name pattern is
applied in Python. The file is opened read only. A missing or unreadable file, or an area outside the file's coverage,
raises ``overpass.DiscoveryError`` with a message safe to show, never an empty list that would look like "none found".
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from gambit.discovery.overpass import Area, Category

DB_VAR = "GAMBIT_PLACES_DB"
SCHEMA_VERSION = 1
CELL_DEGREES = 1  # coverage is kept as the 1 x 1 degree cells that hold at least one business
MAX_SCAN_ROWS = 400_000  # a name search reads at most this many rows in the box (a 50 mile box in Los Angeles is far less)

NOT_COVERED = (
    "not_covered",
    "Solwise's business list covers the western United States for now, so this area could not be searched.",
)
NOT_READY = (
    "places_unavailable",
    "Solwise's business list is not available on this server right now. Nothing was saved. Try again later.",
)


def configured_path(environ: Mapping[str, str]) -> Path | None:
    """The business list file named by ``GAMBIT_PLACES_DB``, or None when this server has none set."""
    raw = str(environ.get(DB_VAR) or "").strip()
    return Path(raw) if raw else None


def cell_of(lat: float, lon: float) -> tuple[int, int]:
    return math.floor(lat / CELL_DEGREES), math.floor(lon / CELL_DEGREES)


def _error(pair: tuple[str, str]) -> Exception:
    from gambit.discovery.overpass import DiscoveryError

    return DiscoveryError(*pair)


def _connect(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise _error(NOT_READY)
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except sqlite3.Error:
        raise _error(NOT_READY) from None
    if version is None or str(version[0]) != str(SCHEMA_VERSION):
        conn.close()
        raise _error(NOT_READY)
    return conn


def info(path: Path) -> dict[str, str]:
    """The file's meta rows (source, extract date, build time, row count), for the ops check and pages."""
    conn = _connect(path)
    try:
        return {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM meta")}
    finally:
        conn.close()


def covers(conn: sqlite3.Connection, area: Area) -> bool:
    """True when the area's centre lies in a cell that holds businesses in this file."""
    lat = area.center_lat if area.center_lat is not None else (area.south + area.north) / 2
    lon = area.center_lon if area.center_lon is not None else (area.west + area.east) / 2
    row = conn.execute("SELECT 1 FROM cell WHERE lat_i = ? AND lon_i = ?", cell_of(lat, lon)).fetchone()
    return row is not None


def fetch_elements(category: Category, area: Area, *, path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    """The listings Overpass would return for this category and area, nearest the area's centre first, capped the same
    way (``overpass.result_limit``: the caller's ``limit`` when it pages further, else the usual cap)."""
    from gambit.discovery import overpass

    limit = overpass.result_limit(area, limit)
    box = (area.south, area.north, area.west, area.east)
    conn = _connect(path)
    try:
        if not covers(conn, area):
            raise _error(NOT_COVERED)
        try:
            if category.name_regex:
                matcher = re.compile(category.name_regex, re.IGNORECASE)
                rows = conn.execute(
                    "SELECT p.osm_type, p.osm_id, p.lat, p.lon, p.name, p.tags FROM place_box b JOIN place p ON p.rowid = b.id"
                    " WHERE b.min_lat <= ?2 AND b.max_lat >= ?1 AND b.min_lon <= ?4 AND b.max_lon >= ?3 LIMIT ?5",
                    (*box, MAX_SCAN_ROWS))
                found = [row for row in rows if matcher.search(row[4])]
            else:
                pairs = list(category.filters)
                if not pairs:
                    return []
                match = " OR ".join("(t.key = ? AND t.value = ?)" for _ in pairs)
                found = conn.execute(
                    "SELECT DISTINCT p.osm_type, p.osm_id, p.lat, p.lon, p.name, p.tags FROM place_box b"
                    " JOIN place p ON p.rowid = b.id JOIN place_tag t ON t.place = p.rowid"
                    f" WHERE b.min_lat <= ? AND b.max_lat >= ? AND b.min_lon <= ? AND b.max_lon >= ? AND ({match})",
                    (area.north, area.south, area.east, area.west, *(v for pair in pairs for v in pair))).fetchall()
        except sqlite3.Error:
            raise _error(NOT_READY) from None
    finally:
        conn.close()
    lat0 = area.center_lat if area.center_lat is not None else (area.south + area.north) / 2
    lon0 = area.center_lon if area.center_lon is not None else (area.west + area.east) / 2
    found.sort(key=lambda row: (overpass.haversine_miles(lat0, lon0, row[2], row[3]), row[4], row[1]))
    return [_element(row) for row in found[:limit]]


def _element(row: tuple[Any, ...]) -> dict[str, Any]:
    osm_type, osm_id, lat, lon, _name, tags = row
    try:
        parsed = json.loads(tags)
    except ValueError:
        parsed = {}
    return {"type": osm_type, "id": int(osm_id), "lat": lat, "lon": lon,
            "tags": {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}}

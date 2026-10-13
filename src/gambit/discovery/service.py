"""Run one discovery search and store it through the existing ingestion pipeline.

Nothing here has its own business storage. Records go through gambit.ingest (validation,
normalisation, duplicate detection, conflict review, per-business transactions) and everything
shown afterwards is read back from SQLite.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from gambit.ingest.importer import import_document

from . import demo, overpass, ranking

Fetch = Callable[[overpass.Category, overpass.Area], list[dict[str, Any]]]

STATUS_LABELS = {
    "new": "Newly saved",
    "known": "Previously known",
    "known_changed": "Known, data differs",
    "not_saved": "Not saved",
}

# One business as saved in SQLite, found either by identity or in a list. The website,
# coordinates and source link come from the observation that first created the business.
_SELECT = """
SELECT b.id AS business_id, b.name, b.primary_domain AS domain, b.industry, b.location,
       b.created_at, i.provider, o.source_url,
       json_extract(o.raw_json, '$.website') AS website,
       json_extract(o.raw_json, '$.lat') AS lat,
       json_extract(o.raw_json, '$.lon') AS lon,
       (SELECT COUNT(*) FROM import_review_items r
         WHERE (r.business_id = b.id OR r.related_business_id = b.id)
           AND r.status = 'pending_review') AS review_items
FROM businesses b
LEFT JOIN business_identifiers i ON i.business_id = b.id
LEFT JOIN import_observations o ON o.business_id = b.id AND o.outcome = 'inserted'
"""


@dataclass
class BusinessRow:
    business_id: str | None
    name: str
    industry: str | None
    location: str | None
    domain: str | None
    website_url: str | None
    source_url: str | None
    provider: str | None
    lat: float | None
    lon: float | None
    created_at: str | None
    review_items: int = 0
    status: str = "known"  # new | known | known_changed | not_saved
    possible_duplicate: bool = False
    # Where website_url came from: "openstreetmap", "analyst_confirmed" (set by the web layer
    # from the confirmed-website store) or None when no website is known.
    website_source: str | None = None
    # For analyst-confirmed websites: verified_by_gambit | partially_corroborated | analyst_attested.
    website_verification: str | None = None
    # Miles from the ZIP code's point, set only on a ZIP-and-radius search.
    distance_miles: float | None = None
    # For a name search: how closely the name matches what was typed (a plain tier, never a score).
    match_label: str | None = None

    @property
    def is_demo(self) -> bool:
        return self.provider == demo.DEMO_PROVIDER

    @property
    def source_label(self) -> str:
        labels = {overpass.PROVIDER: "OpenStreetMap", demo.DEMO_PROVIDER: "Demo (fictional)"}
        return labels.get(self.provider or "", self.provider or "Unknown")


@dataclass
class DiscoveryRun:
    mode: str  # live | demo
    provider: str
    category_label: str
    area_label: str
    retrieved_at: str
    returned: int  # records handed to ingestion
    skipped: int  # provider results without a usable id or name
    new: int
    known: int  # duplicates plus records whose data differs
    needs_review: int  # conflicts plus possible duplicates
    not_saved: int  # invalid, failed or not processed
    report: dict[str, Any]
    rows: list[BusinessRow] = field(default_factory=list)
    # A ZIP-and-radius search: the radius, how many listings lay inside it, and whether the provider
    # returned its maximum (so closer listings may be missing).
    radius_miles: int | None = None
    within_radius: int = 0
    may_be_incomplete: bool = False
    # For a service category: the OSM tags it matched on, e.g. "craft=plumber", shown on the page.
    tag_basis: str = ""
    # Repeats of the same provider listing that were shown once, how the list is ordered, and the most listings
    # the provider was asked for (a reply of exactly that size may be incomplete).
    duplicates_removed: int = 0
    order_note: str = ""
    provider_limit: int = 0


def _website_url(website: str | None, domain: str | None) -> str | None:
    value = (website or "").strip()
    if value.lower().startswith(("http://", "https://")):
        return value
    if value:
        return "https://" + value
    return f"https://{domain}" if domain else None


def _row_from_db(row: sqlite3.Row) -> BusinessRow:
    website_url = _website_url(row["website"], row["domain"])
    return BusinessRow(
        business_id=row["business_id"],
        name=row["name"],
        industry=row["industry"],
        location=row["location"],
        domain=row["domain"],
        website_url=website_url,
        website_source="openstreetmap" if website_url else None,
        source_url=row["source_url"],
        provider=row["provider"],
        lat=row["lat"],
        lon=row["lon"],
        created_at=row["created_at"],
        review_items=row["review_items"],
    )


def _unsaved_row(record: dict[str, Any], provider: str) -> BusinessRow:
    return BusinessRow(
        business_id=None,
        name=record["name"],
        industry=record.get("industry"),
        location=record.get("location"),
        domain=record.get("primary_domain"),
        website_url=_website_url(record.get("website"), record.get("primary_domain")),
        website_source="openstreetmap" if _website_url(record.get("website"), record.get("primary_domain")) else None,
        source_url=record.get("source_url"),
        provider=provider,
        lat=record.get("lat"),
        lon=record.get("lon"),
        created_at=None,
        status="not_saved",
    )


def overview(conn: sqlite3.Connection) -> dict[str, int]:
    """Real totals read from the database."""
    return {
        "total": conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0],
        "with_website": conn.execute(
            "SELECT COUNT(*) FROM businesses WHERE primary_domain IS NOT NULL"
        ).fetchone()[0],
        "pending_review": conn.execute(
            "SELECT COUNT(*) FROM import_review_items WHERE status = 'pending_review'"
        ).fetchone()[0],
    }


def industries(conn: sqlite3.Connection) -> list[str]:
    """Industries that actually occur in the database, for the filter menu."""
    rows = conn.execute(
        "SELECT DISTINCT industry FROM businesses WHERE industry IS NOT NULL ORDER BY industry"
    )
    return [row[0] for row in rows]


def saved_businesses(
    conn: sqlite3.Connection,
    limit: int = 100,
    *,
    query: str | None = None,
    industry: str | None = None,
    with_website: bool = False,
    also_with_website: tuple[str, ...] = (),
) -> list[BusinessRow]:
    """The newest saved businesses, read from SQLite, optionally filtered.

    ``also_with_website`` lists business ids that have an analyst-confirmed website even though
    the database itself holds none, so the "has website" filter includes them."""
    clauses, params = [], []
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("b.name LIKE ? ESCAPE '\\'")
        params.append(f"%{escaped}%")
    if industry:
        clauses.append("b.industry = ?")
        params.append(industry)
    if with_website:
        marks = ",".join("?" for _ in also_with_website)
        clauses.append(f"(b.primary_domain IS NOT NULL{f' OR b.id IN ({marks})' if marks else ''})")
        params.extend(also_with_website)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    rows = conn.execute(
        _SELECT + where + " ORDER BY b.created_at DESC, b.rowid LIMIT ?", (*params, limit)
    )
    return [_row_from_db(row) for row in rows.fetchall()]


def business_by_id(conn: sqlite3.Connection, business_id: str) -> BusinessRow | None:
    """One saved business, or None when the id is unknown."""
    row = conn.execute(_SELECT + " WHERE b.id = ?", (business_id,)).fetchone()
    return _row_from_db(row) if row else None


def run_discovery(
    conn: sqlite3.Connection,
    *,
    mode: str,
    category_key: str | None = None,
    name_category: overpass.Category | None = None,
    area_key: str | None = None,
    area: overpass.Area | None = None,
    fetch: Fetch | None = None,
) -> DiscoveryRun:
    """Search, ingest and read the outcome back from SQLite.

    ``mode`` is "live" (OpenStreetMap through ``fetch``) or "demo" (fictional records, no
    network). The area comes either from ``area_key`` (a key of the fixed ``overpass.AREAS``) or
    from a validated ``area`` object (built from geocoding and already range- and size-checked by
    the geocoding layer); exactly one must be given. Raises overpass.DiscoveryError if a live
    search fails; nothing is saved then.

    Search by a fixed category (``category_key``) or by business name (``name_category``, made by
    ``overpass.name_category``); exactly one must be given.
    """
    if mode not in ("live", "demo") or (category_key is None) == (name_category is None):
        raise ValueError("Unknown mode or category.")
    if category_key is not None and category_key not in overpass.CATEGORIES:
        raise ValueError("Unknown mode or category.")
    if name_category is not None and not name_category.name_regex:
        raise ValueError("A name search needs a name pattern.")
    if (area_key is None) == (area is None):
        raise ValueError("Pass exactly one of area_key or area.")
    if area_key is not None:
        if area_key not in overpass.AREAS:
            raise ValueError("Unknown area.")
        area = overpass.AREAS[area_key]
    assert area is not None  # for type-checkers; guaranteed by the checks above
    category = name_category if name_category is not None else overpass.CATEGORIES[category_key]

    within_radius, may_be_incomplete, provider_limit = 0, False, 0
    if mode == "demo":
        if name_category is not None:  # fictional listings whose names match, from every demo category
            matcher = re.compile(name_category.name_regex, re.IGNORECASE)
            fictional = [r for each in overpass.CATEGORIES.values() for r in demo.demo_records(each) if matcher.search(r["name"])]
        else:
            fictional = demo.demo_records(category)
        provider, records, skipped = demo.DEMO_PROVIDER, fictional, 0
    else:
        provider = overpass.PROVIDER
        elements = (fetch or overpass.fetch_elements)(category, area)
        provider_limit = overpass.RADIUS_QUERY_LIMIT if area.radius_m else overpass.MAX_RESULTS
        may_be_incomplete = len(elements) >= provider_limit  # a full reply may have had more behind it
        records, skipped = overpass.elements_to_records(elements, category)

    # Provider-independent post-processing on the normalized records: collapse repeats of the SAME provider
    # listing, place each one against the ZIP circle (when there is one), order deterministically, then cap.
    records, duplicates_removed = ranking.dedupe(records)
    if area.radius_m and mode == "live":
        pairs = overpass.inside_circle(records, area)
        within_radius = len(pairs)
        candidates = [ranking.Candidate(record, distance) for record, distance in pairs]
    else:
        candidates = [ranking.Candidate(record) for record in records]
    ranked = ranking.rank(candidates, typed=category.typed_name)
    if mode == "live":
        ranked = ranked[:overpass.MAX_RESULTS]
    records = [candidate.record for candidate in ranked]
    by_name = bool(category.typed_name)
    order_note = ""
    if mode == "live":
        order_note = (
            ("how closely the name matches, then distance" if area.radius_m else "how closely the name matches, then name")
            if by_name else ("distance (nearest first)" if area.radius_m else "name")
        )

    retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report = import_document(
        conn,
        {"provider": provider, "retrieved_at": retrieved_at, "businesses": records},
        source_name=f"{provider}-{category.key}-{area.key}",
    )

    flagged = {
        problem["business_id"]
        for problem in report.problems
        if problem["outcome"] == "possible_duplicate"
    }
    rows = []
    for record in records:
        found = conn.execute(
            _SELECT + " WHERE i.provider = ? AND i.external_id = ?",
            (provider, record["external_id"]),
        ).fetchone()
        if found is None:
            rows.append(_unsaved_row(record, provider))
            continue
        row = _row_from_db(found)
        seen = conn.execute(
            "SELECT outcome FROM import_observations WHERE run_id = ? AND business_id = ? "
            "ORDER BY rowid LIMIT 1",
            (report.run_id, row.business_id),
        ).fetchone()
        row.status = {"inserted": "new", "conflict": "known_changed"}.get(seen[0] if seen else "", "known")
        row.possible_duplicate = row.business_id in flagged
        rows.append(row)
    for row, candidate in zip(rows, ranked):
        row.distance_miles = candidate.distance_miles
        if by_name:
            row.match_label = ranking.match_label(category.typed_name, candidate.record["name"])

    return DiscoveryRun(
        mode=mode,
        provider=provider,
        category_label=category.label,
        area_label=area.label,
        retrieved_at=retrieved_at,
        returned=len(records),
        skipped=skipped,
        new=report.inserted,
        known=report.duplicates_skipped + report.conflicts,
        needs_review=report.conflicts + report.possible_duplicates_flagged,
        not_saved=report.invalid + report.failed + report.not_processed,
        report=report.to_dict(),
        rows=rows,
        radius_miles=round(area.radius_m / 1609.344) if area.radius_m else None,
        within_radius=within_radius,
        may_be_incomplete=may_be_incomplete,
        tag_basis=", ".join(f"{key}={value}" for key, value in category.filters) if category.service and mode == "live" else "",
        duplicates_removed=duplicates_removed,
        order_note=order_note,
        provider_limit=provider_limit,
    )

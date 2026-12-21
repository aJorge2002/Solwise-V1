"""Solwise's own list of US businesses by type, from Overture Maps places (2026-12-21).

The OpenStreetMap list (``local_places``) covers the western states and says nothing about whether a business publishes an
email. Overture's places have a type, and many have a website and an email, for the whole country. This file keeps only
what Leads can use: an open US business of a type Solwise knows, with a website of its own. It is a separate file from the
OpenStreetMap list and holds no OpenStreetMap data, for the same licence reason as ``website_index``.

The order matters more than the size. A business that publishes an email on its own domain comes first and a chain (one
website with many places) last, so a search reads the websites most likely to give a contact first. That email only sets
the order: the website itself still decides who is contacted and whether the business is the right type.

Build (offline, standard library): ``python -m gambit.discovery.business_list places.jsonl businesses.sqlite``, from
``scripts/download_businesses.py``. The file is opened read only per search and every query uses an index."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import sys
import zlib
from array import array
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from typing import Any

from gambit.discovery.website_index import LICENSE_NOTE, BuildError, _one_build, _sync

DB_VAR = "GAMBIT_BUSINESSES_DB"
SCHEMA_VERSION = 1
SOURCE = "Overture Maps"
MIN_CONFIDENCE = 0.5
CHAIN_PLACES = 6        # one website listed for this many places is a chain: head office answers, not the branch
MAX_CHANGE = 0.30

# Solwise customer type -> Overture types. A place takes the type of its most specific Overture level that is listed here,
# so "general_dentistry" is a dental office through its parent. ``_NOT`` stops a level from taking its parent's type.
KINDS: dict[str, tuple[str, ...]] = {k: tuple(v.split()) for k, v in {
    "dental_offices": "dental_clinic oral_and_maxillofacial_surgery",
    "medical_practices": "doctors_office specialized_health_care primary_care_or_general_clinic pediatric_clinic surgery "
                         "reproductive_perinatal_and_womens_care urgent_care_clinic walk_in_clinic outpatient_care_facility "
                         "specialized_medical_facility chiropractic",
    "physical_therapy": "physical_medicine_and_rehabilitation",
    "veterinary_clinics": "veterinary_care",
    "pharmacies": "pharmacy_and_drug_store",
    "law_firms": "attorney_or_law_firm",
    "accounting_firms": "accountant tax_service bookkeeper payroll_service",
    "insurance_agencies": "insurance_agency health_insurance_office",
    "real_estate_agencies": "real_estate_agent commercial_real_estate",
    "property_managers": "property_management homeowner_association",
    "financial_advisors": "financial_advising investment_management_company",
    "architects": "architect architectural_designer landscape_architect",
    "it_companies": "information_technology_company software_development it_service_and_computer_repair",
    "marketing_agencies": "advertising_agency marketing_agency internet_marketing_service public_relations "
                          "social_media_agency copywriting_service web_designer graphic_designer media_agency "
                          "b2b_advertising_and_marketing_service",
    "hvac_contractors": "hvac_service air_duct_cleaning_service",
    "plumbing_companies": "plumbing water_heater_installation_repair",
    "electricians": "electrician solar_installation",
    "roofers": "roofing gutter_service",
    "builders": "contractor home_developer builder kitchen_remodeling bathroom_remodeling",
    "landscapers": "landscaping",
    "auto_repair": "automotive_repair auto_body_shop auto_glass_service oil_change_station truck_repair motorcycle_repair",
    "car_dealers": "auto_dealer motorcycle_dealer recreational_vehicle_dealer boat_dealer commercial_vehicle_dealer",
    "car_washes": "car_wash auto_detailing",
    "beauty_salons": "beauty_salon nail_salon hair_salon barber skin_care_and_makeup hair_removal eyelash_service",
    "spas": "spa massage_therapy",
    "fitness_studios": "gym fitness_studio",
    "restaurants": "restaurant fast_food_restaurant caterer",
    "cafes": "cafe coffee_shop tea_room bubble_tea_shop smoothie_juice_bar",
    "bars": "bar lounge dance_club",
    "event_venues": "event_venue party_and_event_planning wedding_planning",
    "independent_retailers": "fashion_and_apparel_store flowers_and_gifts_store furniture_store home_goods_store "
                             "books_music_and_video_store toys_and_games_store sporting_goods_store "
                             "arts_crafts_and_hobby_store personal_care_and_beauty_store second_hand_store",
    "grocery_stores": "grocery_store convenience_store specialty_foods_store health_food_store butcher_shop",
    "self_storage": "self_storage_facility",
    "funeral_homes": "funeral_service",
    "hotels": "hotel resort inn bed_and_breakfast lodge",
    "warehouses": "b2b_storage distribution_service",
    "manufacturers": "manufacturer",
    "nonprofits": "charity_organization non_governmental_association social_and_human_service food_bank homeless_shelter "
                  "animal_adoption_or_rescue",
    "places_of_worship": "place_of_worship christian_place_of_worship jewish_place_of_worship muslim_place_of_worship "
                         "buddhist_place_of_worship hindu_place_of_worship religious_organization",
    "schools": "elementary_school middle_school high_school private_school public_school religious_school "
               "montessori_school school_district_office school",
    "colleges": "college_university vocational_and_technical_school",
    "childcare": "preschool child_care_and_day_care after_school_program",
    "libraries": "library",
    "government_offices": "government_office",
    "senior_living": "senior_living_facility hospice home_health_care elder_care_planning",
    "hospitals": "hospital specialty_hospital",
    "optometrists": "vision_or_eye_care_clinic eyewear_store",
    "mental_health": "behavioral_or_mental_health_clinic abuse_and_addiction_treatment_center",
    "pet_businesses": "animal_and_pet_store pet_care_service pet_store",
    "bakeries": "bakery patisserie_cake_shop",
    "breweries_wineries": "brewery winery distillery cidery",
    "coworking": "coworking_space shared_office_space",
    "banks": "bank credit_union mortgage_lender",
    "staffing_agencies": "employment_agency b2b_executive_search_consultants b2b_human_resource_service",
    "consultancies": "business_consulting b2b_business_management_service food_consultant",
    "engineering_firms": "engineering_service structural_engineer civil_engineer mechanical_engineer land_surveying",
    "travel_agencies": "travel_agent tour_operator",
    "print_shops": "printing_service sign_making",
    "auto_parts": "vehicle_parts_store tire_shop tire_dealer_and_repair",
    "gas_stations": "gas_station",
    "laundries": "laundry_service",
    "music_dance_schools": "music_school art_school drama_school dance_school",
    "tutoring_centers": "tutoring_service test_preparation language_school driving_school",
    "sports_clubs": "golf_course sport_or_recreation_club sport_or_fitness_facility marina",
    "community_centers": "community_center youth_organization senior_citizen_service",
    "arts_venues": "theatre_venue performing_arts_venue movie_theater music_venue museum art_gallery",
    "electronics_stores": "electronics_store mobile_phone_repair",
    "home_stores": "hardware_home_and_garden_store",
    "specialty_trades": "painting carpenter key_and_locksmith handyman masonry_concrete flooring_contractor "
                        "paving_contractor drywall_service tiling plasterer glass_and_mirror_sales_service "
                        "garage_door_service fence_and_gate_sales_service pest_control_service damage_restoration "
                        "cabinet_sales_service countertop_installation windows_installation foundation_repair "
                        "insulation_installation siding pressure_washing carpet_cleaning cleaning_service home_cleaning "
                        "window_washing pool_cleaning pool_and_hot_tub_service appliance_repair_service "
                        "excavation_service demolition_service welder chimney_service",
    "logistics_companies": "mover courier_and_delivery_service freight_and_cargo_service motor_freight_trucking",
    "car_rentals": "rental_service party_equipment_rental",
    "photo_studios": "photography_service videographer video_film_production",
    "telecom_companies": "telecommunications_service telecommunications_company internet_service_provider",
    "media_publishers": "media_news_company print_media",
    "research_institutes": "research_institute",
    "apartment_communities": "apartment condominium housing_cooperative",
    "retail_chains": "shopping_mall department_store superstore warehouse_club_store",
}.items()}
_NOT = frozenset("atm mobile_phone_accessory_store web_hosting_service emergency_department ambulance_or_ems_service "
                 "sport_court skate_park swimming_pool playground".split())
_KIND_OF = {node: kind for kind, nodes in KINDS.items() for node in nodes}

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE biz (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, rank INTEGER NOT NULL, mix INTEGER NOT NULL,
                  name TEXT NOT NULL, website TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
                  address TEXT NOT NULL, state TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL);
"""


def configured_path(environ: Mapping[str, str]) -> Path | None:
    raw = str(environ.get(DB_VAR) or "").strip()
    return Path(raw) if raw else None


def ready(path: Path | None) -> bool:
    return path is not None and path.is_file()


def kind_of(taxonomy: Mapping[str, Any] | None) -> str:
    """The Solwise customer type of an Overture taxonomy, or "" when it is not a business Solwise looks for."""
    levels = list((taxonomy or {}).get("hierarchy") or []) or [(taxonomy or {}).get("primary") or ""]
    for level in reversed(levels):
        if level in _NOT:
            return ""
        if level in _KIND_OF:
            return _KIND_OF[level]
    return ""


def _domain(url: str) -> str:
    host = re.sub(r"^[a-z]+://", "", url.strip().lower()).split("/")[0].split("?")[0].split(":")[0]
    return host[4:] if host.startswith("www.") else host


def record_of(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One row of the list, or None for a place Leads cannot use."""
    from gambit.outreach.buyers import state_code
    from gambit.outreach.website_match import usable_website

    kind = kind_of(item.get("taxonomy"))
    name = " ".join(str((item.get("names") or {}).get("primary") or "").split())[:200]
    if not kind or not name or not item.get("id") or float(item.get("confidence") or 0) < MIN_CONFIDENCE:
        return None
    if str(item.get("operating_status") or "open") != "open":
        return None
    where = (item.get("addresses") or [{}])[0] or {}
    if str(where.get("country") or "").upper() != "US":
        return None
    site = next((str(u).strip() for u in item.get("websites") or [] if usable_website(str(u).strip())), "")
    box = item.get("bbox") or {}
    lat, lon = box.get("ymin"), box.get("xmin")
    if not site or lat is None or lon is None or not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    domain = _domain(site)
    email = next((e for e in (str(x).strip().lower() for x in item.get("emails") or [])
                  if "@" in e and (e.rpartition("@")[2] == domain or domain.endswith("." + e.rpartition("@")[2]))), "")
    state = state_code(str(where.get("region") or "").rpartition("-")[2])
    town = " ".join(x for x in (state, str(where.get("postcode") or "")[:5]) if x)
    address = ", ".join(x for x in (str(where.get("freeform") or "").strip(), str(where.get("locality") or "").strip(), town) if x)
    return {"kind": kind, "rank": 0 if email else 1, "mix": zlib.crc32(str(item["id"]).encode()), "name": name,
            "website": site, "domain": domain, "email": email, "phone": str((item.get("phones") or [""])[0] or "")[:40],
            "address": address[:300], "state": state, "lat": float(lat), "lon": float(lon)}


def _write(records: Iterable[dict[str, Any] | None], target: Path, meta: Mapping[str, str]) -> int:
    conn = sqlite3.connect(target)
    try:
        conn.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF; PRAGMA temp_store = FILE;" + SCHEMA)
        names = ("kind", "rank", "mix", "name", "website", "email", "phone", "address", "state", "lat", "lon")
        put = f"INSERT INTO biz ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})"
        # How many places each website has, by a short hash of its domain, counted up to CHAIN_PLACES. A fixed 64 MB: a dict
        # of five million websites took over 300 MB beside the live app. A rare clash only moves a business later.
        places = bytearray(1 << 26)
        where = array("I")
        for r in records:
            if r is not None:
                site = zlib.crc32(r["domain"].encode()) % len(places)
                places[site] = min(places[site] + 1, CHAIN_PLACES)
                where.append(site)
                conn.execute(put, tuple(r[n] for n in names))
        conn.executemany("UPDATE biz SET rank = 2 WHERE id = ?",
                         ((i,) for i, site in enumerate(where, start=1) if places[site] >= CHAIN_PLACES))
        conn.execute("CREATE INDEX biz_page ON biz (kind, rank, mix, id)")
        conn.execute("CREATE INDEX biz_near ON biz (kind, lat, lon)")
        count = int(conn.execute("SELECT count(*) FROM biz").fetchone()[0])
        states = [r[0] for r in conn.execute("SELECT DISTINCT state FROM biz WHERE state != '' ORDER BY state")]
        rows = {**meta, "schema_version": str(SCHEMA_VERSION), "row_count": str(count), "states": ",".join(states),
                "source": SOURCE, "license": LICENSE_NOTE,
                "with_email": str(conn.execute("SELECT count(*) FROM biz WHERE email != ''").fetchone()[0]),
                "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        conn.executemany("INSERT INTO meta VALUES (?, ?)", sorted(rows.items()))
        conn.commit()
        conn.execute("ANALYZE")
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BuildError("integrity check failed")
        return count
    finally:
        conn.close()


def build(items: Iterable[Mapping[str, Any]], target: Path, *, meta: Mapping[str, str], min_rows: int = 1) -> int:
    return build_records(map(record_of, items), target, meta=meta, min_rows=min_rows)


def build_records(records: Iterable[dict[str, Any] | None], target: Path, *, meta: Mapping[str, str], min_rows: int = 1) -> int:
    """Write ``<target>.new``, check it, then swap it in with one rename. The old file stays on any failure."""
    with _one_build(target):
        fresh = target.with_name(target.name + ".new")
        fresh.unlink(missing_ok=True)
        try:
            count = _write(records, fresh, meta)
            if count < min_rows:
                raise BuildError(f"only {count} businesses (at least {min_rows} expected)")
            before = int((info(target) if target.is_file() else {}).get("row_count") or 0)
            if before and abs(count - before) > before * MAX_CHANGE:
                raise BuildError(f"{count} businesses against {before} last time: more than a {MAX_CHANGE:.0%} change")
            _sync(fresh)
            os.replace(fresh, target)
            _sync(target.parent)
            return count
        except BaseException:
            fresh.unlink(missing_ok=True)
            raise


def _connect(path: Path) -> sqlite3.Connection:
    """Read only. Raises LookupError when the file is missing, damaged or of another version."""
    if not path.is_file():
        raise LookupError("business list unavailable")
    conn = None
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=3)
        version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except sqlite3.Error:
        if conn is not None:
            conn.close()
        raise LookupError("business list unavailable") from None
    if version is None or str(version[0]) != str(SCHEMA_VERSION):
        conn.close()
        raise LookupError("business list has another version")
    return conn


def info(path: Path) -> dict[str, str]:
    try:
        conn = _connect(path)
    except LookupError:
        return {}
    try:
        return {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM meta")}
    finally:
        conn.close()


def coverage(path: Path | None) -> dict[str, Any] | None:
    """What the list holds, for the line beside Nationwide (the same shape as ``local_places.coverage``)."""
    got = info(path) if path is not None else {}
    if not got:
        return None
    return {"states": [s for s in got.get("states", "").split(",") if s], "places": int(got.get("row_count") or 0),
            "extract_date": got.get("release", ""), "region": "United States", "source": SOURCE}


_COLUMNS = "id, name, website, email, phone, address, lat, lon, kind"


def find(path: Path, kinds: Iterable[str], *, limit: int, near: tuple[float, float, float] | None = None) -> list[dict[str, Any]]:
    """The best ``limit`` businesses of ``kinds``: each kind in turn, a published email first and chains last. ``near`` is
    (latitude, longitude, miles) and puts the nearest first. A longer page always starts with the shorter one."""
    kinds = [k for k in dict.fromkeys(kinds) if k in KINDS]
    if not kinds or limit < 1:
        return []
    conn = _connect(path)
    try:
        per_kind = [_near(conn, k, near, limit) if near else conn.execute(
            f"SELECT {_COLUMNS}, rank FROM biz WHERE kind = ? ORDER BY rank, mix, id LIMIT ?", (k, limit)).fetchall() for k in kinds]
    except sqlite3.Error:
        raise LookupError("business list unavailable") from None
    finally:
        conn.close()
    order = sorted((row[-1] == 2, turn, which, row) for which, rows in enumerate(per_kind) for turn, row in enumerate(rows))
    keys = _COLUMNS.split(", ")
    return [dict(zip(keys, row)) for *_, row in order[:limit]]


def _near(conn: sqlite3.Connection, kind: str, near: tuple[float, float, float], limit: int) -> list[tuple[Any, ...]]:
    from gambit.discovery.overpass import haversine_miles
    lat, lon, miles = near
    dlat = miles / 69.0
    dlon = miles / (69.17 * max(math.cos(math.radians(lat)), 0.01))
    rows = conn.execute(f"SELECT {_COLUMNS}, rank FROM biz WHERE kind = ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                        (kind, lat - dlat, lat + dlat, lon - dlon, lon + dlon)).fetchall()
    away = [(row[-1], haversine_miles(lat, lon, row[6], row[7]), row[0], row) for row in rows]
    return [row for _, d, _, row in sorted(away) if d <= miles][:limit]


def _parse(lines: list[str]) -> list[dict[str, Any]]:
    out = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        record = record_of(item) if isinstance(item, dict) else None
        if record is not None:
            out.append(record)
    return out


def _records(lines: Iterable[str], workers: int) -> Iterator[dict[str, Any]]:
    source = iter(lines)
    chunks = iter(lambda: list(islice(source, 5000)), [])
    if workers <= 1:
        for chunk in chunks:
            yield from _parse(chunk)
        return
    from collections import deque
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(workers) as pool:   # a few chunks at a time, in order, so memory stays small
        waiting = deque(pool.submit(_parse, c) for c in islice(chunks, workers * 2))
        while waiting:
            yield from waiting.popleft().result()
            waiting.extend(pool.submit(_parse, c) for c in islice(chunks, 1))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.discovery.business_list", description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="JSON lines of Overture places (scripts/download_businesses.py)")
    parser.add_argument("target", type=Path)
    parser.add_argument("--release", default="", help="the Overture release, shown beside Nationwide")
    parser.add_argument("--min-rows", type=int, default=500_000)
    parser.add_argument("--workers", type=int, default=1, help="1 on the small server; more on a workstation")
    args = parser.parse_args(argv)
    try:
        with args.source.open(encoding="utf-8", errors="replace") as lines:
            count = build_records(_records(lines, args.workers), args.target, meta={"release": args.release}, min_rows=args.min_rows)
    except (BuildError, OSError, sqlite3.Error) as error:
        print(f"business_list: FAILED, the old file was kept: {error}", file=sys.stderr)
        return 1
    print(f"business_list: ok, {count} businesses in {args.target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

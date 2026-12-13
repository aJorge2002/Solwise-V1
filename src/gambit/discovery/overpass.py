"""Business discovery through OpenStreetMap's public Overpass API.

Only approved query templates are used. A category and an area come from fixed lists. A business
name search is the one place typed text is involved, and it is reduced first to a strict pattern
of letters, digits and fixed wildcards (``clean_name_query``): no typed character other than
those can reach a query. Each request is explicit, single and bounded: a fixed
endpoint, a timeout, a result limit and a response-size cap. Nothing runs in the background.

The data belongs to OpenStreetMap contributors and is available under the Open Database
License (ODbL). Every record keeps its provider-scoped id, a link to its OSM page and an
attribution notice. Fields OpenStreetMap does not provide are left out, never filled in.
Phone numbers and email addresses are deliberately not collected.
"""

from __future__ import annotations

import json
import math
import os
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from gambit.ingest.records import domain_key

ENDPOINT = "https://overpass-api.de/api/interpreter"
# 2026-11-28: a second public Overpass instance (listed on the OpenStreetMap wiki). The free client report asks it
# first (it answered in seconds while the main one took over 30), then the main one; nothing else uses it yet.
MIRROR_ENDPOINT = "https://overpass.kumi.systems/api/interpreter"
ENDPOINTS = frozenset({ENDPOINT, MIRROR_ENDPOINT})
USER_AGENT = "gambit-discovery/0.1 (local prototype; https://github.com/aJorge2002/gambit)"
PROVIDER = "openstreetmap"
ATTRIBUTION = "© OpenStreetMap contributors"
LICENSE = "ODbL-1.0"
COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"

MAX_RESULTS = 10
RADIUS_CHOICES = (5, 10, 25, 50)  # miles offered for a ZIP search
MAX_PAGED_RESULTS = 600  # 2026-12-12 (Leads): the most a paging run asks one search for (10 pages of 60)
RADIUS_QUERY_LIMIT = 60  # a radius search asks for more, because many in the box fall outside the circle
_METERS_PER_MILE = 1609.344
_EARTH_RADIUS_MILES = 3958.7613
_METERS_PER_DEGREE_LAT = math.pi / 180 * 6_371_000  # the same sphere haversine_miles uses
_BOX_MARGIN = 1.01  # the box is a hair larger than the circle, so no listing on its edge is clipped
QUERY_TIMEOUT_SECONDS = 25  # how long the service may work on the query
REQUEST_TIMEOUT_SECONDS = 30  # how long Gambit waits for the reply
MAX_RESPONSE_BYTES = 2_000_000  # client-side: larger replies are read no further and discarded
MAX_QUERY_MAXSIZE = 8_000_000  # server-side [maxsize:...] memory budget; cities need more than a village

_OSM_TYPES = {"node", "way", "relation"}
_WEBSITE_TAGS = ("website", "contact:website", "url")


@dataclass(frozen=True)
class Category:
    key: str
    label: str  # shown in the menu
    industry: str  # stored as the business's industry
    filters: tuple[tuple[str, str], ...]  # OSM tag key/value pairs; matching any one qualifies
    # A name search has no fixed tags: it carries the strict pattern made by ``clean_name_query``.
    name_regex: str = ""
    # True for a service category (plumbing, dentists ...): found by what the business is mapped as, with the
    # tags stated on the page. The five original categories are broad, hand-picked groups and are not.
    service: bool = False
    # For a name search: the typed words, folded (lower case, no accents, no punctuation), used to rank results.
    typed_name: str = ""


@dataclass(frozen=True)
class Area:
    """A fixed rectangle (degrees). Overpass answers bounding-box searches much faster than
    tag-then-radius searches, which can time out."""

    key: str
    label: str
    south: float
    west: float
    north: float
    east: float
    # Set for a ZIP-and-radius search: the circle the box was made around. The query still uses the
    # box (fast); ``nearest_within`` then keeps only listings truly inside the circle.
    center_lat: float | None = None
    center_lon: float | None = None
    radius_m: int | None = None


CATEGORIES = {
    "cafe": Category("cafe", "Cafés", "Café", (("amenity", "cafe"),)),
    "fitness": Category(
        "fitness",
        "Fitness facilities",
        "Fitness facility",
        (("leisure", "fitness_centre"), ("amenity", "gym")),
    ),
    "restaurant": Category(
        "restaurant",
        "Restaurants & food service",
        "Restaurant",
        (("amenity", "restaurant"), ("amenity", "fast_food")),
    ),
    "retail": Category(
        "retail",
        "Retail & shopping",
        "Retail",
        # A fixed allow-list of shop values, never a bare shop presence filter, so unrelated
        # shop types are not pulled in.
        (("shop", "convenience"), ("shop", "supermarket"), ("shop", "clothes"), ("shop", "gift")),
    ),
    "beauty": Category(
        "beauty",
        "Beauty & personal care",
        "Beauty & personal care",
        (("shop", "hairdresser"), ("shop", "beauty"), ("leisure", "spa")),
    ),
    # Service categories. Each tag below has an English OpenStreetMap wiki page that says what it means and
    # tens of thousands of uses (Taginfo, checked 2026-10-11; counts are in docs/brain/03 Status.md). Only
    # tags like that are listed: a word without a documented tag is searched by name instead, never guessed.
    # Deliberately NOT mapped: shop=plumbing (plumbing supplies), shop=dry_cleaning and shop=laundry (a
    # different business from building cleaning), and trades with few documented uses (pest control, locksmiths).
    "plumbing": Category("plumbing", "Plumbing", "Plumbing", (("craft", "plumber"),), service=True),
    "electrical": Category("electrical", "Electrical services", "Electrical services", (("craft", "electrician"),), service=True),
    "roofing": Category("roofing", "Roofing", "Roofing", (("craft", "roofer"),), service=True),
    "hvac": Category("hvac", "HVAC", "HVAC", (("craft", "hvac"),), service=True),
    "auto_repair": Category("auto_repair", "Auto repair", "Auto repair", (("shop", "car_repair"),), service=True),
    "cleaning": Category("cleaning", "Cleaning services", "Cleaning services", (("craft", "cleaning"),), service=True),
    "landscaping": Category("landscaping", "Landscaping", "Landscaping", (("craft", "gardener"),), service=True),
    "accounting": Category("accounting", "Accounting services", "Accounting services", (("office", "accountant"),), service=True),
    "house_painting": Category("house_painting", "Painting contractors", "Painting contractors", (("craft", "painter"),), service=True),
    "dentist": Category("dentist", "Dentists", "Dentists", (("amenity", "dentist"), ("healthcare", "dentist")), service=True),
    "veterinary": Category("veterinary", "Veterinarians", "Veterinarians", (("amenity", "veterinary"),), service=True),
    "law_office": Category("law_office", "Law offices", "Law offices", (("office", "lawyer"),), service=True),
}
AREAS = {
    # About 3 km around the city centre (35.2828, -120.6596).
    "san-luis-obispo": Area("san-luis-obispo", "San Luis Obispo, CA", 35.256, -120.693, 35.310, -120.627),
}


class DiscoveryError(Exception):
    """A search could not be completed. ``message`` is safe to show to the user."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_BUSY = (
    "service_busy",
    "The Overpass service is busy or temporarily unavailable. Try again in a minute.",
)
_HTTP_ERRORS = {
    429: (
        "rate_limited",
        "OpenStreetMap's Overpass service is asking clients to slow down. "
        "Wait a minute, then try again.",
    ),
    502: _BUSY,
    503: _BUSY,
    504: _BUSY,
}


# A name search only returns listings that look like businesses: they must carry one of these tags.
# Streets, parks, house numbers and boundaries are never results.
NAME_SEARCH_KEYS = ("amenity", "shop", "office", "craft", "healthcare", "leisure")
MIN_NAME_CHARS = 3
MAX_NAME_CHARS = 60
_ACCENTED = {  # a typed letter also matches its accented forms, so "pinata" finds "Piñata"
    "a": "àáâãäå", "c": "ç", "e": "èéêë", "i": "ìíîï", "n": "ñ", "o": "òóôõö", "u": "ùúûü", "y": "ýÿ",
}


def fold_words(text: object) -> list[str]:
    """The words of ``text`` in plain form: lower case, accents removed, punctuation as separators."""
    if not isinstance(text, str):
        return []
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)).casefold()
    return [word for word in re.split(r"[^a-z0-9]+", plain) if word]


def clean_name_query(text: object) -> str | None:
    """Reduce typed text to a strict search pattern, or None when there is too little (or too much) to search.

    The pattern is built only from letters and digits (a-z, 0-9, with fixed accent classes) and the fixed
    wildcard ``.{1,3}`` between words. Every other typed character (quotes, brackets, backslashes, regex
    or query syntax, control and invisible characters) is discarded, so typed text can never alter the query.
    """
    if not isinstance(text, str):
        return None
    words = fold_words(text)
    size = sum(len(word) for word in words)
    if size < MIN_NAME_CHARS or size > MAX_NAME_CHARS:
        return None

    def letter(char: str) -> str:
        return f"[{char}{_ACCENTED[char]}]" if char in _ACCENTED else char

    return ".{1,3}".join("".join(letter(char) for char in word) for word in words)


def name_category(typed: str) -> Category | None:
    """The search for listings whose name contains ``typed`` (words in order, any case), or None."""
    pattern = clean_name_query(typed)
    if pattern is None:
        return None
    shown = re.sub(r"\s+", " ", "".join(ch for ch in typed if ch.isprintable())).strip()[:MAX_NAME_CHARS]
    return Category("name", f"listings named “{shown}”", "Business", (), pattern, typed_name=" ".join(fold_words(typed)))


def industry_from_tags(tags: dict[str, Any]) -> str:
    """A readable industry from what the listing itself says (shop, amenity, craft ...), else "Business"."""
    for key in NAME_SEARCH_KEYS:
        value = tags.get(key)
        if isinstance(value, str) and value.strip() and value != "yes":
            return value.replace("_", " ").strip().title()[:60]
    return "Business"


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in miles between two points given in degrees."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def area_around(lat: float, lon: float, miles: int, *, key: str, label: str) -> Area:
    """A search area for the circle of ``miles`` around a point: its bounding box plus the circle itself.

    Only the offered radii are accepted; anything else raises ValueError."""
    if isinstance(miles, bool) or not isinstance(miles, int) or miles not in RADIUS_CHOICES:
        raise ValueError("The radius must be 5, 10, 25 or 50 miles.")
    if not (math.isfinite(lat) and math.isfinite(lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("The centre is not a valid position.")
    radius_m = round(miles * _METERS_PER_MILE)
    dlat = radius_m / _METERS_PER_DEGREE_LAT * _BOX_MARGIN
    cos_lat = max(math.cos(math.radians(lat)), 0.01)
    dlon = radius_m / (_METERS_PER_DEGREE_LAT * cos_lat) * _BOX_MARGIN
    return Area(
        key=key, label=label, south=max(-90.0, lat - dlat), west=max(-180.0, lon - dlon),
        north=min(90.0, lat + dlat), east=min(180.0, lon + dlon), center_lat=lat, center_lon=lon, radius_m=radius_m,
    )


def _position(element: dict[str, Any]) -> tuple[float, float] | None:
    """The element's position as finite, in-range numbers, or None. Text and NaN are not positions."""
    coordinates = _coordinates(element) if isinstance(element, dict) else None
    if coordinates is None:
        return None
    lat, lon = float(coordinates[0]), float(coordinates[1])
    if not (math.isfinite(lat) and math.isfinite(lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def nearest_within(elements: list[dict[str, Any]], area: Area, *, limit: int) -> tuple[list[dict[str, Any]], int]:
    """The ``limit`` nearest elements that lie inside the area's circle, nearest first, and how many lie inside.

    An element with no usable position cannot be placed, so it is never included."""
    inside = inside_circle(elements, area)
    inside.sort(key=lambda pair: (pair[1], str((pair[0].get("tags") or {}).get("name") or pair[0].get("name") or "")))
    return [pair[0] for pair in inside[:limit]], len(inside)


def inside_circle(elements: list[dict[str, Any]], area: Area) -> list[tuple[dict[str, Any], float]]:
    """Every element (or normalized record) that lies inside the area's circle, with its distance in miles.
    One with no usable position cannot be placed, so it is never included."""
    if area.center_lat is None or area.center_lon is None or area.radius_m is None:
        raise ValueError("The area has no circle to measure from.")
    miles = area.radius_m / _METERS_PER_MILE
    inside: list[tuple[dict[str, Any], float]] = []
    for element in elements:
        position = _position(element)
        if position is None:
            continue
        distance = haversine_miles(area.center_lat, area.center_lon, *position)
        if distance <= miles + 1e-9:
            inside.append((element, distance))
    return inside


def result_limit(area: Area, limit: int | None = None) -> int:
    """How many listings one search returns: ``limit`` when a caller pages further (2026-12-12, Leads), else the usual
    cap (``RADIUS_QUERY_LIMIT`` for a radius search, ``MAX_RESULTS`` otherwise)."""
    if limit is not None:
        return max(1, min(int(limit), MAX_PAGED_RESULTS))
    return RADIUS_QUERY_LIMIT if area.radius_m else MAX_RESULTS


def build_query(category: Category, area: Area, limit: int | None = None) -> str:
    """The approved template, filled only with values from the fixed category and area lists, or with the
    strict pattern ``clean_name_query`` made (nothing else typed reaches the query)."""
    box = f"({area.south},{area.west},{area.north},{area.east})"
    if category.name_regex:
        lines = "\n".join(f'  nwr["name"~"{category.name_regex}",i]["{key}"]{box};' for key in NAME_SEARCH_KEYS)
    else:
        lines = "\n".join(f'  nwr["{key}"="{value}"]["name"]{box};' for key, value in category.filters)
    return (
        f"[out:json][timeout:{QUERY_TIMEOUT_SECONDS}][maxsize:{MAX_QUERY_MAXSIZE}];\n"
        f"(\n{lines}\n);\n"
        f"out body center {result_limit(area, limit)};"
    )


def fetch_elements(
    category: Category,
    area: Area,
    *,
    opener: Callable[..., Any] | None = None,
    endpoint: str = ENDPOINT,
    environ: Mapping[str, str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Run one search and return its raw elements, in Overpass's shape. ``limit`` (2026-12-12, Leads): how many of the
    nearest listings to return, for a run that pages further than the usual cap.

    2026-11-28 (owner approved): when ``GAMBIT_PLACES_DB`` names Solwise's own business list file (the server), the
    search is answered from that file (``local_places``) and no public server is asked: the public Overpass servers now
    refuse automated use. Without it (a PC, tests), or when a test passes its own ``opener``, one request goes to the
    public Overpass API as before.

    Raises DiscoveryError with a user-safe message for every kind of failure.
    """
    if endpoint not in ENDPOINTS:   # only the known public instances, never an address from elsewhere
        raise ValueError("unknown Overpass endpoint")
    if opener is None:
        from gambit.discovery import local_places

        path = local_places.configured_path(os.environ if environ is None else environ)
        if path is not None:
            return local_places.fetch_elements(category, area, path=path, limit=limit)
        opener = urllib.request.urlopen
    body = urllib.parse.urlencode({"data": build_query(category, area, limit)}).encode("ascii")
    request = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with opener(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        code, message = _HTTP_ERRORS.get(
            error.code,
            (
                "http_error",
                f"The Overpass service returned an error (HTTP {error.code}). Nothing was saved.",
            ),
        )
        raise DiscoveryError(code, message) from None
    except TimeoutError:
        raise _timeout() from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise _timeout() from None
        raise _unreachable() from None
    except OSError:
        raise _unreachable() from None

    if len(raw) > MAX_RESPONSE_BYTES:
        raise DiscoveryError(
            "too_large",
            "The reply was larger than Solwise's safety limit, so it was discarded. "
            "Nothing was saved.",
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise _unreadable() from None
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        raise _unreadable()
    remark = payload.get("remark")
    if isinstance(remark, str) and ("runtime error" in remark.lower() or "timed out" in remark.lower()):
        raise DiscoveryError(
            "query_failed",
            "The map service could not complete this search. Please try again later.",
        )
    return [element for element in payload["elements"] if isinstance(element, dict)]


def _timeout() -> DiscoveryError:
    return DiscoveryError(
        "timeout", "The Overpass service took too long to answer. Try again in a moment."
    )


def _unreachable() -> DiscoveryError:
    return DiscoveryError(
        "unreachable",
        "Solwise could not reach the Overpass service. Check your internet connection, "
        "or switch to sample data to explore the app offline.",
    )


def _unreadable() -> DiscoveryError:
    return DiscoveryError(
        "bad_response",
        "The Overpass service sent a reply Solwise could not read. Nothing was saved.",
    )


def elements_to_records(
    elements: list[dict[str, Any]], category: Category
) -> tuple[list[dict[str, Any]], int]:
    """Turn Overpass elements into ingestion records. Returns (records, number skipped).

    An element is skipped when it has no usable id or name. Optional fields are included only
    when the element actually provides them.
    """
    records: list[dict[str, Any]] = []
    skipped = 0
    matcher = re.compile(category.name_regex, re.IGNORECASE) if category.name_regex else None
    for element in elements:
        if matcher is not None:  # whatever the provider returned, only business-like listings whose name matches count
            tags = element.get("tags") if isinstance(element, dict) else None
            name = tags.get("name") if isinstance(tags, dict) else None
            if not isinstance(name, str) or not matcher.search(name) or not any(key in tags for key in NAME_SEARCH_KEYS):
                continue
        record = _element_to_record(element, category)
        if record is None:
            skipped += 1
            continue
        if matcher is None and category.filters:  # a category result must carry one of the category's own tags
            if not any(element["tags"].get(key) == value for key, value in category.filters):
                continue  # not an unusable record, just not this category: never listed, never counted as skipped
        records.append(record)
    return records, skipped


def _element_to_record(element: dict[str, Any], category: Category) -> dict[str, Any] | None:
    kind, osm_id, tags = element.get("type"), element.get("id"), element.get("tags")
    if kind not in _OSM_TYPES or not isinstance(osm_id, int) or not isinstance(tags, dict):
        return None
    name = tags.get("name")
    if not isinstance(name, str) or not name.strip():
        return None

    external_id = f"{kind}/{osm_id}"
    record: dict[str, Any] = {
        "external_id": external_id,
        "name": name,
        "industry": industry_from_tags(tags) if category.name_regex else category.industry,
        "source_url": f"https://www.openstreetmap.org/{external_id}",
        "attribution": ATTRIBUTION,
        "license": LICENSE,
    }
    if category.name_regex:
        matched = next((f"{key}={tags[key]}" for key in NAME_SEARCH_KEYS if isinstance(tags.get(key), str) and tags[key] != "yes"), None)
    else:
        matched = next((f"{key}={value}" for key, value in category.filters if tags.get(key) == value), None)
    if matched:
        record["osm_category"] = matched

    website = next(
        (tags[key].strip() for key in _WEBSITE_TAGS if isinstance(tags.get(key), str) and tags[key].strip()),
        None,
    )
    domain = _domain_of(website) if website else None
    if domain:
        record["primary_domain"] = domain
        record["website"] = website

    address = _address(tags)
    if address:
        record["location"] = address
    coordinates = _coordinates(element)
    if coordinates:
        record["lat"], record["lon"] = coordinates
    return record


def _domain_of(website: str) -> str | None:
    """The host of a website tag, or None when it is not a plain http(s) address."""
    candidate = website if "://" in website else "http://" + website
    try:
        parts = urllib.parse.urlsplit(candidate)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        return domain_key(parts.hostname)
    except ValueError:
        return None


def _address(tags: dict[str, Any]) -> str | None:
    def text(key: str) -> str:
        value = tags.get(key)
        return value.strip() if isinstance(value, str) else ""

    street = " ".join(part for part in (text("addr:housenumber"), text("addr:street")) if part)
    region = " ".join(part for part in (text("addr:state"), text("addr:postcode")) if part)
    locality = ", ".join(part for part in (text("addr:city"), region) if part)
    return ", ".join(part for part in (street, locality) if part) or None


def _coordinates(element: dict[str, Any]) -> tuple[float, float] | None:
    source = element if "lat" in element else element.get("center")
    if not isinstance(source, dict):
        return None
    lat, lon = source.get("lat"), source.get("lon")
    numbers = (int, float)
    if isinstance(lat, numbers) and isinstance(lon, numbers) and not isinstance(lat, bool):
        return lat, lon
    return None

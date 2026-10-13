"""Does a candidate website belong to a saved business?

Before a website is attached to a business, gambit. reads the candidate's homepage once (through
the same safe fetcher as research: public addresses only, robots.txt obeyed) and looks for
evidence that it is the same business:

* name      the saved name (or its distinctive brand part) appears in the page title, headings,
            structured data or text
* locality  the saved street address, the saved city, or the city of the area the business was
            found in appears on the page, or the page's map coordinates are within 1 km of the
            saved coordinates

How strongly the website is tied to the business is reported as a level:

* verified     the name matches AND something specific to this location does too: the saved
               street address, map coordinates within 1 km, or an independent source (the
               OpenStreetMap record itself lists this same website)
* partial      the name and only the city match. Many businesses share a name and a city, so
               this is "partially corroborated", never "verified"
* unverified   the name or the place was not found

Everything is plain string matching on public page text; nothing is guessed, and no search
engine is used. The result lists the evidence, what is missing and, when it fails, the reasons.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

from gambit.discovery import overpass

from .pages import visible_text
from .safe_fetch import SiteFetcher

STOP_TOKENS = frozenset({"the", "a", "an", "and", "of", "llc", "inc", "co", "ltd"})
# Words that describe the kind of business rather than naming it. The "brand" is what comes before.
GENERIC_TOKENS = frozenset({
    "yoga", "pilates", "studio", "studios", "boutique", "fitness", "gym", "club", "wellness",
    "training", "health", "crossfit", "cafe", "coffee", "bakery", "shop", "store", "salon", "spa",
})
GEO_RADIUS_KM = 1.0
MAX_TITLE_CHARS = 90


def norm(text: str) -> str:
    """Lower case, accents removed, '&' read as 'and', punctuation turned into single spaces."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower().replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _has_phrase(haystack: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {haystack} "


class _IdentityParser(HTMLParser):
    """Collects the places a page says who it is: title, headings, meta names, JSON-LD."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: list[str] = []
        self.headings: list[str] = []
        self.meta_names: list[str] = []
        self.jsonld: list[str] = []
        self._in: str | None = None
        self._buffer: list[str] = []
        self._ld_type = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {name: (value or "") for name, value in attrs}
        if tag in ("title", "h1", "h2"):
            self._in, self._buffer = tag, []
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in, self._buffer = "ld", []
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:site_name", "og:title", "application-name") and a.get("content"):
                self.meta_names.append(a["content"])

    def handle_endtag(self, tag: str) -> None:
        if self._in == "ld" and tag == "script":
            self.jsonld.append("".join(self._buffer))
        elif self._in == tag:
            text = " ".join("".join(self._buffer).split())
            if tag == "title":
                self.title.append(text)
            elif text and len(self.headings) < 6:
                self.headings.append(text)
        else:
            return
        self._in = None

    def handle_data(self, data: str) -> None:
        if self._in:
            self._buffer.append(data)


def _walk(node: Any, names: list[str], addresses: list[dict], geos: list[dict], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(node, dict):
        if isinstance(node.get("name"), str) and len(names) < 12:
            names.append(node["name"])
        if isinstance(node.get("address"), dict):
            addresses.append(node["address"])
        if isinstance(node.get("geo"), dict):
            geos.append(node["geo"])
        for value in node.values():
            _walk(value, names, addresses, geos, depth + 1)
    elif isinstance(node, list):
        for value in node[:50]:
            _walk(value, names, addresses, geos, depth + 1)


def _structured(blocks: list[str]) -> tuple[list[str], list[dict], list[dict]]:
    names: list[str] = []
    addresses: list[dict] = []
    geos: list[dict] = []
    for block in blocks[:5]:
        try:
            _walk(json.loads(block), names, addresses, geos)
        except ValueError:
            continue
    return names, addresses, geos


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def area_city(lat: float | None, lon: float | None) -> str | None:
    """The city of the discovery area a coordinate falls in (e.g. 'San Luis Obispo'), if any."""
    if lat is None or lon is None:
        return None
    for area in overpass.AREAS.values():
        if area.south <= lat <= area.north and area.west <= lon <= area.east:
            return area.label.split(",")[0].strip()
    return None


def saved_places(location: str | None, lat: float | None, lon: float | None) -> tuple[str | None, list[str]]:
    """(street phrase such as '81 higuera', city names) taken from the saved record only."""
    street, cities = None, []
    parts = [p.strip() for p in (location or "").split(",") if p.strip()]
    for index, part in enumerate(parts):
        words = norm(part).split()
        if not words:
            continue
        if index == 0:
            # The first part is a street line ("81 Higuera Street" or just "Grand"), never a city.
            if words[0].isdigit() and len(words) > 1:
                street = f"{words[0]} {words[1]}"
            continue
        if re.fullmatch(r"[A-Za-z]{2}", part) or re.fullmatch(r"\d{5}(-\d{4})?", part) or words[0].isdigit():
            continue  # a state abbreviation, a postcode or another street line
        cities.append(" ".join(words))
    derived = area_city(lat, lon)
    if derived and norm(derived) not in cities:
        cities.append(norm(derived))
    return street, cities


@dataclass
class IdentityResult:
    checked: bool  # False when the page could not be read at all
    level: str = "unverified"  # verified | partial | unverified
    verified: bool = False  # level == "verified"
    partial: bool = False  # level == "partial"
    name_match: str = "none"  # exact | partial | none
    locality: list[str] = field(default_factory=list)  # street | city | map
    evidence: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # what would have made it stronger
    reasons: list[str] = field(default_factory=list)
    page_url: str | None = None
    page_title: str = ""


def _brand_tokens(name: str) -> list[str]:
    tokens = [t for t in norm(name).split() if t not in STOP_TOKENS]
    brand: list[str] = []
    for token in tokens:
        if token in GENERIC_TOKENS:
            break
        brand.append(token)
    return brand or tokens


def assess(
    html: str,
    *,
    page_url: str,
    name: str,
    location: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    independent_source: bool = False,
) -> IdentityResult:
    """Compare one page's text with a saved business. Pure: no network.

    ``independent_source`` is True when another source (the OpenStreetMap record) already lists
    this same website for the business."""
    parser = _IdentityParser()
    parser.feed(html)
    parser.close()
    ld_names, ld_addresses, ld_geos = _structured(parser.jsonld)
    identity_norm = norm(" | ".join([*parser.title, *parser.meta_names, *parser.headings, *ld_names]))
    body_norm = norm(visible_text(html))
    address_norm = norm(" ".join(str(v) for address in ld_addresses for v in address.values() if isinstance(v, (str, int))))
    everything = f"{identity_norm} {body_norm} {address_norm}"
    title = " ".join(parser.title[:1])[:MAX_TITLE_CHARS]
    result = IdentityResult(checked=True, page_url=page_url, page_title=title)

    # -- name
    full = norm(name)
    without_the = full[4:] if full.startswith("the ") else full
    tokens = [t for t in full.split() if t not in STOP_TOKENS]
    brand = _brand_tokens(name)
    if _has_phrase(everything, full) or _has_phrase(everything, without_the):
        result.name_match = "exact"
        result.evidence.append("The business's full saved name appears on the page.")
    elif _has_phrase(identity_norm, " ".join(brand)) and all(_has_phrase(everything, t) for t in tokens):
        result.name_match = "partial"
        result.evidence.append(
            f"The name's distinctive part (\u201c{' '.join(brand)}\u201d) is in the page title or headings "
            "and the other words of the name also appear."
        )
    else:
        result.reasons.append("The business's name was not found on the page.")

    # -- locality
    street, cities = saved_places(location, lat, lon)
    if street and _has_phrase(everything, street):
        result.locality.append("street")
        result.evidence.append(f"The saved street address (\u201c{street}\u2026\u201d) appears on the page.")
    for city in cities:
        if _has_phrase(everything, city):
            result.locality.append("city")
            result.evidence.append(f"The place name \u201c{city.title()}\u201d appears on the page.")
            break
    if lat is not None and lon is not None:
        for geo in ld_geos:
            try:
                distance = _km(lat, lon, float(geo["latitude"]), float(geo["longitude"]))
            except (KeyError, TypeError, ValueError):
                continue
            if distance <= GEO_RADIUS_KM:
                result.locality.append("map")
                result.evidence.append(f"The page's map coordinates are {distance:.1f} km from the saved ones.")
                break
    if not result.locality:
        where = "the saved address or place" if (street or cities) else "any saved address or place (none is stored)"
        result.reasons.append(f"The page does not mention {where}.")
    named = result.name_match != "none"
    specific = bool(set(result.locality) & {"street", "map"})
    if named and (specific or independent_source):
        result.level = "verified"
        if independent_source and not specific:
            result.evidence.append("OpenStreetMap, an independent source, lists this same website for the business.")
    elif named and result.locality:
        result.level = "partial"
    result.verified = result.level == "verified"
    result.partial = result.level == "partial"
    if named and not result.verified:
        if street:
            result.missing.append(f"The saved street address (\u201c{street}\u2026\u201d) was not found on the page.")
        else:
            result.missing.append("The saved record has no street address to compare with the page.")
        if lat is not None and lon is not None and "map" not in result.locality:
            result.missing.append("The page gives no map coordinates within 1 km of the saved location.")
        result.missing.append("No independent source ties this website to the business.")
    return result


def check_candidate(
    fetcher: SiteFetcher,
    url: str,
    *,
    name: str,
    location: str | None,
    lat: float | None,
    lon: float | None,
    independent_source: bool = False,
) -> IdentityResult:
    """Fetch the candidate's page once (robots.txt obeyed) and assess it.

    Raises FetchBlocked if the page cannot be read; the caller decides how to explain that."""
    page = fetcher.fetch_page(url)
    return assess(
        page.html, page_url=page.url, name=name, location=location, lat=lat, lon=lon,
        independent_source=independent_source,
    )

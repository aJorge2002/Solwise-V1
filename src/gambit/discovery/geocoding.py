"""Turn a typed city name into a validated geographic rectangle for a bounded Overpass search.

This is a narrowly scoped adapter for the Nominatim Search API. It is deliberately cautious:

* Live requests are DISABLED by default and only happen when the owning app passes a geocoder that
  is explicitly enabled (behind a development flag). With it disabled, only the cache and the fixed
  configured areas work; an unknown city is reported as unavailable, never guessed.
* Every request is single, explicit and bounded: a fixed endpoint, an identifying User-Agent, a
  timeout, a response-size cap and a small result limit. There are no automatic retries and no
  autocomplete requests (nothing is fetched while a person types).
* The public Nominatim service allows at most one request per second for an application, so a
  process-wide throttle spaces live calls out.
* A result is accepted only when it is a populated place (city/town/village/locality), its
  coordinates are finite and in range, and its bounding box is correctly ordered and not larger
  than a safe maximum. Oversized regions (whole states or countries) and unrelated points of
  interest are refused, never silently shrunk or substituted.
* Successful, validated lookups are cached as small JSON files beside the database, so a repeated
  search makes no new request.

Raw typed text never reaches an Overpass query: only the validated numeric bounds and the fixed
category filters do. The data belongs to OpenStreetMap contributors under the ODbL.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gambit.discovery import overpass

# A configurable, Nominatim-compatible endpoint. Overridable per app; defaults to the public
# service, which is only ever contacted when live geocoding is explicitly enabled.
DEFAULT_ENDPOINT = "https://nominatim.openstreetmap.org/search"
USER_AGENT = overpass.USER_AGENT  # the same application-identifying agent used for Overpass
ATTRIBUTION = overpass.ATTRIBUTION
LICENSE = overpass.LICENSE
COPYRIGHT_URL = overpass.COPYRIGHT_URL

ENABLE_ENV_VAR = "GAMBIT_ENABLE_GEOCODING"  # set to "1" in development to allow live lookups
ENDPOINT_ENV_VAR = "GAMBIT_GEOCODING_ENDPOINT"  # optional endpoint override

REQUEST_TIMEOUT_SECONDS = 15  # how long Gambit waits for a reply
MAX_RESPONSE_BYTES = 1_000_000  # larger replies are discarded
MAX_CANDIDATES = 5  # results asked for and kept at most
MIN_REQUEST_INTERVAL_SECONDS = 1.0  # Nominatim's application-wide maximum rate
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 120

# A result must be one of these to count as a place to search, not an unrelated point of interest.
# Nominatim reports these in the "addresstype"/"type" fields for populated places and localities.
_PLACE_TYPES = frozenset(
    {"city", "town", "village", "hamlet", "municipality", "locality", "suburb", "neighbourhood", "county"}
)
_PLACE_CLASSES = frozenset({"place", "boundary"})

# The largest rectangle we will search, in degrees. A city or small region fits well inside this;
# a whole state or country does not, so those are refused rather than hammering Overpass.
MAX_SPAN_DEGREES = 1.5

_CACHE_VERSION = 1
_CACHE_SCHEMA = "gambit.geocode.v1"
_ZIP_CACHE_SCHEMA = "gambit.geocode.zip.v1"
_MAX_CACHE_BYTES = 100_000

# A ZIP code resolves to a point, which must be inside the United States (including Alaska, Hawaii and
# the territories). Two results for one ZIP further apart than this are reported, not guessed between.
_US_LAT = (17.0, 72.0)
_US_LON = (-180.0, -64.0)
_ZIP_AGREEMENT_MILES = 30.0
_ZIP = re.compile(r"[0-9]{5}")


class GeocodingError(Exception):
    """A location could not be resolved. ``message`` is safe to show to a person.

    ``candidates`` is set only for the "ambiguous" code: a list of ``LocationCandidate`` the
    person must choose between.
    """

    def __init__(self, code: str, message: str, candidates: list["LocationCandidate"] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.candidates = candidates or []


@dataclass(frozen=True)
class LocationCandidate:
    """One validated place returned by geocoding, ready to search or to offer as a choice."""

    display_name: str  # full human-readable name, including admin area and country
    area: overpass.Area  # the validated rectangle, in Overpass order

    def to_cache(self) -> dict[str, Any]:
        a = self.area
        return {
            "display_name": self.display_name,
            "key": a.key,
            "label": a.label,
            "south": a.south,
            "west": a.west,
            "north": a.north,
            "east": a.east,
        }

    @classmethod
    def from_cache(cls, data: dict[str, Any]) -> "LocationCandidate":
        area = overpass.Area(
            key=str(data["key"]),
            label=str(data["label"]),
            south=float(data["south"]),
            west=float(data["west"]),
            north=float(data["north"]),
            east=float(data["east"]),
        )
        return cls(display_name=str(data["display_name"]), area=area)


@dataclass(frozen=True)
class ZipPlace:
    """A U.S. ZIP code resolved to one validated point."""

    zip_code: str
    lat: float
    lon: float
    display_name: str


def normalize_zip(text: object) -> str | None:
    """The five ASCII digits of a ZIP code, or None for anything else (ZIP+4, spaces inside, other scripts)."""
    if not isinstance(text, str):
        return None
    candidate = text.strip(" ")
    return candidate if _ZIP.fullmatch(candidate) else None


def _zip_place_from_result(result: Any, zip_code: str) -> ZipPlace | None:
    """A validated place from one Nominatim result for ``zip_code``, or None if it is not usable."""
    if not isinstance(result, dict):
        return None
    display_name = str(result.get("display_name") or "").strip()
    is_postcode = str(result.get("type") or "").lower() == "postcode" or str(result.get("addresstype") or "").lower() == "postcode"
    if not is_postcode or display_name.split(",")[0].strip() != zip_code:
        return None  # an unrelated place, or another ZIP: never substituted
    try:
        lat, lon = float(result.get("lat")), float(result.get("lon"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if not (_US_LAT[0] <= lat <= _US_LAT[1] and _US_LON[0] <= lon <= _US_LON[1]):
        return None
    return ZipPlace(zip_code=zip_code, lat=lat, lon=lon, display_name=display_name[:200])


# ---------------------------------------------------------------- pure helpers (tested directly)

def normalize_query(text: str | None) -> str:
    """A tidy, case-folded form of a typed location, used for lookups and the cache key."""
    collapsed = " ".join((text or "").split())
    return collapsed.casefold()


def _cache_key(normalized: str) -> str:
    digest = hashlib.sha256(f"{_CACHE_VERSION}:{normalized}".encode("utf-8")).hexdigest()
    return digest[:40]  # a fixed, filesystem-safe name that cannot escape the cache folder


def convert_bbox(nominatim_bbox: list[Any]) -> tuple[float, float, float, float]:
    """Convert Nominatim's [south, north, west, east] to Overpass order (south, west, north, east).

    Raises GeocodingError("invalid_bounds", ...) if the four values are not finite numbers.
    """
    if not isinstance(nominatim_bbox, (list, tuple)) or len(nominatim_bbox) != 4:
        raise GeocodingError("invalid_bounds", "The location service returned a malformed area.")
    try:
        south, north, west, east = (float(value) for value in nominatim_bbox)
    except (TypeError, ValueError):
        raise GeocodingError("invalid_bounds", "The location service returned a malformed area.") from None
    for value in (south, north, west, east):
        if not math.isfinite(value):
            raise GeocodingError("invalid_bounds", "The location service returned a malformed area.")
    return (south, west, north, east)


def validate_bounds(south: float, west: float, north: float, east: float) -> None:
    """Raise GeocodingError unless the rectangle is well-formed, in range and a safe size."""
    for value in (south, west, north, east):
        if not math.isfinite(value):
            raise GeocodingError("invalid_bounds", "The location service returned an invalid area.")
    if not (-90.0 <= south <= 90.0 and -90.0 <= north <= 90.0):
        raise GeocodingError("invalid_bounds", "The location's latitude is out of range.")
    if not (-180.0 <= west <= 180.0 and -180.0 <= east <= 180.0):
        raise GeocodingError("invalid_bounds", "The location's longitude is out of range.")
    if south >= north or west >= east:
        raise GeocodingError("invalid_bounds", "The location's area is empty or the wrong way round.")
    if (north - south) > MAX_SPAN_DEGREES or (east - west) > MAX_SPAN_DEGREES:
        raise GeocodingError(
            "region_too_large",
            "That location covers too large an area to search. Try a specific city, "
            "for example \"San Diego, CA\".",
        )


def _is_place(result: dict[str, Any]) -> bool:
    addresstype = str(result.get("addresstype") or "").lower()
    result_class = str(result.get("class") or "").lower()
    result_type = str(result.get("type") or "").lower()
    if addresstype in _PLACE_TYPES or result_type in _PLACE_TYPES:
        return True
    # An administrative boundary (a city/county outline) is also a place to search.
    return result_class == "boundary" and result_type == "administrative"


def _slug(display_name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", display_name.casefold()).strip("-")[:48]
    return base or "location"


def _candidate_from_result(result: dict[str, Any]) -> LocationCandidate | None:
    """Build a validated candidate from one Nominatim result, or None if it is not usable."""
    if not isinstance(result, dict) or not _is_place(result):
        return None
    display_name = str(result.get("display_name") or "").strip()
    if not display_name:
        return None
    try:
        south, west, north, east = convert_bbox(result.get("boundingbox"))
        validate_bounds(south, west, north, east)
    except GeocodingError:
        return None  # an individual bad/oversized result is dropped, not fatal on its own
    area = overpass.Area(
        key=f"geocoded:{_slug(display_name)}",
        label=display_name,
        south=south,
        west=west,
        north=north,
        east=east,
    )
    return LocationCandidate(display_name=display_name, area=area)


# ---------------------------------------------------------------- the adapter

class Geocoder:
    """Resolves a typed location to a validated place, with a cache and a rate limit.

    ``enabled`` gates live requests; when False, only cached and configured locations resolve.
    ``opener`` and ``clock``/``sleep`` are injectable so tests never touch the network or wall clock.
    """

    _rate_lock = threading.Lock()
    _last_request_at: float = 0.0

    def __init__(
        self,
        *,
        enabled: bool = False,
        endpoint: str = DEFAULT_ENDPOINT,
        cache_dir: str | os.PathLike[str] | None = None,
        opener: Callable[..., Any] = urllib.request.urlopen,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.enabled = enabled
        self.endpoint = endpoint
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._opener = opener
        self._clock = clock
        self._sleep = sleep

    # -- cache ------------------------------------------------------------------------------

    def _cache_path(self, normalized: str) -> Path | None:
        if self.cache_dir is None:
            return None
        return self.cache_dir / f"{_cache_key(normalized)}.json"

    def _read_cache(self, normalized: str) -> LocationCandidate | None:
        path = self._cache_path(normalized)
        if path is None or not path.exists():
            return None
        try:
            if path.stat().st_size > _MAX_CACHE_BYTES:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema") != _CACHE_SCHEMA or data.get("query") != normalized:
                return None
            return LocationCandidate.from_cache(data["result"])
        except (OSError, ValueError, KeyError, TypeError):
            return None  # a corrupt cache file is ignored, never half-used

    def _write_cache(self, normalized: str, candidate: LocationCandidate) -> None:
        path = self._cache_path(normalized)
        if path is None:
            return
        payload = {
            "schema": _CACHE_SCHEMA,
            "version": _CACHE_VERSION,
            "query": normalized,
            "result": candidate.to_cache(),
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
            )
            try:
                json.dump(payload, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                handle.close()
            os.replace(handle.name, path)  # atomic rename
        except OSError:
            pass  # a cache we cannot write is not fatal to the search

    # -- live request -----------------------------------------------------------------------

    def _throttle(self) -> None:
        with Geocoder._rate_lock:
            now = self._clock()
            wait = MIN_REQUEST_INTERVAL_SECONDS - (now - Geocoder._last_request_at)
            if wait > 0:
                self._sleep(wait)
            Geocoder._last_request_at = self._clock()

    def _request(self, query: str, *, postalcode: str | None = None) -> list[dict[str, Any]]:
        fields: dict[str, Any] = {"format": "jsonv2", "limit": MAX_CANDIDATES, "addressdetails": 0}
        if postalcode is not None:  # a ZIP lookup: a postal code in the U.S., never free text
            fields.update({"postalcode": postalcode, "countrycodes": "us"})
        else:
            fields["q"] = query
        params = urllib.parse.urlencode(fields)
        request = urllib.request.Request(
            f"{self.endpoint}?{params}",
            method="GET",
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        self._throttle()
        try:
            with self._opener(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            raise GeocodingError(
                "service_error",
                f"The location service returned an error (HTTP {error.code}). Nothing was searched.",
            ) from None
        except TimeoutError:
            raise GeocodingError(
                "timeout", "The location service took too long to answer. Try again in a moment."
            ) from None
        except (urllib.error.URLError, OSError):
            raise GeocodingError(
                "unreachable", "Solwise could not reach the location service. Check your connection."
            ) from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise GeocodingError(
                "too_large", "The location service's reply was larger than Solwise's safety limit."
            )
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise GeocodingError(
                "unreadable", "The location service's reply could not be read. Nothing was searched."
            ) from None
        if not isinstance(payload, list):
            raise GeocodingError(
                "unreadable", "The location service's reply could not be read. Nothing was searched."
            )
        return [item for item in payload if isinstance(item, dict)][:MAX_CANDIDATES]

    # -- public resolve ---------------------------------------------------------------------

    def candidates_for(self, text: str | None) -> list[LocationCandidate]:
        """Every validated candidate for a typed location (cache first, then one live request).

        Raises GeocodingError for empty/invalid input, a disabled-and-uncached location, no match,
        or a service failure.
        """
        normalized = normalize_query(text)
        if len(normalized) < MIN_QUERY_LENGTH:
            raise GeocodingError("missing_location", "Enter a city or region to search in.")
        if len(normalized) > MAX_QUERY_LENGTH:
            raise GeocodingError("invalid_location", "That location is too long. Enter a city name.")

        cached = self._read_cache(normalized)
        if cached is not None:
            return [cached]

        if not self.enabled:
            raise GeocodingError(
                "geocoding_disabled",
                "City search is not available in this build yet. "
                "San Luis Obispo, CA is available, or ask to enable city search.",
            )

        results = self._request(normalized)
        candidates: list[LocationCandidate] = []
        seen: set[str] = set()
        for result in results:
            candidate = _candidate_from_result(result)
            if candidate is None or candidate.display_name in seen:
                continue
            seen.add(candidate.display_name)
            candidates.append(candidate)
        if not candidates:
            raise GeocodingError(
                "location_not_found",
                "Solwise could not find that location. Check the spelling, or add a state, "
                "for example \"Springfield, IL\".",
            )
        return candidates

    def _read_zip_cache(self, zip_code: str) -> ZipPlace | None:
        path = self._cache_path(f"zip:{zip_code}")
        if path is None or not path.exists():
            return None
        try:
            if path.stat().st_size > _MAX_CACHE_BYTES:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema") != _ZIP_CACHE_SCHEMA or data.get("zip") != zip_code:
                return None
            saved = data["result"]
            # re-validated like a live result: a tampered or corrupt file is never trusted
            return _zip_place_from_result(
                {"type": "postcode", "display_name": saved["display_name"], "lat": saved["lat"], "lon": saved["lon"]}, zip_code)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write_zip_cache(self, place: ZipPlace) -> None:
        path = self._cache_path(f"zip:{place.zip_code}")
        if path is None:
            return
        payload = {"schema": _ZIP_CACHE_SCHEMA, "zip": place.zip_code,
                   "result": {"display_name": place.display_name, "lat": place.lat, "lon": place.lon}}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp")
            try:
                json.dump(payload, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                handle.close()
            os.replace(handle.name, path)
        except OSError:
            pass

    def resolve_zip(self, text: object) -> ZipPlace:
        """One validated point for a five-digit U.S. ZIP code (cache first, then one live request).

        Raises GeocodingError: ``invalid_zip`` (not five digits, nothing requested), ``geocoding_disabled``
        (live lookups are off and the ZIP is not cached), ``zip_not_found``, ``zip_ambiguous`` (results
        far apart) or a service failure. A ZIP is never replaced by a different one."""
        zip_code = normalize_zip(text)
        if zip_code is None:
            raise GeocodingError("invalid_zip", "Enter a five-digit U.S. ZIP code, like 93401.")
        cached = self._read_zip_cache(zip_code)
        if cached is not None:
            return cached
        if not self.enabled:
            raise GeocodingError(
                "geocoding_disabled",
                "ZIP search needs the location lookup, which is switched off in this build "
                "(set GAMBIT_ENABLE_GEOCODING=1 to turn it on). San Luis Obispo, CA can still be searched by city.",
            )
        places = [p for p in (_zip_place_from_result(r, zip_code) for r in self._request(zip_code, postalcode=zip_code)) if p]
        if not places:
            raise GeocodingError(
                "zip_not_found",
                f"Solwise could not find ZIP code {zip_code}. Check the digits, or search by city instead. Nothing was searched.",
            )
        first = places[0]
        if any(overpass.haversine_miles(first.lat, first.lon, p.lat, p.lon) > _ZIP_AGREEMENT_MILES for p in places[1:]):
            raise GeocodingError(
                "zip_ambiguous",
                f"ZIP code {zip_code} matches places far apart, so Solwise will not guess. Search by city instead.",
            )
        self._write_zip_cache(first)
        return first

    def resolve(self, text: str | None) -> LocationCandidate:
        """One validated place for a typed location, caching the result.

        Raises GeocodingError("ambiguous", ..., candidates=[...]) when several places match, so the
        caller can ask the person to choose. A single match is cached and returned.
        """
        candidates = self.candidates_for(text)
        if len(candidates) > 1:
            raise GeocodingError(
                "ambiguous",
                "Several places match that name. Choose the one you mean.",
                candidates=candidates,
            )
        candidate = candidates[0]
        self._write_cache(normalize_query(text), candidate)
        return candidate

    def resolve_choice(self, text: str | None, display_name: str) -> LocationCandidate:
        """Re-resolve a typed location and return the candidate whose display name was chosen.

        The browser sends back only the display name it was offered, never coordinates. The server
        re-derives and re-validates the bounds here, so untrusted numbers can never reach a search.
        Raises GeocodingError if the choice no longer matches a current candidate.
        """
        for candidate in self.candidates_for(text):
            if candidate.display_name == display_name:
                self._write_cache(normalize_query(text), candidate)
                return candidate
        raise GeocodingError(
            "location_not_found",
            "That choice is no longer available. Search for the location again.",
        )


def geocode_cache_dir_for(db_path: str | os.PathLike[str]) -> Path:
    """The geocoding cache folder that sits beside a database file (like research/websites)."""
    return Path(db_path).parent / "geocode"


def geocoder_enabled(environ: Any) -> bool:
    """Whether live geocoding is turned on, read from the (injectable) environment."""
    source = environ if environ is not None else os.environ
    try:
        return str(source.get(ENABLE_ENV_VAR, "")).strip() in ("1", "true", "True", "yes", "on")
    except AttributeError:
        return False


def endpoint_from(environ: Any) -> str:
    source = environ if environ is not None else os.environ
    try:
        value = source.get(ENDPOINT_ENV_VAR)
    except AttributeError:
        value = None
    return value or DEFAULT_ENDPOINT

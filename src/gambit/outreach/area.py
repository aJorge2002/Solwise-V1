"""A run's area: within 25 miles of any of its places (2026-11-26, Outreach Pro, owner).

Run places (ZIP codes and cities) are geocoded once per run. A business place (its ZIP, or "City, ST") is geocoded with
the same geocoder and its cache, and is in the area when it lies within ``RADIUS_MILES`` of a run place. A place that
cannot be found is never assumed to be near. Pure apart from the injected geocoder."""

from __future__ import annotations

import logging
from typing import Any

from gambit.discovery.overpass import haversine_miles
from gambit.outreach.buyers import RunInputs

RADIUS_MILES = 25
log = logging.getLogger(__name__)


class RunArea:
    def __init__(self, inputs: RunInputs, geocoder: Any, radius: int = RADIUS_MILES) -> None:
        self.inputs, self.geocoder, self.radius = inputs, geocoder, radius
        self._centres: list[tuple[str, float, float]] | None = None
        self._cache: dict[str, tuple[float, float] | None] = {}

    def _point(self, key: str) -> tuple[float, float] | None:
        """A ZIP's point or a city's centre, or None when the geocoder cannot place it."""
        if key in self._cache:
            return self._cache[key]
        point = None
        try:
            if key.isdigit() and len(key) == 5:
                z = self.geocoder.resolve_zip(key)
                point = (float(z.lat), float(z.lon))
            else:
                found = self.geocoder.candidates_for(key)
                if found:
                    a = found[0].area
                    point = ((a.south + a.north) / 2, (a.west + a.east) / 2)
        except Exception:   # an unknown or unreachable place is simply not placed
            log.info("Outreach area could not place a location")
        self._cache[key] = point
        return point

    def centres(self) -> list[tuple[str, float, float]]:
        if self._centres is None:
            self._centres = [(p, *pt) for p in (*self.inputs.zips, *self.inputs.cities) if (pt := self._point(p))]
        return self._centres

    def miles(self, city: str = "", state: str = "", zip_code: str = "") -> tuple[float, str] | None:
        """(miles to the nearest run place, that place), or None when the business place cannot be placed."""
        key = zip_code if zip_code else (f"{city}, {state}" if city and state else city)
        if not key:
            return None
        point = self._point(key.strip())
        if point is None:
            return None
        best = min(((haversine_miles(point[0], point[1], lat, lon), label) for label, lat, lon in self.centres()),
                   default=None)
        return (round(best[0], 1), best[1]) if best else None

    def near(self, city: str = "", state: str = "", zip_code: str = "") -> tuple[float, str] | None:
        """The distance when the place is inside the area, else None."""
        found = self.miles(city, state, zip_code)
        return found if found and found[0] <= self.radius else None

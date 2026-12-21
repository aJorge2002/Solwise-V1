"""Google business listings add on (2026-11-26, Outreach Pro, owner approved; dormant until the owner sets a key).

Off unless ``GAMBIT_GOOGLE_PLACES_KEY`` is set. Places API (New) Text Search at ``places.googleapis.com`` only, with the
standard library, one request per trade word (or the buyer kind) per run place, up to 20 results each, the field mask
for name, phone, website, address, rating, review count and the maps link. An in app daily limit (default 5 requests a
day per owner, ``GAMBIT_GOOGLE_PLACES_DAILY``, and 150 a day for the whole server, ``GAMBIT_GOOGLE_PLACES_APP_DAILY``)
sits on top of the owner's Google quota. Google's own data counts as a cited source for phone, website, address and
rating (its maps link is the source). Called only during a run the user started. The key is never logged or shown."""

from __future__ import annotations

import json
import re
import logging
import time
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from gambit.outreach.buyers import RunInputs
from gambit.outreach.sources import Candidate, trade_words

URL = "https://places.googleapis.com/v1/places:searchText"
HOST = "places.googleapis.com"
FIELDS = ("places.displayName,places.nationalPhoneNumber,places.websiteUri,places.formattedAddress,places.rating,"
          "places.userRatingCount,places.googleMapsUri")
KEY_VAR, DAILY_VAR = "GAMBIT_GOOGLE_PLACES_KEY", "GAMBIT_GOOGLE_PLACES_DAILY"
DEFAULT_DAILY = 5   # 2026-12-21 (owner, one $49.99 plan): was 30; at most ~$5 a month per owner
# 2026-12-07 audit: a ceiling for the whole server as well. The field mask (phone, website, rating) is billed at Google's
# Text Search Enterprise price ($35 per 1,000 after 1,000 free a month, checked 2026-12-07), so 150 a day is at most about
# $5 a day. ``GAMBIT_GOOGLE_PLACES_APP_DAILY`` changes it (1 to 10000).
APP_DAILY_VAR, DEFAULT_APP_DAILY = "GAMBIT_GOOGLE_PLACES_APP_DAILY", 150
MAX_RESULTS = 20
# 2026-12-08 (focus review): confirming where one business found by web search is, before any paid research. Address
# fields only (Text Search Pro: $32 per 1,000 after 5,000 free a month, a separate free allowance from the listings
# search), at most LOCATE_DAILY a day per owner, inside the server-wide daily cap.
LOCATE_FIELDS = "places.displayName,places.formattedAddress,places.googleMapsUri"
LOCATE_DAILY = 60
TIMEOUT = 20
log = logging.getLogger(__name__)


class PlacesError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _default_opener(request: urllib.request.Request, timeout: int) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)   # noqa: S310 (fixed https host)


class PlacesClient:
    def __init__(self, key: str, store: Any, *, daily: int = DEFAULT_DAILY, app_daily: int = DEFAULT_APP_DAILY,
                 opener: Callable[..., Any] | None = None, today: Callable[[], str] | None = None) -> None:
        self._key, self.store, self.daily, self.app_daily = key, store, daily, app_daily
        self._open = opener or _default_opener
        self._today = today or (lambda: time.strftime("%Y-%m-%d", time.gmtime()))

    @classmethod
    def from_env(cls, environ: Mapping[str, str], store: Any) -> PlacesClient | None:
        key = str(environ.get(KEY_VAR) or "").strip()
        if not key:
            return None
        raw = str(environ.get(DAILY_VAR) or "").strip()
        app_raw = str(environ.get(APP_DAILY_VAR) or "").strip()
        return cls(key, store, daily=max(1, min(1000, int(raw))) if raw.isdigit() else DEFAULT_DAILY,
                   app_daily=max(1, min(10000, int(app_raw))) if app_raw.isdigit() else DEFAULT_APP_DAILY)

    def _search(self, query: str, fields: str = FIELDS, size: int = MAX_RESULTS) -> list[dict[str, Any]]:
        body = json.dumps({"textQuery": query, "pageSize": size}).encode()
        request = urllib.request.Request(URL, data=body, method="POST", headers={
            "Content-Type": "application/json", "X-Goog-Api-Key": self._key, "X-Goog-FieldMask": fields})
        try:
            with self._open(request, timeout=TIMEOUT) as response:
                data = json.loads(response.read(2_000_000).decode("utf-8"))
        except Exception:   # the provider's text and the key are never logged
            raise PlacesError("failed") from None
        places = data.get("places") if isinstance(data, dict) else None
        return [p for p in places or [] if isinstance(p, dict)]

    def find(self, inputs: RunInputs, owner: str) -> list[Candidate]:
        """Listings for a run: one search per trade word (or the buyer kind) per place, within the daily limit."""
        self.last_limited, self.last_failed = False, 0   # 2026-12-08: why fewer listings came back, for the run feed
        words = trade_words(inputs) or (", ".join(inputs.extra_words) if inputs.buyer_kind == "other" else inputs.kind.label,)
        groups: list[list[Candidate]] = []
        for place in (*inputs.zips, *inputs.cities):
            for word in words:
                day = self._today()
                used, total = self.store.places_used(owner, day), self.store.places_used_total(day)
                if used >= self.daily or total >= self.app_daily:
                    self.last_limited = True
                    return _mixed(groups)
                self.store.count_places(owner, day)
                try:
                    results = self._search(f"{word} near {place}")
                except PlacesError:   # review M11: one failed request keeps what the others found
                    log.info("Google listings request failed")
                    self.last_failed += 1
                    continue
                found: list[Candidate] = []
                groups.append(found)
                for p in results:
                    name = str((p.get("displayName") or {}).get("text") or "").strip()[:120]
                    link = str(p.get("googleMapsUri") or "")
                    if not name or not link.startswith("https://"):
                        continue
                    site = str(p.get("websiteUri") or "")
                    rating = p.get("rating")
                    found.append(Candidate(name, site if site.startswith(("http://", "https://")) else "", "google",
                                           phone=str(p.get("nationalPhoneNumber") or "")[:40],
                                           address=str(p.get("formattedAddress") or "")[:200], listing_url=link,
                                           rating=f"{float(rating):.1f}" if isinstance(rating, (int, float)) else "",
                                           reviews=int(p.get("userRatingCount") or 0)))
        return _mixed(groups)


def _key(name: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(name or "").lower()))


def locate(client: PlacesClient, name: str, place: str, owner: str) -> tuple[str, dict[str, str] | None]:
    """Where one business is, from Google listings: ("found", {address, listing_url}), ("none", None) when Google has no
    business of that name there, or ("limited" | "failed", None) when it could not be asked. The name must match."""
    day = client._today()
    who = f"{owner}#locate"
    if client.store.places_used(who, day) >= LOCATE_DAILY or client.store.places_used_total(day) >= client.app_daily:
        return "limited", None
    client.store.count_places(who, day)
    try:
        results = client._search(f"{name} near {place}", fields=LOCATE_FIELDS, size=3)
    except PlacesError:
        return "failed", None
    want = _key(name)
    for p in results:
        got = _key((p.get("displayName") or {}).get("text") or "")
        link, address = str(p.get("googleMapsUri") or ""), str(p.get("formattedAddress") or "")[:200]
        if got and want and (got == want or got.startswith(want) or want.startswith(got))                 and link.startswith("https://") and address:
            return "found", {"address": address, "listing_url": link}
    return "none", None


def _mixed(groups: list[list[Candidate]]) -> list[Candidate]:
    """2026-11-28: one from each search in turn (HVAC, plumbing, roofing, electrical, ...), not all of the first trade
    before the next: a run's budget can end after ten businesses, and those ten should not all be one trade."""
    out: list[Candidate] = []
    for i in range(max((len(g) for g in groups), default=0)):
        out += [g[i] for g in groups if i < len(g)]
    return out

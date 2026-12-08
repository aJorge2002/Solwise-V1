"""Run inputs and the fixed list of buyer kinds (2026-11-21).

Each kind maps to OpenStreetMap tags (discovery) and keyword tables (qualification). No model is used to decide who is a
buyer: the user picks a kind and may add their own words."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

MAX_COUNT = 25
MAX_PLACES = 10
MAX_FIELD = 200


@dataclass(frozen=True)
class BuyerKind:
    key: str
    label: str
    osm_filters: tuple[tuple[str, str], ...]
    role_words: tuple[str, ...]   # email local parts that can act on the work
    page_words: tuple[str, ...]   # words that show the organization is this kind


def _kind(key: str, label: str, osm: tuple[tuple[str, str], ...], roles: str, words: str) -> BuyerKind:
    return BuyerKind(key, label, osm, tuple(roles.split()), tuple(words.split()))


_COMMON_ROLES = "owner manager office operations admin"
BUYER_KINDS: dict[str, BuyerKind] = {k.key: k for k in (
    _kind("property_managers", "Property managers", (("office", "property_management"), ("office", "estate_agent")),
          f"{_COMMON_ROLES} vendors vendor facilities maintenance procurement purchasing management propertymanagement",
          "property properties tenants leasing building buildings plaza portfolio commons"),
    _kind("restaurants", "Restaurants and cafes", (("amenity", "restaurant"), ("amenity", "cafe")),
          f"{_COMMON_ROLES} gm chef catering", "restaurant cafe menu dining kitchen"),
    _kind("medical_offices", "Medical and dental offices", (("amenity", "dentist"), ("amenity", "doctors"), ("amenity", "clinic")),
          f"{_COMMON_ROLES} practice frontoffice", "dental dentist clinic medical patients practice"),
    _kind("retail", "Retail stores", (("shop", "clothes"), ("shop", "gift"), ("shop", "hardware"), ("shop", "furniture")),
          f"{_COMMON_ROLES} store purchasing buyer", "store shop retail boutique"),
    _kind("professional_offices", "Professional offices", (("office", "lawyer"), ("office", "accountant"), ("office", "insurance"),
                                                           ("office", "financial")),
          f"{_COMMON_ROLES} firm", "law accounting insurance firm clients advisors"),
    _kind("trades", "Contractors and trades", (("craft", "plumber"), ("craft", "electrician"), ("craft", "hvac"),
                                               ("office", "construction_company"), ("craft", "roofer"), ("craft", "carpenter"),
                                               ("craft", "painter"), ("craft", "gardener"), ("craft", "builder"),
                                               ("craft", "tiler"), ("craft", "plasterer"), ("craft", "glaziery"),
                                               ("craft", "floorer"), ("craft", "handyman"), ("office", "contractor"),
                                               ("shop", "trade")),
          f"{_COMMON_ROLES} estimating projects dispatch", "contractor construction plumbing electrical projects"),
    _kind("gyms", "Gyms and studios", (("leisure", "fitness_centre"), ("leisure", "sports_centre")),
          f"{_COMMON_ROLES} studio membership", "gym fitness studio classes members"),
    _kind("schools", "Schools and childcare", (("amenity", "school"), ("amenity", "kindergarten"), ("amenity", "childcare")),
          f"{_COMMON_ROLES} principal director", "school students childcare preschool families"),
    _kind("other", "Other (describe them)", (), _COMMON_ROLES, ""),
)}

_ZIP_RE = re.compile(r"^\d{5}$")
# 2026-12-08 (owner: "any sort of business find their ideal clients, such as anyone making a startup"): a run need not
# be local. "Anywhere" (or online, nationwide, remote) searches the whole web: no map, no Google listings, no area check.
ANYWHERE = "Anywhere"
ANYWHERE_WORDS = {"anywhere", "online", "nationwide", "remote", "everywhere", "usa", "us", "united states", "worldwide"}


def _list(text: object, limit: int = MAX_PLACES) -> tuple[str, ...]:
    items = [re.sub(r"\s+", " ", part).strip() for part in str(text or "")[:MAX_FIELD * 2].split(",")]
    return tuple(dict.fromkeys(i for i in items if i))[:limit]


def _text(form: Mapping[str, object], name: str) -> str:
    return re.sub(r"\s+", " ", str(form.get(name) or "")).strip()[:MAX_FIELD]


@dataclass(frozen=True)
class RunInputs:
    service: str
    cities: tuple[str, ...]
    zips: tuple[str, ...]
    buyer_kind: str
    extra_words: tuple[str, ...]
    next_step: str
    count: int

    @property
    def anywhere(self) -> bool:
        return self.cities[:1] == (ANYWHERE,) and not self.zips

    @property
    def kind(self) -> BuyerKind:
        return BUYER_KINDS[self.buyer_kind]

    def as_dict(self) -> dict[str, object]:
        return {"service": self.service, "cities": list(self.cities), "zips": list(self.zips), "buyer_kind": self.buyer_kind,
                "extra_words": list(self.extra_words), "next_step": self.next_step, "count": self.count}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> RunInputs:
        return cls(str(data["service"]), tuple(data["cities"]), tuple(data["zips"]), str(data["buyer_kind"]),  # type: ignore[arg-type]
                   tuple(data["extra_words"]), str(data["next_step"]), int(data["count"]))  # type: ignore[arg-type]

    @classmethod
    def parse(cls, form: Mapping[str, object]) -> RunInputs:
        """Check the run form. Raises ValueError with a message for the user."""
        service = _text(form, "service")
        if not service:
            raise ValueError("Say which service you offer.")
        cities = list(_list(form.get("cities")))
        zips = list(_list(form.get("zips")))
        anywhere = False
        for place in _list(form.get("where")):   # round 2: one "Where" field; five digits is a ZIP code, anything else a city
            if place.lower().strip(". ") in ANYWHERE_WORDS:
                anywhere = True
                continue
            (zips if _ZIP_RE.match(place) else cities).append(place)
        if anywhere:
            cities, zips = [ANYWHERE], []
        cities, zips = tuple(dict.fromkeys(cities))[:MAX_PLACES], tuple(dict.fromkeys(zips))[:MAX_PLACES]
        if any(not _ZIP_RE.match(z) for z in zips):
            raise ValueError("ZIP codes must be five digits, separated by commas.")
        if not cities and not zips:
            raise ValueError("Add at least one city or ZIP code, or type Anywhere.")
        kind = _text(form, "buyer_kind")
        if kind not in BUYER_KINDS:
            raise ValueError("Pick the kind of buyer.")
        extra = _list(form.get("extra_words"))
        if kind == "other" and not extra:
            raise ValueError("For Other, add words that describe the buyers you want.")
        next_step = _text(form, "next_step")
        if not next_step:
            raise ValueError("Say what next step you want, such as a short call.")
        raw = str(form.get("count") or "").strip()
        if not raw.isdigit() or not 1 <= int(raw) <= MAX_COUNT:
            raise ValueError(f"Choose between 1 and {MAX_COUNT} emails.")
        return cls(service, cities, zips, kind, extra, next_step, int(raw))

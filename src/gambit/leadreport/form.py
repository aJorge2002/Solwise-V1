"""The three questions of the free client report, and their checks. Pure: no I/O.

What you sell is a fixed choice (each with the service words the lead gaps match against) or your own words; where is one
city or one ZIP code; who you want is one of the Leads buyer kinds."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from gambit.outreach.buyers import BUYER_KINDS, RunInputs

PLACE_CHARS = 80
OWN_WORDS_CHARS = 80
_ZIP = re.compile(r"^\d{5}$")
_PLACE = re.compile(r"^[A-Za-z0-9 .,'\-]+$")


@dataclass(frozen=True)
class Offer:
    key: str
    label: str
    service: str   # the words the lead gaps are matched against (outreach.needs CATALOG)


OFFERS = (
    Offer("websites", "Websites and SEO", "websites, SEO and Google visibility"),
    Offer("answering", "AI receptionist and answering", "an AI receptionist that answers calls, texts and chat"),
    Offer("marketing", "Marketing and lead generation", "marketing and lead generation"),
    Offer("booking", "Booking and follow up", "online booking, text follow up and reminders"),
    Offer("everything", "A bit of everything", "websites, online booking, chat and an AI receptionist"),
)
OFFER_BY_KEY = {o.key: o for o in OFFERS}
# Who: the Leads buyer kinds that can be found on the map (Other needs free words, so it is left out here).
KINDS = tuple(k for k in BUYER_KINDS.values() if k.osm_filters)
DEFAULT_KIND = "trades"


@dataclass(frozen=True)
class ReportInputs:
    offer: str
    place: str
    kind: str

    @property
    def service(self) -> str:
        return OFFER_BY_KEY[self.offer].service

    @property
    def offer_label(self) -> str:
        return OFFER_BY_KEY[self.offer].label

    @property
    def kind_label(self) -> str:
        return BUYER_KINDS[self.kind].label

    @property
    def is_zip(self) -> bool:
        return bool(_ZIP.match(self.place))

    @property
    def place_label(self) -> str:
        return f"ZIP {self.place}" if self.is_zip else self.place

    def cache_key(self) -> str:
        return f"{self.kind}|{' '.join(self.place.lower().split())}"

    def run_inputs(self) -> RunInputs:
        """The same search Leads would run, one place, no paid steps."""
        return RunInputs(service=self.service, cities=() if self.is_zip else (self.place,), zips=(self.place,) if self.is_zip else (),
                         buyer_kind=self.kind, extra_words=(), next_step="a short call", count=10)

    def as_dict(self) -> dict[str, str]:
        return {"offer": self.offer, "place": self.place, "kind": self.kind}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ReportInputs:
        return cls(str(data["offer"]), str(data["place"]), str(data["kind"]))


def parse(form: Mapping[str, object]) -> tuple[ReportInputs | None, dict[str, str]]:
    """(inputs, errors). Errors are keyed by field and written for the visitor."""
    errors: dict[str, str] = {}
    offer = str(form.get("offer") or "")
    if offer not in OFFER_BY_KEY:
        errors["offer"] = "Pick what you sell."
    place = " ".join(str(form.get("place") or "").split())[:PLACE_CHARS].strip(" ,")
    if not place:
        errors["place"] = "Type a city or a ZIP code."
    elif not _PLACE.match(place) or (place.isdigit() and not _ZIP.match(place)):
        errors["place"] = "Use a city name like Fresno, CA, or a five digit ZIP code."
    kind = str(form.get("kind") or "")
    if kind not in {k.key for k in KINDS}:
        errors["kind"] = "Pick the kind of business you want as clients."
    if errors:
        return None, errors
    return ReportInputs(offer, place, kind), {}

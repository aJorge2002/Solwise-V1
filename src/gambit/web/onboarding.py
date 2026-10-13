"""Helpers for the guided onboarding flows.

Everything here works on rows already read from SQLite and on what a person typed. Nothing is
fetched, nothing is sent to an AI, and nothing is stored: the flow keeps its state in the page
address, so a refresh or a shared link never starts research or keeps personal answers.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from gambit.discovery import overpass
from gambit.discovery.service import BusinessRow
from gambit.research.discovery import area_label
from gambit.research.identity import norm

MAX_TEXT = 80
UNSURE = "unsure"
_STOP = frozenset({"the", "a", "an", "and", "of", "at", "in", "llc", "inc", "co", "ltd"})
_PLACE_STOP = frozenset({"california", "usa", "us", "united", "states"})

# The six consulting categories, in the order people are asked about them, with a plain description
# and the kind of information that would be needed to say anything specific. Nothing here claims
# anything about a particular business.
GOALS: tuple[tuple[str, str, str], ...] = (
    ("customer_retention", "Keeping customers coming back", "repeat-visit, renewal or cancellation records"),
    ("revenue_growth", "Growing sales from what you already offer", "sales by service or product over time"),
    ("marketing_customer_acquisition", "Reaching and winning new customers", "where new customers come from: inquiries, bookings, website and social visits"),
    ("operational_efficiency", "Running day-to-day work with less friction", "how booking, scheduling, staffing and check-in actually work"),
    ("demand_forecasting", "Planning for busy and quiet periods", "attendance or order history by day and time"),
    ("pricing_optimization", "Setting prices with confidence", "price history, competitor prices and margins"),
)
GOAL_KEYS = tuple(key for key, _d, _n in GOALS)
DATA_NEEDED = {key: needed for key, _d, needed in GOALS}


def clean_text(value: str | None, limit: int = MAX_TEXT) -> str:
    """What a person typed, tidied: single spaces, no control characters, a sensible length."""
    return " ".join("".join(ch for ch in (value or "") if ch.isprintable()).split())[:limit]


def selected_goals(values: Iterable[str]) -> list[str]:
    """The valid, distinct goals from a submitted form, in the order the form lists them."""
    chosen = set(values)
    if UNSURE in chosen and len(chosen) > 1:
        chosen.discard(UNSURE)  # "not sure" together with real choices means the real choices
    return [key for key in (*GOAL_KEYS, UNSURE) if key in chosen]


def _tokens(text: str) -> list[str]:
    return [t for t in norm(text).split() if t not in _STOP]


@dataclass
class Match:
    row: BusinessRow
    name_score: float  # share of the typed words found in the saved name
    place_match: bool  # the typed place appears in the saved address or in the area it was found in


def match_businesses(rows: Iterable[BusinessRow], name: str, location: str, limit: int = 5) -> list[Match]:
    """Saved businesses whose names share at least half of the words that were typed, best first.

    A name match is required; a matching place only ranks a business higher, because many saved
    records have no address."""
    typed = set(_tokens(name))
    if not typed:
        return []
    typed_place = {t for t in norm(location).split() if len(t) > 2 and t not in _PLACE_STOP}
    found: list[Match] = []
    for row in rows:
        saved = set(_tokens(row.name))
        score = len(typed & saved) / len(typed)
        if score < 0.5:
            continue
        place_text = f"{row.location or ''} {area_label(row.lat, row.lon) or ''}"
        saved_place = {t for t in norm(place_text).split() if len(t) > 2}
        found.append(Match(row, score, bool(typed_place & saved_place)))
    found.sort(key=lambda m: (-m.name_score, not m.place_match, len(m.row.name), m.row.name))
    return found[:limit]


def area_for_location(location: str) -> Any | None:
    """The fixed discovery area whose city is named in what was typed, or None."""
    typed = f" {norm(location)} "
    for area in overpass.AREAS.values():
        if f" {norm(area.label.split(',')[0])} " in typed:
            return area
    return None


def website_status(row: BusinessRow) -> str:
    """One honest sentence about the website a business has and how firmly it is tied to it."""
    if not row.website_url:
        return "No website is saved yet. OpenStreetMap not listing one does not mean the business has none."
    verification = {
        "verified_by_gambit": "its name and a specific location detail match",
        "partially_corroborated": "its name and city match, but no street address or map location has confirmed it",
        "analyst_attested": "an analyst confirmed it without automatic verification",
    }.get(row.website_verification or "")
    if row.website_source == "analyst_confirmed":
        return f"Confirmed by an analyst: {verification or 'not independently verified'}."
    if row.website_source == "groq_discovery":
        return f"Found by an AI web search, not yet confirmed by a person: {verification or 'not independently verified'}."
    return "Listed in OpenStreetMap; Solwise has not independently checked it."
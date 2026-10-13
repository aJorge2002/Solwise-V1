"""Practical next steps when a search finds nothing.

Every suggestion is something the person can choose to do. Nothing here changes the search, widens a
radius or contacts a provider by itself: an action is a set of form values for a button, and pressing
the button is a new, explicit search. Service alternatives come only from the verified category and
synonym mapping (``business_types.similar_categories``); nothing is invented.
"""

from __future__ import annotations

from dataclasses import dataclass

from gambit.discovery import business_types, overpass


@dataclass(frozen=True)
class Suggestion:
    kind: str  # service | spelling | radius | location | coverage
    text: str
    button: str = ""  # the button label, when there is an action
    action: dict[str, str] | None = None  # business_type, location, zip, radius for a new explicit search


def _action(business_type: str, location: str, zip_code: str, radius: int | str | None) -> dict[str, str]:
    return {"business_type": business_type, "location": location, "zip": zip_code, "radius": "" if radius is None else str(radius)}


def for_empty_search(
    *, typed: str, name_search: bool, zip_code: str, radius: int | None, larger_radius: int | None, typed_location: str,
) -> list[Suggestion]:
    """The suggestions for a search that returned no listings (never for an error: a failed provider or an
    invalid location is not an empty search)."""
    items: list[Suggestion] = []
    if name_search:
        for key in business_types.similar_categories(typed):
            label = overpass.CATEGORIES[key].label
            items.append(Suggestion(
                "service", f"Did you mean the service “{label}”? Solwise has not searched it; you choose.",
                f"Search {label}", _action(label, typed_location, zip_code, radius)))
        items.append(Suggestion("spelling", "Check the spelling, or try fewer words."))
    if zip_code and larger_radius:
        items.append(Suggestion(
            "radius", f"Try a larger radius ({larger_radius} miles). Solwise does not widen it for you.",
            f"Search within {larger_radius} miles", _action(typed, typed_location, zip_code, larger_radius)))
    if zip_code:
        items.append(Suggestion("location", "Try another ZIP code or a city."))
    else:
        items.append(Suggestion("location", "Try a ZIP code with a radius to search around a place, or another city."))
    items.append(Suggestion(
        "coverage",
        "OpenStreetMap does not list every business, and businesses mapped without a name are not listed. "
        "Solwise does not search any other directory."))
    return items

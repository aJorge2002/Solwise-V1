"""Deterministic ordering and de-duplication of search results.

These steps work on *normalized candidate records* (the dicts the provider layer produces: ``name``,
``external_id``, optional ``lat``/``lon``, ``source_url`` and so on), not on anything specific to
OpenStreetMap, so another provider's records can pass through unchanged later. No score, rating,
review count or machine-learned relevance is used or invented: the rules are plain and the same input
always gives the same order.

Ordering
* A business-NAME search ranks by how closely the name matches the typed words (five plain tiers, see
  ``MATCH_LABELS``), then by distance when a ZIP circle gives one (unknown distances last), then by
  name, then by source id.
* A service or category search treats every returned listing as an equal match, because the provider
  layer has already verified each one carries the category's tags; it orders by distance when known, then
  name, then source id.

De-duplication
* Only the SAME provider listing (same non-empty ``external_id``) repeated is collapsed, keeping the most
  complete copy. Listings are never merged because their names, addresses or positions look alike: two
  businesses that share a name, and separate branches of one business, stay separate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from gambit.discovery.overpass import fold_words

MATCH_LABELS = {
    0: "Exact name match",
    1: "Name starts with your words",
    2: "Name contains your words",
    3: "Your words appear in the name",
    4: "Partial name match",
}


@dataclass(frozen=True)
class Candidate:
    """A normalized record with its distance in miles from the search centre, when there is one."""

    record: dict[str, Any]
    distance_miles: float | None = None


def name_tier(typed_words: list[str], name: str) -> int:
    """0 exact, 1 starts with the typed words, 2 contains them in order, 3 has all of them in any order,
    4 only matches inside other words. Case, accents and punctuation do not matter."""
    words = fold_words(name)
    if not typed_words:
        return 0
    if words == typed_words:
        return 0
    size = len(typed_words)
    if words[:size] == typed_words:
        return 1
    if any(words[i:i + size] == typed_words for i in range(len(words) - size + 1)):
        return 2
    if set(typed_words) <= set(words):
        return 3
    return 4


def match_label(typed: str, name: str) -> str:
    return MATCH_LABELS[name_tier(fold_words(typed), name)]


def _sort_key(candidate: Candidate, typed_words: list[str]) -> tuple:
    record = candidate.record
    distance = candidate.distance_miles
    return (
        name_tier(typed_words, str(record.get("name") or "")) if typed_words else 0,
        math.inf if distance is None else distance,
        " ".join(fold_words(str(record.get("name") or ""))),
        str(record.get("external_id") or ""),
    )


def rank(candidates: list[Candidate], *, typed: str = "") -> list[Candidate]:
    """The candidates in the order described in the module docstring. Nothing is added or dropped."""
    typed_words = fold_words(typed)
    return sorted(candidates, key=lambda candidate: _sort_key(candidate, typed_words))


def _completeness(record: dict[str, Any]) -> int:
    return sum(1 for value in record.values() if value not in (None, "", [], {}))


def dedupe(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """(records with repeats of the same provider listing removed, how many repeats were removed).

    Only an identical non-empty ``external_id`` counts as the same listing. The most complete copy is kept,
    in the position of the first one; nothing is merged or invented."""
    best: dict[str, dict[str, Any]] = {}
    for record in records:
        key = record.get("external_id")
        if isinstance(key, str) and key and (key not in best or _completeness(record) > _completeness(best[key])):
            best[key] = record
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in records:
        key = record.get("external_id")
        if isinstance(key, str) and key:
            if key in seen:
                continue
            seen.add(key)
            unique.append(best[key])
        else:
            unique.append(record)
    return unique, len(records) - len(unique)

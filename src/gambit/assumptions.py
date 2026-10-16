"""Zero-input import (2026-10-15): a setting Solwise chose because the file did not say, shown on the report where the
owner can change it. Plain data; saved as JSON with the report's source (sources_store)."""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass

UNITS_CHOICES = (("1", "Whole units"), ("1000", "Thousands"), ("1000000", "Millions"))


@dataclass(frozen=True, slots=True)
class Assumption:
    id: str                                   # "units" | "currency" | "date_order" | "kind" | "columns" | "overlap" | "amount"
    label: str                                # "Amounts are in"
    value: str                                # one of the choice values
    evidence: str                             # why, in plain words: "amounts are written with cents"
    choices: tuple[tuple[str, str], ...]      # (value, label)
    confirm: bool = False                     # True: a material doubt, shown as the one question card


def units_assumption(value: int, evidence: str) -> Assumption:
    return Assumption("units", "Amounts are in", str(value), evidence, UNITS_CHOICES)


def to_json(items: Sequence[Assumption]) -> str:
    return json.dumps([asdict(a) for a in items], separators=(",", ":"))


def from_json(text: str | None) -> tuple[Assumption, ...]:
    try:
        raw = json.loads(text or "[]")
        return tuple(Assumption(**{**a, "choices": tuple(tuple(c) for c in a["choices"])}) for a in raw)
    except (ValueError, TypeError, KeyError):
        return ()

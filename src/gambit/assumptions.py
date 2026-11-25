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


# 2026-10-18: how a profit and loss was read where the file did not say it in words (dates as month headings, a subtotal
# found by its own arithmetic). Shown in "How we read your file"; not a choice, so it has no choices and is never changed
# from the report (the check page re-reads the file).
READING_NOTES = {
    "MONTHS_FROM_DATES": ("note:periods", "Periods"),
    "SUBTOTAL_FROM_ARITHMETIC": ("note:subtotals", "Subtotals"),
    # 2026-10-19 (live-test samples 02 and 07): settled from the title or the statement's own totals, never asked
    "FISCAL_YEAR_END_FROM_TITLE": ("note:fiscal_year", "Fiscal years"),
    "DASH_PROVED_ZERO": ("note:dashes", "Dashes"),
    "SIGNS_REVERSED": ("note:signs", "Costs"),
}


def reading_notes(issues) -> tuple[Assumption, ...]:
    """Notes for the importer issues in READING_NOTES (at most one per kind, the first message, plus a count)."""
    notes = []
    for code, (note_id, label) in READING_NOTES.items():
        found = [i.message for i in issues if i.code == code]
        if found:
            more = f" ({len(found) - 1} more like this.)" if len(found) > 1 else ""
            notes.append(Assumption(note_id, label, "read", found[0] + more, ()))
    return tuple(notes)


def to_json(items: Sequence[Assumption]) -> str:
    return json.dumps([asdict(a) for a in items], separators=(",", ":"))


def from_json(text: str | None) -> tuple[Assumption, ...]:
    try:
        raw = json.loads(text or "[]")
        return tuple(Assumption(**{**a, "choices": tuple(tuple(c) for c in a["choices"])}) for a in raw)
    except (ValueError, TypeError, KeyError):
        return ()

"""The code, not the model, decides what was read. A row survives only if its label and its amount text appear word for word
on the page and line it cites. Nothing is computed, converted or filled in: a missing amount stays missing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from gambit.pdf_import.extract import PdfText

MAX_ROWS = 400
_AMOUNT = re.compile(r"[-+(]?[$£€]?\s?\d[\d,. ]*\)?%?|[-–—]")


@dataclass(frozen=True, slots=True)
class Row:
    label: str
    column: str  # the period or as-at date heading, as printed
    amount: str  # as printed ("" for a section heading)
    page: int
    line: int


@dataclass(frozen=True, slots=True)
class Dropped:
    reason: str  # "not_found" | "bad_place" | "bad_amount"
    page: int | None
    line: int | None


def _printed_as_a_whole(amount: str, printed: str) -> bool:
    """The amount appears on the line as its own figure: "1" is not found inside "100,000" or "1.5"."""
    return re.search(r"(?<![\d.,])" + re.escape(amount) + r"(?![\d]|[.,]\d)", printed) is not None


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def verify_rows(raw_rows: Any, text: PdfText) -> tuple[list[Row], list[Dropped]]:
    kept: list[Row] = []
    dropped: list[Dropped] = []
    flat = _norm(text.flat())
    if not isinstance(raw_rows, list):
        return kept, dropped
    for item in raw_rows[:MAX_ROWS]:
        if not isinstance(item, dict):
            dropped.append(Dropped("bad_place", None, None))
            continue
        page, line = _int(item.get("page")), _int(item.get("line"))
        label, column, amount = (str(item.get(k) or "").strip() for k in ("label", "period_or_date", "amount_text"))
        printed = text.line(page, line) if page and line else None
        if printed is None or not label:
            dropped.append(Dropped("bad_place", page, line))
            continue
        if re.search(r"(?<!\w)" + re.escape(_norm(label)) + r"(?!\w)", _norm(printed)) is None:
            dropped.append(Dropped("not_found", page, line))
            continue
        if amount:
            if not _AMOUNT.fullmatch(amount) or not _printed_as_a_whole(amount, printed):
                dropped.append(Dropped("bad_amount", page, line))
                continue
            if not column or _norm(column) not in flat:  # the heading the figure sits under must be in the document too
                dropped.append(Dropped("not_found", page, line))
                continue
        kept.append(Row(label, column, amount, page, line))
    return kept, dropped

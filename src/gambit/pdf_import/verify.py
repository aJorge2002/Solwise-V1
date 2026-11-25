"""The code, not the model, decides what was read. A row survives only if its label and its amount text appear word for word
on the page and line it cites, and, on a line with more than one figure, in the position of its column heading. Nothing is
computed, converted or filled in: a missing amount stays missing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from gambit.pdf_import.extract import PdfText

MAX_ROWS = 400
_AMOUNT = re.compile(r"[-+(]?[$£€]?\s?\d[\d,. ]*\)?%?|[-–—]")
_FIGURE = re.compile(r"[-+(]?[$£€]?\d[\d,.]*\)?%?|[-–—]")  # one printed figure, no spaces inside


@dataclass(frozen=True, slots=True)
class Row:
    label: str
    column: str  # the period or as-at date heading, as printed
    amount: str  # as printed ("" for a section heading)
    page: int
    line: int


@dataclass(frozen=True, slots=True)
class Dropped:
    reason: str  # "not_found" | "bad_place" | "bad_amount" | "bad_column"
    page: int | None
    line: int | None


def _printed_as_a_whole(amount: str, printed: str) -> bool:
    """The amount appears on the line as its own figure: "1" is not found inside "100,000" or "1.5"."""
    return re.search(r"(?<![\d.,])" + re.escape(amount) + r"(?![\d]|[.,]\d)", printed) is not None


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"


def _shape(column: str) -> str:
    r"""A pattern for headings like this one ("fy2023" -> fy\d{4}; "30 sep 2026" -> \d{2} <month> \d{4}), so the other
    columns on the heading line are found even when the reply names only one of them."""
    parts = []
    for word in column.split():
        if re.fullmatch(_MONTH, word):
            parts.append(_MONTH)
        else:
            parts.append(re.sub(r"\d", lambda _: r"\d", re.escape(word)))
    return r"(?<!\w)" + r"\s".join(parts) + r"(?!\w)"


def _heading_order(columns: set[str], text: PdfText) -> list[str] | None:
    """The column headings in printed order, from the first line that holds every heading the reply used (plus any
    heading of the same shape on that line); None if no line holds them all."""
    wanted = {_norm(c) for c in columns if c}
    if not wanted:
        return None
    for lines in text.pages:
        for printed in lines:
            line = _norm(printed)
            if not all(re.search(r"(?<!\w)" + re.escape(c) + r"(?!\w)", line) for c in wanted):
                continue
            spots: dict[str, int] = {}
            for shape in {_shape(c) for c in wanted}:
                for found in re.finditer(shape, line):
                    spots.setdefault(found.group(0), found.start())
            return sorted(spots, key=spots.get)
    return None


def _in_its_column(label: str, column: str, amount: str, printed: str, order: list[str] | None) -> bool:
    """On a line with two or more figures, the amount must be the figure under its own column (accuracy benchmark
    PDF-period: a model swapping the years on one line passed the plain "is it on the line" check)."""
    found = re.search(r"(?<!\w)" + re.escape(_norm(label)) + r"(?!\w)", _norm(printed))
    after = _norm(printed)[found.end():] if found else ""
    figures = [t for t in after.split() if _FIGURE.fullmatch(t)]
    if len(figures) <= 1:
        return True
    if order is None or len(figures) != len(order) or _norm(column) not in order:
        return False  # the order cannot be established: unknown, never guessed
    return figures[order.index(_norm(column))] == _norm(amount)


def verify_rows(raw_rows: Any, text: PdfText) -> tuple[list[Row], list[Dropped]]:
    kept: list[Row] = []
    dropped: list[Dropped] = []
    flat = _norm(text.flat())
    if not isinstance(raw_rows, list):
        return kept, dropped
    order = _heading_order({str(r.get("period_or_date") or "").strip() for r in raw_rows[:MAX_ROWS]
                            if isinstance(r, dict) and str(r.get("amount_text") or "").strip()}, text)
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
            if not _in_its_column(label, column, amount, printed, order):
                dropped.append(Dropped("bad_column", page, line))
                continue
        kept.append(Row(label, column, amount, page, line))
    return kept, dropped

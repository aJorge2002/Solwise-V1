"""How a cell is read. Every reader returns a small result that says WHAT it understood and whether it had to interpret a
shorthand, so the owner can be shown the interpretation. Nothing here guesses: unclear is unknown."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from gambit.books_import.values import parse_amount_cell, parse_date

_UNKNOWN_WORDS = {"", "tbc", "tbd", "n/a", "na", "-", "?", "??", "???", "unknown", "none", "null", "nan", "pending"}
_SHORTHAND = re.compile(r"^(\(|-)?\s*[$£€]?\s*(-?\d[\d,]*(?:\.\d+)?)\s*([kKmM])\s*(\))?$")
_TWO_DIGIT_MONTH_NAME = re.compile(r"^(\d{1,2})[- ]([A-Za-z]{3,9})[- ](\d{2})$")
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


@dataclass(frozen=True, slots=True)
class Amount:
    kind: str                 # "number" | "unknown" | "invalid"
    value: Decimal | None = None
    note: str = ""            # how a shorthand was read ("25k read as 25,000"), else ""


def read_amount(text: str) -> Amount:
    raw = (text or "").strip()
    if raw.casefold() in _UNKNOWN_WORDS:
        return Amount("unknown")
    if (m := _SHORTHAND.match(raw)) and (m.group(1) == "(") == bool(m.group(4)):
        base = Decimal(m.group(2).replace(",", ""))
        if m.group(1):              # "(25k)" and "-$25k" are negative; "(-25k)" says it twice, so it is not guessed
            if base < 0:
                return Amount("invalid")
            base = -base
        scale = Decimal(1000) if m.group(3).lower() == "k" else Decimal(1_000_000)
        return Amount("number", base * scale, f"{raw} read as {base * scale:,.0f}")
    cell = parse_amount_cell(raw)
    if cell.kind == "number" and cell.marker in (None, "$", "USD", "£", "GBP", "€", "EUR"):
        return Amount("number", cell.value)
    if cell.kind in ("blank", "dash", "not_available"):
        return Amount("unknown")
    return Amount("invalid")


@dataclass(frozen=True, slots=True)
class Probability:
    kind: str                 # "ratio" | "unknown" | "invalid"
    value: Decimal | None = None   # 0..1


def read_probability(text: str) -> Probability:
    raw = (text or "").strip()
    if raw.casefold() in _UNKNOWN_WORDS:
        return Probability("unknown")
    try:
        if raw.endswith("%"):
            number = Decimal(raw[:-1].strip().replace(",", "")) / 100
        else:
            number = Decimal(raw.replace(",", ""))
            if number == 1 and "." not in raw:
                return Probability("invalid")                    # "1" could mean 1% or 100%: not guessed
            if number > 1:
                number = number / 100                            # 75 means 75%
    except InvalidOperation:
        return Probability("invalid")
    return Probability("ratio", number) if Decimal(0) <= number <= Decimal(1) else Probability("invalid")


@dataclass(frozen=True, slots=True)
class Day:
    kind: str                 # "date" | "unknown" | "ambiguous" | "invalid"
    value: date | None = None
    both: tuple[date, date] | None = None   # (day-first reading, month-first reading) when ambiguous
    note: str = ""


def read_day(text: str, order: str | None = None) -> Day:
    """A calendar date. A numeric 03/07/2026 that is valid both ways is ambiguous unless the owner chose an order. A date such as
    30/06/2026 or 12/23/2026 can only be read one way and is read that way whatever the rest of the column does."""
    raw = (text or "").strip()
    if raw.casefold() in _UNKNOWN_WORDS:
        return Day("unknown")
    note = ""
    if m := _TWO_DIGIT_MONTH_NAME.match(raw):
        month = _MONTHS.get(m.group(2)[:3].casefold())
        if month is None:
            return Day("invalid")
        try:
            return Day("date", date(2000 + int(m.group(3)), month, int(m.group(1))), None, "two-digit years read as 20xx")
        except ValueError:
            return Day("invalid")
    parsed = parse_date(raw, order)
    if parsed is None:
        return Day("invalid")
    if parsed.value is not None:
        return Day("date", parsed.value, None, note)
    if parsed.by_order:
        return Day("ambiguous", None, (parsed.by_order["DMY"], parsed.by_order["MDY"]))
    return Day("invalid")


def clean_name(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def name_key(text: str) -> str:
    """Grouping key for a company or person: case, spacing and '&' vs 'and' do not make a different one."""
    return re.sub(r"[^a-z0-9 ]", "", clean_name(text).casefold().replace("&", " and ")).replace("  ", " ").strip()

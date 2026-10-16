"""Money and dates in sales cells. Wraps ``books_import.values`` (read-only) and adds what sales exports need:
times after dates, and two-digit years (asked, never assumed)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from gambit.books_import.values import parse_amount_cell, parse_date

_EUROPEAN = re.compile(r"[-(]?\$?\s*\d{1,3}(?:\.\d{3})+,\d{1,2}\)?|[-(]?\$?\s*\d+,\d{1,2}\)?")
_TIME_TAIL = re.compile(
    r"(?:[ T]+\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?\s*(?:[ap]\.?m\.?)?)\s*(?:z|utc|[+-]\d{2}:?\d{2}|[a-z]{2,5})?$",
    re.IGNORECASE,
)
_TWO_DIGIT = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2})")
_NAMED_TWO_DIGIT = re.compile(r"(\d{1,2})[\s/.-]+([A-Za-z]{3,9})\.?[\s/.-]+(\d{2})")   # 27-Feb-26: day and month are certain


@dataclass(frozen=True, slots=True)
class Money:
    kind: str                     # number | blank | invalid | european
    value: Decimal | None = None


@dataclass(frozen=True, slots=True)
class DateRead:
    kind: str                     # date | blank | needs_order | two_digit | invalid
    value: date | None = None


def read_money(text: str) -> Money:
    stripped = (text or "").strip()
    if _EUROPEAN.fullmatch(stripped):
        return Money("european")
    cell = parse_amount_cell(stripped)
    if cell.kind in ("blank", "dash", "not_available"):
        return Money("blank")
    if cell.kind == "number" and cell.marker in (None, "$", "USD", "£", "GBP", "€", "EUR"):
        return Money("number", cell.value)
    return Money("invalid")


def _strip_time(text: str) -> str:
    return _TIME_TAIL.sub("", text.strip()).strip()


def read_date(text: str, order: str | None, two_digit_years: bool | None) -> DateRead:
    raw = (text or "").strip()
    if not raw:
        return DateRead("blank")
    plain = _strip_time(raw)
    if m := _TWO_DIGIT.fullmatch(plain):
        if two_digit_years is None:
            return DateRead("two_digit")
        if not two_digit_years:
            return DateRead("invalid")
        plain = f"{m.group(1)}/{m.group(2)}/20{m.group(3)}"
    if m := _NAMED_TWO_DIGIT.fullmatch(plain):
        word = m.group(2).casefold()
        month = _MONTHS.get(word[:3])
        if month is None or not (len(word) == 3 or any(name.startswith(word) for name in _MONTH_NAMES)):
            return DateRead("invalid")   # "Foo", or "Febx": not a month name
        if two_digit_years is None:
            return DateRead("two_digit")
        if not two_digit_years:
            return DateRead("invalid")
        try:
            return DateRead("date", date(2000 + int(m.group(3)), month, int(m.group(1))))
        except ValueError:
            return DateRead("invalid")
    parsed = parse_date(plain, order)
    if parsed is None:
        return DateRead("invalid")
    if parsed.value is not None:
        return DateRead("date", parsed.value)
    if parsed.by_order:
        return DateRead("needs_order")
    return DateRead("invalid")


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december", "sept")


def read_month(text: str) -> tuple[date, date] | None:
    """A whole calendar month written as "2026-01", "2026/01", "Jan 2026" or "January 2026": (first day, last day).
    Anything else (a full date, "2026-13", a word) is None, so a real date column is never read as a month."""
    import calendar
    t = text.strip()
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})", t)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{4})", t)
        if not m or m.group(1)[:3].casefold() not in _MONTHS:
            return None
        year, month = int(m.group(2)), _MONTHS[m.group(1)[:3].casefold()]
    if not 1 <= year <= 9999 or not 1 <= month <= 12:
        return None
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])

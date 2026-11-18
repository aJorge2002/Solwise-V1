"""Engine wording in the owner's words, for any page (2026-11-17, design principles: clear output, no codes).

Exact rewrites only, never a rounding or a guess:
- "2025-03-01 to 2025-03-31" (a whole month) -> "March 2025"; "2025-01-01 to 2025-12-31" -> "2025";
- any other ISO date -> "28 Jun 2024" (ranges keep both ends);
- the engine's group tags (" (opex)", " (cogs)", ...) are dropped: the owner never typed them.
Used as the Jinja filter ``plain`` on visible text only, never on form values or links.
"""
from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any

from markupsafe import Markup

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
_ISO = r"(\d{4})-(\d{2})-(\d{2})"
_RANGE = re.compile(_ISO + r" to " + _ISO)
_DAY = re.compile(r"(?<![\d-])" + _ISO + r"(?![\d-])")
_GROUP_TAG = re.compile(r" \((?:revenue|revenue_adjustment|cogs|opex|other_income|other_expense|tax)\)")


def _date(y: str, m: str, d: str) -> date | None:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def day_words(value: Any) -> str:
    """A date (or "2024-06-28") as "28 Jun 2024"; anything else as written."""
    when = value if isinstance(value, date) else None
    if when is None:
        m = re.fullmatch(_ISO, str(value or "").strip())
        when = _date(*m.groups()) if m else None
    if when is None:
        return "" if value is None else str(value)
    return f"{when.day} {MONTHS[when.month - 1][:3]} {when.year}"


def _range(m: re.Match[str]) -> str:
    start, end = _date(*m.groups()[:3]), _date(*m.groups()[3:])
    if start is None or end is None:
        return m.group(0)
    if start.day == 1 and (start.year, start.month) == (end.year, end.month) \
            and end.day == calendar.monthrange(end.year, end.month)[1]:
        return f"{MONTHS[start.month - 1]} {start.year}"
    if (start.month, start.day, end.month, end.day) == (1, 1, 12, 31) and start.year == end.year:
        return str(start.year)
    return f"{day_words(start)} to {day_words(end)}"


def plain(text: Any) -> str:
    """Visible engine text with dates in words and no internal group tags. None becomes an empty string."""
    if text is None:
        return ""
    out = _RANGE.sub(_range, str(text))
    out = _DAY.sub(lambda m: day_words(m.group(0)), out)
    out = _GROUP_TAG.sub("", out)
    return Markup(out) if isinstance(text, Markup) else out   # already-safe HTML stays safe, never escaped twice

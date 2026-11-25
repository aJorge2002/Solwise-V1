"""Exact parsing of amounts, dates and period labels, and detection of declared units.

Amounts go from text straight to :class:`decimal.Decimal`; binary floats are never used. Every
accepted form is unambiguous. Anything else is reported, never guessed:

* ``1234.50``, ``1,234.50``, ``$1,234.50``, ``USD 1,234.50``, ``1,234.50 USD`` are numbers;
* ``(1,234.50)``, ``-1,234.50``, ``-$1,234.50``, ``$-1,234.50`` and ``1,234.50-`` are negative;
* a blank cell is *no value* (never zero); ``n/a`` is also no value;
* a lone dash is a question: in accounting formats it often means zero, but it may mean missing;
* ``1.234,56``, ``1 234``, ``1e3``, formulas, percentages and spreadsheet errors are invalid.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

# --------------------------------------------------------------------------- amounts

_PLAIN = re.compile(r"[0-9]+(?:\.[0-9]+)?|\.[0-9]+")
_GROUPED = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?")
_MARKERS = ("US$", "CA$", "AU$", "NZ$", "C$", "A$", "$", "€", "£", "¥")
_MARKER_CODES = {"US$": "USD", "CA$": "CAD", "C$": "CAD", "AU$": "AUD", "A$": "AUD", "NZ$": "NZD",
                 "€": "EUR", "£": "GBP", "$": "$", "¥": "¥"}
_CODE_PREFIX = re.compile(r"([A-Z]{3})\s*(?=[\d(.\-+$])")
_CODE_SUFFIX = re.compile(r"(?<=[\d)])\s*([A-Z]{3})")
_NOT_AVAILABLE = frozenset({"n/a", "na", "n.a.", "not available", "not applicable",
                            # placeholders for a figure not known yet (owner's management accounts, 2026-10-12)
                            "tbc", "tbd", "to be confirmed", "to be determined", "pending", "?", "??", "???"})
_DASHES = frozenset({"-", "--", "–", "—"})
_MAX_AMOUNT_CHARS = 40


@dataclass(frozen=True, slots=True)
class AmountCell:
    """kind: number, blank, not_available, dash, invalid or percent."""

    kind: str
    value: Decimal | None = None
    marker: str | None = None  # currency code, or "$" / "¥" when the symbol alone is ambiguous
    reason: str | None = None


BLANK = AmountCell("blank")


def _take_marker(text: str, *, suffix: bool) -> tuple[str | None, str]:
    for marker in _MARKERS:
        if suffix and text.endswith(marker):
            return _MARKER_CODES[marker], text[: -len(marker)].rstrip()
        if not suffix and text.startswith(marker):
            return _MARKER_CODES[marker], text[len(marker):].lstrip()
    pattern = _CODE_SUFFIX if suffix else _CODE_PREFIX
    match = pattern.search(text) if suffix else pattern.match(text)
    if match and (match.end() == len(text) if suffix else True):
        code = match.group(1)
        rest = text[: match.start()].rstrip() if suffix else text[match.end():].lstrip()
        return code, rest
    return None, text


def parse_amount_cell(text: str) -> AmountCell:
    cell = text.replace("\u00a0", " ").replace("\u2212", "-").strip()
    if not cell:
        return BLANK
    if cell.casefold() in _NOT_AVAILABLE:
        return AmountCell("not_available")
    if cell in _DASHES:
        return AmountCell("dash")
    if len(cell) > _MAX_AMOUNT_CHARS:
        return AmountCell("invalid", reason="too long to be an amount")
    if cell.endswith("%"):
        return AmountCell("percent", reason="a percentage, not an amount")
    if cell.startswith(("#", "=", "@")):
        return AmountCell("invalid", reason="a formula or spreadsheet error, not an amount")

    negatives = 0
    rest = cell
    if rest.startswith("(") and rest.endswith(")"):
        negatives += 1
        rest = rest[1:-1].strip()
    sign = None
    if rest and rest[0] in "+-":
        sign, rest = rest[0], rest[1:].lstrip()
    marker, rest = _take_marker(rest, suffix=False)
    if sign is None and rest and rest[0] in "+-":
        sign, rest = rest[0], rest[1:].lstrip()
    if rest.endswith("-"):
        if sign is not None:
            return AmountCell("invalid", reason="more than one sign")
        sign, rest = "-", rest[:-1].rstrip()
    suffix_marker, rest = _take_marker(rest, suffix=True)
    if marker and suffix_marker:
        return AmountCell("invalid", reason="more than one currency marker")
    marker = marker or suffix_marker
    if sign == "-":
        negatives += 1
    if negatives > 1 or (sign == "+" and negatives):
        return AmountCell("invalid", reason="conflicting signs")
    if not (_GROUPED.fullmatch(rest) or _PLAIN.fullmatch(rest)):
        return AmountCell("invalid", reason="not a recognised number")
    value = Decimal(rest.replace(",", ""))
    if negatives and value != 0:
        value = -value
    if value == 0:
        value = abs(value)  # never a negative zero
    return AmountCell("number", value=value, marker=marker)


def looks_numeric(text: str) -> bool:
    return parse_amount_cell(text).kind in ("number", "percent", "dash")


def decimal_text(value: Decimal) -> str:
    """Plain, exact decimal text for the canonical CSV (no exponent, no grouping)."""
    if value == 0:
        value = abs(value)
    return format(value, "f")


# --------------------------------------------------------------------------- dates

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9,
    "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12,
    "december": 12,
}
_MONTH = (
    r"(january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?"
)
_ORD = r"(?:st|nd|rd|th)?"
_ISO_DATE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
_NUMERIC_DATE = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})")
_MONTH_DAY_YEAR = re.compile(_MONTH + r"\s+(\d{1,2})" + _ORD + r",?\s+(\d{4})")
_DAY_MONTH_YEAR = re.compile(r"(\d{1,2})" + _ORD + r"[\s\-]+" + _MONTH + r",?[\s\-]+(\d{4})")
_MONTH_DAY = re.compile(_MONTH + r"\s+(\d{1,2})" + _ORD)
_DAY_MONTH = re.compile(r"(\d{1,2})" + _ORD + r"\s+" + _MONTH)


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class DateParse:
    value: date | None  # set when the text means exactly one date
    by_order: dict[str, date] | None = None  # numeric day/month text: the date under each order


def parse_date(text: str, order: str | None = None) -> DateParse | None:
    """A full calendar date, or None. Numeric ``01/02/2024`` needs ``order`` unless it can only
    be read one way (``31/01/2024`` is DMY, ``01/31/2024`` is MDY)."""
    t = re.sub(r"\s+", " ", text.strip().casefold())
    if m := _ISO_DATE.fullmatch(t):
        value = _make_date(int(m[1]), int(m[2]), int(m[3]))
        return DateParse(value) if value else None
    if m := _NUMERIC_DATE.fullmatch(t):
        a, b, year = int(m[1]), int(m[2]), int(m[3])
        options = {k: v for k, v in (("MDY", _make_date(year, a, b)), ("DMY", _make_date(year, b, a))) if v}
        if not options:
            return None
        if order:
            value = options.get(order)
            return DateParse(value) if value else None
        if len(options) == 1 or options["MDY"] == options["DMY"]:
            return DateParse(next(iter(options.values())))
        return DateParse(None, options)
    if m := _MONTH_DAY_YEAR.fullmatch(t):
        value = _make_date(int(m[3]), _MONTHS[m[1]], int(m[2]))
        return DateParse(value) if value else None
    if m := _DAY_MONTH_YEAR.fullmatch(t):
        value = _make_date(int(m[3]), _MONTHS[m[2]], int(m[1]))
        return DateParse(value) if value else None
    return None


def infer_date_order(texts: list[str]) -> tuple[str | None, bool]:
    """Return (order, conflict) from numeric dates such as 03/31/2024.

    A date that can only be read one way decides the order for all of them. ``order`` is None
    when nothing decides it; ``conflict`` is True when the dates contradict each other.
    """
    possible = {"MDY", "DMY"}
    for text in texts:
        m = _NUMERIC_DATE.fullmatch(re.sub(r"\s+", " ", text.strip()))
        if not m:
            continue
        a, b, year = int(m[1]), int(m[2]), int(m[3])
        if a == b:
            continue  # reads the same either way
        valid = {k for k, v in (("MDY", _make_date(year, a, b)), ("DMY", _make_date(year, b, a))) if v}
        if valid:  # an impossible date is reported on its own, not as an order conflict
            possible &= valid
    if not possible:
        return None, True
    return (next(iter(possible)) if len(possible) == 1 else None), False


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


# --------------------------------------------------------------------------- period labels


@dataclass(frozen=True, slots=True)
class PeriodParse:
    """kind: exact (one reading), calendar (needs the owner to confirm calendar periods),
    ambiguous (needs explicit dates) or invalid (impossible, e.g. ends before it starts)."""

    kind: str
    start: date | None = None
    end: date | None = None
    reason: str = ""


_SPACED_SEPARATOR = re.compile(r"\s+(?:-|to|through|thru|until)\s+")
_LETTER_DASH = re.compile(r"(?<=[a-z.])-(?=[a-z])")
_PREFIXES = ("for the period ", "for the ", "for ", "period: ", "period ", "date range: ",
             "reporting period: ", "statement period: ")
# An optional year label may follow the period word ("FY2023 ended 2023-05-31", "Fiscal year 2024 ended 30 June 2024");
# the period always comes from the stated end date, never from the label.
_ENDED = re.compile(
    r"(?:(\w+)\s+months?|(year|fiscal year|financial year|fy|quarter|month|half[\s-]year|half))"
    r"(?:\s*'?\d{2}(?:\d{2})?)?\s+end(?:ed|ing)\s+(.+)"
)
_COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
_UNIT_MONTHS = {"year": 12, "fiscal year": 12, "financial year": 12, "fy": 12, "quarter": 3,
                "month": 1, "half year": 6, "half-year": 6, "half": 6}
_MONTH_YEAR = re.compile(_MONTH + r"[\s\-/']*(\d{4}|\d{2})")
_YEAR_MONTH_NUM = re.compile(r"(\d{4})[-/](\d{1,2})")
_MONTH_NUM_YEAR = re.compile(r"(\d{1,2})[-/](\d{4})")
_CALENDAR_YEAR = re.compile(r"(?:cy|calendar(?:\s+year)?)\s*(\d{4})")
_BARE_YEAR = re.compile(r"(\d{4})")
_QUARTER = re.compile(r"q([1-4])\s*[-/]?\s*(\d{4})|(\d{4})\s*[-/]?\s*q([1-4])")
_HALF = re.compile(r"h([12])\s*[-/]?\s*(\d{4})|(\d{4})\s*[-/]?\s*h([12])")
_FISCAL = re.compile(r"(?:fy|fiscal(?:\s+year)?|financial\s+year)\s*'?(\d{4}|\d{2})(?:\s*[-/]\s*'?\d{2,4})?")
_YTD = re.compile(r"(?:ytd|year[\s-]to[\s-]date)\b.*")


def normalize_period_text(text: str) -> str:
    t = text.casefold().replace("\u2013", "-").replace("\u2014", "-").replace("\u00a0", " ")
    t = re.sub(r"\s+", " ", t).strip().rstrip(".:")
    for prefix in _PREFIXES:
        if t.startswith(prefix):
            t = t[len(prefix):].strip()
            break
    return t


def _year_of(text: str) -> int | None:
    if len(text) == 4:
        return int(text)
    if len(text) == 2:  # only after a month name, e.g. "Jan-24"
        return 2000 + int(text)
    return None


def _month_span(t: str) -> tuple[date, date] | None:
    """'jan 2024', 'jan-24', '2024-01', '01/2024' -> that calendar month."""
    t = t.strip(" '")
    if m := _MONTH_YEAR.fullmatch(t):
        year = _year_of(m[2])
        if year:
            month = _MONTHS[m[1]]
            return date(year, month, 1), _month_end(year, month)
    if (m := _YEAR_MONTH_NUM.fullmatch(t)) and 1 <= int(m[1]) <= 9999 and 1 <= int(m[2]) <= 12:
        return date(int(m[1]), int(m[2]), 1), _month_end(int(m[1]), int(m[2]))
    if (m := _MONTH_NUM_YEAR.fullmatch(t)) and 1 <= int(m[2]) <= 9999 and 1 <= int(m[1]) <= 12:
        return date(int(m[2]), int(m[1]), 1), _month_end(int(m[2]), int(m[1]))
    return None


def _range(left: str, right: str, order: str | None) -> PeriodParse | None:
    # end side: a full date, or a month with a year
    end_date = parse_date(right, order)
    end_month = _month_span(right)
    if end_date and end_date.value:
        end = end_date.value
    elif end_month:
        end = end_month[1]
    elif end_date and end_date.by_order:
        return PeriodParse("ambiguous", reason="numeric dates that can be read as day/month or month/day")
    else:
        return None
    # start side: a full date, a month with a year, or a month (and day) without a year
    start_date = parse_date(left, order)
    start_month = _month_span(left)
    if start_date and start_date.value:
        start = start_date.value
    elif start_date and start_date.by_order:
        return PeriodParse("ambiguous", reason="numeric dates that can be read as day/month or month/day")
    elif start_month:
        start = start_month[0]
    elif m := re.fullmatch(_MONTH, left):
        month = _MONTHS[m[1]]
        year = end.year if month <= end.month else end.year - 1
        start = date(year, month, 1)
    elif (m := _MONTH_DAY.fullmatch(left)) or (m2 := _DAY_MONTH.fullmatch(left)):
        if m:
            month, day = _MONTHS[m[1]], int(m[2])
        else:
            month, day = _MONTHS[m2[2]], int(m2[1])
        year = end.year if (month, day) <= (end.month, end.day) else end.year - 1
        start = _make_date(year, month, day)
        if start is None:
            return PeriodParse("invalid", reason="the start date does not exist")
    else:
        return None
    if end < start:
        return PeriodParse("invalid", reason="the period ends before it starts")
    return PeriodParse("exact", start, end)


# Currency and unit marks after a period heading ("FY 2024 ($)", "FY25 USD", "2024 ($000)") say how amounts are written,
# not which period: they are dropped before the period is read (units are still read from the heading elsewhere).
_CURRENCY_MARKS = re.compile(
    r"\s*\(\s*(?:in\s+)?(?:[$£€]|usd|gbp|eur|us\$|[$£€]\s*'?000'?s?|[$£€]\s*m|thousands?|millions?)\s*\)\s*$"
    r"|\s+(?:usd|gbp|eur|[$£€])\s*$",
    re.IGNORECASE,
)


_FISCAL_YEAR = re.compile(r"(?:fy|fiscal year|financial year)\s*'?(\d{4}|\d{2})")


def fiscal_year(text: str) -> int | None:
    """The year a whole fiscal-year label ends in: "FY 2024" / "FY25" / "Fiscal year 2024" -> 2024 / 2025. None for
    anything else (quarters and halves included). Fiscal years are named by the calendar year they end in."""
    t = normalize_period_text(_CURRENCY_MARKS.sub("", text).strip())
    m = _FISCAL_YEAR.fullmatch(t or "")
    if not m:
        return None
    year = int(m[1])
    return 2000 + year if year < 100 else year


_YEARS_ENDED = r"(?:fiscal |financial )?years? end(?:ed|ing)\s+"
_YEARS_ENDED_DAY_MONTH = re.compile(_YEARS_ENDED + r"(\d{1,2})" + _ORD + r"\s+" + _MONTH + r"(?![a-z])")
_YEARS_ENDED_MONTH_DAY = re.compile(_YEARS_ENDED + _MONTH + r"\s+(\d{1,2})" + _ORD + r"(?!\d)")


def title_year_end(text: str) -> int | None:
    """The month a title's "For the years ended 31 December" (or "December 31") closes every year in; None unless the day is
    that month's last day (any year: 28 or 29 February both count). Used only to date "FY 2024" columns (2026-10-19)."""
    t = " ".join(text.casefold().split())
    m = _YEARS_ENDED_DAY_MONTH.search(t)
    day, month = (int(m[1]), _MONTHS[m[2]]) if m else (None, None)
    if not m and (m := _YEARS_ENDED_MONTH_DAY.search(t)):
        day, month = int(m[2]), _MONTHS[m[1]]
    if month is None:
        return None
    last = 29 if month == 2 else calendar.monthrange(2023, month)[1]
    return month if day == last or (month == 2 and day == 28) else None


def parse_period(text: str, order: str | None = None) -> PeriodParse | None:
    """Read a period label such as ``Jan - Dec 2023``, ``Q1 2024`` or ``Year ended 31 Dec 2023``.

    Returns None when the text is not a period label at all.
    """
    t = normalize_period_text(_CURRENCY_MARKS.sub("", text).strip())
    if not t or len(t) > 80:
        return None
    parts = _SPACED_SEPARATOR.split(t)
    if len(parts) != 2:
        parts = _LETTER_DASH.split(t, maxsplit=1)
        if len(parts) == 2 and len(_LETTER_DASH.split(t)) != 2:
            parts = []
    if len(parts) == 2:
        result = _range(parts[0].strip(), parts[1].strip(), order)
        if result is not None:
            return result
    if m := _ENDED.fullmatch(t):
        count_word, unit, rest = m[1], m[2], m[3]
        if unit:
            months = _UNIT_MONTHS[unit]
        else:
            months = int(count_word) if count_word.isdigit() else _COUNT_WORDS.get(count_word, 0)
        if not 1 <= months <= 12:
            return None
        end_parse = parse_date(rest, order)
        if end_parse is None:
            return PeriodParse("ambiguous", reason="the end date could not be read")
        if end_parse.value is None:
            return PeriodParse("ambiguous", reason="numeric dates that can be read as day/month or month/day")
        end = end_parse.value
        if end != _month_end(end.year, end.month):
            return PeriodParse("ambiguous", reason="the period does not end on a month end (e.g. a 52/53-week year)")
        year, month = _add_months(end.year, end.month, -(months - 1))
        return PeriodParse("exact", date(year, month, 1), end)
    if _YTD.fullmatch(t):
        return PeriodParse("ambiguous", reason="a year-to-date column does not say which months it covers")
    if _FISCAL.fullmatch(t) or (
        re.search(r"\b(?:fy|fiscal|financial year)", t) and re.search(r"\b(?:q[1-4]|h[12])\b", t)
    ):
        return PeriodParse("ambiguous", reason="a fiscal period does not say which months it covers")
    if span := _month_span(t):
        return PeriodParse("exact", *span)
    if (m := _CALENDAR_YEAR.fullmatch(t)) and 1 <= int(m[1]) <= 9999:
        year = int(m[1])
        return PeriodParse("exact", date(year, 1, 1), date(year, 12, 31))
    if m := _QUARTER.fullmatch(t):
        quarter, year = (int(m[1]), int(m[2])) if m[1] else (int(m[4]), int(m[3]))
        if not 1 <= year <= 9999:
            return None
        first = 3 * (quarter - 1) + 1
        return PeriodParse("calendar", date(year, first, 1), _month_end(year, first + 2),
                           reason="a quarter may be a calendar or a fiscal quarter")
    if m := _HALF.fullmatch(t):
        half, year = (int(m[1]), int(m[2])) if m[1] else (int(m[4]), int(m[3]))
        if not 1 <= year <= 9999:
            return None
        first = 1 if half == 1 else 7
        return PeriodParse("calendar", date(year, first, 1), _month_end(year, first + 5),
                           reason="a half-year may be a calendar or a fiscal half")
    if (m := _BARE_YEAR.fullmatch(t)) and 1900 <= int(m[1]) <= 2100:
        year = int(m[1])
        return PeriodParse("calendar", date(year, 1, 1), date(year, 12, 31),
                           reason="a year may be a calendar or a fiscal year")
    single = parse_date(t, order)
    if single is not None:
        return PeriodParse("ambiguous", reason="a single date does not say how long the period is")
    return None


_EMBEDDED_ENDED = re.compile(
    r"((?:\w+\s+months?|year|fiscal year|financial year|quarter|month|half[\s-]year)\s+end(?:ed|ing)\s+.+)$"
)


def find_period_in_text(text: str, order: str | None = None) -> PeriodParse | None:
    """A period stated inside a title line, e.g. 'Profit and Loss for the year ended 31 Dec 2023'."""
    result = parse_period(text, order)
    if result is not None:
        return result
    t = normalize_period_text(text)
    for marker in (" for the period ", " for the ", " for ", ": ", " - "):
        if marker in t:
            result = parse_period(t.rsplit(marker, 1)[1], order)
            if result is not None:
                return result
    if m := _EMBEDDED_ENDED.search(t):
        return parse_period(m[1], order)
    return None


# --------------------------------------------------------------------------- declarations in text

# Three more ways of writing thousands, each narrow so that an ordinary letter K never counts:
#   "in thousand"  (singular; not "in thousandths", "in thousand-unit lots")
#   "$K"           (the K is the whole token right after the dollar sign; not "$Kitchen" or "$5K")
#   "USD (K)"      (the currency code, then a parenthesised K by itself; not "USD K" or "USD (KB)")
_THOUSANDS = re.compile(
    r"in\s+thousands|in\s+thousand(?![\w-])|\(\s*thousands\s*\)|thousands\s+of|\$\s*'?000'?s?(?!\d)"
    r"|\(\s*\$?\s*'?000'?s?\s*\)|(?<!\d)000'?s\b|\$\s*k(?!\w)|\busd\s*\(\s*k\s*\)"
)
_MILLIONS = re.compile(r"in\s+millions|\(\s*millions\s*\)|millions\s+of|\$\s*millions?\b|\(\s*\$?\s*m\s*\)")
_BASIS = re.compile(r"\b(accrual|cash)\s+basis\b|\bbasis\s*[:\-]?\s*(accrual|cash)\b")
_CODES = r"(usd|eur|gbp|cad|aud|nzd|jpy|cny|chf|sgd|hkd|mxn|inr|us\$|c\$|a\$|nz\$|€|£)"
# Only a currency stated as a declaration counts: "(USD)", "(in USD)", "amounts in USD",
# "currency: EUR". A company name such as "CAD Designs" is not a declaration.
_CURRENCY_DECLARED = re.compile(
    r"\(\s*(?:in\s+|amounts?\s+in\s+)?" + _CODES + r"(?![a-z])"
    r"|\b(?:amounts?\s+(?:are\s+)?in|currency\s*:?|expressed\s+in|reported\s+in|presented\s+in|in)\s+"
    + _CODES + r"(?![a-z])",
    re.IGNORECASE,
)
_SYMBOL_CODES = {"us$": "USD", "c$": "CAD", "a$": "AUD", "nz$": "NZD", "€": "EUR", "£": "GBP"}


# "in actual dollars" (and pounds, euros) states whole units. Only that exact phrase: "actual" alone ("Actual vs Budget",
# "Actuals") says nothing about scale, and a text that also says thousands or millions is not read as whole units.
_ACTUAL_UNITS = re.compile(
    r"(?<![a-z])(?:actual|exact|whole)\s+(?:amounts?\s+in\s+)?(?:us\s+)?(?:dollars|pounds|euros|amounts?)(?![a-z])"
    r"|(?<![a-z])amounts?\s+in\s+(?:us\s+)?(?:dollars|pounds|euros)(?![a-z])"
)


def unit_signal(text: str) -> int | None:
    t = text.casefold()
    if _MILLIONS.search(t):
        return 1_000_000
    if _THOUSANDS.search(t):
        return 1_000
    if _ACTUAL_UNITS.search(t):
        return 1
    return None


def basis_signal(text: str) -> str | None:
    m = _BASIS.search(text.casefold())
    return (m[1] or m[2]) if m else None


# "USD actual dollars" / "GBP whole pounds": a code written directly in front of the "actual dollars" phrase states the
# currency and the unit together (step 15). The code alone, or "actual dollars" alone, never declares a currency.
_CODE_ACTUAL = re.compile(r"(?<![a-z])(usd|gbp|eur)\s+(?:actual|whole)\s+(?:dollars|pounds|euros)(?![a-z])", re.IGNORECASE)


def currency_signal(text: str) -> str | None:
    """A currency declared in a title or header, e.g. "Amount (USD)" or "amounts in EUR".

    A bare "$" is never a declaration (it is written for several currencies).
    """
    if (named := _CODE_ACTUAL.search(text)) is not None:
        return named[1].upper()
    m = _CURRENCY_DECLARED.search(text)
    if not m:
        # a pound or euro sign in a title ("All figures in £", "£ unless stated") is unambiguous (2026-10-12)
        signs = {code for sign, code in (("£", "GBP"), ("€", "EUR")) if sign in text}
        return signs.pop() if len(signs) == 1 else None
    token = (m[1] or m[2]).casefold()
    return _SYMBOL_CODES.get(token, token.upper())

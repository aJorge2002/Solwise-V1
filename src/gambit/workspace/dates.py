"""Dates and times for the Workspace calendar (2026-10-20). Pure: the clock is passed in.

Rules it keeps: "today", "tomorrow" and weekday names are resolved in the owner's own timezone, never the server's; a time is
taken only from what the owner wrote (a precise time is never invented); an event keeps the timezone it was made in and is
shown converted when the owner's timezone differs; a task's due date is a deadline, never an appointment."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

DEFAULT_TZ = "UTC"
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_WEEKDAY = re.compile(r"\b(?:(this|next|on)\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b", re.I)
_RELATIVE = re.compile(r"\b(today|tonight|tomorrow|day after tomorrow)\b", re.I)
_TIME = re.compile(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])|\b([01]?\d|2[0-3]):([0-5]\d)\b|\b(noon|midday|midnight)\b", re.I)
_ALL_DAY = re.compile(r"\ball[- ]day\b", re.I)
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_HHMM = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


def zone(name: str | None) -> ZoneInfo:
    """The IANA zone, or UTC when the name is empty or unknown (the page says which zone is used)."""
    try:
        return ZoneInfo(name) if name else ZoneInfo(DEFAULT_TZ)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TZ)


def valid_zone(name: object) -> str | None:
    text = str(name or "").strip()
    if not text or len(text) > 64 or not re.fullmatch(r"[A-Za-z0-9_+\-/]+", text):
        return None
    try:
        ZoneInfo(text)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return text


def common_zones() -> list[str]:
    try:
        names = sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "posix/", "right/")))
    except Exception:
        names = []
    return names or ["UTC"]


def today_in(tz_name: str, now: datetime | None = None) -> date:
    moment = now or datetime.now(dt_timezone.utc)
    return moment.astimezone(zone(tz_name)).date()


def parse_date(text: object) -> date | None:
    value = str(text or "").strip()
    if not _ISO_DATE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def parse_time(text: object) -> str | None:
    """'HH:MM' (24-hour) when ``text`` is one, else None."""
    value = str(text or "").strip()
    found = _HHMM.fullmatch(value)
    return f"{found.group(1)}:{found.group(2)}" if found else None


def resolve_day(text: str, today: date) -> date | None:
    """The date an owner's words name, relative to ``today`` in their timezone: today, tomorrow, (this|next|on) <weekday>.
    "Friday" or "this Friday" is the coming Friday (today when today is Friday); "next Friday" is the one after that week's.
    None when the words name no day this way (the caller then asks, or uses an explicit date)."""
    relative = _RELATIVE.search(text)
    if relative:
        word = relative.group(1).casefold()
        return today + timedelta(days={"today": 0, "tonight": 0, "tomorrow": 1, "day after tomorrow": 2}[word])
    found = _WEEKDAY.search(text)
    if not found:
        return None
    target = WEEKDAYS.index(found.group(2).casefold())
    ahead = (target - today.weekday()) % 7
    if (found.group(1) or "").casefold() == "next":
        # "next Friday": the Friday of next week (Mon-Sun weeks), never this week's
        start_next_week = today + timedelta(days=7 - today.weekday())
        return start_next_week + timedelta(days=target)
    return today + timedelta(days=ahead)


def stated_times(text: str) -> list[str]:
    """Every clock time the owner actually wrote, as 'HH:MM', in order ("3pm" -> 15:00, "9:30 am" -> 09:30, "noon")."""
    out: list[str] = []
    for m in _TIME.finditer(text):
        if m.group(6):
            out.append({"noon": "12:00", "midday": "12:00", "midnight": "00:00"}[m.group(6).casefold()])
            continue
        if m.group(1):
            hour, minute = int(m.group(1)), int(m.group(2) or 0)
            if not 1 <= hour <= 12 or minute > 59:
                continue
            pm = m.group(3).lower().startswith("p")
            hour = (hour % 12) + (12 if pm else 0)
        else:
            hour, minute = int(m.group(4)), int(m.group(5))
        out.append(f"{hour:02d}:{minute:02d}")
    return out


def says_all_day(text: str) -> bool:
    return bool(_ALL_DAY.search(text))


def long_date(d: date) -> str:
    return f"{d.strftime('%A')}, {d.day} {d.strftime('%B %Y')}"


def short_date(d: date) -> str:
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def time_words(hhmm: str) -> str:
    t = parse_time(hhmm)
    if t is None:
        return ""
    hour, minute = int(t[:2]), int(t[3:])
    suffix = "am" if hour < 12 else "pm"
    shown = hour % 12 or 12
    return f"{shown}{':' + t[3:] if minute else ''} {suffix}"


@dataclass(frozen=True, slots=True)
class Shown:
    """An event as the owner sees it in their own timezone."""
    date: date
    start: str
    end: str
    converted: bool        # the event was made in another timezone and is shown converted
    original: str          # "3 pm Europe/London" when converted


def shown_in(event: dict, viewer_tz: str) -> Shown:
    d = parse_date(event.get("date")) or date.today()
    start, end = event.get("start_time") or "", event.get("end_time") or ""
    tz = event.get("timezone") or viewer_tz
    if event.get("all_day") or not start or zone(tz).key == zone(viewer_tz).key:
        return Shown(d, start, end, False, "")
    def convert(hhmm: str) -> tuple[date, str]:
        local = datetime.combine(d, time(int(hhmm[:2]), int(hhmm[3:])), tzinfo=zone(tz)).astimezone(zone(viewer_tz))
        return local.date(), local.strftime("%H:%M")
    new_date, new_start = convert(start)
    new_end = convert(end)[1] if end else ""
    return Shown(new_date, new_start, new_end, True, f"{time_words(start)} {tz}")


def month_grid(anchor: date) -> list[list[date]]:
    """Six Monday-first weeks covering ``anchor``'s month."""
    first = anchor.replace(day=1)
    start = first - timedelta(days=first.weekday())
    return [[start + timedelta(days=w * 7 + d) for d in range(7)] for w in range(6)]


def week_days(anchor: date) -> list[date]:
    start = anchor - timedelta(days=anchor.weekday())
    return [start + timedelta(days=i) for i in range(7)]


def shift_month(anchor: date, months: int) -> date:
    index = anchor.year * 12 + anchor.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)

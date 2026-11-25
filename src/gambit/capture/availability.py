"""Free times (pure). A start is offered when the whole appointment fits inside the person's working hours on that day
(in their time zone), starts no sooner than the notice allows and no later than the days ahead allow, and keeps the gap
clear of every busy time on both sides. Times in and out are naive UTC datetimes."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
STEP_MINUTES = 15
DEFAULT_HOURS = {d: [["08:00", "17:00"]] for d in DAYS[:5]}
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("America/Los_Angeles")


def clean_hours(hours: object) -> dict[str, list[list[str]]]:
    """Working hours as {"mon": [["09:00", "17:00"]], ...}; raises ValueError for anything else."""
    if not isinstance(hours, dict):
        raise ValueError("hours")
    out: dict[str, list[list[str]]] = {}
    for day, spans in hours.items():
        if day not in DAYS or not isinstance(spans, list):
            raise ValueError("hours")
        kept = []
        for span in spans:
            if not (isinstance(span, (list, tuple)) and len(span) == 2 and all(isinstance(t, str) and _HHMM.match(t)
                                                                               for t in span)) or span[0] >= span[1]:
                raise ValueError("hours")
            kept.append([span[0], span[1]])
        if kept:
            out[day] = sorted(kept)
    return out


def to_utc(local: datetime, tz: str) -> datetime:
    return local.replace(tzinfo=zone(tz)).astimezone(UTC).replace(tzinfo=None)


def to_local(moment: datetime, tz: str) -> datetime:
    return moment.replace(tzinfo=UTC).astimezone(zone(tz)).replace(tzinfo=None)


def local_label(moment: datetime, tz: str) -> str:
    local = to_local(moment, tz)
    return f"{local.hour % 12 or 12}:{local:%M} {'am' if local.hour < 12 else 'pm'}"


_ZONE_NAMES = {"America/Los_Angeles": "Pacific Time", "America/Denver": "Mountain Time", "America/Phoenix": "Mountain Time",
               "America/Boise": "Mountain Time", "America/Chicago": "Central Time", "America/New_York": "Eastern Time",
               "America/Detroit": "Eastern Time", "America/Anchorage": "Alaska Time", "Pacific/Honolulu": "Hawaii Time"}


def zone_name(tz: str, moment: datetime | None = None) -> str:
    """A plain name for the time zone times are shown in, like "Pacific Time (PST)"."""
    key = str(zone(tz))
    name = _ZONE_NAMES.get(key) or key.rsplit("/", 1)[-1].replace("_", " ") + " time"
    when = (moment or datetime.now(UTC).replace(tzinfo=None)).replace(tzinfo=UTC).astimezone(zone(tz))
    short = when.strftime("%Z")
    return f"{name} ({short})" if short and short[0].isalpha() else name


def free_starts(*, day: date, hours: dict[str, list[list[str]]], tz: str, minutes: int, buffer: int,
                busy: Iterable[tuple[datetime, datetime]], earliest: datetime, latest: datetime,
                step: int = STEP_MINUTES) -> list[datetime]:
    """Offered starts on ``day`` (a date in ``tz``), as naive UTC."""
    length, gap = timedelta(minutes=minutes), timedelta(minutes=buffer)
    blocked = [(s - gap, e + gap) for s, e in busy]
    out: list[datetime] = []
    for begin, end in hours.get(DAYS[day.weekday()], []):
        cursor = datetime.combine(day, time.fromisoformat(begin))
        close = datetime.combine(day, time.fromisoformat(end))
        while cursor + length <= close:
            start = to_utc(cursor, tz)
            finish = start + length
            if earliest <= start <= latest and not any(start < b_end and finish > b_start for b_start, b_end in blocked):
                out.append(start)
            cursor += timedelta(minutes=step)
    return out

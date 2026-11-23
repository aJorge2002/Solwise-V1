"""Who may be contacted and when (owner decisions, 2026-11-22). Pure functions."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

QUIET_START, QUIET_END = 8, 21   # sends allowed from 08:00 until 21:00 in the customer's time zone


def can_send(*, channel: str, consent_status: str, is_reply: bool, undeliverable: bool, channel_ready: bool) -> str | None:
    """None when the send is allowed, else the reason (shown to the person)."""
    if not channel_ready:
        return "texting not approved yet" if channel == "sms" else "email domain not verified"
    if consent_status == "opted_out":
        return "opted out"
    if undeliverable:
        return "undeliverable"
    if channel == "sms" and not is_reply and consent_status != "opted_in":
        return "not opted in for texts"
    return None


def next_allowed(now_utc: datetime, tz: str, start: int = QUIET_START, end: int = QUIET_END) -> datetime:
    """The first moment at or after ``now_utc`` (naive UTC) inside the allowed hours in ``tz``, as naive UTC."""
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("America/Los_Angeles")
    local = now_utc.replace(tzinfo=UTC).astimezone(zone)
    if start <= local.hour < end:
        return now_utc
    day = local.date() if local.hour < start else local.date() + timedelta(days=1)
    opening = datetime.combine(day, time(start), tzinfo=zone)
    return opening.astimezone(UTC).replace(tzinfo=None)


def utc_naive(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def stamp(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()

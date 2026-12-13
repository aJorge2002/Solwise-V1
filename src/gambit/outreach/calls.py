"""The Leads call list (2026-12-13, owner approved).

One entry per lead per workspace (the signed-in owner's Leads data); every logged call is kept as its own history event;
callbacks due now come first and can be cleared or moved; "Do not call" is held against the normalized phone number for
the whole workspace and checked on the server whenever leads are added, one or many. Times are entered and shown in
Pacific time (the owner is in California) and stored as UTC text, the same form as the rest of the outreach store."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/Los_Angeles")
ZONE_LABEL = "Pacific time"
CALL_OUTCOMES = {
    "no_answer": "No answer",
    "voicemail": "Left a voicemail",
    "talked": "Talked, call back later",
    "booked": "Booked a next step",
    "not_interested": "Not interested",
    "wrong_number": "Wrong number",
    "do_not_call": "Asked not to be called",
}
FINISHED = {"booked", "not_interested", "wrong_number", "do_not_call"}   # the entry leaves the list; its history stays
HISTORY_LABELS = {**CALL_OUTCOMES, "callback_moved": "Callback moved", "callback_cleared": "Callback cleared"}


def callback_from_form(text: str) -> str:
    """A ``datetime-local`` value in Pacific time ("2026-12-14T10:30") as UTC store text, or "" when blank. Raises
    ValueError for anything else."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    try:
        local = datetime.strptime(raw[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=ZONE)
    except ValueError:
        raise ValueError("Pick a date and time for the callback.") from None
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def shown(utc_text: str) -> str:
    """UTC store text as Pacific time for the page ("Mon Dec 14, 10:30 AM"); "" when blank or unreadable."""
    try:
        when = datetime.strptime(str(utc_text or "")[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return ""
    local = when.astimezone(ZONE)
    return local.strftime("%a %b %d, %I:%M %p").replace(" 0", " ")


def form_value(utc_text: str) -> str:
    """UTC store text as a ``datetime-local`` value in Pacific time, for the reschedule field."""
    try:
        when = datetime.strptime(str(utc_text or "")[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return ""
    return when.astimezone(ZONE).strftime("%Y-%m-%dT%H:%M")

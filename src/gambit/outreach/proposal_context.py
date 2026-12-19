"""Reviewer context for a verified proposal request (2026-12-18, AWID and RISE handoff review).

A record on the verified list (``proposal_discovery``) may carry what the person who verified it noticed, kept apart
from the buyer's own words:

- ``notes``: the reviewer's notes, in the reviewer's words, optionally beside one confirmation.
- ``caveats``: an eligibility caveat beside one confirmation (remote work, a defined project, individual applicants,
  free to respond): the reviewer's reading (``note``), optionally the buyer's words it rests on (``buyer_words`` with
  its ``source``), and whether it is ``resolved``. An unresolved caveat means the posting does not settle that fact, so
  the user's tick does not establish it and drafting stays held (``proposal_manual.assess``). A caveat counts as
  resolved only with the buyer's words that settle it; one without a status is unresolved.
- ``locations``: where applicants may be, each a ``restriction`` (the buyer requires it) or a ``preference`` (the buyer
  prefers it), always in the buyer's words with their source, with an optional reviewer note.
- ``recheck``: an optional date (``on``) with its ``reason`` and ``source``, for example a bidder Q&A to be published,
  and optionally the buyer's ``time`` ("HH:MM") and ``tz`` (a UTC offset such as "-8"). With a time zone the recheck
  is due at that moment there (midnight when no time is given); without one, no zone is assumed and it is due once
  the date has passed in UTC, which the pages say (2026-12-19). From then on the request needs the user's renewed
  review, ticked at or after that moment, before drafting.

Only ``buyer_words`` are the buyer's quotation; every ``note``, ``text`` and ``reason`` is the reviewer's own wording
and is never shown in quotation marks. The context is checked whole: a list record whose context is broken is kept off
the list (``parse`` returns None), and a saved request whose carried context cannot be read is held, never drafted.
Records and saved requests without a context are unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

__all__ = ["CONTEXT_KEY", "EMPTY", "EVIDENCE_KEY", "TARGETS", "Caveat", "Context", "Location", "Note", "Recheck",
           "parse", "rechecked"]

CONTEXT_KEY = "review_context"     # in a list record, and in the Phase 2 fields once taken into review
EVIDENCE_KEY = "posting_evidence"  # the list record's buyer words for each fact, carried into review
SOURCES_KEY = "evidence_sources"   # the page each fact's words are on, when not the request's main source (2026-12-19)
# The confirmations a caveat, location or note may sit beside, with the short names the pages use.
TARGETS = {"remote": "Remote work", "project": "Defined project", "solo": "Individual applicants",
           "free": "Free to respond"}
_NOTE_TARGETS = (*TARGETS, "deadline", "email")
_TEXT_LIMIT = 600
_MAX_ITEMS = 8


@dataclass(frozen=True)
class Note:
    text: str              # the reviewer's words
    applies_to: str = ""   # a confirmation it sits beside, or "" for the request as a whole


@dataclass(frozen=True)
class Caveat:
    applies_to: str        # one of TARGETS
    note: str              # the reviewer's reading
    buyer_words: str = ""  # the buyer's words it rests on, if any
    source: str = ""       # where those words are
    resolved: bool = False


@dataclass(frozen=True)
class Location:
    kind: str              # "restriction" or "preference"
    buyer_words: str
    source: str
    note: str = ""
    applies_to: str = "remote"


@dataclass(frozen=True)
class Recheck:
    on: date
    reason: str
    source: str
    at: time | None = None      # the buyer's time of day, when given
    tz: str = ""                # the buyer's UTC offset in hours ("-8", "5.5"), "" when not given

    def due_at(self) -> datetime:
        """The moment (UTC) the recheck falls due. Without a time zone none is assumed: the start of the date in UTC,
        as before times were read (2026-12-18), so a recheck with only a date never falls due later than it did."""
        if self.tz:
            zone = timezone(timedelta(hours=float(self.tz)))
            return datetime.combine(self.on, self.at or time(0, 0), zone).astimezone(timezone.utc)
        return datetime.combine(self.on, time(0, 0), timezone.utc)

    def due_on(self, on: date, now: datetime | None = None) -> bool:
        """True when the recheck is due on ``on``: at ``now`` when given or ``on`` is today (UTC), else at noon UTC."""
        if now is None:
            current = datetime.now(timezone.utc)
            now = current if current.date() == on else datetime.combine(on, time(12, 0), timezone.utc)
        return now >= self.due_at()

    due = due_on

    def when(self) -> str:
        """The due moment in words, saying plainly when no time zone was given."""
        day = f"{self.on.strftime('%b')} {self.on.day}, {self.on.year}"
        if not self.tz:
            return f"{day} (no time zone given, so it counts from the start of that date in UTC)"
        hours = float(self.tz)
        zone = f"UTC{'+' if hours >= 0 else '-'}{abs(hours):g}"
        return f"{day}, {self.at.strftime('%H:%M') if self.at else '00:00'} {zone}"


@dataclass(frozen=True)
class Context:
    notes: tuple[Note, ...] = ()
    caveats: tuple[Caveat, ...] = ()
    locations: tuple[Location, ...] = ()
    recheck: Recheck | None = None

    def __bool__(self) -> bool:
        return bool(self.notes or self.caveats or self.locations or self.recheck)

    def beside(self, name: str) -> dict[str, list[Any]]:
        """What sits beside the confirmation ``name``."""
        return {"caveats": [c for c in self.caveats if c.applies_to == name],
                "locations": [x for x in self.locations if x.applies_to == name],
                "notes": [n for n in self.notes if n.applies_to == name]}

    def general_notes(self) -> list[Note]:
        return [n for n in self.notes if not n.applies_to]

    def unresolved(self) -> list[Caveat]:
        return [c for c in self.caveats if not c.resolved]

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.notes:
            out["notes"] = [{"text": n.text, **({"applies_to": n.applies_to} if n.applies_to else {})} for n in self.notes]
        if self.caveats:
            out["caveats"] = [{"applies_to": c.applies_to, "note": c.note, "status": "resolved" if c.resolved
                               else "unresolved", **({"buyer_words": c.buyer_words, "source": c.source}
                                                     if c.buyer_words else {})} for c in self.caveats]
        if self.locations:
            out["locations"] = [{"kind": x.kind, "buyer_words": x.buyer_words, "source": x.source,
                                 "applies_to": x.applies_to, **({"note": x.note} if x.note else {})}
                                for x in self.locations]
        if self.recheck:
            out["recheck"] = {"on": self.recheck.on.isoformat(), "reason": self.recheck.reason,
                              "source": self.recheck.source,
                              **({"time": self.recheck.at.strftime("%H:%M")} if self.recheck.at else {}),
                              **({"tz": self.recheck.tz} if self.recheck.tz else {})}
        return out


EMPTY = Context()


class _Broken(Exception):
    pass


def _text(value: Any, required: bool = True) -> str:
    """``value`` with its spacing tidied. Blank is allowed only when not required; too long or not text is broken."""
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise _Broken
    out = " ".join(value.split())
    if (required and not out) or len(out) > _TEXT_LIMIT:
        raise _Broken
    return out


def _source(value: Any) -> str:
    text = _text(value)
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname or len(text) > 500:
        raise _Broken
    return text


def _items(raw: Any, name: str) -> list[dict[str, Any]]:
    value = raw.get(name)
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > _MAX_ITEMS or not all(isinstance(v, dict) for v in value):
        raise _Broken
    return value


def _target(value: Any, allowed: tuple[str, ...], default: str | None = None) -> str:
    if value is None and default is not None:
        return default
    if value not in allowed:
        raise _Broken
    return value


def _caveat(item: dict[str, Any]) -> Caveat:
    status = item.get("status", "unresolved")
    if status not in ("unresolved", "resolved"):
        raise _Broken
    words = _text(item.get("buyer_words"), required=False)
    source = _source(item.get("source")) if words or item.get("source") is not None else ""
    if status == "resolved" and not words:   # only the buyer's own words settle a caveat
        raise _Broken
    return Caveat(_target(item.get("applies_to"), tuple(TARGETS)), _text(item.get("note")), words, source,
                  status == "resolved")


def _location(item: dict[str, Any]) -> Location:
    kind = item.get("kind")
    if kind not in ("restriction", "preference"):
        raise _Broken
    return Location(kind, _text(item.get("buyer_words")), _source(item.get("source")),
                    _text(item.get("note"), required=False), _target(item.get("applies_to"), tuple(TARGETS), "remote"))


def _recheck(raw: Any) -> Recheck | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise _Broken
    try:
        on = date.fromisoformat(str(raw.get("on") or ""))
        at = time.fromisoformat(raw["time"]) if raw.get("time") is not None else None
    except (TypeError, ValueError):
        raise _Broken from None
    tz = raw.get("tz")
    if tz is not None and not (isinstance(tz, str) and re.fullmatch(r"[+-]?\d{1,2}(\.5|\.75)?", tz)
                               and -12 <= float(tz) <= 14):
        raise _Broken
    if at is not None and tz is None:   # a time without its zone would have to be guessed
        raise _Broken
    return Recheck(on, _text(raw.get("reason")), _source(raw.get("source")), at, tz or "")


def parse(raw: Any) -> Context | None:
    """The context in ``raw``: EMPTY when there is none, None when any part of it is broken (never a partial one)."""
    if raw is None:
        return EMPTY
    if not isinstance(raw, dict) or set(raw) - {"notes", "caveats", "locations", "recheck"}:
        return None
    try:
        notes = tuple(Note(_text(n.get("text")), _target(n.get("applies_to"), _NOTE_TARGETS + ("",), ""))
                      for n in _items(raw, "notes"))
        return Context(notes, tuple(_caveat(c) for c in _items(raw, "caveats")),
                       tuple(_location(x) for x in _items(raw, "locations")), _recheck(raw.get("recheck")))
    except _Broken:
        return None


def rechecked(confirmed_at: Any, recheck: Recheck) -> bool:
    """True when the user's recheck confirmation (saved as "YYYY-MM-DD HH:MM UTC") was made at or after the moment
    the recheck fell due. Anything else, including a malformed time, does not count."""
    if not isinstance(confirmed_at, str):
        return False
    try:
        ticked = datetime.strptime(confirmed_at, "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return ticked >= recheck.due_at()

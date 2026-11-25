"""Validated Workspace actions (2026-10-20): every save of an idea, plan, task or event, whether typed into a form, accepted from
an assistant proposal, or done straight away because the owner asked, goes through these checks. Pure apart from the store.

The assistant never writes to the database. It may only return one structured proposal (``advisor.SCHEMA``), which is
normalised here: fields cut to size, statuses and dates checked, and, for an event, the date and time taken from what the
OWNER wrote (resolved in their timezone), never a time the model made up. A proposal becomes a saved item only through
``execute``, with a request key derived from the message, so a retried click or a repeated request returns the same item."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from gambit.workspace import dates
from gambit.workspace.store import IDEA_STATUSES, PLAN_STATUSES, TASK_STATUSES, LimitReached, WorkspaceStore

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
LIMITS = {"title": 160, "description": 4000, "goal": 600, "rationale": 1500, "step": 300, "notes": 2000, "tag": 30}
MAX_STEPS = 20
MAX_TASKS = 12
MAX_CHECKLIST = 30   # smaller steps in one task
MAX_TAGS = 8
_MONTH = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b|\b\d{1,2}(st|nd|rd|th)?\s+(of\s+)?"
                    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}\b", re.I)

# What counts as the owner asking for the action itself (then it is done, not just previewed). Deliberately narrow.
DIRECT = {
    "idea": re.compile(r"\b(save|add|keep|store|note)\b[^.?!]{0,40}\b(as|to|in)\s+(an?\s+|my\s+)?ideas?\b|\bsave (this|that|it) idea\b", re.I),
    "plan": re.compile(r"\b(save|keep|store)\b[^.?!]{0,40}\b(as\s+)?(an?\s+|my\s+|the\s+)?plan\b", re.I),
    "tasks": re.compile(r"\b(create|add|make|turn)\b[^.?!]{0,50}\b(in)?to\s+tasks?\b|\b(create|add|make)\b[^.?!]{0,30}\btasks?\b", re.I),
    "event": re.compile(r"\b(schedule|book|put|add)\b[^.?!]{0,60}\b(calendar|at|on|for|this|next|today|tomorrow)\b", re.I),
}


def clean(value: object, limit: int, *, lines: bool = False) -> str:
    text = _CONTROL.sub(" ", str(value or ""))
    if lines:
        text = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.replace("\r\n", "\n").split("\n"))
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
    else:
        text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _iso_or_blank(value: object) -> str:
    d = dates.parse_date(value)
    return d.isoformat() if d else ""


class Invalid(ValueError):
    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def idea_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    title = clean(data.get("title"), LIMITS["title"])
    if not title:
        errors["title"] = "Give the idea a short title."
    raw_tags = data.get("tags")
    tags_in = raw_tags if isinstance(raw_tags, list) else str(raw_tags or "").split(",")
    tags = list(dict.fromkeys(t for t in (clean(x, LIMITS["tag"]).casefold() for x in tags_in) if t))[:MAX_TAGS]
    status = str(data.get("status") or "exploring")
    if status not in IDEA_STATUSES:
        errors["status"] = "Choose exploring, planned or archived."
    if errors:
        raise Invalid(errors)
    return {"title": title, "description": clean(data.get("description"), LIMITS["description"], lines=True), "tags": tags,
            "status": status}


def _steps(value: object) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").split("\n")
    out = []
    for item in items:
        text = re.sub(r"^\s*(\d{1,2}[.)]|[-*•])\s*", "", clean(item, LIMITS["step"]))
        if text:
            out.append(text)
    return out[:MAX_STEPS]


def plan_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    title = clean(data.get("title"), LIMITS["title"])
    if not title:
        errors["title"] = "Give the plan a short title."
    status = str(data.get("status") or "draft")
    if status not in PLAN_STATUSES:
        errors["status"] = "Choose draft, active, completed or archived."
    target = str(data.get("target_date") or "").strip()
    if target and not dates.parse_date(target):
        errors["target_date"] = "Use a date such as 2026-11-30, or leave it empty."
    if errors:
        raise Invalid(errors)
    return {"title": title, "goal": clean(data.get("goal"), LIMITS["goal"], lines=True),
            "rationale": clean(data.get("rationale"), LIMITS["rationale"], lines=True), "steps": _steps(data.get("steps")),
            "target_date": _iso_or_blank(target), "status": status}


def task_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    title = clean(data.get("title"), LIMITS["title"])
    if not title:
        errors["title"] = "Give the task a short title."
    status = str(data.get("status") or "todo")
    if status not in TASK_STATUSES:
        errors["status"] = "Choose to do, in progress or done."
    due = str(data.get("due_date") or "").strip()
    if due and not dates.parse_date(due):
        errors["due_date"] = "Use a date such as 2026-11-30, or leave it empty."
    minutes: int | None = None
    raw = str(data.get("minutes") or "").strip()
    if raw and raw != "0":
        if not raw.isdigit() or not 5 <= int(raw) <= 1440:
            errors["minutes"] = "Use a number of minutes from 5 to 1440, or leave it empty."
        else:
            minutes = int(raw)
    if errors:
        raise Invalid(errors)
    fields = {"title": title, "description": clean(data.get("description"), LIMITS["description"], lines=True), "status": status,
              "due_date": _iso_or_blank(due), "minutes": minutes}
    if "checklist" in data:
        fields["checklist"] = checklist_items(data.get("checklist"))
    return fields


def checklist_items(raw: object) -> list[dict[str, Any]]:
    """A task's smaller steps: [{"text", "done"}], from a list of those, a list of strings, or lines of text. Empty steps are
    dropped; each is cut to a step's length; at most MAX_CHECKLIST."""
    if isinstance(raw, str):
        raw = raw.splitlines()
    out: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        text = clean(item.get("text") if isinstance(item, Mapping) else item, LIMITS["step"])
        if text:
            out.append({"text": text, "done": bool(item.get("done")) if isinstance(item, Mapping) else False})
    return out[:MAX_CHECKLIST]


def checklist_change(checklist: list[dict[str, Any]], op: str, data: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One change to a task's smaller steps: add (text; several lines add several), toggle, remove, up or down (index),
    rename (index, text). An index that is not there is refused."""
    items = [dict(i) for i in checklist_items(checklist)]
    if op == "add":
        new = checklist_items(str(data.get("text") or ""))
        if not new:
            raise Invalid({"text": "Write the step first."})
        if len(items) + len(new) > MAX_CHECKLIST:
            raise Invalid({"text": f"A task holds up to {MAX_CHECKLIST} smaller steps."})
        return items + new
    raw = str(data.get("index", ""))
    if not raw.isdigit() or int(raw) >= len(items):
        raise Invalid({"index": "That step is no longer there. Reload the page."})
    i = int(raw)
    expect = data.get("expect")
    if expect is not None and clean(expect, LIMITS["step"]) != items[i]["text"]:   # the list changed since the page was drawn
        raise Invalid({"index": "That step has changed. Reload the page and try again."})
    if op == "toggle":
        items[i]["done"] = not items[i]["done"] if "done" not in data else str(data.get("done")) in ("1", "true", "on")
    elif op == "remove":
        items.pop(i)
    elif op == "rename":
        text = clean(data.get("text"), LIMITS["step"])
        if not text:
            raise Invalid({"text": "A step needs some words."})
        items[i]["text"] = text
    elif op in ("up", "down"):
        j = i - 1 if op == "up" else i + 1
        if 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
    else:
        raise Invalid({"op": "Unknown change."})
    return items


def event_fields(data: Mapping[str, Any], default_tz: str) -> dict[str, Any]:
    errors: dict[str, str] = {}
    title = clean(data.get("title"), LIMITS["title"])
    if not title:
        errors["title"] = "Give the event a short title."
    d = dates.parse_date(data.get("date"))
    if d is None:
        errors["date"] = "Choose the date."
    all_day = str(data.get("all_day") or "").lower() in ("1", "true", "on", "yes")
    start = dates.parse_time(data.get("start_time")) or ""
    end = dates.parse_time(data.get("end_time")) or ""
    if not all_day:
        if not start:
            errors["start_time"] = "Choose a start time, or mark it all day."
        elif end and end <= start:
            errors["end_time"] = "The end time must be after the start time (or leave it empty)."
    else:
        start = end = ""
    tz = dates.valid_zone(data.get("timezone")) or dates.valid_zone(default_tz) or dates.DEFAULT_TZ
    kind = "session" if str(data.get("kind") or "") == "session" else "event"
    if errors:
        raise Invalid(errors)
    return {"title": title, "date": d.isoformat(), "start_time": start, "end_time": end, "all_day": all_day, "timezone": tz,
            "notes": clean(data.get("notes"), LIMITS["notes"], lines=True), "kind": kind}


# ---------------------------------------------------------------- proposals from the assistant

@dataclass(slots=True)
class Proposal:
    type: str                         # idea | plan | tasks | event
    fields: dict[str, Any]            # the normalised values a save would use (still editable by the owner)
    missing: list[str] = field(default_factory=list)   # what the owner must add before it can be saved ("time", "date")
    preview: dict[str, str] = field(default_factory=dict)  # words shown, e.g. the resolved date "Friday, 23 October 2026"
    direct: bool = False              # the owner asked for exactly this, and nothing is missing: done straight away

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "fields": self.fields, "missing": self.missing, "preview": self.preview, "direct": self.direct}


def normalise_proposal(raw: Mapping[str, Any] | None, *, owner_text: str, today: date, tz: str, executes: bool) -> Proposal | None:
    """The model's proposal, checked. None when there is none or nothing usable in it."""
    if not isinstance(raw, Mapping):
        return None
    kind = str(raw.get("type") or "none")
    asked = bool(executes) and kind in DIRECT and bool(DIRECT[kind].search(owner_text))
    try:
        if kind == "idea":
            return Proposal("idea", idea_fields({"title": raw.get("title"), "description": raw.get("description"),
                                                 "tags": raw.get("tags") or []}), direct=asked)
        if kind == "plan":
            fields = plan_fields({"title": raw.get("title"), "goal": raw.get("goal"), "rationale": raw.get("rationale"),
                                  "steps": raw.get("steps") or [], "target_date": _model_date(raw.get("target_date"), owner_text, today)})
            if not fields["steps"] and isinstance(raw.get("tasks"), list):
                fields["steps"] = _steps([t.get("title") for t in raw["tasks"] if isinstance(t, Mapping)])
            return Proposal("plan", fields, direct=asked)
        if kind == "tasks":
            tasks = []
            for item in (raw.get("tasks") or [])[:MAX_TASKS]:
                if not isinstance(item, Mapping):
                    continue
                try:
                    tasks.append(task_fields({"title": item.get("title"), "description": item.get("description"),
                                              "due_date": _model_date(item.get("due_date"), owner_text, today),
                                              "minutes": item.get("minutes") or ""}))
                except Invalid:
                    continue
            if not tasks:
                return None
            return Proposal("tasks", {"tasks": tasks}, direct=asked)
        if kind == "event":
            return _event_proposal(raw.get("event") if isinstance(raw.get("event"), Mapping) else {}, raw, owner_text, today, tz, asked)
    except Invalid:
        return None
    return None


def _model_date(value: object, owner_text: str, today: date) -> str:
    """A date the model put in a field, kept only when the owner named a day: the owner's own words decide."""
    named = dates.resolve_day(owner_text, today)
    if named is not None:
        return named.isoformat()
    if _MONTH.search(owner_text):
        return _iso_or_blank(value)
    return ""


def _event_proposal(event: Mapping[str, Any], raw: Mapping[str, Any], owner_text: str, today: date, tz: str, asked: bool) -> Proposal:
    title = clean(event.get("title") or raw.get("title"), LIMITS["title"]) or "Work session"
    day = _model_date(event.get("date"), owner_text, today)
    times = dates.stated_times(owner_text)   # only what the owner wrote: a precise time is never invented
    all_day = dates.says_all_day(owner_text)
    start = "" if all_day else (times[0] if times else "")
    end = "" if all_day else (times[1] if len(times) > 1 and times[1] > times[0] else "")
    missing = [m for m, ok in (("date", bool(day)), ("time", all_day or bool(start))) if not ok]
    fields = {"title": title, "date": day, "start_time": start, "end_time": end, "all_day": all_day, "timezone": tz,
              "notes": clean(event.get("notes") or raw.get("description"), LIMITS["notes"], lines=True), "kind": "event"}
    preview = {"timezone": tz}
    if day:
        preview["date"] = dates.long_date(date.fromisoformat(day))
    if start:
        preview["time"] = dates.time_words(start) + (f" to {dates.time_words(end)}" if end else "")
    elif all_day:
        preview["time"] = "All day"
    return Proposal("event", fields, missing, preview, direct=asked and not missing)


# ---------------------------------------------------------------- saving

@dataclass(slots=True)
class Saved:
    kind: str                         # idea | plan | tasks | event
    items: list[dict[str, Any]]
    created: bool                     # False: these were already saved by an earlier identical request
    new: int = 0                      # how many items this request added (tasks can be partly new)


def execute(store: WorkspaceStore, owner: str, kind: str, data: Mapping[str, Any], *, request_key: str, default_tz: str,
            links: Mapping[str, Any] | None = None) -> Saved:
    """Validate ``data`` for ``kind`` and save it under ``request_key`` (idempotent). ``links`` are ids from the server
    (conversation, message, idea, plan, task, source), never from the model; another owner's id is refused by the store."""
    links = dict(links or {})
    if kind == "idea":
        fields = idea_fields(data)
        item, created = store.create_idea(owner, request_key, **fields, conversation_id=links.get("conversation_id"),
                                          message_id=links.get("message_id"))
        return Saved("idea", [item], created)
    if kind == "plan":
        fields = plan_fields(data)
        item, created = store.create_plan(owner, request_key, **fields, idea_id=links.get("idea_id"),
                                          conversation_id=links.get("conversation_id"), source_kind=links.get("source_kind", ""),
                                          source_id=links.get("source_id", ""), source_label=links.get("source_label", ""))
        if created and links.get("idea_id"):
            store.update_idea(owner, links["idea_id"], status="planned")
        return Saved("plan", [item], created)
    if kind == "tasks":
        rows = data.get("tasks") if isinstance(data.get("tasks"), list) else [data]
        items, new = [], 0
        for position, row in enumerate(rows[:MAX_TASKS]):
            fields = task_fields(row)
            item, created = store.create_task(owner, f"{request_key}:{position}", **fields, plan_id=links.get("plan_id"),
                                              position=position)
            items.append(item)
            new += created
        return Saved("tasks", items, new > 0, new)
    if kind == "event":
        fields = event_fields(data, default_tz)
        if links.get("task_id"):
            fields["kind"] = "session"
        item, created = store.create_event(owner, request_key, **fields, plan_id=links.get("plan_id"), task_id=links.get("task_id"),
                                           conversation_id=links.get("conversation_id"))
        return Saved("event", [item], created)
    raise Invalid({"kind": "Unknown kind of item."})


__all__ = ["Invalid", "LimitReached", "Proposal", "Saved", "execute", "normalise_proposal", "idea_fields", "plan_fields",
           "task_fields", "event_fields", "clean", "checklist_items", "checklist_change"]

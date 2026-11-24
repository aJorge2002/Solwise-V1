"""Client setup templates: tags, custom fields and the phase checklist, copied onto a client (adds what is missing,
never removes or changes). Every new agency starts with the owner's 5-phase board as ``DEFAULT_NAME``."""

from __future__ import annotations

import re
from typing import Any

from gambit.crm import phases
from gambit.crm.errors import Invalid

DEFAULT_NAME = "AI consulting (5 phases)"

_BOARD = (
    ("free_week", "AI receptionist on missed calls", "Retell AI + call forwarding"),
    ("free_week", "Call summaries by email", "Retell AI"),
    ("free_week", "Review request email blast", "GoHighLevel"),
    ("free_week", "Google profile cleanup", "Google Business Profile"),
    ("free_week", "Day-7 results report", "Google Docs + Loom video"),
    ("get_found", "Website and service pages", "Built with Claude, hosted on Netlify"),
    ("get_found", "Quote request form", "GoHighLevel form, embedded"),
    ("get_found", "Online booking calendar", "GoHighLevel calendar"),
    ("get_found", "Local SEO basics", "Website + Google profile"),
    ("never_lose", "CRM pipeline", "GoHighLevel"),
    ("never_lose", "Instant form auto-reply", "GoHighLevel workflow"),
    ("never_lose", "Missed-call text-back", "GoHighLevel (needs A2P approval)"),
    ("never_lose", "Quote follow-up", "GoHighLevel workflow"),
    ("never_lose", "Appointment reminders", "GoHighLevel"),
    ("never_lose", "Review request after every job", "GoHighLevel"),
    ("ai_calls_chat", "AI receptionist, permanent", "Retell AI"),
    ("ai_calls_chat", "AI chat on the website", "GoHighLevel chat widget, pasted into any site"),
    ("ai_calls_chat", "AI connected to the CRM", "Every call becomes a lead in GoHighLevel"),
    ("ai_calls_chat", "Staff training video", "Loom"),
    ("retainer", "Hosting, kept running", "GoHighLevel, Netlify, Retell AI"),
    ("retainer", "Fix broken workflows", "GoHighLevel"),
    ("retainer", "Update AI answers", "Retell AI"),
    ("retainer", "Monthly results report", "GoHighLevel dashboard"),
    ("retainer", "One improvement a month", "GoHighLevel"),
)

DEFAULT_BODY: dict[str, Any] = {
    "tags": [],
    "fields": [],
    "checklist": [{"phase": phase, "title": title, "tool": tool} for phase, title, tool in _BOARD],
}

_FIELD_TYPES = ("text", "number", "date", "choice", "yes_no")


def clean_body(body: dict[str, Any]) -> dict[str, Any]:
    """The template body in its one stored shape; refuses anything a client could not hold."""
    if not isinstance(body, dict):
        raise Invalid("A template needs tags, fields and a checklist.")
    tags, fields, items = [], [], []
    for tag in body.get("tags", []) or []:
        name = str(tag.get("name", "")).strip()
        if not name:
            raise Invalid("Every tag in a template needs a name.")
        tags.append({"name": name, "color": str(tag.get("color", "")).strip()})
    for field in body.get("fields", []) or []:
        key, label, kind = (str(field.get(k, "")).strip() for k in ("key", "label", "type"))
        choices = [str(c).strip() for c in field.get("choices", []) or [] if str(c).strip()]
        if not key or not label or kind not in _FIELD_TYPES or (kind == "choice" and not choices):
            raise Invalid("Every field in a template needs a key, a label and a type.")
        fields.append({"key": key, "label": label, "type": kind, "choices": choices if kind == "choice" else []})
    for item in body.get("checklist", []) or []:
        phase, title = str(item.get("phase", "")), str(item.get("title", "")).strip()
        if phase not in phases.WORKING or not title:
            raise Invalid("Every checklist item needs one of the five phases and a title.")
        items.append({"phase": phase, "title": title, "tool": str(item.get("tool", "")).strip()})
    return {"tags": tags, "fields": fields, "checklist": items}


def body_from_text(tags: str, fields: str, checklist: dict[str, str]) -> dict[str, Any]:
    """The template edit page's text boxes as a template body. Tags: one per line. Fields: ``Label | type | choice, choice``
    per line. Checklist: per phase, ``Title | tool`` per line. Checked by ``clean_body``."""
    def lines(text: str) -> list[list[str]]:
        return [[part.strip() for part in line.split("|")] for line in (text or "").splitlines() if line.strip()]

    body: dict[str, Any] = {"tags": [{"name": parts[0]} for parts in lines(tags)], "fields": [], "checklist": []}
    for parts in lines(fields):
        label, kind = parts[0], (parts[1].lower().replace(" ", "_") if len(parts) > 1 and parts[1] else "text")
        choices = [c.strip() for c in parts[2].split(",") if c.strip()] if len(parts) > 2 else []
        key = re.sub(r"[^a-z0-9_]+", "_", label.lower()).strip("_")
        body["fields"].append({"key": key, "label": label, "type": kind, "choices": choices})
    for phase in phases.WORKING:
        for parts in lines(checklist.get(phase, "")):
            body["checklist"].append({"phase": phase, "title": parts[0], "tool": " | ".join(parts[1:]).strip()})
    return clean_body(body)


def body_to_text(body: dict[str, Any]) -> dict[str, Any]:
    """The other way round, to fill the edit page's text boxes."""
    return {
        "tags": "\n".join(t["name"] for t in body.get("tags", [])),
        "fields": "\n".join(" | ".join([f["label"], f["type"], *([", ".join(f["choices"])] if f.get("choices") else [])])
                            for f in body.get("fields", [])),
        "checklist": {phase: "\n".join(i["title"] + (f" | {i['tool']}" if i.get("tool") else "")
                                       for i in body.get("checklist", []) if i["phase"] == phase)
                      for phase in phases.WORKING},
    }

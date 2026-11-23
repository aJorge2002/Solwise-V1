"""Client setup templates: tags, custom fields and the phase checklist, copied onto a client (adds what is missing,
never removes or changes). Every new agency starts with the owner's 5-phase board as ``DEFAULT_NAME``."""

from __future__ import annotations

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

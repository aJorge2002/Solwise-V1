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
# 2026-12-09: a stored time stamp ("2026-12-09T21:12:19+00:00") is its day too; before, it showed as typed
_STAMP_TAIL = r"(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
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
        m = re.fullmatch(_ISO + _STAMP_TAIL, str(value or "").strip())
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


# 2026-12-09 (app refinement): the activity log's action keys and actors in plain words. Words only, same records.
ACTION_WORDS = {
    "client.create": "Client added", "client.update": "Client edited", "client.set_phase": "Client stage changed",
    "client.archive": "Client archived", "client.delete": "Client deleted", "checklist.update": "Setup checklist",
    "contact.create": "Customer added", "contact.update": "Customer edited", "contact.archive": "Customer archived",
    "contact.delete": "Customer deleted", "contact.bulk_update": "Customers changed together",
    "contact.import": "List brought in", "contact.export": "Customers exported", "tag.create": "Tag added",
    "tag.update": "Tag edited", "tag.delete": "Tag deleted", "tag.assign": "Tags changed", "field.create": "Field added",
    "field.update": "Field edited", "field.delete": "Field deleted", "field.set_value": "Field filled in",
    "note.create": "Note added", "consent.record": "Consent recorded", "template.create": "Template saved",
    "template.apply": "Template applied", "member.manage": "Team changed", "agent.manage": "Agent changed",
    "approval.decide": "Approval decided", "message.send": "Message", "message.read": "Messages",
    "messaging.setup": "Messaging setup", "capture.setup": "Forms and booking setup",
    "appointment.update": "Appointment", "pipeline.update": "Deal", "workflow.manage": "Automation edited",
    "workflow.enroll": "Automation started", "billing.manage": "Billing", "brand.manage": "Brand",
    "draft.decide": "Draft decided", "member.add": "Team member added", "member.join": "Team member joined",
    "member.remove": "Team member removed", "member.limit": "Team member limit",
}


def action_words(key: Any) -> str:
    """An activity action key in words ("pipeline.update" -> "Deal"); an unknown key as written."""
    text = str(key or "")
    return ACTION_WORDS.get(text, text)


def actor_kind(actor: Any) -> tuple[str, str]:
    """(label, css kind) for who made a change, read from the stored actor only: a person signed in, a registered
    agent, Solwise's own automatic jobs, or the Solwise admin. Never guessed: anything else is ("", "")."""
    prefix = str(actor or "").split(":", 1)[0]
    return {"user": ("Person", "person"), "agent": ("Agent", "agent"), "system": ("Automatic", "auto"),
            "admin": ("Solwise admin", "auto")}.get(prefix, ("", ""))


# Permissions describe what an agent may do, activity labels describe what already happened.
AGENT_PERMISSIONS = {
    "client.create": "Add clients", "client.update": "Edit clients", "client.set_phase": "Change client stages",
    "client.archive": "Archive clients", "checklist.update": "Update checklists", "contact.create": "Add customers",
    "contact.update": "Edit customers", "contact.archive": "Archive customers",
    "contact.bulk_update": "Edit several customers at once", "contact.import": "Import customers",
    "tag.create": "Add tags", "tag.update": "Edit tags", "tag.delete": "Delete tags", "tag.assign": "Assign tags",
    "field.create": "Add fields", "field.update": "Edit fields", "field.delete": "Delete fields",
    "field.set_value": "Fill in fields", "note.create": "Add notes", "consent.record": "Record consent",
    "template.create": "Create templates", "template.apply": "Apply templates", "activity.read": "View activity",
    "message.send": "Send messages", "message.read": "Read messages", "appointment.update": "Update appointments",
    "pipeline.update": "Update deals", "workflow.enroll": "Start automations",
}

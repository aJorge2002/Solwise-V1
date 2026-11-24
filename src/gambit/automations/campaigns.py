"""Email a list (2026-11-24, part F): one email to everyone with a tag. A send is a "list" automation named
"Email: <subject>" with one email step, started for the tag with ``workflows.enroll_list``, so the usual consent,
unsubscribe, quiet hour and agent approval rules apply and ``engine.run_due`` does the sending.

The page's own sends are found by their shape (a list automation named "Email: ..." with exactly one email step); there
is no column for it."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from gambit.automations import workflows
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid
from gambit.crm.service import CrmService, Principal

PREFIX = "Email: "
PLACEHOLDERS = ("{first_name}", "{business}", "{booking_link}", "{review_link}")

# Can get email: an email address, the latest email consent is not "opted out", and the address is not undeliverable.
# The same reads as ``MessagingService.send_problem`` for email, without the client's readiness (domain, postal address),
# which applies to every contact alike.
_CAN_EMAIL = ("COALESCE(k.email, '') != '' AND COALESCE((SELECT c.status FROM consents c WHERE c.contact_id = k.id AND "
              "c.channel = 'email' ORDER BY c.id DESC LIMIT 1), '') != 'opted_out' AND NOT EXISTS (SELECT 1 FROM "
              "undeliverable u WHERE u.agency_id = ? AND u.channel = 'email' AND u.address = k.email)")


def audiences(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
    """Every tag of the client (A to Z) with how many contacts have it and how many of them can get email
    (archived contacts left out, as ``enroll_list`` leaves them out)."""
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        crm._client(conn, p, client_id)
        rows = conn.execute(
            f"SELECT t.id, t.name, COUNT(k.id) AS tagged, COALESCE(SUM(CASE WHEN k.id IS NOT NULL AND {_CAN_EMAIL} "
            "THEN 1 ELSE 0 END), 0) AS can_email FROM tags t LEFT JOIN contact_tags ct ON ct.tag_id = t.id LEFT JOIN "
            "contacts k ON k.id = ct.contact_id AND k.client_id = t.client_id AND k.archived_at = '' WHERE t.client_id = ? "
            "GROUP BY t.id ORDER BY lower(t.name), t.id", (agency_id, client_id)).fetchall()
        return [dict(r) for r in rows]
    return crm._read(actor, agency_id, go, client_id=client_id)


def send(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, subject: str, body: str,
         tag_id: int | None) -> dict[str, int]:
    """Make the list automation (on) and start it for everyone with the tag. Nothing is made when no one with the tag
    can get email."""
    subject, body = (subject or "").strip(), (body or "").strip()
    if not subject:
        raise Invalid("Write a subject.")
    if not body:
        raise Invalid("Write a message.")
    found = next((a for a in audiences(crm, actor, agency_id, client_id) if tag_id is not None and a["id"] == tag_id), None)
    if found is None:
        raise Invalid("Pick a tag.")
    if not found["can_email"]:
        raise Invalid("No one with that tag can get email.")
    wf = workflows.add_workflow(crm, actor, agency_id, client_id, name=PREFIX + subject, trigger="list",
                                steps=[{"type": "email", "subject": subject, "body": body}], active=True)
    entered = workflows.enroll_list(crm, actor, agency_id, client_id, wf, tag_id=tag_id)
    return {"workflow_id": wf, "entered": int(entered), "can_email": int(found["can_email"])}


def _date(stamp: str) -> str:
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return f"{moment:%b} {moment.day}, {moment.year}"


def past_sends(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
    """The page's sends, newest first, with how many entered, are done, and had their email skipped."""
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT w.id, w.name, w.steps, w.created_at, COUNT(r.id) AS entered, COALESCE(SUM(r.status = 'done'), 0) AS done, "
            "COALESCE(SUM(r.note LIKE '%skipped%'), 0) AS skipped FROM workflows w LEFT JOIN workflow_runs r ON "
            "r.workflow_id = w.id WHERE w.client_id = ? AND w.trigger = 'list' AND substr(w.name, 1, ?) = ? "
            "GROUP BY w.id ORDER BY w.id DESC", (client_id, len(PREFIX), PREFIX)).fetchall()
        out = []
        for r in rows:
            steps = json.loads(r["steps"])
            if len(steps) != 1 or steps[0].get("type") != "email":
                continue
            out.append({"id": r["id"], "subject": steps[0].get("subject", ""), "date": _date(r["created_at"]),
                        "entered": r["entered"], "done": r["done"], "skipped": r["skipped"]})
        return out
    return crm._read(actor, agency_id, go, client_id=client_id)

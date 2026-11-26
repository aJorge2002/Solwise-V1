"""Email a list (2026-11-24, part F): one email to everyone with a tag. A send is a "list" automation named
"Email: <subject>" with one email step, started for the tag with ``workflows.enroll_list``, so the usual consent,
unsubscribe, quiet hour and agent approval rules apply and ``engine.run_due`` does the sending.

The page's own sends are found by their shape (a list automation named "Email: ..." with exactly one email step); there
is no column for it."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from gambit.automations import workflows
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import CrmService, Principal

PREFIX = "Email: "
PLACEHOLDERS = ("{first_name}", "{business}", "{booking_link}", "{review_link}")
REPEAT_MINUTES = 10
REPEATED = (f"You already sent this email to that tag in the last {REPEAT_MINUTES} minutes. It is going out now, so it "
            "was not sent again.")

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
    if _sent_lately(crm, actor, agency_id, client_id, subject, body, int(tag_id or 0)):
        raise Invalid(REPEATED)
    wf = workflows.add_workflow(crm, actor, agency_id, client_id, name=PREFIX + subject, trigger="list",
                                steps=[{"type": "email", "subject": subject, "body": body}], active=True)
    entered = workflows.enroll_list(crm, actor, agency_id, client_id, wf, tag_id=tag_id)
    return {"workflow_id": wf, "entered": int(entered), "can_email": int(found["can_email"])}


def _moment(stamp: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat((stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.replace(tzinfo=None) - (moment.utcoffset() or timedelta(0))


def _sent_lately(crm: CrmService, actor: Actor, agency_id: int, client_id: int, subject: str, body: str,
                 tag_id: int) -> bool:
    """2026-11-24 review (a double click sends twice): a send of the same subject and message in the last 10 minutes
    that reached anyone who has this tag now. No column records a send's tag, so its runs' contacts stand in for it."""
    def go(conn: sqlite3.Connection, p: Principal) -> bool:
        now = _moment(crm._now())
        rows = conn.execute("SELECT id, steps, created_at FROM workflows WHERE client_id = ? AND trigger = 'list' AND "
                            "substr(name, 1, ?) = ? ORDER BY id DESC LIMIT 50", (client_id, len(PREFIX), PREFIX)).fetchall()
        for row in rows:
            made = _moment(row["created_at"])
            if now is None or made is None or now - made > timedelta(minutes=REPEAT_MINUTES):
                continue
            steps = json.loads(row["steps"])
            if len(steps) != 1 or steps[0].get("type") != "email":
                continue
            if (steps[0].get("subject"), steps[0].get("body")) != (subject[:200], body[:20000]):
                continue
            if conn.execute("SELECT 1 FROM workflow_runs r JOIN contact_tags t ON t.contact_id = r.contact_id WHERE "
                            "r.workflow_id = ? AND t.tag_id = ? LIMIT 1", (row["id"], tag_id)).fetchone():
                return True
        return False
    return bool(crm._read(actor, agency_id, go, client_id=client_id))


def _date(stamp: str) -> str:
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return f"{moment:%b} {moment.day}, {moment.year}"


def past_sends(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
    """The page's sends, newest first, with how many entered, are done, and had their email skipped."""
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        now = _moment(crm._now())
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
            state, waiting = _state(conn, r["id"], now)
            out.append({"id": r["id"], "subject": steps[0].get("subject", ""), "date": _date(r["created_at"]),
                        "entered": r["entered"], "done": r["done"], "skipped": r["skipped"], "state": state,
                        "waiting": waiting})
        return out
    return crm._read(actor, agency_id, go, client_id=client_id)


# 3c review I4: by key range, so the outbox_key index is used (see engine.run_key_range)
RUN_ROWS_SQL = "SELECT status, send_after FROM outbox WHERE idempotency_key >= ? AND idempotency_key < ? AND kind = 'message'"


def _run_rows(conn: sqlite3.Connection, run_id: int) -> list[sqlite3.Row]:
    from gambit.automations import engine
    return conn.execute(RUN_ROWS_SQL, engine.run_key_range(run_id)).fetchall()


def _queued(conn: sqlite3.Connection, workflow_id: int) -> list[sqlite3.Row]:
    """The send's email rows still waiting in the outbox (keys ``wf:<run>:...``)."""
    runs = conn.execute("SELECT id FROM workflow_runs WHERE workflow_id = ?", (workflow_id,)).fetchall()
    return [row for run in runs for row in _run_rows(conn, run["id"]) if row["status"] == "queued"]


def _state(conn: sqlite3.Connection, workflow_id: int, now: datetime | None) -> tuple[str, bool]:
    """3c (spec 8.12): "Waiting for the morning" when a waiting email is held 60 seconds or more; "Sending" while a
    run is active or an email waits; else "Done". The second value is true while any part waits (Stop sending)."""
    queued = _queued(conn, workflow_id)
    active = conn.execute("SELECT 1 FROM workflow_runs WHERE workflow_id = ? AND status = 'active' LIMIT 1",
                          (workflow_id,)).fetchone()
    held = now is not None and any((_moment(q["send_after"]) or now) - now >= timedelta(seconds=60) for q in queued)
    if held:
        return "Waiting for the morning", True
    if queued or active:
        return "Sending", True
    return "Done", False


def _page_send(conn: sqlite3.Connection, client_id: int, workflow_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT id, name, steps FROM workflows WHERE id = ? AND client_id = ? AND trigger = 'list'",
                       (workflow_id, client_id)).fetchone()
    steps = json.loads(row["steps"]) if row else []
    if row is None or not row["name"].startswith(PREFIX) or len(steps) != 1 or steps[0].get("type") != "email":
        raise NotFound()
    return row


def stop(crm: CrmService, actor: Actor, agency_id: int, client_id: int, workflow_id: int) -> dict[str, int]:
    """3c (spec 10): "Stop sending". Turns the page send off, stops its active runs and cancels its emails still
    waiting. ``stopped`` = emails cancelled plus runs stopped before their email was queued; ``gone`` = runs whose email
    is being sent or was sent."""
    from gambit.automations import engine

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> dict[str, int]:
        _page_send(conn, client_id, workflow_id)
        now = crm._now()
        stopped = gone = 0
        for run in conn.execute("SELECT id, status FROM workflow_runs WHERE workflow_id = ?", (workflow_id,)).fetchall():
            statuses = {r["status"] for r in _run_rows(conn, run["id"])}
            if statuses & {"sending", "sent"}:
                gone += 1
            dropped = len(engine._drop_queued(conn, run["id"], "stopped by a member"))
            stopped += dropped
            if not statuses and run["status"] == "active":
                stopped += 1
        conn.execute("UPDATE workflow_runs SET status = 'stopped', note = 'automation turned off', finished_at = ? "
                     "WHERE workflow_id = ? AND status = 'active'", (now, workflow_id))
        conn.execute("UPDATE workflows SET active = 0, updated_at = ? WHERE id = ?", (now, workflow_id))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="workflow.manage",
                 target_type="workflow", target_id=workflow_id, summary="Stopped sending")
        return {"stopped": stopped, "gone": gone}
    return crm._run(actor, agency_id, "workflow.manage", client_id=client_id, apply=go)

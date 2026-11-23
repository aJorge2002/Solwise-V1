"""Running automations (project 5). The messaging worker calls ``run_due`` every few seconds; each due run goes through
its steps until it has to wait or ends. Sending only queues messages through the messaging service with the same checks
as everything else (consent, STOP, undeliverable, readiness; automatic, so quiet hours apply); a step that may not send
is skipped and noted, and the run goes on. Nothing here calls the network.

Triggers come from the other areas through their hook lists: a form sent, an appointment booked, done or missed, a call
missed, a deal moved or won."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any

from gambit.automations import pipelines, workflows
from gambit.capture import availability
from gambit.capture import booking as booking_mod
from gambit.capture import forms as forms_mod
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid
from gambit.crm.service import Principal

log = logging.getLogger(__name__)
SYSTEM = Actor("system", "automation")   # type: ignore[arg-type]
BATCH = 50


def _naive(text: str) -> datetime:
    return booking_mod._naive(text)


def _stamp(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()


def run_due(msg: Any, *, limit: int = BATCH) -> int:
    now = _stamp(_naive(msg.now()))
    with msg.crm._reading() as conn:
        due = [r[0] for r in conn.execute("SELECT id FROM workflow_runs WHERE status = 'active' AND next_at <= ? "
                                          "ORDER BY next_at, id LIMIT ?", (now, limit))]
    for run_id in due:
        try:
            _advance(msg, run_id)
        except Exception:   # noqa: BLE001 - one broken run must not stop the others
            log.exception("Automation run %s failed", run_id)
            with msg.crm.transaction() as conn:
                conn.execute("UPDATE workflow_runs SET status = 'stopped', note = 'stopped after an error', finished_at = ? "
                             "WHERE id = ?", (now, run_id))
    return len(due)


def _context(msg: Any, conn: sqlite3.Connection, run: sqlite3.Row) -> dict[str, str]:
    contact = conn.execute("SELECT * FROM contacts WHERE id = ?", (run["contact_id"],)).fetchone()
    client = conn.execute("SELECT * FROM client_accounts WHERE id = ?", (run["client_id"],)).fetchone()
    review = conn.execute("SELECT review_link, message FROM review_settings WHERE client_id = ?", (run["client_id"],)).fetchone()
    has_booking = conn.execute("SELECT 1 FROM booking_types WHERE client_id = ? AND active = 1", (run["client_id"],)).fetchone()
    values = {"first_name": (contact["first_name"] or "there") if contact["first_name"] != "Website visitor" else "there",
              "business": client["name"], "review_link": review["review_link"] if review else "",
              "booking_link": msg.url(f"/b/{client['slug']}") if has_booking and client["slug"] else "",
              "appointment_time": "", "appointment_type": "appointment"}
    if run["appointment_id"]:
        appt = conn.execute("SELECT * FROM appointments WHERE id = ?", (run["appointment_id"],)).fetchone()
        if appt is not None:
            start = _naive(appt["start_utc"])
            local = availability.to_local(start, client["timezone"])
            values["appointment_time"] = f"{local:%a %b} {local.day} at {availability.local_label(start, client['timezone'])}"
            values["appointment_type"] = appt["title"].lower()
    return values


def _render(text: str, values: dict[str, str]) -> str:
    out = text
    for key, value in values.items():
        out = out.replace("{" + key + "}", value)
    return out.strip()


def _send(msg: Any, conn: sqlite3.Connection, run: sqlite3.Row, step_index: int, channel: str, body: str,
          subject: str = "") -> str:
    """'' when queued, else why it was skipped."""
    principal = Principal(SYSTEM, run["agency_id"], frozenset(), "system", None)
    contact = conn.execute("SELECT * FROM contacts WHERE id = ?", (run["contact_id"],)).fetchone()
    ever = msg._reply_state(conn, run["client_id"], run["contact_id"], channel)[0]
    problem = msg.send_problem(conn, run["agency_id"], run["client_id"], contact, channel, is_reply=ever)
    if problem:
        return f"{'text' if channel == 'sms' else 'email'} skipped: {problem}"
    try:
        msg._queue(conn, uuid.uuid4().hex, principal, run["client_id"], run["contact_id"], channel, body, subject, True, ever,
                   f"wf:{run['id']}:{step_index}:{channel}")
    except Invalid as error:
        return f"{'text' if channel == 'sms' else 'email'} skipped: {error}"
    return ""


def _replied(conn: sqlite3.Connection, run: sqlite3.Row) -> bool:
    """The customer wrote back (a text, an email or a chat message) since the run started."""
    started = _naive(run["started_at"])
    inbound = conn.execute("SELECT 1 FROM messages m JOIN conversations v ON v.id = m.conversation_id WHERE v.client_id = ? AND "
                           "v.contact_id = ? AND m.direction = 'in' AND m.at > ?",
                           (run["client_id"], run["contact_id"], _stamp(started))).fetchone()
    chats = conn.execute("SELECT 1 FROM chat_messages c JOIN conversations v ON v.id = c.conversation_id WHERE v.client_id = ? "
                         "AND v.contact_id = ? AND c.direction = 'in' AND c.at > ?",
                         (run["client_id"], run["contact_id"], _stamp(started))).fetchone()
    return bool(inbound or chats)


def _advance(msg: Any, run_id: int) -> None:
    now = _naive(msg.now())
    with msg.crm.transaction() as conn:
        run = conn.execute("SELECT r.*, w.steps, w.active FROM workflow_runs r JOIN workflows w ON w.id = r.workflow_id "
                           "WHERE r.id = ?", (run_id,)).fetchone()
        if run is None or run["status"] != "active":
            return
        notes = [n for n in run["note"].split("; ") if n]

        def finish(status: str, note: str = "") -> None:
            if note:
                notes.append(note)
            conn.execute("UPDATE workflow_runs SET status = ?, note = ?, finished_at = ? WHERE id = ?",
                         (status, "; ".join(notes)[-500:], _stamp(now), run_id))

        if not run["active"]:
            finish("stopped", "automation turned off")
            return
        appt = None
        if run["appointment_id"]:
            appt = conn.execute("SELECT * FROM appointments WHERE id = ?", (run["appointment_id"],)).fetchone()
            if appt is None or appt["status"] == "cancelled":
                finish("stopped", "appointment cancelled")
                return
        steps = json.loads(run["steps"])
        values = _context(msg, conn, run)
        i = run["step"]
        while i < len(steps):
            step = steps[i]
            kind = step["type"]
            if kind == "wait":
                wake = now + timedelta(seconds=int(step["amount"]) * workflows.UNITS[step["unit"]])
                conn.execute("UPDATE workflow_runs SET step = ?, next_at = ?, note = ? WHERE id = ?",
                             (i + 1, _stamp(wake), "; ".join(notes)[-500:], run_id))
                return
            if kind == "before_appointment":
                if appt is None:
                    notes.append("no appointment for this reminder")
                    i += 2
                    continue
                wake = _naive(appt["start_utc"]) - timedelta(hours=int(step["hours"]))
                if wake > now:   # the step stays here: a moved appointment is measured again when the run wakes
                    conn.execute("UPDATE workflow_runs SET step = ?, next_at = ?, note = ? WHERE id = ?",
                                 (i, _stamp(wake), "; ".join(notes)[-500:], run_id))
                    return
                if wake <= _naive(run["started_at"]) or now >= _naive(appt["start_utc"]):
                    i += 2   # booked too late for this reminder, or the appointment has begun: skip the reminder itself
                    continue
            elif kind in ("text", "email"):
                note = _send(msg, conn, run, i, "sms" if kind == "text" else "email", _render(step["body"], values),
                             _render(step.get("subject", ""), values))
                if note:
                    notes.append(note)
            elif kind == "review":
                review = conn.execute("SELECT review_link, message FROM review_settings WHERE client_id = ?",
                                      (run["client_id"],)).fetchone()
                if review is None or not review["review_link"]:
                    notes.append("review skipped: no review link set for this client")
                else:
                    text = _render(review["message"] or workflows.DEFAULT_REVIEW, values)
                    if review["review_link"] not in text:
                        text += " " + review["review_link"]
                    note = _send(msg, conn, run, i, "sms", text + " Reply STOP to opt out.")
                    if note:
                        email_note = _send(msg, conn, run, i, "email", text, f"How did we do, {values['first_name']}?")
                        if email_note:
                            notes.append("review skipped: " + email_note.split(": ", 1)[-1])
            elif kind in ("tag_add", "tag_remove"):
                if conn.execute("SELECT 1 FROM tags WHERE id = ? AND client_id = ?", (step["tag_id"], run["client_id"])).fetchone():
                    if kind == "tag_add":
                        conn.execute("INSERT OR IGNORE INTO contact_tags (contact_id, tag_id) VALUES (?, ?)",
                                     (run["contact_id"], step["tag_id"]))
                    else:
                        conn.execute("DELETE FROM contact_tags WHERE contact_id = ? AND tag_id = ?",
                                     (run["contact_id"], step["tag_id"]))
            elif kind == "move_stage":
                stage = conn.execute("SELECT * FROM pipeline_stages WHERE id = ? AND client_id = ?",
                                     (step["stage_id"], run["client_id"])).fetchone()
                deal = conn.execute("SELECT * FROM opportunities WHERE id = ?", (run["opportunity_id"],)).fetchone() \
                    if run["opportunity_id"] else conn.execute(
                        "SELECT * FROM opportunities WHERE contact_id = ? AND status = 'open' AND pipeline_id = ? ORDER BY id "
                        "DESC LIMIT 1", (run["contact_id"], stage["pipeline_id"] if stage else 0)).fetchone()
                if stage is None or deal is None:
                    notes.append("move skipped: no open deal")
                else:
                    conn.execute("UPDATE opportunities SET stage_id = ?, status = ?, updated_at = ?, closed_at = ? WHERE id = ?",
                                 (stage["id"], stage["kind"], _stamp(now), _stamp(now) if stage["kind"] != "open" else "",
                                  deal["id"]))
            elif kind == "stop_if_replied":
                if _replied(conn, run):
                    finish("stopped", "they replied")
                    return
            i += 1
        conn.execute("UPDATE workflow_runs SET step = ? WHERE id = ?", (i, run_id))
        finish("done")


# ------------------------------------------------------------------ triggers from the other areas
def _on_form(cap: Any, submission_id: int) -> None:
    with cap.crm._reading() as conn:
        row = conn.execute("SELECT client_id, contact_id, form_id FROM form_submissions WHERE id = ?", (submission_id,)).fetchone()
    if row:
        workflows.trigger(cap.crm, row["client_id"], "form", contact_id=row["contact_id"], ref=row["form_id"])


def _on_booked(cap: Any, appointment_id: int) -> None:
    with cap.crm._reading() as conn:
        row = conn.execute("SELECT client_id, contact_id FROM appointments WHERE id = ?", (appointment_id,)).fetchone()
    if row:
        workflows.trigger(cap.crm, row["client_id"], "booked", contact_id=row["contact_id"], appointment_id=appointment_id)


def _on_status(cap: Any, appointment_id: int, old: str, new: str) -> None:
    if new == "cancelled":   # its reminders end now, so a new booking can start its own
        with cap.crm.transaction() as conn:
            conn.execute("UPDATE workflow_runs SET status = 'stopped', note = 'appointment cancelled', finished_at = ? WHERE "
                         "appointment_id = ? AND status = 'active'", (_stamp(_naive(cap.crm.store.clock())), appointment_id))
        return
    event = {"completed": "completed", "no_show": "no_show"}.get(new)
    if event:
        with cap.crm._reading() as conn:
            row = conn.execute("SELECT client_id, contact_id FROM appointments WHERE id = ?", (appointment_id,)).fetchone()
        if row:
            workflows.trigger(cap.crm, row["client_id"], event, contact_id=row["contact_id"], appointment_id=appointment_id)


def _on_move(crm: Any, client_id: int, deal_id: int, contact_id: int, stage_id: int, kind: str) -> None:
    workflows.trigger(crm, client_id, "stage", contact_id=contact_id, ref=stage_id, opportunity_id=deal_id)
    if kind == "won":
        workflows.trigger(crm, client_id, "deal_won", contact_id=contact_id, opportunity_id=deal_id)


def _on_missed_call(crm: Any, client_id: int, contact_id: int) -> None:
    workflows.trigger(crm, client_id, "missed_call", contact_id=contact_id)


def register() -> None:
    from gambit.messaging import calls
    for hooks, fn in ((forms_mod.SUBMIT_HOOKS, _on_form), (booking_mod.BOOKED_HOOKS, _on_booked),
                      (booking_mod.STATUS_HOOKS, _on_status), (pipelines.MOVE_HOOKS, _on_move),
                      (calls.MISSED_HOOKS, _on_missed_call)):
        if fn not in hooks:
            hooks.append(fn)


register()

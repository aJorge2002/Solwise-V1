"""Running automations (project 5). The messaging worker calls ``run_due`` every few seconds; each due run goes through
its steps until it has to wait or ends. Sending only queues messages through the messaging service with the same checks
as everything else (consent, STOP, undeliverable, readiness; automatic, so quiet hours apply); a step that may not send
is skipped and noted, and the run goes on. Nothing here calls the network ("Send to another app" only adds a row that
the worker sends later through ``hooks.deliver_due``).

Triggers come from the other areas through their hook lists: a form sent, an appointment booked, done or missed, a call
missed, a deal moved or won."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any

from gambit.automations import hooks, pipelines, workflows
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
        # 2026-11-24 (agents): a run waiting on its agent's job is never due here (the worker moves it on)
        from gambit.automations import agents
        rows = conn.execute("SELECT id, agency_id FROM workflow_runs r WHERE status = 'active' AND next_at <= ? AND NOT EXISTS "
                            f"(SELECT 1 FROM agent_jobs j WHERE j.run_id = r.id AND j.status IN {agents.OPEN}) "
                            "ORDER BY next_at, id", (now,)).fetchall()
    # 2026-11-23: a suspended agency's runs wait (they resume when it is unsuspended) and never crowd out the others
    active: dict[int, bool] = {}
    due = [r["id"] for r in rows if active.setdefault(r["agency_id"], msg.crm.agency_active(r["agency_id"]))][:limit]
    for run_id in due:
        try:
            _advance(msg, run_id)
        except Exception:   # noqa: BLE001 - one broken run must not stop the others
            log.exception("Automation run %s failed", run_id)
            with msg.crm.transaction() as conn:
                conn.execute("UPDATE workflow_runs SET status = 'stopped', note = 'stopped after an error', finished_at = ? "
                             "WHERE id = ?", (now, run_id))
    return len(due)


def _public_url(msg: Any, conn: sqlite3.Connection, agency_id: int, path: str) -> str:
    """2026-11-24 review (white label): links customers get use the agency's connected domain when it has one."""
    row = conn.execute("SELECT host FROM agency_domains WHERE agency_id = ? AND status = 'connected' ORDER BY id LIMIT 1",
                       (agency_id,)).fetchone()
    return f"https://{row[0]}{path}" if row else msg.url(path)


def _context(msg: Any, conn: sqlite3.Connection, run: sqlite3.Row) -> dict[str, str]:
    contact = conn.execute("SELECT * FROM contacts WHERE id = ?", (run["contact_id"],)).fetchone()
    client = conn.execute("SELECT * FROM client_accounts WHERE id = ?", (run["client_id"],)).fetchone()
    review = conn.execute("SELECT review_link, message FROM review_settings WHERE client_id = ?", (run["client_id"],)).fetchone()
    has_booking = conn.execute("SELECT 1 FROM booking_types WHERE client_id = ? AND active = 1", (run["client_id"],)).fetchone()
    values = {"first_name": (contact["first_name"] or "there") if contact["first_name"] != "Website visitor" else "there",
              "business": client["name"], "review_link": review["review_link"] if review else "",
              "booking_link": _public_url(msg, conn, run["agency_id"], f"/b/{client['slug']}")
              if has_booking and client["slug"] else "",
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
          subject: str = "", appt: sqlite3.Row | None = None, turn: int = 0) -> str:
    """'' when queued, else why it was skipped."""
    principal = Principal(SYSTEM, run["agency_id"], frozenset(), "system", None)
    contact = conn.execute("SELECT * FROM contacts WHERE id = ?", (run["contact_id"],)).fetchone()
    ever = msg._reply_state(conn, run["client_id"], run["contact_id"], channel)[0]
    problem = msg.send_problem(conn, run["agency_id"], run["client_id"], contact, channel, is_reply=ever)
    if problem:
        return f"{'text' if channel == 'sms' else 'email'} skipped: {problem}"
    try:
        msg._queue(conn, uuid.uuid4().hex, principal, run["client_id"], run["contact_id"], channel, body, subject, True, ever,
                   f"wf:{run['id']}:{step_index}:{channel}"
                   # a reminder dropped when the appointment moved is sent again for the new time
                   + (f":{appt['start_utc']}" if appt is not None else "")
                   + (f":t{turn}" if turn > 0 else ""))   # agent skills: each reply turn is its own message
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


def _booked(conn: sqlite3.Connection, run: sqlite3.Row) -> bool:
    """An appointment for this contact at this client made since the run started and not cancelled (the run's own
    appointment, for an automation started by a booking, does not count)."""
    started = _naive(run["started_at"])
    rows = conn.execute("SELECT created_at FROM appointments WHERE client_id = ? AND contact_id = ? AND status != 'cancelled' "
                        "AND id IS NOT ?", (run["client_id"], run["contact_id"], run["appointment_id"])).fetchall()
    return any(_naive(r["created_at"]) >= started for r in rows)


def _reminder_skip(steps: list[dict[str, Any]], i: int) -> int:
    """How far a "before the appointment" step that cannot wait moves on: past the reminder it leads to when the next
    step is a text or an email, else past itself only (2026-11-24 review: a stop or tag step after it is never skipped)."""
    return 2 if i + 1 < len(steps) and steps[i + 1]["type"] in ("text", "email", *workflows.AI_STEPS) else 1


def _advance(msg: Any, run_id: int) -> None:
    now = _naive(msg.now())
    with msg.crm.transaction() as conn:
        run = conn.execute("SELECT r.*, w.steps, w.active, w.name AS workflow_name FROM workflow_runs r JOIN workflows w "
                           "ON w.id = r.workflow_id "
                           "WHERE r.id = ?", (run_id,)).fetchone()
        if run is None or run["status"] != "active":
            return
        from gambit.automations import agents
        if conn.execute(f"SELECT 1 FROM agent_jobs WHERE run_id = ? AND status IN {agents.OPEN}", (run_id,)).fetchone():
            return   # 2026-11-24 (agents): parked until its agent job ends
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
                    i += _reminder_skip(steps, i)
                    continue
                wake = _naive(appt["start_utc"]) - timedelta(hours=int(step["hours"]))
                if wake > now:   # the step stays here: a moved appointment is measured again when the run wakes
                    conn.execute("UPDATE workflow_runs SET step = ?, next_at = ?, note = ? WHERE id = ?",
                                 (i, _stamp(wake), "; ".join(notes)[-500:], run_id))
                    return
                if wake <= _naive(run["started_at"]) or now >= _naive(appt["start_utc"]):
                    i += _reminder_skip(steps, i)   # booked too late, or the appointment has begun: skip the reminder too
                    continue
            elif kind in ("text", "email"):
                reminder = i > 0 and steps[i - 1]["type"] == "before_appointment"   # review R4: only reminders key on the time
                note = _send(msg, conn, run, i, "sms" if kind == "text" else "email", _render(step["body"], values),
                             _render(step.get("subject", ""), values), appt if reminder else None)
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
            elif kind in ("stop_unless_tag", "stop_if_tag"):   # 2026-11-24: simple conditions
                tag = conn.execute("SELECT name FROM tags WHERE id = ? AND client_id = ?",
                                   (step["tag_id"], run["client_id"])).fetchone()
                has = conn.execute("SELECT 1 FROM contact_tags WHERE contact_id = ? AND tag_id = ?",
                                   (run["contact_id"], step["tag_id"])).fetchone() is not None
                name = tag["name"] if tag else "that was deleted"
                if kind == "stop_if_tag" and has:
                    finish("stopped", f"they have the tag {name}")
                    return
                if kind == "stop_unless_tag" and not has:
                    finish("stopped", f"they do not have the tag {name}")
                    return
            elif kind == "stop_if_booked":
                if _booked(conn, run):
                    finish("stopped", "they booked")
                    return
            elif kind == "send_to_app":   # 2026-11-24: only queued here; the worker sends it (hooks.deliver_due)
                hooks.queue_delivery(conn, run, step, automation=run["workflow_name"], now=_stamp(now))
            elif kind in workflows.AI_STEPS:   # 2026-11-24 (agents): no Claude here; the worker writes it (agents.run_due)
                if not workflows.ai_agents_on():
                    notes.append("agent skipped: AI agents are turned off on this server")
                else:
                    from gambit.automations import agents
                    agents.park(conn, run, i, step, _stamp(now))
                    conn.execute("UPDATE workflow_runs SET step = ?, next_at = ?, note = ? WHERE id = ?",
                                 (i, agents.PARKED, "; ".join(notes)[-500:], run_id))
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


# UI revamp 3c review I4: a key range ("wf:7:" up to "wf:7;", the next character after ":") finds the same rows as a
# prefix test but uses the outbox_key index, so a large Stop does not scan the outbox once per run.
QUEUED_FOR_RUN_SQL = ("SELECT id, message_id, idempotency_key FROM outbox WHERE idempotency_key >= ? AND idempotency_key < ? "
                      "AND +status = 'queued' AND kind = 'message'")   # + keeps the planner off outbox_due


def run_key_range(run_id: int) -> tuple[str, str]:
    return f"wf:{run_id}:", f"wf:{run_id};"


def _drop_queued(conn: sqlite3.Connection, run_id: int, why: str, *, reminders_only: bool = False) -> list[int]:
    """Cancel this run's messages still waiting in the outbox (a reminder held for the morning); returns their step
    numbers. Rows already being sent are left alone. ``reminders_only`` (a moved appointment, review R4) keeps every
    other step queued: only reminders carry the appointment start in their key."""
    rows = conn.execute(QUEUED_FOR_RUN_SQL, run_key_range(run_id)).fetchall()
    steps = []
    for row in rows:
        if reminders_only and len(row["idempotency_key"].split(":", 4)) < 5:
            continue
        conn.execute("UPDATE outbox SET status = 'cancelled', error = ? WHERE id = ?", (why, row["id"]))
        if row["message_id"]:
            conn.execute("UPDATE messages SET status = 'cancelled', error = ? WHERE id = ? AND status = 'queued'",
                         (why, row["message_id"]))
        try:
            steps.append(int(row["idempotency_key"].split(":")[2]))
        except (IndexError, ValueError):
            continue
    return steps


def _on_status(cap: Any, appointment_id: int, old: str, new: str) -> None:
    if new == "cancelled":   # its reminders end now (also one already queued for the morning), so a new booking can start its own
        with cap.crm.transaction() as conn:
            for run in conn.execute("SELECT id FROM workflow_runs WHERE appointment_id = ?", (appointment_id,)).fetchall():
                _drop_queued(conn, run["id"], "appointment cancelled")
            conn.execute("UPDATE workflow_runs SET status = 'stopped', note = 'appointment cancelled', finished_at = ? WHERE "
                         "appointment_id = ? AND status = 'active'", (_stamp(_naive(cap.crm.store.clock())), appointment_id))
        return
    event = {"completed": "completed", "no_show": "no_show"}.get(new)
    if event:
        with cap.crm._reading() as conn:
            row = conn.execute("SELECT client_id, contact_id FROM appointments WHERE id = ?", (appointment_id,)).fetchone()
        if row:
            workflows.trigger(cap.crm, row["client_id"], event, contact_id=row["contact_id"], appointment_id=appointment_id)


def _on_moved(cap: Any, appointment_id: int) -> None:
    """A reminder queued for the old time is dropped, and its run goes back to the "before the appointment" step that
    led to it, so the reminder is measured again from the new time."""
    now = _stamp(_naive(cap.crm.store.clock()))
    with cap.crm.transaction() as conn:
        for run in conn.execute("SELECT r.id, r.status, w.steps FROM workflow_runs r JOIN workflows w ON w.id = r.workflow_id "
                                "WHERE r.appointment_id = ? AND r.status IN ('active', 'done')", (appointment_id,)).fetchall():
            dropped = _drop_queued(conn, run["id"], "appointment moved", reminders_only=True)
            from gambit.automations import agents   # 2026-11-24 review: an agent's reminder waiting for the old time too
            dropped = list(dropped) + agents.close_open(conn, run["id"], "the appointment moved", now)
            if not dropped:
                continue
            steps = json.loads(run["steps"])
            back = [i for i in range(min(min(dropped), len(steps) - 1), -1, -1) if steps[i]["type"] == "before_appointment"]
            if back:
                conn.execute("UPDATE workflow_runs SET status = 'active', step = ?, next_at = ?, finished_at = '' WHERE id = ?",
                             (back[0], now, run["id"]))


def _on_move(crm: Any, client_id: int, deal_id: int, contact_id: int, stage_id: int, kind: str) -> None:
    workflows.trigger(crm, client_id, "stage", contact_id=contact_id, ref=stage_id, opportunity_id=deal_id)
    if kind == "won":
        workflows.trigger(crm, client_id, "deal_won", contact_id=contact_id, opportunity_id=deal_id)


def _on_missed_call(crm: Any, client_id: int, contact_id: int) -> None:
    try:   # runs inside the call's own handling: a failing automation never breaks the call
        workflows.trigger(crm, client_id, "missed_call", contact_id=contact_id)
    except Exception as error:   # noqa: BLE001
        log.warning("A missed call automation failed for client %s (%s)", client_id, type(error).__name__)


def register() -> None:
    from gambit.messaging import calls
    for hooks, fn in ((forms_mod.SUBMIT_HOOKS, _on_form), (booking_mod.BOOKED_HOOKS, _on_booked),
                      (booking_mod.STATUS_HOOKS, _on_status), (booking_mod.MOVED_HOOKS, _on_moved),
                      (pipelines.MOVE_HOOKS, _on_move),
                      (calls.MISSED_HOOKS, _on_missed_call)):
        if fn not in hooks:
            hooks.append(fn)


register()

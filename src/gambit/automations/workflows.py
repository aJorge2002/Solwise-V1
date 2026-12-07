"""Automations (project 5): a trigger and steps per client, ready-made ones, entering contacts (one run per contact per
automation at a time), and the client's review link. Sending and waiting happen in ``engine.run_due``."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from gambit.crm import agents
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import CrmService, Principal

TRIGGERS = {
    "form": "A form is sent", "booked": "An appointment is booked", "completed": "An appointment is done",
    "no_show": "A customer did not show", "missed_call": "A call was missed", "stage": "A deal moves to a stage",
    "deal_won": "A deal is won", "list": "Run it for a list",
    "webhook": "Another app sends it",   # 2026-11-24 (connect other apps): its secret address, see ``hooks``
}
STEPS = {
    "text": "Send a text", "email": "Send an email", "wait": "Wait", "before_appointment": "Wait until before the appointment",
    "tag_add": "Add a tag", "tag_remove": "Remove a tag", "move_stage": "Move the deal", "review": "Ask for a review",
    "stop_if_replied": "Stop if they replied",
    # 2026-11-24 (simple conditions): branching made of stops; real if/else branches are left for later
    "stop_unless_tag": "Go on only if they have a tag", "stop_if_tag": "Stop if they have a tag",
    "stop_if_booked": "Stop if they booked",
    "send_to_app": "Send to another app",   # 2026-11-24: queued, sent by the messaging worker (``hooks.deliver_due``)
    # 2026-11-24 (agents): Claude writes the message from the agent's prompt; the run waits for the worker (``agents``)
    "ai_text": "AI writes a text", "ai_email": "AI writes an email",
}
AI_STEPS = ("ai_text", "ai_email")
MAX_PROMPT = 800
TAG_STEPS = ("tag_add", "tag_remove", "stop_unless_tag", "stop_if_tag")
UNITS = {"minutes": 60, "hours": 3600, "days": 86400}
MAX_STEPS = 20
DEFAULT_REVIEW = "Thanks for choosing {business}, {first_name}! Would you leave us a quick review? {review_link}"
GROUPS = ("Any business", "Home services", "Health and beauty", "Restaurants and shops")
STARTER = {"type": "email", "subject": "A note from {business}", "body": "Hi {first_name}, "}   # a new automation's first step
# 2026-11-24 review: "Send to another app" sends contact details to an outside service, which the CRM rule does not allow
# yet (owner decision pending). Off unless this is "on": not offered, refused when saved, and nothing is sent.
SEND_TO_APP_VAR = "GAMBIT_AUTOMATION_SEND_TO_APP"
SEND_TO_APP_OFF = "Send to another app is turned off on this server. Remove that step, then save."
STEPS_CHANGED = "stopped: the steps changed"
# 2026-11-24 (agents): customer words go to Claude, which extends the owner's rule exception; off unless this is "on"
AI_AGENTS_VAR = "GAMBIT_AI_AGENTS"
AI_AGENTS_OFF = "AI agents are turned off on this server. Remove the AI steps, then save."


def send_to_app_on(environ: Mapping[str, str] | None = None) -> bool:
    return str((os.environ if environ is None else environ).get(SEND_TO_APP_VAR) or "").strip().lower() == "on"


def ai_agents_on(environ: Mapping[str, str] | None = None) -> bool:
    """The server switch for AI agents (read each time): exactly "on"."""
    return str((os.environ if environ is None else environ).get(AI_AGENTS_VAR) or "").strip().lower() == "on"


def offered_steps(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The step kinds the builder and Sol offer (STEPS, less Send to another app and the AI steps while they are off)."""
    return {k: v for k, v in STEPS.items() if (k != "send_to_app" or send_to_app_on(environ))
            and (k not in AI_STEPS or ai_agents_on(environ))}

TEMPLATES: dict[str, dict[str, Any]] = {
    # 2026-11-24: every ready-made automation sits in one group on the page (GROUPS)
    "missed_call_text_back": {"name": "Text back a missed call", "trigger": "missed_call", "group": "Any business", "steps": [
        {"type": "text", "body": "Hi {first_name}, sorry we missed your call at {business}. We will call you back soon, or "
         "pick a time here: {booking_link} Reply STOP to opt out."}]},
    "welcome_lead": {"name": "Welcome a new lead", "trigger": "form", "group": "Any business", "steps": [
        {"type": "email", "subject": "Welcome to {business}", "body": "Hi {first_name}, thanks for getting in touch with "
         "{business}. We got your message and will reply soon. Want to pick a time now? {booking_link}"},
        {"type": "wait", "amount": 2, "unit": "days"}, {"type": "stop_if_replied"},
        {"type": "email", "subject": "Can we help, {first_name}?", "body": "Hi {first_name}, just checking in. Is there "
         "anything we can help with? Reply here or book a time: {booking_link}"},
        {"type": "wait", "amount": 3, "unit": "days"}, {"type": "stop_if_replied"},
        {"type": "text", "body": "Hi {first_name}, {business} here. Still want help? Just reply to this text. "
         "Reply STOP to opt out."}]},
    "thank_you_after_job": {"name": "Thank you after the job", "trigger": "completed", "group": "Any business", "steps": [
        {"type": "wait", "amount": 3, "unit": "hours"},
        {"type": "email", "subject": "Thank you, {first_name}", "body": "Hi {first_name}, thank you for choosing {business}. "
         "If anything is not right, just reply to this email and we will fix it."}]},
    "referral_ask": {"name": "Ask for a referral", "trigger": "deal_won", "group": "Any business", "steps": [
        {"type": "wait", "amount": 7, "unit": "days"},
        {"type": "email", "subject": "Know someone who needs {business}?", "body": "Hi {first_name}, thanks again for working "
         "with {business}. If you know someone who could use our help, just forward this email or reply with their name."}]},
    "quote_reply": {"name": "Reply to every quote request", "trigger": "form", "group": "Home services", "steps": [
        {"type": "email", "subject": "About your request", "body": "Hi {first_name}, thanks for reaching out to {business}. "
         "We will get back to you shortly. Prefer to pick a time? {booking_link}"},
        {"type": "wait", "amount": 1, "unit": "days"},
        {"type": "stop_if_replied"},
        {"type": "email", "subject": "Still need help?", "body": "Hi {first_name}, just checking in. Do you still need help "
         "with your request? Reply here or book a time: {booking_link}"}]},
    "quote_follow_up": {"name": "Follow up a quiet quote", "trigger": "stage", "group": "Home services", "steps": [
        {"type": "wait", "amount": 2, "unit": "days"}, {"type": "stop_if_replied"},
        {"type": "email", "subject": "Your quote from {business}", "body": "Hi {first_name}, any questions about the quote? "
         "Reply here and we will help."},
        {"type": "wait", "amount": 5, "unit": "days"}, {"type": "stop_if_replied"},
        {"type": "text", "body": "Hi {first_name}, {business} here. Want to go ahead with the quote? Reply STOP to opt out."}]},
    "reminders": {"name": "Appointment reminders", "trigger": "booked", "group": "Any business",
                  "steps": [
        {"type": "before_appointment", "hours": 24},
        {"type": "text", "body": "Reminder: your {appointment_type} with {business} is {appointment_time}. "
         "Reply STOP to opt out."},
        {"type": "before_appointment", "hours": 2},
        {"type": "text", "body": "See you soon! {business} at {appointment_time}. Reply STOP to opt out."}]},
    # 2026-11-23 (owner: email-only free week while Twilio waits): the same reminders for clients without texting
    "email_reminders": {"name": "Appointment reminders by email", "trigger": "booked", "group": "Any business",
                        "steps": [
        {"type": "before_appointment", "hours": 24},
        {"type": "email", "subject": "Reminder: {appointment_type} with {business}",
         "body": "Hi {first_name}, this is a reminder of your {appointment_type} with {business} on {appointment_time}. "
         "Need a different time? Just reply to this email."},
        {"type": "before_appointment", "hours": 2},
        {"type": "email", "subject": "See you soon, {first_name}",
         "body": "Hi {first_name}, see you soon! Your {appointment_type} with {business} is at {appointment_time}."}]},
    "review_after_job": {"name": "Review request after every job", "trigger": "completed", "group": "Any business",
                         "steps": [{"type": "wait", "amount": 2, "unit": "hours"}, {"type": "review"}]},
    "we_missed_you": {"name": "We missed you", "trigger": "no_show", "group": "Health and beauty", "steps": [
        {"type": "text", "body": "Hi {first_name}, we missed you today. Pick a new time here: {booking_link} "
         "Reply STOP to opt out."}]},
    "no_show_email": {"name": "Rebook a no show by email", "trigger": "no_show", "group": "Health and beauty", "steps": [
        {"type": "email", "subject": "We missed you, {first_name}", "body": "Hi {first_name}, we missed you today at {business}. "
         "Pick a new time here: {booking_link} Or just reply and we will find one for you."}]},
    "checkup_recall": {"name": "Checkup reminder in 6 months", "trigger": "completed", "group": "Health and beauty", "steps": [
        # two waits: one wait is 90 days at most
        {"type": "wait", "amount": 90, "unit": "days"}, {"type": "wait", "amount": 90, "unit": "days"},
        {"type": "email", "subject": "Time for your next visit, {first_name}", "body": "Hi {first_name}, it has been about six "
         "months since your last visit to {business}. Book your next one here: {booking_link}"}]},
    "seasonal_tune_up": {"name": "Seasonal tune up in 6 months", "trigger": "completed", "group": "Home services", "steps": [
        {"type": "wait", "amount": 90, "unit": "days"}, {"type": "wait", "amount": 90, "unit": "days"},
        {"type": "email", "subject": "Time for a tune up, {first_name}", "body": "Hi {first_name}, it has been about six months "
         "since {business} was out. A quick tune up now saves trouble later. Book a time here: {booking_link}"}]},
    "review_blast": {"name": "Review request to a list", "trigger": "list", "group": "Restaurants and shops",
                     "steps": [{"type": "review"}]},
    "win_back": {"name": "Win back old customers", "trigger": "list", "group": "Restaurants and shops", "steps": [
        {"type": "email", "subject": "We miss you at {business}", "body": "Hi {first_name}, it has been a while! We would love "
         "to see you again at {business}. Reply to this email or book a time here: {booking_link}"}]},
}


def _clean_steps(conn: sqlite3.Connection, client_id: int, steps: Any) -> list[dict[str, Any]]:
    if not isinstance(steps, list) or not steps or len(steps) > MAX_STEPS:
        raise Invalid(f"An automation needs 1 to {MAX_STEPS} steps.")
    out = []
    for raw in steps:
        kind = str((raw or {}).get("type", ""))
        if kind not in STEPS:
            raise Invalid("One of the steps is not one Solwise knows.")
        step: dict[str, Any] = {"type": kind}
        if kind == "text":
            step["body"] = str(raw.get("body", "")).strip()[:1600]
            if not step["body"]:
                raise Invalid("A text step needs its message.")
        elif kind == "email":
            step["subject"], step["body"] = str(raw.get("subject", "")).strip()[:200], str(raw.get("body", "")).strip()[:20000]
            if not step["subject"] or not step["body"]:
                raise Invalid("An email step needs a subject and a message.")
        elif kind == "wait":
            try:
                amount = int(raw.get("amount", 0))
            except (TypeError, ValueError):
                amount = 0
            unit = str(raw.get("unit", "hours"))
            if unit not in UNITS or not 1 <= amount * UNITS[unit] <= 90 * 86400:
                raise Invalid("A wait is from 1 minute to 90 days.")
            step["amount"], step["unit"] = amount, unit
        elif kind == "before_appointment":
            try:
                step["hours"] = int(raw.get("hours", 0))
            except (TypeError, ValueError):
                step["hours"] = 0
            if not 1 <= step["hours"] <= 168:
                raise Invalid("A reminder is 1 to 168 hours before the appointment.")
        elif kind in TAG_STEPS:
            try:
                tag_id = int(raw.get("tag_id") or 0)
            except (TypeError, ValueError):
                tag_id = 0
            tag = conn.execute("SELECT id FROM tags WHERE id = ? AND client_id = ?", (tag_id, client_id)).fetchone()
            if tag is None:
                raise Invalid("Pick one of this client's tags.")
            step["tag_id"] = int(tag[0])
        elif kind == "move_stage":
            try:
                stage_id = int(raw.get("stage_id") or 0)
            except (TypeError, ValueError):
                stage_id = 0
            stage = conn.execute("SELECT id FROM pipeline_stages WHERE id = ? AND client_id = ?", (stage_id, client_id)).fetchone()
            if stage is None:
                raise Invalid("Pick one of this client's stages.")
            step["stage_id"] = int(stage[0])
        elif kind == "send_to_app":
            if not send_to_app_on():
                raise Invalid(SEND_TO_APP_OFF)
            from gambit.automations.hooks import check_app_url
            step["url"] = check_app_url(str(raw.get("url") or ""))
        elif kind in AI_STEPS:
            if not ai_agents_on():
                raise Invalid(AI_AGENTS_OFF)
            step["prompt"] = str(raw.get("prompt") or "").strip()[:MAX_PROMPT]
            if not step["prompt"]:
                raise Invalid("An AI step needs a few words on what it should say.")
            step["approve"] = bool(raw.get("approve", True))
            for key, low, high, default in (("replies", 0, 3, 0), ("listen_days", 1, 7, 3)):
                try:
                    given = raw.get(key)
                    step[key] = default if given in (None, "") else min(max(int(given), low), high)
                except (TypeError, ValueError, OverflowError):
                    step[key] = default
        out.append(step)
    return out


def _check_trigger(conn: sqlite3.Connection, client_id: int, trigger: str, ref: int | None) -> int | None:
    if trigger not in TRIGGERS:
        raise Invalid("Pick what starts the automation.")
    if trigger == "form" and ref:
        if conn.execute("SELECT 1 FROM forms WHERE id = ? AND client_id = ?", (ref, client_id)).fetchone() is None:
            raise NotFound()
        return int(ref)
    if trigger == "stage":
        if ref and conn.execute("SELECT 1 FROM pipeline_stages WHERE id = ? AND client_id = ?", (ref, client_id)).fetchone():
            return int(ref)
        row = conn.execute("SELECT s.id FROM pipeline_stages s JOIN pipelines p ON p.id = s.pipeline_id WHERE "
                           "s.client_id = ? AND s.name = 'Quote sent' ORDER BY p.id LIMIT 1", (client_id,)).fetchone()
        if ref or row is None:
            raise Invalid("Pick the stage that starts it.")
        return int(row[0])
    return None


def _require_manage(p: Principal) -> None:
    if p.is_agent or "workflow.manage" not in p.allowed:
        raise Forbidden("workflow.manage")


def add_workflow(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, name: str, trigger: str,
                 steps: list[dict[str, Any]], trigger_ref: int | None = None, active: bool = True) -> int:
    """2026-11-24: automations built from scratch (or by Sol) pass ``active=False`` and start off; ready-made ones start on."""
    name = (name or "").strip()[:80]
    if not name:
        raise Invalid("Name the automation.")

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        _require_manage(p)
        crm._client(conn, p, client_id)
        if trigger == "stage":
            from gambit.automations.pipelines import ensure_pipeline
            ensure_pipeline(conn, agency_id, client_id, crm._now())
        ref = _check_trigger(conn, client_id, trigger, trigger_ref)
        clean = _clean_steps(conn, client_id, steps)
        now = crm._now()
        wf = int(conn.execute("INSERT INTO workflows (agency_id, client_id, name, trigger, trigger_ref, steps, active, "
                              "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (agency_id, client_id, name, trigger, ref, json.dumps(clean), int(active), now, now)).lastrowid)
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="workflow.manage",
                 target_type="workflow", target_id=wf, summary=f"Automation {name}")
        return wf
    return crm._run(actor, agency_id, "workflow.manage", client_id=client_id, apply=go)


def from_template(crm: CrmService, actor: Actor, agency_id: int, client_id: int, key: str) -> int:
    template = TEMPLATES.get(key)
    if template is None:
        raise Invalid("Pick one of the ready-made automations.")
    return add_workflow(crm, actor, agency_id, client_id, name=template["name"], trigger=template["trigger"],
                        steps=json.loads(json.dumps(template["steps"])))


def update_workflow(crm: CrmService, actor: Actor, agency_id: int, client_id: int, workflow_id: int, *,
                    restructured: bool = False, **values: Any) -> int:
    """Returns how many waiting contacts were stopped because the steps changed (2026-11-24 review): a run keeps only
    its step number, so when steps are added, removed, moved (``restructured``, said by the page) or change kind, the
    automation's active runs stop with the note "stopped: the steps changed". Text edits (messages, subjects, wait
    amounts, picked tags and stages) keep them running."""
    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        _require_manage(p)
        wf = conn.execute("SELECT * FROM workflows WHERE id = ? AND client_id = ?", (workflow_id, client_id)).fetchone()
        if wf is None:
            raise NotFound()
        cols: dict[str, Any] = {}
        stopped = 0
        if "name" in values:
            if not (values["name"] or "").strip():
                raise Invalid("Name the automation.")
            cols["name"] = values["name"].strip()[:80]
        if "steps" in values:
            clean = _clean_steps(conn, client_id, values["steps"])
            cols["steps"] = json.dumps(clean)
            if restructured or [s["type"] for s in clean] != [s.get("type") for s in json.loads(wf["steps"])]:
                stopped = conn.execute("UPDATE workflow_runs SET status = 'stopped', note = ?, finished_at = ? WHERE "
                                       "workflow_id = ? AND status = 'active'",
                                       (STEPS_CHANGED, crm._now(), workflow_id)).rowcount
        if "trigger" in values:
            if values["trigger"] == "stage":
                from gambit.automations.pipelines import ensure_pipeline
                ensure_pipeline(conn, agency_id, client_id, crm._now())
            cols["trigger"] = values["trigger"]
            cols["trigger_ref"] = _check_trigger(conn, client_id, values["trigger"], values.get("trigger_ref"))
            if values["trigger"] != "webhook":   # 2026-11-24 review: an old address never starts it again
                conn.execute("DELETE FROM workflow_hooks WHERE workflow_id = ?", (workflow_id,))
        if "active" in values:
            cols["active"] = int(bool(values["active"]))
            if not cols["active"]:
                conn.execute("UPDATE workflow_runs SET status = 'stopped', note = 'automation turned off', finished_at = ? "
                             "WHERE workflow_id = ? AND status = 'active'", (crm._now(), workflow_id))
        if cols:
            conn.execute(f"UPDATE workflows SET {', '.join(f'{k} = ?' for k in cols)}, updated_at = ? WHERE id = ?",
                         (*cols.values(), crm._now(), workflow_id))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="workflow.manage",
                 target_type="workflow", target_id=workflow_id, summary="Changed")
        return stopped
    return int(crm._run(actor, agency_id, "workflow.manage", client_id=client_id, apply=go) or 0)


def list_workflows(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        rows = conn.execute("SELECT w.*, (SELECT COUNT(*) FROM workflow_runs r WHERE r.workflow_id = w.id AND r.status = "
                            "'active') AS running, (SELECT COUNT(*) FROM workflow_runs r WHERE r.workflow_id = w.id) AS runs "
                            "FROM workflows w WHERE w.client_id = ? ORDER BY w.active DESC, w.id", (client_id,)).fetchall()
        return [dict(r) | {"steps": json.loads(r["steps"])} for r in rows]
    return crm._read(actor, agency_id, go, client_id=client_id)


def get_workflow(crm: CrmService, actor: Actor, agency_id: int, client_id: int, workflow_id: int) -> dict[str, Any]:
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        wf = conn.execute("SELECT * FROM workflows WHERE id = ? AND client_id = ?", (workflow_id, client_id)).fetchone()
        if wf is None:
            raise NotFound()
        runs = [dict(r) for r in conn.execute(
            "SELECT r.*, k.first_name, k.last_name, k.email, k.phone FROM workflow_runs r JOIN contacts k ON k.id = r.contact_id "
            "WHERE r.workflow_id = ? ORDER BY r.id DESC LIMIT 50", (workflow_id,))]
        return dict(wf) | {"steps": json.loads(wf["steps"]), "recent": runs}
    return crm._read(actor, agency_id, go, client_id=client_id)


def builder_choices(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> dict[str, list[dict[str, Any]]]:
    """The forms, stages (every pipeline, in board order) and tags the builder's selects offer (2026-11-24)."""
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, list[dict[str, Any]]]:
        forms = [dict(r) for r in conn.execute("SELECT id, name FROM forms WHERE client_id = ? ORDER BY id", (client_id,))]
        stages = [dict(r) for r in conn.execute(
            "SELECT s.id, s.name, p.name AS pipeline FROM pipeline_stages s JOIN pipelines p ON p.id = s.pipeline_id "
            "WHERE s.client_id = ? ORDER BY p.id, s.position, s.id", (client_id,))]
        tags = [dict(r) for r in conn.execute("SELECT id, name FROM tags WHERE client_id = ? ORDER BY lower(name), id",
                                              (client_id,))]
        return {"forms": forms, "stages": stages, "tags": tags}
    return crm._read(actor, agency_id, go, client_id=client_id)


def starter_step(kind: str, *, tag_id: int | None = None, stage_id: int | None = None, url: str = "") -> dict[str, Any]:
    """A new step with a sensible start (2026-11-24, the builder's "Add a step"); tag and stage steps need one given,
    and "Send to another app" needs its address (there is no sensible made up one)."""
    if kind not in STEPS:
        raise Invalid("Pick a kind of step.")
    if kind in TAG_STEPS and not tag_id:
        raise Invalid("Make a tag first, then add this step.")
    if kind == "move_stage" and not stage_id:
        raise Invalid("Add a pipeline stage first, then add this step.")
    if kind == "send_to_app" and not (url or "").strip():
        raise Invalid("Put in the other app's address, then add this step.")
    return {"text": {"type": "text", "body": "Hi {first_name}, this is {business}. Reply STOP to opt out."},
            "email": dict(STARTER), "wait": {"type": "wait", "amount": 1, "unit": "days"},
            "before_appointment": {"type": "before_appointment", "hours": 24},
            "send_to_app": {"type": "send_to_app", "url": (url or "").strip()},
            "ai_text": {"type": "ai_text", "prompt": "Write a short, friendly text that helps this customer.", "approve": True},
            "ai_email": {"type": "ai_email", "prompt": "Write a short, friendly email that helps this customer.", "approve": True},
            "move_stage": {"type": "move_stage", "stage_id": stage_id}}.get(
        kind, {"type": kind, "tag_id": tag_id} if kind in TAG_STEPS else {"type": kind})


def runs_for_contact(crm: CrmService, actor: Actor, agency_id: int, client_id: int, contact_id: int) -> list[dict[str, Any]]:
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute("SELECT r.*, w.name FROM workflow_runs r JOIN workflows w ON w.id = r.workflow_id "
                                              "WHERE r.contact_id = ? AND r.client_id = ? ORDER BY r.id DESC LIMIT 20",
                                              (contact_id, client_id))]
    return crm._read(actor, agency_id, go, client_id=client_id)


# ------------------------------------------------------------------ review link
def set_review(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, link: str, message: str) -> None:
    link = (link or "").strip()
    if link and (not link.startswith("https://") or len(link) > 500 or " " in link):
        raise Invalid("The review link starts with https://, like the one Google gives in the business profile.")

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _require_manage(p)
        crm._client(conn, p, client_id)
        conn.execute("INSERT INTO review_settings (client_id, agency_id, review_link, message, updated_at) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(client_id) DO UPDATE SET review_link = excluded.review_link, message = excluded.message, "
                     "updated_at = excluded.updated_at", (client_id, agency_id, link, (message or "").strip()[:600], crm._now()))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="workflow.manage",
                 target_type="review", target_id=None, summary="Review link set" if link else "Review link removed")
    crm._run(actor, agency_id, "workflow.manage", client_id=client_id, apply=go)


def review_settings(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> dict[str, Any]:
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        row = conn.execute("SELECT review_link, message FROM review_settings WHERE client_id = ?", (client_id,)).fetchone()
        return dict(row) if row else {"review_link": "", "message": ""}
    return crm._read(actor, agency_id, go, client_id=client_id)


# ------------------------------------------------------------------ entering runs
def _enter(conn: sqlite3.Connection, wf: sqlite3.Row, contact_id: int, now: str, *, appointment_id: int | None = None,
           opportunity_id: int | None = None) -> bool:
    if conn.execute("SELECT 1 FROM workflow_runs WHERE workflow_id = ? AND contact_id = ? AND status = 'active' AND "
                    "appointment_id IS ?", (wf["id"], contact_id, appointment_id)).fetchone():
        return False   # one run per contact (and per appointment, for appointment automations) at a time
    conn.execute("INSERT INTO workflow_runs (agency_id, client_id, workflow_id, contact_id, appointment_id, opportunity_id, "
                 "next_at, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (wf["agency_id"], wf["client_id"], wf["id"], contact_id, appointment_id, opportunity_id, now, now))
    return True


def _now(crm: CrmService) -> str:
    moment = datetime.fromisoformat(crm.store.clock().replace("Z", "+00:00"))
    if moment.tzinfo is not None:
        from datetime import UTC
        moment = moment.astimezone(UTC).replace(tzinfo=None)
    return moment.replace(microsecond=0).isoformat()


def trigger(crm: CrmService, client_id: int, event: str, *, contact_id: int, ref: int | None = None,
            appointment_id: int | None = None, opportunity_id: int | None = None) -> int:
    """Enter the contact into every active automation of this client that starts on ``event``; returns how many."""
    count = 0
    with crm.transaction() as conn:
        if conn.execute("SELECT 1 FROM contacts WHERE id = ? AND client_id = ?", (contact_id, client_id)).fetchone() is None:
            return 0
        for wf in conn.execute("SELECT * FROM workflows WHERE client_id = ? AND trigger = ? AND active = 1",
                               (client_id, event)).fetchall():
            if wf["trigger_ref"] is not None and ref is not None and wf["trigger_ref"] != ref:
                continue
            if wf["trigger_ref"] is not None and ref is None and event in ("stage",):
                continue
            count += _enter(conn, wf, contact_id, _now(crm), appointment_id=appointment_id, opportunity_id=opportunity_id)
    return count


def enroll_list(crm: CrmService, actor: Actor, agency_id: int, client_id: int, workflow_id: int, *,
                contact_ids: list[int] | None = None, tag_id: int | None = None) -> int:
    """Run an automation for picked contacts or everyone with a tag (archived contacts are left out)."""
    ids = sorted({int(c) for c in (contact_ids or [])})

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        wf = conn.execute("SELECT * FROM workflows WHERE id = ? AND client_id = ? AND active = 1",
                          (workflow_id, client_id)).fetchone()
        if wf is None:
            raise NotFound()
        chosen = list(ids)
        if tag_id is not None:
            if conn.execute("SELECT 1 FROM tags WHERE id = ? AND client_id = ?", (tag_id, client_id)).fetchone() is None:
                raise NotFound()
            chosen += [r[0] for r in conn.execute("SELECT k.id FROM contacts k JOIN contact_tags t ON t.contact_id = k.id WHERE "
                                                  "t.tag_id = ? AND k.client_id = ? AND k.archived_at = ''", (tag_id, client_id))]
        added = 0
        for contact in sorted(set(chosen)):
            row = conn.execute("SELECT id FROM contacts WHERE id = ? AND client_id = ?", (contact, client_id)).fetchone()
            if row is None:
                raise NotFound()
            added += _enter(conn, wf, contact, _now(crm))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="workflow.enroll",
                 target_type="workflow", target_id=workflow_id, summary=f"Started for {added} contacts")
        return added
    count = len(ids) if tag_id is None else 26 if ids else 1   # a tag can hold many: agents wait for a member
    return crm._run(actor, agency_id, "workflow.enroll", client_id=client_id, count=count,
                    payload={"workflow_id": workflow_id, "contact_ids": ids, "tag_id": tag_id}, apply=go)


def _approved_enroll(crm: CrmService, member: Actor, agency_id: int, req: dict[str, Any]) -> str:
    p = req["payload"]
    added = enroll_list(crm, member, agency_id, req["client_id"], p["workflow_id"], contact_ids=p.get("contact_ids"),
                        tag_id=p.get("tag_id"))
    return f"Started for {added} contacts."


agents.DISPATCH["workflow.enroll"] = _approved_enroll

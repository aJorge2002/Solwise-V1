"""Start outreach from one agent (2026-12-11): a member types a recipient's email on the agent's page, reviews the
agent's first email, presses "Send & enable replies", and that same agent answers the replies in that conversation.

Nothing new underneath. The outreach is an ordinary run of the agent (``workflow_runs``) for one contact; its first
message is the agent's ordinary draft (``agent_jobs``, sent with ``agents.send_draft``); the email goes through the
outbox (pending, accepted by Amazon, failed, or uncertain and never sent twice); replies come back by the
conversation's own Reply-To address and wake the run's ``listening`` job. The only additions: an ``agent.outreach``
activity row on the run marks it (a member reviews its first message even when the agent sends by itself), a member
can take over (and give it back), and one status word for the page."""

from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from gambit.automations import agents, workflows
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import Principal
from gambit.messaging import outbox
from gambit.messaging.email_send import sender_for
from gambit.messaging.rules import stamp, utc_naive

ACTION = "agent.outreach"   # the activity row that marks a run as an outreach (target: the run)
TAKEN = "a person took over"
_EMAIL = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[A-Za-z]{2,}$")

# The page's status words (the spec's six); "detail" says why, in a few words.
SENDING, AWAITING, RESPONDING, ATTENTION, PAUSED, FAILED = (
    "Sending", "Awaiting reply", "Responding", "Needs your attention", "Paused", "Failed")


def is_outreach(conn: sqlite3.Connection, run_id: int) -> bool:
    return conn.execute("SELECT 1 FROM activity WHERE target_type = 'workflow_run' AND target_id = ? AND action = ?",
                        (run_id, ACTION)).fetchone() is not None


def _agent(conn: sqlite3.Connection, agency_id: int, client_id: int, workflow_id: int) -> sqlite3.Row:
    wf = conn.execute("SELECT * FROM workflows WHERE id = ? AND client_id = ? AND agency_id = ?",
                      (workflow_id, client_id, agency_id)).fetchone()
    if wf is None:
        raise NotFound()
    return wf


def _first_step(wf: sqlite3.Row) -> dict[str, Any]:
    import json
    steps = json.loads(wf["steps"] or "[]")
    return steps[0] if steps else {}


def problems(conn: sqlite3.Connection, agency_id: int, client_id: int, workflow_id: int) -> list[tuple[str, str]]:
    """Why this agent cannot start an outreach now, each as (what is wrong, where to fix it: "agent" its page's Turn on,
    "rules" its words and rules, "email" the client's email set up, "client" the client's details). [] when ready."""
    wf = _agent(conn, agency_id, client_id, workflow_id)
    step = _first_step(wf)
    found: list[tuple[str, str]] = []
    if not wf["active"]:
        found.append(("This agent is off. Turn it on to start outreach.", "agent"))
    if wf["trigger"] != "list" or step.get("type") != "ai_email":
        found.append(("Outreach works with an agent that starts from a list and writes an email first. This one "
                      "does not.", "rules"))
    elif int(step.get("replies") or 0) <= 0:
        found.append(("This agent is set to send one message and not answer replies. Let it keep going in its rules.",
                      "rules"))
    found += [item for item in readiness(conn, client_id, "email") if item[1] in ("email", "client")]
    return found


def readiness(conn: sqlite3.Connection, client_id: int, channel: str) -> list[tuple[str, str]]:
    """2026-12-11 (one page agents): what this business still lacks for an agent writing on this channel, each as
    (what is missing, where to fix it: "website" or "client" its details, "facts" What Sol knows, "email" or "text"
    its messaging set up). [] when nothing is missing."""
    found: list[tuple[str, str]] = []
    client = conn.execute("SELECT website, address FROM client_accounts WHERE id = ?", (client_id,)).fetchone()
    if client is None or not str(client["website"] or "").strip():
        found.append(("Add the business's website, so the agent can link to it.", "website"))
    knows = conn.execute("SELECT knows FROM ai_reply_settings WHERE client_id = ?", (client_id,)).fetchone()
    if knows is None or not str(knows["knows"] or "").strip():
        found.append(("Tell Sol the business's facts (services, prices, area), so the agent does not guess.", "facts"))
    if channel == "email":
        if sender_for(conn, client_id) is None:
            found.append(("There is no verified address to send email from for this business.", "email"))
        if client is None or not str(client["address"] or "").strip():
            found.append(("This business has no postal address, and every email must show one.", "client"))
    elif conn.execute("SELECT 1 FROM phone_numbers WHERE client_id = ?", (client_id,)).fetchone() is None:
        found.append(("This business has no texting number yet.", "text"))
    return found


def sender_line(conn: sqlite3.Connection, client_id: int) -> str:
    sender = sender_for(conn, client_id)
    return f"{sender.from_name} <{sender.address}>" if sender is not None else ""


def _clean_email(value: str) -> str:
    email = " ".join(str(value or "").split()).lower()
    if not _EMAIL.match(email) or len(email) > 254:
        raise Invalid("Type the recipient's email address, like name@example.com.")
    return email


def _contact_for(crm: Any, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int,
                 email: str, first_name: str, last_name: str) -> int:
    """The client's contact with this email (the newest, not archived), else a new one with only what was typed."""
    row = conn.execute("SELECT id FROM contacts WHERE client_id = ? AND lower(email) = ? AND archived_at = '' "
                       "ORDER BY id DESC LIMIT 1", (client_id, email)).fetchone()
    if row is not None:
        return int(row[0])
    clean = crm._clean_contact({"first_name": first_name, "last_name": last_name, "company": "", "email": email,
                                "phone": ""})
    return crm._insert_contact(conn, batch, actor, agency_id, client_id, clean, "outreach")


def start(msg: Any, actor: Actor, agency_id: int, client_id: int, workflow_id: int, email: str, *,
          first_name: str = "", last_name: str = "") -> int:
    """Start (or, pressed twice, find) this agent's outreach to this email; returns the run id. The worker writes the
    first email as a draft for the member to review; nothing is sent here."""
    crm = msg.crm
    email = _clean_email(email)
    agents._may_send(crm, actor, agency_id, client_id)   # a member who may send messages, in this business
    with crm.transaction() as conn:
        found = problems(conn, agency_id, client_id, workflow_id)
        if found:
            raise Invalid(found[0][0])
        wf = _agent(conn, agency_id, client_id, workflow_id)
        batch = uuid.uuid4().hex
        contact = _contact_for(crm, conn, batch, actor, agency_id, client_id, email, first_name.strip()[:80],
                               last_name.strip()[:80])
        person = conn.execute("SELECT * FROM contacts WHERE id = ? AND archived_at = ''", (contact,)).fetchone()
        if person is None:
            raise NotFound()
        ever = msg._reply_state(conn, client_id, contact, "email")[0]
        blocked = msg.send_problem(conn, agency_id, client_id, person, "email", is_reply=ever)
        if blocked:   # opted out, undeliverable, ...: checked again before every send by the outbox
            raise Invalid(f"This email cannot go to {email}: {blocked}.")
        open_run = conn.execute("SELECT id FROM workflow_runs WHERE workflow_id = ? AND contact_id = ? AND "
                                "status = 'active' ORDER BY id DESC LIMIT 1", (workflow_id, contact)).fetchone()
        if open_run is not None:   # a second press, or already working on them: that same conversation
            return int(open_run[0])
        now = workflows._now(crm)
        workflows._enter(conn, wf, contact, now)
        run = int(conn.execute("SELECT id FROM workflow_runs WHERE workflow_id = ? AND contact_id = ? AND "
                               "status = 'active' ORDER BY id DESC LIMIT 1", (workflow_id, contact)).fetchone()[0])
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action=ACTION,
                 target_type="workflow_run", target_id=run,
                 summary=f"Outreach started with {wf['name']} from {sender_line(conn, client_id)}"[:300])
        return run


def _run(conn: sqlite3.Connection, agency_id: int, client_id: int, workflow_id: int, run_id: int) -> sqlite3.Row:
    run = conn.execute("SELECT * FROM workflow_runs WHERE id = ? AND workflow_id = ? AND client_id = ? AND agency_id = ?",
                       (run_id, workflow_id, client_id, agency_id)).fetchone()
    if run is None or not is_outreach(conn, run_id):
        raise NotFound()
    return run


def _status(conn: sqlite3.Connection, run: sqlite3.Row, jobs: list[dict[str, Any]], now: str) -> tuple[str, str]:
    """(word, detail) from the run, its agent jobs and its newest outbox row."""
    lo, hi = f"wf:{run['id']}:", f"wf:{run['id']};"
    last = conn.execute("SELECT status, error, send_after, attempts FROM outbox WHERE idempotency_key >= ? AND "
                        "idempotency_key < ? AND error <> ? ORDER BY id DESC LIMIT 1", (lo, hi, TAKEN)).fetchone()   # not one a take over held
    newest = jobs[-1] if jobs else None
    if run["status"] != "active":
        note = str(run["note"] or "")
        if TAKEN in note:
            return PAUSED, "You took over. The agent does not answer here."
        if "opted out" in note or "not to be contacted" in note:
            return PAUSED, "They asked not to be contacted."
        if note.startswith("handed over"):
            return ATTENTION, "The agent handed this to a person: " + note.split(": ", 1)[-1] + "."
        if last is not None and last["status"] in ("failed", "cancelled"):
            return FAILED, f"Not sent: {last['error'] or 'the email did not go'}."
        return PAUSED, f"The agent stopped: {note or 'it finished'}."
    if last is not None and last["status"] == "queued":
        return SENDING, "Waiting for the sending hours (8 am to 9 pm)." if last["send_after"] > now else ""
    if last is not None and last["status"] == "sending":
        return SENDING, ("Checking with the email service whether it went. It is never sent twice."
                         if last["attempts"] else "")
    if last is not None and last["status"] in ("failed", "cancelled"):
        return FAILED, f"Not sent: {last['error'] or 'the email did not go'}."
    if newest is None or (newest["status"] in ("queued", "working") and not newest["turn"]):
        return SENDING, "The agent is writing the first email."
    if newest["status"] == "draft":
        return ATTENTION, ("Review the first email below." if not newest["turn"]
                           else "The agent wrote a reply. It waits for your OK.")
    if newest["status"] in ("queued", "working"):
        return RESPONDING, "They replied. The agent is writing an answer."
    if newest["status"] == "listening":
        return AWAITING, f"The agent answers when they reply, until {newest['listen_until'][:10]}."
    if newest["status"] == "failed":
        return FAILED, f"The agent could not write: {newest['reason'] or 'unknown'}."
    return PAUSED, newest["reason"] or "The agent is not working on this now."


def view(msg: Any, actor: Actor, agency_id: int, client_id: int, workflow_id: int, run_id: int) -> dict[str, Any]:
    """The outreach page: recipient, sender, first-email draft (or none yet), status, and the conversation."""
    crm = msg.crm

    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        run = _run(conn, agency_id, client_id, workflow_id, run_id)
        contact = conn.execute("SELECT id, first_name, last_name, email FROM contacts WHERE id = ?",
                               (run["contact_id"],)).fetchone()
        jobs = [dict(r) for r in conn.execute("SELECT id, status, turn, subject, body, reason, listen_until, updated_at "
                                              "FROM agent_jobs WHERE run_id = ? ORDER BY id", (run_id,))]
        draft = next((j for j in reversed(jobs) if j["status"] == "draft" and not j["turn"]), None)
        conv = conn.execute("SELECT id FROM conversations WHERE client_id = ? AND contact_id = ?",
                            (client_id, run["contact_id"])).fetchone()
        messages = [] if conv is None else [dict(r) for r in conn.execute(
            "SELECT direction, subject, body, status, error, actor, at FROM messages WHERE conversation_id = ? AND "
            "channel = 'email' AND at >= ? ORDER BY id", (conv["id"], run["started_at"]))]
        word, detail = _status(conn, run, jobs, stamp(utc_naive(msg.now())))
        sent_once = any(j["status"] == "sent" for j in jobs)
        return {"run": dict(run), "contact": dict(contact), "draft": draft, "messages": messages, "status": word,
                "detail": detail, "conversation_id": conv["id"] if conv is not None else None,
                "sender": sender_line(conn, client_id), "active": run["status"] == "active",
                "can_resume": run["status"] != "active" and TAKEN in str(run["note"] or "") and sent_once,
                "writing": word == SENDING and draft is None and not sent_once}
    return crm._read(actor, agency_id, go, client_id=client_id)


def send(msg: Any, actor: Actor, agency_id: int, client_id: int, workflow_id: int, run_id: int, job_id: int,
         subject: str, body: str) -> str | None:
    """Send & enable replies: the member's reviewed first email goes through ``agents.send_draft`` (the outbox, the
    opt-out and sending-hours checks); in the same transaction the run starts listening, so a reply that comes back at
    once already finds this agent. A second press finds no draft and changes nothing."""
    with msg.crm._reading() as conn:
        _run(conn, agency_id, client_id, workflow_id, run_id)
        job = conn.execute("SELECT id FROM agent_jobs WHERE id = ? AND run_id = ? AND turn = 0", (job_id, run_id)).fetchone()
    if job is None:
        raise NotFound()
    return agents.send_draft(msg, actor, agency_id, client_id, job_id, body, subject=subject)


def take_over(msg: Any, actor: Actor, agency_id: int, client_id: int, workflow_id: int, run_id: int) -> None:
    """Pause the agent here and hand the conversation to a person: the run stops, its open jobs (writing, a draft,
    listening) are skipped, and an agent message still waiting in the outbox does not go. A job the worker is writing
    sees it is no longer "working" and sends nothing."""
    crm = msg.crm
    agents._may_send(crm, actor, agency_id, client_id)
    with crm.transaction() as conn:
        run = _run(conn, agency_id, client_id, workflow_id, run_id)
        now = workflows._now(crm)
        conn.execute("UPDATE workflow_runs SET status = 'stopped', note = ?, finished_at = ? WHERE id = ? AND "
                     "status = 'active'", (TAKEN, now, run_id))
        conn.execute(f"UPDATE agent_jobs SET status = 'skipped', reason = ?, decided_by = ?, updated_at = ? WHERE "
                     f"run_id = ? AND status IN {agents.OPEN}", (TAKEN, str(actor), now, run_id))
        lo, hi = f"wf:{run_id}:", f"wf:{run_id};"
        for row in conn.execute("SELECT * FROM outbox WHERE idempotency_key >= ? AND idempotency_key < ? AND "
                                "status = 'queued'", (lo, hi)).fetchall():
            outbox._finish(conn, dict(row), "cancelled", TAKEN)
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=uuid.uuid4().hex, actor=str(actor),
                 action="agent.takeover", target_type="contact", target_id=run["contact_id"],
                 summary="A person took over this conversation from the agent")


def resume(msg: Any, actor: Actor, agency_id: int, client_id: int, workflow_id: int, run_id: int) -> None:
    """Give a taken-over conversation back to the agent: it listens again for their next reply (a new listen window)."""
    import json
    crm = msg.crm
    agents._may_send(crm, actor, agency_id, client_id)
    with crm.transaction() as conn:
        run = _run(conn, agency_id, client_id, workflow_id, run_id)
        last = conn.execute("SELECT * FROM agent_jobs WHERE run_id = ? AND status = 'sent' ORDER BY id DESC LIMIT 1",
                            (run_id,)).fetchone()
        if run["status"] == "active" or TAKEN not in str(run["note"] or "") or last is None:
            raise Invalid("This conversation is not paused.")
        wf = _agent(conn, agency_id, client_id, workflow_id)
        if not wf["active"]:
            raise Invalid("This agent is off. Turn it on first.")
        steps = json.loads(wf["steps"] or "[]")
        step = steps[last["step_index"]] if last["step_index"] < len(steps) else {}
        now = workflows._now(crm)
        conn.execute("UPDATE workflow_runs SET status = 'active', step = ?, next_at = ?, note = '', finished_at = '' "
                     "WHERE id = ?", (last["step_index"], agents.PARKED, run_id))
        if agents._listen(conn, dict(last) | {"turn": min(int(last["turn"]), int(step.get("replies") or 0))}, step,
                          now) is None:
            raise Invalid("This agent does not answer replies any more.")
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=uuid.uuid4().hex, actor=str(actor),
                 action="agent.resume", target_type="contact", target_id=run["contact_id"],
                 summary="The agent answers this conversation again")


def recent(msg: Any, actor: Actor, agency_id: int, client_id: int, workflow_id: int, limit: int = 10) -> list[dict[str, Any]]:
    """This agent's latest outreach runs, newest first: id, who, status word."""
    crm = msg.crm

    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT r.*, k.email, k.first_name, k.last_name FROM workflow_runs r JOIN contacts k ON k.id = r.contact_id "
            "JOIN activity a ON a.target_type = 'workflow_run' AND a.target_id = r.id AND a.action = ? "
            "WHERE r.workflow_id = ? AND r.client_id = ? AND r.agency_id = ? ORDER BY r.id DESC LIMIT ?",
            (ACTION, workflow_id, client_id, agency_id, limit)).fetchall()
        out = []
        for r in rows:
            jobs = [dict(j) for j in conn.execute("SELECT id, status, turn, reason, listen_until FROM agent_jobs WHERE "
                                                  "run_id = ? ORDER BY id", (r["id"],))]
            out.append({"id": r["id"], "email": r["email"], "status": _status(conn, r, jobs, stamp(utc_naive(msg.now())))[0]})
        return out
    return crm._read(actor, agency_id, go, client_id=client_id)


def first_message(conn: sqlite3.Connection, job: Any) -> bool:
    """The first message of an outreach run: a member always reviews it, whatever the agent's own approve choice."""
    return not int(job["turn"]) and is_outreach(conn, int(job["run_id"]))


__all__ = ["ACTION", "TAKEN", "first_message", "is_outreach", "problems", "recent", "resume", "send", "start",
           "take_over", "view"]

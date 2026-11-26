"""Waiting drafts a client login may decide from the phone app (UI revamp phase 4, spec 9, 2026-11-26).

A "client" login (the business owner) may send or skip its own business's waiting drafts only while they are approve
each now: a Sol suggestion while the client's Sol mode is "suggest", or an agent draft whose automation is on and whose
AI step still asks a person to approve each message. Any other role is unaffected here (members keep their own rules).
Another business answers NotFound through the CRM's normal read scope."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid
from gambit.crm.service import CrmService, Principal

AI_STEPS = ("ai_text", "ai_email")


def _sol_ok(conn: sqlite3.Connection, job: Any) -> bool:
    row = conn.execute("SELECT mode FROM ai_reply_settings WHERE client_id = ?", (job["client_id"],)).fetchone()
    return job["status"] == "suggested" and row is not None and row["mode"] == "suggest"


def _agent_ok(conn: sqlite3.Connection, job: Any) -> bool:
    if job["status"] != "draft":
        return False
    flow = conn.execute("SELECT active, steps FROM workflows WHERE id = ?", (job["workflow_id"],)).fetchone()
    if flow is None or not flow["active"]:
        return False
    steps = json.loads(flow["steps"] or "[]")
    idx = int(job["step_index"])
    return idx < len(steps) and steps[idx].get("type") in AI_STEPS and bool(steps[idx].get("approve"))


def require_client_rule(conn: sqlite3.Connection, p: Principal, kind: str, job: Any) -> None:
    """For a client login: ``draft.decide`` and an approve each draft, else Forbidden. Other roles: nothing."""
    if p is None or p.role != "client":
        return
    if "draft.decide" not in p.allowed:
        raise Forbidden("draft.decide")
    if job["status"] not in ("suggested", "draft"):   # review I1: a double tap gets a notice, not a 404
        raise Invalid("This one was already sent or skipped.")
    ok = _sol_ok(conn, job) if kind == "sol" else _agent_ok(conn, job) if kind == "agent" else False
    if not ok:
        raise Forbidden("draft.decide")


def for_app(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
    """Both kinds waiting for this client, filtered by the client rule, newest first. Each: kind, id, conversation_id,
    first_name, last_name, channel, subject, text."""
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        if "message.read" not in p.allowed:
            raise Forbidden("message.read")
        out: list[dict[str, Any]] = []
        for job in conn.execute(
                "SELECT j.*, k.first_name, k.last_name FROM ai_reply_jobs j JOIN conversations v ON v.id = j.conversation_id "
                "JOIN contacts k ON k.id = v.contact_id WHERE j.client_id = ? AND j.status = 'suggested'", (client_id,)):
            if p.role == "client" and not ("draft.decide" in p.allowed and _sol_ok(conn, job)):
                continue
            out.append({"kind": "sol", "id": job["id"], "conversation_id": job["conversation_id"], "first_name": job["first_name"],
                        "last_name": job["last_name"], "channel": job["channel"], "subject": "", "text": job["draft"],
                        "created_at": job["created_at"]})
        for job in conn.execute(
                "SELECT j.*, k.first_name, k.last_name, v.id AS conversation_id FROM agent_jobs j JOIN contacts k ON "
                "k.id = j.contact_id LEFT JOIN conversations v ON v.client_id = j.client_id AND v.contact_id = j.contact_id "
                "WHERE j.client_id = ? AND j.status = 'draft'", (client_id,)):
            if p.role == "client" and not ("draft.decide" in p.allowed and _agent_ok(conn, job)):
                continue
            out.append({"kind": "agent", "id": job["id"], "conversation_id": job["conversation_id"],
                        "first_name": job["first_name"], "last_name": job["last_name"], "channel": job["channel"],
                        "subject": job["subject"], "text": job["body"], "created_at": job["created_at"]})
        return sorted(out, key=lambda d: (d["created_at"], d["id"]), reverse=True)
    return crm._read(actor, agency_id, go, client_id=client_id)


def stored_text(crm: CrmService, actor: Actor, agency_id: int, client_id: int, kind: str, job_id: int) -> tuple[str, str]:
    """(body, subject) of a waiting draft, read under the same rule (spec 9.3: an absent body sends what is stored)."""
    def go(conn: sqlite3.Connection, p: Principal) -> tuple[str, str]:
        from gambit.crm.errors import NotFound
        table = "ai_reply_jobs" if kind == "sol" else "agent_jobs"
        job = conn.execute(f"SELECT * FROM {table} WHERE id = ? AND client_id = ?", (job_id, client_id)).fetchone()
        if job is None:
            raise NotFound()
        require_client_rule(conn, p, kind, job)
        return (job["draft"], "") if kind == "sol" else (job["body"], job["subject"])
    return crm._read(actor, agency_id, go, client_id=client_id)


def customer_zone(crm: CrmService, actor: Actor, agency_id: int, client_id: int, kind: str, job_id: int) -> str:
    """Review I2: the zone the queue holds a message by (the customer's area code, else the business's own zone)."""
    from gambit.messaging.rules import zone_for

    def go(conn: sqlite3.Connection, p: Principal) -> str:
        if kind == "sol":
            row = conn.execute("SELECT k.phone, a.timezone FROM ai_reply_jobs j JOIN conversations v ON v.id = j.conversation_id "
                               "JOIN contacts k ON k.id = v.contact_id JOIN client_accounts a ON a.id = j.client_id "
                               "WHERE j.id = ? AND j.client_id = ?", (job_id, client_id)).fetchone()
        else:
            row = conn.execute("SELECT k.phone, a.timezone FROM agent_jobs j JOIN contacts k ON k.id = j.contact_id "
                               "JOIN client_accounts a ON a.id = j.client_id WHERE j.id = ? AND j.client_id = ?",
                               (job_id, client_id)).fetchone()
        return zone_for(row["phone"], row["timezone"]) if row is not None else "UTC"
    return crm._read(actor, agency_id, go, client_id=client_id)

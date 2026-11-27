"""One inbox for the whole agency (Stage 5, 2026-11-27; plan docs/superpowers/plans/2026-11-27-one-inbox.md).

``answer``: conversations across the member's visible, active businesses, newest first: who is waiting (unread, a Sol
suggestion or an agent draft, as the per business Answer counts), the member's own (assigned to them) or everyone,
filtered by business and channel. ``assign``: give a conversation to a member who can see its business. ``digest``:
what happened since the member last opened Today. Every read and write goes through the service's principal, so a
hidden business, another agency or a member without ``message.read`` sees nothing."""

from __future__ import annotations

import logging
import sqlite3
import uuid
from typing import Any

from gambit.crm import today
from gambit.crm.errors import Forbidden, NotFound

log = logging.getLogger(__name__)
PAGE = 50
SHOWS = ("waiting", "mine", "all")
CHANNELS = ("sms", "email", "call")


def _visible(conn: sqlite3.Connection, p: Any, agency_id: int) -> list[sqlite3.Row]:
    rows = conn.execute("SELECT id, name, timezone FROM client_accounts WHERE agency_id = ? AND archived_at = '' "
                        "ORDER BY lower(name), id", (agency_id,)).fetchall()
    return [r for r in rows if p.clients is None or r["id"] in p.clients]


def _members(conn: sqlite3.Connection, agency_id: int) -> dict[str, str]:
    return {r[0]: r[1] for r in conn.execute("SELECT user_id, email FROM members WHERE agency_id = ? AND user_id <> ''",
                                             (agency_id,))}


def answer(svc: Any, actor: Any, agency_id: int, *, show: str = "waiting", client_id: int | None = None,
           channel: str | None = None, page: int = 1, skip: frozenset[int] = frozenset()) -> dict[str, Any]:
    """``{"rows", "more", "clients"}``; ``clients`` are the businesses the filter offers (only the member's own).
    ``skip``: businesses left out (the sample, review M4). An agent draft to someone with no conversation yet shows on
    the business's own Answer and on Agents, not here (review M3: this list is conversations)."""
    show = show if show in SHOWS else "waiting"
    channel = channel if channel in CHANNELS else None
    page = max(1, min(int(page or 1), 10_000))
    me = str(actor.id)

    def go(conn: sqlite3.Connection, p: Any) -> dict[str, Any]:
        if "message.read" not in p.allowed:
            raise Forbidden("message.read")
        clients = [r for r in _visible(conn, p, agency_id) if r["id"] not in skip]
        ids = [r["id"] for r in clients if client_id is None or r["id"] == client_id]
        if not ids:
            return {"rows": [], "more": False, "clients": [dict(r) for r in clients]}
        marks = ",".join("?" * len(ids))
        sql = ("SELECT v.id, v.client_id, v.contact_id, v.last_message_at, v.unread, v.assigned_to, c.first_name, "
               "c.last_name, c.company, c.email, c.phone FROM conversations v JOIN contacts c ON c.id = v.contact_id "
               f"WHERE v.client_id IN ({marks})")
        args: list[Any] = list(ids)
        if show == "waiting":
            sql += (" AND (v.unread > 0 OR v.id IN (SELECT conversation_id FROM ai_reply_jobs WHERE status = 'suggested') "
                    "OR EXISTS (SELECT 1 FROM agent_jobs j WHERE j.status = 'draft' AND j.client_id = v.client_id AND "
                    "j.contact_id = v.contact_id))")
        elif show == "mine":
            sql += " AND v.assigned_to = ?"
            args.append(me)
        if channel in ("sms", "email"):
            sql += " AND EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = v.id AND m.channel = ?)"
            args.append(channel)
        elif channel == "call":
            sql += " AND EXISTS (SELECT 1 FROM calls k WHERE k.conversation_id = v.id)"
        sql += " ORDER BY v.last_message_at DESC, v.id DESC LIMIT ? OFFSET ?"
        found = conn.execute(sql, (*args, PAGE + 1, (page - 1) * PAGE)).fetchall()
        more = len(found) > PAGE
        found = found[:PAGE]
        names = {r["id"]: r["name"] for r in clients}
        zones = {r["id"]: r["timezone"] or "America/Los_Angeles" for r in clients}
        newest = today._newest_from_customer(conn, [r["id"] for r in found])
        who = _members(conn, agency_id)
        rows = [{"conversation_id": r["id"], "client_id": r["client_id"], "client_name": names[r["client_id"]],
                 "name": today._person(r), "unread": bool(r["unread"]), "at": r["last_message_at"],
                 "preview": today._what_they_did(newest[r["id"]], zones[r["client_id"]]) if r["id"] in newest else "",
                 "assigned": "" if not r["assigned_to"] else "you" if r["assigned_to"] == me
                 else who.get(r["assigned_to"], "someone who left")} for r in found]
        return {"rows": rows, "more": more, "clients": [dict(r) for r in clients]}
    return svc._read(actor, agency_id, go)


def _assignable(conn: sqlite3.Connection, agency_id: int, client_id: int) -> dict[str, str]:
    """user id to email: owners, admins and staff of this agency who can see this business."""
    return {r[0]: r[1] for r in conn.execute(
        "SELECT m.user_id, m.email FROM members m WHERE m.agency_id = ? AND m.user_id <> '' AND (m.role IN "
        "('owner', 'admin') OR (m.role = 'staff' AND (m.all_clients = 1 OR EXISTS (SELECT 1 FROM member_clients x "
        "WHERE x.member_id = m.id AND x.client_id = ?)))) ORDER BY lower(m.email)", (agency_id, client_id))}


def assignment(svc: Any, actor: Any, agency_id: int, client_id: int, conversation_id: int) -> dict[str, Any]:
    """For the conversation page: ``{"assigned_to", "label", "people": [(user_id, email)], "can"}``."""
    me = str(actor.id)

    def go(conn: sqlite3.Connection, p: Any) -> dict[str, Any]:
        row = conn.execute("SELECT assigned_to FROM conversations WHERE id = ? AND client_id = ?",
                           (conversation_id, client_id)).fetchone()
        if row is None:
            raise NotFound()
        people = _assignable(conn, agency_id, client_id)
        current = row["assigned_to"]
        label = "" if not current else "you" if current == me else _members(conn, agency_id).get(current, "someone who left")
        return {"assigned_to": current, "label": label, "can": "message.send" in p.allowed and not p.is_agent,
                "people": [(uid, email) for uid, email in people.items() if uid != me],
                "stale": bool(current) and current != me and current not in people}   # review I2: keep them on Assign
    return svc._read(actor, agency_id, go, client_id=client_id)


def _remember(svc: Any, member_id: int, now: str) -> None:
    """Review I1: one short write of its own after the counts were read."""
    with svc.transaction() as conn:
        conn.execute("UPDATE members SET today_seen_at = ? WHERE id = ?", (now, member_id))


def _digest_counts(svc: Any, actor: Any, agency_id: int, features: Any, skip: frozenset[int]) -> tuple[Any, str, list]:
    def go(conn: sqlite3.Connection, p: Any) -> tuple[Any, str, list]:
        if p.is_agent or p.member_id is None:
            return None, "", []
        row = conn.execute("SELECT today_seen_at FROM members WHERE id = ?", (p.member_id,)).fetchone()
        since = (row[0] if row else "") or ""
        ids = [r["id"] for r in _visible(conn, p, agency_id) if r["id"] not in skip]
        if not since or not ids:
            return p.member_id, since, []
        marks = ",".join("?" * len(ids))
        cut = since[:19]
        out: list[dict[str, Any]] = []

        def count(sql: str) -> int:
            return int(conn.execute(sql.format(marks=marks), (*ids, cut)).fetchone()[0])
        if features.messaging and "message.read" in p.allowed:
            n = count("SELECT COUNT(*) FROM messages WHERE client_id IN ({marks}) AND direction = 'in' AND substr(at, 1, 19) > ?")
            out.append({"n": n, "word": "new reply" if n == 1 else "new replies", "what": "replies"})
        if features.capture:
            n = count("SELECT COUNT(*) FROM appointments WHERE client_id IN ({marks}) AND status IN ('requested', 'booked') "
                      "AND substr(created_at, 1, 19) > ?")
            out.append({"n": n, "word": "booking" if n == 1 else "bookings", "what": "bookings"})
        if features.money and "billing.manage" in p.allowed:
            n = count("SELECT COUNT(*) FROM payments WHERE client_id IN ({marks}) AND substr(at, 1, 19) > ?")
            out.append({"n": n, "word": "payment" if n == 1 else "payments", "what": "payments"})
        if features.ai_agents and features.messaging and "message.send" in p.allowed:
            n = count("SELECT COUNT(*) FROM agent_jobs WHERE client_id IN ({marks}) AND status = 'draft' AND "
                      "substr(created_at, 1, 19) > ?")
            out.append({"n": n, "word": "agent draft" if n == 1 else "agent drafts", "what": "drafts"})
        return p.member_id, since, [o for o in out if o["n"]]
    return svc._read(actor, agency_id, go)


def assign(svc: Any, actor: Any, agency_id: int, client_id: int, conversation_id: int, to: str) -> str:
    """Assign to ``to`` ("me", a member's user id, or "" for nobody). Returns the plain words for the notice."""
    if to == "keep":   # review I2: the current holder left or lost access; Assign without a change keeps them
        return "Nothing changed."
    with svc.transaction() as conn:
        p = svc._principal(conn, actor, agency_id)
        if not p.allowed:
            raise NotFound()
        if svc._client(conn, p, client_id)["archived_at"]:   # a hidden or other agency's business: NotFound
            raise NotFound()   # review M7: archived businesses are out of Answer, and out of reach here too
        if conn.execute("SELECT 1 FROM conversations WHERE id = ? AND client_id = ?",
                        (conversation_id, client_id)).fetchone() is None:
            raise NotFound()
        if "message.send" not in p.allowed or p.is_agent:
            raise Forbidden("message.send")
        target = str(actor.id) if to == "me" else str(to or "")
        people = _assignable(conn, agency_id, client_id)
        if target and target not in people:
            return "Pick someone on your team who can see this business."
        conn.execute("UPDATE conversations SET assigned_to = ? WHERE id = ?", (target, conversation_id))
        words = "nobody" if not target else "you" if target == str(actor.id) else people[target]
        svc._log(conn, agency_id=agency_id, client_id=client_id, batch_id=uuid.uuid4().hex, actor=str(actor),
                 action="conversation.assign", target_type="conversation", target_id=conversation_id,
                 summary=f"Assigned to {words}")
        return "Assigned to you." if words == "you" else "Assigned to nobody." if not target else f"Assigned to {words}."


def digest(svc: Any, actor: Any, agency_id: int, features: Any, skip: frozenset[int] = frozenset()) -> list[dict[str, Any]]:
    """What happened since this member last opened Today, then remember now. ``[{"n", "word", "what"}]`` with ``what`` in
    replies, bookings, payments, drafts; empty on the first visit or when nothing happened. ``skip``: businesses left out
    (the sample). Review I1: the counts are a read; saving the time is a short write of its own, and a busy database
    only means the next visit counts from the older time (Today never fails over it)."""
    member_id, _since, out = _digest_counts(svc, actor, agency_id, features, skip)
    if member_id is not None:
        try:
            _remember(svc, member_id, svc._now())
        except sqlite3.OperationalError:
            log.info("Today could not save when member %s last looked", member_id)
    return out

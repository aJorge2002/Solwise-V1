"""Read-only views for the messaging pages: usage and cost per client and for the agency, and the health page.
Usage and health are for owners and admins only. Nothing here shows a stored secret."""

from __future__ import annotations

import sqlite3
from typing import Any

from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden
from gambit.crm.service import Principal
from gambit.messaging import events
from gambit.messaging.rules import utc_naive

KIND_LABELS = {"sms_out": "Texts sent", "sms_in": "Texts received", "email_out": "Emails sent", "number": "Phone numbers",
               "call": "Calls", "a2p": "Texting registration", "a2p_monthly": "Texting campaign (monthly)"}


def _admin(p: Principal) -> None:
    if p.is_agent or "messaging.setup" not in p.allowed:
        raise Forbidden("messaging.setup")


def _months(now: str) -> tuple[str, str]:
    this = now[:7]
    year, month = int(this[:4]), int(this[5:7])
    last = f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"
    return this, last


def _usage(conn: sqlite3.Connection, where: str, args: tuple[Any, ...], months: tuple[str, str]) -> list[dict[str, Any]]:
    out = []
    for month in months:
        rows = [dict(r) for r in conn.execute(
            f"SELECT kind, SUM(quantity) AS quantity, SUM(cost_micro) AS cost_micro FROM usage WHERE {where} AND month = ? "
            "GROUP BY kind ORDER BY kind", (*args, month))]
        for r in rows:
            r["label"] = KIND_LABELS.get(r["kind"], r["kind"].replace("_", " ").capitalize())
        out.append({"month": month, "rows": rows, "total_micro": sum(r["cost_micro"] for r in rows)})
    return out


def client_usage(rt: Any, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        _admin(p)
        return _usage(conn, "client_id = ?", (client_id,), _months(rt.msg.now()))
    return rt.crm._read(actor, agency_id, go, client_id=client_id)


def agency_usage(rt: Any, actor: Actor, agency_id: int) -> dict[str, Any]:
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        _admin(p)
        months = _months(rt.msg.now())
        clients = []
        for c in conn.execute("SELECT id, name FROM client_accounts WHERE agency_id = ? ORDER BY lower(name), id",
                              (agency_id,)):
            if p.clients is not None and c["id"] not in p.clients:
                continue
            totals = [conn.execute("SELECT COALESCE(SUM(cost_micro), 0) FROM usage WHERE client_id = ? AND month = ?",
                                   (c["id"], m)).fetchone()[0] for m in months]
            if any(totals):
                clients.append({"id": c["id"], "name": c["name"], "totals": totals})
        return {"months": months, "clients": clients, "summary": _usage(conn, "agency_id = ?", (agency_id,), months)}
    return rt.crm._read(actor, agency_id, go)


def health(rt: Any, actor: Actor, agency_id: int) -> dict[str, Any]:
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        _admin(p)

        def count(sql: str) -> int:
            return int(conn.execute(sql, (agency_id,)).fetchone()[0])
        lease = conn.execute("SELECT heartbeat_at FROM worker_lease WHERE id = 1").fetchone()
        beat = lease["heartbeat_at"] if lease else ""
        age = int((utc_naive(rt.msg.now()) - utc_naive(beat)).total_seconds()) if beat else None
        return {"heartbeat_at": beat, "heartbeat_age": age, "stale": rt.heartbeat_stale(), "mode": rt.config.mode,
                "worker_here": rt.worker._thread is not None,
                "queued": count("SELECT COUNT(*) FROM outbox WHERE agency_id = ? AND status = 'queued'"),
                "sending": count("SELECT COUNT(*) FROM outbox WHERE agency_id = ? AND status = 'sending'"),
                "failed": count("SELECT COUNT(*) FROM outbox WHERE agency_id = ? AND status = 'failed'"),
                "failed_hooks": events.failed_for_agency(conn, agency_id),   # this agency's only (phase 2)
                "last_webhook": events.last_for_agency(conn, agency_id),
                "unmatched": [dict(r) for r in conn.execute(
                    "SELECT id, sender, subject, received_at FROM unmatched_email WHERE agency_id = ? "
                    "ORDER BY received_at DESC, id DESC LIMIT 50", (agency_id,))]}
    return rt.crm._read(actor, agency_id, go)

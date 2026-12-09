"""This month's results on Today (2026-11-26, before the first client): your leads found and first emails sent (your own
Leads), new clients (working, not archived) and money paid (with money on and billing allowed). 2026-12-09: also follow
ups sent, leads won (clients made from a lead), emails received and AI answers sent (agents and Sol), also shown on
Client reports. Replies to Leads emails land in the agency's Gmail, so they are not counted. Recorded numbers only,
in UTC months like the client band (ruling P5). Read only; any trouble hides the band instead of breaking Today."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import closing
from typing import Any

from gambit.crm import phases

log = logging.getLogger(__name__)


def month_results(svc: Any, agency_id: int, can: Any, outreach_store: Callable[[], Any] | None, owner_id: str,
                  visible: list[dict[str, Any]], money_on: bool) -> dict[str, Any] | None:
    month = svc._now()[:7]
    out: dict[str, Any] = {"month": month}
    try:
        working = [c for c in visible if not c.get("archived_at") and c.get("phase") in phases.WORKING]   # review 2
        out["new_clients"] = sum(1 for c in working if str(c.get("created_at") or "")[:7] == month)
        ids = [int(c["id"]) for c in visible]
        if money_on and "billing.manage" in can and ids:   # review 3: as the client band, money on and billing allowed
            with closing(svc.store.connect()) as conn:
                marks = ",".join("?" * len(ids))
                row = conn.execute(f"SELECT COALESCE(SUM(amount_cents), 0) FROM payments WHERE agency_id = ? AND client_id IN "
                                   f"({marks}) AND substr(at, 1, 7) = ?", (agency_id, *ids, month)).fetchone()
            out["paid_cents"] = int(row[0] or 0)
        # 2026-12-09: won leads, emails received and AI answers, for the clients this member sees
        out["won"] = out["emails_in"] = out["ai_answers"] = 0
        if ids:
            with closing(svc.store.connect()) as conn:
                marks = ",".join("?" * len(ids))
                scope = f"agency_id = ? AND client_id IN ({marks})"
                out["won"] = int(conn.execute(
                    f"SELECT COUNT(DISTINCT client_id) FROM contacts WHERE {scope} AND source = 'outreach' AND "
                    "substr(created_at, 1, 7) = ?", (agency_id, *ids, month)).fetchone()[0])
                out["emails_in"] = int(conn.execute(
                    f"SELECT COUNT(*) FROM messages WHERE {scope} AND channel = 'email' AND direction = 'in' AND "
                    "substr(at, 1, 7) = ?", (agency_id, *ids, month)).fetchone()[0])
                out["ai_answers"] = sum(int(conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE {scope} AND status = 'sent' AND substr(updated_at, 1, 7) = ?",
                    (agency_id, *ids, month)).fetchone()[0]) for table in ("agent_jobs", "ai_reply_jobs"))
        out["leads"], out["emails"], out["followups"] = 0, 0, 0
        store = outreach_store() if outreach_store is not None and owner_id else None   # review 1: inside the guard
        if store is not None:
            with closing(store._open()) as conn:
                out["leads"] = int(conn.execute(
                    "SELECT COUNT(*) FROM prospects WHERE owner_id = ? AND substr(created_at, 1, 7) = ? AND "
                    "json_extract(details, '$.lead') = 1", (owner_id, month)).fetchone()[0])
                out["emails"] = int(conn.execute(
                    "SELECT COUNT(*) FROM sends WHERE owner_id = ? AND status = 'sent' AND substr(created_at, 1, 7) = ?",
                    (owner_id, month)).fetchone()[0])
                out["followups"] = int(conn.execute(
                    "SELECT COUNT(*) FROM followups WHERE owner_id = ? AND status = 'sent' AND substr(finished_at, 1, 7) = ?",
                    (owner_id, month)).fetchone()[0])
    except Exception as error:   # noqa: BLE001 - the band never breaks Today
        log.warning("Today's results band could not be read (%s)", type(error).__name__)
        return None
    return out

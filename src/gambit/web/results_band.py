"""This month's results on Today (2026-11-26, before the first client): your leads found and first emails sent (your own
Leads), new clients (working, not archived) and money paid (with money on and billing allowed). Recorded numbers only,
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
        out["leads"], out["emails"] = 0, 0
        store = outreach_store() if outreach_store is not None and owner_id else None   # review 1: inside the guard
        if store is not None:
            with closing(store._open()) as conn:
                out["leads"] = int(conn.execute(
                    "SELECT COUNT(*) FROM prospects WHERE owner_id = ? AND substr(created_at, 1, 7) = ? AND "
                    "json_extract(details, '$.lead') = 1", (owner_id, month)).fetchone()[0])
                out["emails"] = int(conn.execute(
                    "SELECT COUNT(*) FROM sends WHERE owner_id = ? AND status = 'sent' AND substr(created_at, 1, 7) = ?",
                    (owner_id, month)).fetchone()[0])
    except Exception as error:   # noqa: BLE001 - the band never breaks Today
        log.warning("Today's results band could not be read (%s)", type(error).__name__)
        return None
    return out

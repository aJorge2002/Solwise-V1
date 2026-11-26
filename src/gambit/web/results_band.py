"""This month's results on Today (2026-11-26, before the first client): leads found, first emails sent, new clients
and money paid, recorded numbers only. Read only; any trouble hides the band instead of breaking Today."""

from __future__ import annotations

import logging
from contextlib import closing
from typing import Any

log = logging.getLogger(__name__)


def month_results(svc: Any, actor: Any, agency_id: int, can: Any, outreach_store: Any, owner_id: str) -> dict[str, Any] | None:
    month = svc._now()[:7]
    out: dict[str, Any] = {"month": month}
    try:
        visible = [c for c in svc.visible_clients(actor, agency_id, include_archived=True)]
        ids = [int(c["id"]) for c in visible]
        out["new_clients"] = sum(1 for c in visible if str(c.get("created_at") or "")[:7] == month)
        if "billing.manage" in can and ids:
            with closing(svc.store.connect()) as conn:
                marks = ",".join("?" * len(ids))
                row = conn.execute(f"SELECT COALESCE(SUM(amount_cents), 0) FROM payments WHERE agency_id = ? AND client_id IN "
                                   f"({marks}) AND substr(at, 1, 7) = ?", (agency_id, *ids, month)).fetchone()
            out["paid_cents"] = int(row[0] or 0)
        out["leads"], out["emails"] = 0, 0
        if outreach_store is not None and owner_id:
            with closing(outreach_store._open()) as conn:
                out["leads"] = int(conn.execute(
                    "SELECT COUNT(*) FROM prospects WHERE owner_id = ? AND substr(created_at, 1, 7) = ? AND "
                    "json_extract(details, '$.lead') = 1", (owner_id, month)).fetchone()[0])
                out["emails"] = int(conn.execute(
                    "SELECT COUNT(*) FROM sends WHERE owner_id = ? AND status = 'sent' AND substr(created_at, 1, 7) = ?",
                    (owner_id, month)).fetchone()[0])
    except Exception:   # noqa: BLE001 - the band never breaks Today
        log.info("Today's results band could not be read")
        return None
    return out

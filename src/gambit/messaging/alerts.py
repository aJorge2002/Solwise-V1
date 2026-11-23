"""Problems the agency owners hear about by email, each reason at most once an hour."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import closing
from datetime import timedelta

from gambit.crm.store import CrmStore
from gambit.messaging.rules import stamp, utc_naive

HEARTBEAT_LIMIT = timedelta(minutes=2)
EVERY = timedelta(hours=1)


def reasons(store: CrmStore, now: str, *, check_heartbeat: bool) -> dict[str, str]:
    moment = utc_naive(now)
    found: dict[str, str] = {}
    with closing(store.connect()) as conn:
        lease = conn.execute("SELECT heartbeat_at FROM worker_lease WHERE id = 1").fetchone()
        if check_heartbeat and (lease is None or not lease["heartbeat_at"]
                                or moment - utc_naive(lease["heartbeat_at"]) > HEARTBEAT_LIMIT):
            found["worker"] = "The messaging worker has stopped: texts and emails are not being sent."
        recent = stamp(moment - timedelta(minutes=10))
        failed_hooks = conn.execute("SELECT COUNT(*) FROM webhook_events WHERE status = 'failed' AND received_at >= ?",
                                    (recent,)).fetchone()[0]
        if failed_hooks > 5:
            found["webhooks"] = f"{failed_hooks} incoming Twilio or Amazon events failed in the last 10 minutes."
        hour = stamp(moment - EVERY)
        failed_sends = conn.execute("SELECT COUNT(*) FROM outbox WHERE status = 'failed' AND claimed_at >= ?",
                                    (hour,)).fetchone()[0]
        if failed_sends:
            found["sends"] = f"{failed_sends} messages could not be sent in the last hour."
    return found


def run(store: CrmStore, *, now: str, notify: Callable[[list[str]], None], check_heartbeat: bool = True) -> list[str]:
    """Send what is due (once an hour per reason); returns what was sent."""
    found = reasons(store, now, check_heartbeat=check_heartbeat)
    if not found:
        return []
    moment = utc_naive(now)
    with closing(store.connect()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT alerts FROM worker_lease WHERE id = 1").fetchone()
        if row is None:
            conn.execute("INSERT INTO worker_lease (id) VALUES (1)")
            sent_at: dict[str, str] = {}
        else:
            sent_at = json.loads(row["alerts"] or "{}")
        due = [key for key in found if key not in sent_at or moment - utc_naive(sent_at[key]) >= EVERY]
        for key in due:
            sent_at[key] = now
        conn.execute("UPDATE worker_lease SET alerts = ? WHERE id = 1", (json.dumps(sent_at),))
        conn.execute("COMMIT")
    messages = [found[key] for key in due]
    if messages:
        notify(messages)
    return messages

"""Problems the agency owners hear about by email, each reason at most once an hour.

Phase 2 (2026-11-23): ``run_agencies`` splits the reasons by agency (failed sends and failed webhook events count only
toward the agency they belong to; a stopped worker concerns every agency with messaging set up), and remembers what it
sent per agency. ``run`` is the older single list, kept for callers that have one recipient."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timedelta

from gambit.crm.store import CrmStore
from gambit.messaging import events
from gambit.messaging.rules import stamp, utc_naive

HEARTBEAT_LIMIT = timedelta(minutes=2)
EVERY = timedelta(hours=1)


def reasons(store: CrmStore, now: str, *, check_heartbeat: bool, only_heartbeat: bool = False) -> dict[str, str]:
    moment = utc_naive(now)
    found: dict[str, str] = {}
    with closing(store.connect()) as conn:
        lease = conn.execute("SELECT heartbeat_at FROM worker_lease WHERE id = 1").fetchone()
        if check_heartbeat and (lease is None or not lease["heartbeat_at"]
                                or moment - utc_naive(lease["heartbeat_at"]) > HEARTBEAT_LIMIT):
            found["worker"] = "The messaging worker has stopped: texts and emails are not being sent."
        if only_heartbeat:
            return found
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


def run(store: CrmStore, *, now: str, notify: Callable[[list[str]], None], check_heartbeat: bool = True,
        only_heartbeat: bool = False) -> list[str]:
    """Send what is due (once an hour per reason); returns what was sent."""
    found = reasons(store, now, check_heartbeat=check_heartbeat, only_heartbeat=only_heartbeat)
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


WORKER_STOPPED = "The messaging worker has stopped: texts and emails are not being sent."


def _stopped(conn: sqlite3.Connection, moment: datetime) -> bool:
    lease = conn.execute("SELECT heartbeat_at FROM worker_lease WHERE id = 1").fetchone()
    return lease is None or not lease["heartbeat_at"] or moment - utc_naive(lease["heartbeat_at"]) > HEARTBEAT_LIMIT


def reasons_by_agency(store: CrmStore, now: str, *, check_heartbeat: bool,
                      only_heartbeat: bool = False) -> dict[int, dict[str, str]]:
    """{agency id: {reason key: text}} for every agency with messaging set up."""
    moment = utc_naive(now)
    found: dict[int, dict[str, str]] = {}
    with closing(store.connect()) as conn:
        agencies = [r[0] for r in conn.execute("SELECT agency_id FROM agency_messaging ORDER BY agency_id")]
        stopped = check_heartbeat and _stopped(conn, moment)
        recent, hour = stamp(moment - timedelta(minutes=10)), stamp(moment - EVERY)
        for agency_id in agencies:
            mine: dict[str, str] = {}
            if stopped:
                mine["worker"] = WORKER_STOPPED
            if not only_heartbeat:
                failed_hooks = events.failed_for_agency(conn, agency_id, recent)
                if failed_hooks > 5:
                    mine["webhooks"] = f"{failed_hooks} incoming Twilio or Amazon events failed in the last 10 minutes."
                failed_sends = conn.execute("SELECT COUNT(*) FROM outbox WHERE agency_id = ? AND status = 'failed' AND "
                                            "claimed_at >= ?", (agency_id, hour)).fetchone()[0]
                if failed_sends:
                    mine["sends"] = f"{failed_sends} messages could not be sent in the last hour."
            if mine:
                found[agency_id] = mine
    return found


def run_agencies(store: CrmStore, *, now: str, notify_agency: Callable[[int, list[str]], None],
                 check_heartbeat: bool = False, only_heartbeat: bool = False) -> dict[int, list[str]]:
    """Tell each agency what is due for it (each reason once an hour per agency); returns what was sent."""
    found = reasons_by_agency(store, now, check_heartbeat=check_heartbeat, only_heartbeat=only_heartbeat)
    if not found:
        return {}
    moment = utc_naive(now)
    with closing(store.connect()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT alerts FROM worker_lease WHERE id = 1").fetchone()
        if row is None:
            conn.execute("INSERT INTO worker_lease (id) VALUES (1)")
            sent_at: dict[str, str] = {}
        else:
            sent_at = json.loads(row["alerts"] or "{}")
        due: dict[int, list[str]] = {}
        for agency_id, reasons in found.items():
            for key, text in reasons.items():
                mark = f"{agency_id}:{key}"
                if mark not in sent_at or moment - utc_naive(sent_at[mark]) >= EVERY:
                    sent_at[mark] = now
                    due.setdefault(agency_id, []).append(text)
        conn.execute("UPDATE worker_lease SET alerts = ? WHERE id = 1", (json.dumps(sent_at),))
        conn.execute("COMMIT")
    for agency_id, messages in due.items():
        notify_agency(agency_id, messages)
    return due

"""Webhook events kept before they are acted on: duplicates ignored, failures retried by the worker, kept 30 days.

The worker retries an event that failed, or one still "new" two minutes after it arrived (its web request died); a
fresh "new" event is still being handled by the web thread and is left alone. Retries are claimed atomically. Voice
events are never retried: their answer was due to Twilio within seconds, and Twilio's fallback already took the call."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import timedelta
from typing import Any

from gambit.crm.store import CrmStore
from gambit.messaging.rules import stamp, utc_naive

IN_FLIGHT = timedelta(minutes=2)
CLAIM_EXPIRES = timedelta(minutes=10)
NEVER_RETRY = ("voice", "voice_after", "whisper", "screen")
MAX_ATTEMPTS = 3


class EventStore:
    def __init__(self, store: CrmStore) -> None:
        self.store = store

    def _now(self) -> str:
        return stamp(utc_naive(self.store.clock()))

    def record(self, provider: str, event_id: str, kind: str, payload: dict[str, Any]) -> int | None:
        """The new event's id, or None when this provider event was already stored."""
        with closing(self.store.connect()) as conn:
            try:
                return int(conn.execute(
                    "INSERT INTO webhook_events (provider, event_id, kind, payload, received_at) VALUES (?, ?, ?, ?, ?)",
                    (provider, event_id, kind, json.dumps(payload), self._now())).lastrowid)
            except sqlite3.IntegrityError:
                return None

    def mark(self, event: int, status: str, error: str = "") -> None:
        with closing(self.store.connect()) as conn:
            conn.execute("UPDATE webhook_events SET status = ?, attempts = attempts + 1, error = ?, claimed_at = '', "
                         "payload = CASE WHEN ? = 'done' THEN '{}' ELSE payload END WHERE id = ?",
                         (status, error[:200], status, event))   # a handled event keeps no customer text

    def due_retries(self, limit: int = 20) -> list[dict[str, Any]]:
        """Claim (atomically) the events the worker should run again."""
        now = utc_naive(self._now())
        in_flight, expired = stamp(now - IN_FLIGHT), stamp(now - CLAIM_EXPIRES)
        skip = ", ".join("?" for _ in NEVER_RETRY)
        with closing(self.store.connect()) as conn:
            rows = conn.execute(
                "UPDATE webhook_events SET status = 'retrying', claimed_at = ? WHERE id IN (SELECT id FROM webhook_events "
                f"WHERE attempts < ? AND kind NOT IN ({skip}) AND (status = 'failed' OR (status = 'new' AND received_at < ?) "
                "OR (status = 'retrying' AND claimed_at < ?)) ORDER BY id LIMIT ?) RETURNING *",
                (stamp(now), MAX_ATTEMPTS, *NEVER_RETRY, in_flight, expired, limit)).fetchall()
        return sorted((dict(r) | {"payload": json.loads(r["payload"])} for r in rows), key=lambda e: e["id"])

    def failed_since(self, since: str) -> int:
        with closing(self.store.connect()) as conn:
            return conn.execute("SELECT COUNT(*) FROM webhook_events WHERE status = 'failed' AND received_at >= ?",
                                (since,)).fetchone()[0]

    def purge(self, older_than_days: int = 30) -> None:
        cutoff = stamp(utc_naive(self._now()) - timedelta(days=older_than_days))
        with closing(self.store.connect()) as conn:
            conn.execute("DELETE FROM webhook_events WHERE received_at < ?", (cutoff,))


# Phase 2 (2026-11-23): webhook events have no agency column (a schema change needs approval), so an event is tied to an
# agency through what it carries: the Twilio account that signed it (the agency's own account or one of its clients'
# sub-accounts) or the AWS account in the SNS topic. A handled event keeps no payload, so only failed or waiting ones
# can be counted this way.
_AGENCY_EVENTS = (
    "(e.provider = 'twilio' AND json_extract(e.payload, '$.AccountSid') IN ("
    "SELECT subaccount_sid FROM messaging_accounts WHERE agency_id = :agency AND subaccount_sid <> '' "
    "UNION SELECT twilio_sid FROM agency_messaging WHERE agency_id = :agency AND twilio_sid <> '')) OR "
    "(e.provider = 'sns' AND EXISTS (SELECT 1 FROM agency_messaging a WHERE a.agency_id = :agency AND "
    "a.aws_account_id <> '' AND instr(json_extract(e.payload, '$.TopicArn'), ':' || a.aws_account_id || ':') > 0))")


def failed_for_agency(conn: sqlite3.Connection, agency_id: int, since: str | None = None) -> int:
    """Failed webhook events that belong to this agency (since ``since`` when given)."""
    sql = f"SELECT COUNT(*) FROM webhook_events e WHERE e.status = 'failed' AND ({_AGENCY_EVENTS})"
    args: dict[str, Any] = {"agency": agency_id}
    if since is not None:
        sql += " AND e.received_at >= :since"
        args["since"] = since
    return int(conn.execute(sql, args).fetchone()[0])


def last_for_agency(conn: sqlite3.Connection, agency_id: int) -> str:
    """When this agency last heard from Twilio or Amazon: its newest kept event, incoming text, email or call."""
    found = [conn.execute(f"SELECT MAX(e.received_at) FROM webhook_events e WHERE {_AGENCY_EVENTS}",
                          {"agency": agency_id}).fetchone()[0],
             conn.execute("SELECT MAX(at) FROM messages WHERE agency_id = ? AND direction = 'in'", (agency_id,)).fetchone()[0],
             conn.execute("SELECT MAX(at) FROM calls WHERE agency_id = ?", (agency_id,)).fetchone()[0]]
    found = [f for f in found if f]
    return max(found, key=lambda v: utc_naive(v)) if found else ""

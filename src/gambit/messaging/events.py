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

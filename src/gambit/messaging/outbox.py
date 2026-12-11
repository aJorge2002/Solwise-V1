"""The send queue. A row is claimed atomically, re-checked (client, consent, channel) at send time, sent outside any
database transaction, and retried on passing failures (1, 5, 30 minutes; failed after 3 tries). A row stuck in
"sending" is checked with the provider before anything else happens, and is never sent twice.

Channels plug in: ``SENDERS[channel](conn, row, msg) -> provider id`` and optionally
``FINDERS[channel](conn, row, msg) -> provider id or None`` (has the provider already got it?)."""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from gambit.integrations.http import ProviderError
from gambit.messaging.rules import next_allowed, stamp, utc_naive, zone_for
from gambit.messaging.secrets import SealError

log = logging.getLogger(__name__)
Sender = Callable[[sqlite3.Connection, dict[str, Any], Any], str]
Finder = Callable[[sqlite3.Connection, dict[str, Any], Any], "str | None"]
SENDERS: dict[str, Sender] = {}
FINDERS: dict[str, Finder] = {}
MAINTENANCE: dict[str, Sender] = {}   # kind 'maintenance' rows (provider deletions), by channel
BACKOFF_MINUTES = (1, 5, 30)
MAX_ATTEMPTS = 3
STUCK_MINUTES = 10
_TURN = re.compile(r"t\d+")   # an agent reply turn's key suffix (agents.py: ":t1", ":t2", ...)
RETRY_CODES = {"network", "rate"}   # the request surely never landed: safe to send again
UNCERTAIN_CODES = {"timeout"}       # it may have landed: left in "sending" for recover_stuck to ask the provider


def _uncertain(error: ProviderError) -> bool:
    return error.code in UNCERTAIN_CODES or (error.status is not None and error.status >= 500)


def _sender(row: dict[str, Any]) -> Sender | None:
    return (SENDERS if row["kind"] == "message" else MAINTENANCE).get(row["channel"])


def claim_due(conn: sqlite3.Connection, now: str, limit: int = 20) -> list[dict[str, Any]]:
    """Claim due rows that something can send (a row whose channel has no sender yet waits without blocking others)."""
    ready = [("message", c) for c in SENDERS] + [("maintenance", c) for c in MAINTENANCE]
    if not ready:
        return []
    match = " OR ".join("(kind = ? AND channel = ?)" for _ in ready)
    # a suspended agency's rows stay queued and are not claimed, so they never crowd out other agencies' sends
    held = ("AND (kind <> 'message' OR agency_id NOT IN (SELECT agency_id FROM agency_controls WHERE suspended_at <> '')) "
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agency_controls'").fetchone()
            else "")
    rows = conn.execute(
        "UPDATE outbox SET status = 'sending', claimed_at = ? WHERE id IN (SELECT id FROM outbox WHERE status = 'queued' "
        f"AND send_after <= ? AND ({match}) {held}ORDER BY id LIMIT ?) RETURNING *",
        (now, now, *[v for pair in ready for v in pair], limit)).fetchall()
    return [dict(r) for r in rows]


def _finish(conn: sqlite3.Connection, row: dict[str, Any], status: str, error: str = "", provider_id: str = "") -> None:
    conn.execute("UPDATE outbox SET status = ?, error = ?, provider_id = COALESCE(NULLIF(?, ''), provider_id) WHERE id = ?",
                 (status, error[:200], provider_id, row["id"]))
    if row.get("message_id"):
        message_status = {"sent": "sent", "cancelled": "cancelled", "failed": "failed"}.get(status)
        if message_status:
            conn.execute("UPDATE messages SET status = ?, error = ?, provider_id = CASE WHEN ? <> '' THEN ? ELSE provider_id "
                         "END WHERE id = ?", (message_status, error[:200], provider_id, provider_id, row["message_id"]))


def _stale_reminder(conn: sqlite3.Connection, key: str) -> str | None:
    """An automation send (key ``wf:<run>:<step>:<channel>[:<appointment start>]``) whose run's appointment was
    cancelled, deleted or moved since it was queued: the reason it is dropped, else None (phase 2, belt and braces for a
    reminder after an overnight cancel)."""
    if not key.startswith("wf:"):
        return None
    parts = key.split(":", 4)   # the start time has colons of its own
    if len(parts) < 4 or not parts[1].isdigit():
        return None
    run = conn.execute("SELECT appointment_id FROM workflow_runs WHERE id = ?", (int(parts[1]),)).fetchone()
    queued_for = parts[4] if len(parts) == 5 else ""
    if _TURN.fullmatch(queued_for):   # an agent's reply turn (``:t1``), not an appointment start (live, 2026-12-07)
        queued_for = ""
    appt = conn.execute("SELECT status, start_utc FROM appointments WHERE id = ?",
                        (run["appointment_id"],)).fetchone() if run is not None and run["appointment_id"] else None
    if appt is None:
        return "appointment cancelled" if queued_for else None
    if appt["status"] == "cancelled":
        return "appointment cancelled"
    if queued_for and appt["start_utc"] != queued_for:
        return "appointment moved"
    return None


def cap_exempt(row: dict[str, Any]) -> bool:
    """Replies and appointment reminders (``wf:<run>:<step>:<channel>:<start>``) never wait behind a bulk backlog on
    the shared domain's daily cap (final review, 2026-12-07); they still count toward it."""
    key = str(row.get("idempotency_key") or "")
    return bool(row.get("is_reply")) or (key.startswith("wf:") and len(key.split(":", 4)) == 5)


def _held_by_shared_cap(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> bool:
    """2026-12-07: an email going out through the agency's shared domain. Past the client's daily cap it waits for the
    next UTC day (queued, with the reason), unless it is a reply or an appointment reminder; otherwise the row is marked
    ``via = 'shared'`` so it counts."""
    from gambit.messaging import email_send
    sender = email_send.sender_for(conn, row["client_id"])
    if sender is None or not sender.shared:
        if row.get("via"):
            conn.execute("UPDATE outbox SET via = '' WHERE id = ?", (row["id"],))
            row["via"] = ""
        return False
    now = utc_naive(msg.now())
    if not cap_exempt(row) and email_send.shared_sent_today(conn, row["client_id"], now.date().isoformat(),
                                    other_than=row["id"]) >= email_send.SHARED_DAILY_CAP:
        tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        conn.execute("UPDATE outbox SET status = 'queued', claimed_at = '', send_after = ?, error = ? WHERE id = ?",
                     (stamp(tomorrow), email_send.SHARED_CAP_REASON, row["id"]))
        return True
    conn.execute("UPDATE outbox SET via = 'shared' WHERE id = ?", (row["id"],))
    row["via"] = "shared"
    return False


def send_one(msg: Any, row: dict[str, Any]) -> None:
    crm = msg.crm
    # review R2: only messages wait for a suspended agency; provider deletions and notices still run
    if row.get("kind", "message") == "message" and hasattr(crm, "agency_active") and not crm.agency_active(row["agency_id"]):
        with crm.transaction() as conn:   # suspended: held in the queue (not failed); it goes once the agency is back
            conn.execute("UPDATE outbox SET status = 'queued', claimed_at = '' WHERE id = ? AND status = 'sending'",
                         (row["id"],))
        return
    with crm.transaction() as conn:
        current = conn.execute("SELECT * FROM outbox WHERE id = ? AND status = 'sending'", (row["id"],)).fetchone()
        if current is None:
            return   # deleted with its contact or client, or already handled
        row = dict(current)
        client = conn.execute("SELECT * FROM client_accounts WHERE id = ?", (row["client_id"],)).fetchone()
        if client is None or client["archived_at"]:
            _finish(conn, row, "cancelled", "client archived")
            return
        if row["automatic"]:   # automatic and agent sends wait for the allowed hours, also when due late or retried
            now = utc_naive(msg.now())
            person = conn.execute("SELECT phone FROM contacts WHERE id = ?", (row["contact_id"],)).fetchone()
            opening = next_allowed(now, zone_for(person["phone"] if person else "", client["timezone"]))
            if opening > now:
                conn.execute("UPDATE outbox SET status = 'queued', claimed_at = '', send_after = ? WHERE id = ?",
                             (stamp(opening), row["id"]))
                return
        if row["kind"] == "message":
            contact = conn.execute("SELECT * FROM contacts WHERE id = ?", (row["contact_id"],)).fetchone()
            problem = "contact archived" if contact is None or contact["archived_at"] else msg.send_problem(
                conn, row["agency_id"], row["client_id"], contact, row["channel"], is_reply=bool(row["is_reply"]))
            if problem:
                _finish(conn, row, "cancelled", problem)
                return
            stale = _stale_reminder(conn, row["idempotency_key"])
            if stale:
                _finish(conn, row, "cancelled", stale)
                return
            if row["channel"] == "email" and _held_by_shared_cap(conn, row, msg):
                return
        sender = _sender(row)
        if sender is None:
            conn.execute("UPDATE outbox SET status = 'queued', claimed_at = '' WHERE id = ?", (row["id"],))
            return
    try:
        with crm._reading() as read:
            provider_id = sender(read, row, msg)
    except ProviderError as error:
        attempts = row["attempts"] + 1
        with crm.transaction() as conn:
            if _uncertain(error):
                conn.execute("UPDATE outbox SET attempts = ?, error = ? WHERE id = ?", (attempts, error.code, row["id"]))
            elif error.code in RETRY_CODES and attempts < MAX_ATTEMPTS:
                retry = stamp(utc_naive(msg.now()) + timedelta(minutes=BACKOFF_MINUTES[attempts - 1]))
                conn.execute("UPDATE outbox SET status = 'queued', attempts = ?, send_after = ?, claimed_at = '', error = ? "
                             "WHERE id = ?", (attempts, retry, error.code, row["id"]))
            else:
                conn.execute("UPDATE outbox SET attempts = ? WHERE id = ?", (attempts, row["id"]))
                _finish(conn, row, "failed", f"provider said {error.code}")
        log.warning("Outbox row %s: send failed (%s), attempt %s", row["id"], error.code, attempts)
        return
    except SealError:   # a stored token or key this key cannot open: failed with a reason, never left in "sending"
        with crm.transaction() as conn:
            conn.execute("UPDATE outbox SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
            _finish(conn, row, "failed", "a stored Twilio or Amazon key could not be opened")
        log.warning("Outbox row %s: send failed (SealError)", row["id"])
        return
    with crm.transaction() as conn:
        conn.execute("UPDATE outbox SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
        _finish(conn, row, "sent", provider_id=provider_id or "")


def recover_stuck(msg: Any, now: str) -> None:
    """Rows in "sending" for 10 minutes: ask the provider (outside any write lock) whether it has them; never resend."""
    cutoff = stamp(utc_naive(now) - timedelta(minutes=STUCK_MINUTES))
    with msg.crm._reading() as read:
        stuck = [dict(r) for r in read.execute(
            "SELECT * FROM outbox WHERE status = 'sending' AND claimed_at <> '' AND claimed_at < ?", (cutoff,))]
    for row in stuck:
        found = row["provider_id"] or None
        finder = FINDERS.get(row["channel"]) if row["kind"] == "message" else None
        if found is None and finder is not None:
            try:
                with msg.crm._reading() as read:
                    found = finder(read, row, msg)
            except Exception as error:   # noqa: BLE001 - asked again on the next tick
                log.warning("Outbox row %s: could not ask the provider whether it was sent (%s)", row["id"],
                            getattr(error, "code", type(error).__name__))
                continue
        with msg.crm.transaction() as conn:
            if conn.execute("SELECT 1 FROM outbox WHERE id = ? AND status = 'sending'", (row["id"],)).fetchone() is None:
                continue   # handled meanwhile (or deleted with its contact)
            if found:
                _finish(conn, row, "sent", provider_id=found)
            else:
                _finish(conn, row, "failed", "uncertain whether it was sent; not sent again")

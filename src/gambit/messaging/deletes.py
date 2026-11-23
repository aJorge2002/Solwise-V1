"""What deleting a contact does in messaging (project 2, Task 10). Inside the same transaction as the CRM delete:
queue Twilio deletions of the contact's message bodies and call recordings (and stored inbound emails in S3) as outbox
"maintenance" rows that carry only provider ids, then remove every row that still names the contact: webhook events,
unmatched emails, the undeliverable list and calls from their number. Conversations, messages, calls in the
conversation and queued sends then go by cascade with the contact.

The worker runs the maintenance rows; a provider that says it no longer has the item counts as done."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from gambit.integrations.http import ProviderError
from gambit.messaging.rules import stamp, utc_naive

TWILIO_MESSAGE, TWILIO_RECORDING, TWILIO_CALL, S3_OBJECT = "twilio_message", "twilio_recording", "twilio_call", "s3_object"


def deleted(conn: sqlite3.Connection, channel: str, sid: str) -> bool:
    """Was this provider item deleted with its contact? Back-fill must not bring it (or the contact) back."""
    return conn.execute("SELECT 1 FROM outbox WHERE idempotency_key = ?", (f"delete:{channel}:{sid}",)).fetchone() is not None


def _maintenance(conn: sqlite3.Connection, agency_id: int, client_id: int, channel: str, payload: dict[str, str],
                 key: str, now: str) -> None:
    conn.execute("INSERT OR IGNORE INTO outbox (agency_id, client_id, kind, channel, payload, send_after, idempotency_key, "
                 "created_at) VALUES (?, ?, 'maintenance', ?, ?, ?, ?, ?)",
                 (agency_id, client_id, channel, json.dumps(payload), now, f"delete:{channel}:{key}", now))


def delete_contact(conn: sqlite3.Connection, agency_id: int, client_id: int, contact: sqlite3.Row, now: str) -> None:
    now = stamp(utc_naive(now))   # the outbox compares naive UTC times
    contact_id, phone, email = contact["id"], contact["phone"] or "", contact["email"] or ""
    conversations = [r[0] for r in conn.execute("SELECT id FROM conversations WHERE client_id = ? AND contact_id = ?",
                                                (client_id, contact_id))]
    marks = ",".join("?" * len(conversations)) or "NULL"
    for m in conn.execute(f"SELECT provider_id FROM messages WHERE conversation_id IN ({marks}) AND provider_id <> ''",
                          conversations):
        pid = m["provider_id"]
        if pid.startswith(("SM", "MM")):
            _maintenance(conn, agency_id, client_id, TWILIO_MESSAGE, {"sid": pid}, pid, now)
        elif pid.startswith("s3:"):
            _maintenance(conn, agency_id, client_id, S3_OBJECT, {"key": pid[3:]}, pid, now)
    call_where = f"client_id = ? AND (conversation_id IN ({marks})" + (" OR from_number = ?)" if phone else ")")
    call_args = [client_id, *conversations] + ([phone] if phone else [])
    for c in conn.execute(f"SELECT twilio_sid, recording_sid FROM calls WHERE {call_where}", call_args):
        if c["recording_sid"]:
            _maintenance(conn, agency_id, client_id, TWILIO_RECORDING, {"sid": c["recording_sid"]}, c["recording_sid"], now)
        if c["twilio_sid"]:
            _maintenance(conn, agency_id, client_id, TWILIO_CALL, {"sid": c["twilio_sid"]}, c["twilio_sid"], now)
    conn.execute(f"DELETE FROM calls WHERE {call_where}", call_args)
    for address in (a for a in (phone, email) if a):
        conn.execute("DELETE FROM webhook_events WHERE instr(payload, ?) > 0", (json.dumps(address)[1:-1],))
        conn.execute("DELETE FROM undeliverable WHERE agency_id = ? AND address = ?", (agency_id, address))
    if email:
        conn.execute("DELETE FROM unmatched_email WHERE agency_id = ? AND sender = ?", (agency_id, email))


def _gone_is_done(fn: Any) -> str:
    try:
        fn()
    except ProviderError as error:
        if error.code != "not_found":
            raise
    return ""


def delete_twilio_message(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    sid = json.loads(row["payload"])["sid"]
    return _gone_is_done(lambda: msg.providers(row["agency_id"], row["client_id"]).twilio.delete_message(sid))


def delete_twilio_recording(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    sid = json.loads(row["payload"])["sid"]
    return _gone_is_done(lambda: msg.providers(row["agency_id"], row["client_id"]).twilio.delete_recording(sid))


def delete_twilio_call(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    sid = json.loads(row["payload"])["sid"]
    return _gone_is_done(lambda: msg.providers(row["agency_id"], row["client_id"]).twilio.delete_call(sid))


def delete_s3_object(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    key = json.loads(row["payload"])["key"]
    found = conn.execute("SELECT inbound_bucket FROM agency_messaging WHERE agency_id = ?", (row["agency_id"],)).fetchone()
    if found is None or not found["inbound_bucket"]:
        return ""
    return _gone_is_done(lambda: msg.providers(row["agency_id"], row["client_id"]).aws.delete_object(
        found["inbound_bucket"], key))


def register(hooks: list[Any], maintenance: dict[str, Any]) -> None:
    if delete_contact not in hooks:
        hooks.append(delete_contact)
    maintenance.update({TWILIO_MESSAGE: delete_twilio_message, TWILIO_RECORDING: delete_twilio_recording,
                        TWILIO_CALL: delete_twilio_call,
                        S3_OBJECT: delete_s3_object})

"""Emails to a client business itself (not to its customers): AI call summaries and results reports (project 6). They
go through the outbox as "maintenance" rows on the ``notify_email`` channel and are sent by the worker from the agency's
own sending address (``agency_messaging.sender_email``) through Amazon SES. The payload holds the address, subject and
text; it is blanked once sent."""

from __future__ import annotations

import json
import re
import sqlite3
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

from gambit.crm import brand
from gambit.integrations.http import ProviderError
from gambit.messaging.rules import one_line

CHANNEL = "notify_email"
TEXT_CHANNEL = "notify_text"   # 2026-12-11: a text to the agency owner's own mobile (agent hand-overs)
ALERT_NUMBER = re.compile(r"\+1\d{10}")   # US numbers only, as Twilio wants them
PUSH_CHANNEL = "notify_push"   # 2026-12-11: a free ntfy.sh push to the owner's phone (agent hand-overs)
PUSH_TOPIC = re.compile(r"[A-Za-z0-9_-]{16,64}")


def queue_notice(conn: sqlite3.Connection, agency_id: int, client_id: int, *, to: str, subject: str, body: str, key: str,
                 now: str, contact_id: int | None = None) -> None:
    """``contact_id``: the customer the notice is about (a call summary), so deleting them removes it too."""
    if not to:
        return
    from gambit.crm.onboarding import is_sample
    if is_sample(conn, client_id):
        return   # Stage 2 review I2: sample data never sends (reports, call summaries, any notice)
    conn.execute("INSERT OR IGNORE INTO outbox (agency_id, client_id, kind, channel, payload, send_after, idempotency_key, "
                 "created_at) VALUES (?, ?, 'maintenance', ?, ?, ?, ?, ?)",
                 (agency_id, client_id, CHANNEL, json.dumps({"to": to, "subject": one_line(subject)[:200],
                                                             "body": body[:20000], "contact": contact_id}),
                  now, f"notice:{key}", now))


def queue_text(conn: sqlite3.Connection, agency_id: int, client_id: int, *, body: str, key: str, now: str,
               contact_id: int | None = None) -> None:
    """Text the agency's alert phone (``agency_messaging.alert_phone``) from its alert number; nothing when either is
    unset. The same ``key`` queues one text however often it is asked."""
    row = conn.execute("SELECT alert_phone, alert_from FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()
    if row is None or not ALERT_NUMBER.fullmatch(row["alert_phone"]) or not ALERT_NUMBER.fullmatch(row["alert_from"]):
        return
    from gambit.crm.onboarding import is_sample
    if is_sample(conn, client_id):
        return
    conn.execute("INSERT OR IGNORE INTO outbox (agency_id, client_id, kind, channel, payload, send_after, idempotency_key, "
                 "created_at) VALUES (?, ?, 'maintenance', ?, ?, ?, ?, ?)",
                 (agency_id, client_id, TEXT_CHANNEL, json.dumps({"to": row["alert_phone"], "from": row["alert_from"],
                                                                  "body": one_line(body)[:300], "contact": contact_id}),
                  now, f"text:{key}", now))


def send_text(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    payload = json.loads(row["payload"] or "{}")
    if not payload.get("to") or not payload.get("from"):
        raise ProviderError("denied")
    sent = msg.providers(row["agency_id"]).twilio.send_alert(to=payload["to"], from_=payload["from"], body=payload["body"])
    with msg.crm.transaction() as write:
        write.execute("UPDATE outbox SET payload = '{}' WHERE id = ?", (row["id"],))
    return str(sent.get("sid", ""))


def queue_push(conn: sqlite3.Connection, agency_id: int, client_id: int, *, title: str, body: str, link: str, key: str,
               now: str, contact_id: int | None = None) -> None:
    """Push to the agency's ntfy topic (``agency_messaging.alert_push``); nothing when it is unset. One push per key."""
    row = conn.execute("SELECT alert_push FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()
    if row is None or not PUSH_TOPIC.fullmatch(row["alert_push"]):
        return
    from gambit.crm.onboarding import is_sample
    if is_sample(conn, client_id):
        return
    conn.execute("INSERT OR IGNORE INTO outbox (agency_id, client_id, kind, channel, payload, send_after, idempotency_key, "
                 "created_at) VALUES (?, ?, 'maintenance', ?, ?, ?, ?, ?)",
                 (agency_id, client_id, PUSH_CHANNEL,
                  json.dumps({"topic": row["alert_push"], "title": one_line(title)[:120], "body": one_line(body)[:500],
                              "link": link, "contact": contact_id}), now, f"push:{key}", now))


def send_push(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    payload = json.loads(row["payload"] or "{}")
    push = msg.providers(row["agency_id"]).push
    if push is None or not payload.get("topic"):
        raise ProviderError("denied")
    sent = push.send_push(topic=payload["topic"], title=payload.get("title", ""), body=payload.get("body", ""),
                          link=payload.get("link", ""))
    with msg.crm.transaction() as write:
        write.execute("UPDATE outbox SET payload = '{}' WHERE id = ?", (row["id"],))
    return str(sent.get("id", ""))


def forget_contact(conn: sqlite3.Connection, agency_id: int, client_id: int, contact: sqlite3.Row, now: str) -> None:
    """Contact delete hook: notices about this customer that have not gone (or failed) keep nothing about them."""
    conn.execute("UPDATE outbox SET payload = '{}', status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END "
                 "WHERE channel IN (?, ?, ?) AND client_id = ? AND json_extract(payload, '$.contact') = ?",
                 (CHANNEL, TEXT_CHANNEL, PUSH_CHANNEL, client_id, contact["id"]))


def send_notice(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    payload = json.loads(row["payload"] or "{}")
    sender = conn.execute("SELECT sender_email FROM agency_messaging WHERE agency_id = ?", (row["agency_id"],)).fetchone()
    if sender is None or not sender["sender_email"] or not payload.get("to"):
        raise ProviderError("denied")   # no agency sending address set: failed, with the reason in the health page
    mail = EmailMessage()
    # 2026-11-24 (white label): the agency's brand name is the sender name the client user sees
    name = brand.sender_name(conn, row["agency_id"])
    mail["From"] = formataddr((name, sender["sender_email"])) if name else sender["sender_email"]
    mail["To"], mail["Subject"] = payload["to"], one_line(payload["subject"])
    mail.set_content(payload["body"])
    provider_id = msg.providers(row["agency_id"]).aws.send_raw(from_=sender["sender_email"], to=payload["to"],
                                                              raw=mail.as_bytes())
    with msg.crm.transaction() as write:
        write.execute("UPDATE outbox SET payload = '{}' WHERE id = ?", (row["id"],))
    return str(provider_id or "")


def register(maintenance: dict[str, Any], hooks: list[Any] | None = None) -> None:
    maintenance[CHANNEL] = send_notice
    maintenance[TEXT_CHANNEL] = send_text
    maintenance[PUSH_CHANNEL] = send_push
    if hooks is not None and forget_contact not in hooks:
        hooks.append(forget_contact)


def _register_delete_hook() -> None:
    from gambit.crm.service import CONTACT_DELETE_HOOKS
    if forget_contact not in CONTACT_DELETE_HOOKS:
        CONTACT_DELETE_HOOKS.append(forget_contact)


_register_delete_hook()   # whenever notices exist, deleting a contact clears the ones about them

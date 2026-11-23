"""Email coming back: replies (stored by SES in S3, announced through SNS), bounces and complaints, and the
one-click unsubscribe. A reply is matched by its Reply-To token; else by the sender's address when exactly one contact in
the agency has it; else it is kept in the agency's unmatched list (never dropped)."""

from __future__ import annotations

import email
import email.policy
import json
import re
import sqlite3
import uuid
from email.utils import getaddresses, parseaddr
from typing import Any

from gambit.crm.access import Actor
from gambit.integrations.http import ProviderError
from gambit.messaging import email_send

SOLWISE_TOPICS = re.compile(r"^arn:aws:sns:us-west-2:(\d{12}|\d+):solwise-(inbound|events)$")
SYSTEM = Actor("system", "email")   # type: ignore[arg-type]
_QUOTE_START = re.compile(r"^(On .{0,200}wrote:|-{2,}\s*Original Message\s*-{2,}|From: .+)$", re.IGNORECASE)


def _text(mail: email.message.EmailMessage) -> str:
    part = mail.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    content = part.get_content()
    if part.get_content_type() == "text/html":
        content = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", "", content))
    kept = []
    for line in content.splitlines():
        if _QUOTE_START.match(line.strip()) or line.lstrip().startswith(">"):
            break
        kept.append(line)
    return "\n".join(kept).strip()[:20000]


def _agency_for_bucket(conn: sqlite3.Connection, bucket: str) -> int | None:
    row = conn.execute("SELECT agency_id FROM agency_messaging WHERE inbound_bucket = ?", (bucket,)).fetchone()
    return int(row[0]) if row else None


def _match(conn: sqlite3.Connection, agency_id: int, recipients: list[str], sender: str, reply_domain: str) -> tuple | None:
    pattern = re.compile(rf"^c(\d+)\.([0-9a-f]+)@{re.escape(reply_domain)}$", re.IGNORECASE)
    for address in recipients:
        found = pattern.match(address.strip().lower())
        if found:
            conv = conn.execute("SELECT * FROM conversations WHERE id = ? AND reply_token = ? AND agency_id = ?",
                                (int(found.group(1)), found.group(2), agency_id)).fetchone()
            if conv:
                return conv["client_id"], conv["contact_id"]
    rows = conn.execute("SELECT id, client_id FROM contacts WHERE agency_id = ? AND email = ?",
                        (agency_id, sender)).fetchall()
    return (rows[0]["client_id"], rows[0]["id"]) if len(rows) == 1 else None


def process_object(ctx: Any, agency_id: int, bucket: str, key: str, aws: Any) -> None:
    provider_id = f"s3:{key}"
    with ctx.crm._reading() as conn:
        if conn.execute("SELECT 1 FROM messages WHERE provider_id = ?", (provider_id,)).fetchone() or \
                conn.execute("SELECT 1 FROM unmatched_email WHERE s3_key = ?", (key,)).fetchone():
            return
    raw = aws.get_object(bucket, key)
    mail = email.message_from_bytes(raw, policy=email.policy.default)
    sender = parseaddr(str(mail.get("From", "")))[1].strip().lower()
    recipients = [a for _, a in getaddresses([str(mail.get(h, "")) for h in ("To", "Cc", "Delivered-To")]) if a]
    subject = str(mail.get("Subject", ""))[:300]
    with ctx.crm.transaction() as conn:
        matched = _match(conn, agency_id, recipients, sender, ctx.msg.reply_domain)
        if matched is None:
            conn.execute("INSERT OR IGNORE INTO unmatched_email (agency_id, s3_key, sender, subject, received_at) "
                         "VALUES (?, ?, ?, ?, ?)", (agency_id, key, sender, subject, ctx.msg.now()))
            return
        client_id, contact_id = matched
        ctx.msg.record_inbound(conn, agency_id=agency_id, client_id=client_id, contact_id=contact_id, channel="email",
                               body=_text(mail), subject=subject, provider_id=provider_id, at=ctx.msg.now())


def handle_notification(rt: Any, message: dict[str, Any]) -> None:
    if message.get("Type") == "SubscriptionConfirmation":
        topic = SOLWISE_TOPICS.match(str(message.get("TopicArn", "")))
        if topic:
            with rt.crm._reading() as conn:   # confirmed with the keys of the agency that owns that AWS account
                agency = conn.execute("SELECT agency_id FROM agency_messaging WHERE aws_account_id = ? ORDER BY agency_id "
                                      "LIMIT 1", (topic.group(1),)).fetchone()
            if agency is not None:
                rt.providers(agency[0]).aws.confirm_subscription(str(message.get("SubscribeURL", "")))
        return
    body = json.loads(str(message.get("Message", "{}")))
    action = body.get("receipt", {}).get("action", {})
    if action.get("type") != "S3":
        return
    bucket, key = str(action.get("bucketName", "")), str(action.get("objectKey", ""))
    with rt.crm._reading() as conn:
        agency_id = _agency_for_bucket(conn, bucket)
    if agency_id is None:
        return
    process_object(rt, agency_id, bucket, key, rt.providers(agency_id).aws)


def handle_event(rt: Any, message: dict[str, Any]) -> None:
    if message.get("Type") == "SubscriptionConfirmation":
        handle_notification(rt, message)
        return
    body = json.loads(str(message.get("Message", "{}")))
    source = parseaddr(str(body.get("mail", {}).get("source", "")))[1].lower()
    with rt.crm.transaction() as conn:
        domain = conn.execute("SELECT agency_id, client_id FROM email_domains WHERE domain = ?",
                              (source.split("@")[-1],)).fetchone()
        if domain is None:
            return
        sent = conn.execute("SELECT 1 FROM messages WHERE client_id = ? AND channel = 'email' AND direction = 'out' AND "
                            "provider_id <> '' AND provider_id = ?",
                            (domain["client_id"], str(body.get("mail", {}).get("messageId", "")))).fetchone()
        if sent is None:   # only bounces and complaints about an email Solwise sent count
            return
        kind = body.get("eventType") or body.get("notificationType")   # configuration set events / identity notices
        if kind == "Bounce" and body.get("bounce", {}).get("bounceType") == "Permanent":
            for r in body["bounce"].get("bouncedRecipients", []):
                conn.execute("INSERT OR IGNORE INTO undeliverable (agency_id, channel, address, reason, at) VALUES "
                             "(?, 'email', ?, 'hard bounce', ?)", (domain["agency_id"], str(r.get("emailAddress", "")).lower(),
                                                                   rt.msg.now()))
        elif kind == "Complaint":
            for r in body.get("complaint", {}).get("complainedRecipients", []):
                address = str(r.get("emailAddress", "")).lower()
                for contact in conn.execute("SELECT id FROM contacts WHERE client_id = ? AND email = ?",
                                            (domain["client_id"], address)).fetchall():
                    rt.crm._write_consent(conn, uuid.uuid4().hex, SYSTEM, domain["agency_id"], domain["client_id"],
                                          contact["id"], "email", "opted_out", "complaint", "Marked as spam")


def unsubscribe(rt: Any, token: str) -> bool:
    parsed = email_send.read_unsubscribe(rt.msg.secret, token)
    if parsed is None:
        return False
    client_id, contact_id = parsed
    with rt.crm.transaction() as conn:
        row = conn.execute("SELECT agency_id FROM contacts WHERE id = ? AND client_id = ?", (contact_id, client_id)).fetchone()
        if row is None:
            return False
        current = rt.crm._consent_view(conn, contact_id)["consent"]["email"]
        if current != "opted_out":
            rt.crm._write_consent(conn, uuid.uuid4().hex, SYSTEM, row["agency_id"], client_id, contact_id, "email",
                                  "opted_out", "unsubscribe link", "Clicked unsubscribe")
    return True


def backfill_email(msg: Any, agency_id: int, providers: Any) -> None:
    """Stored replies not yet processed, once per agency (its bucket), whether or not its clients have Twilio."""
    with msg.crm._reading() as conn:
        row = conn.execute("SELECT inbound_bucket FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()
    if row is None or not row["inbound_bucket"]:
        return

    class _Ctx:
        crm = msg.crm
    ctx = _Ctx()
    ctx.msg = msg
    try:
        keys = providers.aws.list_objects(row["inbound_bucket"])
    except ProviderError:
        return
    for key in keys:
        process_object(ctx, agency_id, row["inbound_bucket"], key, providers.aws)


def register(handlers: dict[str, Any], senders: dict[str, Any], agency_inbound: list[Any]) -> None:
    handlers["ses_inbound"] = handle_notification
    handlers["ses_events"] = handle_event
    senders["email"] = email_send.send_row
    if backfill_email not in agency_inbound:
        agency_inbound.append(backfill_email)

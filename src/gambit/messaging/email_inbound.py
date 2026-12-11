"""Email coming back: replies (stored by SES in S3, announced through SNS), bounces and complaints, and the
one-click unsubscribe. A reply is matched by its Reply-To token; else by the sender's address when exactly one contact in
the agency has it; else it is kept in the agency's unmatched list (never dropped)."""

from __future__ import annotations

import email
import email.policy
import json
import logging
import re
import sqlite3
import uuid
from datetime import timedelta
from email.utils import getaddresses, parseaddr
from typing import Any

from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import Principal
from gambit.integrations.http import ProviderError
from gambit.messaging import email_send
from gambit.messaging.rules import utc_naive

log = logging.getLogger(__name__)
BACKFILL_WINDOW = timedelta(hours=24)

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
                return conv["client_id"], conv["contact_id"], True
    rows = conn.execute("SELECT id, client_id FROM contacts WHERE agency_id = ? AND email = ?",
                        (agency_id, sender)).fetchall()
    return (rows[0]["client_id"], rows[0]["id"], False) if len(rows) == 1 else None


_AUTO_SENDER = re.compile(r"^(mailer-daemon|postmaster|no-?reply|do-?not-?reply|bounces?)([+@.-]|$)", re.IGNORECASE)
_OPT_OUT = re.compile(r"^\W*(stop|unsubscribe|remove me|opt out|take me off( your list)?)\W*$", re.IGNORECASE)


def automatic(mail: Any, sender: str) -> bool:
    """2026-12-11: an out-of-office, a delivery notice or a list mailing, never a person's reply: it is filed in the
    inbox but never wakes an agent (two auto-responders would otherwise answer each other)."""
    def header(name: str) -> str:
        try:
            return str(mail.get(name, "") or "").strip().lower()
        except Exception:   # a malformed header counts as missing
            return ""
    submitted = header("Auto-Submitted")
    return bool((submitted and submitted != "no") or header("X-Autoreply") or header("X-Autorespond")
                or header("Precedence") in ("bulk", "junk", "list", "auto_reply")
                or "report-type=delivery-status" in header("Content-Type") or _AUTO_SENDER.match(sender or ""))


def asks_to_stop(text: str) -> bool:
    """Their reply is only "stop", "unsubscribe" or the like (the first non-quoted line): an opt out on its own."""
    first = next((line.strip() for line in (text or "").splitlines() if line.strip()), "")
    return bool(_OPT_OUT.match(first)) and len([ln for ln in (text or "").splitlines() if ln.strip()]) <= 2


def verdicts_failed(receipt: dict[str, Any]) -> bool:
    """The sender may be forged, so the email is never matched to a contact by itself (it waits in unmatched email and no
    agent acts on it). 2026-12-08 (security M1): an SPF pass proves only the envelope sender, which an attacker controls;
    the From address is trusted when DMARC passes, or, for a domain with no DMARC result, when DKIM passes."""
    def status(name: str) -> str:
        found = receipt.get(name)
        return str(found.get("status", "")).upper() if isinstance(found, dict) else ""
    dmarc = status("dmarcVerdict")
    if not (dmarc or status("dkimVerdict") or status("spfVerdict")):
        return False   # no verdicts at all (a backfilled copy): the header checks in backfill_email decide
    if dmarc == "PASS":
        return False
    if dmarc == "FAIL":
        return True
    return status("dkimVerdict") != "PASS"


_AUTH_RESULT = re.compile(r"\b(spf|dkim)\s*=\s*([a-z]+)", re.IGNORECASE)


def headers_failed(mail: email.message.EmailMessage) -> bool:
    """For mail read back from the bucket (no SNS receipt): Amazon's own Authentication-Results header (the first
    one naming amazonses.com, which SES adds on top) says spf=fail and dkim=fail."""
    for value in mail.get_all("Authentication-Results") or []:
        text = str(value)
        if text.strip().lower().startswith("amazonses.com"):
            found = {k.lower(): v.lower() for k, v in _AUTH_RESULT.findall(text)}
            return found.get("spf") == "fail" and found.get("dkim") == "fail"
    return False


_MSG_ID = re.compile(r"<[^<>\s]+@[^<>\s]+>")


def thread_headers(mail: Any) -> dict[str, str]:
    """An email's Message-ID and References as clean ``<id@host>`` tokens (anything else dropped), stored so a reply
    can stay in the customer's thread (2026-12-07). References keeps its last 10 ids."""
    def ids(name: str) -> list[str]:
        try:
            return _MSG_ID.findall(str(mail.get(name, "") or ""))
        except Exception:   # a malformed header never stops the email being filed
            return []
    own = ids("Message-ID")
    return {"email_ref": own[0] if own else "", "email_refs": " ".join(ids("References")[-10:])}


def process_object(ctx: Any, agency_id: int, bucket: str, key: str, aws: Any, *,
                   failed_checks: bool | None = None) -> None:
    """``failed_checks``: SES's SPF and DKIM verdicts both failed (None: read them from the stored mail's headers)."""
    provider_id = f"s3:{key}"
    with ctx.crm._reading() as conn:
        if conn.execute("SELECT 1 FROM messages WHERE provider_id = ?", (provider_id,)).fetchone() or \
                conn.execute("SELECT 1 FROM unmatched_email WHERE s3_key = ?", (key,)).fetchone():
            return
    raw = aws.get_object(bucket, key)
    mail = email.message_from_bytes(raw, policy=email.policy.default)
    sender = parseaddr(str(mail.get("From", "")))[1].strip().lower()
    # 2026-12-11: only headers that are there; an empty one made the strict parser drop every address, so the
    # Reply-To token never matched and replies were matched by the sender's address alone
    recipients = [a for h in ("To", "Cc", "Delivered-To") if str(mail.get(h, "") or "").strip()
                  for _, a in getaddresses([str(mail.get(h))]) if a]
    subject = str(mail.get("Subject", ""))[:300]
    if failed_checks is None:
        failed_checks = headers_failed(mail)
    with ctx.crm.transaction() as conn:
        matched = None if failed_checks else _match(conn, agency_id, recipients, sender, ctx.msg.reply_domain)
        if matched is None:
            conn.execute("INSERT OR IGNORE INTO unmatched_email (agency_id, s3_key, sender, subject, received_at) "
                         "VALUES (?, ?, ?, ?, ?)", (agency_id, key, sender, subject, ctx.msg.now()))
            return
        client_id, contact_id, by_token = matched
        if conn.execute("SELECT 1 FROM messages WHERE provider_id = ?", (provider_id,)).fetchone():
            return   # the same email announced twice: filed once, an agent woken once
        body = _text(mail)
        ctx.msg.record_inbound(conn, agency_id=agency_id, client_id=client_id, contact_id=contact_id, channel="email",
                               body=body, subject=subject, provider_id=provider_id, at=ctx.msg.now(),
                               **thread_headers(mail))
        from gambit.automations import agents   # lazy, as engine.py does
        if automatic(mail, sender):
            return
        if asks_to_stop(body):   # 2026-12-11: honoured at once, as the unsubscribe link is
            if ctx.crm._consent_view(conn, contact_id)["consent"]["email"] != "opted_out":
                ctx.crm._write_consent(conn, uuid.uuid4().hex, SYSTEM, agency_id, client_id, contact_id, "email",
                                       "opted_out", "email reply", "Replied asking to stop")
            agents.on_opt_out(conn, client_id, contact_id, ctx.msg.now())
            return
        if by_token:   # 2026-12-11: only a reply to the conversation's own address wakes an agent, never the sender alone
            agents.on_inbound(conn, client_id, contact_id, "email", ctx.msg.now())   # 2026-12-04: wakes a listening agent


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
        if agency_id is not None and not _owns_topic(conn, agency_id, message):   # security M2
            log.warning("Refused an SES notification for a bucket of another agency's AWS account")
            agency_id = None
    if agency_id is None:
        return
    process_object(rt, agency_id, bucket, key, rt.providers(agency_id).aws,
                   failed_checks=verdicts_failed(body.get("receipt", {})))


def _owns_topic(conn: Any, agency_id: int, message: dict[str, Any]) -> bool:
    """2026-12-08 (security M2): an SES event may change only the agency whose own AWS account published it. The SNS
    signature proves which account's topic sent it; a valid topic of another agency must not reach this one's data."""
    topic = SOLWISE_TOPICS.match(str(message.get("TopicArn", "")))
    return topic is not None and conn.execute("SELECT 1 FROM agency_messaging WHERE agency_id = ? AND aws_account_id = ?",
                                              (agency_id, topic.group(1))).fetchone() is not None


def handle_event(rt: Any, message: dict[str, Any]) -> None:
    if message.get("Type") == "SubscriptionConfirmation":
        handle_notification(rt, message)
        return
    body = json.loads(str(message.get("Message", "{}")))
    message_id = str(body.get("mail", {}).get("messageId", ""))
    with rt.crm.transaction() as conn:
        # phase 2: found by the SES message id stored at send, alone. mail.source is the envelope sender, which is
        # mail.<domain> when a custom MAIL FROM is set, so a lookup by its domain dropped events.
        domain = conn.execute("SELECT agency_id, client_id FROM messages WHERE channel = 'email' AND direction = 'out' AND "
                              "provider_id <> '' AND provider_id = ?", (message_id,)).fetchone()
        if domain is None:   # only bounces and complaints about an email Solwise sent count
            return
        if not _owns_topic(conn, domain["agency_id"], message):
            log.warning("Refused an SES event from another agency's AWS account")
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
        from gambit.automations import agents   # 2026-12-11: their agents stop now, not at the next send
        agents.on_opt_out(conn, client_id, contact_id, rt.msg.now())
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
    since = utc_naive(msg.now()) - BACKFILL_WINDOW   # only mail stored in the last day (phase 2), not the whole bucket
    try:
        keys = providers.aws.list_recent(row["inbound_bucket"], since=since)
    except ProviderError as error:
        log.warning("Email back-fill for agency %s could not list stored mail (%s)", agency_id, error.code)
        return
    for key in keys:
        try:
            process_object(ctx, agency_id, row["inbound_bucket"], key, providers.aws)
        except ProviderError as error:   # one bad object is skipped; the rest go on
            log.warning("Email back-fill skipped a stored email for agency %s (%s)", agency_id, error.code)
        except Exception as error:   # noqa: BLE001 - a mail that cannot be read or stored
            log.warning("Email back-fill skipped a stored email for agency %s (%s)", agency_id, type(error).__name__)


# ---------------------------------------------------------------- unmatched emails (phase 2)
def _unmatched(conn: sqlite3.Connection, agency_id: int, unmatched_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM unmatched_email WHERE id = ? AND agency_id = ?", (unmatched_id, agency_id)).fetchone()
    if row is None:
        raise NotFound()
    return row


def _admin_check(rt: Any, actor: Actor, agency_id: int) -> None:
    def go(conn: sqlite3.Connection, p: Principal) -> None:
        if p.is_agent or "messaging.setup" not in p.allowed:
            raise Forbidden("messaging.setup")
    rt.crm._read(actor, agency_id, go)


def unmatched_row(rt: Any, actor: Actor, agency_id: int, unmatched_id: int) -> dict[str, Any]:
    """Sender, subject and time of one unmatched email (owner and admin only; another agency's is not found)."""
    _admin_check(rt, actor, agency_id)
    with rt.crm._reading() as conn:
        return dict(_unmatched(conn, agency_id, unmatched_id))


def _fetch(rt: Any, agency_id: int, row: sqlite3.Row) -> email.message.EmailMessage:
    with rt.crm._reading() as conn:
        bucket = conn.execute("SELECT inbound_bucket FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()
    if bucket is None or not bucket["inbound_bucket"]:
        raise NotFound()
    raw = rt.providers(agency_id).aws.get_object(bucket["inbound_bucket"], row["s3_key"])
    return email.message_from_bytes(raw, policy=email.policy.default)


def read_unmatched(rt: Any, actor: Actor, agency_id: int, unmatched_id: int) -> dict[str, Any]:
    """Fetch one unmatched email from the agency's bucket (a press: the Open button) and return its text."""
    row = unmatched_row(rt, actor, agency_id, unmatched_id)
    mail = _fetch(rt, agency_id, row)
    return row | {"body": _text(mail)}


def assign_unmatched(rt: Any, actor: Actor, agency_id: int, unmatched_id: int, client_id: int, contact_email: str) -> int:
    """File an unmatched email in a contact's conversation (the contact found by email address in that client).
    Owner and admin only. Returns the conversation id."""
    _admin_check(rt, actor, agency_id)
    address = (contact_email or "").strip().lower()
    with rt.crm._reading() as conn:
        row = _unmatched(conn, agency_id, unmatched_id)
    rt.crm._read(actor, agency_id, lambda conn, p: None, client_id=client_id)   # a hidden client is not found
    with rt.crm._reading() as conn:
        found = conn.execute("SELECT id FROM contacts WHERE client_id = ? AND agency_id = ? AND lower(email) = ? AND "
                             "archived_at = ''", (client_id, agency_id, address)).fetchall()
    if not address or len(found) != 1:
        raise Invalid("No single contact in this client has that email address. Add them first, then try again.")
    mail = _fetch(rt, agency_id, row)   # outside the write lock
    contact_id = int(found[0]["id"])

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        _unmatched(conn, agency_id, unmatched_id)
        rt.msg.record_inbound(conn, agency_id=agency_id, client_id=client_id, contact_id=contact_id, channel="email",
                              body=_text(mail), subject=row["subject"], provider_id=f"s3:{row['s3_key']}",
                              **thread_headers(mail),
                              at=row["received_at"] if row["received_at"][:1].isdigit() else rt.msg.now())
        conn.execute("DELETE FROM unmatched_email WHERE id = ?", (unmatched_id,))
        rt.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                    action="messaging.setup", target_type="contact", target_id=contact_id,
                    summary="Unmatched email filed in their conversation")
        return rt.msg.conversation_for(conn, agency_id, client_id, contact_id)
    return rt.crm._run(actor, agency_id, "messaging.setup", client_id=client_id, apply=go)


def register(handlers: dict[str, Any], senders: dict[str, Any], agency_inbound: list[Any]) -> None:
    handlers["ses_inbound"] = handle_notification
    handlers["ses_events"] = handle_event
    senders["email"] = email_send.send_row
    if backfill_email not in agency_inbound:
        agency_inbound.append(backfill_email)

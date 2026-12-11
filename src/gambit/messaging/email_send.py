"""Email to a client's customers from the client's own verified domain: a Reply-To that routes replies back to the
conversation, the business's name and postal address, and one-click unsubscribe (CAN-SPAM)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import sqlite3
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any, NamedTuple

from gambit.integrations.http import ProviderError
from gambit.messaging.numbers import add_usage
from gambit.messaging.rules import one_line, utc_naive

log = logging.getLogger(__name__)

EMAIL_OUT_MICRO = 100   # $0.10 per 1,000 emails (Amazon SES)
THREAD_WINDOW = timedelta(days=14)   # 2026-12-07: a reply within this of their last email stays in their thread
_RE_PREFIX = re.compile(r"^(?:\s*(?:re|aw|sv)\s*:\s*)+", re.I)
SHARED_DAILY_CAP = 200   # emails a day per client from the shared domain (2026-12-07); its own domain has no cap
SHARED_CAP_REASON = (f"shared sending limit reached for today ({SHARED_DAILY_CAP}); add your own domain to send "
                     "more")


class Sender(NamedTuple):
    from_name: str
    address: str
    shared: bool   # True: the agency's shared sending domain (2026-12-07)


def sender_for(conn: sqlite3.Connection, client_id: int) -> Sender | None:
    """Who an email for this client comes from: its own verified domain, else the agency's verified shared domain,
    else nobody (the send is blocked: "email domain not verified")."""
    client = conn.execute("SELECT agency_id, name FROM client_accounts WHERE id = ?", (client_id,)).fetchone()
    if client is None:
        return None
    own = conn.execute("SELECT * FROM email_domains WHERE client_id = ? AND status = 'verified'", (client_id,)).fetchone()
    if own is not None:
        return Sender(own["from_name"] or client["name"], f"{own['local_part']}@{own['domain']}", False)
    shared = conn.execute("SELECT shared_domain FROM agency_messaging WHERE agency_id = ? AND shared_status = 'verified' "
                          "AND shared_domain <> ''", (client["agency_id"],)).fetchone()
    if shared is None:
        return None
    from gambit.messaging.shared_domain import local_part
    return Sender(client["name"], f"{local_part(client['name'], client_id)}@{shared['shared_domain']}", True)


def _mac(secret: str, payload: str) -> str:
    return base64.urlsafe_b64encode(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest()[:12]).decode()


def unsubscribe_token(secret: str, client_id: int, contact_id: int) -> str:
    payload = f"{client_id}.{contact_id}"
    return f"{payload}.{_mac(secret, 'unsub:' + payload)}"


def read_unsubscribe(secret: str, token: str) -> tuple[int, int] | None:
    try:
        client, contact, mac = token.split(".")
        if hmac.compare_digest(mac, _mac(secret, f"unsub:{client}.{contact}")):
            return int(client), int(contact)
    except ValueError:
        pass
    return None


def thread_for(conn: sqlite3.Connection, conversation_id: int, now: str) -> tuple[str, str, str] | None:
    """(subject, In-Reply-To, References) that keep an email in the customer's thread, when they emailed in this
    conversation within ``THREAD_WINDOW``; else None (a first email, or a new one long after they last wrote)."""
    theirs = conn.execute("SELECT subject, email_ref, email_refs, at FROM messages WHERE conversation_id = ? AND "
                          "channel = 'email' AND direction = 'in' ORDER BY at DESC, id DESC LIMIT 1",
                          (conversation_id,)).fetchone()
    if theirs is None or utc_naive(now) - utc_naive(theirs["at"]) > THREAD_WINDOW:
        return None
    base = _RE_PREFIX.sub("", one_line(theirs["subject"] or "")).strip()
    if not base:
        return None
    refs = theirs["email_refs"].split() + ([theirs["email_ref"]] if theirs["email_ref"] else [])
    return f"Re: {base}"[:300], theirs["email_ref"], " ".join(refs[-10:])


def shared_sent_today(conn: sqlite3.Connection, client_id: int, day: str, *, other_than: int = 0) -> int:
    """Emails this client sent (or is sending) through the shared domain on ``day`` (YYYY-MM-DD, UTC), not counting
    the outbox row ``other_than`` (the one being decided)."""
    return conn.execute("SELECT COUNT(*) FROM outbox WHERE client_id = ? AND channel = 'email' AND via = 'shared' AND "
                        "status IN ('sending', 'sent') AND substr(claimed_at, 1, 10) = ? AND id <> ?",
                        (client_id, day, other_than)).fetchone()[0]


def build(*, from_name: str, from_address: str, to: str, subject: str, body: str, reply_to: str, business: str,
          postal_address: str, unsubscribe_url: str, in_reply_to: str = "", references: str = "",
          offer: bool = False) -> EmailMessage:
    mail = EmailMessage()
    mail["From"] = formataddr((from_name or business, from_address))
    mail["To"] = to
    mail["Subject"] = one_line(subject)   # never a line break in a header
    mail["Reply-To"] = reply_to
    mail["Message-ID"] = make_msgid(domain=from_address.split("@", 1)[1])
    if in_reply_to:   # both come from thread_headers' clean <id@host> tokens
        mail["In-Reply-To"] = in_reply_to
    if references:
        mail["References"] = references
    mail["List-Unsubscribe"] = f"<{unsubscribe_url}>"
    mail["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    notice = f"This is a business offer from {business}.\n" if offer else ""   # 2026-12-11: CAN-SPAM, unsolicited mail
    footer = f"\n\n--\n{notice}{business}\n{postal_address}\nTo stop these emails: {unsubscribe_url}\n"
    mail.set_content(body.rstrip() + footer)
    return mail


def send_row(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    message = conn.execute("SELECT subject, body, conversation_id FROM messages WHERE id = ?", (row["message_id"],)).fetchone()
    contact = conn.execute("SELECT email FROM contacts WHERE id = ?", (row["contact_id"],)).fetchone()
    sender = sender_for(conn, row["client_id"])
    client = conn.execute("SELECT name, address FROM client_accounts WHERE id = ?", (row["client_id"],)).fetchone()
    conv = conn.execute("SELECT id, reply_token FROM conversations WHERE id = ?", (message["conversation_id"],)).fetchone()
    if sender is None:
        raise ProviderError("failed")   # the domain stopped being verified after the send was queued
    from_address = sender.address
    thread = thread_for(conn, conv["id"], msg.now())
    subject, in_reply_to, references = thread if thread else (message["subject"], "", "")
    mail = build(from_name=sender.from_name, from_address=from_address, to=contact["email"], subject=subject,
                 body=message["body"], reply_to=f"c{conv['id']}.{conv['reply_token']}@{msg.reply_domain}",
                 business=client["name"], postal_address=client["address"],
                 unsubscribe_url=msg.url("/u/e/" + unsubscribe_token(msg.secret, row["client_id"], row["contact_id"])),
                 in_reply_to=in_reply_to, references=references,
                 # a first email to someone who never wrote and never opted in is marked as an offer
                 offer=not row.get("is_reply") and msg.crm._consent_view(conn, row["contact_id"])["consent"]["email"]
                 != "opted_in")
    provider_id = msg.providers(row["agency_id"], row["client_id"]).aws.send_raw(from_=from_address, to=contact["email"],
                                                                                 raw=mail.as_bytes())
    try:
        with msg.crm.transaction() as write:
            add_usage(write, row["agency_id"], row["client_id"], msg.now()[:7], "email_out", EMAIL_OUT_MICRO)
            write.execute("UPDATE messages SET subject = ?, email_ref = ? WHERE id = ?",   # the inbox shows what went out
                          (one_line(subject), str(mail["Message-ID"]), row["message_id"]))
    except sqlite3.Error:   # 2026-12-07 audit: SES has it; a failed bookkeeping write must not turn "sent" into "failed"
        log.warning("Outbox row %s: email sent but its usage and subject were not saved", row["id"], exc_info=True)
    return provider_id

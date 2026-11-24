"""Email to a client's customers from the client's own verified domain: a Reply-To that routes replies back to the
conversation, the business's name and postal address, and one-click unsubscribe (CAN-SPAM)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import sqlite3
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any

from gambit.messaging.numbers import add_usage
from gambit.messaging.rules import one_line

EMAIL_OUT_MICRO = 100   # $0.10 per 1,000 emails (Amazon SES)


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


def build(*, from_name: str, from_address: str, to: str, subject: str, body: str, reply_to: str, business: str,
          postal_address: str, unsubscribe_url: str) -> EmailMessage:
    mail = EmailMessage()
    mail["From"] = formataddr((from_name or business, from_address))
    mail["To"] = to
    mail["Subject"] = one_line(subject)   # never a line break in a header
    mail["Reply-To"] = reply_to
    mail["Message-ID"] = make_msgid(domain=from_address.split("@", 1)[1])
    mail["List-Unsubscribe"] = f"<{unsubscribe_url}>"
    mail["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    footer = f"\n\n--\n{business}\n{postal_address}\nTo stop these emails: {unsubscribe_url}\n"
    mail.set_content(body.rstrip() + footer)
    return mail


def send_row(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    message = conn.execute("SELECT subject, body, conversation_id FROM messages WHERE id = ?", (row["message_id"],)).fetchone()
    contact = conn.execute("SELECT email FROM contacts WHERE id = ?", (row["contact_id"],)).fetchone()
    domain = conn.execute("SELECT * FROM email_domains WHERE client_id = ? AND status = 'verified'",
                          (row["client_id"],)).fetchone()
    client = conn.execute("SELECT name, address FROM client_accounts WHERE id = ?", (row["client_id"],)).fetchone()
    conv = conn.execute("SELECT id, reply_token FROM conversations WHERE id = ?", (message["conversation_id"],)).fetchone()
    from_address = f"{domain['local_part']}@{domain['domain']}"
    mail = build(from_name=domain["from_name"], from_address=from_address, to=contact["email"], subject=message["subject"],
                 body=message["body"], reply_to=f"c{conv['id']}.{conv['reply_token']}@{msg.reply_domain}",
                 business=client["name"], postal_address=client["address"],
                 unsubscribe_url=msg.url("/u/e/" + unsubscribe_token(msg.secret, row["client_id"], row["contact_id"])))
    provider_id = msg.providers(row["agency_id"], row["client_id"]).aws.send_raw(from_=from_address, to=contact["email"],
                                                                                 raw=mail.as_bytes())
    with msg.crm.transaction() as write:
        add_usage(write, row["agency_id"], row["client_id"], msg.now()[:7], "email_out", EMAIL_OUT_MICRO)
    return provider_id

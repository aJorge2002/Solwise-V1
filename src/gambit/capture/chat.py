"""Website chat (project 4). A bubble on the client's site opens a small Solwise page; the visitor's first message makes
a contact ("Website visitor") and an inbox conversation; members answer from the inbox; the visitor's window asks every
few seconds for new replies. When the visitor gives an email or phone, the chat joins the existing contact with that
detail (the placeholder contact is removed) or the details are saved on the placeholder. A visitor's token works only
for the client it was made for. 2026-11-24: a visitor's message may queue a Sol reply job (gambit.messaging.ai_replies)."""

from __future__ import annotations

import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any

from gambit.capture.booking import SYSTEM, conversation_for, reached_out
from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import Principal
from gambit.messaging import ai_replies

MAX_BODY = 2000
OPEN_FOR = timedelta(minutes=2)


def set_chat(cap: Any, actor: Actor, agency_id: int, client_id: int, *, on: bool, greeting: str) -> None:
    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        cap.crm._client(conn, p, client_id)
        conn.execute("INSERT INTO capture_settings (client_id, agency_id, chat_on, chat_greeting, updated_at) VALUES "
                     "(?, ?, ?, ?, ?) ON CONFLICT(client_id) DO UPDATE SET chat_on = excluded.chat_on, chat_greeting = "
                     "excluded.chat_greeting, updated_at = excluded.updated_at",
                     (client_id, agency_id, int(bool(on)), (greeting or "").strip()[:300], cap.crm._now()))
        cap.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                     action="capture.setup", target_type="chat", target_id=None,
                     summary="Website chat on" if on else "Website chat off")
    cap.crm._run(actor, agency_id, "capture.setup", client_id=client_id, apply=go)


def settings(cap: Any, actor: Actor, agency_id: int, client_id: int) -> dict[str, Any]:
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        row = conn.execute("SELECT chat_on, chat_greeting FROM capture_settings WHERE client_id = ?", (client_id,)).fetchone()
        return dict(row) if row else {"chat_on": 0, "chat_greeting": ""}
    return cap.crm._read(actor, agency_id, go, client_id=client_id)


def _client(conn: sqlite3.Connection, slug: str) -> sqlite3.Row | None:
    return conn.execute("SELECT c.id, c.agency_id, c.name, s.chat_greeting FROM client_accounts c JOIN capture_settings s ON "
                        "s.client_id = c.id WHERE c.slug = ? AND c.slug <> '' AND c.archived_at = '' AND s.chat_on = 1",
                        (slug or "",)).fetchone()


def widget(cap: Any, slug: str) -> dict[str, Any] | None:
    with cap.crm._reading() as conn:
        row = _client(conn, slug)
    return {"name": row["name"], "greeting": row["chat_greeting"]} if row else None


def _session(conn: sqlite3.Connection, client_id: int, token: str | None) -> sqlite3.Row | None:
    if not token:
        return None
    return conn.execute("SELECT * FROM chat_sessions WHERE token = ? AND client_id = ?", (token, client_id)).fetchone()


def has_session(cap: Any, slug: str, token: str | None) -> bool:
    """This token is a chat already under way with this client (read only)."""
    if not token:
        return False
    with cap.crm._reading() as conn:
        client = _client(conn, slug)
        return bool(client and _session(conn, client["id"], token))


def visitor_send(cap: Any, slug: str, token: str | None, body: str, *, may_start: bool = True) -> tuple[str, int]:
    """(the visitor's token, the message id). A new or unknown token starts a new chat only when ``may_start``; the
    public route passes it only after checking the chat page's signed time token and the per visitor limit."""
    text = (body or "").strip()
    if not text:
        raise Invalid("Write a message first.")
    if len(text) > MAX_BODY:
        raise Invalid("That message is too long.")
    with cap.crm.transaction() as conn:
        client = _client(conn, slug)
        if client is None:
            raise NotFound()
        now = cap.now().isoformat()
        session = _session(conn, client["id"], token)
        if session is None:
            if not may_start:
                raise Invalid("This chat window is out of date. Reload the page to start a chat.")
            contact = cap.crm._insert_contact(conn, uuid.uuid4().hex, SYSTEM, client["agency_id"], client["id"],
                                              {"first_name": "Website visitor"}, "website chat")
            conv = conversation_for(conn, client["agency_id"], client["id"], contact, now)
            token = secrets.token_urlsafe(24)
            conn.execute("INSERT INTO chat_sessions (agency_id, client_id, token, contact_id, conversation_id, last_seen, "
                         "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (client["agency_id"], client["id"], token, contact, conv, now, now))
        else:
            conv = session["conversation_id"]
            conn.execute("UPDATE chat_sessions SET last_seen = ? WHERE id = ?", (now, session["id"]))
        message = int(conn.execute("INSERT INTO chat_messages (agency_id, client_id, conversation_id, direction, body, at) "
                                   "VALUES (?, ?, ?, 'in', ?, ?)", (client["agency_id"], client["id"], conv, text,
                                                                     now)).lastrowid)
        reached_out(conn, conv, now, email=False, sms=False)
        ai_replies.queue_job(conn, agency_id=client["agency_id"], client_id=client["id"], conversation_id=conv,
                             channel="chat", now=now)   # 2026-11-24: Sol answers chats (no network here)
    return str(token), message


def visitor_details(cap: Any, slug: str, token: str, *, name: str, email: str, phone: str) -> None:
    email = normalize.email(email or "")
    number, phone_ok = normalize.phone(phone) if (phone or "").strip() else ("", False)
    if not email and not (number and phone_ok):
        raise Invalid("Add an email or a US phone number.")
    with cap.crm.transaction() as conn:
        client = _client(conn, slug)
        session = _session(conn, client["id"], token) if client else None
        if session is None:
            raise NotFound()
        now = cap.now().isoformat()
        email_taken = bool(email) and conn.execute(
            "SELECT 1 FROM contacts WHERE client_id = ? AND email = ? AND id <> ?",
            (client["id"], email, session["contact_id"])).fetchone() is not None
        phone_taken = bool(number) and conn.execute(
            "SELECT 1 FROM contacts WHERE client_id = ? AND phone = ? AND phone_ok = 1 AND id <> ?",
            (client["id"], number, session["contact_id"])).fetchone() is not None
        first, _, last = (name or "").strip().partition(" ")
        fills: dict[str, Any] = {}
        if email and not email_taken:
            fills["email"] = email
        if number and not phone_taken:
            fills["phone"], fills["phone_ok"] = number, int(phone_ok)
        if first:
            fills["first_name"], fills["last_name"] = first[:100], last.strip()[:100]
        if fills:
            conn.execute(f"UPDATE contacts SET {', '.join(f'{k} = ?' for k in fills)}, updated_at = ? WHERE id = ?",
                         (*fills.values(), cap.crm._now(), session["contact_id"]))
        if email_taken or phone_taken:
            # never joined to the existing customer on details anyone could type: a member checks and decides
            claimed = ", ".join(x for x in ((email if email_taken else ""), (number if phone_taken else "")) if x)
            conn.execute("INSERT INTO notes (agency_id, client_id, contact_id, body, actor, created_at) VALUES "
                         "(?, ?, ?, ?, ?, ?)", (client["agency_id"], client["id"], session["contact_id"],
                                                f"This chat visitor says they are {name.strip() or 'a customer'} "
                                                f"({claimed}), which matches an existing contact. Check before sharing "
                                                f"their details.", str(SYSTEM), cap.crm._now()))
        conv = session["conversation_id"]
        email, number = fills.get("email", ""), fills.get("phone", "")
        reached_out(conn, conv, now, email=bool(email), sms=bool(number and phone_ok), unread=False)


def _seen(cap: Any) -> dict[int, datetime]:
    """When each conversation's chat window last asked for replies (memory only, one process): polling every few
    seconds never writes to the database."""
    seen = getattr(cap, "_chat_seen", None)
    if seen is None:
        seen = {}
        cap._chat_seen = seen
    return seen


def poll(cap: Any, slug: str, token: str, *, after: int) -> list[dict[str, Any]]:
    with cap.crm._reading() as conn:
        client = _client(conn, slug)
        session = _session(conn, client["id"], token) if client else None
        if session is None:
            return []
        seen, now = _seen(cap), cap.now()
        seen[int(session["conversation_id"])] = now
        if len(seen) > 5000:   # forget closed windows
            for key in [k for k, v in seen.items() if now - v > OPEN_FOR]:
                seen.pop(key, None)
        rows = conn.execute("SELECT m.id, m.direction, m.body, m.at FROM chat_messages m JOIN chat_sessions s ON "
                            "s.conversation_id = m.conversation_id WHERE s.id = ? AND m.id > ? AND m.at >= s.created_at "
                            "ORDER BY m.id LIMIT 100", (session["id"], int(after or 0))).fetchall()
    return [dict(r) for r in rows]


def is_open(cap: Any, conversation_id: int) -> bool:
    """A visitor's window for this conversation asked for replies in the last 2 minutes."""
    with cap.crm._reading() as conn:
        row = conn.execute("SELECT MAX(last_seen) FROM chat_sessions WHERE conversation_id = ?", (conversation_id,)).fetchone()
    last = [datetime.fromisoformat(row[0])] if row and row[0] else []
    last += [t for t in (_seen(cap).get(int(conversation_id)),) if t is not None]
    return bool(last) and cap.now() - max(last) <= OPEN_FOR


def reply(cap: Any, actor: Actor, agency_id: int, client_id: int, conversation_id: int, body: str) -> int:
    text = (body or "").strip()
    if not text or len(text) > MAX_BODY:
        raise Invalid("Write a message first." if not text else "That message is too long.")

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        conv = conn.execute("SELECT * FROM conversations WHERE id = ? AND client_id = ?", (conversation_id, client_id)).fetchone()
        if conv is None:
            raise NotFound()
        now = cap.now().isoformat()
        message = int(conn.execute("INSERT INTO chat_messages (agency_id, client_id, conversation_id, direction, body, actor, "
                                   "at) VALUES (?, ?, ?, 'out', ?, ?, ?)", (agency_id, client_id, conversation_id, text,
                                                                             str(actor), now)).lastrowid)
        conn.execute("UPDATE conversations SET last_message_at = ? WHERE id = ?", (now, conversation_id))
        cap.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="message.send",
                     target_type="contact", target_id=conv["contact_id"], summary="Chat reply")
        return message
    return cap.crm._run(actor, agency_id, "message.send", client_id=client_id, reply=True, apply=go)

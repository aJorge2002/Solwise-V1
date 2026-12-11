"""Conversations and queued sends (project 2). Every send goes through the CRM's ``_run`` (actor, permission, activity)
with action ``message.send``, is checked against the owner's consent rule when queued, and again when sent (outbox)."""

from __future__ import annotations

import json
import secrets
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from gambit.crm import agents
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound, Queued
from gambit.crm.service import CrmService, Principal
from gambit.messaging.rules import can_send, next_allowed, one_line, stamp, utc_naive, zone_for

STATUS_ORDER = {"received": 0, "queued": 1, "sending": 2, "sent": 3, "delivered": 4, "undelivered": 5, "failed": 5,
                "cancelled": 5}
FINAL = {"delivered", "undelivered", "failed", "cancelled", "received"}
REPLY_WINDOW = timedelta(hours=24)
CALL_OPENS_TEXTING = timedelta(days=30)   # owner, 2026-11-22: a call lets members text back for 30 days
PAGE = 50


@dataclass
class Providers:
    twilio: Any
    aws: Any
    push: Any = None   # 2026-12-11: ntfy.sh phone pushes to the agency's own team


class MessagingService:
    def __init__(self, crm: CrmService, providers: Callable[..., Providers]) -> None:
        self.crm = crm
        self.providers = providers
        self.url: Callable[[str], str] = lambda path: "http://localhost" + path   # the runtime sets the public address
        self.reply_domain = "reply.demo.invalid"   # the runtime sets these two from its settings
        self.secret = "demo-only-secret"
        agents.DISPATCH["message.send"] = self._approved_send   # an agent's send a member approved

    def _approved_send(self, crm: CrmService, member: Actor, agency_id: int, req: dict[str, Any]) -> str:
        p = req["payload"]
        self.queue(member, agency_id, req["client_id"], p["contact_id"], channel=p["channel"], body=p.get("body", ""),
                   subject=p.get("subject", ""), automatic=True)
        return "Message queued (it goes out within the allowed hours)."

    def now(self) -> str:
        return stamp(utc_naive(self.crm.store.clock()))

    # ------------------------------------------------------------------ conversations
    def conversation_for(self, conn: sqlite3.Connection, agency_id: int, client_id: int, contact_id: int) -> int:
        row = conn.execute("SELECT id FROM conversations WHERE client_id = ? AND contact_id = ?",
                           (client_id, contact_id)).fetchone()
        if row:
            return int(row[0])
        return int(conn.execute(
            "INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, created_at) VALUES (?, ?, ?, ?, ?)",
            (agency_id, client_id, contact_id, secrets.token_hex(8), self.now())).lastrowid)

    def record_inbound(self, conn: sqlite3.Connection, *, agency_id: int, client_id: int, contact_id: int, channel: str,
                       body: str, provider_id: str, at: str, subject: str = "", media: Iterable[str] = (),
                       email_ref: str = "", email_refs: str = "") -> int:
        """Store a customer's text or email once (by provider id); marks the conversation unread. ``email_ref`` and
        ``email_refs``: an email's Message-ID and References, so a reply can stay in their thread (2026-12-07)."""
        if provider_id:
            existing = conn.execute("SELECT id FROM messages WHERE provider_id = ?", (provider_id,)).fetchone()
            if existing:
                return int(existing[0])
        conv = self.conversation_for(conn, agency_id, client_id, contact_id)
        when = stamp(utc_naive(at))
        message = int(conn.execute(
            "INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, subject, body, media, "
            "provider_id, status, at, email_ref, email_refs) VALUES (?, ?, ?, ?, 'in', ?, ?, ?, ?, 'received', ?, ?, ?)",
            (agency_id, client_id, conv, channel, subject, body, json.dumps(list(media)), provider_id, when,
             email_ref[:300], email_refs[:2000])).lastrowid)
        self.touch_inbound(conn, conv, channel, when)
        return message

    def touch_inbound(self, conn: sqlite3.Connection, conversation_id: int, channel: str, when: str) -> None:
        column = "last_inbound_email" if channel == "email" else "last_inbound_sms"   # a call opens texting too
        conn.execute(f"UPDATE conversations SET {column} = ?, last_message_at = ?, unread = unread + 1 WHERE id = ?",
                     (when, when, conversation_id))

    # ------------------------------------------------------------------ readiness and consent
    def channel_ready(self, conn: sqlite3.Connection, client_id: int, channel: str) -> bool:
        if channel == "sms":
            return conn.execute("SELECT 1 FROM messaging_accounts m JOIN phone_numbers n ON n.client_id = m.client_id "
                                "WHERE m.client_id = ? AND m.a2p_status = 'approved' AND n.status = 'active'",
                                (client_id,)).fetchone() is not None
        from gambit.messaging.email_send import sender_for   # own verified domain, else the shared one
        return sender_for(conn, client_id) is not None

    def send_problem(self, conn: sqlite3.Connection, agency_id: int, client_id: int, contact: sqlite3.Row, channel: str,
                     *, is_reply: bool) -> str | None:
        if conn.execute("SELECT 1 FROM agency_onboarding WHERE sample_client_id = ?", (client_id,)).fetchone():
            return "this is sample data, and sample data never sends"   # Stage 2 (2026-11-27)
        address = contact["email"] if channel == "email" else contact["phone"]
        if not address or (channel == "sms" and not contact["phone_ok"]):
            return "no email address" if channel == "email" else "no textable phone number"
        if channel == "email":
            client = conn.execute("SELECT address FROM client_accounts WHERE id = ?", (client_id,)).fetchone()
            if client is None or not client["address"].strip():
                return "the client's postal address is missing (every email must show it)"
        consent = self.crm._consent_view(conn, contact["id"])["consent"]["email" if channel == "email" else "sms"]
        if channel == "sms" and self.sms_stopped(conn, contact["id"]):
            consent = "opted_out"   # a later "unknown" never undoes STOP, and the STOP text is no reply to answer
        undeliverable = conn.execute("SELECT 1 FROM undeliverable WHERE agency_id = ? AND channel = ? AND address = ?",
                                     (agency_id, channel, address)).fetchone() is not None
        return can_send(channel=channel, consent_status=consent, is_reply=is_reply, undeliverable=undeliverable,
                        channel_ready=self.channel_ready(conn, client_id, channel))

    @staticmethod
    def sms_stopped(conn: sqlite3.Connection, contact_id: int) -> bool:
        """Phase 2: they texted STOP and nothing has opted them back in since. Only their own START text or a
        recorded opt in (which needs evidence) counts; an "unknown" or anything else recorded after STOP does not."""
        stop = conn.execute("SELECT MAX(id) FROM consents WHERE contact_id = ? AND channel = 'sms' AND source = 'stop'",
                            (contact_id,)).fetchone()[0]
        if stop is None:
            return False
        back = conn.execute("SELECT MAX(id) FROM consents WHERE contact_id = ? AND channel = 'sms' AND "
                            "status = 'opted_in'", (contact_id,)).fetchone()[0]
        return back is None or back < stop

    def _reply_state(self, conn: sqlite3.Connection, client_id: int, contact_id: int, channel: str) -> tuple[bool, bool]:
        """(this is a reply a member may send, and the customer reached out in the last 24 hours (the agent window)).

        Owner, 2026-11-22: a reply is allowed to anyone who ever wrote on the channel; for texts, a phone call counts
        too, but only for 30 days. A call inside 24 hours also opens an agent's reply window."""
        column = "last_inbound_email" if channel == "email" else "last_inbound_sms"
        row = conn.execute(f"SELECT id, {column} AS last FROM conversations WHERE client_id = ? AND contact_id = ?",
                           (client_id, contact_id)).fetchone()
        if row is None or not row["last"]:
            return False, False
        now = utc_naive(self.now())
        recent = now - utc_naive(row["last"]) <= REPLY_WINDOW
        wrote = conn.execute("SELECT 1 FROM messages WHERE conversation_id = ? AND direction = 'in' AND channel = ?",
                             (row["id"], channel)).fetchone() is not None
        window = stamp(now - CALL_OPENS_TEXTING)
        if channel == "sms" and not wrote:   # a call or a booking (they gave their number for it) opens texts for 30 days
            wrote = conn.execute("SELECT 1 FROM calls WHERE conversation_id = ? AND at >= ?", (row["id"], window)).fetchone() \
                is not None or conn.execute("SELECT 1 FROM appointments WHERE contact_id = ? AND client_id = ? AND "
                                            "source = 'booking' AND created_at >= ?",   # R23: a member booking opens nothing
                                            (contact_id, client_id, window)).fetchone() is not None
        if channel == "email" and not wrote:   # a form, a booking or a website chat is the customer writing first
            wrote = any(conn.execute(sql, (contact_id, client_id)).fetchone() is not None for sql in (
                "SELECT 1 FROM form_submissions WHERE contact_id = ? AND client_id = ?",
                "SELECT 1 FROM appointments WHERE contact_id = ? AND client_id = ? AND source = 'booking'",
                "SELECT 1 FROM chat_messages c JOIN conversations v ON v.id = c.conversation_id WHERE v.contact_id = ? AND "
                "v.client_id = ? AND c.direction = 'in'"))
        return wrote, recent

    # ------------------------------------------------------------------ queueing
    def queue(self, actor: Actor, agency_id: int, client_id: int, contact_id: int, *, channel: str, body: str,
              subject: str = "", automatic: bool = False, idempotency_key: str | None = None) -> int:
        """Queue one text or email; returns the outbox id. Refuses (Invalid) with the reason when it may not go."""
        if channel not in ("sms", "email"):
            raise Invalid("Pick text or email.")
        subject = one_line(subject)   # a line break in a subject would break the email header (phase 2)
        text = (body or "").strip()
        if not text or (channel == "email" and not (subject or "").strip()):
            raise Invalid("Write a message first." if not text else "An email needs a subject.")
        waiting: Queued | None = None
        with self.crm.transaction() as conn:   # read the reply window inside the same transaction as the send
            ever, recent = self._reply_state(conn, client_id, contact_id, channel)
            try:
                return self._run_send(conn, actor, agency_id, client_id, contact_id, channel, text, subject, automatic,
                                      ever, recent, idempotency_key)
            except Queued as queued:   # keep the approval request: raise only after this transaction commits
                waiting = queued
        raise waiting

    def _run_send(self, conn: sqlite3.Connection, actor: Actor, agency_id: int, client_id: int, contact_id: int,
                  channel: str, text: str, subject: str, automatic: bool, ever: bool, recent: bool,
                  idempotency_key: str | None) -> int:
        return self.crm._run(actor, agency_id, "message.send", client_id=client_id, reply=recent,
                             payload={"contact_id": contact_id, "channel": channel, "body": text,
                                      "subject": (subject or "").strip()},
                             apply=lambda c, batch, p: self._queue(c, batch, p, client_id, contact_id, channel, text,
                                                                   (subject or "").strip(), automatic, ever,
                                                                   idempotency_key))

    def _queue(self, conn: sqlite3.Connection, batch: str, p: Principal, client_id: int, contact_id: int, channel: str,
               body: str, subject: str, automatic: bool, ever: bool, key: str | None) -> int:
        contact = self.crm._contact(conn, client_id, contact_id)
        problem = self.send_problem(conn, p.agency_id, client_id, contact, channel, is_reply=ever)
        if problem:
            raise Invalid(f"Not sent: {problem}.")
        if key and conn.execute("SELECT 1 FROM outbox WHERE idempotency_key = ?", (key,)).fetchone():
            return int(conn.execute("SELECT id FROM outbox WHERE idempotency_key = ?", (key,)).fetchone()[0])
        now = utc_naive(self.now())
        client = self.crm._client(conn, p, client_id)
        zone = zone_for(contact["phone"], client["timezone"])   # the customer's own hours (phase 2)
        send_after = next_allowed(now, zone) if (automatic or p.is_agent) else now
        conv = self.conversation_for(conn, p.agency_id, client_id, contact_id)
        message = int(conn.execute(
            "INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, subject, body, status, actor, at) "
            "VALUES (?, ?, ?, ?, 'out', ?, ?, 'queued', ?, ?)",
            (p.agency_id, client_id, conv, channel, subject, body, str(p.actor), stamp(now))).lastrowid)
        conn.execute("UPDATE conversations SET last_message_at = ? WHERE id = ?", (stamp(now), conv))
        row = int(conn.execute(
            "INSERT INTO outbox (agency_id, client_id, contact_id, message_id, channel, automatic, is_reply, send_after, "
            "idempotency_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (p.agency_id, client_id, contact_id, message, channel, int(automatic or p.is_agent), int(ever), stamp(send_after),
             key or f"msg:{message}", stamp(now))).lastrowid)
        label = "Text" if channel == "sms" else "Email"
        self.crm._log(conn, agency_id=p.agency_id, client_id=client_id, batch_id=batch, actor=str(p.actor),
                      action="message.send", target_type="contact", target_id=contact_id,
                      summary=f"{label} queued" + (" for the morning" if send_after > now else ""))
        return row

    def stop_waiting(self, actor: Actor, agency_id: int, client_id: int, message_id: int) -> None:
        """Stop a message still waiting in the queue (UI revamp 3a, spec 10 "Stop it scope"): any queued outbox row of
        this client with this message, whoever queued it. Exactly one of the worker's claim and this update wins, as
        both change only rows that are still queued inside a write transaction."""
        def apply(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = conn.execute("SELECT id, channel, contact_id FROM outbox WHERE message_id = ? AND kind = 'message' "
                               "AND client_id = ? AND agency_id = ?", (message_id, client_id, p.agency_id)).fetchone()
            if row is None:
                raise NotFound()
            changed = conn.execute("UPDATE outbox SET status = 'cancelled', error = 'stopped by a member' "
                                   "WHERE id = ? AND status = 'queued'", (row["id"],)).rowcount
            if not changed:   # review I1: a second Stop it must not claim the message went out
                status = conn.execute("SELECT status FROM outbox WHERE id = ?", (row["id"],)).fetchone()[0]
                raise Invalid("Already stopped. It will not go." if status == "cancelled" else
                              "Too late. It already went out.")
            conn.execute("UPDATE messages SET status = 'cancelled' WHERE id = ? AND status = 'queued'", (message_id,))
            self.crm._log(conn, agency_id=p.agency_id, client_id=client_id, batch_id=batch, actor=str(p.actor),
                          action="message.send", target_type="contact", target_id=row["contact_id"],
                          summary=("Text" if row["channel"] == "sms" else "Email") + " stopped")
        self.crm._run(actor, agency_id, "message.send", client_id=client_id, apply=apply)

    # ------------------------------------------------------------------ status
    def update_status(self, conn: sqlite3.Connection, provider_id: str, status: str, *, price_micro: int | None = None,
                      error: str = "") -> None:
        """Move a sent message forward (never backwards); a price is kept once known."""
        row = conn.execute("SELECT id, status FROM messages WHERE provider_id = ?", (provider_id,)).fetchone()
        if row is None or status not in STATUS_ORDER:
            return
        if STATUS_ORDER[status] > STATUS_ORDER[row["status"]]:
            conn.execute("UPDATE messages SET status = ?, error = ? WHERE id = ?", (status, error[:200], row["id"]))
        if price_micro is not None:
            conn.execute("UPDATE messages SET price_micro = ? WHERE id = ? AND price_micro IS NULL", (price_micro, row["id"]))

    # ------------------------------------------------------------------ reading
    def _read(self, actor: Actor, agency_id: int, client_id: int, fn: Callable[[sqlite3.Connection, Principal], Any]) -> Any:
        def go(conn: sqlite3.Connection, p: Principal) -> Any:
            if "message.read" not in p.allowed:
                raise Forbidden("message.read")
            return fn(conn, p)
        return self.crm._read(actor, agency_id, go, client_id=client_id)

    def list_conversations(self, actor: Actor, agency_id: int, client_id: int, *, unread_only: bool = False,
                           channel: str | None = None, page: int = 1) -> list[dict[str, Any]]:
        def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
            sql = ("SELECT v.*, c.first_name, c.last_name, c.company, c.email, c.phone, "
                   "(SELECT body FROM messages m WHERE m.conversation_id = v.id ORDER BY m.at DESC, m.id DESC LIMIT 1) "
                   "AS preview FROM conversations v JOIN contacts c ON c.id = v.contact_id WHERE v.client_id = ?")
            sql += " AND v.unread > 0" if unread_only else ""
            if channel in ("sms", "email"):
                sql += f" AND EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = v.id AND m.channel = '{channel}')"
            elif channel == "call":
                sql += " AND EXISTS (SELECT 1 FROM calls k WHERE k.conversation_id = v.id)"
            rows = conn.execute(sql + " ORDER BY v.last_message_at DESC, v.id DESC LIMIT ? OFFSET ?",
                                (client_id, PAGE, (max(1, min(page, 10_000)) - 1) * PAGE)).fetchall()
            return [dict(r) for r in rows]
        return self._read(actor, agency_id, client_id, go)

    def get_conversation(self, actor: Actor, agency_id: int, client_id: int, conversation_id: int,
                         *, mark_read: bool = True) -> dict[str, Any]:
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
            conv = conn.execute("SELECT * FROM conversations WHERE id = ? AND client_id = ?",
                                (conversation_id, client_id)).fetchone()
            if conv is None:
                raise NotFound()
            items = [dict(r) | {"kind": "message"} for r in conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY at, id", (conversation_id,))]
            items += [dict(r) | {"kind": "call"} for r in conn.execute(
                "SELECT * FROM calls WHERE conversation_id = ? ORDER BY at, id", (conversation_id,))]
            # project 4: what the customer sent through the client's website (forms, bookings, chat)
            items += [dict(r) | {"kind": "form", "answers": json.loads(r["answers"])} for r in conn.execute(
                "SELECT s.id, s.at, s.answers, f.name AS form_name FROM form_submissions s JOIN forms f ON f.id = s.form_id "
                "WHERE s.contact_id = ? AND s.client_id = ?", (conv["contact_id"], client_id))]
            items += [dict(r) | {"kind": "appointment", "at": r["created_at"]} for r in conn.execute(
                "SELECT id, title, start_utc, status, created_at FROM appointments WHERE contact_id = ? AND client_id = ?",
                (conv["contact_id"], client_id))]
            items += [dict(r) | {"kind": "ai_call"} for r in conn.execute(   # project 6: the AI receptionist's calls
                "SELECT id, summary, duration, successful, recording_url, transcript, at FROM ai_calls WHERE "
                "conversation_id = ?", (conversation_id,))]
            items += [dict(r) | {"kind": "chat"} for r in conn.execute(
                "SELECT id, direction, body, actor, at FROM chat_messages WHERE conversation_id = ?", (conversation_id,))]
            items.sort(key=lambda i: (i["at"], i["id"]))
            if mark_read and conv["unread"]:
                conn.execute("UPDATE conversations SET unread = 0 WHERE id = ?", (conversation_id,))
            contact = dict(self.crm._contact(conn, client_id, conv["contact_id"]))
            return {"conversation": dict(conv), "contact": contact, "items": items,
                    "consent": self.crm._consent_view(conn, contact["id"])["consent"]}
        if mark_read:
            with self.crm.transaction():
                return self._read(actor, agency_id, client_id, go)
        return self._read(actor, agency_id, client_id, go)

    def reply_options(self, actor: Actor, agency_id: int, client_id: int, contact_id: int) -> dict[str, str | None]:
        """For each channel, None when a member may write to this contact now, else the reason shown instead."""
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, str | None]:
            contact = self.crm._contact(conn, client_id, contact_id)
            out: dict[str, str | None] = {}
            for channel in ("sms", "email"):
                ever, _recent = self._reply_state(conn, client_id, contact_id, channel)
                out[channel] = self.send_problem(conn, agency_id, client_id, contact, channel, is_reply=ever)
            return out
        return self._read(actor, agency_id, client_id, go)

    def unread_clients(self, actor: Actor, agency_id: int) -> set[int]:
        visible = {c["id"] for c in self.crm.visible_clients(actor, agency_id)}
        with self.crm._reading() as conn:
            rows = conn.execute("SELECT DISTINCT client_id FROM conversations WHERE agency_id = ? AND unread > 0",
                                (agency_id,)).fetchall()
        return {r[0] for r in rows} & visible

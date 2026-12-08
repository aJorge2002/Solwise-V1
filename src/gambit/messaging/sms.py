"""Texts in and out for a client's number. Incoming texts are stored once, matched to (or create) a contact, and a STOP
or START word records consent with the text as evidence (Twilio itself answers STOP and blocks further texts).
Outgoing texts go through the client's messaging service; each one counts toward usage at Twilio's published rate."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from datetime import timedelta
from typing import Any

from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, NotFound
from gambit.crm.service import Principal
from gambit.messaging import ai_replies, calls, deletes
from gambit.messaging.numbers import add_usage
from gambit.messaging.rules import utc_naive

STOP_WORDS = {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT", "OPTOUT", "REVOKE"}
START_WORDS = {"START", "YES", "UNSTOP"}
SMS_OUT_MICRO = 12_300   # $0.0083 plus about $0.004 carrier fee per segment (Twilio, 2026)
SMS_IN_MICRO = 11_300    # $0.0083 to receive plus about $0.0025 to $0.0035 carrier fee per segment (Twilio, 2026)
log = logging.getLogger(__name__)
SYSTEM = Actor("system", "twilio")   # type: ignore[arg-type]


POLITE = {"PLEASE", "PLS", "PLZ", "THANKS", "THANK", "YOU", "THX", "NOW", "JUST", "ME"}   # "please opt me out"


def _word(body: str) -> str:
    return re.sub(r"[^A-Z]", "", (body or "").strip().upper()) if len((body or "").split()) == 1 else ""


def _stop_phrase(body: str) -> bool:
    """A short opt out in a few polite words ("please stop", "opt me out", "unsubscribe me, thanks"): only polite words
    around one STOP word (or "opt out"), so "please stop by tomorrow" or "cancel my appointment" is not one."""
    words = [w for w in (re.sub(r"[^A-Z]", "", w) for w in (body or "").upper().split()) if w]
    rest = [w for w in words if w not in POLITE]
    return len(words) <= 5 and "".join(rest) in STOP_WORDS


def _store_inbound(rt: Any, conn: sqlite3.Connection, form: dict[str, Any], *, signed: bool = True) -> bool:
    """True when this text was new (so consent words are applied once). A webhook (``signed``) counts only when the
    account that signed it owns the number; back-fill reads the client's own account, so it needs no check."""
    n = calls._owned_number(rt, conn, form) if signed else calls._number(conn, str(form.get("To", "")))
    raw = str(form.get("From", "")).strip()
    caller = calls._caller(raw)
    textable = caller is not None
    if caller is None and raw.lower() not in calls.ANONYMOUS:
        caller = raw[:40]   # outside the US and Canada (or a short code): kept as written, not textable from here
    if n is None or caller is None:
        return False
    sid = str(form.get("MessageSid", ""))
    known = conn.execute("SELECT 1 FROM messages WHERE provider_id = ?", (sid,)).fetchone()
    if known or deletes.deleted(conn, deletes.TWILIO_MESSAGE, sid):
        return False   # known, or deleted with its contact
    row = conn.execute("SELECT id FROM contacts WHERE client_id = ? AND phone = ? AND phone_ok = ?",
                       (n["client_id"], caller, int(textable))).fetchone()
    contact = int(row[0]) if row else rt.crm._insert_contact(conn, uuid.uuid4().hex, SYSTEM, n["agency_id"], n["client_id"],
                                                              {"phone": caller, "phone_ok": int(textable)}, "inbound text")
    media = [str(form[f"MediaUrl{i}"]) for i in range(int(form.get("NumMedia") or 0)) if form.get(f"MediaUrl{i}")]
    message = rt.msg.record_inbound(conn, agency_id=n["agency_id"], client_id=n["client_id"], contact_id=contact,
                                    channel="sms", body=str(form.get("Body", "")),
                                    provider_id=str(form.get("MessageSid", "")), at=rt.msg.now(), media=media)
    add_usage(conn, n["agency_id"], n["client_id"], rt.msg.now()[:7], "sms_in", SMS_IN_MICRO)
    text = str(form.get("Body", ""))
    word = _word(text)
    if _stop_phrase(text):   # "opt out", "please stop": a STOP word in a few polite words is a STOP too
        word = "OPTOUT"
    status = "opted_out" if word in STOP_WORDS else "opted_in" if word in START_WORDS else None
    if status:
        rt.crm._write_consent(conn, uuid.uuid4().hex, SYSTEM, n["agency_id"], n["client_id"], contact, "sms", status,
                              "stop" if status == "opted_out" else "start", str(form.get("Body", "")).strip()[:100])
        if status == "opted_out":
            from gambit.automations import agents   # lazy, as engine.py does (agents imports messaging)
            agents.on_opt_out(conn, n["client_id"], contact, rt.msg.now())
    elif signed and textable:   # 2026-11-24: Sol answers texts (back-filled texts are older: a person answers those)
        from gambit.automations import agents
        agents.on_inbound(conn, n["client_id"], contact, "sms", rt.msg.now())   # 2026-12-04: wakes a listening agent
        conv = conn.execute("SELECT conversation_id FROM messages WHERE id = ?", (message,)).fetchone()[0]
        ai_replies.queue_job(conn, agency_id=n["agency_id"], client_id=n["client_id"], conversation_id=conv, channel="sms",
                             now=rt.msg.now())
    return True


def handle_inbound(rt: Any, form: dict[str, Any]) -> str:
    with rt.crm.transaction() as conn:
        _store_inbound(rt, conn, form)
    return calls.EMPTY


def handle_status(rt: Any, form: dict[str, Any]) -> None:
    status = {"accepted": "queued", "queued": "queued", "sending": "sending", "sent": "sent", "delivered": "delivered",
              "undelivered": "undelivered", "failed": "failed"}.get(str(form.get("MessageStatus", "")))
    if status:
        with rt.crm.transaction() as conn:
            row = conn.execute("SELECT client_id FROM messages WHERE provider_id = ?",
                               (str(form.get("MessageSid", "")),)).fetchone()
            if row is None or not rt.owns(conn, str(form.get("AccountSid", "")), row["client_id"]):
                return
            rt.msg.update_status(conn, str(form.get("MessageSid", "")), status, error=str(form.get("ErrorCode", "") or ""))


def send_row(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str:
    message = conn.execute("SELECT body FROM messages WHERE id = ?", (row["message_id"],)).fetchone()
    phone = conn.execute("SELECT phone FROM contacts WHERE id = ?", (row["contact_id"],)).fetchone()["phone"]
    service = conn.execute("SELECT messaging_service_sid FROM messaging_accounts WHERE client_id = ?",
                           (row["client_id"],)).fetchone()["messaging_service_sid"]
    sent = msg.providers(row["agency_id"], row["client_id"]).twilio.send_sms(
        to=phone, body=message["body"], messaging_service_sid=service, status_url=msg.url("/hooks/twilio/status"))
    try:
        with msg.crm.transaction() as write:
            add_usage(write, row["agency_id"], row["client_id"], msg.now()[:7], "sms_out", SMS_OUT_MICRO)
    except sqlite3.Error:   # 2026-12-07 audit: Twilio has it; a failed usage write must not leave the row "sending"
        log.warning("Outbox row %s: text sent but its usage was not saved", row["id"], exc_info=True)
    return str(sent.get("sid", ""))


def find_sent(conn: sqlite3.Connection, row: dict[str, Any], msg: Any) -> str | None:
    """Did Twilio get this text before a crash? Match by recipient and body since the row was claimed."""
    message = conn.execute("SELECT body FROM messages WHERE id = ?", (row["message_id"],)).fetchone()
    contact = conn.execute("SELECT phone FROM contacts WHERE id = ?", (row["contact_id"],)).fetchone()
    if message is None or contact is None:
        return None
    since = utc_naive(row["claimed_at"] or msg.now()) - timedelta(minutes=1)
    for remote in msg.providers(row["agency_id"], row["client_id"]).twilio.list_messages(since=since):
        if remote.get("to") != contact["phone"] or remote.get("body") != message["body"] or \
                str(remote.get("direction", "")).startswith("inbound"):
            continue
        # 2026-12-07 audit: Twilio's DateSent filter is by day, so an identical text sent earlier that day (the same
        # reminder or template) came back too and was taken as this one. Skip texts created before the claim, and any
        # SID another message already holds.
        created = _twilio_time(remote.get("date_created"))
        if created is not None and created < since:
            continue
        sid = str(remote.get("sid") or "")
        if not sid or conn.execute("SELECT 1 FROM messages WHERE provider_id = ?", (sid,)).fetchone() is not None:
            continue
        return sid
    return None


def _twilio_time(value: Any) -> Any:
    """Twilio's RFC 2822 time ("Mon, 23 Nov 2026 17:40:05 +0000") as naive UTC, or None when missing or unreadable."""
    from email.utils import parsedate_to_datetime
    try:
        return utc_naive(parsedate_to_datetime(str(value)).isoformat()) if value else None
    except (TypeError, ValueError):
        return None


def backfill_sms(msg: Any, agency_id: int, client_id: int, providers: Any, since: Any) -> None:
    ctx = calls._Ctx(msg)
    for remote in providers.twilio.list_messages(since=since or utc_naive(msg.now())):
        if not str(remote.get("direction", "")).startswith("inbound"):
            continue
        form = {"MessageSid": remote.get("sid", ""), "From": remote.get("from", ""), "To": remote.get("to", ""),
                "Body": remote.get("body", ""), "NumMedia": "0"}
        with msg.crm.transaction() as conn:
            n = calls._number(conn, str(form["To"]))
            if n is not None and n["client_id"] == client_id:
                _store_inbound(ctx, conn, form, signed=False)


def media_bytes(rt: Any, actor: Actor, agency_id: int, client_id: int, message_id: int, index: int) -> tuple[str, bytes]:
    def go(conn: sqlite3.Connection, p: Principal) -> str:
        if "message.read" not in p.allowed:
            raise Forbidden("message.read")
        row = conn.execute("SELECT media FROM messages WHERE id = ? AND client_id = ?", (message_id, client_id)).fetchone()
        urls = json.loads(row["media"]) if row else []
        if not 0 <= index < len(urls):
            raise NotFound()
        return urls[index]
    url = rt.crm._read(actor, agency_id, go, client_id=client_id)
    return rt.providers(agency_id, client_id).twilio.fetch_media(url)


def register(handlers: dict[str, Any], status_handlers: dict[str, Any], senders: dict[str, Any], finders: dict[str, Any],
             inbound: list[Any]) -> None:
    handlers["sms"] = handle_inbound
    status_handlers["message"] = handle_status
    senders["sms"] = send_row
    finders["sms"] = find_sent
    if backfill_sms not in inbound:
        inbound.append(backfill_sms)

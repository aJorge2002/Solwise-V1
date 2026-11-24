"""Calls to a client's Solwise number (Twilio voice webhooks). Forwarding mode: every call that is not from the
business phone was already missed by the business, so it goes to the client's Retell receptionist (or voicemail) and
the caller gets the missed-call text-back. Main-line mode: ring the business phone with call screening ("press 1"); no
press, voicemail, busy or no answer take the same missed path."""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import timedelta
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, NotFound
from gambit.crm.service import Principal
from gambit.messaging import deletes
from gambit.messaging.numbers import DEFAULT_TEXTBACK, add_usage
from gambit.messaging.rules import stamp, utc_naive

log = logging.getLogger(__name__)
EMPTY = '<?xml version="1.0" encoding="UTF-8"?><Response/>'
ANONYMOUS = {"", "anonymous", "restricted", "unknown", "private", "+266696687", "+7378742833", "+2562533", "+8656696"}
MISSED_HOOKS: list[Any] = []   # hook(crm, client_id, contact_id), inside the call's transaction
CALL_IN_MICRO = 8_500    # $0.0085 a minute to receive a call on a US local number (Twilio, 2026)
CALL_OUT_MICRO = 14_000  # $0.014 a minute for the leg Solwise dials (business phone or Retell)
SYSTEM = Actor("system", "calls")   # type: ignore[arg-type]
TEXTBACK = Actor("system", "textback")   # type: ignore[arg-type]


def _resp(*parts: str) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response>' + "".join(parts) + "</Response>"


def _number(conn: sqlite3.Connection, to: str) -> sqlite3.Row | None:
    return conn.execute("SELECT n.*, c.name AS business, c.timezone FROM phone_numbers n JOIN client_accounts c "
                        "ON c.id = n.client_id WHERE n.number = ? AND n.status = 'active'", (to,)).fetchone()


def _owned_number(rt: Any, conn: sqlite3.Connection, form: dict[str, str], field: str = "To") -> sqlite3.Row | None:
    """The client's number named in the webhook, only when the account that signed the webhook owns it."""
    n = _number(conn, str(form.get(field, "")))
    return n if n is not None and rt.owns(conn, str(form.get("AccountSid", "")), n["client_id"]) else None


def _owned_call(rt: Any, conn: sqlite3.Connection, form: dict[str, str], sid: str) -> bool:
    row = conn.execute("SELECT client_id FROM calls WHERE twilio_sid = ?", (sid,)).fetchone()
    return row is not None and rt.owns(conn, str(form.get("AccountSid", "")), row["client_id"])


def _caller(raw: str) -> str | None:
    if (raw or "").strip().lower() in ANONYMOUS:
        return None
    number, ok = normalize.phone(raw)
    return number if ok else None


def _contact_for(rt: Any, conn: sqlite3.Connection, agency_id: int, client_id: int, phone: str) -> int:
    row = conn.execute("SELECT id FROM contacts WHERE client_id = ? AND phone = ? AND phone_ok = 1",
                       (client_id, phone)).fetchone()
    if row:
        return int(row[0])
    return rt.crm._insert_contact(conn, uuid.uuid4().hex, SYSTEM, agency_id, client_id, {"phone": phone, "phone_ok": 1},
                                  "inbound call")


def _recording_callback(rt: Any) -> str:
    return " recordingStatusCallback=" + quoteattr(rt.url("/hooks/twilio/status"))


def _missed_twiml(rt: Any, n: sqlite3.Row) -> str:
    """Retell (or voicemail). A voicemail ends after the recording ("#" or silence) through the screen hook, which hangs
    up; every recording reports its SID back to the status hook so the call log can link it."""
    announce = "<Say>This call may be recorded.</Say>" if n["recording"] else ""
    if n["retell_number"]:
        record = ' record="record-from-answer"' + _recording_callback(rt) if n["recording"] else ""
        return _resp(announce, f"<Dial{record}><Number>{escape(n['retell_number'])}</Number></Dial>")
    return _resp("<Say>Sorry we missed your call. Please leave a message after the tone.</Say>",
                 f'<Record maxLength="120" playBeep="true" finishOnKey="#" action={quoteattr(rt.url("/hooks/twilio/voice/screen"))}'
                 f"{_recording_callback(rt)}/>")


def _log_call(conn: sqlite3.Connection, n: sqlite3.Row, form: dict[str, str], outcome: str, conversation: int | None,
              now: str) -> None:
    conn.execute("INSERT INTO calls (agency_id, client_id, conversation_id, twilio_sid, from_number, to_number, "
                 "forwarded_from, outcome, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(twilio_sid) DO UPDATE SET "
                 "outcome = excluded.outcome, conversation_id = COALESCE(excluded.conversation_id, calls.conversation_id)",
                 (n["agency_id"], n["client_id"], conversation, form.get("CallSid", ""), form.get("From", ""),
                  form.get("To", ""), form.get("ForwardedFrom", ""), outcome, now))


def _missed(rt: Any, conn: sqlite3.Connection, n: sqlite3.Row, form: dict[str, str]) -> str:
    """Log the missed call, open the conversation, queue the text-back, then hand the caller to Retell or voicemail."""
    now = rt.msg.now()
    caller = _caller(form.get("From", ""))
    outcome = "retell" if n["retell_number"] else "voicemail"
    conversation = None
    if caller and caller != n["business_phone"]:
        contact = _contact_for(rt, conn, n["agency_id"], n["client_id"], caller)
        conversation = rt.msg.conversation_for(conn, n["agency_id"], n["client_id"], contact)
        rt.msg.touch_inbound(conn, conversation, "call", now)
        queue_textback(rt, conn, n, contact, now)
        for hook in MISSED_HOOKS:   # project 5: automations that start on a missed call
            conn.execute("SAVEPOINT missed_hook")   # a failing automation is undone alone; the call goes on
            try:
                hook(rt.crm, n["client_id"], contact)
            except Exception as error:   # noqa: BLE001
                conn.execute("ROLLBACK TO missed_hook")
                log.warning("Missed call automation failed for client %s (%s)", n["client_id"], type(error).__name__)
            conn.execute("RELEASE missed_hook")
    _log_call(conn, n, form, outcome, conversation, now)
    return _missed_twiml(rt, n)


def queue_textback(rt: Any, conn: sqlite3.Connection, n: sqlite3.Row, contact_id: int, now: str) -> None:
    """At most one text-back per caller per client per 24 hours, only when texting is approved and they are not opted
    out; automatic, so it waits for the allowed hours."""
    since = stamp(utc_naive(now).replace(microsecond=0) - timedelta(hours=24))
    recent = conn.execute("SELECT 1 FROM messages m JOIN conversations v ON v.id = m.conversation_id WHERE "
                          "v.client_id = ? AND v.contact_id = ? AND m.actor = ? AND m.at >= ?",
                          (n["client_id"], contact_id, str(TEXTBACK), since)).fetchone()
    if recent:
        return
    contact = rt.crm._contact(conn, n["client_id"], contact_id)
    if rt.msg.send_problem(conn, n["agency_id"], n["client_id"], contact, "sms", is_reply=True):
        return
    body = (n["textback"] or DEFAULT_TEXTBACK).replace("{business}", n["business"])
    principal = Principal(TEXTBACK, n["agency_id"], frozenset(), "system", None)
    rt.msg._queue(conn, uuid.uuid4().hex, principal, n["client_id"], contact_id, "sms", body, "", True, True,
                  f"textback:{n['client_id']}:{contact_id}:{now}")


def handle_voice(rt: Any, form: dict[str, str]) -> str:
    with rt.crm.transaction() as conn:
        n = _owned_number(rt, conn, form)
        if n is None:
            return _resp("<Reject/>")
        caller = _caller(form.get("From", ""))
        if caller == n["number"]:   # our own forwarding test came back: forwarding works
            rt.crm._log(conn, agency_id=n["agency_id"], client_id=n["client_id"], batch_id=uuid.uuid4().hex,
                        actor=str(SYSTEM), action="messaging.setup", target_type="phone_number", target_id=n["id"],
                        summary="Forwarding test reached Solwise")
            return _resp("<Say>Forwarding works. You can hang up.</Say><Hangup/>")
        if n["mode"] == "forwarding":
            if caller is not None and caller == n["business_phone"]:
                _log_call(conn, n, form, "retell" if n["retell_number"] else "voicemail", None, rt.msg.now())
                return _missed_twiml(rt, n)
            return _missed(rt, conn, n, form)
        _log_call(conn, n, form, "ringing", None, rt.msg.now())
        whisper = rt.url("/hooks/twilio/voice/whisper")
        record = ' record="record-from-answer"' + _recording_callback(rt) if n["recording"] else ""
        announce = "<Say>This call may be recorded.</Say>" if n["recording"] else ""
        number_attrs = f" url={quoteattr(whisper)}" if n["screening"] else ""
        return _resp(announce, f'<Dial timeout="{int(n["ring_seconds"])}" action={quoteattr(rt.url("/hooks/twilio/voice/after"))}'
                     f'{record}><Number{number_attrs}>{escape(n["business_phone"])}</Number></Dial>')


def handle_whisper(rt: Any, form: dict[str, str]) -> str:
    with rt.crm._reading() as conn:
        n = _number(conn, form.get("From", "")) or _number(conn, form.get("To", "")) or {"business": "your business"}
    business = escape(n["business"])
    return _resp(f'<Gather numDigits="1" timeout="6" action={quoteattr(rt.url("/hooks/twilio/voice/screen"))}>'
                 f"<Say>Call for {business}. Press 1 to answer.</Say></Gather><Hangup/>")


def handle_screen(rt: Any, form: dict[str, str]) -> str:
    if form.get("Digits") != "1":
        return _resp("<Hangup/>")
    with rt.crm.transaction() as conn:
        sid = form.get("ParentCallSid") or form.get("CallSid", "")   # the whisper runs on the business's leg
        if not _owned_call(rt, conn, form, sid):
            return _resp("<Hangup/>")
        conn.execute("UPDATE calls SET outcome = 'answered' WHERE twilio_sid = ?", (sid,))
    return EMPTY


def handle_after(rt: Any, form: dict[str, str]) -> str:
    with rt.crm.transaction() as conn:
        n = _owned_number(rt, conn, form)
        if n is None:
            return EMPTY
        row = conn.execute("SELECT outcome FROM calls WHERE twilio_sid = ?", (form.get("CallSid", ""),)).fetchone()
        answered = row is not None and row["outcome"] == "answered" and form.get("DialCallStatus") == "completed"
        if answered or (not n["screening"] and form.get("DialCallStatus") == "completed"):
            conn.execute("UPDATE calls SET outcome = 'answered' WHERE twilio_sid = ?", (form.get("CallSid", ""),))
            return EMPTY
        return _missed(rt, conn, n, form)


def handle_status(rt: Any, form: dict[str, str]) -> None:
    with rt.crm.transaction() as conn:
        sid = form.get("CallSid", "")
        if not _owned_call(rt, conn, form, sid):
            return
        if form.get("RecordingSid"):
            conn.execute("UPDATE calls SET recording_sid = ? WHERE twilio_sid = ?", (form["RecordingSid"], sid))
        if form.get("CallDuration"):
            seconds = int(form["CallDuration"] or 0)
            conn.execute("UPDATE calls SET duration = ? WHERE twilio_sid = ?", (seconds, sid))
            row = conn.execute("SELECT agency_id, client_id, outcome, price_micro FROM calls WHERE twilio_sid = ?",
                               (sid,)).fetchone()
            if row["price_micro"] is None and seconds:   # counted once, at the published per-minute rates
                minutes = -(-seconds // 60)
                rate = CALL_IN_MICRO + (CALL_OUT_MICRO if row["outcome"] in ("retell", "answered") else 0)
                conn.execute("UPDATE calls SET price_micro = ? WHERE twilio_sid = ?", (minutes * rate, sid))
                add_usage(conn, row["agency_id"], row["client_id"], rt.msg.now()[:7], "call", minutes * rate,
                          quantity=minutes)


def recording_bytes(rt: Any, actor: Actor, agency_id: int, client_id: int, call_id: int) -> bytes:
    def go(conn: sqlite3.Connection, p: Principal) -> str:
        if "message.read" not in p.allowed:
            raise Forbidden("message.read")
        row = conn.execute("SELECT recording_sid FROM calls WHERE id = ? AND client_id = ?", (call_id, client_id)).fetchone()
        if row is None or not row["recording_sid"]:
            raise NotFound()
        return row["recording_sid"]
    sid = rt.crm._read(actor, agency_id, go, client_id=client_id)
    return rt.providers(agency_id, client_id).twilio.fetch_recording(sid)


CALL_FILTERS = {"missed": "k.outcome IN ('missed', 'voicemail', 'retell')", "answered": "k.outcome = 'answered'",
                "recorded": "k.recording_sid <> ''"}


def list_calls(rt: Any, actor: Actor, agency_id: int, client_id: int, *, show: str = "",
               page: int = 1) -> list[dict[str, Any]]:
    """The client's call log, newest first, 50 a page; ``show`` is missed, answered or recorded."""
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        if "message.read" not in p.allowed:
            raise Forbidden("message.read")
        where = " AND " + CALL_FILTERS[show] if show in CALL_FILTERS else ""
        rows = conn.execute("SELECT k.*, v.contact_id FROM calls k LEFT JOIN conversations v ON v.id = k.conversation_id "
                            f"WHERE k.client_id = ?{where} ORDER BY k.at DESC, k.id DESC LIMIT 50 OFFSET ?",
                            (client_id, (max(1, min(page, 10_000)) - 1) * 50)).fetchall()
        return [dict(r) for r in rows]
    return rt.crm._read(actor, agency_id, go, client_id=client_id)


def register(handlers: dict[str, Any]) -> None:
    handlers["voice"] = handle_voice
    handlers["voice_after"] = handle_after
    handlers["whisper"] = handle_whisper
    handlers["screen"] = handle_screen
    handlers["call_status"] = handle_status


class _Ctx:
    """The little of the runtime that the call helpers need, built from the messaging service (for back-fill)."""

    def __init__(self, msg: Any) -> None:
        self.msg, self.crm = msg, msg.crm


def backfill_calls(msg: Any, agency_id: int, client_id: int, providers: Any, since: Any) -> None:
    """Calls Twilio took while Solwise was down (its fallback sent them to Retell): logged once, caller kept as a
    contact, no late text-back."""
    rt = _Ctx(msg)
    for call in providers.twilio.list_calls(since=since or utc_naive(msg.now())):
        if str(call.get("direction", "")).startswith("outbound"):
            continue
        with msg.crm.transaction() as conn:
            sid = str(call.get("sid", ""))
            if conn.execute("SELECT 1 FROM calls WHERE twilio_sid = ?", (sid,)).fetchone() or \
                    deletes.deleted(conn, deletes.TWILIO_CALL, sid):
                continue   # known, or deleted with its contact
            n = _number(conn, str(call.get("to", "")))
            if n is None or n["client_id"] != client_id:
                continue
            caller = _caller(str(call.get("from", "")))
            conversation = None
            if caller and caller != n["business_phone"]:
                contact = _contact_for(rt, conn, n["agency_id"], n["client_id"], caller)
                conversation = msg.conversation_for(conn, n["agency_id"], n["client_id"], contact)
                msg.touch_inbound(conn, conversation, "call", msg.now())
            form = {"CallSid": call.get("sid", ""), "From": call.get("from", ""), "To": call.get("to", "")}
            _log_call(conn, n, form, "retell" if n["retell_number"] else "voicemail", conversation, msg.now())

"""Retell call events (project 6). Each event is checked against every agency's sealed Retell key (an agency has one);
a match tells which agency sent it. The call is tied to the client whose Solwise number dials that Retell number, and to
the caller's contact by phone (made when new). Later events for the same call update it. A summary email goes to the
business when the client asked for one. Nothing from the call is logged.

Retell signs the raw body: header ``x-retell-signature`` = ``v=<ms timestamp>,d=<hex HMAC-SHA256(key, body+timestamp)>``
(as remembered from Retell's docs; check at the first live call)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from gambit.capture.booking import conversation_for, reached_out
from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.service import CrmService
from gambit.messaging import notify

log = logging.getLogger(__name__)
SYSTEM = Actor("system", "retell")   # type: ignore[arg-type]
MAX_AGE_MS = 5 * 60 * 1000


def signature_ok(body: str, header: str, key: str, now_ms: int | None = None) -> bool:
    parts = dict(p.split("=", 1) for p in (header or "").split(",") if "=" in p)
    stamp, digest = parts.get("v", ""), parts.get("d", "")
    if not stamp.isdigit() or not digest or not key:
        return False
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    if abs(now_ms - int(stamp)) > MAX_AGE_MS:
        return False
    good = hmac.new(key.encode(), (body + stamp).encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, good)


def set_key(crm: CrmService, sealer: Any, agency_id: int, key: str) -> None:
    with crm.transaction() as conn:
        conn.execute("INSERT INTO agency_ai (agency_id, retell_key, updated_at) VALUES (?, ?, ?) ON CONFLICT(agency_id) DO "
                     "UPDATE SET retell_key = excluded.retell_key, updated_at = excluded.updated_at",
                     (agency_id, sealer.seal(key) if key else "", crm._now()))


def _agency_for(crm: CrmService, sealer: Any, body: str, header: str) -> int | None:
    with crm._reading() as conn:
        rows = [dict(r) for r in conn.execute("SELECT agency_id, retell_key FROM agency_ai WHERE retell_key <> ''")]
    for row in rows:
        try:
            if signature_ok(body, header, sealer.open(row["retell_key"])):
                return int(row["agency_id"])
        except Exception:   # noqa: BLE001 - a key that cannot be opened is skipped
            continue
    return None


def _iso(ms: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, UTC).replace(tzinfo=None, microsecond=0).isoformat()
    except (TypeError, ValueError, OverflowError):
        return ""


def handle(crm: CrmService, sealer: Any, body: str, header: str) -> str:
    """'stored', 'refused' (bad signature), 'unknown number', or 'ignored' (an event Solwise does not keep)."""
    if sealer is None:
        return "refused"
    agency_id = _agency_for(crm, sealer, body, header)
    if agency_id is None:
        log.warning("Refused a Retell event that no agency's key signed")
        return "refused"
    try:
        data = json.loads(body)
    except ValueError:
        return "ignored"
    call = data.get("call") if isinstance(data, dict) else None
    if not isinstance(call, dict) or data.get("event") not in ("call_started", "call_ended", "call_analyzed") \
            or not call.get("call_id"):
        return "ignored"
    to_number = normalize.phone(str(call.get("to_number") or ""))[0]
    caller, caller_ok = normalize.phone(str(call.get("from_number") or ""))
    analysis = call.get("call_analysis") if isinstance(call.get("call_analysis"), dict) else {}
    start, end = call.get("start_timestamp"), call.get("end_timestamp")
    duration = max(0, int((int(end) - int(start)) / 1000)) if str(start).isdigit() and str(end).isdigit() else 0
    with crm.transaction() as conn:
        number = conn.execute("SELECT n.client_id, c.name FROM phone_numbers n JOIN client_accounts c ON c.id = n.client_id "
                              "WHERE n.retell_number = ? AND n.status = 'active' AND n.agency_id = ? ORDER BY n.id LIMIT 1",
                              (to_number, agency_id)).fetchone()
        if number is None:
            return "unknown number"
        client_id = number["client_id"]
        now = datetime.fromisoformat(crm._now().replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None, microsecond=0)
        stamp = now.isoformat()
        contact = conv = None
        if caller and caller_ok:
            row = conn.execute("SELECT id FROM contacts WHERE client_id = ? AND phone = ? AND phone_ok = 1",
                               (client_id, caller)).fetchone()
            contact = int(row[0]) if row else crm._insert_contact(conn, uuid.uuid4().hex, SYSTEM, agency_id, client_id,
                                                                  {"phone": caller, "phone_ok": 1}, "AI receptionist")
            conv = conversation_for(conn, agency_id, client_id, contact, stamp)
        existing = conn.execute("SELECT id, notified FROM ai_calls WHERE retell_call_id = ?", (str(call["call_id"]),)).fetchone()
        values = {"summary": str(analysis.get("call_summary") or "")[:4000],
                  "successful": None if analysis.get("call_successful") is None else int(bool(analysis.get("call_successful"))),
                  "sentiment": str(analysis.get("user_sentiment") or "")[:40],
                  "transcript": str(call.get("transcript") or "")[:100_000],
                  "recording_url": str(call.get("recording_url") or "")[:500]
                  if str(call.get("recording_url") or "").startswith("https://") else "",
                  "duration": duration, "started_at": _iso(start)}
        if existing is None:
            conn.execute("INSERT INTO ai_calls (agency_id, client_id, contact_id, conversation_id, retell_call_id, from_number, "
                         "to_number, started_at, duration, summary, successful, sentiment, transcript, recording_url, at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (agency_id, client_id, contact, conv, str(call["call_id"]), caller or "", to_number,
                          values["started_at"], duration, values["summary"], values["successful"], values["sentiment"],
                          values["transcript"], values["recording_url"], stamp))
            if conv is not None:
                reached_out(conn, conv, stamp, email=False, sms=True)
        else:
            kept = {k: v for k, v in values.items() if v not in ("", None, 0)}
            if kept:
                conn.execute(f"UPDATE ai_calls SET {', '.join(f'{k} = ?' for k in kept)} WHERE id = ?",
                             (*kept.values(), existing["id"]))
        row = conn.execute("SELECT * FROM ai_calls WHERE retell_call_id = ?", (str(call["call_id"]),)).fetchone()
        settings = conn.execute("SELECT summary_email FROM client_reporting WHERE client_id = ?", (client_id,)).fetchone()
        if row["summary"] and not row["notified"] and settings is not None and settings["summary_email"]:
            who = caller or "A caller with a hidden number"
            notify.queue_notice(conn, agency_id, client_id, to=settings["summary_email"],
                                subject=f"{number['name']}: call from {who}",
                                body=f"The AI receptionist answered a call from {who}.\n\nSummary: {row['summary']}\n\n"
                                     f"Length: {duration // 60} min {duration % 60} s\n", key=f"ai_call:{row['id']}",
                                now=stamp, contact_id=contact)
            conn.execute("UPDATE ai_calls SET notified = 1 WHERE id = ?", (row["id"],))
    return "stored"

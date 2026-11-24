"""Moving a client's existing number into Solwise (a port-in), the later upgrade from "forward missed calls".
Owner and admin only. The carrier account number and PIN are stored sealed and shown only as "set"; the bill copy is sent
to Twilio and never stored. Twilio emails the authorized person a Letter of Authorization to sign. When the port
completes, the number becomes the client's main line, ringing the cell phone given here first.

Request shapes follow Twilio's Port In API (v1) and must be checked at the first live port."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid
from gambit.crm.service import Principal
from gambit.integrations.http import ProviderError
from gambit.messaging.numbers import require
from gambit.messaging.secrets import SealError
from gambit.messaging.twilio import FALLBACK_SMS_URL, fallback_voice_url

log = logging.getLogger(__name__)
MAX_BILL_BYTES = 5 * 1024 * 1024
REQUIRED = {"carrier": "the current carrier", "account_number": "the account number at that carrier",
            "billing_name": "the name on the bill", "street": "the billing street", "city": "the billing city",
            "region": "the billing state", "postal_code": "the billing ZIP code",
            "authorized_name": "the authorized person's name", "authorized_email": "the authorized person's email"}
STATES = {"in review": "submitted", "submitted": "submitted", "waiting for signature": "waiting_for_signature",
          "in progress": "in_progress", "completed": "completed", "action required": "rejected", "canceled": "rejected",
          "cancelled": "rejected", "expired": "rejected"}
OPEN = ("submitted", "waiting_for_signature", "in_progress", "foc_set")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def looks_like_pdf(data: bytes) -> bool:
    return data[:5] == b"%PDF-"


def submit(rt: Any, actor: Actor, agency_id: int, client_id: int, form: dict[str, Any], *, bill: bytes) -> int:
    require(rt, actor, agency_id, client_id)
    data = {k: str(form.get(k, "") or "").strip()[:200] for k in (*REQUIRED, "pin", "number", "cell_phone")}
    missing = [label for key, label in REQUIRED.items() if not data[key]]
    if missing:
        raise Invalid("Add " + ", ".join(missing) + ".")
    number, ok = normalize.phone(data["number"])
    cell, cell_ok = normalize.phone(data["cell_phone"])
    if not number or not ok:
        raise Invalid("Type the number to move, a US number like 559-555-0100.")
    if not cell or not cell_ok:
        raise Invalid("Add the cell phone to ring once the number has moved.")
    if not _EMAIL.match(data["authorized_email"]):
        raise Invalid("The authorized person's email does not look right.")
    if not bill or not looks_like_pdf(bill) or len(bill) > MAX_BILL_BYTES:
        raise Invalid("Attach a recent bill from the carrier as a PDF (5 MB at most).")
    with rt.crm._reading() as conn:
        if conn.execute("SELECT 1 FROM phone_numbers WHERE number = ? AND status = 'active'", (number,)).fetchone():
            raise Invalid("That number is already in Solwise.")
        if conn.execute("SELECT 1 FROM port_requests WHERE number = ? AND status IN (%s)" % ",".join("?" * len(OPEN)),
                        (number, *OPEN)).fetchone():
            raise Invalid("That number is already being moved.")
    twilio = rt.providers(agency_id, client_id).twilio
    document = twilio.upload_document(name="recent-bill.pdf", content=bill)
    made = twilio.create_port_in(
        losing_carrier_information={
            "customer_type": "Business", "customer_name": data["billing_name"], "account_number": data["account_number"],
            "account_telephone_number": number, "authorized_representative": data["authorized_name"],
            "authorized_representative_email": data["authorized_email"],
            "address": {"street": data["street"], "city": data["city"], "state": data["region"],
                        "zip": data["postal_code"], "country": "US"}},
        phone_numbers=[{"phone_number": number, "pin": data["pin"] or None}],
        notification_emails=[data["authorized_email"]], documents=[document])
    details = rt.sealer.seal(json.dumps(data | {"number": number, "cell_phone": cell})) if rt.sealer else ""

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        port_id = int(conn.execute(
            "INSERT INTO port_requests (agency_id, client_id, number, details, twilio_sid, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'submitted', ?, ?)",
            (agency_id, client_id, number, details, str(made.get("port_in_request_sid", "")), rt.msg.now(),
             rt.msg.now())).lastrowid)
        rt.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                    action="messaging.setup", target_type="port_request", target_id=port_id,
                    summary=f"Asked to move {number} into Solwise")
        return port_id
    return rt.crm._run(actor, agency_id, "messaging.setup", client_id=client_id, apply=go)


def refresh(rt: Any, agency_id: int, client_id: int, port_id: int) -> str:
    """Ask Twilio how the port is going; on completion the number becomes the main line. Returns the status."""
    with rt.crm._reading() as conn:
        row = conn.execute("SELECT * FROM port_requests WHERE id = ? AND client_id = ?", (port_id, client_id)).fetchone()
    if row is None or not row["twilio_sid"]:
        return "not_found"
    if row["status"] not in OPEN:
        return str(row["status"])
    twilio = rt.providers(agency_id, client_id).twilio
    remote = twilio.get_port_in(row["twilio_sid"])
    status = STATES.get(str(remote.get("port_in_request_status", "")).strip().lower(), row["status"])
    date = str(remote.get("target_port_in_date") or "")[:10]
    if status == "in_progress" and date:
        status = "foc_set"
    lines = [n for n in remote.get("phone_numbers") or [] if isinstance(n, dict)]
    line = next((n for n in lines if n.get("phone_number") == row["number"]), lines[0] if lines else {})
    # the reason is per number (Port In API v1); the older top-level field is read only when that is empty
    reason = str(line.get("rejection_reason") or remote.get("rejection_reason") or "")[:300] if status == "rejected" else ""
    ported_sid = ""
    if status == "completed":
        # a port's own per-number SID is PU...; webhooks and storage need the IncomingPhoneNumber (PN...) on the account
        ported_sid = twilio.find_number(row["number"])
        if ported_sid:
            with rt.crm._reading() as conn:
                account = conn.execute("SELECT messaging_service_sid FROM messaging_accounts WHERE client_id = ?",
                                       (client_id,)).fetchone()
            if account is not None and account["messaging_service_sid"]:   # texts can come from the moved number
                twilio.add_number_to_service(account["messaging_service_sid"], ported_sid)
            twilio.update_number(ported_sid, voice_url=rt.url("/hooks/twilio/voice"),
                                 voice_fallback_url=fallback_voice_url(None, recording_url=rt.url("/hooks/twilio/status")),
                                 sms_url=rt.url("/hooks/twilio/sms"),
                                 sms_fallback_url=FALLBACK_SMS_URL, status_url=rt.url("/hooks/twilio/status"))
    with rt.crm.transaction() as conn:
        current = conn.execute("SELECT status FROM port_requests WHERE id = ?", (port_id,)).fetchone()
        if current is None or current["status"] not in OPEN:
            return str(current["status"]) if current else "not_found"
        conn.execute("UPDATE port_requests SET status = ?, foc_date = CASE WHEN ? <> '' THEN ? ELSE foc_date END, "
                     "reason = ?, updated_at = ? WHERE id = ?", (status, date, date, reason, rt.msg.now(), port_id))
        if status == "completed":
            data = json.loads(rt.sealer.open(row["details"])) if rt.sealer and row["details"] else {}
            conn.execute("INSERT INTO phone_numbers (agency_id, client_id, number, twilio_sid, mode, business_phone, "
                         "created_at) VALUES (?, ?, ?, ?, 'main_line', ?, ?)",
                         (agency_id, client_id, row["number"], ported_sid, data.get("cell_phone", ""), rt.msg.now()))
            rt.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=row["twilio_sid"], actor="system:porting",
                        action="messaging.setup", target_type="port_request", target_id=port_id,
                        summary=f"{row['number']} moved into Solwise and is now the main line")
    return status


def summary(rt: Any, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
    """The client's port requests for the setup page, secrets shown only as "set"."""
    require(rt, actor, agency_id, client_id)
    with rt.crm._reading() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM port_requests WHERE client_id = ? ORDER BY id DESC",
                                              (client_id,))]
    out = []
    for r in rows:
        data = json.loads(rt.sealer.open(r["details"])) if rt.sealer and r["details"] else {}
        out.append({"id": r["id"], "number": r["number"], "status": r["status"], "foc_date": r["foc_date"],
                    "reason": r["reason"], "carrier": data.get("carrier", ""),
                    "authorized_name": data.get("authorized_name", ""),
                    "authorized_email": data.get("authorized_email", ""), "cell_phone": data.get("cell_phone", ""),
                    "account_number": "set" if data.get("account_number") else "",
                    "pin": "set" if data.get("pin") else ""})
    return out


def poll_all(msg: Any, rt: Any) -> None:
    with msg.crm._reading() as conn:
        rows = [dict(r) for r in conn.execute("SELECT id, agency_id, client_id FROM port_requests WHERE status IN (%s)"
                                              % ",".join("?" * len(OPEN)), OPEN)]
    for row in rows:   # one client's failure never stops the others (phase 2)
        try:
            refresh(rt, row["agency_id"], row["client_id"], row["id"])
        except (ProviderError, SealError) as error:
            log.warning("Number move check %s failed (%s)", row["id"], getattr(error, "code", type(error).__name__))

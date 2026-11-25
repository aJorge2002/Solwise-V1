"""Client phone numbers: the Twilio sub-account, buying, routing settings, the forwarding test, releasing.
Owner and admin only (``messaging.setup``). Network calls happen before the database write, never inside it."""

from __future__ import annotations

import sqlite3
from typing import Any

from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import Principal
from gambit.integrations.http import ProviderError
from gambit.messaging.twilio import FALLBACK_SMS_URL, fallback_voice_url

NUMBER_MONTHLY_MICRO = 1_150_000   # about $1.15 a month for a US local number (Twilio, 2026)
DEFAULT_TEXTBACK = "Sorry we missed your call! This is {business}. How can we help? Reply STOP to opt out."


def require(rt: Any, actor: Actor, agency_id: int, client_id: int, action: str = "messaging.setup") -> None:
    def go(conn: sqlite3.Connection, p: Principal) -> None:
        if action not in p.allowed or p.is_agent and action == "messaging.setup":
            raise Forbidden(action)
    rt.crm._read(actor, agency_id, go, client_id=client_id)


def month(rt: Any) -> str:
    return rt.msg.now()[:7]


def add_usage(conn: sqlite3.Connection, agency_id: int, client_id: int, month_text: str, kind: str, cost_micro: int,
              quantity: int = 1) -> None:
    conn.execute("INSERT INTO usage (agency_id, client_id, month, kind, quantity, cost_micro) VALUES (?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT(client_id, month, kind) DO UPDATE SET quantity = quantity + excluded.quantity, "
                 "cost_micro = cost_micro + excluded.cost_micro", (agency_id, client_id, month_text, kind, quantity, cost_micro))


def ensure_subaccount(rt: Any, agency_id: int, client_id: int) -> None:
    with rt.crm._reading() as conn:
        row = conn.execute("SELECT subaccount_sid FROM messaging_accounts WHERE client_id = ?", (client_id,)).fetchone()
        name = conn.execute("SELECT name FROM client_accounts WHERE id = ?", (client_id,)).fetchone()["name"]
    if row and row["subaccount_sid"]:
        return
    made = rt.providers(agency_id).twilio.create_subaccount(f"Solwise client {client_id}: {name}"[:64])
    token = rt.sealer.seal(made.get("auth_token", "")) if rt.sealer else ""
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO messaging_accounts (client_id, agency_id, subaccount_sid, subaccount_token, updated_at) "
                     "VALUES (?, ?, ?, ?, ?) ON CONFLICT(client_id) DO UPDATE SET subaccount_sid = excluded.subaccount_sid, "
                     "subaccount_token = excluded.subaccount_token", (client_id, agency_id, made["sid"], token, rt.msg.now()))


def search(rt: Any, actor: Actor, agency_id: int, client_id: int, area_code: str) -> list[dict[str, Any]]:
    require(rt, actor, agency_id, client_id)
    code = normalize.digits(area_code)[:3]
    if len(code) != 3:
        raise Invalid("Type a 3 digit area code, like 559.")
    ensure_subaccount(rt, agency_id, client_id)
    return rt.providers(agency_id, client_id).twilio.search_numbers(code)


def _number_row(conn: sqlite3.Connection, client_id: int, number_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM phone_numbers WHERE id = ? AND client_id = ? AND status = 'active'",
                       (number_id, client_id)).fetchone()
    if row is None:
        raise NotFound()
    return row


def buy(rt: Any, actor: Actor, agency_id: int, client_id: int, number: str) -> int:
    require(rt, actor, agency_id, client_id)
    e164, ok = normalize.phone(number)
    if not ok:
        raise Invalid("Pick one of the numbers offered.")
    ensure_subaccount(rt, agency_id, client_id)
    bought = rt.providers(agency_id, client_id).twilio.buy_number(
        e164, voice_url=rt.url("/hooks/twilio/voice"),
        voice_fallback_url=fallback_voice_url(None, recording_url=rt.url("/hooks/twilio/status")),
        sms_url=rt.url("/hooks/twilio/sms"), sms_fallback_url=FALLBACK_SMS_URL, status_url=rt.url("/hooks/twilio/status"))

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        number_id = int(conn.execute("INSERT INTO phone_numbers (agency_id, client_id, number, twilio_sid, monthly_micro, "
                                     "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                                     (agency_id, client_id, e164, bought.get("sid", ""), NUMBER_MONTHLY_MICRO,
                                      rt.msg.now())).lastrowid)
        add_usage(conn, agency_id, client_id, month(rt), "number", NUMBER_MONTHLY_MICRO)
        rt.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                    action="messaging.setup", target_type="phone_number", target_id=number_id, summary=f"Bought {e164}")
        return number_id
    return rt.crm._run(actor, agency_id, "messaging.setup", client_id=client_id, apply=go)


def update_routing(rt: Any, actor: Actor, agency_id: int, client_id: int, number_id: int, *, mode: str,
                   business_phone: str, ring_seconds: int, retell_number: str, textback: str, recording: bool,
                   screening: bool) -> None:
    require(rt, actor, agency_id, client_id)
    if mode not in ("forwarding", "main_line"):
        raise Invalid("Pick how calls reach this number.")
    business, b_ok = normalize.phone(business_phone)
    retell, r_ok = normalize.phone(retell_number)
    if (business and not b_ok) or (retell and not r_ok):
        raise Invalid("Phone numbers here need to be US or Canada numbers.")
    if mode == "main_line" and not business:
        raise Invalid("A main line needs the business phone to ring.")
    ring = int(ring_seconds or 20)
    if not 5 <= ring <= 60:
        raise Invalid("Ring time is 5 to 60 seconds.")
    text = (textback or "").strip()
    if text and "STOP" not in text.upper():
        raise Invalid('The text-back must say how to opt out, like "Reply STOP to opt out."')
    with rt.crm._reading() as conn:
        row = _number_row(conn, client_id, number_id)
    if retell != row["retell_number"]:
        rt.providers(agency_id, client_id).twilio.update_number(
            row["twilio_sid"], voice_fallback_url=fallback_voice_url(retell, recording_url=rt.url("/hooks/twilio/status")))

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _number_row(conn, client_id, number_id)
        conn.execute("UPDATE phone_numbers SET mode = ?, business_phone = ?, ring_seconds = ?, retell_number = ?, "
                     "textback = ?, recording = ?, screening = ? WHERE id = ?",
                     (mode, business, ring, retell, text, int(recording), int(screening), number_id))
        rt.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                    action="messaging.setup", target_type="phone_number", target_id=number_id, summary="Call routing changed")
    rt.crm._run(actor, agency_id, "messaging.setup", client_id=client_id, apply=go)


def release(rt: Any, actor: Actor, agency_id: int, client_id: int, number_id: int, *, confirm: str) -> None:
    require(rt, actor, agency_id, client_id)
    with rt.crm._reading() as conn:
        row = _number_row(conn, client_id, number_id)
    if normalize.phone(confirm)[0] != row["number"]:
        raise Invalid("Type the number exactly to release it. Calls and texts to it will stop.")
    rt.providers(agency_id, client_id).twilio.release_number(row["twilio_sid"])

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        conn.execute("UPDATE phone_numbers SET status = 'released', released_at = ? WHERE id = ?", (rt.msg.now(), number_id))
        rt.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                    action="messaging.setup", target_type="phone_number", target_id=number_id,
                    summary=f"Released {row['number']}")
    rt.crm._run(actor, agency_id, "messaging.setup", client_id=client_id, apply=go)


def test_call(rt: Any, actor: Actor, agency_id: int, client_id: int, number_id: int) -> None:
    """Call the business phone from the Solwise number and let it ring out: if forwarding is on, the call comes back."""
    require(rt, actor, agency_id, client_id)
    with rt.crm._reading() as conn:
        row = _number_row(conn, client_id, number_id)
    if not row["business_phone"]:
        raise Invalid("Add the business phone first.")
    rt.providers(agency_id, client_id).twilio.place_test_call(to=row["business_phone"], from_=row["number"],
                                                             twiml='<Response><Pause length="40"/></Response>')


def delete_client(rt: Any, actor: Actor, agency_id: int, client_id: int, *, confirm_name: str) -> None:
    """Delete a client for good: after the typed name matches, release its numbers at Twilio (texts and calls to them
    stop), then the CRM delete removes everything under the client. A number Twilio cannot release stops the delete."""
    def allowed(conn: sqlite3.Connection, p: Principal) -> None:
        if p.is_agent or "client.delete" not in p.allowed:   # checked before anything irreversible at Twilio
            raise Forbidden("client.delete")
    rt.crm._read(actor, agency_id, allowed, client_id=client_id)
    client = rt.crm.get_client(actor, agency_id, client_id)
    if confirm_name != client["name"]:
        raise Invalid("Type the client's name exactly to delete it.")
    with rt.crm._reading() as conn:
        lines = [dict(r) for r in conn.execute("SELECT id, number, twilio_sid FROM phone_numbers WHERE client_id = ? "
                                               "AND status = 'active'", (client_id,))]
    if lines:
        twilio = rt.providers(agency_id, client_id).twilio
        for line in lines:
            try:
                if line["twilio_sid"]:
                    twilio.release_number(line["twilio_sid"])
            except ProviderError as error:
                if error.code != "not_found":
                    raise Invalid("Twilio could not release " + line["number"] + " just now, so nothing was deleted. "
                                  "Try again in a minute.") from None
            with rt.crm.transaction() as conn:
                conn.execute("UPDATE phone_numbers SET status = 'released', released_at = ? WHERE id = ?",
                             (rt.msg.now(), line["id"]))
    rt.crm.delete_client(actor, agency_id, client_id, confirm_name)


def charge_held(msg: Any) -> None:
    """The worker's 15 minute job (phase 2): every number held at any time this month costs its monthly fee for this
    month, not only the month it was bought. Idempotent: the month's "number" usage is raised to what is held, never
    added twice (a number bought this month was already counted by ``buy``)."""
    this = msg.now()[:7]
    year, mon = int(this[:4]), int(this[5:7])
    start, end = f"{this}-01", (f"{year + 1}-01-01" if mon == 12 else f"{year}-{mon + 1:02d}-01")
    with msg.crm.transaction() as conn:
        held = conn.execute("SELECT agency_id, client_id, COUNT(*) AS quantity, SUM(monthly_micro) AS cost FROM "
                            "phone_numbers WHERE monthly_micro > 0 AND created_at < ? AND (status = 'active' OR "
                            "(released_at <> '' AND released_at >= ?)) GROUP BY agency_id, client_id",
                            (end, start)).fetchall()
        for row in held:
            conn.execute("INSERT INTO usage (agency_id, client_id, month, kind, quantity, cost_micro) VALUES "
                         "(?, ?, ?, 'number', ?, ?) ON CONFLICT(client_id, month, kind) DO UPDATE SET "
                         "quantity = MAX(quantity, excluded.quantity), cost_micro = MAX(cost_micro, excluded.cost_micro)",
                         (row["agency_id"], row["client_id"], this, row["quantity"], row["cost"]))

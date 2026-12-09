"""Invoices, retainers and payments for an agency's clients (project 7). Owners and admins only (``billing.manage``).
Amounts are whole cents. An invoice is paid only by a webhook this agency's Stripe signed, or by a member's press
("Mark as paid"). Network calls (Stripe) happen outside database transactions."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import sqlite3
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from gambit.crm import brand
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import CrmService, Principal
from gambit.messaging import notify
from gambit.money.stripe import SignatureError
from gambit.results.report import _count

log = logging.getLogger(__name__)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
KIND_LABELS = {"sms_out": "Texts sent", "sms_in": "Texts received", "email_out": "Emails sent", "number": "Phone numbers",
               "call": "Call minutes", "a2p": "Texting registration",
               "ai_reply": "Sol replies", "ai_agent": "AI agent messages"}   # 2026-11-24 (agents): billed at the AI markup


def _now(crm: CrmService) -> str:
    return datetime.fromisoformat(crm._now().replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None,
                                                                                            microsecond=0).isoformat()


def cents(value: Any) -> int:
    text = str(value if value is not None else "").replace(",", "").replace("$", "").strip() or "0"
    try:
        amount = int((Decimal(text) * 100).quantize(Decimal("1")))
    except InvalidOperation:
        raise Invalid("Type amounts in dollars, like 1,500 or 49.50.") from None
    if not 0 <= amount <= 100_000_000_00:
        raise Invalid("Type amounts in dollars, like 1,500 or 49.50.")
    return amount


def _require(p: Principal) -> None:
    if p.is_agent or "billing.manage" not in p.allowed:
        raise Forbidden("billing.manage")


def _run(crm: CrmService, actor: Actor, agency_id: int, client_id: int | None, fn: Any) -> Any:
    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> Any:
        _require(p)
        if client_id is not None:
            crm._client(conn, p, client_id)
        return fn(conn, batch, p)
    return crm._run(actor, agency_id, "billing.manage", client_id=client_id, apply=go)


def _read(crm: CrmService, actor: Actor, agency_id: int, client_id: int | None, fn: Any) -> Any:
    def go(conn: sqlite3.Connection, p: Principal) -> Any:
        _require(p)
        return fn(conn, p)
    return crm._read(actor, agency_id, go, client_id=client_id)


# ------------------------------------------------------------------ the agency's Stripe
def set_stripe(crm: CrmService, sealer: Any, agency_id: int, *, key: str, webhook_secret: str, markup: int | None = None) -> None:
    if markup is not None and not 0 <= int(markup) <= 500:
        raise Invalid("The markup is 0 to 500 percent.")
    with crm.transaction() as conn:
        conn.execute("INSERT INTO agency_payments (agency_id, updated_at) VALUES (?, ?) ON CONFLICT(agency_id) DO NOTHING",
                     (agency_id, crm._now()))
        if key:
            conn.execute("UPDATE agency_payments SET stripe_key = ? WHERE agency_id = ?", (sealer.seal(key), agency_id))
        if webhook_secret:
            conn.execute("UPDATE agency_payments SET webhook_secret = ? WHERE agency_id = ?",
                         (sealer.seal(webhook_secret), agency_id))
        if markup is not None:
            conn.execute("UPDATE agency_payments SET markup_percent = ? WHERE agency_id = ?", (int(markup), agency_id))
        conn.execute("UPDATE agency_payments SET updated_at = ? WHERE agency_id = ?", (crm._now(), agency_id))


def _keys(crm: CrmService, sealer: Any, agency_id: int) -> tuple[str, str]:
    with crm._reading() as conn:
        row = conn.execute("SELECT stripe_key, webhook_secret FROM agency_payments WHERE agency_id = ?", (agency_id,)).fetchone()
    if row is None or sealer is None:
        return "", ""
    return (sealer.open(row["stripe_key"]) if row["stripe_key"] else "",
            sealer.open(row["webhook_secret"]) if row["webhook_secret"] else "")


# ------------------------------------------------------------------ invoices
def _clean_lines(lines: Any) -> list[tuple[str, int, int]]:
    out = []
    for line in lines or []:
        text = str((line or {}).get("description", "")).strip()[:200]
        try:
            quantity = int((line or {}).get("quantity") or 1)
        except (TypeError, ValueError):
            quantity = 0
        if not text or not 1 <= quantity <= 100_000:
            raise Invalid("Each line needs a description and a quantity of at least 1.")
        out.append((text, quantity, cents((line or {}).get("unit"))))
    if len(out) > 100:
        raise Invalid("An invoice has at most 100 lines.")
    return out


def _total(conn: sqlite3.Connection, invoice_id: int) -> None:
    total = conn.execute("SELECT COALESCE(SUM(quantity * unit_cents), 0) FROM invoice_lines WHERE invoice_id = ?",
                         (invoice_id,)).fetchone()[0]
    conn.execute("UPDATE invoices SET total_cents = ? WHERE id = ?", (total, invoice_id))


def create_invoice(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, title: str, to_email: str,
                   due_date: str, lines: Any) -> int:
    clean, email = _clean_lines(lines), (to_email or "").strip().lower()
    if email and not _EMAIL.match(email):
        raise Invalid("That email does not look right.")

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        inv, number = insert_invoice(conn, crm, agency_id, client_id, title=title, email=email, due_date=due_date,
                                     lines=clean)
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="billing.manage",
                 target_type="invoice", target_id=inv, summary=f"Invoice {number}")
        return inv
    return _run(crm, actor, agency_id, client_id, fn)


def insert_invoice(conn: sqlite3.Connection, crm: CrmService, agency_id: int, client_id: int, *, title: str, email: str,
                   due_date: str, lines: list[tuple[str, int, int]]) -> tuple[int, int]:
    """A draft with its next number and checked lines, inside the caller's transaction: (invoice id, number)."""
    conn.execute("INSERT INTO agency_payments (agency_id, updated_at) VALUES (?, ?) ON CONFLICT(agency_id) DO NOTHING",
                 (agency_id, crm._now()))
    number = conn.execute("SELECT next_number FROM agency_payments WHERE agency_id = ?", (agency_id,)).fetchone()[0]
    conn.execute("UPDATE agency_payments SET next_number = next_number + 1 WHERE agency_id = ?", (agency_id,))
    now = _now(crm)
    inv = int(conn.execute("INSERT INTO invoices (agency_id, client_id, number, title, to_email, due_date, pay_token, "
                           "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (agency_id, client_id, number, (title or "").strip()[:120], email, (due_date or "")[:10],
                            secrets.token_urlsafe(24), now, now)).lastrowid)
    for i, (text, quantity, unit) in enumerate(lines):
        conn.execute("INSERT INTO invoice_lines (invoice_id, description, quantity, unit_cents, position) VALUES "
                     "(?, ?, ?, ?, ?)", (inv, text, quantity, unit, i))
    _total(conn, inv)
    return inv, int(number)


def _draft(conn: sqlite3.Connection, client_id: int, invoice_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM invoices WHERE id = ? AND client_id = ?", (invoice_id, client_id)).fetchone()
    if row is None:
        raise NotFound()
    if row["status"] != "draft":
        raise Invalid("Only a draft can change. Void it and make a new one.")
    return row


def set_lines(crm: CrmService, actor: Actor, agency_id: int, client_id: int, invoice_id: int, *, lines: Any,
              title: str | None = None, to_email: str | None = None, due_date: str | None = None) -> None:
    clean = _clean_lines(lines)
    email = (to_email or "").strip().lower() if to_email is not None else None
    if email and not _EMAIL.match(email):
        raise Invalid("That email does not look right.")

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _draft(conn, client_id, invoice_id)
        conn.execute("DELETE FROM invoice_lines WHERE invoice_id = ?", (invoice_id,))
        for i, (text, quantity, unit) in enumerate(clean):
            conn.execute("INSERT INTO invoice_lines (invoice_id, description, quantity, unit_cents, position) VALUES "
                         "(?, ?, ?, ?, ?)", (invoice_id, text, quantity, unit, i))
        for col, value in (("title", title), ("to_email", email), ("due_date", due_date)):
            if value is not None:
                conn.execute(f"UPDATE invoices SET {col} = ? WHERE id = ?", (value.strip()[:120], invoice_id))
        conn.execute("UPDATE invoices SET updated_at = ? WHERE id = ?", (_now(crm), invoice_id))
        _total(conn, invoice_id)
    _run(crm, actor, agency_id, client_id, fn)


def add_usage_lines(crm: CrmService, actor: Actor, agency_id: int, client_id: int, invoice_id: int, *, month: str) -> int:
    """A month's Twilio and Amazon costs as lines, raised by the markup for each kind (2026-11-24: the Rebilling page's
    markups, the client's own where set; see ``resale.usage_lines``). Returns how many lines were added."""
    from gambit.money import resale   # resale builds on this module
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        raise Invalid("Pick a month.")

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        _draft(conn, client_id, invoice_id)
        # 2026-11-24 review: a month's usage is billed once, by hand or by the monthly drafts (a voided one frees it)
        billed = conn.execute("SELECT i.number, i.id FROM usage_invoices u JOIN invoices i ON i.id = u.invoice_id WHERE "
                              "u.client_id = ? AND u.month = ? AND i.status <> 'void'", (client_id, month)).fetchone()
        if billed is not None and int(billed["id"]) != invoice_id:
            raise Invalid(f"This month's usage is already on invoice {billed['number']}. Void that one first.")
        conn.execute("INSERT INTO usage_invoices (client_id, month, agency_id, invoice_id, created_at) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(client_id, month) DO UPDATE SET invoice_id = excluded.invoice_id",
                     (client_id, month, agency_id, invoice_id, crm._now()))
        start = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM invoice_lines WHERE invoice_id = ?",
                             (invoice_id,)).fetchone()[0]
        lines = resale.usage_lines(conn, agency_id, client_id, month)
        for i, (text, _quantity, amount) in enumerate(lines):
            conn.execute("INSERT INTO invoice_lines (invoice_id, description, quantity, unit_cents, position) VALUES "
                         "(?, ?, 1, ?, ?)", (invoice_id, text, amount, start + i))
        _total(conn, invoice_id)
        return len(lines)
    return _run(crm, actor, agency_id, client_id, fn)


def get_invoice(crm: CrmService, actor: Actor, agency_id: int, client_id: int, invoice_id: int) -> dict[str, Any]:
    def fn(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM invoices WHERE id = ? AND client_id = ?", (invoice_id, client_id)).fetchone()
        if row is None:
            raise NotFound()
        lines = [dict(r) | {"amount_cents": r["quantity"] * r["unit_cents"]} for r in conn.execute(
            "SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY position, id", (invoice_id,))]
        return dict(row) | {"lines": lines}
    return _read(crm, actor, agency_id, client_id, fn)


def send_invoice(crm: CrmService, actor: Actor, agency_id: int, client_id: int, invoice_id: int, *, url: Any) -> str:
    if not crm.agency_active(agency_id):   # 2026-11-23: a suspended agency sends nothing
        raise Invalid("This agency is paused, so nothing can be sent. Contact Solwise support.")

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> str:
        return send_in(conn, crm, agency_id, client_id, invoice_id, url=url, actor=str(actor), batch=batch)
    return _run(crm, actor, agency_id, client_id, fn)


def send_in(conn: sqlite3.Connection, crm: CrmService, agency_id: int, client_id: int, invoice_id: int, *, url: Any,
            actor: str, batch: str) -> str:
    """Mark the invoice sent and queue its email, inside the caller's transaction (a member's Send, or the 2nd of the
    month when the agency switched that on). Returns the address."""
    row = conn.execute("SELECT i.*, c.name FROM invoices i JOIN client_accounts c ON c.id = i.client_id WHERE i.id = ? AND "
                       "i.client_id = ?", (invoice_id, client_id)).fetchone()
    if row is None:
        raise NotFound()
    from gambit.crm.onboarding import is_sample
    if is_sample(conn, client_id):   # Stage 2 review I2: no email and no live pay link for sample data
        raise Invalid("This is sample data, so nothing is sent.")
    if row["status"] not in ("draft", "sent"):
        raise Invalid("This invoice is already paid or void.")
    if not row["to_email"]:
        raise Invalid("Add the address the invoice goes to.")
    if row["total_cents"] <= 0:
        raise Invalid("Add at least one line with an amount.")
    # 2026-11-24 (white label): the agency's brand name when it saved one
    agency = brand.sender_name(conn, agency_id) or conn.execute("SELECT name FROM agencies WHERE id = ?",
                                                                (agency_id,)).fetchone()["name"]
    conn.execute("UPDATE invoices SET status = 'sent', updated_at = ? WHERE id = ?", (_now(crm), invoice_id))
    link = url(f"/pay/{row['pay_token']}")
    notify.queue_notice(conn, agency_id, client_id, to=row["to_email"],
                        subject=f"Invoice {row['number']} from {agency}: ${row['total_cents'] / 100:,.2f}",
                        body=f"Hi {row['name']},\n\nHere is invoice {row['number']}" +
                             (f" for {row['title']}" if row["title"] else "") +
                             f": ${row['total_cents'] / 100:,.2f}" +
                             (f", due {row['due_date']}" if row["due_date"] else "") +
                             f".\n\nSee it and pay by card: {link}\n\nThank you,\n{agency}\n",
                        key=f"invoice:{invoice_id}:{_now(crm)}", now=_now(crm))
    crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=actor, action="billing.manage",
             target_type="invoice", target_id=invoice_id, summary=f"Invoice {row['number']} sent")
    return str(row["to_email"])


def _record_payment(conn: sqlite3.Connection, crm: CrmService, *, agency_id: int, client_id: int, amount: int,
                    reference: str, how: str, invoice_id: int | None = None, retainer_id: int | None = None) -> bool:
    try:
        conn.execute("INSERT INTO payments (agency_id, client_id, invoice_id, retainer_id, amount_cents, reference, how, at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (agency_id, client_id, invoice_id, retainer_id, amount, reference, how,
                                                         _now(crm)))
    except sqlite3.IntegrityError:
        return False   # the same payment again
    return True


def mark_paid(crm: CrmService, actor: Actor, agency_id: int, client_id: int, invoice_id: int, *, how: str) -> None:
    how = how if how in ("check", "cash", "bank transfer", "other") else "other"

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        row = conn.execute("SELECT * FROM invoices WHERE id = ? AND client_id = ?", (invoice_id, client_id)).fetchone()
        if row is None:
            raise NotFound()
        if row["status"] != "sent":
            raise Invalid("Only a sent invoice can be marked as paid.")
        conn.execute("UPDATE invoices SET status = 'paid', paid_at = ?, paid_how = ?, updated_at = ? WHERE id = ?",
                     (_now(crm), how, _now(crm), invoice_id))
        _record_payment(conn, crm, agency_id=agency_id, client_id=client_id, amount=row["total_cents"],
                        reference=f"manual:{invoice_id}", how=how, invoice_id=invoice_id)
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="billing.manage",
                 target_type="invoice", target_id=invoice_id, summary=f"Invoice {row['number']} paid by {how}")
    _run(crm, actor, agency_id, client_id, fn)


def void_invoice(crm: CrmService, actor: Actor, agency_id: int, client_id: int, invoice_id: int) -> None:
    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        row = conn.execute("SELECT * FROM invoices WHERE id = ? AND client_id = ?", (invoice_id, client_id)).fetchone()
        if row is None:
            raise NotFound()
        if row["status"] == "paid":
            raise Invalid("A paid invoice cannot be voided. Refund it in Stripe.")
        conn.execute("UPDATE invoices SET status = 'void', updated_at = ? WHERE id = ?", (_now(crm), invoice_id))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="billing.manage",
                 target_type="invoice", target_id=invoice_id, summary=f"Invoice {row['number']} voided")
    _run(crm, actor, agency_id, client_id, fn)


# ------------------------------------------------------------------ public pay pages
def invoice_for_token(crm: CrmService, token: str) -> dict[str, Any] | None:
    with crm._reading() as conn:
        row = conn.execute("SELECT i.*, c.name AS client_name, a.name AS agency_name FROM invoices i JOIN client_accounts c "
                           "ON c.id = i.client_id JOIN agencies a ON a.id = i.agency_id WHERE i.pay_token = ? AND "
                           "i.status IN ('sent', 'paid')", (token or "",)).fetchone()
        if row is None:
            return None
        lines = [dict(r) | {"amount_cents": r["quantity"] * r["unit_cents"]} for r in conn.execute(
            "SELECT description, quantity, unit_cents FROM invoice_lines WHERE invoice_id = ? ORDER BY position, id",
            (row["id"],))]
    return dict(row) | {"lines": lines}


MAX_SESSIONS = 10   # checkout sessions remembered per invoice


def _checkout_key(kind: str, row_id: int, *parts: Any) -> str:
    """One Stripe checkout per thing to pay per day: the same request gets the same session back (Stripe keeps an
    idempotency key 24 hours). Anything that changes the checkout (amount, address) changes the key."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]
    return f"solwise-{kind}-{row_id}-{datetime.now(UTC).date().isoformat()}-{digest}"


def start_checkout(crm: CrmService, sealer: Any, stripe: Any, token: str, *, base: str) -> str:
    found = invoice_for_token(crm, token)
    if found is None or found["status"] != "sent":
        raise NotFound()
    key, _secret = _keys(crm, sealer, found["agency_id"])
    if not key:
        raise Invalid("Card payments are not set up yet. Please contact us to pay another way.")
    session = stripe.create_checkout(key, mode="payment", amount_cents=found["total_cents"],
                                     name=f"Invoice {found['number']} from {found['agency_name']}",
                                     success_url=f"{base}/pay/{token}?paid=1", cancel_url=f"{base}/pay/{token}",
                                     metadata={"invoice": token, "agency": str(found["agency_id"])},
                                     idempotency_key=_checkout_key("invoice", found["id"], found["total_cents"], base, token))
    with crm.transaction() as conn:
        # 2026-12-08 (security M3): every checkout started for this invoice is remembered (comma separated, newest last,
        # at most MAX_SESSIONS), so a bank payment begun in an earlier one still pays the invoice when it completes
        row = conn.execute("SELECT stripe_session_id FROM invoices WHERE id = ?", (found["id"],)).fetchone()
        known = [x for x in str(row[0] if row else "").split(",") if x and x != session["id"]]
        conn.execute("UPDATE invoices SET stripe_session_id = ? WHERE id = ?",
                     (",".join([*known, session["id"]][-MAX_SESSIONS:]), found["id"]))
    return session["url"]


# ------------------------------------------------------------------ retainers
def create_retainer(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, name: str, monthly: Any) -> int:
    name, amount = (name or "").strip()[:120], cents(monthly)
    if not name or amount <= 0:
        raise Invalid("Name the retainer and give a monthly amount.")

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        from gambit.crm.onboarding import is_sample
        if is_sample(conn, client_id):   # Stage 2 review I2: a pay link on sample data could take a real card
            raise Invalid("This is sample data, so it takes no retainer.")
        ret = int(conn.execute("INSERT INTO retainers (agency_id, client_id, name, monthly_cents, pay_token, created_at) VALUES "
                               "(?, ?, ?, ?, ?, ?)", (agency_id, client_id, name, amount, secrets.token_urlsafe(24),
                                                      _now(crm))).lastrowid)
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="billing.manage",
                 target_type="retainer", target_id=ret, summary=f"Retainer {name}")
        return ret
    return _run(crm, actor, agency_id, client_id, fn)


def retainer_for_token(crm: CrmService, token: str) -> dict[str, Any] | None:
    with crm._reading() as conn:
        row = conn.execute("SELECT r.*, c.name AS client_name, a.name AS agency_name FROM retainers r JOIN client_accounts c ON "
                           "c.id = r.client_id JOIN agencies a ON a.id = r.agency_id WHERE r.pay_token = ?",
                           (token or "",)).fetchone()
    return dict(row) if row else None


def start_retainer_checkout(crm: CrmService, sealer: Any, stripe: Any, token: str, *, base: str) -> str:
    found = retainer_for_token(crm, token)
    if found is None or found["status"] != "pending":
        raise NotFound()
    key, _secret = _keys(crm, sealer, found["agency_id"])
    if not key:
        raise Invalid("Card payments are not set up yet. Please contact us.")
    session = stripe.create_checkout(key, mode="subscription", amount_cents=found["monthly_cents"],
                                     name=f"{found['name']} ({found['agency_name']})",
                                     success_url=f"{base}/pay/r/{token}?paid=1", cancel_url=f"{base}/pay/r/{token}",
                                     metadata={"retainer": token, "agency": str(found["agency_id"])},
                                     idempotency_key=_checkout_key("retainer", found["id"], found["monthly_cents"], base,
                                                                   token))
    return session["url"]


# ------------------------------------------------------------------ webhooks
def _id(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("id")
    return str(value) if value else ""


def invoice_subscription(invoice: dict[str, Any]) -> str:
    """The subscription a Stripe invoice belongs to: ``parent.subscription_details.subscription`` since API version
    2025-03-31.basil, ``subscription`` before (same idea as ``billing/sync.py``, copied so money/ stays separate)."""
    parent = (invoice.get("parent") or {}).get("subscription_details") or {}
    return _id(parent.get("subscription")) or _id(invoice.get("subscription"))


def invoice_metadata(invoice: dict[str, Any]) -> dict[str, Any]:
    """The subscription's metadata on an invoice (``subscription_data.metadata`` set at checkout), new shape or old."""
    parent = (invoice.get("parent") or {}).get("subscription_details") or {}
    return parent.get("metadata") or (invoice.get("subscription_details") or {}).get("metadata") or {}


PAID_EVENTS = ("checkout.session.completed", "checkout.session.async_payment_succeeded")


def handle_webhook(crm: CrmService, sealer: Any, stripe: Any, agency_id: int, payload: bytes, signature: str, *,
                   link: Any = None) -> str:
    """'paid', 'started', 'recorded', 'cancelled', 'failed', 'duplicate', 'ignored' or 'refused' (not this agency's
    signature). A bank payment arrives as completed (not yet paid) and later as async_payment_succeeded or _failed.
    2026-11-24 (white label part 2): a plan sign up also answers 'joined' (the client was made), 'waiting' or
    'refunded' (paid after it expired or past the client limit: undone at Stripe). ``link(agency_id)`` starts the
    sign in link in the welcome email."""
    _key, secret = _keys(crm, sealer, agency_id)
    if not secret:   # without the agency's signing secret nothing from "Stripe" can be trusted
        return "refused"
    try:
        event = stripe.parse_event(secret, payload, signature)
    except SignatureError:
        return "refused"
    kind = str(event.get("type", ""))
    obj = (event.get("data") or {}).get("object") or {}
    meta = obj.get("metadata") or {}
    outcome = _apply_event(crm, agency_id, kind, obj, meta, link or (lambda _agency: "http://localhost"))
    if outcome.startswith("duplicate:"):   # a second subscription for a retainer already paying (outside the transaction)
        key, _secret = _keys(crm, sealer, agency_id)
        _stop_duplicate(crm, stripe, agency_id, key, json.loads(outcome.split(":", 1)[1]))
        outcome = "duplicate"
    if outcome.startswith("refund:"):   # a sign up paid that must not become a client (outside the transaction)
        from gambit.money import resale
        key, _secret = _keys(crm, sealer, agency_id)
        resale.undo_signup(crm, stripe, agency_id, key, json.loads(outcome.split(":", 1)[1]))
        outcome = "refunded"
    return outcome


def _stop_duplicate(crm: CrmService, stripe: Any, agency_id: int, key: str, dup: dict[str, Any]) -> None:
    """Cancel the second subscription at Stripe and refund its first charge; anything that fails is written on the
    retainer's activity so the member can finish it by hand in Stripe. Never a 500 to Stripe."""
    notes: list[str] = []
    try:
        stripe.cancel_subscription(key, dup["sub"])
    except Exception as error:   # noqa: BLE001
        log.warning("A second subscription for a retainer of agency %s could not be cancelled (%s)", agency_id,
                    type(error).__name__)
        notes.append(f"Cancel subscription {dup['sub']} in Stripe")
    if dup.get("invoice"):
        try:
            result = stripe.refund_invoice(key, dup["invoice"])
            cents, failed = int(result.get("refunded") or 0), list(result.get("failed") or [])
            if cents:
                notes.append(f"Its first charge of ${cents / 100:,.2f} was refunded")
            if failed:
                notes.append(f"Refund payment {', '.join(failed)} of invoice {dup['invoice']} in Stripe "
                             "(the automatic refund failed)")
            if not cents and not failed:
                notes.append(f"Nothing was paid on it yet; if invoice {dup['invoice']} is paid later, refund it in Stripe")
        except Exception as error:   # noqa: BLE001
            log.warning("The first charge of a second retainer subscription of agency %s could not be refunded (%s)",
                        agency_id, type(error).__name__)
            notes.append(f"Refund invoice {dup['invoice']} in Stripe (the automatic refund failed)")
    else:
        notes.append(f"Check subscription {dup['sub']} in Stripe for a charge to refund")
    with crm.transaction() as conn:
        crm._log(conn, agency_id=agency_id, client_id=dup["client_id"], batch_id=uuid.uuid4().hex, actor="system:stripe",
                 action="billing.manage", target_type="retainer", target_id=dup["retainer_id"], summary=". ".join(notes))


def _apply_event(crm: CrmService, agency_id: int, kind: str, obj: dict[str, Any], meta: dict[str, Any], link: Any) -> str:
    from gambit.money import resale
    with crm.transaction() as conn:
        signup = str(meta.get("signup") or (invoice_metadata(obj).get("signup") if kind == "invoice.paid" else "") or "")
        if signup and kind in resale.SIGNUP_EVENTS:   # 2026-11-24 (white label part 2): a plan's public sign up
            return resale.signup_event(conn, crm, agency_id, kind, obj, signup, link)
        if kind == "checkout.session.async_payment_failed" and meta.get("invoice"):
            row = conn.execute("SELECT id, client_id, number FROM invoices WHERE pay_token = ? AND agency_id = ?",
                               (meta["invoice"], agency_id)).fetchone()
            if row is None:
                return "ignored"
            crm._log(conn, agency_id=agency_id, client_id=row["client_id"], batch_id=uuid.uuid4().hex,
                     actor="system:stripe", action="billing.manage", target_type="invoice", target_id=row["id"],
                     summary=f"Invoice {row['number']}: the bank payment failed, still open")
            return "failed"   # the invoice stays open and its pay link still works
        if kind in PAID_EVENTS and obj.get("mode") == "payment" and meta.get("invoice"):
            row = conn.execute("SELECT * FROM invoices WHERE pay_token = ? AND agency_id = ?",
                               (meta["invoice"], agency_id)).fetchone()
            # 2026-12-08 (security M3): any checkout Solwise started for this invoice counts, not only the latest one
            # (a bank payment from an earlier session completes days later). Only an open invoice is paid; a payment for
            # one already paid or voided is logged for a refund, never counted twice.
            ours = set(str(row["stripe_session_id"] or "").split(",")) - {""} if row is not None else set()
            if row is None or obj.get("payment_status") != "paid" or str(obj.get("id")) not in ours \
                    or int(obj.get("amount_total") or 0) < row["total_cents"]:
                return "ignored"   # only a checkout Solwise started for this invoice, for the full amount
            if row["status"] != "sent":
                crm._log(conn, agency_id=agency_id, client_id=row["client_id"], batch_id=uuid.uuid4().hex,
                         actor="system:stripe", action="billing.manage", target_type="invoice", target_id=row["id"],
                         summary=f"Invoice {row['number']} was already {row['status']} when a card payment "
                                 f"({obj.get('id')}) arrived: check it and refund if needed")
                return "review"
            if _record_payment(conn, crm, agency_id=agency_id, client_id=row["client_id"],
                               amount=int(obj.get("amount_total") or row["total_cents"]), reference=str(obj.get("id")),
                               how="card", invoice_id=row["id"]):
                conn.execute("UPDATE invoices SET status = 'paid', paid_at = ?, paid_how = 'card', updated_at = ? WHERE id = ?",
                             (_now(crm), _now(crm), row["id"]))
                crm._log(conn, agency_id=agency_id, client_id=row["client_id"], batch_id=uuid.uuid4().hex,
                         actor="system:stripe", action="billing.manage", target_type="invoice", target_id=row["id"],
                         summary=f"Invoice {row['number']} paid by card")
            return "paid"
        if kind == "checkout.session.completed" and obj.get("mode") == "subscription" and meta.get("retainer"):
            row = conn.execute("SELECT * FROM retainers WHERE pay_token = ? AND agency_id = ?",
                               (meta["retainer"], agency_id)).fetchone()
            if row is None:
                return "ignored"
            sub = _id(obj.get("subscription"))
            if row["status"] == "active" and sub and sub != row["stripe_subscription_id"]:
                note = f"A second subscription ({sub}) was started and cancelled at Stripe"
                if conn.execute("SELECT 1 FROM activity WHERE target_type = 'retainer' AND target_id = ? AND summary = ?",
                                (row["id"], note)).fetchone():
                    return "ignored"   # Stripe sent this event again: already cancelled and refunded
                crm._log(conn, agency_id=agency_id, client_id=row["client_id"], batch_id=uuid.uuid4().hex,
                         actor="system:stripe", action="billing.manage", target_type="retainer", target_id=row["id"],
                         summary=note)
                return "duplicate:" + json.dumps({"sub": sub, "invoice": _id(obj.get("invoice")),
                                                  "retainer_id": row["id"], "client_id": row["client_id"]})
            conn.execute("UPDATE retainers SET status = 'active', stripe_subscription_id = ?, started_at = ? WHERE id = ? AND "
                         "status = 'pending'", (sub, _now(crm), row["id"]))   # the id, even if sent as an object
            return "started"
        if kind == "invoice.paid" and invoice_subscription(obj):
            sub = invoice_subscription(obj)
            row = conn.execute("SELECT * FROM retainers WHERE stripe_subscription_id = ? AND agency_id = ?",
                               (sub, agency_id)).fetchone()
            if row is None:   # Stripe may send the first invoice.paid before checkout.session.completed
                token = str(invoice_metadata(obj).get("retainer") or "")
                started = conn.execute("UPDATE retainers SET status = 'active', stripe_subscription_id = ?, started_at = ? "
                                       "WHERE pay_token = ? AND agency_id = ? AND status = 'pending'",
                                       (sub, _now(crm), token, agency_id)).rowcount if token else 0
                if not started:   # unknown, or a second subscription (cancelled and refunded on its checkout event)
                    return "ignored"
                row = conn.execute("SELECT * FROM retainers WHERE pay_token = ? AND agency_id = ?",
                                   (token, agency_id)).fetchone()
            _record_payment(conn, crm, agency_id=agency_id, client_id=row["client_id"], amount=int(obj.get("amount_paid") or 0),
                            reference=str(obj.get("id")), how="card", retainer_id=row["id"])
            return "recorded"
        if kind == "customer.subscription.deleted":
            changed = conn.execute("UPDATE retainers SET status = 'cancelled', cancelled_at = ? WHERE stripe_subscription_id = ? "
                                   "AND agency_id = ?", (_now(crm), str(obj.get("id") or ""), agency_id)).rowcount
            return "cancelled" if changed else "ignored"
    return "ignored"


# ------------------------------------------------------------------ overviews
def client_billing(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> dict[str, Any]:
    def fn(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        return {"invoices": [dict(r) for r in conn.execute("SELECT * FROM invoices WHERE client_id = ? ORDER BY id DESC",
                                                           (client_id,))],
                "retainers": [dict(r) for r in conn.execute("SELECT * FROM retainers WHERE client_id = ? ORDER BY id DESC",
                                                            (client_id,))],
                "payments": [dict(r) for r in conn.execute("SELECT * FROM payments WHERE client_id = ? ORDER BY id DESC "
                                                           "LIMIT 50", (client_id,))]}
    return _read(crm, actor, agency_id, client_id, fn)


def overview(crm: CrmService, actor: Actor, agency_id: int) -> dict[str, Any]:
    def fn(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        month = _now(crm)[:7]
        clients = []
        for c in conn.execute("SELECT id, name FROM client_accounts WHERE agency_id = ? ORDER BY lower(name)", (agency_id,)):
            if p.clients is not None and c["id"] not in p.clients:
                continue
            owed = _count(conn, "SELECT COALESCE(SUM(total_cents), 0) FROM invoices WHERE client_id = ? AND status = 'sent'",
                          c["id"])
            mrr = _count(conn, "SELECT COALESCE(SUM(monthly_cents), 0) FROM retainers WHERE client_id = ? AND status = "
                               "'active'", c["id"])
            if owed or mrr:
                clients.append({"id": c["id"], "name": c["name"], "owed_cents": owed, "mrr_cents": mrr})
        return {"owed_cents": sum(c["owed_cents"] for c in clients), "mrr_cents": sum(c["mrr_cents"] for c in clients),
                "paid_month_cents": _count(conn, "SELECT COALESCE(SUM(amount_cents), 0) FROM payments WHERE agency_id = ? AND "
                                                 "substr(at, 1, 7) = ? AND client_id NOT IN (SELECT sample_client_id FROM "
                                                 "agency_onboarding WHERE sample_client_id IS NOT NULL)", agency_id, month),
                "clients": clients}
    return _read(crm, actor, agency_id, None, fn)

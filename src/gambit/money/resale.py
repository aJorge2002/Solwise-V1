"""White label part 2, earn on it (2026-11-24, spec docs/superpowers/specs/2026-11-24-white-label-design.md; rulings in
.superpowers/sdd/2026-11-24-white-label/progress.md).

Rebilling: each agency sets a markup per usage kind (texts, calls, AI, email; 0 to 300 percent, whole numbers) and may
set its own for one client. "Draft usage invoices for last month" makes one draft per client with usage, at cost plus
markup, one line per kind, rounded half up to cents; never twice for the same client and month (``usage_invoices``).
Drafts go out only when a member presses Send, or on the 2nd of the month when the agency switched that on (the worker,
once a month, with the store's clock).

Plans: the agency's monthly plans, each with a public sign up page /join/<agency slug>/<plan slug>. Submitting keeps a
pending sign up and sends the person to the agency's own Stripe checkout. Only the agency's signed webhook saying paid
(checkout completed and paid, or the first invoice paid, in either order) makes the client, applies the plan's account
template (automations off), records the retainer as active, adds the owner's "client" login and emails them a sign in
link. A repeated webhook never makes a second client. Pending sign ups expire after 48 hours and lose their details; a
payment that arrives for an expired sign up, or past the agency's client limit, is cancelled and refunded at Stripe.

Owners and admins only (``billing.manage``); staff, client logins and agents never. Network calls (Stripe) happen
outside database transactions."""

from __future__ import annotations

import json
import logging
import re
import secrets
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

from gambit.crm import brand, normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import CrmService, Principal
from gambit.crm.store import add_agency_slug, slugify, unique_agency_slug, unique_slug
from gambit.messaging import notify
from gambit.messaging.reports import KIND_LABELS as REPORT_LABELS
from gambit.money import billing

log = logging.getLogger(__name__)
GROUPS = (("texts", "Texts"), ("calls", "Calls"), ("ai", "AI"), ("email", "Email"))
GROUP_KEYS = tuple(key for key, _label in GROUPS)
MAX_MARKUP = 300
SIGNUP_HOURS = 48
SIGNUP_EVENTS = ("checkout.session.completed", "checkout.session.async_payment_succeeded", "invoice.paid")
STRIPE_ACTOR = "system:stripe"
REBILL_ACTOR = "system:rebilling"
LABELS = {**REPORT_LABELS, **billing.KIND_LABELS}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")
_NAME_BAD = re.compile(r"[<>\x00-\x1f\x7f]")


class Closed(Exception):
    """The sign up page is not open: no Stripe set up, the agency is paused, the plan is off or the agency is full."""

    def __init__(self, message: str = "Sign up is not open right now. Please contact the business.") -> None:
        super().__init__(message)


# ------------------------------------------------------------------ small helpers
def _when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None, microsecond=0)


def last_month(now_text: str) -> str:
    year, month = int(now_text[:4]), int(now_text[5:7])
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def month_label(month: str) -> str:
    return f"{MONTHS[int(month[5:7]) - 1]} {month[:4]}" if re.fullmatch(r"\d{4}-\d{2}", month or "") else month


def group_of(kind: str) -> str:
    """Which markup a usage kind takes: email, calls, AI, else texts (texts, numbers and texting registration)."""
    if kind.startswith("email"):
        return "email"
    if kind.startswith("call"):
        return "calls"
    if kind.startswith("ai"):
        return "ai"
    return "texts"


def marked_up_cents(cost_micro: int, percent: int) -> int:
    """Cost (millionths of a dollar) plus ``percent``, in whole cents, half up."""
    return int((Decimal(int(cost_micro)) * (100 + int(percent)) / Decimal(1_000_000)).quantize(Decimal("1"),
                                                                                                 ROUND_HALF_UP))


def _percent(value: Any, *, blank_ok: bool = False) -> int | None:
    text = str(value if value is not None else "").strip().removesuffix("%").strip()
    if not text and blank_ok:
        return None
    if not re.fullmatch(r"\d{1,3}", text) or int(text) > MAX_MARKUP:
        raise Invalid(f"A markup is a whole number from 0 to {MAX_MARKUP}.")
    return int(text)


def _agency_markups(conn: sqlite3.Connection, agency_id: int) -> dict[str, int]:
    row = conn.execute("SELECT * FROM rebill_settings WHERE agency_id = ?", (agency_id,)).fetchone()
    if row is not None:
        return {key: int(row[key]) for key in GROUP_KEYS}
    old = conn.execute("SELECT markup_percent FROM agency_payments WHERE agency_id = ?", (agency_id,)).fetchone()
    start = min(int(old[0]) if old else 0, MAX_MARKUP)   # until saved: the single markup set with set-stripe
    return {key: start for key in GROUP_KEYS}


def markups_for(conn: sqlite3.Connection, agency_id: int, client_id: int) -> dict[str, int]:
    found = _agency_markups(conn, agency_id)
    row = conn.execute("SELECT * FROM rebill_client_markups WHERE client_id = ? AND agency_id = ?",
                       (client_id, agency_id)).fetchone()
    if row is not None:
        found.update({key: int(row[key]) for key in GROUP_KEYS if row[key] is not None})
    return found


def usage_lines(conn: sqlite3.Connection, agency_id: int, client_id: int, month: str) -> list[tuple[str, int, int]]:
    """One invoice line per usage kind with a cost that month: (description, 1, cents). Lines worth 0 cents are left out."""
    markups = markups_for(conn, agency_id, client_id)
    rows = conn.execute("SELECT kind, cost_micro FROM usage WHERE client_id = ? AND agency_id = ? AND month = ? AND "
                        "cost_micro > 0", (client_id, agency_id, month)).fetchall()
    out = []
    for row in sorted(rows, key=lambda r: LABELS.get(r["kind"], r["kind"])):
        amount = marked_up_cents(row["cost_micro"], markups[group_of(row["kind"])])
        if amount > 0:
            out.append((f"{LABELS.get(row['kind'], row['kind'].replace('_', ' ').capitalize())} ({month})", 1, amount))
    return out


def _billing_email(conn: sqlite3.Connection, agency_id: int, client_id: int) -> str:
    """Where a usage invoice goes: the client's own login, else its reporting email, else empty (filled in by hand)."""
    row = conn.execute("SELECT m.email FROM members m JOIN member_clients mc ON mc.member_id = m.id WHERE mc.client_id = ? "
                       "AND m.agency_id = ? AND m.role = 'client' ORDER BY m.id LIMIT 1", (client_id, agency_id)).fetchone()
    if row is not None:
        return str(row[0])
    row = conn.execute("SELECT report_email, summary_email FROM client_reporting WHERE client_id = ?", (client_id,)).fetchone()
    return str((row["report_email"] or row["summary_email"]) if row else "")


# ------------------------------------------------------------------ rebilling (owners and admins)
def rebilling(crm: CrmService, actor: Actor, agency_id: int) -> dict[str, Any]:
    def fn(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        month = last_month(crm._now())
        settings = conn.execute("SELECT auto_send FROM rebill_settings WHERE agency_id = ?", (agency_id,)).fetchone()
        clients = [dict(r) for r in conn.execute("SELECT id, name FROM client_accounts WHERE agency_id = ? AND archived_at = '' "
                                                 "ORDER BY lower(name), id", (agency_id,))]
        overrides = [dict(r) for r in conn.execute(
            "SELECT o.*, c.name FROM rebill_client_markups o JOIN client_accounts c ON c.id = o.client_id WHERE o.agency_id = ? "
            "ORDER BY lower(c.name), c.id", (agency_id,))]
        drafts = [dict(r) for r in conn.execute(
            "SELECT u.client_id, c.name, u.invoice_id, i.number, i.status, i.total_cents FROM usage_invoices u JOIN "
            "client_accounts c ON c.id = u.client_id LEFT JOIN invoices i ON i.id = u.invoice_id WHERE u.agency_id = ? AND "
            "u.month = ? ORDER BY lower(c.name), c.id", (agency_id, month))]
        return {"month": month, "month_label": month_label(month), "markups": _agency_markups(conn, agency_id),
                "auto_send": bool(settings and settings["auto_send"]), "clients": clients, "overrides": overrides,
                "drafts": drafts}
    return billing._read(crm, actor, agency_id, None, fn)


def save_markups(crm: CrmService, actor: Actor, agency_id: int, *, texts: Any, calls: Any, ai: Any, email: Any,
                 auto_send: bool) -> None:
    values = {"texts": _percent(texts), "calls": _percent(calls), "ai": _percent(ai), "email": _percent(email)}

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        conn.execute("INSERT INTO rebill_settings (agency_id, updated_at) VALUES (?, ?) ON CONFLICT(agency_id) DO NOTHING",
                     (agency_id, crm._now()))
        conn.execute("UPDATE rebill_settings SET texts = ?, calls = ?, ai = ?, email = ?, auto_send = ?, updated_at = ? "
                     "WHERE agency_id = ?", (*values.values(), int(bool(auto_send)), crm._now(), agency_id))
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="billing.manage",
                 target_type="rebilling", target_id=agency_id, summary="Markups saved",
                 changes=values | {"auto_send": bool(auto_send)})
    billing._run(crm, actor, agency_id, None, fn)


def save_client_markups(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, texts: Any, calls: Any, ai: Any,
                        email: Any) -> None:
    """A client's own markups; an empty box uses the agency's. All empty removes the client's own."""
    values = {"texts": _percent(texts, blank_ok=True), "calls": _percent(calls, blank_ok=True),
              "ai": _percent(ai, blank_ok=True), "email": _percent(email, blank_ok=True)}

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        if all(v is None for v in values.values()):
            conn.execute("DELETE FROM rebill_client_markups WHERE client_id = ?", (client_id,))
        else:
            conn.execute("INSERT INTO rebill_client_markups (client_id, agency_id, texts, calls, ai, email, updated_at) VALUES "
                         "(?, ?, ?, ?, ?, ?, ?) ON CONFLICT(client_id) DO UPDATE SET texts = excluded.texts, calls = "
                         "excluded.calls, ai = excluded.ai, email = excluded.email, updated_at = excluded.updated_at",
                         (client_id, agency_id, *values.values(), crm._now()))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="billing.manage",
                 target_type="rebilling", target_id=client_id, summary="Client markups saved", changes=values)
    billing._run(crm, actor, agency_id, client_id, fn)


def _draft_all(conn: sqlite3.Connection, crm: CrmService, agency_id: int, month: str, *, actor: str, batch: str,
               clients: frozenset[int] | None = None) -> list[int]:
    made = []
    for c in conn.execute("SELECT id, name FROM client_accounts WHERE agency_id = ? AND archived_at = '' ORDER BY lower(name), "
                          "id", (agency_id,)).fetchall():
        if clients is not None and c["id"] not in clients:
            continue
        if conn.execute("SELECT 1 FROM usage_invoices WHERE client_id = ? AND month = ?", (c["id"], month)).fetchone():
            continue   # never twice for the same client and month, even after a void
        lines = usage_lines(conn, agency_id, c["id"], month)
        if not lines:
            continue
        inv, number = billing.insert_invoice(conn, crm, agency_id, c["id"], title=f"Usage for {month_label(month)}",
                                             email=_billing_email(conn, agency_id, c["id"]), due_date="", lines=lines)
        conn.execute("INSERT INTO usage_invoices (client_id, month, agency_id, invoice_id, created_at) VALUES (?, ?, ?, ?, ?)",
                     (c["id"], month, agency_id, inv, crm._now()))
        crm._log(conn, agency_id=agency_id, client_id=c["id"], batch_id=batch, actor=actor, action="billing.manage",
                 target_type="invoice", target_id=inv, summary=f"Usage invoice {number} for {month_label(month)} (draft)")
        made.append(inv)
    return made


def draft_usage_invoices(crm: CrmService, actor: Actor, agency_id: int, *, month: str | None = None) -> list[int]:
    """One draft per client with usage last month (or ``month``); returns the new invoices' ids."""
    chosen = month or last_month(crm._now())
    if not re.fullmatch(r"\d{4}-\d{2}", chosen):
        raise Invalid("Pick a month.")

    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> list[int]:
        return _draft_all(conn, crm, agency_id, chosen, actor=str(actor), batch=batch, clients=p.clients)
    return billing._run(crm, actor, agency_id, None, fn)


def auto_send(crm: CrmService, *, link: Callable[[int], str]) -> int:
    """The worker's monthly step: on the 2nd (UTC), for each active agency that switched it on and has not run this month,
    draft last month's usage invoices and send every usage draft of that month that has an address. Returns how many
    were sent. The month is claimed in the same transaction, so it runs once a month however often it is called."""
    now = _when(crm._now())
    if now.day != 2:
        return 0
    this, month = now.strftime("%Y-%m"), last_month(now.isoformat())
    with crm._reading() as conn:
        due = [int(r[0]) for r in conn.execute("SELECT agency_id FROM rebill_settings WHERE auto_send = 1 AND "
                                               "last_auto_month <> ? ORDER BY agency_id", (this,))]
    sent = 0
    for agency_id in due:
        if not crm.agency_active(agency_id):
            continue
        base = link(agency_id)
        with crm.transaction() as conn:
            if not conn.execute("UPDATE rebill_settings SET last_auto_month = ? WHERE agency_id = ? AND auto_send = 1 AND "
                                "last_auto_month <> ?", (this, agency_id, this)).rowcount:
                continue
            batch = uuid.uuid4().hex
            _draft_all(conn, crm, agency_id, month, actor=REBILL_ACTOR, batch=batch)
            for row in conn.execute("SELECT u.client_id, u.invoice_id FROM usage_invoices u JOIN invoices i ON i.id = u.invoice_id "
                                    "JOIN client_accounts c ON c.id = u.client_id WHERE u.agency_id = ? AND u.month = ? AND "
                                    "i.status = 'draft' AND i.to_email <> '' AND i.total_cents > 0 AND c.archived_at = '' "
                                    "ORDER BY u.client_id", (agency_id, month)).fetchall():
                billing.send_in(conn, crm, agency_id, row["client_id"], row["invoice_id"], url=lambda path: base + path,
                                actor=REBILL_ACTOR, batch=batch)
                sent += 1
    return sent


# ------------------------------------------------------------------ the agency's public link name
def agency_slug(crm: CrmService, agency_id: int) -> str:
    with crm._reading() as conn:
        row = conn.execute("SELECT slug FROM agency_slugs WHERE agency_id = ?", (agency_id,)).fetchone()
    if row is not None:
        return str(row[0])
    with crm.transaction() as conn:   # an agency made before version 11 that the migration did not see
        name = conn.execute("SELECT name FROM agencies WHERE id = ?", (agency_id,)).fetchone()
        if name is None:
            raise NotFound()
        return add_agency_slug(conn, agency_id, name[0], crm._now())


def set_agency_slug(crm: CrmService, actor: Actor, agency_id: int, value: str) -> str:
    raw = (value or "").strip()
    slug = slugify(raw)
    if len(raw) > 40 or len(slug) < 3:
        raise Invalid("A link name is 3 to 40 letters, numbers and dashes.")

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> str:
        brand._require(p)
        if unique_agency_slug(conn, slug, agency_id) != slug:
            raise Invalid("That link name is taken. Try another.")
        conn.execute("INSERT INTO agency_slugs (agency_id, slug, updated_at) VALUES (?, ?, ?) ON CONFLICT(agency_id) DO UPDATE "
                     "SET slug = excluded.slug, updated_at = excluded.updated_at", (agency_id, slug, crm._now()))
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="brand.manage",
                 target_type="agency_slug", target_id=agency_id, summary=f"Sign up link name set to {slug}")
        return slug
    return crm._run(actor, agency_id, "brand.manage", apply=go)


# ------------------------------------------------------------------ plans (owners and admins)
def _template_name(conn: sqlite3.Connection, agency_id: int, ref: str) -> str | None:
    """The name of a plan's template; None when the ref names nothing this agency can use."""
    from gambit.automations import account_templates
    kind, _, key = (ref or "").partition(":")
    if kind == "pack" and key in account_templates.PACKS:
        return str(account_templates.PACKS[key]["name"])
    if kind == "saved" and key.isascii() and key.isdigit() and len(key) < 19:
        row = conn.execute("SELECT name FROM account_templates WHERE id = ? AND agency_id = ?", (int(key), agency_id)).fetchone()
        return str(row[0]) if row else None
    return None


def _plan_values(conn: sqlite3.Connection, agency_id: int, name: str, monthly: Any, description: str,
                 template_ref: str) -> tuple[str, int, str, str]:
    clean = (name or "").strip()
    if not clean or len(clean) > 80 or _NAME_BAD.search(clean):
        raise Invalid("A plan needs a name of 1 to 80 characters.")
    amount = billing.cents(monthly)
    if amount <= 0 or amount > 10_000_000:
        raise Invalid("Give a monthly price from $0.01 to $100,000.")
    text = (description or "").strip()
    if len(text) > 300 or "<" in text or ">" in text:
        raise Invalid("Keep the description to 300 characters, without < or >.")
    ref = (template_ref or "").strip()
    if ref and _template_name(conn, agency_id, ref) is None:
        raise Invalid("Pick a template from the list.")
    return clean, amount, text, ref


def list_plans(crm: CrmService, actor: Actor, agency_id: int) -> list[dict[str, Any]]:
    def fn(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        out = []
        for row in conn.execute("SELECT * FROM agency_plans WHERE agency_id = ? ORDER BY id", (agency_id,)):
            plan = dict(row)
            plan["template_name"] = _template_name(conn, agency_id, row["template_ref"]) if row["template_ref"] else ""
            plan["paid_signups"] = conn.execute("SELECT COUNT(*) FROM plan_signups WHERE plan_id = ? AND status = 'done'",
                                                (row["id"],)).fetchone()[0]
            out.append(plan)
        return out
    return billing._read(crm, actor, agency_id, None, fn)


def create_plan(crm: CrmService, actor: Actor, agency_id: int, *, name: str, monthly: Any, description: str = "",
                template_ref: str = "", active: bool = True) -> int:
    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        clean, amount, text, ref = _plan_values(conn, agency_id, name, monthly, description, template_ref)
        root = slugify(clean) or "plan"
        slug, n = root, 1
        while conn.execute("SELECT 1 FROM agency_plans WHERE agency_id = ? AND slug = ?", (agency_id, slug)).fetchone():
            n += 1
            slug = f"{root[:36]}-{n}"
        now = crm._now()
        plan = int(conn.execute("INSERT INTO agency_plans (agency_id, name, slug, monthly_cents, description, template_ref, "
                                "active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (agency_id, clean, slug, amount, text, ref, int(bool(active)), now, now)).lastrowid)
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="billing.manage",
                 target_type="plan", target_id=plan, summary=f"Plan {clean} made (${amount / 100:,.2f} a month)")
        return plan
    return billing._run(crm, actor, agency_id, None, fn)


def update_plan(crm: CrmService, actor: Actor, agency_id: int, plan_id: int, *, name: str, monthly: Any,
                description: str, template_ref: str, active: bool) -> None:
    """The link name stays, so shared links keep working. A new price applies to new sign ups only."""
    def fn(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        if conn.execute("SELECT 1 FROM agency_plans WHERE id = ? AND agency_id = ?", (plan_id, agency_id)).fetchone() is None:
            raise NotFound()
        clean, amount, text, ref = _plan_values(conn, agency_id, name, monthly, description, template_ref)
        conn.execute("UPDATE agency_plans SET name = ?, monthly_cents = ?, description = ?, template_ref = ?, active = ?, "
                     "updated_at = ? WHERE id = ?", (clean, amount, text, ref, int(bool(active)), crm._now(), plan_id))
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="billing.manage",
                 target_type="plan", target_id=plan_id,
                 summary=f"Plan {clean} saved (${amount / 100:,.2f} a month, {'on' if active else 'off'})")
    billing._run(crm, actor, agency_id, None, fn)


def stripe_ready(crm: CrmService, agency_id: int) -> bool:
    """Both the agency's Stripe key and its webhook signing secret are stored (without the secret no payment is seen)."""
    with crm._reading() as conn:
        row = conn.execute("SELECT stripe_key, webhook_secret FROM agency_payments WHERE agency_id = ?", (agency_id,)).fetchone()
    return bool(row and row["stripe_key"] and row["webhook_secret"])


# ------------------------------------------------------------------ the public sign up page
def consent_text(name: str) -> str:
    return (f"I agree that {name} may text and email me about my account. Message and data rates may apply. "
            "Reply STOP to stop texts.")


def join_view(crm: CrmService, agency_slug_text: str, plan_slug: str) -> dict[str, Any]:
    """What the sign up page shows. NotFound for an unknown agency or plan; Closed when sign up cannot happen now."""
    with crm._reading() as conn:
        agency = conn.execute("SELECT s.agency_id, a.name FROM agency_slugs s JOIN agencies a ON a.id = s.agency_id WHERE "
                              "s.slug = ?", ((agency_slug_text or "")[:60],)).fetchone()
        if agency is None:
            raise NotFound()
        plan = conn.execute("SELECT * FROM agency_plans WHERE agency_id = ? AND slug = ?",
                            (agency["agency_id"], (plan_slug or "")[:60])).fetchone()
        if plan is None:
            raise NotFound()
        name = brand.sender_name(conn, agency["agency_id"]) or str(agency["name"])
        suspended = crm._suspended(conn, agency["agency_id"])
        full = not _has_room(conn, crm, agency["agency_id"])   # 2026-11-24 review: refused before the form, not after
    if suspended or full or not plan["active"] or not stripe_ready(crm, agency["agency_id"]):
        raise Closed()
    return {"agency_id": int(agency["agency_id"]), "agency_name": name, "plan": dict(plan), "consent": consent_text(name)}


def check_form(form: Any) -> dict[str, str]:
    """The sign up form, checked; Invalid names the first problem."""
    def text(key: str, what: str) -> str:
        value = str(form.get(key) or "").strip()
        if not value or len(value) > 120 or _NAME_BAD.search(value):
            raise Invalid(f"Type {what} (up to 120 characters).")
        return value
    business, owner = text("business_name", "your business name"), text("owner_name", "your name")
    try:
        email = normalize.email(str(form.get("email") or "")[:254])
    except Invalid:
        email = ""
    if not email:
        raise Invalid("Type an email address we can send your sign in link to.")
    phone, ok = normalize.phone(str(form.get("phone") or "")[:40])
    if not phone or not ok:
        raise Invalid("Type a US or Canada phone number with its area code.")
    if str(form.get("consent") or "") not in ("1", "on", "yes"):
        raise Invalid("Tick the box to agree before you continue.")
    return {"business_name": business, "owner_name": owner, "email": email, "phone": phone}


def _has_room(conn: sqlite3.Connection, crm: CrmService, agency_id: int) -> bool:
    try:
        crm._check_room(conn, agency_id, "client")
    except Invalid:
        return False
    return True


def start_signup(crm: CrmService, sealer: Any, stripe: Any, agency_slug_text: str, plan_slug: str, *, form: Any,
                 base: str) -> str:
    """Keep a pending sign up (nothing else) and return the agency's Stripe checkout address for the monthly plan."""
    view = join_view(crm, agency_slug_text, plan_slug)
    clean = check_form(form)
    agency_id, plan = view["agency_id"], view["plan"]
    with crm._reading() as conn:
        if not _has_room(conn, crm, agency_id):
            raise Closed("This plan is full right now. Please contact the business.")
    key, secret = billing._keys(crm, sealer, agency_id)
    if not key or not secret:
        raise Closed()
    token, now = secrets.token_urlsafe(24), billing._now(crm)
    expires = (datetime.fromisoformat(now) + timedelta(hours=SIGNUP_HOURS)).isoformat()
    with crm.transaction() as conn:
        # 2026-11-24 review: one sign up per person and plan, so two tabs or a second try cannot make two clients
        if conn.execute("SELECT 1 FROM plan_signups WHERE agency_id = ? AND plan_id = ? AND email = ? AND status = 'done'",
                        (agency_id, plan["id"], clean["email"])).fetchone():
            raise Invalid("You already joined this plan. Sign in with this email address instead.")
        same = conn.execute("SELECT id, token FROM plan_signups WHERE agency_id = ? AND plan_id = ? AND email = ? AND "
                            "status = 'pending' AND expires_at > ? ORDER BY id DESC LIMIT 1",
                            (agency_id, plan["id"], clean["email"], now)).fetchone()
    if same is not None:
        signup, token = int(same["id"]), str(same["token"])
        with crm.transaction() as conn:
            conn.execute("UPDATE plan_signups SET business_name = ?, owner_name = ?, phone = ?, consent = ? WHERE id = ? AND "
                         "status = 'pending'", (clean["business_name"], clean["owner_name"], clean["phone"],
                                                view["consent"], signup))
    else:
        with crm.transaction() as conn:
            signup = int(conn.execute(
                "INSERT INTO plan_signups (agency_id, plan_id, token, business_name, owner_name, email, phone, consent, "
                "created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (agency_id, plan["id"], token, clean["business_name"], clean["owner_name"], clean["email"], clean["phone"],
                 view["consent"], now, expires)).lastrowid)
    page = f"{base}/join/{agency_slug_text}/{plan['slug']}"
    session = stripe.create_checkout(key, mode="subscription", amount_cents=plan["monthly_cents"],
                                     name=f"{plan['name']} ({view['agency_name']})", success_url=f"{page}?paid=1",
                                     cancel_url=page, metadata={"signup": token, "agency": str(agency_id)},
                                     idempotency_key=billing._checkout_key("signup", signup, plan["monthly_cents"], base,
                                                                           token))
    with crm.transaction() as conn:
        conn.execute("UPDATE plan_signups SET stripe_session_id = ? WHERE id = ?", (session["id"], signup))
    return session["url"]


def _blank(conn: sqlite3.Connection, signup_id: int, status: str) -> None:
    conn.execute("UPDATE plan_signups SET status = ?, business_name = '', owner_name = '', email = '', phone = '' "
                 "WHERE id = ?", (status, signup_id))


def expire_signups(crm: CrmService) -> int:
    """Pending sign ups older than 48 hours are abandoned: marked expired and their details removed."""
    now = billing._now(crm)
    with crm.transaction() as conn:
        rows = conn.execute("SELECT id, agency_id FROM plan_signups WHERE status = 'pending' AND expires_at <= ?",
                            (now,)).fetchall()
        for row in rows:
            _blank(conn, row["id"], "expired")
            crm._log(conn, agency_id=row["agency_id"], client_id=None, batch_id=uuid.uuid4().hex, actor=STRIPE_ACTOR,
                     action="billing.manage", target_type="signup", target_id=row["id"],
                     summary="A sign up was not paid within 48 hours and expired")
    return len(rows)


# ------------------------------------------------------------------ the agency's Stripe says paid
def signup_event(conn: sqlite3.Connection, crm: CrmService, agency_id: int, kind: str, obj: dict[str, Any], token: str,
                 link: Callable[[int], str]) -> str:
    """Inside the webhook's transaction. 'joined', 'recorded', 'waiting', 'ignored', 'duplicate:<json>' (a second
    subscription to undo) or 'refund:<json>' (a payment that must not become a client)."""
    row = conn.execute("SELECT s.*, p.name AS plan_name, p.monthly_cents, p.template_ref FROM plan_signups s JOIN agency_plans "
                       "p ON p.id = s.plan_id WHERE s.token = ? AND s.agency_id = ?", (token, agency_id)).fetchone()
    if row is None:
        return "ignored"   # another agency's sign up, or none at all
    if kind == "invoice.paid":
        sub, invoice, paid = billing.invoice_subscription(obj), billing._id(obj.get("id")), True
    else:
        if obj.get("mode") != "subscription":
            return "ignored"
        sub, invoice = billing._id(obj.get("subscription")), billing._id(obj.get("invoice"))
        paid = kind == "checkout.session.async_payment_succeeded" or obj.get("payment_status") == "paid"
    if not sub:
        return "ignored"
    if row["status"] == "done":
        if sub == row["stripe_subscription_id"]:
            if kind != "invoice.paid":
                return "ignored"   # Stripe sent it again, or the invoice came first
            billing._record_payment(conn, crm, agency_id=agency_id, client_id=row["client_id"],
                                    amount=int(obj.get("amount_paid") or 0), reference=invoice, how="card",
                                    retainer_id=row["retainer_id"])
            return "recorded"
        if kind == "invoice.paid" or row["retainer_id"] is None or row["client_id"] is None:
            return "ignored"   # a second subscription is undone on its checkout event
        note = f"A second subscription ({sub}) was started and cancelled at Stripe"
        if conn.execute("SELECT 1 FROM activity WHERE target_type = 'retainer' AND target_id = ? AND summary = ?",
                        (row["retainer_id"], note)).fetchone():
            return "ignored"
        crm._log(conn, agency_id=agency_id, client_id=row["client_id"], batch_id=uuid.uuid4().hex, actor=STRIPE_ACTOR,
                 action="billing.manage", target_type="retainer", target_id=row["retainer_id"], summary=note)
        return "duplicate:" + json.dumps({"sub": sub, "invoice": invoice, "retainer_id": row["retainer_id"],
                                          "client_id": row["client_id"]})
    if row["status"] == "refunded":
        return "ignored"   # already undone at Stripe
    reason = ""
    if row["status"] == "expired" or billing._now(crm) >= row["expires_at"]:
        reason = "it was paid after the sign up expired"
    elif paid and not _has_room(conn, crm, agency_id):
        reason = "the agency is at its client limit"
    if reason:
        _blank(conn, row["id"], "refunded")
        conn.execute("UPDATE plan_signups SET stripe_subscription_id = ? WHERE id = ?", (sub, row["id"]))
        return "refund:" + json.dumps({"sub": sub, "invoice": invoice, "signup_id": row["id"], "plan": row["plan_name"],
                                       "reason": reason})
    if not paid:
        conn.execute("UPDATE plan_signups SET stripe_subscription_id = ? WHERE id = ?", (sub, row["id"]))
        return "waiting"   # a bank payment: the client is made when Stripe says paid
    # 2026-11-24 review: the retainer records what Stripe charges (a plan's price changed after checkout began does not)
    charged = int((obj.get("amount_paid") if kind == "invoice.paid" else obj.get("amount_total")) or 0)
    client_id, retainer_id = _complete(conn, crm, agency_id, row, sub, link, charged if charged > 0 else None)
    if kind == "invoice.paid":
        billing._record_payment(conn, crm, agency_id=agency_id, client_id=client_id, amount=int(obj.get("amount_paid") or 0),
                                reference=invoice, how="card", retainer_id=retainer_id)
    return "joined"


def _template_body(conn: sqlite3.Connection, agency_id: int, ref: str) -> tuple[str, dict[str, Any]] | None:
    from gambit.automations import account_templates
    kind, _, key = (ref or "").partition(":")
    if kind == "pack" and key in account_templates.PACKS:
        return str(account_templates.PACKS[key]["name"]), account_templates.PACKS[key]["body"]
    name = _template_name(conn, agency_id, ref) if kind == "saved" else None
    if name is None:
        return None
    body = conn.execute("SELECT body FROM account_templates WHERE id = ? AND agency_id = ?", (int(key), agency_id)).fetchone()
    try:
        return name, account_templates.validate(json.loads(body[0]))
    except (Invalid, ValueError):
        return None


def _complete(conn: sqlite3.Connection, crm: CrmService, agency_id: int, row: sqlite3.Row, sub: str,
              link: Callable[[int], str], charged: int | None = None) -> tuple[int, int]:
    """Make the client, apply the plan's template (automations off), record the retainer, add the owner's client login
    and queue the welcome email. One transaction (the webhook's)."""
    from gambit.automations import account_templates
    now, stamp, batch = crm._now(), billing._now(crm), uuid.uuid4().hex
    client_id = int(conn.execute(
        "INSERT INTO client_accounts (agency_id, name, phone, phase, phase_started_at, created_at, updated_at, slug) VALUES "
        "(?, ?, ?, 'retainer', ?, ?, ?, ?)", (agency_id, row["business_name"], row["phone"], now, now, now,
                                              unique_slug(conn, row["business_name"]))).lastrowid)
    crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=STRIPE_ACTOR, action="client.create",
             target_type="client", target_id=client_id, summary=f"{row['business_name']} (paid sign up for {row['plan_name']})")
    if row["template_ref"]:
        found = _template_body(conn, agency_id, row["template_ref"])
        if found is not None:
            account_templates._apply(crm, conn, batch, STRIPE_ACTOR, agency_id, client_id, found[1], found[0])
        else:
            crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=STRIPE_ACTOR,
                     action="template.apply", target_type="account_template", target_id=None,
                     summary="The plan's template was removed, so none was applied")
    retainer_id = int(conn.execute(
        "INSERT INTO retainers (agency_id, client_id, name, monthly_cents, status, pay_token, stripe_subscription_id, "
        "started_at, created_at) VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?)",
        (agency_id, client_id, row["plan_name"], charged or row["monthly_cents"], secrets.token_urlsafe(24), sub, stamp,
         stamp)).lastrowid)
    crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=STRIPE_ACTOR, action="billing.manage",
             target_type="retainer", target_id=retainer_id, summary=f"Retainer {row['plan_name']} active (plan sign up)")
    member = conn.execute("SELECT * FROM members WHERE agency_id = ? AND email = ?", (agency_id, row["email"])).fetchone()
    if member is None:
        member_id = int(conn.execute("INSERT INTO members (agency_id, email, role, all_clients, created_at) VALUES "
                                     "(?, ?, 'client', 0, ?)", (agency_id, row["email"], now)).lastrowid)
    else:
        member_id = int(member["id"])
    if member is None or member["role"] == "client":   # a member of the agency itself already sees every client it may
        conn.execute("INSERT OR IGNORE INTO member_clients (member_id, client_id) VALUES (?, ?)", (member_id, client_id))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=STRIPE_ACTOR, action="member.manage",
                 target_type="member", target_id=member_id, summary="Phone app access given (plan sign up)")
    agency = brand.sender_name(conn, agency_id) or str(conn.execute("SELECT name FROM agencies WHERE id = ?",
                                                                    (agency_id,)).fetchone()[0])
    base = link(agency_id).rstrip("/")
    notify.queue_notice(conn, agency_id, client_id, to=row["email"], subject=f"Welcome to {agency}",
                        body=f"Hi {row['owner_name']},\n\nThank you for joining {row['plan_name']}. Your account for "
                             f"{row['business_name']} is ready.\n\nSign in with this email address: {base}/login\n"
                             f"First time? Make your password with this same email first: {base}/signup\n\n"
                             f"Thank you,\n{agency}\n",
                        key=f"signup:{row['id']}", now=now)
    conn.execute("UPDATE plan_signups SET status = 'done', client_id = ?, retainer_id = ?, stripe_subscription_id = ?, "
                 "completed_at = ? WHERE id = ?", (client_id, retainer_id, sub, now, row["id"]))
    crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=STRIPE_ACTOR, action="billing.manage",
             target_type="signup", target_id=row["id"], summary=f"Sign up for {row['plan_name']} paid, client made")
    return client_id, retainer_id


def undo_signup(crm: CrmService, stripe: Any, agency_id: int, key: str, info: dict[str, Any]) -> None:
    """Cancel the subscription and refund its first charge at Stripe; what fails is written on the agency's activity so a
    member can finish it by hand. Never a 500 to Stripe."""
    notes = [f"A paid sign up for {info.get('plan', 'a plan')} was not added because {info.get('reason', '')}"]
    try:
        stripe.cancel_subscription(key, info["sub"])
        notes.append(f"Subscription {info['sub']} was cancelled")
    except Exception as error:   # noqa: BLE001
        log.warning("A sign up subscription of agency %s could not be cancelled (%s)", agency_id, type(error).__name__)
        notes.append(f"Cancel subscription {info['sub']} in Stripe")
    if info.get("invoice"):
        try:
            result = stripe.refund_invoice(key, info["invoice"])
            refunded, failed = int(result.get("refunded") or 0), list(result.get("failed") or [])
            if refunded:
                notes.append(f"Its first charge of ${refunded / 100:,.2f} was refunded")
            if failed:
                notes.append(f"Refund payment {', '.join(failed)} of invoice {info['invoice']} in Stripe")
            if not refunded and not failed:
                notes.append(f"Nothing was paid on it yet; if invoice {info['invoice']} is paid later, refund it in Stripe")
        except Exception as error:   # noqa: BLE001
            log.warning("A sign up charge of agency %s could not be refunded (%s)", agency_id, type(error).__name__)
            notes.append(f"Refund invoice {info['invoice']} in Stripe (the automatic refund failed)")
    else:
        notes.append(f"Check subscription {info['sub']} in Stripe for a charge to refund")
    with crm.transaction() as conn:
        crm._log(conn, agency_id=agency_id, client_id=None, batch_id=uuid.uuid4().hex, actor=STRIPE_ACTOR,
                 action="billing.manage", target_type="signup", target_id=info.get("signup_id"), summary=". ".join(notes))


# ------------------------------------------------------------------ the worker (every 15 minutes)
def rebill_and_expire(msg: Any) -> None:
    """Expire abandoned sign ups, and on the 2nd send last month's usage invoices for agencies that switched it on."""
    crm = msg.crm
    expire_signups(crm)

    def link(agency_id: int) -> str:
        host = brand.connected_host(crm, agency_id)
        if host:
            return f"https://{host}"
        url = getattr(msg, "url", None)
        return url("").rstrip("/") if callable(url) else "http://localhost"
    auto_send(crm, link=link)

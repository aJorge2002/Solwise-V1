"""Forms (project 4): built by picking fields, filled on a public page (or the same page framed in the client's site).
A submission creates or matches the contact, keeps the answers, opens the inbox conversation, records a text opt-in only
when the person ticks the box (the exact wording is the evidence), and sends an instant "we got your request" reply."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from typing import Any

from gambit.capture.booking import SYSTEM, conversation_for, match_or_create_contact, reached_out, send_confirmation
from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import Principal
from gambit.crm.store import slugify

log = logging.getLogger(__name__)

STANDARD = {"name": "Name", "phone": "Phone", "email": "Email", "message": "Message"}
MAX_FIELDS = 20
MAX_ANSWER = 2000


def _clean_fields(conn: sqlite3.Connection, client_id: int, fields: Any) -> list[dict[str, Any]]:
    if not isinstance(fields, list) or not fields or len(fields) > MAX_FIELDS:
        raise Invalid("Pick the fields the form asks for.")
    out, seen = [], set()
    for f in fields:
        key = str((f or {}).get("key", ""))
        if key in seen:
            continue
        if key.startswith("field:"):
            row = conn.execute("SELECT label FROM custom_fields WHERE id = ? AND client_id = ?",
                               (int(key[6:]) if key[6:].isdigit() else 0, client_id)).fetchone()
            if row is None:
                raise NotFound()
            default = row["label"]
        elif key in STANDARD:
            default = STANDARD[key]
        else:
            raise Invalid("That field is not one Solwise knows.")
        seen.add(key)
        out.append({"key": key, "label": (str(f.get("label") or default)).strip()[:80] or default,
                    "required": bool(f.get("required"))})
    if not seen & {"email", "phone"}:
        raise Invalid("A form needs an email or a phone field, so the business can answer.")
    return out


def add_form(cap: Any, actor: Actor, agency_id: int, client_id: int, *, name: str, fields: list[dict[str, Any]],
             sms_text: str = "", thank_you: str = "") -> int:
    name = (name or "").strip()[:80]
    if not name:
        raise Invalid("Name the form, like Quote request.")

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        cap.crm._client(conn, p, client_id)
        clean = _clean_fields(conn, client_id, fields)
        root = slugify(name) or "form"
        slug, n = root, 1
        while conn.execute("SELECT 1 FROM forms WHERE client_id = ? AND slug = ?", (client_id, slug)).fetchone():
            n += 1
            slug = f"{root[:36]}-{n}"
        form = int(conn.execute("INSERT INTO forms (agency_id, client_id, slug, name, fields, sms_text, thank_you, created_at) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (agency_id, client_id, slug, name, json.dumps(clean),
                                                                    (sms_text or "").strip()[:300],
                                                                    (thank_you or "").strip()[:500], cap.crm._now())).lastrowid)
        cap.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                     action="capture.setup", target_type="form", target_id=form, summary=f"Form {name}")
        return form
    return cap.crm._run(actor, agency_id, "capture.setup", client_id=client_id, apply=go)


def update_form(cap: Any, actor: Actor, agency_id: int, client_id: int, form_id: int, **values: Any) -> None:
    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        if conn.execute("SELECT 1 FROM forms WHERE id = ? AND client_id = ?", (form_id, client_id)).fetchone() is None:
            raise NotFound()
        cols: dict[str, Any] = {}
        if "name" in values:
            if not (values["name"] or "").strip():
                raise Invalid("Name the form, like Quote request.")
            cols["name"] = values["name"].strip()[:80]
        if "fields" in values:
            cols["fields"] = json.dumps(_clean_fields(conn, client_id, values["fields"]))
        for key, limit in (("sms_text", 300), ("thank_you", 500)):
            if key in values:
                cols[key] = (values[key] or "").strip()[:limit]
        if "active" in values:
            cols["active"] = int(bool(values["active"]))
        if cols:
            conn.execute(f"UPDATE forms SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?", (*cols.values(), form_id))
        cap.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                     action="capture.setup", target_type="form", target_id=form_id, summary="Changed")
    cap.crm._run(actor, agency_id, "capture.setup", client_id=client_id, apply=go)


def list_forms(cap: Any, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        rows = conn.execute("SELECT f.*, (SELECT COUNT(*) FROM form_submissions s WHERE s.form_id = f.id) AS submissions "
                            "FROM forms f WHERE f.client_id = ? ORDER BY f.active DESC, f.id", (client_id,)).fetchall()
        return [dict(r) | {"fields": json.loads(r["fields"])} for r in rows]
    return cap.crm._read(actor, agency_id, go, client_id=client_id)


def submissions(cap: Any, actor: Actor, agency_id: int, client_id: int, form_id: int) -> list[dict[str, Any]]:
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        if conn.execute("SELECT 1 FROM forms WHERE id = ? AND client_id = ?", (form_id, client_id)).fetchone() is None:
            raise NotFound()
        rows = conn.execute("SELECT s.*, k.first_name, k.last_name, k.email, k.phone FROM form_submissions s JOIN contacts k "
                            "ON k.id = s.contact_id WHERE s.form_id = ? ORDER BY s.at DESC, s.id DESC LIMIT 200",
                            (form_id,)).fetchall()
        return [dict(r) | {"answers": json.loads(r["answers"])} for r in rows]
    return cap.crm._read(actor, agency_id, go, client_id=client_id)


def public_form(cap: Any, client_slug: str, form_slug: str) -> dict[str, Any] | None:
    with cap.crm._reading() as conn:
        client = conn.execute("SELECT id, agency_id, name, slug FROM client_accounts WHERE slug = ? AND slug <> '' AND "
                              "archived_at = ''", (client_slug or "",)).fetchone()
        form = conn.execute("SELECT * FROM forms WHERE client_id = ? AND slug = ? AND active = 1",
                            (client["id"], form_slug or "")).fetchone() if client else None
    if form is None:
        return None
    return {"client": dict(client), "form": dict(form) | {"fields": json.loads(form["fields"])}}


def submit(cap: Any, client_slug: str, form_slug: str, answers: dict[str, Any], *, sms_ok: bool) -> int:
    page = public_form(cap, client_slug, form_slug)
    if page is None:
        raise NotFound()
    client, form = page["client"], page["form"]
    kept: dict[str, str] = {}
    for f in form["fields"]:
        value = str(answers.get(f["key"], "") or "").strip()[:MAX_ANSWER]
        if f["required"] and not value:
            raise Invalid(f"Please fill in {f['label']}.")
        if value:
            kept[f["key"]] = value
    if kept.get("email") and not normalize.email(kept["email"]):
        raise Invalid("That email does not look right.")
    if not (kept.get("email") or kept.get("phone")):
        raise Invalid("Add an email or a phone number so we can answer.")
    want_texts = bool(sms_ok and form["sms_text"] and kept.get("phone"))
    with cap.crm.transaction() as conn:
        now = cap.crm._now()
        contact, textable = match_or_create_contact(cap.crm, conn, client["agency_id"], client["id"],
                                                    name=kept.get("name", ""), email=kept.get("email", ""),
                                                    phone=kept.get("phone", ""), source=f"form: {form['name']}"[:80])
        batch = uuid.uuid4().hex
        for key, value in kept.items():
            if key.startswith("field:"):
                try:
                    cap.crm._write_value(conn, batch, SYSTEM, client["agency_id"], client["id"], contact, int(key[6:]), value)
                except Invalid:
                    pass   # a value the field cannot hold stays in the submission's answers
        if want_texts and textable and not cap.crm._sms_stopped(conn, contact):
            cap.crm._write_consent(conn, batch, SYSTEM, client["agency_id"], client["id"], contact, "sms", "opted_in",
                                   "form", f"{form['name']}: ticked \"{form['sms_text']}\"")
        stamp = cap.now().isoformat()
        conv = conversation_for(conn, client["agency_id"], client["id"], contact, stamp)
        reached_out(conn, conv, stamp, email=bool(kept.get("email")), sms=bool(want_texts and textable))
        submission = int(conn.execute("INSERT INTO form_submissions (agency_id, client_id, form_id, contact_id, answers, at) "
                                      "VALUES (?, ?, ?, ?, ?, ?)", (client["agency_id"], client["id"], form["id"], contact,
                                                                    json.dumps(kept), stamp)).lastrowid)
        cap.crm._log(conn, agency_id=client["agency_id"], client_id=client["id"], batch_id=batch, actor=str(SYSTEM),
                     action="contact.update", target_type="contact", target_id=contact, summary=f"Sent the {form['name']} form")
    reply = form["thank_you"] or f"Thanks! {client['name']} got your request and will be in touch soon."
    send_confirmation(cap, client["agency_id"], client["id"], contact, reply, subject=f"{client['name']}: we got your request",
                      key=f"form:{submission}")
    for hook in SUBMIT_HOOKS:   # project 5: workflows that start on a form
        try:
            hook(cap, submission)
        except Exception as error:   # noqa: BLE001 - the form is saved; the sender still sees it went through
            log.warning("A form automation failed for submission %s (%s)", submission, type(error).__name__)
    return submission


SUBMIT_HOOKS: list[Any] = []

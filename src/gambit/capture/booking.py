"""Online booking on the one Solwise calendar (project 4). Agency members set up each client's bookable people (with
working hours, and optionally their own Google Calendar) and booking types; customers book on the client's public page;
every appointment lives in ``crm.db`` and shows on the Calendar page.

Rules kept here: a time is offered only when the person is free (Solwise appointments plus their Google busy times, with
the gap on both sides) and it is checked again inside the booking's own transaction, so a slot cannot be taken twice; a
booking matches the customer by email, then phone, before creating a contact; it counts as the customer reaching out
(so confirmations and later reminders are replies); the confirmation goes at once, never to an opted out or
undeliverable address. Network calls (Google) happen outside database transactions."""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
import uuid
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any

from gambit.capture import availability
from gambit.capture import google as google_mod
from gambit.crm import normalize
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import CONTACT_DELETE_HOOKS, CrmService, Principal
from gambit.crm.store import slugify
from gambit.integrations.http import ProviderError

log = logging.getLogger(__name__)
SYSTEM = Actor("system", "booking")   # type: ignore[arg-type]
BUSY_FRESH = timedelta(minutes=5)
OPEN = ("requested", "booked")
STATUSES = ("requested", "booked", "cancelled", "completed", "no_show")
STATUS_LABELS = {"requested": "Waiting for you to confirm", "booked": "Booked", "cancelled": "Cancelled",
                 "completed": "Done", "no_show": "No show"}


def _naive(text: str) -> datetime:
    moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if moment.tzinfo is not None:
        moment = moment.astimezone(availability.zone("UTC")).replace(tzinfo=None)
    if not 2000 <= moment.year <= 2200:   # review minors M-a: a crafted far time is refused, not an overflow (500)
        raise Invalid("Pick one of the times shown.")
    return moment.replace(microsecond=0)


def _stamp(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()


def conversation_for(conn: sqlite3.Connection, agency_id: int, client_id: int, contact_id: int, now: str) -> int:
    """The contact's one conversation with this client (same rule as the messaging inbox), made on first use."""
    row = conn.execute("SELECT id FROM conversations WHERE client_id = ? AND contact_id = ?", (client_id, contact_id)).fetchone()
    if row:
        return int(row[0])
    return int(conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, created_at) "
                            "VALUES (?, ?, ?, ?, ?)", (agency_id, client_id, contact_id, secrets.token_hex(8), now)).lastrowid)


def reached_out(conn: sqlite3.Connection, conversation_id: int, now: str, *, email: bool, sms: bool,
                unread: bool = True) -> None:
    """The customer contacted the business (a booking, a form, a chat): replies on those channels are allowed."""
    sets = ["last_message_at = ?"]
    args: list[Any] = [now]
    if email:
        sets.append("last_inbound_email = ?")
        args.append(now)
    if sms:
        sets.append("last_inbound_sms = ?")
        args.append(now)
    if unread:
        sets.append("unread = unread + 1")
    conn.execute(f"UPDATE conversations SET {', '.join(sets)} WHERE id = ?", (*args, conversation_id))


def match_or_create_contact(crm: CrmService, conn: sqlite3.Connection, agency_id: int, client_id: int, *, name: str,
                            email: str, phone: str, source: str, actor: Actor = SYSTEM) -> tuple[int, bool]:
    """(contact id, phone is textable). Matched by email, then by phone; details the contact lacks are filled in."""
    email = normalize.email(email or "")
    number, phone_ok = normalize.phone(phone or "") if phone else ("", False)
    row = None
    if email:
        row = conn.execute("SELECT * FROM contacts WHERE client_id = ? AND email = ?", (client_id, email)).fetchone()
    if row is None and number and phone_ok:
        row = conn.execute("SELECT * FROM contacts WHERE client_id = ? AND phone = ? AND phone_ok = 1",
                           (client_id, number)).fetchone()
    first, _, last = (name or "").strip().partition(" ")
    if row is not None:
        fills = {}
        if email and not row["email"]:
            fills["email"] = email
        if number and not row["phone"]:
            fills["phone"], fills["phone_ok"] = number, int(phone_ok)
        if first and not (row["first_name"] or row["last_name"] or row["company"]):
            fills["first_name"], fills["last_name"] = first[:100], last.strip()[:100]
        if fills and not (("email" in fills and conn.execute("SELECT 1 FROM contacts WHERE client_id = ? AND email = ? AND "
                                                              "id <> ?", (client_id, email, row["id"])).fetchone())):
            conn.execute(f"UPDATE contacts SET {', '.join(f'{k} = ?' for k in fills)}, updated_at = ? WHERE id = ?",
                         (*fills.values(), crm._now(), row["id"]))
        # textable only when the number they typed is the contact's own number: an opt in or a "reached out" never lands
        # on a different phone the business has on file
        stored = fills.get("phone", row["phone"])
        textable = bool(number and phone_ok and stored == number)
        return int(row["id"]), textable
    clean: dict[str, Any] = {"first_name": first[:100], "last_name": last.strip()[:100], "email": email}
    if number:
        clean["phone"], clean["phone_ok"] = number, int(phone_ok)
    contact = crm._insert_contact(conn, uuid.uuid4().hex, actor, agency_id, client_id, clean, source)
    return contact, bool(number and phone_ok)


class Capture:
    def __init__(self, crm: CrmService, *, google: Any = None, msg: Any = None, sealer: Any = None,
                 url: Any = None) -> None:
        self.crm, self.google, self.msg, self.sealer = crm, google, msg, sealer
        self.url = url or (lambda path, agency_id=None: "http://localhost" + path)   # agency_id: its own domain (white label)
        if _contact_deleted not in CONTACT_DELETE_HOOKS:
            CONTACT_DELETE_HOOKS.append(_contact_deleted)

    def now(self) -> datetime:
        return _naive(self.crm.store.clock())

    # ------------------------------------------------------------------ tokens at rest
    def _seal(self, tokens: dict[str, Any]) -> str:
        text = json.dumps(tokens)
        if self.sealer is not None:
            return self.sealer.seal(text)
        if getattr(self.google, "fake", False):
            return "plain:" + text   # demo and tests only: the fake has nothing worth sealing
        raise Invalid("Calendar connections need GAMBIT_INTEGRATIONS_KEY to be set.")

    def _open(self, sealed: str) -> dict[str, Any]:
        if sealed.startswith("plain:"):
            return json.loads(sealed[6:])
        return json.loads(self.sealer.open(sealed)) if self.sealer is not None else {}

    # ------------------------------------------------------------------ setup (owner and admin)
    def add_person(self, actor: Actor, agency_id: int, client_id: int, *, name: str, email: str = "",
                   timezone: str | None = None, hours: dict | None = None) -> int:
        name = (name or "").strip()[:100]
        if not name:
            raise Invalid("Add the person's name.")
        try:
            clean = availability.clean_hours(hours if hours is not None else availability.DEFAULT_HOURS)
        except ValueError:
            raise Invalid("Working hours need a start before the end, like 08:00 to 17:00.") from None

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            client = self.crm._client(conn, p, client_id)
            person = int(conn.execute(
                "INSERT INTO calendar_people (agency_id, client_id, name, email, timezone, hours, connect_token, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (agency_id, client_id, name, normalize.email(email or ""), timezone or client["timezone"],
                 json.dumps(clean), secrets.token_urlsafe(24), self.crm._now())).lastrowid)
            self.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                          action="capture.setup", target_type="calendar_person", target_id=person, summary=f"Added {name}")
            return person
        return self.crm._run(actor, agency_id, "capture.setup", client_id=client_id, apply=go)

    def update_person(self, actor: Actor, agency_id: int, client_id: int, person_id: int, **fields: Any) -> None:
        cols: dict[str, Any] = {}
        if "name" in fields:
            cols["name"] = (fields["name"] or "").strip()[:100] or None
            if cols["name"] is None:
                raise Invalid("Add the person's name.")
        if "email" in fields:
            cols["email"] = normalize.email(fields["email"] or "")
        if "timezone" in fields:
            cols["timezone"] = str(availability.zone(fields["timezone"]))
        if "hours" in fields:
            try:
                cols["hours"] = json.dumps(availability.clean_hours(fields["hours"]))
            except ValueError:
                raise Invalid("Working hours need a start before the end, like 08:00 to 17:00.") from None
        if "active" in fields:
            cols["active"] = int(bool(fields["active"]))

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            self._person(conn, client_id, person_id)
            if cols:
                conn.execute(f"UPDATE calendar_people SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                             (*cols.values(), person_id))
            self.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                          action="capture.setup", target_type="calendar_person", target_id=person_id, summary="Changed")
        self.crm._run(actor, agency_id, "capture.setup", client_id=client_id, apply=go)

    @staticmethod
    def _person(conn: sqlite3.Connection, client_id: int, person_id: int) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM calendar_people WHERE id = ? AND client_id = ?", (person_id, client_id)).fetchone()
        if row is None:
            raise NotFound()
        return row

    def people(self, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
        def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
            rows = conn.execute("SELECT id, name, email, timezone, hours, notify, google_email, active FROM calendar_people "
                                "WHERE client_id = ? ORDER BY active DESC, id", (client_id,)).fetchall()
            return [dict(r) | {"hours": json.loads(r["hours"])} for r in rows]
        return self.crm._read(actor, agency_id, go, client_id=client_id)

    def person_token(self, actor: Actor, agency_id: int, client_id: int, person_id: int) -> str:
        """The secret part of the link a person opens to connect their Google Calendar (owner and admin)."""
        def go(conn: sqlite3.Connection, p: Principal) -> str:
            if p.is_agent or "capture.setup" not in p.allowed:
                raise Forbidden("capture.setup")
            return str(self._person(conn, client_id, person_id)["connect_token"])
        return self.crm._read(actor, agency_id, go, client_id=client_id)

    def person_for_token(self, token: str) -> dict[str, Any] | None:
        with self.crm._reading() as conn:
            row = conn.execute("SELECT p.id, p.name, p.google_email, c.name AS client_name FROM calendar_people p JOIN "
                               "client_accounts c ON c.id = p.client_id WHERE p.connect_token = ? AND p.active = 1 AND "
                               "c.archived_at = ''", (token or "",)).fetchone()
        return dict(row) if row else None

    def connect_google_done(self, token: str, *, tokens: dict[str, Any], email: str) -> None:
        sealed = self._seal(tokens)
        with self.crm.transaction() as conn:
            row = conn.execute("SELECT id, agency_id, client_id FROM calendar_people WHERE connect_token = ?",
                               (token,)).fetchone()
            if row is None:
                raise NotFound()
            conn.execute("UPDATE calendar_people SET notify = 'google', google_tokens = ?, google_email = ?, busy = '[]', "
                         "busy_at = '' WHERE id = ?", (sealed, (email or "")[:120], row["id"]))
            self.crm._log(conn, agency_id=row["agency_id"], client_id=row["client_id"], batch_id=uuid.uuid4().hex,
                          actor="system:google", action="capture.setup", target_type="calendar_person",
                          target_id=row["id"], summary="Google Calendar connected")

    def disconnect_google(self, actor: Actor, agency_id: int, client_id: int, person_id: int) -> None:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            self._person(conn, client_id, person_id)
            conn.execute("UPDATE calendar_people SET notify = 'email', google_tokens = '', google_email = '', busy = '[]', "
                         "busy_at = '', connect_token = ? WHERE id = ?", (secrets.token_urlsafe(24), person_id))
            self.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                          action="capture.setup", target_type="calendar_person", target_id=person_id,
                          summary="Google Calendar disconnected")
        self.crm._run(actor, agency_id, "capture.setup", client_id=client_id, apply=go)

    # ------------------------------------------------------------------ booking types
    def add_type(self, actor: Actor, agency_id: int, client_id: int, *, name: str, minutes: int = 60,
                 notice_minutes: int = 120, buffer_minutes: int = 15, days_ahead: int = 30, confirm_first: bool = False,
                 people: Iterable[int] = (), description: str = "") -> int:
        name = (name or "").strip()[:80]
        if not name:
            raise Invalid("Name the booking, like Free estimate.")
        values = self._type_values(minutes=minutes, notice_minutes=notice_minutes, buffer_minutes=buffer_minutes,
                                   days_ahead=days_ahead)

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            self.crm._client(conn, p, client_id)
            chosen = self._check_people(conn, client_id, people)
            root, slug, n = slugify(name) or "booking", "", 1
            slug = root
            while conn.execute("SELECT 1 FROM booking_types WHERE client_id = ? AND slug = ?", (client_id, slug)).fetchone():
                n += 1
                slug = f"{root[:36]}-{n}"
            type_id = int(conn.execute(
                "INSERT INTO booking_types (agency_id, client_id, slug, name, description, minutes, notice_minutes, "
                "buffer_minutes, days_ahead, confirm_first, people, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (agency_id, client_id, slug, name, (description or "").strip()[:300], values["minutes"],
                 values["notice_minutes"], values["buffer_minutes"], values["days_ahead"], int(bool(confirm_first)),
                 json.dumps(chosen), self.crm._now())).lastrowid)
            self.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                          action="capture.setup", target_type="booking_type", target_id=type_id, summary=f"Booking {name}")
            return type_id
        return self.crm._run(actor, agency_id, "capture.setup", client_id=client_id, apply=go)

    @staticmethod
    def _type_values(**raw: Any) -> dict[str, int]:
        limits = {"minutes": (5, 480), "notice_minutes": (0, 20160), "buffer_minutes": (0, 240), "days_ahead": (1, 365)}
        out = {}
        for key, value in raw.items():
            try:
                number = int(value)
            except (TypeError, ValueError):
                raise Invalid("Times are whole minutes or days.") from None
            low, high = limits[key]
            if not low <= number <= high:
                raise Invalid(f"Pick a value from {low} to {high}.")
            out[key] = number
        return out

    def _check_people(self, conn: sqlite3.Connection, client_id: int, people: Iterable[int]) -> list[int]:
        chosen = []
        for person in people:
            row = conn.execute("SELECT id FROM calendar_people WHERE id = ? AND client_id = ?", (int(person), client_id)).fetchone()
            if row is None:
                raise NotFound()
            chosen.append(int(person))
        if not chosen:
            raise Invalid("Pick at least one person who can be booked.")
        return chosen

    def update_type(self, actor: Actor, agency_id: int, client_id: int, type_id: int, **fields: Any) -> None:
        numbers = self._type_values(**{k: v for k, v in fields.items()
                                       if k in ("minutes", "notice_minutes", "buffer_minutes", "days_ahead")})

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            if conn.execute("SELECT 1 FROM booking_types WHERE id = ? AND client_id = ?", (type_id, client_id)).fetchone() is None:
                raise NotFound()
            cols: dict[str, Any] = dict(numbers)
            if "name" in fields:
                if not (fields["name"] or "").strip():
                    raise Invalid("Name the booking, like Free estimate.")
                cols["name"] = fields["name"].strip()[:80]
            if "description" in fields:
                cols["description"] = (fields["description"] or "").strip()[:300]
            if "confirm_first" in fields:
                cols["confirm_first"] = int(bool(fields["confirm_first"]))
            if "active" in fields:
                cols["active"] = int(bool(fields["active"]))
            if "people" in fields:
                cols["people"] = json.dumps(self._check_people(conn, client_id, fields["people"]))
            if cols:
                conn.execute(f"UPDATE booking_types SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                             (*cols.values(), type_id))
            self.crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                          action="capture.setup", target_type="booking_type", target_id=type_id, summary="Changed")
        self.crm._run(actor, agency_id, "capture.setup", client_id=client_id, apply=go)

    def types(self, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
        def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
            return [dict(r) | {"people": json.loads(r["people"])} for r in conn.execute(
                "SELECT * FROM booking_types WHERE client_id = ? ORDER BY active DESC, id", (client_id,))]
        return self.crm._read(actor, agency_id, go, client_id=client_id)

    # ------------------------------------------------------------------ public pages
    def _public_client(self, conn: sqlite3.Connection, slug: str) -> sqlite3.Row | None:
        return conn.execute("SELECT id, agency_id, name, slug, timezone, address, phone FROM client_accounts WHERE slug = ? "
                            "AND slug <> '' AND archived_at = ''", (slug or "",)).fetchone()

    def public_page(self, slug: str) -> dict[str, Any] | None:
        with self.crm._reading() as conn:
            client = self._public_client(conn, slug)
            if client is None:
                return None
            types = [dict(r) for r in conn.execute("SELECT slug, name, description, minutes FROM booking_types WHERE "
                                                   "client_id = ? AND active = 1 ORDER BY id", (client["id"],))]
        return {"client": dict(client), "types": types}

    def _type(self, conn: sqlite3.Connection, client_id: int, type_slug: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM booking_types WHERE client_id = ? AND slug = ? AND active = 1",
                            (client_id, type_slug or "")).fetchone()

    def _refresh_busy(self, person: sqlite3.Row, until: datetime) -> None:
        """Google busy times for a connected person, read at most every 5 minutes (outside any transaction)."""
        if person["notify"] != "google" or not person["google_tokens"] or self.google is None:
            return
        now = self.now()
        if person["busy_at"] and now - _naive(person["busy_at"]) < BUSY_FRESH:
            return
        try:
            spans, tokens = google_mod.busy(self.google, self._open(person["google_tokens"]), _stamp(now - timedelta(days=1)),
                                            _stamp(until + timedelta(days=1)))
        except ProviderError as error:
            log.warning("Busy times for person %s could not be read (%s)", person["id"], error.code)
            return
        with self.crm.transaction() as conn:
            conn.execute("UPDATE calendar_people SET busy = ?, busy_at = ?, google_tokens = ? WHERE id = ?",
                         (json.dumps(spans), _stamp(now), self._seal(tokens), person["id"]))

    def _busy(self, conn: sqlite3.Connection, person: sqlite3.Row, skip_appointment: int | None = None) -> list[tuple[datetime, datetime]]:
        spans = [(_naive(s), _naive(e)) for s, e in json.loads(person["busy"] or "[]")]
        for row in conn.execute("SELECT start_utc, end_utc FROM appointments WHERE person_id = ? AND status IN ('requested', "
                                "'booked') AND id IS NOT ?", (person["id"], skip_appointment)):
            spans.append((_naive(row["start_utc"]), _naive(row["end_utc"])))
        return spans

    def _window(self, kind: sqlite3.Row) -> tuple[datetime, datetime]:
        now = self.now()
        return now + timedelta(minutes=kind["notice_minutes"]), now + timedelta(days=kind["days_ahead"])

    def _people_rows(self, conn: sqlite3.Connection, kind: sqlite3.Row) -> list[sqlite3.Row]:
        ids = json.loads(kind["people"] or "[]")
        rows = {r["id"]: r for r in conn.execute(
            f"SELECT * FROM calendar_people WHERE client_id = ? AND active = 1 AND id IN ({','.join('?' * len(ids)) or 'NULL'})",
            (kind["client_id"], *ids))}
        return [rows[i] for i in ids if i in rows]

    def free_times(self, slug: str, type_slug: str, *, start: date, days: int = 7) -> dict[str, list[dict[str, Any]]] | None:
        """{local date: [{"start": naive UTC, "label": "10:45 am", "person": id}]} in the client's time zone."""
        with self.crm._reading() as conn:
            client = self._public_client(conn, slug)
            kind = self._type(conn, client["id"], type_slug) if client else None
            people = self._people_rows(conn, kind) if kind else []
        if client is None or kind is None:
            return None
        earliest, latest = self._window(kind)
        for person in people:
            self._refresh_busy(person, latest)
        with self.crm._reading() as conn:
            people = self._people_rows(conn, kind)
            return self._offer(conn, client, kind, people, start, days, earliest, latest)

    def _offer(self, conn: sqlite3.Connection, client: sqlite3.Row, kind: sqlite3.Row, people: list[sqlite3.Row],
               start: date, days: int, earliest: datetime, latest: datetime,
               skip_appointment: int | None = None) -> dict[str, list[dict[str, Any]]]:
        offered: dict[datetime, int] = {}
        for person in people:
            busy = self._busy(conn, person, skip_appointment)
            hours = json.loads(person["hours"] or "{}")
            for i in range(-1, max(1, min(days, 62)) + 1):   # a day either side: time zones can shift the date
                for moment in availability.free_starts(day=start + timedelta(days=i), hours=hours, tz=person["timezone"],
                                                       minutes=kind["minutes"], buffer=kind["buffer_minutes"], busy=busy,
                                                       earliest=earliest, latest=latest):
                    offered.setdefault(moment, person["id"])
        out: dict[str, list[dict[str, Any]]] = {}
        last = start + timedelta(days=max(1, min(days, 62)))
        for moment in sorted(offered):
            local = availability.to_local(moment, client["timezone"])
            if start <= local.date() < last:
                out.setdefault(local.date().isoformat(), []).append(
                    {"start": _stamp(moment), "label": availability.local_label(moment, client["timezone"]),
                     "person": offered[moment]})
        return out

    def _free_person(self, conn: sqlite3.Connection, client: sqlite3.Row, kind: sqlite3.Row, start: datetime,
                     skip_appointment: int | None = None) -> int | None:
        earliest, latest = self._window(kind)
        local_day = availability.to_local(start, client["timezone"]).date()
        offer = self._offer(conn, client, kind, self._people_rows(conn, kind), local_day, 1, earliest, latest,
                            skip_appointment)
        for item in offer.get(local_day.isoformat(), []):
            if item["start"] == _stamp(start):
                return int(item["person"])
        return None

    def book(self, slug: str, type_slug: str, start: str, *, name: str, phone: str, email: str,
             note: str = "") -> dict[str, Any]:
        name, note = (name or "").strip()[:200], (note or "").strip()[:2000]
        if not name or not ((phone or "").strip() or (email or "").strip()):
            raise Invalid("Add your name and a phone number or email.")
        if email and not normalize.email(email):
            raise Invalid("That email does not look right.")
        try:
            moment = _naive(start)
        except ValueError:
            raise Invalid("Pick one of the times shown.") from None
        page = self.public_page(slug)
        if page is None:
            raise NotFound()
        self.free_times(slug, type_slug, start=availability.to_local(moment, page["client"]["timezone"]).date(), days=1)
        with self.crm.transaction() as conn:
            client = self._public_client(conn, slug)
            kind = self._type(conn, client["id"], type_slug) if client else None
            if kind is None:
                raise NotFound()
            person = self._free_person(conn, client, kind, moment)
            if person is None:
                raise Invalid("That time was just taken or is not offered. Pick another time.")
            contact, textable = match_or_create_contact(self.crm, conn, client["agency_id"], client["id"], name=name,
                                                        email=email, phone=phone, source="online booking")
            conv = conversation_for(conn, client["agency_id"], client["id"], contact, _stamp(self.now()))
            reached_out(conn, conv, _stamp(self.now()), email=bool(normalize.email(email or "")), sms=textable)
            status = "requested" if kind["confirm_first"] else "booked"
            appt, token = self._insert_booking(conn, client, kind, moment, contact, note, person=person, status=status,
                                               source="booking", actor=str(SYSTEM),
                                               summary=f"{kind['name']} booked online" +
                                               (" (waiting for confirmation)" if status == "requested" else ""))
        self._to_google(appt)
        self._confirm(appt, "new")
        for hook in BOOKED_HOOKS:   # project 5: reminders and other automations that start on a booking
            try:
                hook(self, appt)
            except Exception:   # noqa: BLE001 - the booking itself stands
                log.exception("Booking hook failed for %s", appt)
        return {"id": appt, "token": token, "status": status, "start": _stamp(moment), "person": person}

    # ------------------------------------------------------------------ the customer's own link
    def appointment_by_token(self, token: str) -> dict[str, Any] | None:
        with self.crm._reading() as conn:
            row = conn.execute("SELECT a.*, c.name AS client_name, c.slug AS client_slug, c.timezone, t.slug AS type_slug "
                               "FROM appointments a JOIN client_accounts c ON c.id = a.client_id LEFT JOIN booking_types t "
                               "ON t.id = a.booking_type_id WHERE a.manage_token = ?", (token or "",)).fetchone()
        return dict(row) if row else None

    def cancel_by_token(self, token: str) -> None:
        row = self.appointment_by_token(token)
        if row is None or row["status"] not in OPEN or _naive(row["start_utc"]) <= self.now():
            raise NotFound()   # a finished, missed or past appointment cannot be cancelled from the customer's link
        self._set_status(row["id"], "cancelled", actor=f"customer:{row['contact_id']}")

    def reschedule_by_token(self, token: str, start: str) -> None:
        row = self.appointment_by_token(token)
        if row is None or row["status"] not in OPEN or not row["type_slug"]:
            raise NotFound()
        try:
            moment = _naive(start)
        except ValueError:
            raise Invalid("Pick one of the times shown.") from None
        self.free_times(row["client_slug"], row["type_slug"], start=availability.to_local(moment, row["timezone"]).date(),
                        days=1)
        with self.crm.transaction() as conn:
            client = self._public_client(conn, row["client_slug"])
            kind = self._type(conn, row["client_id"], row["type_slug"])
            if client is None or kind is None:
                raise NotFound()
            person = self._free_person(conn, client, kind, moment, skip_appointment=row["id"])
            if person is None:
                raise Invalid("That time was just taken or is not offered. Pick another time.")
            conn.execute("UPDATE appointments SET start_utc = ?, end_utc = ?, person_id = ?, updated_at = ? WHERE id = ?",
                         (_stamp(moment), _stamp(moment + timedelta(minutes=kind["minutes"])), person, self.crm._now(),
                          row["id"]))
            self.crm._log(conn, agency_id=row["agency_id"], client_id=row["client_id"], batch_id=uuid.uuid4().hex,
                          actor=f"customer:{row['contact_id']}", action="appointment.update", target_type="appointment",
                          target_id=row["id"], summary="Moved by the customer")
        self._from_google(row["id"])
        self._to_google(row["id"])
        self._confirm(row["id"], "moved")
        for hook in MOVED_HOOKS:   # project 5: reminders already queued for the old time are dropped and measured again
            try:
                hook(self, row["id"])
            except Exception as error:   # noqa: BLE001 - the move itself stands
                log.warning("Appointment move hook failed for %s (%s)", row["id"], type(error).__name__)

    # ------------------------------------------------------------------ members
    def appointments(self, actor: Actor, agency_id: int, client_id: int, *, show: str = "upcoming") -> list[dict[str, Any]]:
        def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
            now = _stamp(self.now())
            where = {"upcoming": "a.end_utc >= ? AND a.status IN ('requested', 'booked')",
                     "past": "(a.end_utc < ? OR a.status NOT IN ('requested', 'booked'))"}.get(show, "? IS NOT NULL")
            order = "ASC" if show == "upcoming" else "DESC"
            rows = conn.execute(
                "SELECT a.*, k.first_name, k.last_name, k.email, k.phone, p.name AS person_name FROM appointments a JOIN "
                f"contacts k ON k.id = a.contact_id LEFT JOIN calendar_people p ON p.id = a.person_id WHERE a.client_id = ? "
                f"AND {where} ORDER BY a.start_utc {order} LIMIT 200", (client_id, now)).fetchall()
            return [dict(r) for r in rows]
        return self.crm._read(actor, agency_id, go, client_id=client_id)

    def get_appointment(self, actor: Actor, agency_id: int, client_id: int, appointment_id: int) -> dict[str, Any]:
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
            row = conn.execute("SELECT a.*, k.first_name, k.last_name, k.email, k.phone, p.name AS person_name FROM "
                               "appointments a JOIN contacts k ON k.id = a.contact_id LEFT JOIN calendar_people p ON "
                               "p.id = a.person_id WHERE a.id = ? AND a.client_id = ?", (appointment_id, client_id)).fetchone()
            if row is None:
                raise NotFound()
            return dict(row)
        return self.crm._read(actor, agency_id, go, client_id=client_id)

    def set_status(self, actor: Actor, agency_id: int, client_id: int, appointment_id: int, status: str) -> None:
        if status not in STATUSES or status == "requested":
            raise Invalid("Pick what happened.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            if conn.execute("SELECT 1 FROM appointments WHERE id = ? AND client_id = ?", (appointment_id, client_id)).fetchone() is None:
                raise NotFound()
        self.crm._run(actor, agency_id, "appointment.update", client_id=client_id, apply=go)
        self._set_status(appointment_id, status, actor=str(actor))

    def _set_status(self, appointment_id: int, status: str, *, actor: str) -> None:
        with self.crm.transaction() as conn:
            row = conn.execute("SELECT * FROM appointments WHERE id = ?", (appointment_id,)).fetchone()
            if row is None:
                raise NotFound()
            if row["status"] == status:
                return
            if row["status"] == "cancelled":
                raise Invalid("This appointment was cancelled.")
            conn.execute("UPDATE appointments SET status = ?, updated_at = ? WHERE id = ?",
                         (status, self.crm._now(), appointment_id))
            self.crm._log(conn, agency_id=row["agency_id"], client_id=row["client_id"], batch_id=uuid.uuid4().hex,
                          actor=actor, action="appointment.update", target_type="appointment", target_id=appointment_id,
                          summary=STATUS_LABELS[status])
        if status == "cancelled":
            self._from_google(appointment_id)
            self._confirm(appointment_id, "cancelled")
        elif status == "booked" and row["status"] == "requested":
            self._confirm(appointment_id, "confirmed")
        for hook in STATUS_HOOKS:   # project 5: follow ups after a job, no show messages
            try:
                hook(self, appointment_id, row["status"], status)
            except Exception:   # noqa: BLE001 - a follow up never undoes the change itself
                log.exception("Appointment hook failed for %s", appointment_id)

    def calendar_items(self, actor: Actor, agency_id: int, first: datetime, last: datetime,
                       client_id: int | None = None) -> list[dict[str, Any]]:
        """Appointments for the one Calendar page: only clients this member can see, never another agency's."""
        try:
            visible = {c["id"]: c["name"] for c in self.crm.visible_clients(actor, agency_id)}
        except (NotFound, Forbidden):
            return []
        if client_id is not None:
            visible = {k: v for k, v in visible.items() if k == client_id}
        if not visible:
            return []
        with self.crm._reading() as conn:
            rows = conn.execute(
                f"SELECT a.id, a.client_id, a.title, a.start_utc, a.end_utc, a.status, k.first_name, k.last_name, k.company, "
                f"k.email, k.phone, p.name AS person_name FROM appointments a JOIN contacts k ON k.id = a.contact_id LEFT "
                f"JOIN calendar_people p ON p.id = a.person_id WHERE a.agency_id = ? AND a.client_id IN "
                f"({','.join('?' * len(visible))}) AND a.status <> 'cancelled' AND a.start_utc < ? AND a.end_utc > ? "
                f"ORDER BY a.start_utc", (agency_id, *visible, _stamp(last), _stamp(first))).fetchall()
        out = []
        for r in rows:
            who = (f"{r['first_name']} {r['last_name']}".strip() or r["company"] or r["email"] or r["phone"])
            out.append(dict(r) | {"title": f"{r['title']}: {who}", "client_name": visible[r["client_id"]]})
        return out

    # ------------------------------------------------------------------ Google and confirmations (after commits)
    def _to_google(self, appointment_id: int) -> None:
        with self.crm._reading() as conn:
            row = conn.execute("SELECT a.*, p.notify, p.google_tokens, p.timezone, k.first_name, k.last_name, k.phone, "
                               "k.email FROM appointments a JOIN calendar_people p ON p.id = a.person_id JOIN contacts k ON "
                               "k.id = a.contact_id WHERE a.id = ?", (appointment_id,)).fetchone()
        if row is None or row["notify"] != "google" or not row["google_tokens"] or self.google is None:
            return
        start = availability.to_local(_naive(row["start_utc"]), row["timezone"])
        end = availability.to_local(_naive(row["end_utc"]), row["timezone"])
        who = f"{row['first_name']} {row['last_name']}".strip() or row["email"] or row["phone"]
        details = "\n".join(x for x in (row["phone"], row["email"], row["note"]) if x)
        event = {"title": f"{row['title']}: {who}" + (" (to confirm)" if row["status"] == "requested" else ""),
                 "notes": details, "all_day": False, "date": start.date().isoformat(), "start_time": f"{start:%H:%M}",
                 "end_time": f"{end:%H:%M}", "timezone": row["timezone"]}
        try:
            event_id, tokens = self.google.insert(self._open(row["google_tokens"]), event)
        except ProviderError as error:
            log.warning("Appointment %s could not be added to Google (%s)", appointment_id, error.code)
            return
        with self.crm.transaction() as conn:
            conn.execute("UPDATE appointments SET google_event_id = ? WHERE id = ?", (event_id, appointment_id))
            conn.execute("UPDATE calendar_people SET google_tokens = ? WHERE id = ?", (self._seal(tokens), row["person_id"]))

    def _from_google(self, appointment_id: int) -> None:
        with self.crm._reading() as conn:
            row = conn.execute("SELECT a.google_event_id, a.person_id, p.google_tokens FROM appointments a JOIN "
                               "calendar_people p ON p.id = a.person_id WHERE a.id = ?", (appointment_id,)).fetchone()
        if row is None or not row["google_event_id"] or not row["google_tokens"] or self.google is None:
            return
        try:
            tokens = self.google.delete(self._open(row["google_tokens"]), row["google_event_id"])
        except ProviderError as error:
            log.warning("Appointment %s could not be removed from Google (%s)", appointment_id, error.code)
            return
        with self.crm.transaction() as conn:
            conn.execute("UPDATE appointments SET google_event_id = '' WHERE id = ?", (appointment_id,))
            conn.execute("UPDATE calendar_people SET google_tokens = ? WHERE id = ?", (self._seal(tokens), row["person_id"]))

    def _insert_booking(self, conn: sqlite3.Connection, client: sqlite3.Row, kind: sqlite3.Row, moment: datetime,
                        contact: int, note: str, *, person: int, status: str, source: str, actor: str,
                        summary: str) -> tuple[int, str]:
        """The appointment row and its activity line, shared by a customer's booking and a member's (UI revamp 3b)."""
        now = self.crm._now()
        token = secrets.token_urlsafe(24)
        appt = int(conn.execute(
            "INSERT INTO appointments (agency_id, client_id, contact_id, person_id, booking_type_id, title, start_utc, "
            "end_utc, status, note, manage_token, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?, ?, ?)", (client["agency_id"], client["id"], contact, person, kind["id"], kind["name"], _stamp(moment),
                            _stamp(moment + timedelta(minutes=kind["minutes"])), status, note, token, source, now,
                            now)).lastrowid)
        self.crm._log(conn, agency_id=client["agency_id"], client_id=client["id"], batch_id=uuid.uuid4().hex,
                      actor=actor, action="appointment.update", target_type="appointment", target_id=appt,
                      summary=summary)
        return appt, token

    # ------------------------------------------------------------------ a member books for a customer (UI revamp 3b)
    def _member_type(self, conn: sqlite3.Connection, p: Principal, client_id: int,
                     type_id: int) -> tuple[sqlite3.Row, sqlite3.Row]:
        if p.is_agent or p.role == "client" or "appointment.update" not in p.allowed:
            raise Forbidden("appointment.update")
        client = conn.execute("SELECT id, agency_id, name, slug, timezone, address, phone FROM client_accounts WHERE "
                              "id = ? AND agency_id = ?", (client_id, p.agency_id)).fetchone()
        kind = conn.execute("SELECT * FROM booking_types WHERE id = ? AND client_id = ? AND active = 1",
                            (type_id, client_id)).fetchone()
        if client is None or kind is None:
            raise NotFound()
        return client, kind

    def member_free_times(self, actor: Actor, agency_id: int, client_id: int, type_id: int, start: date,
                          days: int = 7) -> dict[str, list[dict[str, Any]]]:
        """Free times for a member booking (spec 8.7): as ``free_times``, by ids, with no public page needed."""
        def kind_and_people(conn: sqlite3.Connection, p: Principal) -> tuple[Any, Any, Any]:
            client, kind = self._member_type(conn, p, client_id, type_id)
            return client, kind, self._people_rows(conn, kind)
        _client, kind, people = self.crm._read(actor, agency_id, kind_and_people, client_id=client_id)
        earliest, latest = self._window(kind)
        for person in people:
            self._refresh_busy(person, latest)

        def offer(conn: sqlite3.Connection, p: Principal) -> dict[str, list[dict[str, Any]]]:
            client, kind = self._member_type(conn, p, client_id, type_id)
            return self._offer(conn, client, kind, self._people_rows(conn, kind), start, days, earliest, latest)
        return self.crm._read(actor, agency_id, offer, client_id=client_id)

    def book_for(self, actor: Actor, agency_id: int, client_id: int, type_id: int, start: str, *, name: str,
                 phone: str, email: str, note: str = "") -> dict[str, Any]:
        """A member books a time for a customer (spec 8.7, R6): the same record as a customer's booking, source
        ``manual``, the member as the actor, and the customer's reply window left as it was."""
        name, note = (name or "").strip()[:200], (note or "").strip()[:2000]
        if not name or not ((phone or "").strip() or (email or "").strip()):
            raise Invalid("Add their name and a phone number or email.")
        if email and not normalize.email(email):
            raise Invalid("That email does not look right.")
        try:
            moment = _naive(start)
        except ValueError:
            raise Invalid("Pick one of the times shown.") from None
        def zone(conn: sqlite3.Connection, p: Principal) -> str:
            client, _kind = self._member_type(conn, p, client_id, type_id)
            return client["timezone"]
        local_day = availability.to_local(moment, self.crm._read(actor, agency_id, zone, client_id=client_id)).date()
        self.member_free_times(actor, agency_id, client_id, type_id, local_day, 1)   # refresh busy times first

        def apply(conn: sqlite3.Connection, batch: str, p: Principal) -> tuple[int, int | None, bool]:
            client, kind = self._member_type(conn, p, client_id, type_id)
            person = self._free_person(conn, client, kind, moment)
            if person is None:
                same = self._same_booking(conn, client, kind, moment, email=email, phone=phone)
                if same is not None:   # 3b review I2: a double click; the first post booked it
                    return same, None, True
                raise Invalid("That time was just taken. Pick another time.")
            contact, _textable = match_or_create_contact(self.crm, conn, client["agency_id"], client["id"], name=name,
                                                         email=email, phone=phone, source="booked by a member")
            conversation_for(conn, client["agency_id"], client["id"], contact, _stamp(self.now()))   # no reached_out (R6)
            appt, _token = self._insert_booking(conn, client, kind, moment, contact, note, person=person,
                                                status="booked", source="manual", actor=str(p.actor),
                                                summary=f"{kind['name']} booked by a member")
            return appt, person, False
        appt, person, again = self.crm._run(actor, agency_id, "appointment.update", client_id=client_id, apply=apply)
        if again:
            return {"id": appt, "status": "booked", "start": _stamp(moment), "person": person, "told": None,
                    "again": True}
        self._to_google(appt)
        told = self._confirm(appt, "new")
        for hook in BOOKED_HOOKS:
            try:
                hook(self, appt)
            except Exception:   # noqa: BLE001 - the booking itself stands
                log.exception("Booking hook failed for %s", appt)
        return {"id": appt, "status": "booked", "start": _stamp(moment), "person": person, "told": told, "again": False}

    def _same_booking(self, conn: sqlite3.Connection, client: sqlite3.Row, kind: sqlite3.Row, moment: datetime, *,
                      email: str, phone: str) -> int | None:
        """3b review I2: this customer's member booking of this type at this time, made in the last 5 minutes."""
        mail = normalize.email(email or "")
        number, number_ok = normalize.phone(phone or "") if phone else ("", False)
        since = _stamp(self.now() - timedelta(minutes=5))
        row = conn.execute(
            "SELECT a.id FROM appointments a JOIN contacts k ON k.id = a.contact_id WHERE a.client_id = ? AND "
            "a.booking_type_id = ? AND a.start_utc = ? AND a.source = 'manual' AND a.status IN ('booked', 'confirmed') "
            "AND a.created_at >= ? AND ((? != '' AND k.email = ?) OR (? != '' AND k.phone = ?)) ORDER BY a.id DESC LIMIT 1",
            (client["id"], kind["id"], _stamp(moment), since, mail, mail, number if number_ok else "", number)).fetchone()
        return int(row["id"]) if row else None

    def _confirm(self, appointment_id: int, what: str) -> str | None:
        """Tell the customer (email when the client can send email, else a text), at once, through the messaging queue."""
        if self.msg is None:
            return None
        with self.crm._reading() as conn:
            row = conn.execute("SELECT a.*, c.name AS business, c.timezone FROM appointments a JOIN client_accounts c ON "
                               "c.id = a.client_id WHERE a.id = ?", (appointment_id,)).fetchone()
        if row is None:
            return None
        when = availability.to_local(_naive(row["start_utc"]), row["timezone"])
        label = f"{when:%a %b} {when.day} at {availability.local_label(_naive(row['start_utc']), row['timezone'])}"
        link = self.url(f"/b/m/{row['manage_token']}", agency_id=row["agency_id"])
        text = {"new": (f"Thanks for booking with {row['business']}. Your {row['title'].lower()} is "
                        + ("requested for" if row["status"] == "requested" else "booked for") + f" {label}. "
                        f"To change or cancel: {link}"),
                "moved": f"{row['business']}: your {row['title'].lower()} is now {label}. To change or cancel: {link}",
                "confirmed": f"{row['business']} confirmed your {row['title'].lower()} for {label}. To change: {link}",
                "cancelled": f"{row['business']}: your {row['title'].lower()} on {label} is cancelled."}[what]
        return send_confirmation(self, row["agency_id"], row["client_id"], row["contact_id"], text,
                          customer_acted=row["source"] == "booking",   # 3b: a member's booking follows consent rules
                          subject=f"{row['business']}: your {row['title'].lower()}",
                          # each move is its own news: the key names the new time and when it was moved
                          key=f"booking:{appointment_id}:{what}" + (f":{row['start_utc']}:{row['updated_at']}"
                                                                    if what == "moved" else ""))

    # ------------------------------------------------------------------ deletes
    def run_pending_deletes(self) -> None:
        """Google events of deleted contacts' appointments (queued by the contact delete hook)."""
        with self.crm._reading() as conn:
            rows = [dict(r) for r in conn.execute("SELECT id, payload FROM outbox WHERE kind = 'maintenance' AND "
                                                  "channel = 'google_event' AND status = 'queued'")]
        for row in rows:
            payload = json.loads(row["payload"])
            with self.crm._reading() as conn:
                person = conn.execute("SELECT google_tokens FROM calendar_people WHERE id = ?", (payload["person"],)).fetchone()
            done = person is None or not person["google_tokens"] or self.google is None
            if not done:
                try:
                    tokens = self.google.delete(self._open(person["google_tokens"]), payload["event"])
                    done = True
                    with self.crm.transaction() as conn:
                        conn.execute("UPDATE calendar_people SET google_tokens = ? WHERE id = ?",
                                     (self._seal(tokens), payload["person"]))
                except ProviderError as error:
                    log.warning("A deleted contact's Google event could not be removed (%s)", error.code)
            if done:
                with self.crm.transaction() as conn:
                    conn.execute("UPDATE outbox SET status = 'sent' WHERE id = ?", (row["id"],))


STATUS_HOOKS: list[Any] = []   # hook(capture, appointment_id, old_status, new_status)
BOOKED_HOOKS: list[Any] = []   # hook(capture, appointment_id)
MOVED_HOOKS: list[Any] = []    # hook(capture, appointment_id), after the customer moved it


def send_confirmation(cap: Any, agency_id: int, client_id: int, contact_id: int, text: str, *, subject: str,
                      key: str, customer_acted: bool = True) -> str | None:
    """A reply to the customer's own action (booking, form): email when the client can send email, else a text; at once;
    never to an opted out or undeliverable address. Nothing happens when messaging is off or no channel is ready."""
    # UI revamp 3b (R6): when a member booked, the customer did nothing, so the normal reply and consent rules apply;
    # returns the channel queued ("email" or "sms"), or None
    msg = cap.msg
    if msg is None:
        return None
    principal = Principal(SYSTEM, agency_id, frozenset(), "system", None)
    with cap.crm.transaction() as conn:
        contact = conn.execute("SELECT * FROM contacts WHERE id = ? AND client_id = ?", (contact_id, client_id)).fetchone()
        if contact is None:
            return None
        for channel in ("email", "sms"):
            is_reply = True if customer_acted else msg._reply_state(conn, client_id, contact_id, channel)[0]
            if msg.send_problem(conn, agency_id, client_id, contact, channel, is_reply=is_reply):
                continue
            try:
                msg._queue(conn, uuid.uuid4().hex, principal, client_id, contact_id, channel, text,
                           subject if channel == "email" else "", False, is_reply, key + ":" + channel)
            except Invalid:
                continue
            return channel
    return None


def _contact_deleted(conn: sqlite3.Connection, agency_id: int, client_id: int, contact: sqlite3.Row, now: str) -> None:
    """A deleted contact's appointments go by cascade; their events in people's Google Calendars are queued for removal
    (ids only)."""
    stamp = _stamp(_naive(now))
    for row in conn.execute("SELECT person_id, google_event_id FROM appointments WHERE contact_id = ? AND "
                            "google_event_id <> '' AND person_id IS NOT NULL", (contact["id"],)).fetchall():
        conn.execute("INSERT OR IGNORE INTO outbox (agency_id, client_id, kind, channel, payload, send_after, "
                     "idempotency_key, created_at) VALUES (?, ?, 'maintenance', 'google_event', ?, ?, ?, ?)",
                     (agency_id, client_id, json.dumps({"person": row["person_id"], "event": row["google_event_id"]}),
                      stamp, f"delete:google_event:{row['google_event_id']}", stamp))

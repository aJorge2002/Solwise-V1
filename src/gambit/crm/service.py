"""The CRM service layer: the only code that reads or writes ``crm.db``.

Every call takes an ``Actor`` (a signed-in member or a registered agent) and an agency id. It checks the actor belongs
to the agency and may see the client account, decides allow / queue / deny with ``access.decide``, and does the work and
its activity rows in one transaction. Another agency's (or a hidden client's) record raises ``NotFound``, exactly like a
missing one. Pages, the admin command, tests and future agents all go through here.

Calls nest: inside ``with service.transaction():`` every service call shares that one transaction (an approved agent
request marks the approval and does the work together). Activity summaries never hold contact details."""

from __future__ import annotations

import contextvars
import json
import re
import sqlite3
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from gambit.crm import agents, csvio, normalize, phases, templates
from gambit.crm.access import ACTIONS, AGENT_NEVER, ROLE_ACTIONS, Actor, decide
from gambit.crm.errors import Forbidden, Invalid, NotFound, Queued  # noqa: F401 - re-exported for callers
from gambit.crm.store import CrmStore, add_agency_slug, slugify, unique_slug

T = TypeVar("T")
ADMIN_ACTOR = "admin:cli"
DEFAULT_TZ = "America/Los_Angeles"
_CLIENT_FIELDS = ("name", "website", "phone", "address", "timezone")
_CONTACT_FIELDS = ("first_name", "last_name", "company", "email", "phone")
FIELD_TYPES = ("text", "number", "date", "choice", "yes_no")
PAGE_SIZE = 50
MAX_PAGE = 1_000_000
MAX_ID = 2**63 - 1   # SQLite's largest integer: a bigger id in an address is simply not found
MAX_NOTE = 5000
MAX_ACTIVITY = 500
APPROVAL_DAYS = 7
CHANNELS = ("email", "sms", "call")
CONSENT_STATUSES = ("opted_in", "opted_out", "unknown")
_ARCHIVED_OK = ("client.archive", "client.delete")   # the only changes allowed on an archived client
# 2026-11-23 (phase 2, open sign-up safety): an agency started through open sign-up is limited for its first 14 days
# (the owner raises a limit with the admin command); a suspended agency sends nothing.
NEW_AGENCY_DAYS = 14
_SAMPLE_IDS = "SELECT sample_client_id FROM agency_onboarding WHERE sample_client_id IS NOT NULL"   # Stage 2 sample
NEW_MAX_CLIENTS = 3
NEW_MAX_CONTACTS = 500
SEND_ACTIONS = frozenset({"message.send", "workflow.enroll"})
ABUSE_REASONS = {"spam": "Spam or unwanted messages", "scam": "A scam or phishing", "illegal": "Illegal or harmful content",
                 "impersonation": "Pretends to be someone else", "other": "Something else"}
SUSPENDED_NOTICE = ("Solwise has paused this agency. Its booking pages, forms, chat and pay pages are off and nothing is "
                    "sent. Write to support to sort it out.")

# Per thread/request, never per service instance (one CrmService is shared by every Flask request).
_ACTIVE: contextvars.ContextVar[sqlite3.Connection | None] = contextvars.ContextVar("crm_active_conn", default=None)
_APPROVED_FOR: contextvars.ContextVar[str | None] = contextvars.ContextVar("crm_approved_for", default=None)


@dataclass(frozen=True)
class Principal:
    actor: Actor
    agency_id: int
    allowed: frozenset[str]
    role: str                      # member role, or "agent"
    clients: frozenset[int] | None  # None = every client in the agency; an empty set = none
    member_id: int | None = None

    @property
    def is_agent(self) -> bool:
        return self.actor.is_agent


def _email(value: str) -> str:
    return (value or "").strip().lower()


def field_key(key: str) -> str:
    """A custom field's key as the store saves it: lowercase letters, digits and _, never _ at either end."""
    return re.sub(r"[^a-z0-9_]+", "_", (key or "").strip().lower()).strip("_")


def _when(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _days_between(start: str, end: str) -> int:
    try:
        return max(0, (_when(end) - _when(start)).days)
    except (ValueError, TypeError):
        return 0


def _timezone(value: str) -> str:
    text = (value or "").strip() or DEFAULT_TZ
    try:
        ZoneInfo(text)
    except (ZoneInfoNotFoundError, ValueError):
        raise Invalid("Pick a time zone like America/Los_Angeles.") from None
    return text


# Other areas that keep rows about a contact add a hook here: hook(conn, agency_id, client_id, contact_row, now). It runs
# inside the delete's transaction, before the contact row (and everything that cascades from it) is removed.
CONTACT_DELETE_HOOKS: list[Callable[[sqlite3.Connection, int, int, sqlite3.Row, str], None]] = []

class CrmService:
    def __init__(self, store: CrmStore) -> None:
        self.store = store

    # ------------------------------------------------------------------ plumbing
    def _now(self) -> str:
        return self.store.clock()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """One ``BEGIN IMMEDIATE`` transaction that every service call inside it joins."""
        active = _ACTIVE.get()
        if active is not None:
            yield active
            return
        conn = self.store.connect()
        token = _ACTIVE.set(conn)
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            _ACTIVE.reset(token)
            conn.close()

    @contextmanager
    def _reading(self) -> Iterator[sqlite3.Connection]:
        active = _ACTIVE.get()
        if active is not None:
            yield active
            return
        with closing(self.store.connect()) as conn:
            yield conn

    def _checkpoint(self) -> None:
        """After a permanent delete, fold the write-ahead log into the file so old pages do not linger in it."""
        if _ACTIVE.get() is None:
            with closing(self.store.connect()) as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _principal(self, conn: sqlite3.Connection, actor: Actor, agency_id: int) -> Principal:
        if actor.is_agent:
            row = conn.execute("SELECT * FROM agents WHERE id = ? AND agency_id = ?", (actor.id, agency_id)).fetchone()
            if row is None:
                raise NotFound()
            if row["status"] != "active":
                raise Forbidden("This agent is paused.")
            limit = None
            if not row["all_clients"]:
                limit = frozenset(r[0] for r in conn.execute("SELECT client_id FROM agent_clients WHERE agent_id = ?",
                                                             (row["id"],)))
            return Principal(actor, agency_id, frozenset(json.loads(row["allowed_actions"])), "agent", limit)
        row = conn.execute("SELECT * FROM members WHERE agency_id = ? AND user_id = ? AND user_id <> ''",
                           (agency_id, actor.id)).fetchone()
        if row is None:
            raise NotFound()
        limit = None
        if row["role"] == "client" or (row["role"] == "staff" and not row["all_clients"]):   # a client login sees only its own
            limit = frozenset(r[0] for r in conn.execute("SELECT client_id FROM member_clients WHERE member_id = ?",
                                                         (row["id"],)))
        return Principal(actor, agency_id, ROLE_ACTIONS[row["role"]], row["role"], limit, row["id"])

    def _client(self, conn: sqlite3.Connection, p: Principal, client_id: int) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM client_accounts WHERE id = ? AND agency_id = ?", (client_id, p.agency_id)).fetchone()
        if row is None or (p.clients is not None and row["id"] not in p.clients):
            raise NotFound()
        return row

    def _log(self, conn: sqlite3.Connection, *, agency_id: int, client_id: int | None, batch_id: str, actor: str,
             action: str, target_type: str, target_id: int | None, summary: str = "",
             changes: dict[str, Any] | None = None) -> None:
        on_behalf = _APPROVED_FOR.get()
        if on_behalf is not None:
            summary = (summary + " " if summary else "") + f"(approved request from {on_behalf})"
        conn.execute(
            "INSERT INTO activity (agency_id, client_id, batch_id, actor, action, target_type, target_id, summary, changes, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (agency_id, client_id, batch_id, actor, action, target_type, target_id, summary,
             json.dumps(changes) if changes is not None else None, self._now()))

    def _read(self, actor: Actor, agency_id: int, fn: Callable[[sqlite3.Connection, Principal], T],
              *, client_id: int | None = None) -> T:
        with self._reading() as conn:
            p = self._principal(conn, actor, agency_id)
            if not p.allowed:
                raise NotFound()
            if client_id is not None:
                self._client(conn, p, client_id)
            return fn(conn, p)

    def _run(self, actor: Actor, agency_id: int, action: str, *, client_id: int | None = None, count: int = 1,
             consent_status: str | None = None, payload: dict[str, Any] | None = None, reply: bool = True,
             apply: Callable[[sqlite3.Connection, str, Principal], T]) -> T:
        """Check, then queue or do ``apply(conn, batch_id, principal)`` in one transaction (the caller's, if open).
        A queued request and a paused agent's refusal are kept on record before the error is raised."""
        after: Exception | None = None
        result: Any = None
        with self.transaction() as conn:
            try:
                p = self._principal(conn, actor, agency_id)
            except Forbidden as refused:
                self._log(conn, agency_id=agency_id, client_id=None, batch_id=uuid.uuid4().hex, actor=str(actor),
                          action=action, target_type="refused", target_id=None, summary="Refused: this agent is paused")
                after = refused
            if after is None:
                if action in SEND_ACTIONS and self._suspended(conn, agency_id):
                    raise Invalid("This agency is paused by Solwise, so nothing can be sent.")
                if client_id is not None:
                    row = self._client(conn, p, client_id)
                    if row["archived_at"] and action not in _ARCHIVED_OK:
                        raise Invalid("This client is archived. Restore it to make changes.")
                verdict = decide(p.allowed, action, is_agent=p.is_agent, count=count, consent_status=consent_status,
                                 reply=reply)
                if verdict == "deny":
                    raise Forbidden(action)
                batch = uuid.uuid4().hex
                if verdict == "queue":
                    approval_id = int(conn.execute(
                        "INSERT INTO approvals (agency_id, client_id, actor, action, payload, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (agency_id, client_id, str(actor), action, json.dumps(payload or {}), self._now())).lastrowid)
                    self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                              action="approval.request", target_type="approval", target_id=approval_id,
                              summary=f"Asked to {action} ({count})")
                    after = Queued(approval_id)
                else:
                    result = apply(conn, batch, p)
        if after is not None:
            raise after
        return result

    # ------------------------------------------------------------------ agencies and members (admin command)
    def create_agency(self, name: str, owner_email: str, kind: str = "agency", *, limited: bool = False) -> int:
        """``limited``: started through open sign-up, so its first 14 days have the new agency limits."""
        name, email = (name or "").strip(), _email(owner_email)
        if not name or "@" not in email:
            raise Invalid("An agency needs a name and the owner's email.")
        if kind not in ("agency", "business"):
            raise Invalid("An agency's kind is agency or business.")
        with self.transaction() as conn:
            agency = int(conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES (?, ?, ?)",
                                      (name, kind, self._now())).lastrowid)
            member_id = int(conn.execute("INSERT INTO members (agency_id, email, role, created_at) VALUES (?, ?, 'owner', ?)",
                                         (agency, email, self._now())).lastrowid)
            batch = uuid.uuid4().hex
            self._log(conn, agency_id=agency, client_id=None, batch_id=batch, actor=ADMIN_ACTOR,
                      action="agency.create", target_type="agency", target_id=agency, summary=name)
            self._log(conn, agency_id=agency, client_id=None, batch_id=batch, actor=ADMIN_ACTOR,
                      action="member.add", target_type="member", target_id=member_id, summary="owner")
            self._seed_agency(conn, agency)
            add_agency_slug(conn, agency, name, self._now())   # 2026-11-24 (white label part 2): its sign up link name
            if limited:
                until = (_when(self._now()) + timedelta(days=NEW_AGENCY_DAYS)).isoformat()
                conn.execute("INSERT INTO agency_controls (agency_id, limited_until, updated_at) VALUES (?, ?, ?)",
                             (agency, until, self._now()))
        return agency

    # ------------------------------------------------------------------ owner switches: suspend, limits (admin command)
    def _controls(self, conn: sqlite3.Connection, agency_id: int) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM agency_controls WHERE agency_id = ?", (agency_id,)).fetchone()

    def _suspended(self, conn: sqlite3.Connection, agency_id: int) -> bool:
        row = self._controls(conn, agency_id)
        return row is not None and bool(row["suspended_at"])

    def agency_active(self, agency_id: int) -> bool:
        """False when the agency is suspended or does not exist. Public pages and anything that sends check this."""
        with self._reading() as conn:
            if conn.execute("SELECT 1 FROM agencies WHERE id = ?", (agency_id,)).fetchone() is None:
                return False
            return not self._suspended(conn, agency_id)

    def agency_for_public_path(self, path: str) -> int | None:
        """The agency behind a public page address (/b/, /f/, /w/, /pay/, /connect/, /join/), or None when it names
        nothing."""
        parts = [p for p in (path or "").split("?")[0].split("/") if p]
        if len(parts) < 2:
            return None
        first, second = parts[0], parts[1]
        third = parts[2] if len(parts) > 2 else ""
        with self._reading() as conn:
            if first == "b" and second == "m" and third:
                row = conn.execute("SELECT agency_id FROM appointments WHERE manage_token = ?", (third,)).fetchone()
            elif first in ("b", "f", "w"):
                slug = second.removesuffix(".js")
                row = conn.execute("SELECT agency_id FROM client_accounts WHERE slug = ?", (slug,)).fetchone()
            elif first == "pay" and second == "r" and third:
                row = conn.execute("SELECT agency_id FROM retainers WHERE pay_token = ?", (third,)).fetchone()
            elif first == "pay":
                row = conn.execute("SELECT agency_id FROM invoices WHERE pay_token = ?", (second,)).fetchone()
            elif first == "connect":   # 2026-11-24 (white label): a bookable person's calendar connect page
                row = conn.execute("SELECT agency_id FROM calendar_people WHERE connect_token = ?", (second,)).fetchone()
            elif first == "join":   # 2026-11-24 (white label part 2): a plan's public sign up page
                row = conn.execute("SELECT agency_id FROM agency_slugs WHERE slug = ?", (second,)).fetchone()
            else:
                row = None
        return int(row[0]) if row else None

    def agency_status(self, agency_id: int) -> dict[str, Any]:
        """For members' pages and the admin command: suspended or not, and the limits in force now."""
        with self._reading() as conn:
            row = self._controls(conn, agency_id)
            clients, contacts = self._limits(conn, agency_id)
        return {"suspended": bool(row and row["suspended_at"]), "reason": row["suspend_reason"] if row else "",
                "max_clients": clients, "max_contacts": contacts,
                "limited_until": row["limited_until"] if row else ""}

    def _set_controls(self, agency_id: int, action: str, summary: str, **cols: Any) -> None:
        def go(conn: sqlite3.Connection) -> tuple[None, None, str]:
            conn.execute("INSERT INTO agency_controls (agency_id, updated_at) VALUES (?, ?) ON CONFLICT(agency_id) DO NOTHING",
                         (agency_id, self._now()))
            conn.execute(f"UPDATE agency_controls SET {', '.join(f'{k} = ?' for k in cols)}, updated_at = ? "
                         "WHERE agency_id = ?", (*cols.values(), self._now(), agency_id))
            return None, None, summary
        self._admin(agency_id, action, go)

    def suspend_agency(self, agency_id: int, reason: str = "") -> None:
        self._set_controls(agency_id, "agency.suspend", "Suspended by the Solwise owner", suspended_at=self._now(),
                           suspend_reason=(reason or "").strip()[:300])
        # review R1: what was waiting to go is cancelled, so lifting the suspension never sends an old blast or reminder
        with self.transaction() as conn:
            conn.execute("UPDATE messages SET status = 'cancelled', error = 'agency suspended' WHERE id IN (SELECT message_id "
                         "FROM outbox WHERE agency_id = ? AND kind = 'message' AND status = 'queued' AND message_id IS NOT NULL)",
                         (agency_id,))
            conn.execute("UPDATE outbox SET status = 'cancelled', error = 'agency suspended' WHERE agency_id = ? AND "
                         "kind = 'message' AND status = 'queued'", (agency_id,))

    def unsuspend_agency(self, agency_id: int) -> None:
        self._set_controls(agency_id, "agency.unsuspend", "Suspension lifted", suspended_at="", suspend_reason="")

    def set_agency_limits(self, agency_id: int, *, clients: int | None = None, contacts: int | None = None,
                          reset: bool = False) -> None:
        """The owner raises (or lowers) an agency's limits; ``reset`` goes back to the new agency rule."""
        for value in (clients, contacts):
            if value is not None and not 0 <= int(value) <= 10_000_000:
                raise Invalid("A limit is a number from 0 up.")
        if reset:
            self._set_controls(agency_id, "agency.limits", "Limits back to the new agency rule", max_clients=None,
                               max_contacts=None)
            return
        cols = {k: int(v) for k, v in (("max_clients", clients), ("max_contacts", contacts)) if v is not None}
        if not cols:
            raise Invalid("Say --clients, --contacts or --reset.")
        self._set_controls(agency_id, "agency.limits", "Limits: " + ", ".join(f"{k} {v}" for k, v in cols.items()), **cols)

    def _limits(self, conn: sqlite3.Connection, agency_id: int) -> tuple[int | None, int | None]:
        """(max clients, max contacts) in force now; None is no limit. The owner's own numbers always win; otherwise an
        agency started through open sign-up has 3 clients and 500 contacts until its 14 days are up."""
        row = self._controls(conn, agency_id)
        if row is None:
            return None, None
        young = bool(row["limited_until"]) and _when(self._now()) < _when(row["limited_until"])
        clients = row["max_clients"] if row["max_clients"] is not None else (NEW_MAX_CLIENTS if young else None)
        contacts = row["max_contacts"] if row["max_contacts"] is not None else (NEW_MAX_CONTACTS if young else None)
        return clients, contacts

    @staticmethod
    def _active_clients(conn: sqlite3.Connection, agency_id: int) -> int:
        return int(conn.execute("SELECT COUNT(*) FROM client_accounts WHERE agency_id = ? AND archived_at = '' AND "
                                f"id NOT IN ({_SAMPLE_IDS})", (agency_id,)).fetchone()[0])   # the sample takes no place

    def active_client_count(self, agency_id: int) -> int:
        """Clients that count toward the plan's limit (archived ones do not)."""
        with closing(self.store.connect()) as conn:
            return self._active_clients(conn, agency_id)

    def _check_room(self, conn: sqlite3.Connection, agency_id: int, what: str) -> None:
        clients, contacts = self._limits(conn, agency_id)
        if what == "client" and clients is not None:
            have = conn.execute(f"SELECT COUNT(*) FROM client_accounts WHERE agency_id = ? AND id NOT IN ({_SAMPLE_IDS})",
                                (agency_id,)).fetchone()[0]   # the sample client never takes a place (2026-11-27)
            if have >= clients:
                raise Invalid(f"A new agency can have up to {clients} clients for now. Write to support to raise it.")
        if what == "contact" and contacts is not None:
            have = conn.execute(f"SELECT COUNT(*) FROM contacts WHERE agency_id = ? AND client_id NOT IN ({_SAMPLE_IDS})",
                                (agency_id,)).fetchone()[0]
            if have >= contacts:
                raise Invalid(f"A new agency can have up to {contacts} contacts for now. Write to support to raise it.")

    # ------------------------------------------------------------------ abuse reports from public pages
    def report_abuse(self, page_url: str, reason: str, *, details: str = "", email: str = "") -> int:
        """A visitor's report about a public page. Kept for the Solwise owner (admin command), never shown to the
        agency. The reporter's email is optional and used only to answer them."""
        url = (page_url or "").strip()
        if not re.fullmatch(r"https?://[^\s<>\"]{3,490}", url):
            raise Invalid("Paste the address of the page you are reporting.")
        if reason not in ABUSE_REASONS:
            raise Invalid("Pick what is wrong with the page.")
        address = _email(email)
        if address and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
            raise Invalid("That email does not look right. Leave it empty if you prefer.")
        path = "/" + url.split("://", 1)[1].split("/", 1)[1] if "/" in url.split("://", 1)[1] else "/"
        agency = self.agency_for_public_path(path)
        # review R8: keep no query and no private token (an appointment's manage link, an invoice's pay link)
        url = url.split("?", 1)[0].split("#", 1)[0]
        url = re.sub(r"(/b/m/|/pay/(?:[a-z]+/)?)[^/]+", lambda m: m.group(1) + "hidden", url)
        with self.transaction() as conn:
            return int(conn.execute(
                "INSERT INTO abuse_reports (page_url, agency_id, reason, details, email, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (url, agency, reason, (details or "").strip()[:1000], address[:254], self._now())).lastrowid)

    def abuse_reports(self, *, include_closed: bool = False) -> list[dict[str, Any]]:
        with self._reading() as conn:
            sql = "SELECT * FROM abuse_reports" + ("" if include_closed else " WHERE status = 'open'") + " ORDER BY id DESC"
            return [dict(r) for r in conn.execute(sql)]

    def close_abuse_report(self, report_id: int) -> None:
        with self.transaction() as conn:
            if conn.execute("UPDATE abuse_reports SET status = 'closed' WHERE id = ?", (report_id,)).rowcount == 0:
                raise NotFound()

    def _seed_agency(self, conn: sqlite3.Connection, agency_id: int) -> None:
        """Every new agency starts with the owner's 5-phase board as a template."""
        self._insert_template(conn, agency_id, templates.DEFAULT_NAME, templates.DEFAULT_BODY)

    def _admin(self, agency_id: int, action: str, fn: Callable[[sqlite3.Connection], tuple[T, int | None, str]]) -> T:
        """An admin-command change: ``fn`` returns (result, member id, summary) for the log row."""
        with self.transaction() as conn:
            if conn.execute("SELECT 1 FROM agencies WHERE id = ?", (agency_id,)).fetchone() is None:
                raise NotFound()
            result, target, summary = fn(conn)
            self._log(conn, agency_id=agency_id, client_id=None, batch_id=uuid.uuid4().hex, actor=ADMIN_ACTOR,
                      action=action, target_type="member", target_id=target, summary=summary)
            return result

    def add_member(self, agency_id: int, email: str, role: str) -> int:
        email = _email(email)
        if "@" not in email or role not in ROLE_ACTIONS:
            raise Invalid("A member needs an email and a role (owner, admin, staff or client).")

        def go(conn: sqlite3.Connection) -> tuple[int, int, str]:
            try:
                member_id = int(conn.execute("INSERT INTO members (agency_id, email, role, created_at) VALUES (?, ?, ?, ?)",
                                             (agency_id, email, role, self._now())).lastrowid)
            except sqlite3.IntegrityError:
                raise Invalid("That email is already a member.") from None
            return member_id, member_id, role
        return self._admin(agency_id, "member.add", go)

    def _member_row(self, conn: sqlite3.Connection, agency_id: int, email: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM members WHERE agency_id = ? AND email = ?", (agency_id, _email(email))).fetchone()
        if row is None:
            raise NotFound()
        return row

    def remove_member(self, agency_id: int, email: str) -> None:
        def go(conn: sqlite3.Connection) -> tuple[None, int, str]:
            row = self._member_row(conn, agency_id, email)
            owners = conn.execute("SELECT COUNT(*) FROM members WHERE agency_id = ? AND role = 'owner'", (agency_id,)).fetchone()[0]
            if row["role"] == "owner" and owners <= 1:
                raise Invalid("An agency must keep at least one owner. Add another owner first.")
            conn.execute("DELETE FROM members WHERE id = ?", (row["id"],))
            return None, row["id"], f"{row['role']} removed"
        self._admin(agency_id, "member.remove", go)

    def invite_client_user(self, actor: Actor, agency_id: int, client_id: int, email: str) -> None:
        """Let a client business's owner (or staff) use the phone app for this one client (owner and admin only). They sign
        in with this email; a later invite for another client adds that client too."""
        address = _email(email)
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address or ""):
            raise Invalid("That email does not look right.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            if p.is_agent or "member.manage" not in p.allowed:
                raise Forbidden("member.manage")
            self._client(conn, p, client_id)
            row = conn.execute("SELECT * FROM members WHERE agency_id = ? AND email = ?", (agency_id, address)).fetchone()
            if row is not None and row["role"] != "client":
                raise Invalid("That email already belongs to a member of your agency.")
            if row is None:
                member = int(conn.execute("INSERT INTO members (agency_id, email, role, all_clients, created_at) VALUES "
                                          "(?, ?, 'client', 0, ?)", (agency_id, address, self._now())).lastrowid)
            else:
                member = int(row["id"])
                conn.execute("UPDATE members SET all_clients = 0 WHERE id = ?", (member,))
            conn.execute("INSERT OR IGNORE INTO member_clients (member_id, client_id) VALUES (?, ?)", (member, client_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="member.manage",
                      target_type="member", target_id=member, summary="Phone app access given")
        self._run(actor, agency_id, "member.manage", client_id=client_id, apply=go)

    def limit_member(self, agency_id: int, email: str, client_ids: Iterable[int]) -> None:
        """Limit a staff (or client) member to these client accounts; an empty list means every client."""
        ids = sorted(set(int(c) for c in client_ids))

        def go(conn: sqlite3.Connection) -> tuple[None, int, str]:
            row = self._member_row(conn, agency_id, email)
            for cid in ids:
                if conn.execute("SELECT 1 FROM client_accounts WHERE id = ? AND agency_id = ?", (cid, agency_id)).fetchone() is None:
                    raise NotFound()
            conn.execute("DELETE FROM member_clients WHERE member_id = ?", (row["id"],))
            conn.executemany("INSERT INTO member_clients (member_id, client_id) VALUES (?, ?)", [(row["id"], c) for c in ids])
            conn.execute("UPDATE members SET all_clients = ? WHERE id = ?", (0 if ids else 1, row["id"]))
            return None, row["id"], f"limited to {len(ids)} clients" if ids else "every client"
        self._admin(agency_id, "member.limit", go)

    def memberships_for(self, user_id: str, email: str, email_confirmed: bool) -> list[dict[str, Any]]:
        """The agencies this signed-in user belongs to. A confirmed email claims rows the admin command added for it
        (one row per user per agency). Writes only when there is something to claim."""
        if not user_id:
            return []
        address = _email(email)
        with self._reading() as conn:
            claimable = email_confirmed and address and conn.execute(
                "SELECT 1 FROM members WHERE email = ? AND user_id = ''", (address,)).fetchone()
        if claimable:
            with self.transaction() as conn:
                rows = conn.execute("SELECT id, agency_id FROM members m WHERE email = ? AND user_id = '' AND NOT EXISTS "
                                    "(SELECT 1 FROM members o WHERE o.agency_id = m.agency_id AND o.user_id = ?)",
                                    (address, user_id)).fetchall()
                for row in rows:
                    conn.execute("UPDATE members SET user_id = ?, joined_at = ? WHERE id = ?", (user_id, self._now(), row["id"]))
                    self._log(conn, agency_id=row["agency_id"], client_id=None, batch_id=uuid.uuid4().hex,
                              actor=f"user:{user_id}", action="member.join", target_type="member", target_id=row["id"],
                              summary="Signed in for the first time")
        with self._reading() as conn:
            found = conn.execute("SELECT m.agency_id, a.name AS agency_name, m.role FROM members m JOIN agencies a "
                                 "ON a.id = m.agency_id WHERE m.user_id = ? ORDER BY m.agency_id", (user_id,)).fetchall()
        return [dict(r) for r in found]

    def agencies_and_people(self) -> list[tuple[str, tuple[str, ...]]]:
        """Every agency as "agency:<id>" with the user ids of its own people (not its clients)."""
        with self._reading() as conn:
            rows = conn.execute("SELECT agency_id, user_id FROM members WHERE role <> 'client' AND user_id <> '' ORDER BY agency_id, id").fetchall()
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(f"agency:{r['agency_id']}", []).append(r["user_id"])
        return [(a, tuple(p)) for a, p in out.items()]

    def same_business(self, user_id: str) -> tuple[str, ...]:
        """Who else sends for this person's agency: the other members' user ids, then "agency:<id>". An agency's clients are other
        businesses, so they are never among them (2026-12-23, for opt outs in Leads)."""
        if not user_id:
            return ()
        with self._reading() as conn:
            agencies = [r[0] for r in conn.execute("SELECT agency_id FROM members WHERE user_id = ? AND role <> 'client'", (user_id,))]
            others = [r[0] for a in agencies for r in conn.execute("SELECT user_id FROM members WHERE agency_id = ? AND role <> 'client' AND "
                                                                   "user_id NOT IN ('', ?)", (a, user_id))]
        return (*dict.fromkeys(others), *(f"agency:{a}" for a in agencies))

    # ------------------------------------------------------------------ agency messaging settings (admin command)
    _MESSAGING_SECRET = ("twilio_token", "aws_key_id", "aws_secret")
    _MESSAGING_FIELDS = {"twilio_sid": "twilio_sid", "twilio_token": "twilio_token", "aws_key": "aws_key_id",
                         "aws_secret": "aws_secret", "bucket": "inbound_bucket", "sender_domain": "sender_domain",
                         "aws_account": "aws_account_id", "sender_email": "sender_email",
                         "primary_profile": "primary_profile_sid",   # 2026-11-23: the agency's own Trust Hub profile (BU...)
                         "alert_phone": "alert_phone", "alert_from": "alert_from",
                         "alert_push": "alert_push"}   # 2026-12-11: hand-over texts

    def set_agency_messaging(self, agency_id: int, sealer: Any, **values: str) -> None:
        """Twilio and AWS settings for one agency; tokens and keys are stored sealed."""
        cols = {self._MESSAGING_FIELDS[k]: v.strip() for k, v in values.items() if k in self._MESSAGING_FIELDS}
        cols = {k: sealer.seal(v) if k in self._MESSAGING_SECRET else v for k, v in cols.items()}

        def go(conn: sqlite3.Connection) -> tuple[None, None, str]:
            conn.execute("INSERT INTO agency_messaging (agency_id, updated_at) VALUES (?, ?) ON CONFLICT(agency_id) DO NOTHING",
                         (agency_id, self._now()))
            if cols:
                conn.execute(f"UPDATE agency_messaging SET {', '.join(f'{k} = ?' for k in cols)}, updated_at = ? "
                             "WHERE agency_id = ?", (*cols.values(), self._now(), agency_id))
            return None, None, "messaging settings changed: " + ", ".join(sorted(cols)) if cols else "messaging settings"
        self._admin(agency_id, "messaging.setup", go)

    def agency_messaging(self, agency_id: int, sealer: Any) -> dict[str, str]:
        """The agency's settings with secrets opened (for the messaging providers only; never shown)."""
        with self._reading() as conn:
            row = conn.execute("SELECT * FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()
        if row is None:
            return {}
        return {k: sealer.open(row[k]) if k in self._MESSAGING_SECRET else row[k] for k in row.keys()}

    def agency_messaging_masked(self, agency_id: int, sealer: Any) -> dict[str, str]:
        opened = self.agency_messaging(agency_id, sealer)
        return {k: ("set" if v else "") if k in self._MESSAGING_SECRET else v for k, v in opened.items()
                if k not in ("agency_id",)}   # secrets: only whether one is stored, never any of its characters

    # ------------------------------------------------------------------ client accounts
    def visible_clients(self, actor: Actor, agency_id: int, *, include_archived: bool = False) -> list[dict[str, Any]]:
        now = self._now()

        def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
            rows = conn.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM contacts k WHERE k.client_id = c.id AND k.archived_at = '') AS contact_count, "
                "(SELECT COUNT(*) FROM checklist_items i WHERE i.client_id = c.id AND i.phase = c.phase AND i.done_at = '') "
                "AS open_items FROM client_accounts c WHERE c.agency_id = ? ORDER BY lower(c.name), c.id", (agency_id,)).fetchall()
            out = []
            for r in rows:
                if (p.clients is not None and r["id"] not in p.clients) or (r["archived_at"] and not include_archived):
                    continue
                d = dict(r)
                d["days_in_phase"] = _days_between(r["phase_started_at"], now)
                d["phase_label"] = phases.LABELS[r["phase"]]
                out.append(d)
            return out
        return self._read(actor, agency_id, go)

    def create_client(self, actor: Actor, agency_id: int, *, name: str, website: str = "", phone: str = "",
                      address: str = "", timezone: str = "America/Los_Angeles", phase: str = "prospect",
                      template_id: int | None = None, room: tuple[int, str] | None = None) -> int:
        """``room`` (agency tiers, 2026-11-27): (most active clients, the refusal) from the agency's plan."""
        name = (name or "").strip()
        if not name:
            raise Invalid("A client needs a name.")
        if phase not in phases.ALL:
            raise Invalid("Pick one of the phases.")
        timezone = _timezone(timezone)

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            self._check_room(conn, agency_id, "client")
            if room is not None and self._active_clients(conn, agency_id) >= room[0]:
                raise Invalid(room[1])
            now = self._now()
            cid = int(conn.execute(
                "INSERT INTO client_accounts (agency_id, name, website, phone, address, timezone, phase, phase_started_at, "
                "created_at, updated_at, slug) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (agency_id, name, website.strip(), phone.strip(), address.strip(), timezone,
                 phase, now, now, now, unique_slug(conn, name))).lastrowid)
            self._log(conn, agency_id=agency_id, client_id=cid, batch_id=batch, actor=str(actor), action="client.create",
                      target_type="client", target_id=cid, summary=name)
            if p.is_agent and p.clients is not None:   # a client-limited agent can see what it made
                conn.execute("INSERT INTO agent_clients (agent_id, client_id) VALUES (?, ?)", (int(p.actor.id), cid))
            if template_id is not None:
                self._apply_template(conn, batch, p, cid, template_id)
            return cid
        return self._run(actor, agency_id, "client.create", payload={"name": name}, apply=go)

    def set_client_slug(self, actor: Actor, agency_id: int, client_id: int, slug: str) -> str:
        """The client's public link name (booking and form pages): 3 to 40 letters, digits and dashes, unique."""
        clean = slugify(slug)
        if len(clean) < 3:
            raise Invalid("A link name needs at least 3 letters or digits.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> str:
            self._client(conn, p, client_id)
            if conn.execute("SELECT 1 FROM client_accounts WHERE slug = ? AND id <> ?", (clean, client_id)).fetchone():
                raise Invalid("That link name is taken. Try another.")
            conn.execute("UPDATE client_accounts SET slug = ?, updated_at = ? WHERE id = ?", (clean, self._now(), client_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="client.update", target_type="client", target_id=client_id, summary=f"Link name {clean}")
            return clean
        return self._run(actor, agency_id, "client.update", client_id=client_id, apply=go)

    def get_client(self, actor: Actor, agency_id: int, client_id: int) -> dict[str, Any]:
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
            d = dict(self._client(conn, p, client_id))
            d["phase_label"] = phases.LABELS[d["phase"]]
            d["days_in_phase"] = _days_between(d["phase_started_at"], self._now())
            return d
        return self._read(actor, agency_id, go)

    def update_client(self, actor: Actor, agency_id: int, client_id: int, **fields: str) -> None:
        unknown = set(fields) - set(_CLIENT_FIELDS)
        if unknown:
            raise Invalid("Those details cannot be changed here.")
        clean = {k: (v or "").strip() for k, v in fields.items()}
        if "name" in clean and not clean["name"]:
            raise Invalid("A client needs a name.")
        if "timezone" in clean:
            clean["timezone"] = _timezone(clean["timezone"])

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = self._client(conn, p, client_id)
            changes = {k: [row[k], v] for k, v in clean.items() if row[k] != v}
            if not changes:
                return
            sets = ", ".join(f"{k} = ?" for k in changes)
            conn.execute(f"UPDATE client_accounts SET {sets}, updated_at = ? WHERE id = ?",
                         (*[v[1] for v in changes.values()], self._now(), client_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="client.update",
                      target_type="client", target_id=client_id, summary="Details changed", changes=changes)
        self._run(actor, agency_id, "client.update", client_id=client_id, apply=go)

    def set_phase(self, actor: Actor, agency_id: int, client_id: int, phase: str) -> None:
        if phase not in phases.ALL:
            raise Invalid("Pick one of the phases.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = self._client(conn, p, client_id)
            if row["phase"] == phase:
                return
            now = self._now()
            conn.execute("UPDATE client_accounts SET phase = ?, phase_started_at = ?, updated_at = ? WHERE id = ?",
                         (phase, now, now, client_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="client.set_phase", target_type="client", target_id=client_id,
                      summary=f"{phases.LABELS[row['phase']]} to {phases.LABELS[phase]}", changes={"phase": [row["phase"], phase]})
        self._run(actor, agency_id, "client.set_phase", client_id=client_id, payload={"phase": phase}, apply=go)

    def archive_client(self, actor: Actor, agency_id: int, client_id: int, *, archived: bool = True,
                       room: tuple[int, str] | None = None) -> None:
        """``room`` as in ``create_client``: restoring an archived client needs a free place (review I3, 2026-11-27)."""
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = self._client(conn, p, client_id)
            if not archived and row["archived_at"] and room is not None and self._active_clients(conn, agency_id) >= room[0]:
                raise Invalid(room[1])
            conn.execute("UPDATE client_accounts SET archived_at = ?, updated_at = ? WHERE id = ?",
                         (self._now() if archived else "", self._now(), client_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="client.archive", target_type="client", target_id=client_id,
                      summary="Archived" if archived else "Restored")
        self._run(actor, agency_id, "client.archive", client_id=client_id, payload={"archived": archived}, apply=go)

    def delete_client(self, actor: Actor, agency_id: int, client_id: int, confirm_name: str) -> None:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = self._client(conn, p, client_id)
            if confirm_name != row["name"]:
                raise Invalid("Type the client's name exactly to delete it.")
            contact_ids = [r[0] for r in conn.execute("SELECT id FROM contacts WHERE client_id = ?", (client_id,))]
            self._blank_contact_activity(conn, contact_ids)
            conn.execute("UPDATE activity SET summary = 'Client deleted', changes = NULL WHERE client_id = ?", (client_id,))
            conn.execute("UPDATE approvals SET status = 'expired', payload = '{}', note = 'The client was deleted' "
                         "WHERE client_id = ? AND agency_id = ?", (client_id, agency_id))
            conn.execute("DELETE FROM client_accounts WHERE id = ?", (client_id,))   # cascades to everything under it
            self._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor), action="client.delete",
                      target_type="client", target_id=client_id, summary=f"Deleted a client and {len(contact_ids)} contacts")
        self._run(actor, agency_id, "client.delete", client_id=client_id, apply=go)
        self._checkpoint()

    def _close_requests_naming(self, conn: sqlite3.Connection, agency_id: int, client_id: int, contact_id: int,
                               email: str, phone: str) -> None:
        """Pending agent requests that name a contact being deleted are closed and emptied, so the details go too."""
        for req in conn.execute("SELECT id, payload FROM approvals WHERE agency_id = ? AND client_id = ? AND status = 'pending'",
                                (agency_id, client_id)).fetchall():
            payload = json.loads(req["payload"])
            if payload.get("contact_id") == contact_id:   # a request about this one person: closed and emptied
                conn.execute("UPDATE approvals SET status = 'expired', payload = '{}', decided_at = ?, "
                             "note = 'The contact it named was deleted' WHERE id = ?", (self._now(), req["id"]))
                continue
            ids = payload.get("contact_ids", [])
            records = payload.get("records", [])
            kept = [r for r in records if not ((email and r.get("email") == email) or (phone and r.get("phone") == phone))]
            if contact_id in ids or len(kept) != len(records):   # a bulk change or import: only this person is taken out
                payload["contact_ids"] = [i for i in ids if i != contact_id] if "contact_ids" in payload else ids
                if "records" in payload:
                    payload["records"] = kept
                conn.execute("UPDATE approvals SET payload = ? WHERE id = ?", (json.dumps(payload), req["id"]))

    def _blank_contact_activity(self, conn: sqlite3.Connection, contact_ids: list[int]) -> None:
        for cid in contact_ids:
            conn.execute("UPDATE activity SET summary = 'Contact deleted', changes = NULL "
                         "WHERE target_type = 'contact' AND target_id = ?", (cid,))

    # ------------------------------------------------------------------ checklist
    def checklist(self, actor: Actor, agency_id: int, client_id: int) -> dict[str, list[dict[str, Any]]]:
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, list[dict[str, Any]]]:
            groups: dict[str, list[dict[str, Any]]] = {ph: [] for ph in phases.WORKING}
            for r in conn.execute("SELECT * FROM checklist_items WHERE client_id = ? ORDER BY position, id", (client_id,)):
                groups[r["phase"]].append(dict(r))
            return groups
        return self._read(actor, agency_id, go, client_id=client_id)

    def add_checklist_item(self, actor: Actor, agency_id: int, client_id: int, *, phase: str, title: str,
                           tool: str = "") -> int:
        if phase not in phases.WORKING or not (title or "").strip():
            raise Invalid("A checklist item needs a working phase and a title.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            return self._insert_item(conn, batch, actor, agency_id, client_id, phase, title.strip(), tool.strip())
        return self._run(actor, agency_id, "checklist.update", client_id=client_id, apply=go)

    def _insert_item(self, conn: sqlite3.Connection, batch: str, actor: Actor | str, agency_id: int, client_id: int,
                     phase: str, title: str, tool: str) -> int:
        position = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM checklist_items WHERE client_id = ? AND phase = ?",
                                (client_id, phase)).fetchone()[0]
        item = int(conn.execute("INSERT INTO checklist_items (agency_id, client_id, phase, position, title, tool) "
                                "VALUES (?, ?, ?, ?, ?, ?)", (agency_id, client_id, phase, position, title, tool)).lastrowid)
        self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="checklist.update",
                  target_type="checklist_item", target_id=item, summary=f"Added: {title}")
        return item

    def set_item_done(self, actor: Actor, agency_id: int, client_id: int, item_id: int, done: bool) -> None:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = conn.execute("SELECT * FROM checklist_items WHERE id = ? AND client_id = ?", (item_id, client_id)).fetchone()
            if row is None:
                raise NotFound()
            conn.execute("UPDATE checklist_items SET done_at = ?, done_by = ? WHERE id = ?",
                         (self._now() if done else "", str(actor) if done else "", item_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="checklist.update", target_type="checklist_item", target_id=item_id,
                      summary=("Done: " if done else "Not done: ") + row["title"])
        self._run(actor, agency_id, "checklist.update", client_id=client_id, apply=go)

    # ------------------------------------------------------------------ activity
    def activity(self, actor: Actor, agency_id: int, *, client_id: int | None = None, actor_filter: str | None = None,
                 action: str | None = None, target: tuple[str, int] | None = None, limit: int = 100) -> list[dict[str, Any]]:
        def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
            if "activity.read" not in p.allowed:
                raise Forbidden("activity.read")
            sql, args = "SELECT * FROM activity WHERE agency_id = ?", [agency_id]
            if client_id is not None:
                sql, args = sql + " AND client_id = ?", [*args, client_id]
            if p.clients is not None or p.role in ("staff", "agent"):
                visible = p.clients if p.clients is not None else {
                    r[0] for r in conn.execute("SELECT id FROM client_accounts WHERE agency_id = ?", (agency_id,))}
                marks = ",".join("?" * len(visible)) or "NULL"
                sql, args = sql + f" AND client_id IN ({marks})", [*args, *visible]
            if actor_filter:
                sql, args = sql + " AND actor = ?", [*args, actor_filter]
            if action:
                sql, args = sql + " AND action = ?", [*args, action]
            if target:
                sql, args = sql + " AND target_type = ? AND target_id = ?", [*args, *target]
            rows = conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, max(1, min(int(limit), MAX_ACTIVITY)))).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["changes"] = json.loads(d["changes"]) if d["changes"] else None
                out.append(d)
            return out
        return self._read(actor, agency_id, go, client_id=client_id)

    def activity_people(self, actor: Actor, agency_id: int) -> dict[str, Any]:
        """Names for the activity page: who each actor is (members by email, agents by name) and the actions on record,
        for the filters. Needs ``activity.read``."""
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
            if "activity.read" not in p.allowed:
                raise Forbidden("activity.read")
            names = {ADMIN_ACTOR: "Solwise admin"}
            for r in conn.execute("SELECT user_id, email FROM members WHERE agency_id = ? AND user_id <> ''", (agency_id,)):
                names[f"user:{r['user_id']}"] = r["email"]
            for r in conn.execute("SELECT id, name FROM agents WHERE agency_id = ?", (agency_id,)):
                names[f"agent:{r['id']}"] = f"{r['name']} (agent)"
            for r in conn.execute("SELECT DISTINCT actor FROM activity WHERE agency_id = ? AND actor LIKE 'system:%'",
                                  (agency_id,)):
                names[r[0]] = "Automatic (" + r[0].split(":", 1)[1] + ")"
            actions = sorted(r[0] for r in conn.execute("SELECT DISTINCT action FROM activity WHERE agency_id = ?",
                                                        (agency_id,)))
            return {"names": names, "actions": actions}
        return self._read(actor, agency_id, go)

    # ------------------------------------------------------------------ contacts
    def _contact(self, conn: sqlite3.Connection, client_id: int, contact_id: int) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM contacts WHERE id = ? AND client_id = ?", (contact_id, client_id)).fetchone()
        if row is None:
            raise NotFound()
        return row

    def _clean_contact(self, fields: dict[str, str]) -> dict[str, Any]:
        unknown = set(fields) - set(_CONTACT_FIELDS)
        if unknown:
            raise Invalid("Those details cannot be changed here.")
        clean: dict[str, Any] = {k: (v or "").strip() for k, v in fields.items()}
        if "email" in clean:
            clean["email"] = normalize.email(clean["email"])
        if "phone" in clean:
            number, ok = normalize.phone(clean["phone"])
            clean["phone"], clean["phone_ok"] = number, int(ok)
        return clean

    def _check_unique(self, conn: sqlite3.Connection, client_id: int, clean: dict[str, Any], skip: int | None = None) -> None:
        if clean.get("email"):
            row = conn.execute("SELECT id FROM contacts WHERE client_id = ? AND email = ? AND id IS NOT ?",
                               (client_id, clean["email"], skip)).fetchone()
            if row:
                raise Invalid("A contact with this email already exists.", existing_id=row[0])
        if clean.get("phone") and clean.get("phone_ok"):
            row = conn.execute("SELECT id FROM contacts WHERE client_id = ? AND phone = ? AND phone_ok = 1 AND id IS NOT ?",
                               (client_id, clean["phone"], skip)).fetchone()
            if row:
                raise Invalid("A contact with this phone number already exists.", existing_id=row[0])

    def _insert_contact(self, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int,
                        clean: dict[str, Any], source: str, action: str = "contact.create") -> int:
        if not any(clean.get(k) for k in _CONTACT_FIELDS):
            raise Invalid("A contact needs a name, a company, an email or a phone number.")
        self._check_unique(conn, client_id, clean)
        if getattr(actor, "kind", "") in ("user", "agent"):
            # a member's or agent's add or import counts against a new agency's limit; a customer who writes, calls,
            # books or fills a form is never turned away (their message must not be lost)
            self._check_room(conn, agency_id, "contact")
        now = self._now()
        cols = {"first_name": "", "last_name": "", "company": "", "email": "", "phone": "", "phone_ok": 1, **clean}
        cid = int(conn.execute(
            "INSERT INTO contacts (agency_id, client_id, first_name, last_name, company, email, phone, phone_ok, source, "
            "created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (agency_id, client_id, cols["first_name"], cols["last_name"], cols["company"], cols["email"], cols["phone"],
             cols["phone_ok"], source, str(actor), now, now)).lastrowid)
        self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action=action,
                  target_type="contact", target_id=cid, summary=f"Added ({source})")
        return cid

    def create_contact(self, actor: Actor, agency_id: int, client_id: int, *, first_name: str = "", last_name: str = "",
                       company: str = "", email: str = "", phone: str = "", source: str = "manual") -> int:
        clean = self._clean_contact({"first_name": first_name, "last_name": last_name, "company": company,
                                     "email": email, "phone": phone})

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            return self._insert_contact(conn, batch, actor, agency_id, client_id, clean, source or "manual")
        return self._run(actor, agency_id, "contact.create", client_id=client_id, apply=go)

    def update_contact(self, actor: Actor, agency_id: int, client_id: int, contact_id: int, **fields: str) -> None:
        clean = self._clean_contact(fields)

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            self._update_contact(conn, batch, actor, agency_id, client_id, contact_id, clean)
        self._run(actor, agency_id, "contact.update", client_id=client_id, apply=go)

    def _update_contact(self, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int,
                        contact_id: int, clean: dict[str, Any], action: str = "contact.update") -> bool:
        row = self._contact(conn, client_id, contact_id)
        changes = {k: [row[k], v] for k, v in clean.items() if k != "phone_ok" and row[k] != v}
        if not changes:
            return False
        merged = {k: row[k] for k in _CONTACT_FIELDS} | {k: clean[k] for k in changes}
        if not any(merged.values()):
            raise Invalid("A contact needs a name, a company, an email or a phone number.")
        self._check_unique(conn, client_id, {k: clean[k] for k in clean if k in changes or k == "phone_ok"}, skip=contact_id)
        sets = {k: clean[k] for k in changes}
        if "phone" in sets:
            sets["phone_ok"] = clean["phone_ok"]
        conn.execute(f"UPDATE contacts SET {', '.join(f'{k} = ?' for k in sets)}, updated_at = ? WHERE id = ?",
                     (*sets.values(), self._now(), contact_id))
        self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action=action,
                  target_type="contact", target_id=contact_id, summary="Details changed", changes=changes)
        return True

    def get_contact(self, actor: Actor, agency_id: int, client_id: int, contact_id: int) -> dict[str, Any]:
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
            d = dict(self._contact(conn, client_id, contact_id))
            d["tags"] = [dict(r) for r in conn.execute(
                "SELECT t.id, t.name, t.color FROM contact_tags ct JOIN tags t ON t.id = ct.tag_id WHERE ct.contact_id = ? "
                "ORDER BY lower(t.name)", (contact_id,))]
            d["fields"] = [dict(r) for r in conn.execute(
                "SELECT f.id, f.key, f.label, f.type, v.value FROM custom_fields f JOIN field_values v ON v.field_id = f.id "
                "WHERE v.contact_id = ? ORDER BY f.position, f.id", (contact_id,))]
            d["notes"] = [dict(r) for r in conn.execute("SELECT * FROM notes WHERE contact_id = ? ORDER BY id DESC", (contact_id,))]
            d.update(self._consent_view(conn, contact_id))
            return d
        return self._read(actor, agency_id, go, client_id=client_id)

    def _consent_view(self, conn: sqlite3.Connection, contact_id: int) -> dict[str, Any]:
        history = [dict(r) for r in conn.execute("SELECT * FROM consents WHERE contact_id = ? ORDER BY id DESC", (contact_id,))]
        current = {channel: "unknown" for channel in CHANNELS}
        for row in reversed(history):   # oldest first, so the latest row per channel wins
            current[row["channel"]] = row["status"]
        return {"consent": current, "consent_history": history}

    def archive_contact(self, actor: Actor, agency_id: int, client_id: int, contact_id: int, *, archived: bool = True) -> None:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            self._contact(conn, client_id, contact_id)
            conn.execute("UPDATE contacts SET archived_at = ?, updated_at = ? WHERE id = ?",
                         (self._now() if archived else "", self._now(), contact_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="contact.archive", target_type="contact", target_id=contact_id,
                      summary="Archived" if archived else "Restored")
        self._run(actor, agency_id, "contact.archive", client_id=client_id, apply=go)

    def delete_contact(self, actor: Actor, agency_id: int, client_id: int, contact_id: int) -> None:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = self._contact(conn, client_id, contact_id)
            self._close_requests_naming(conn, agency_id, client_id, contact_id, row["email"], row["phone"])
            self._blank_contact_activity(conn, [contact_id])
            for hook in CONTACT_DELETE_HOOKS:   # messaging (project 2): provider deletions, rows naming the contact
                hook(conn, agency_id, client_id, row, self._now())
            conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))   # tags, values, notes, consents cascade
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="contact.delete", target_type="contact", target_id=contact_id, summary="Contact deleted")
        self._run(actor, agency_id, "contact.delete", client_id=client_id, apply=go)
        self._checkpoint()

    def list_contacts(self, actor: Actor, agency_id: int, client_id: int, *, q: str = "", tag_id: int | None = None,
                      consent: tuple[str, str] | None = None, include_archived: bool = False,
                      page: int = 1) -> tuple[list[dict[str, Any]], int]:
        """One page (50) of a client's contacts and the total. ``consent`` is (channel, status)."""
        def go(conn: sqlite3.Connection, p: Principal) -> tuple[list[dict[str, Any]], int]:
            where, args = ["c.client_id = ?"], [client_id]
            if not include_archived:
                where.append("c.archived_at = ''")
            text = (q or "").strip().lower()
            if text:
                like = "%" + text.replace("%", "").replace("_", "") + "%"
                parts = ["lower(c.first_name || ' ' || c.last_name) LIKE ?", "lower(c.company) LIKE ?", "c.email LIKE ?"]
                args += [like, like, like]
                found = normalize.digits(text)
                if len(found) >= 3:
                    parts.append(_PHONE_DIGITS_SQL + " LIKE ?")
                    args.append("%" + found + "%")
                where.append("(" + " OR ".join(parts) + ")")
            if tag_id is not None:
                where.append("EXISTS (SELECT 1 FROM contact_tags ct WHERE ct.contact_id = c.id AND ct.tag_id = ?)")
                args.append(tag_id)
            if consent is not None:
                where.append("COALESCE((SELECT k.status FROM consents k WHERE k.contact_id = c.id AND k.channel = ? "
                             "ORDER BY k.id DESC LIMIT 1), 'unknown') = ?")
                args += list(consent)
            sql = " WHERE " + " AND ".join(where)
            total = conn.execute("SELECT COUNT(*) FROM contacts c" + sql, args).fetchone()[0]
            offset = (max(1, min(int(page), MAX_PAGE)) - 1) * PAGE_SIZE   # a huge page number is an empty page, not a crash
            rows = conn.execute("SELECT c.* FROM contacts c" + sql + " ORDER BY lower(c.first_name), lower(c.last_name), c.id "
                                "LIMIT ? OFFSET ?", (*args, PAGE_SIZE, offset)).fetchall()
            return [dict(r) for r in rows], total
        return self._read(actor, agency_id, go, client_id=client_id)

    def bulk_update(self, actor: Actor, agency_id: int, client_id: int, contact_ids: Iterable[int], *,
                    add_tags: Iterable[int] = (), remove_tags: Iterable[int] = (), archive: bool = False) -> int:
        ids = sorted(set(int(i) for i in contact_ids))
        add, remove = sorted(set(int(t) for t in add_tags)), sorted(set(int(t) for t in remove_tags))
        payload = {"contact_ids": ids, "add_tags": add, "remove_tags": remove, "archive": archive}

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            return self._bulk(conn, batch, actor, agency_id, client_id, ids, add, remove, archive, skip_missing=False)
        return self._run(actor, agency_id, "contact.bulk_update", client_id=client_id, count=len(ids), payload=payload, apply=go)

    def _bulk(self, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int, ids: list[int],
              add: list[int], remove: list[int], archive: bool, *, skip_missing: bool) -> int:
        for tag in add + remove:
            if conn.execute("SELECT 1 FROM tags WHERE id = ? AND client_id = ?", (tag, client_id)).fetchone() is None:
                raise NotFound()
        done = 0
        for cid in ids:
            row = conn.execute("SELECT archived_at FROM contacts WHERE id = ? AND client_id = ?", (cid, client_id)).fetchone()
            if row is None or (skip_missing and row["archived_at"]):
                if skip_missing:
                    continue
                raise NotFound()
            conn.executemany("INSERT OR IGNORE INTO contact_tags (contact_id, tag_id) VALUES (?, ?)", [(cid, t) for t in add])
            conn.executemany("DELETE FROM contact_tags WHERE contact_id = ? AND tag_id = ?", [(cid, t) for t in remove])
            if archive:
                conn.execute("UPDATE contacts SET archived_at = ?, updated_at = ? WHERE id = ?", (self._now(), self._now(), cid))
            bits = [f"+{len(add)} tags" if add else "", f"-{len(remove)} tags" if remove else "", "archived" if archive else ""]
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="contact.bulk_update", target_type="contact", target_id=cid,
                      summary=", ".join(b for b in bits if b) or "No change")
            done += 1
        return done

    # ------------------------------------------------------------------ tags
    def list_tags(self, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
        return self._read(actor, agency_id, lambda conn, p: [dict(r) for r in conn.execute(
            "SELECT t.*, (SELECT COUNT(*) FROM contact_tags ct WHERE ct.tag_id = t.id) AS uses FROM tags t "
            "WHERE t.client_id = ? ORDER BY lower(t.name)", (client_id,))], client_id=client_id)

    def create_tag(self, actor: Actor, agency_id: int, client_id: int, *, name: str, color: str = "") -> int:
        name = (name or "").strip()
        if not name:
            raise Invalid("A tag needs a name.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            return self._insert_tag(conn, batch, actor, agency_id, client_id, name, (color or "").strip())
        return self._run(actor, agency_id, "tag.create", client_id=client_id, apply=go)

    def _insert_tag(self, conn: sqlite3.Connection, batch: str, actor: Actor | str, agency_id: int, client_id: int,
                    name: str, color: str = "") -> int:
        if conn.execute("SELECT 1 FROM tags WHERE client_id = ? AND lower(name) = lower(?)", (client_id, name)).fetchone():
            raise Invalid("That tag already exists.")
        tag = int(conn.execute("INSERT INTO tags (agency_id, client_id, name, color) VALUES (?, ?, ?, ?)",
                               (agency_id, client_id, name, color)).lastrowid)
        self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="tag.create",
                  target_type="tag", target_id=tag, summary=name)
        return tag

    def update_tag(self, actor: Actor, agency_id: int, client_id: int, tag_id: int, *, name: str, color: str = "") -> None:
        name = (name or "").strip()
        if not name:
            raise Invalid("A tag needs a name.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = conn.execute("SELECT * FROM tags WHERE id = ? AND client_id = ?", (tag_id, client_id)).fetchone()
            if row is None:
                raise NotFound()
            if conn.execute("SELECT 1 FROM tags WHERE client_id = ? AND lower(name) = lower(?) AND id <> ?",
                            (client_id, name, tag_id)).fetchone():
                raise Invalid("That tag already exists.")
            conn.execute("UPDATE tags SET name = ?, color = ? WHERE id = ?", (name, (color or "").strip(), tag_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="tag.update",
                      target_type="tag", target_id=tag_id, summary=name, changes={"name": [row["name"], name]})
        self._run(actor, agency_id, "tag.update", client_id=client_id, apply=go)

    def delete_tag(self, actor: Actor, agency_id: int, client_id: int, tag_id: int) -> None:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = conn.execute("SELECT * FROM tags WHERE id = ? AND client_id = ?", (tag_id, client_id)).fetchone()
            if row is None:
                raise NotFound()
            conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="tag.delete",
                      target_type="tag", target_id=tag_id, summary=row["name"])
        self._run(actor, agency_id, "tag.delete", client_id=client_id, apply=go)

    def set_contact_tags(self, actor: Actor, agency_id: int, client_id: int, contact_id: int, tag_ids: Iterable[int]) -> None:
        wanted = sorted(set(int(t) for t in tag_ids))

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            self._contact(conn, client_id, contact_id)
            for tag in wanted:
                if conn.execute("SELECT 1 FROM tags WHERE id = ? AND client_id = ?", (tag, client_id)).fetchone() is None:
                    raise NotFound()
            have = sorted(r[0] for r in conn.execute("SELECT tag_id FROM contact_tags WHERE contact_id = ?", (contact_id,)))
            if have == wanted:
                return
            conn.execute("DELETE FROM contact_tags WHERE contact_id = ?", (contact_id,))
            conn.executemany("INSERT INTO contact_tags (contact_id, tag_id) VALUES (?, ?)", [(contact_id, t) for t in wanted])
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="tag.assign",
                      target_type="contact", target_id=contact_id, summary="Tags changed", changes={"tags": [have, wanted]})
        self._run(actor, agency_id, "tag.assign", client_id=client_id, apply=go)

    # ------------------------------------------------------------------ custom fields
    def list_fields(self, actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
        def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
            rows = [dict(r) for r in conn.execute("SELECT * FROM custom_fields WHERE client_id = ? ORDER BY position, id",
                                                  (client_id,))]
            for r in rows:
                r["choices"] = json.loads(r["choices"])
            return rows
        return self._read(actor, agency_id, go, client_id=client_id)

    def create_field(self, actor: Actor, agency_id: int, client_id: int, *, key: str, label: str, type: str,
                     choices: Iterable[str] = ()) -> int:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            return self._insert_field(conn, batch, actor, agency_id, client_id, key, label, type, list(choices))
        return self._run(actor, agency_id, "field.create", client_id=client_id, apply=go)

    def _insert_field(self, conn: sqlite3.Connection, batch: str, actor: Actor | str, agency_id: int, client_id: int,
                      key: str, label: str, type: str, choices: list[str]) -> int:
        key = field_key(key or label)
        label = (label or "").strip()
        clean_choices = [c.strip() for c in choices if c and c.strip()]
        if not key or not label or type not in FIELD_TYPES or (type == "choice" and not clean_choices):
            raise Invalid("A field needs a label and a type (a choice field also needs its choices).")
        if conn.execute("SELECT 1 FROM custom_fields WHERE client_id = ? AND key = ?", (client_id, key)).fetchone():
            raise Invalid("A field with that name already exists.")
        position = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM custom_fields WHERE client_id = ?",
                                (client_id,)).fetchone()[0]
        field = int(conn.execute(
            "INSERT INTO custom_fields (agency_id, client_id, key, label, type, choices, position) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (agency_id, client_id, key, label, type, json.dumps(clean_choices), position)).lastrowid)
        self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="field.create",
                  target_type="field", target_id=field, summary=label)
        return field

    def update_field(self, actor: Actor, agency_id: int, client_id: int, field_id: int, *, label: str,
                     choices: Iterable[str] = ()) -> None:
        label = (label or "").strip()
        if not label:
            raise Invalid("A field needs a label.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = conn.execute("SELECT * FROM custom_fields WHERE id = ? AND client_id = ?", (field_id, client_id)).fetchone()
            if row is None:
                raise NotFound()
            new_choices = [c.strip() for c in choices if c and c.strip()] if row["type"] == "choice" else []
            if row["type"] == "choice" and not new_choices:
                raise Invalid("A choice field needs its choices.")
            conn.execute("UPDATE custom_fields SET label = ?, choices = ? WHERE id = ?", (label, json.dumps(new_choices), field_id))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="field.update",
                      target_type="field", target_id=field_id, summary=label)
        self._run(actor, agency_id, "field.update", client_id=client_id, apply=go)

    def delete_field(self, actor: Actor, agency_id: int, client_id: int, field_id: int) -> None:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            row = conn.execute("SELECT * FROM custom_fields WHERE id = ? AND client_id = ?", (field_id, client_id)).fetchone()
            if row is None:
                raise NotFound()
            conn.execute("DELETE FROM custom_fields WHERE id = ?", (field_id,))
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="field.delete",
                      target_type="field", target_id=field_id, summary=row["label"])
        self._run(actor, agency_id, "field.delete", client_id=client_id, apply=go)

    def set_field_value(self, actor: Actor, agency_id: int, client_id: int, contact_id: int, field_id: int, value: str) -> None:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            self._contact(conn, client_id, contact_id)
            self._write_value(conn, batch, actor, agency_id, client_id, contact_id, field_id, value)
        self._run(actor, agency_id, "field.set_value", client_id=client_id, apply=go)

    def _write_value(self, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int,
                     contact_id: int, field_id: int, value: str) -> None:
        field = conn.execute("SELECT * FROM custom_fields WHERE id = ? AND client_id = ?", (field_id, client_id)).fetchone()
        if field is None:
            raise NotFound()
        text = check_value(field, value)
        old = conn.execute("SELECT value FROM field_values WHERE contact_id = ? AND field_id = ?", (contact_id, field_id)).fetchone()
        old_text = old[0] if old else ""
        if old_text == text:
            return
        if text:
            conn.execute("INSERT INTO field_values (contact_id, field_id, value) VALUES (?, ?, ?) "
                         "ON CONFLICT(contact_id, field_id) DO UPDATE SET value = excluded.value", (contact_id, field_id, text))
        else:
            conn.execute("DELETE FROM field_values WHERE contact_id = ? AND field_id = ?", (contact_id, field_id))
        self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="field.set_value",
                  target_type="contact", target_id=contact_id, summary=field["label"], changes={field["key"]: [old_text, text]})

    # ------------------------------------------------------------------ consent
    def record_consent(self, actor: Actor, agency_id: int, client_id: int, contact_id: int, *, channel: str, status: str,
                       source: str, evidence: str = "") -> None:
        """Append one consent row. Opting in needs evidence; an agent's opt-in waits for a member, its opt-out does not."""
        if channel not in CHANNELS or status not in CONSENT_STATUSES:
            raise Invalid("Consent needs a channel (email, sms or call) and a status.")
        evidence, source = (evidence or "").strip(), (source or "").strip() or "manual"
        if status == "opted_in" and not evidence:
            raise Invalid("Say how they agreed (for example, the box they ticked on the quote form).")
        payload = {"contact_id": contact_id, "channel": channel, "status": status, "source": source, "evidence": evidence}

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            if channel == "sms" and status != "opted_out" and self._sms_stopped(conn, contact_id):   # 2026-11-23: never back to "unknown"
                raise Invalid("They texted STOP. Only their own START text can opt them back in.")
            self._write_consent(conn, batch, actor, agency_id, client_id, contact_id, channel, status, source, evidence)
        self._run(actor, agency_id, "consent.record", client_id=client_id, consent_status=status, payload=payload, apply=go)

    @staticmethod
    def _sms_stopped(conn: sqlite3.Connection, contact_id: int) -> bool:
        """They texted STOP and have not texted START since: only their own START opts them back in to texts."""
        last = conn.execute("SELECT source FROM consents WHERE contact_id = ? AND channel = 'sms' AND source IN "
                            "('stop', 'start') ORDER BY id DESC LIMIT 1", (contact_id,)).fetchone()
        return last is not None and last["source"] == "stop"

    def _write_consent(self, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int,
                       contact_id: int, channel: str, status: str, source: str, evidence: str) -> None:
        self._contact(conn, client_id, contact_id)
        conn.execute("INSERT INTO consents (agency_id, client_id, contact_id, channel, status, source, evidence, actor, "
                     "recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (agency_id, client_id, contact_id, channel, status, source, evidence, str(actor), self._now()))
        self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="consent.record",
                  target_type="contact", target_id=contact_id, summary=f"{channel}: {status.replace('_', ' ')} ({source})")

    def current_consent(self, actor: Actor, agency_id: int, client_id: int, contact_id: int) -> dict[str, str]:
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, str]:
            self._contact(conn, client_id, contact_id)
            return self._consent_view(conn, contact_id)["consent"]
        return self._read(actor, agency_id, go, client_id=client_id)

    # ------------------------------------------------------------------ agents and approvals
    def _require(self, conn: sqlite3.Connection, actor: Actor, agency_id: int, action: str) -> Principal:
        p = self._principal(conn, actor, agency_id)
        if p.is_agent or action not in p.allowed:
            raise Forbidden(action)
        return p

    def register_agent(self, actor: Actor, agency_id: int, *, name: str, purpose: str, allowed_actions: Iterable[str],
                       client_ids: Iterable[int] = ()) -> int:
        actions, ids, name = sorted(set(allowed_actions)), sorted(set(int(c) for c in client_ids)), (name or "").strip()
        if not name:
            raise Invalid("An agent needs a name.")
        bad = [a for a in actions if a not in ACTIONS or a in AGENT_NEVER]
        if bad:
            raise Invalid("Agents cannot be given: " + ", ".join(bad) + ".")
        with self.transaction() as conn:
            self._require(conn, actor, agency_id, "agent.manage")
            return self._create_agent(conn, str(actor), agency_id, name, purpose, actions, ids)

    def register_agent_admin(self, agency_id: int, *, name: str, purpose: str, allowed_actions: Iterable[str],
                             client_ids: Iterable[int] = ()) -> int:
        """The admin command's way in (no signed-in member)."""
        actions, ids, name = sorted(set(allowed_actions)), sorted(set(int(c) for c in client_ids)), (name or "").strip()
        if not name:
            raise Invalid("An agent needs a name.")
        bad = [a for a in actions if a not in ACTIONS or a in AGENT_NEVER]
        if bad:
            raise Invalid("Agents cannot be given: " + ", ".join(bad) + ".")
        with self.transaction() as conn:
            if conn.execute("SELECT 1 FROM agencies WHERE id = ?", (agency_id,)).fetchone() is None:
                raise NotFound()
            return self._create_agent(conn, ADMIN_ACTOR, agency_id, name, purpose, actions, ids)

    def _create_agent(self, conn: sqlite3.Connection, by: str, agency_id: int, name: str, purpose: str,
                      actions: list[str], ids: list[int]) -> int:
        for cid in ids:
            if conn.execute("SELECT 1 FROM client_accounts WHERE id = ? AND agency_id = ?", (cid, agency_id)).fetchone() is None:
                raise NotFound()
        agent_id = int(conn.execute(
            "INSERT INTO agents (agency_id, name, purpose, allowed_actions, all_clients, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", (agency_id, name, (purpose or "").strip(), json.dumps(actions),
                                             0 if ids else 1, by, self._now())).lastrowid)
        conn.executemany("INSERT INTO agent_clients (agent_id, client_id) VALUES (?, ?)", [(agent_id, c) for c in ids])
        self._log(conn, agency_id=agency_id, client_id=None, batch_id=uuid.uuid4().hex, actor=by,
                  action="agent.manage", target_type="agent", target_id=agent_id, summary=f"Registered {name}",
                  changes={"allowed_actions": [[], actions], "clients": [[], ids]})
        return agent_id

    def update_agent(self, actor: Actor, agency_id: int, agent_id: int, *, allowed_actions: Iterable[str],
                     client_ids: Iterable[int] = ()) -> None:
        actions, ids = sorted(set(allowed_actions)), sorted(set(int(c) for c in client_ids))
        bad = [a for a in actions if a not in ACTIONS or a in AGENT_NEVER]
        if bad:
            raise Invalid("Agents cannot be given: " + ", ".join(bad) + ".")
        with self.transaction() as conn:
            self._require(conn, actor, agency_id, "agent.manage")
            row = conn.execute("SELECT * FROM agents WHERE id = ? AND agency_id = ?", (agent_id, agency_id)).fetchone()
            if row is None:
                raise NotFound()
            for cid in ids:
                if conn.execute("SELECT 1 FROM client_accounts WHERE id = ? AND agency_id = ?", (cid, agency_id)).fetchone() is None:
                    raise NotFound()
            conn.execute("UPDATE agents SET allowed_actions = ?, all_clients = ? WHERE id = ?",
                         (json.dumps(actions), 0 if ids else 1, agent_id))
            conn.execute("DELETE FROM agent_clients WHERE agent_id = ?", (agent_id,))
            conn.executemany("INSERT INTO agent_clients (agent_id, client_id) VALUES (?, ?)", [(agent_id, c) for c in ids])
            self._log(conn, agency_id=agency_id, client_id=None, batch_id=uuid.uuid4().hex, actor=str(actor),
                      action="agent.manage", target_type="agent", target_id=agent_id, summary=f"Changed {row['name']}",
                      changes={"allowed_actions": [json.loads(row["allowed_actions"]), actions]})

    def set_agent_status(self, actor: Actor, agency_id: int, agent_id: int, status: str) -> None:
        if status not in ("active", "paused"):
            raise Invalid("An agent is active or paused.")
        with self.transaction() as conn:
            self._require(conn, actor, agency_id, "agent.manage")
            row = conn.execute("SELECT * FROM agents WHERE id = ? AND agency_id = ?", (agent_id, agency_id)).fetchone()
            if row is None:
                raise NotFound()
            conn.execute("UPDATE agents SET status = ? WHERE id = ?", (status, agent_id))
            self._log(conn, agency_id=agency_id, client_id=None, batch_id=uuid.uuid4().hex, actor=str(actor),
                      action="agent.manage", target_type="agent", target_id=agent_id,
                      summary=("Paused " if status == "paused" else "Resumed ") + row["name"])

    def list_agents(self, actor: Actor, agency_id: int) -> list[dict[str, Any]]:
        with self._reading() as conn:
            self._require(conn, actor, agency_id, "agent.manage")
            rows = [dict(r) for r in conn.execute("SELECT * FROM agents WHERE agency_id = ? ORDER BY id", (agency_id,))]
            for r in rows:
                r["allowed_actions"] = json.loads(r["allowed_actions"])
                r["clients"] = [c[0] for c in conn.execute("SELECT client_id FROM agent_clients WHERE agent_id = ?", (r["id"],))]
        return rows

    def live_tag_ids(self, actor: Actor, agency_id: int, client_id: int, ids: Iterable[int]) -> list[int]:
        """Which of these tags still exist in the client account."""
        wanted = sorted(set(int(i) for i in ids))
        return self._read(actor, agency_id, lambda conn, p: [i for i in wanted if conn.execute(
            "SELECT 1 FROM tags WHERE id = ? AND client_id = ?", (i, client_id)).fetchone()], client_id=client_id)

    def live_contact_ids(self, actor: Actor, agency_id: int, client_id: int, ids: Iterable[int]) -> list[int]:
        """Which of these contacts still exist in the client account and are not archived."""
        wanted = sorted(set(int(i) for i in ids))

        def go(conn: sqlite3.Connection, p: Principal) -> list[int]:
            return [i for i in wanted if conn.execute(
                "SELECT 1 FROM contacts WHERE id = ? AND client_id = ? AND archived_at = ''", (i, client_id)).fetchone()]
        return self._read(actor, agency_id, go, client_id=client_id)

    def _expire_old(self, conn: sqlite3.Connection, agency_id: int) -> None:
        now = self._now()
        for row in conn.execute("SELECT id, created_at FROM approvals WHERE agency_id = ? AND status = 'pending'",
                                (agency_id,)).fetchall():
            if _days_between(row["created_at"], now) >= APPROVAL_DAYS:
                conn.execute("UPDATE approvals SET status = 'expired', payload = '{}', decided_at = ?, "
                             "note = 'Not decided within 7 days' WHERE id = ?", (now, row["id"]))

    def pending_approvals(self, actor: Actor, agency_id: int) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            self._require(conn, actor, agency_id, "approval.decide")
            self._expire_old(conn, agency_id)
            rows = [dict(r) for r in conn.execute(
                "SELECT ap.*, c.name AS client_name FROM approvals ap LEFT JOIN client_accounts c ON c.id = ap.client_id "
                "WHERE ap.agency_id = ? AND ap.status = 'pending' ORDER BY ap.id", (agency_id,))]
            for r in rows:
                r["payload"] = json.loads(r["payload"])
                r["count"] = (len(r["payload"].get("contact_ids", [])) or len(r["payload"].get("records", []))
                              or 1)
                r.update(self._describe_request(conn, r))
        return rows

    _NAMES_SHOWN = 5
    _CHANNEL_LABELS = {"email": "Email", "sms": "Text", "call": "Call"}

    def _describe_request(self, conn: sqlite3.Connection, req: dict[str, Any]) -> dict[str, Any]:
        """What an agent's request would change, for the member deciding it: plain lines, how many contacts and the first
        few names (only the deciding owner or admin sees this page)."""
        p, client_id, lines = req["payload"], req["client_id"], []

        def tag_names(ids: Iterable[int]) -> str:
            names = [r[0] for r in (conn.execute("SELECT name FROM tags WHERE id = ? AND client_id = ?", (int(t), client_id))
                                    .fetchone() for t in ids) if r]
            return ", ".join(names) or "a deleted tag"

        def person(row: sqlite3.Row | dict[str, Any] | None) -> str:
            if row is None:
                return ""
            return (f"{row['first_name']} {row['last_name']}".strip() or row["company"] or row["email"] or row["phone"]
                    or "A contact")

        ids = [int(i) for i in p.get("contact_ids", [])]
        if "contact_id" in p:
            ids = [int(p["contact_id"])]
        names = [person(conn.execute("SELECT * FROM contacts WHERE id = ? AND client_id = ?", (i, client_id)).fetchone())
                 for i in ids[:self._NAMES_SHOWN]]
        records = p.get("records", [])
        if records:
            names = [person(r) for r in records[:self._NAMES_SHOWN]]
            lines.append(f"Import {len(records)} contacts from {p.get('file_name', 'a file')}"
                         + (", replacing details already saved" if p.get("overwrite") else ", filling only empty details"))
            if p.get("consent_confirmed"):
                lines.append("Consent columns in the file are used as opt ins")
        if p.get("add_tags"):
            lines.append(f"Add tag {tag_names(p['add_tags'])}")
        if p.get("remove_tags"):
            lines.append(f"Remove tag {tag_names(p['remove_tags'])}")
        if p.get("archive"):
            lines.append("Archive these contacts")
        if "status" in p and "channel" in p:
            lines.append(f"{self._CHANNEL_LABELS.get(p['channel'], p['channel'])}: {str(p['status']).replace('_', ' ')}"
                         + (f" (how they agreed: {p['evidence']})" if p.get("evidence") else ""))
        if "body" in p:
            lines.append(f"Send a {self._CHANNEL_LABELS.get(p.get('channel', ''), 'message').lower()} message: "
                         + ((p.get("subject") + ": ") if p.get("subject") else "") + str(p["body"])[:200])
        if "archived" in p and req["action"] == "client.archive":
            lines.append("Archive this client" if p["archived"] else "Restore this client")
        if "workflow_id" in p:
            row = conn.execute("SELECT name FROM workflows WHERE id = ? AND client_id = ?", (p["workflow_id"], client_id)
                               ).fetchone()
            lines.append(f"Start the automation {row[0] if row else 'that was deleted'}")
        if "template_id" in p:
            row = conn.execute("SELECT name FROM templates WHERE id = ? AND agency_id = ?",
                               (p["template_id"], req["agency_id"])).fetchone()
            lines.append(f"Copy in the template {row[0] if row else 'that was deleted'}")
        affected = len(records) or len(ids)
        return {"changes": lines or [req["action"]], "contacts": affected, "names": [n for n in names if n],
                "more_names": max(0, affected - self._NAMES_SHOWN)}

    def decide_approval(self, actor: Actor, agency_id: int, approval_id: int, approve: bool) -> str:
        """Approve (run it now as this member, with the agent named in the log) or reject. Returns the decision note."""
        late = False
        with self.transaction() as conn:
            self._require(conn, actor, agency_id, "approval.decide")
            self._expire_old(conn, agency_id)
            row = conn.execute("SELECT * FROM approvals WHERE id = ? AND agency_id = ?", (approval_id, agency_id)).fetchone()
            if row is None:
                raise NotFound()
            if row["status"] != "pending":
                late = True
            else:
                req = dict(row) | {"payload": json.loads(row["payload"])}
                if approve:
                    token = _APPROVED_FOR.set(row["actor"])
                    conn.execute("SAVEPOINT approved_work")   # all of the request or none of it
                    try:
                        handler = agents.DISPATCH.get(row["action"])
                        if handler is None:   # e.g. message.send while messaging is off on this server
                            raise Invalid("messaging is off on this server, so this cannot run now")
                        note = handler(self, actor, agency_id, req)
                    except NotFound:
                        conn.execute("ROLLBACK TO approved_work")
                        note = "Nothing to do: it no longer exists."
                    except Invalid as problem:
                        conn.execute("ROLLBACK TO approved_work")
                        note = f"Not done: {problem}"
                    finally:
                        conn.execute("RELEASE approved_work")
                        _APPROVED_FOR.reset(token)
                else:
                    note = "Rejected."
                conn.execute("UPDATE approvals SET status = ?, decided_by = ?, decided_at = ?, note = ?, payload = '{}' "
                             "WHERE id = ?",
                             ("approved" if approve else "rejected", str(actor), self._now(), note, approval_id))
                self._log(conn, agency_id=agency_id, client_id=row["client_id"], batch_id=uuid.uuid4().hex, actor=str(actor),
                          action="approval.decide", target_type="approval", target_id=approval_id,
                          summary=("Approved " if approve else "Rejected ") + f"{row['action']} from {row['actor']}: {note}")
        if late:
            raise Invalid("This request was already decided or has expired.")
        return note

    # ------------------------------------------------------------------ templates
    def _template(self, conn: sqlite3.Connection, agency_id: int, template_id: int) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM templates WHERE id = ? AND agency_id = ?", (template_id, agency_id)).fetchone()
        if row is None:
            raise NotFound()
        return dict(row) | {"body": json.loads(row["body"])}

    def _insert_template(self, conn: sqlite3.Connection, agency_id: int, name: str, body: dict[str, Any]) -> int:
        now = self._now()
        return int(conn.execute("INSERT INTO templates (agency_id, name, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                                (agency_id, name, json.dumps(templates.clean_body(body)), now, now)).lastrowid)

    def list_templates(self, actor: Actor, agency_id: int) -> list[dict[str, Any]]:
        return self._read(actor, agency_id, lambda conn, p: [
            dict(r) | {"body": json.loads(r["body"])}
            for r in conn.execute("SELECT * FROM templates WHERE agency_id = ? ORDER BY id", (agency_id,))])

    def get_template(self, actor: Actor, agency_id: int, template_id: int) -> dict[str, Any]:
        return self._read(actor, agency_id, lambda conn, p: self._template(conn, agency_id, template_id))

    def create_template_from_client(self, actor: Actor, agency_id: int, client_id: int, name: str) -> int:
        name = (name or "").strip()
        if not name:
            raise Invalid("A template needs a name.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            body = {
                "tags": [{"name": r["name"], "color": r["color"]} for r in conn.execute(
                    "SELECT name, color FROM tags WHERE client_id = ? ORDER BY lower(name)", (client_id,))],
                "fields": [{"key": r["key"], "label": r["label"], "type": r["type"], "choices": json.loads(r["choices"])}
                           for r in conn.execute("SELECT * FROM custom_fields WHERE client_id = ? ORDER BY position, id",
                                                 (client_id,))],
                "checklist": [{"phase": r["phase"], "title": r["title"], "tool": r["tool"]} for r in conn.execute(
                    "SELECT * FROM checklist_items WHERE client_id = ? ORDER BY position, id", (client_id,))],
            }
            body["checklist"].sort(key=lambda i: phases.WORKING.index(i["phase"]))
            tpl = self._insert_template(conn, agency_id, name, body)
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="template.create", target_type="template", target_id=tpl, summary=name)
            return tpl
        return self._run(actor, agency_id, "template.create", client_id=client_id, apply=go)

    def update_template(self, actor: Actor, agency_id: int, template_id: int, *, name: str, body: dict[str, Any]) -> None:
        name, clean = (name or "").strip(), templates.clean_body(body)
        if not name:
            raise Invalid("A template needs a name.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
            self._template(conn, agency_id, template_id)
            conn.execute("UPDATE templates SET name = ?, body = ?, updated_at = ? WHERE id = ?",
                         (name, json.dumps(clean), self._now(), template_id))
            self._log(conn, agency_id=agency_id, client_id=None, batch_id=batch, actor=str(actor),
                      action="template.create", target_type="template", target_id=template_id, summary=f"Changed {name}")
        self._run(actor, agency_id, "template.create", apply=go)

    def apply_template(self, actor: Actor, agency_id: int, client_id: int, template_id: int) -> dict[str, int]:
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> dict[str, int]:
            return self._apply_template(conn, batch, p, client_id, template_id)
        return self._run(actor, agency_id, "template.apply", client_id=client_id, payload={"template_id": template_id},
                         apply=go)

    def _apply_template(self, conn: sqlite3.Connection, batch: str, p: Principal, client_id: int,
                        template_id: int) -> dict[str, int]:
        """Add what the client is missing: tags by name, fields by key, checklist items by (phase, title)."""
        tpl, agency_id, actor = self._template(conn, p.agency_id, template_id), p.agency_id, p.actor
        added = {"tags": 0, "fields": 0, "checklist": 0}
        for tag in tpl["body"].get("tags", []):
            if not conn.execute("SELECT 1 FROM tags WHERE client_id = ? AND lower(name) = lower(?)",
                                (client_id, tag["name"])).fetchone():
                self._insert_tag(conn, batch, actor, agency_id, client_id, tag["name"], tag.get("color", ""))
                added["tags"] += 1
        for field in tpl["body"].get("fields", []):
            if not conn.execute("SELECT 1 FROM custom_fields WHERE client_id = ? AND key = ?", (client_id, field["key"])).fetchone():
                self._insert_field(conn, batch, actor, agency_id, client_id, field["key"], field["label"], field["type"],
                                   field.get("choices", []))
                added["fields"] += 1
        for item in tpl["body"].get("checklist", []):
            if not conn.execute("SELECT 1 FROM checklist_items WHERE client_id = ? AND phase = ? AND title = ?",
                                (client_id, item["phase"], item["title"])).fetchone():
                self._insert_item(conn, batch, actor, agency_id, client_id, item["phase"], item["title"], item.get("tool", ""))
                added["checklist"] += 1
        self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="template.apply",
                  target_type="template", target_id=template_id,
                  summary=f"{tpl['name']}: +{added['tags']} tags, +{added['fields']} fields, +{added['checklist']} items")
        return added

    # ------------------------------------------------------------------ CSV import and export
    @staticmethod
    def parse_import(data: bytes, mapping: dict[Any, str] | None) -> tuple[list[str], dict[int, str], list[dict[str, Any]],
                                                                           int, list[dict[str, Any]]]:
        """(headers, mapping, records, in-file duplicates merged, problems). Records are cleaned and merged by email/phone."""
        headers, rows = csvio.read_csv(data)
        chosen = csvio.guess_mapping(headers) if mapping is None else {int(k): v for k, v in mapping.items() if v}
        records: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []
        by_email: dict[str, dict[str, Any]] = {}
        by_phone: dict[str, dict[str, Any]] = {}
        merged = 0
        for index, row in enumerate(rows):
            if not row:
                continue
            number = index + 2   # the header is row 1
            rec: dict[str, Any] = {"row": number, "first_name": "", "last_name": "", "company": "", "email": "",
                                   "phone": "", "phone_ok": 1, "tags": [], "consent": {}, "fields": {}}
            try:
                for col, target in chosen.items():
                    value = row[col].strip() if col < len(row) else ""
                    if not value:
                        continue
                    if target == "full_name":
                        first, _, last = value.partition(" ")
                        rec["first_name"], rec["last_name"] = rec["first_name"] or first, rec["last_name"] or last.strip()
                    elif target in ("first_name", "last_name", "company"):
                        rec[target] = value
                    elif target == "email":
                        rec["email"] = normalize.email(value)
                    elif target == "phone":
                        number_text, ok = normalize.phone(value)
                        rec["phone"], rec["phone_ok"] = number_text, int(ok)
                    elif target in ("tags", "tags_comma"):   # tags_comma: GoHighLevel writes "a, b, c" (2026-11-26)
                        rec["tags"] = [t.strip() for t in re.split(r"[;|,]" if target == "tags_comma" else r"[;|]", value)
                                       if t.strip()]
                    elif target == "dnd":   # GoHighLevel "do not disturb": anything but a clear no opts out of all
                        rec["dnd"] = csvio.consent_value(value) != "opted_out"
                    elif target.startswith("consent_"):
                        status = csvio.consent_value(value)
                        if status:
                            rec["consent"][target.removeprefix("consent_")] = status
                    elif target.startswith("field:"):
                        rec["fields"][target.removeprefix("field:")] = value
            except Invalid as problem:
                problems.append({"row": number, "message": str(problem)})
                continue
            if rec.pop("dnd", False):   # review I3: applied after every column, so no opt in column can undo it
                rec["consent"].update({"email": "opted_out", "sms": "opted_out", "call": "opted_out"})
            if not any(rec[k] for k in _CONTACT_FIELDS):
                problems.append({"row": number, "message": "No name, company, email or phone."})
                continue
            earlier = by_email.get(rec["email"]) if rec["email"] else None
            if earlier is None and rec["phone"] and rec["phone_ok"]:
                same_phone = by_phone.get(rec["phone"])
                if same_phone is not None and not (rec["email"] and same_phone["email"]):   # a shared line, two people
                    earlier = same_phone
            if earlier is not None:
                for k in _CONTACT_FIELDS:
                    if not earlier[k] and rec[k]:
                        earlier[k] = rec[k]
                        if k == "phone":
                            earlier["phone_ok"] = rec["phone_ok"]
                earlier["tags"] += [t for t in rec["tags"] if t.lower() not in {x.lower() for x in earlier["tags"]}]
                for channel, status in rec["consent"].items():   # review I3: an opt out is never undone by a merge
                    if earlier["consent"].get(channel) != "opted_out":
                        earlier["consent"][channel] = status
                earlier["fields"] = rec["fields"] | earlier["fields"]
                merged += 1
                rec = earlier
            else:
                records.append(rec)
            if rec["email"]:
                by_email.setdefault(rec["email"], rec)
            if rec["phone"] and rec["phone_ok"]:
                by_phone.setdefault(rec["phone"], rec)
        return headers, chosen, records, merged, problems

    def _match(self, conn: sqlite3.Connection, client_id: int, rec: dict[str, Any]) -> int | None:
        if rec["email"]:
            row = conn.execute("SELECT id FROM contacts WHERE client_id = ? AND email = ?", (client_id, rec["email"])).fetchone()
            if row:
                return int(row[0])
        if rec["phone"] and rec["phone_ok"]:
            row = conn.execute("SELECT id, email FROM contacts WHERE client_id = ? AND phone = ? AND phone_ok = 1",
                               (client_id, rec["phone"])).fetchone()
            if row and not (rec["email"] and row["email"]):   # same phone but two emails: not the same person
                return int(row[0])
        return None

    def preview_import(self, actor: Actor, agency_id: int, client_id: int, data: bytes,
                       mapping: dict[Any, str] | None) -> dict[str, Any]:
        """What an import would do. Writes nothing."""
        headers, chosen, records, merged, problems = self.parse_import(data, mapping)

        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
            if "contact.import" not in p.allowed:
                raise Forbidden("contact.import")
            new, matches = [], []
            for rec in records:
                (matches if self._match(conn, client_id, rec) else new).append(rec)
            return {"headers": headers, "mapping": chosen, "total": len(records) + merged + len(problems), "new": new,
                    "matches": matches, "in_file_duplicates": merged, "problems": problems}
        return self._read(actor, agency_id, go, client_id=client_id)

    def run_import(self, actor: Actor, agency_id: int, client_id: int, data: bytes, mapping: dict[Any, str] | None, *,
                   overwrite: bool, consent_confirmed: bool, file_name: str) -> dict[str, Any]:
        _headers, _chosen, records, _merged, problems = self.parse_import(data, mapping)
        result = self.import_records(actor, agency_id, client_id, records, overwrite=overwrite,
                                     consent_confirmed=consent_confirmed, file_name=file_name, problems=problems)
        return result

    def import_records(self, actor: Actor, agency_id: int, client_id: int, records: list[dict[str, Any]], *,
                       overwrite: bool, consent_confirmed: bool, file_name: str,
                       problems: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Write parsed records as one batch. A row's problem is reported and the rest carry on."""
        name = (file_name or "import.csv").strip()[:120]
        payload = {"file_name": name, "records": records, "overwrite": overwrite, "consent_confirmed": consent_confirmed,
                   "problems": problems or []}

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> dict[str, Any]:
            out: dict[str, Any] = {"created": 0, "updated": 0, "unchanged": 0, "problems": list(problems or [])}
            fields = {r["key"]: r for r in conn.execute("SELECT * FROM custom_fields WHERE client_id = ?", (client_id,))}
            for rec in records:
                try:
                    contact = self._import_one(conn, batch, actor, agency_id, client_id, rec, overwrite, out)
                except Invalid as problem:
                    out["problems"].append({"row": rec["row"], "message": str(problem)})
                    continue
                self._import_extras(conn, batch, actor, agency_id, client_id, contact, rec, fields, out,
                                    consent_confirmed, name)
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="contact.import", target_type="import", target_id=None,
                      summary=f"{out['created']} new, {out['updated']} updated, {len(out['problems'])} problems")
            return out
        return self._run(actor, agency_id, "contact.import", client_id=client_id, count=len(records), payload=payload,
                         apply=go)

    def _import_one(self, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int,
                    rec: dict[str, Any], overwrite: bool, out: dict[str, Any]) -> int:
        existing = self._match(conn, client_id, rec)
        if existing is None:
            clean = {k: rec[k] for k in (*_CONTACT_FIELDS, "phone_ok")}
            contact = self._insert_contact(conn, batch, actor, agency_id, client_id, clean, "import", action="contact.import")
            out["created"] += 1
            return contact
        row = self._contact(conn, client_id, existing)
        clean = {k: rec[k] for k in _CONTACT_FIELDS if rec[k] and (overwrite or not row[k])}
        if "phone" in clean:
            clean["phone_ok"] = rec["phone_ok"]
        changed = self._update_contact(conn, batch, actor, agency_id, client_id, existing, clean, action="contact.import")
        out["updated" if changed else "unchanged"] += 1
        return existing

    def _import_extras(self, conn: sqlite3.Connection, batch: str, actor: Actor, agency_id: int, client_id: int,
                       contact: int, rec: dict[str, Any], fields: dict[str, sqlite3.Row], out: dict[str, Any],
                       consent_confirmed: bool, file_name: str) -> None:
        linked = 0
        for tag_name in rec["tags"]:
            row = conn.execute("SELECT id FROM tags WHERE client_id = ? AND lower(name) = lower(?)", (client_id, tag_name)).fetchone()
            tag = row[0] if row else self._insert_tag(conn, batch, actor, agency_id, client_id, tag_name)
            linked += conn.execute("INSERT OR IGNORE INTO contact_tags (contact_id, tag_id) VALUES (?, ?)", (contact, tag)).rowcount
        if linked:
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="tag.assign",
                      target_type="contact", target_id=contact, summary=f"+{linked} tags (import)")
        for label, value in rec["fields"].items():
            key = re.sub(r"[^a-z0-9_]+", "_", label.strip().lower()).strip("_")
            try:
                if key not in fields:
                    field_id = self._insert_field(conn, batch, actor, agency_id, client_id, key, label, "text", [])
                    fields[key] = conn.execute("SELECT * FROM custom_fields WHERE id = ?", (field_id,)).fetchone()
                self._write_value(conn, batch, actor, agency_id, client_id, contact, fields[key]["id"], value)
            except Invalid as problem:
                out["problems"].append({"row": rec["row"], "message": str(problem)})
        current = self._consent_view(conn, contact)["consent"] if rec["consent"] else {}
        for channel, status in rec["consent"].items():
            if status == "opted_out":   # the safe direction: always kept, tick or not
                if current.get(channel) != "opted_out":
                    self._write_consent(conn, batch, actor, agency_id, client_id, contact, channel, status, "import", file_name)
            elif not consent_confirmed:
                continue
            elif current.get(channel) == "opted_out":
                out["problems"].append({"row": rec["row"], "message": f"Kept the {channel} opt-out; the file says opted in."})
            elif channel == "sms" and status == "opted_in" and self._sms_stopped(conn, contact):
                out["problems"].append({"row": rec["row"], "message": "They texted STOP; only their START text opts them in."})
            elif current.get(channel) != "opted_in":
                self._write_consent(conn, batch, actor, agency_id, client_id, contact, channel, status, "import", file_name)

    def export_contacts(self, actor: Actor, agency_id: int, client_id: int) -> bytes:
        """Every contact of the client as CSV (owner and admin only); the export is logged with its count, no details."""
        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> bytes:
            fields = list(conn.execute("SELECT * FROM custom_fields WHERE client_id = ? ORDER BY position, id", (client_id,)))
            columns = ["first_name", "last_name", "company", "email", "phone", "tags", "email_consent", "sms_consent",
                       "call_consent", "source", "archived", "created_at"]
            field_cols: dict[int, str] = {}
            for f in fields:   # a custom field never takes over a built-in column or another field's column
                name, n = f["label"], 1
                while name.lower() in {c.lower() for c in columns}:
                    n += 1
                    name = f["label"] + (" (custom)" if n == 2 else f" (custom {n - 1})")
                columns.append(name)
                field_cols[f["id"]] = name
            rows = []
            for c in conn.execute("SELECT * FROM contacts WHERE client_id = ? ORDER BY id", (client_id,)).fetchall():
                consent = self._consent_view(conn, c["id"])["consent"]
                values = {r[0]: r[1] for r in conn.execute("SELECT field_id, value FROM field_values WHERE contact_id = ?",
                                                           (c["id"],))}
                tags = [r[0] for r in conn.execute("SELECT t.name FROM contact_tags ct JOIN tags t ON t.id = ct.tag_id "
                                                   "WHERE ct.contact_id = ? ORDER BY lower(t.name)", (c["id"],))]
                rows.append({**{k: c[k] for k in ("first_name", "last_name", "company", "email", "phone", "source",
                                                  "created_at")},
                             "tags": "; ".join(tags), "email_consent": consent["email"], "sms_consent": consent["sms"],
                             "call_consent": consent["call"], "archived": "yes" if c["archived_at"] else "",
                             **{field_cols[f["id"]]: values.get(f["id"], "") for f in fields}})
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor),
                      action="contact.export", target_type="export", target_id=None, summary=f"Exported {len(rows)} contacts")
            return csvio.write_csv(rows, columns)
        return self._run(actor, agency_id, "contact.export", client_id=client_id, apply=go)

    # ------------------------------------------------------------------ notes
    def add_note(self, actor: Actor, agency_id: int, client_id: int, contact_id: int, body: str) -> int:
        text = (body or "").strip()
        if not text:
            raise Invalid("A note cannot be empty.")
        if len(text) > MAX_NOTE:
            raise Invalid(f"A note can be up to {MAX_NOTE:,} characters.")

        def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
            self._contact(conn, client_id, contact_id)
            note = int(conn.execute("INSERT INTO notes (agency_id, client_id, contact_id, body, actor, created_at) "
                                    "VALUES (?, ?, ?, ?, ?, ?)",
                                    (agency_id, client_id, contact_id, text, str(actor), self._now())).lastrowid)
            self._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="note.create",
                      target_type="contact", target_id=contact_id, summary="Note added")
            return note
        return self._run(actor, agency_id, "note.create", client_id=client_id, apply=go)


_PHONE_DIGITS_SQL = ("replace(replace(replace(replace(replace(replace(c.phone, '+', ''), '-', ''), ' ', ''), '(', ''), "
                     "')', ''), '.', '')")


def check_value(field: sqlite3.Row | dict[str, Any], value: str) -> str:
    """A custom field value checked against the field's type; empty clears it."""
    text = (value or "").strip()
    if not text:
        return ""
    kind, label = field["type"], field["label"]
    if kind == "number":
        try:
            Decimal(text.replace(",", ""))
        except InvalidOperation:
            raise Invalid(f"{label} needs a number.") from None
        return text.replace(",", "")
    if kind == "date":
        try:
            ok = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", text)) and bool(date.fromisoformat(text))
        except ValueError:
            ok = False
        if not ok:
            raise Invalid(f"{label} needs a date like 2026-11-22.")
        return text
    if kind == "choice":
        options = field["choices"]
        options = json.loads(options) if isinstance(options, str) else options
        match = next((o for o in options if o.lower() == text.lower()), None)
        if match is None:
            raise Invalid(f"{label} must be one of: {', '.join(options)}.")
        return match
    if kind == "yes_no":
        if text.lower() not in ("yes", "no"):
            raise Invalid(f"{label} must be yes or no.")
        return text.lower()
    return text

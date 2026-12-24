"""What the new Home screens count and list (spec section 7). Pure: no Flask, no network."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

log = logging.getLogger(__name__)

# Any one of these lets a member see the Set up page and the top bar item (spec 4.1); client_counts uses it too.
SETUP_ACTIONS = ("messaging.setup", "capture.setup", "workflow.manage", "brand.manage")


@dataclass(frozen=True)
class Features:
    """Which parts of the app are switched on, built by the web layer."""
    messaging: bool
    capture: bool
    money: bool
    ai_replies: bool
    ai_agents: bool
    discover: bool = False   # 2026-12-23: a catalogue of research and science opportunities is on this server


def today_for(client: dict[str, Any], now: str) -> date:
    """The client's local date at ``now`` (an ISO stamp, the store clock); Los Angeles when the client has no zone."""
    from gambit.capture import availability
    moment = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC).replace(tzinfo=None)
    return availability.to_local(moment, client.get("timezone") or "America/Los_Angeles").date()


def _utc_bounds(day: date, zone_name: str) -> tuple[str, str]:
    """The UTC stamps (naive ISO, as appointments store them) where the client's local ``day`` starts and ends."""
    from gambit.capture import availability
    zone = availability.zone(zone_name)
    start = datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC).replace(tzinfo=None)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC).replace(tzinfo=None)
    return start.isoformat(), end.isoformat()


def tiles(crm: Any, actor: Any, agency_id: int, client_id: int, features: Features, today: date) -> dict[str, int | None]:
    """The counts on the four Home tiles; ``None`` means the tile is not shown to this member (spec section 7).
    A hidden or other agency's client raises ``NotFound`` through ``crm._read``."""
    def go(conn: sqlite3.Connection, p: Any) -> dict[str, int | None]:
        out: dict[str, int | None] = {"answer": None, "calendar": None, "customers": 0, "money_owed_cents": None,
                                      "late": None}
        if features.messaging and "message.read" in p.allowed:
            waiting = {r[0] for r in conn.execute("SELECT contact_id FROM conversations WHERE client_id = ? AND unread > 0",
                                                  (client_id,))}
            waiting |= {r[0] for r in conn.execute(
                "SELECT c.contact_id FROM ai_reply_jobs j JOIN conversations c ON c.id = j.conversation_id "
                "WHERE j.client_id = ? AND j.status = 'suggested'", (client_id,))}
            waiting |= {r[0] for r in conn.execute("SELECT contact_id FROM agent_jobs WHERE client_id = ? AND status = 'draft'",
                                                   (client_id,))}
            out["answer"] = len(waiting)
        if features.capture:
            zone = conn.execute("SELECT timezone FROM client_accounts WHERE id = ?", (client_id,)).fetchone()[0]
            first, last = _utc_bounds(today, zone or "America/Los_Angeles")
            out["calendar"] = conn.execute(
                "SELECT COUNT(*) FROM appointments WHERE client_id = ? AND status IN ('requested', 'booked') "
                "AND start_utc >= ? AND start_utc < ?", (client_id, first, last)).fetchone()[0]
        out["customers"] = conn.execute("SELECT COUNT(*) FROM contacts WHERE client_id = ? AND archived_at = ''",
                                        (client_id,)).fetchone()[0]
        if features.money and "billing.manage" in p.allowed:
            owed, late = conn.execute(
                "SELECT COALESCE(SUM(total_cents), 0), COALESCE(SUM(due_date <> '' AND due_date < ?), 0) FROM invoices "
                "WHERE client_id = ? AND status = 'sent'", (today.isoformat(), client_id)).fetchone()
            out["money_owed_cents"], out["late"] = int(owed), int(late)
        return out
    return crm._read(actor, agency_id, go, client_id=client_id)


def month(crm: Any, actor: Any, agency_id: int, client_id: int, features: Features, start: str,
          end: str) -> dict[str, int | None]:
    """The This month band (spec section 7, R11): leads and reviews asked come from ``report.build`` so Home and Results
    agree (ruling P5, one window: ``start`` to ``end`` as UTC midnights, end not included). Booked is appointments made in
    the window from any source that are booked, completed or no show; paid (owners and admins, money on) is the payments
    in the window, else ``None``."""
    from gambit.results import report
    numbers = report.build(crm, actor, agency_id, client_id, start=start, end=end)["numbers"]
    lo, hi = report._period(start, end)

    def go(conn: sqlite3.Connection, p: Any) -> dict[str, int | None]:
        booked = conn.execute(
            "SELECT COUNT(*) FROM appointments WHERE client_id = ? AND status IN ('booked', 'completed', 'no_show') "
            "AND substr(created_at, 1, 19) >= ? AND substr(created_at, 1, 19) < ?", (client_id, lo, hi)).fetchone()[0]
        paid = None
        if features.money and "billing.manage" in p.allowed:
            paid = int(conn.execute(
                "SELECT COALESCE(SUM(amount_cents), 0) FROM payments WHERE client_id = ? AND substr(at, 1, 19) >= ? "
                "AND substr(at, 1, 19) < ?", (client_id, lo, hi)).fetchone()[0])
        return {"leads": numbers["new_contacts"], "booked": int(booked), "paid_cents": paid,
                "reviews_asked": numbers["reviews_asked"]}
    return crm._read(actor, agency_id, go, client_id=client_id)


# ---- Set up (spec sections 4.4 and 8.3) ----

TEXTING_WORDS = {"not_started": "Not started", "submitted": "Submitted", "waiting_for_code": "Waiting for the code",
                 "in_review": "In review", "approved": "Approved", "rejected": "Rejected"}
# One source of truth: the Messaging page reads this map too (``messaging_routes.A2P_LABELS``).

_BOOKING = ("SELECT 1 FROM booking_types t, json_each(t.people) j JOIN calendar_people p ON p.id = j.value "
            "WHERE t.client_id = :client AND t.active = 1 AND p.client_id = :client AND p.active = 1 LIMIT 1")


# An active automation with an AI step (the rule of ``agents.agents``), in one query.
_AGENTS = ("SELECT 1 FROM workflows w WHERE w.client_id = ? AND w.active = 1 AND EXISTS (SELECT 1 FROM json_each(w.steps) s "
           "WHERE json_extract(s.value, '$.type') IN ('ai_text', 'ai_email')) LIMIT 1")


def setup_steps(crm: Any, rt: Any, actor: Any, agency_id: int, client_id: int, features: Features) -> list[dict[str, Any]]:
    """The Set up steps this member can see, in order, each ``{key, word, done, detail, endpoint, anchor}`` (spec 4.4).
    A step whose feature is off, or whose permission the member lacks, is left out. The phone detail line needs ``rt``
    (the Home passes ``None``) and ``messaging.setup``; a failure of the texting lookup leaves it empty."""
    def go(conn: sqlite3.Connection, p: Any) -> list[dict[str, Any]]:
        def one(sql: str, *args: Any) -> bool:
            return conn.execute(sql, args).fetchone() is not None
        out: list[dict[str, Any]] = []

        def add(key: str, word: str, done: bool, endpoint: str, anchor: str = "", detail: str = "") -> None:
            out.append({"key": key, "word": word, "done": bool(done), "detail": detail, "endpoint": endpoint,
                        "anchor": anchor})
        can_message = features.messaging and "messaging.setup" in p.allowed
        can_capture = features.capture and "capture.setup" in p.allowed
        if can_message:
            add("phone", "Phone number", one("SELECT 1 FROM phone_numbers WHERE client_id = ? AND status = 'active'",
                                             client_id), "agency_messaging")
            domain = conn.execute("SELECT status FROM email_domains WHERE client_id = ? ORDER BY status = 'verified' DESC, "
                                  "id LIMIT 1", (client_id,)).fetchone()
            add("email", "Email from your domain", domain is not None and domain[0] == "verified", "agency_messaging",
                "#m-mail", "Add the records at your domain host" if domain is not None and domain[0] != "verified" else "")
        if can_capture:
            slug = conn.execute("SELECT slug FROM client_accounts WHERE id = ?", (client_id,)).fetchone()[0]
            can_book = conn.execute(_BOOKING, {"client": client_id}).fetchone() is not None
            ready = bool(slug) and can_book
            add("booking", "Online booking", ready, "agency_booking", "",
                "" if ready else ("Choose a web address for booking" if can_book else "Add a person and a booking type"))
        if can_capture and features.messaging:
            add("chat", "Website chat", one("SELECT 1 FROM capture_settings WHERE client_id = ? AND chat_on = 1", client_id),
                "agency_chat")
        if can_message and features.ai_replies:
            add("sol", "Sol answers texts and chats",
                one("SELECT 1 FROM ai_reply_settings WHERE client_id = ? AND mode IN ('suggest', 'answer')", client_id),
                "agency_sol_replies")
        if features.messaging and features.ai_agents and "workflow.manage" in p.allowed:
            add("agents", "AI agents", one(_AGENTS, client_id), "agency_ai_agents")
        if "brand.manage" in p.allowed:
            add("brand", "Your brand", one("SELECT 1 FROM agency_brand WHERE agency_id = ? AND display_name <> ''",
                                           agency_id), "agency_brand")
        return out
    found = crm._read(actor, agency_id, go, client_id=client_id)
    for step in found:
        if step["key"] == "phone" and rt is not None:
            from gambit.messaging import a2p
            try:
                status = a2p.summary(rt, actor, agency_id, client_id)["status"]
                step["detail"] = "Texting registration: " + TEXTING_WORDS.get(status, "Not started")
            except Exception:   # the Home must still load: leave the line empty
                log.warning("Texting status unavailable for client %s", client_id, exc_info=True)
    return found


def client_counts(crm: Any, rt: Any, actor: Any, agency_id: int, client_ids: Any,
                  features: Features) -> dict[int, dict[str, int | None]]:
    """What each client row shows (spec 7): ``{client_id: {"waiting": n or None, "setup_left": n or None}}`` for the given
    ids this member can see (others are left out). ``waiting`` follows the Answer tile (contacts with an unread
    conversation, a waiting Sol suggestion or a waiting agent draft), read for every client at once; ``None`` without
    messaging or ``message.read``. ``setup_left`` is the number of Set up steps not done, ``None`` unless the member
    holds one of ``SETUP_ACTIONS``. ``rt`` goes to ``setup_steps`` (Today passes ``None``)."""
    def go(conn: sqlite3.Connection, p: Any) -> tuple[list[int], dict[int, int] | None, bool]:
        wanted = {int(i) for i in client_ids}
        if p.clients is not None:
            wanted &= set(p.clients)
        ids = sorted(r[0] for r in conn.execute("SELECT id FROM client_accounts WHERE agency_id = ?", (agency_id,))
                     if r[0] in wanted)
        waiting: dict[int, int] | None = None
        if ids and features.messaging and "message.read" in p.allowed:
            marks = _marks(ids)
            waiting = {i: 0 for i in ids}
            waiting.update({r[0]: r[1] for r in conn.execute(
                "SELECT client_id, COUNT(*) FROM (SELECT client_id, contact_id FROM conversations WHERE unread > 0 "
                f"AND client_id IN ({marks}) UNION SELECT c.client_id, c.contact_id FROM ai_reply_jobs j JOIN conversations c "
                f"ON c.id = j.conversation_id WHERE j.status = 'suggested' AND j.client_id IN ({marks}) "
                f"UNION SELECT client_id, contact_id FROM agent_jobs WHERE status = 'draft' AND client_id IN ({marks})) "
                "GROUP BY client_id", ids * 3)})
        return ids, waiting, any(a in p.allowed for a in SETUP_ACTIONS)
    ids, waiting, can_set_up = crm._read(actor, agency_id, go)
    out: dict[int, dict[str, int | None]] = {}
    for cid in ids:
        left = None
        if can_set_up:
            left = sum(1 for s in setup_steps(crm, rt, actor, agency_id, cid, features) if not s["done"])
        out[cid] = {"waiting": None if waiting is None else waiting[cid], "setup_left": left}
    return out


def _waiting_people(conn: sqlite3.Connection, client_id: int) -> tuple[set[int], set[int], set[int]]:
    unread = {r[0] for r in conn.execute("SELECT contact_id FROM conversations WHERE client_id = ? AND unread > 0",
                                         (client_id,))}
    sol = {r[0] for r in conn.execute(
        "SELECT c.contact_id FROM ai_reply_jobs j JOIN conversations c ON c.id = j.conversation_id "
        "WHERE j.client_id = ? AND j.status = 'suggested'", (client_id,))}
    agent = {r[0] for r in conn.execute("SELECT contact_id FROM agent_jobs WHERE client_id = ? AND status = 'draft'",
                                        (client_id,))}
    return unread, sol, agent


def waiting_count(crm: Any, actor: Any, agency_id: int, client_id: int) -> int:
    """How many customers "Waiting for you" holds in all (polish batch review I1: three small reads, no per row work)."""
    def go(conn: sqlite3.Connection, p: Any) -> int:
        if "message.read" not in p.allowed:
            from gambit.crm.errors import Forbidden
            raise Forbidden("message.read")
        unread, sol, agent = _waiting_people(conn, client_id)
        return len(unread | sol | agent)
    return crm._read(actor, agency_id, go, client_id=client_id)


def waiting(crm: Any, actor: Any, agency_id: int, client_id: int, limit: int = 20) -> list[dict[str, Any]]:
    """The Answer page's "Waiting for you" list (UI revamp 3a, spec 8.6): one row per customer the Answer tile counts
    (an unread conversation, a waiting Sol suggestion or a waiting agent draft), newest first, with the flags ``sol``,
    ``agent`` and ``unread``. ``conversation_id`` is None for an agent draft to someone with no conversation yet.
    Needs ``message.read``; a hidden or other agency's client raises ``NotFound`` through ``crm._read``."""
    def go(conn: sqlite3.Connection, p: Any) -> list[dict[str, Any]]:
        if "message.read" not in p.allowed:
            from gambit.crm.errors import Forbidden
            raise Forbidden("message.read")
        unread, sol, agent = _waiting_people(conn, client_id)
        people = unread | sol | agent
        if not people:
            return []
        marks = _marks(people)
        rows = conn.execute(
            "SELECT c.id AS contact_id, c.first_name, c.last_name, c.company, c.email, c.phone, v.id AS conversation_id, "
            "v.last_message_at, (SELECT body FROM messages m WHERE m.conversation_id = v.id ORDER BY m.at DESC, m.id DESC "
            "LIMIT 1) AS preview FROM contacts c LEFT JOIN conversations v ON v.contact_id = c.id AND v.client_id = ? "
            f"WHERE c.client_id = ? AND c.id IN ({marks}) ORDER BY COALESCE(v.last_message_at, '') DESC, c.id DESC LIMIT ?",
            (client_id, client_id, *people, limit)).fetchall()
        zone = conn.execute("SELECT timezone FROM client_accounts WHERE id = ?", (client_id,)).fetchone()[0]
        newest = _newest_from_customer(conn, [r["conversation_id"] for r in rows if r["conversation_id"] is not None])
        return [{"contact_id": r["contact_id"], "conversation_id": r["conversation_id"], "name": _person(r),
                 "preview": _what_they_did(newest[r["conversation_id"]], zone or "America/Los_Angeles")
                 if r["conversation_id"] in newest else "", "at": r["last_message_at"] or "",
                 "unread": r["contact_id"] in unread, "sol": r["contact_id"] in sol, "agent": r["contact_id"] in agent}
                for r in rows]
    return crm._read(actor, agency_id, go, client_id=client_id)


def find(crm: Any, actor: Any, agency_id: int, words: str, limit: int = 20) -> list[dict[str, Any]]:
    """Customers matching ``words`` across the member's visible clients, in client name order, at most ``limit`` rows:
    ``{"client_id", "client_name", "contact"}`` (``contact`` as ``CrmService.list_contacts`` gives it)."""
    out: list[dict[str, Any]] = []
    for client in crm.visible_clients(actor, agency_id):
        if len(out) >= limit:
            break
        found, _total = crm.list_contacts(actor, agency_id, client["id"], q=words, page=1)
        for contact in found[:limit - len(out)]:
            out.append({"client_id": client["id"], "client_name": client["name"], "contact": contact})
    return out


# ---- Needs you (spec sections 4.2, 7 and 8.2; R27) ----

TEXT_ROW = 80   # characters of a customer's text shown on a row


def _marks(ids: Any) -> str:
    return ",".join("?" * len(ids))


def _person(row: Any) -> str:
    """A customer's name as the inbox shows it."""
    return f"{row['first_name']} {row['last_name']}".strip() or row["company"] or row["email"] or row["phone"] or ""


def _naive_utc(text: str) -> datetime:
    from gambit.crm.service import _when
    return _when(text).astimezone(UTC).replace(tzinfo=None)


def _row(kind: str, client: Any, title: str, detail: str, icon: str, button: str, endpoint: str,
         values: dict[str, Any], anchor: str = "") -> dict[str, Any]:
    return {"kind": kind, "client_id": client["id"] if client is not None else None,
            "client_name": client["name"] if client is not None else "", "title": title, "detail": detail, "icon": icon,
            "button": button, "endpoint": endpoint, "values": values, "anchor": anchor}


_NEWEST = ("SELECT * FROM (SELECT at, id, body AS what, 'text' AS kind, 0 AS rank FROM messages WHERE conversation_id = ? "
           "AND direction = 'in' ORDER BY at DESC, id DESC LIMIT 1) "
           "UNION ALL SELECT * FROM (SELECT at, id, body, 'text', 1 FROM chat_messages WHERE conversation_id = ? "
           "AND direction = 'in' ORDER BY at DESC, id DESC LIMIT 1) "
           "UNION ALL SELECT * FROM (SELECT at, id, outcome, 'call', 2 FROM calls WHERE conversation_id = ? "
           "AND direction = 'in' ORDER BY at DESC, id DESC LIMIT 1) ORDER BY rank")


def _newest_from_customer(conn: sqlite3.Connection, conversation_ids: list[int]) -> dict[int, tuple[datetime, str, str]]:
    """Per conversation, the newest thing the customer did: (when, "text" or "call", the words or the call outcome).
    One small query per conversation: its newest inbound text, chat message and call (each ``LIMIT 1``; texts use the
    ``messages_conversation`` index), so a long history is never loaded. Called only for the rows that are shown."""
    newest: dict[int, tuple[datetime, str, str]] = {}
    for cid in conversation_ids:
        for r in conn.execute(_NEWEST, (cid, cid, cid)):
            when = _naive_utc(r["at"])
            if cid not in newest or when >= newest[cid][0]:   # a tie goes to the later kind, as before
                newest[cid] = (when, r["kind"], r["what"])
    return newest


def _what_they_did(found: tuple[datetime, str, str] | None, zone: str) -> str:
    from gambit.capture import availability
    if found is None:
        return "Reached out online"
    when, kind, what = found
    if kind == "text":
        return what[:TEXT_ROW]
    label = availability.local_label(when, zone)
    return f"Missed call at {label}" if what in ("missed", "voicemail") else f"Called at {label}"


def needs_you(crm: Any, actor: Any, agency_id: int, client_ids: Any, features: Features, now: str, limit: int = 5,
              setup_row: dict[str, Any] | None = None) -> dict[str, Any]:
    """The Needs you rows for the given clients: ``{"rows": [...], "more": n}``. Kinds in this order: New message, Sol
    reply, agent draft, missed call, late invoice, approval (the owner's Direction A ruling puts late invoices before
    approvals). ``limit`` caps the kind rows; ``setup_row`` (the Home's Set up row, given only while steps are left and
    the member can set up) takes one of the ``limit`` places (finding 12: 5 rows in all at limit 5).
    ``more`` is every kind row not shown. ``now`` is the store clock (an ISO stamp); each client's local date is worked
    out from it. Reads only: old approvals are left for the approvals page to expire."""
    from gambit.capture import availability
    from gambit.crm.service import APPROVAL_DAYS, _days_between

    def go(conn: sqlite3.Connection, p: Any) -> list[dict[str, Any]]:
        wanted = {int(i) for i in client_ids}
        if p.clients is not None:
            wanted &= set(p.clients)
        clients = {r["id"]: r for r in conn.execute(
            "SELECT id, name, timezone FROM client_accounts WHERE agency_id = ? AND archived_at = ''", (agency_id,))
            if r["id"] in wanted}
        if not clients:
            return []
        ids = sorted(clients)
        marks = _marks(ids)
        zone = {i: c["timezone"] or "America/Los_Angeles" for i, c in clients.items()}
        now_at = _naive_utc(now)
        rows: list[dict[str, Any]] = []
        later: dict[int, tuple[int, str]] = {}   # rows whose detail line waits until we know they are shown
        shown_conversations: set[int] = set()
        can_read = features.messaging and "message.read" in p.allowed
        can_draft = features.messaging and "message.send" in p.allowed and not p.is_agent
        who = "c.first_name, c.last_name, c.company, c.email, c.phone"
        select = f"SELECT v.id, v.client_id, v.contact_id, {who} FROM conversations v JOIN contacts c ON c.id = v.contact_id "
        sol_conversations = {r[0] for r in conn.execute(
            f"SELECT conversation_id FROM ai_reply_jobs WHERE status = 'suggested' AND client_id IN ({marks})", ids)}
        draft_contacts = {(r[0], r[1]) for r in conn.execute(
            f"SELECT client_id, contact_id FROM agent_jobs WHERE status = 'draft' AND client_id IN ({marks})", ids)}

        if can_read:   # New message (R27): unread, and no waiting Sol suggestion or agent draft
            found = [r for r in conn.execute(
                select + f"WHERE v.client_id IN ({marks}) AND v.unread > 0 ORDER BY v.last_message_at, v.id", ids)
                if r["id"] not in sol_conversations and (r["client_id"], r["contact_id"]) not in draft_contacts]
            for r in found:
                shown_conversations.add(r["id"])
                rows.append(_row("new_message", clients[r["client_id"]], _person(r), "", "chat", "Answer",
                                 "agency_conversation", {"client_id": r["client_id"], "conversation_id": r["id"]}, "#reply"))
                later[id(rows[-1])] = (r["id"], zone[r["client_id"]])

        if can_draft:   # Sol reply, then agent drafts
            jobs = conn.execute(
                select + "JOIN (SELECT conversation_id, MIN(created_at) AS first_at FROM ai_reply_jobs WHERE status = "
                f"'suggested' AND client_id IN ({marks}) GROUP BY conversation_id) j ON j.conversation_id = v.id "
                "ORDER BY j.first_at, v.id", ids).fetchall()
            for r in jobs:
                shown_conversations.add(r["id"])   # one row per conversation: no Missed call row as well
                rows.append(_row("sol_reply", clients[r["client_id"]], _person(r), "", "chat", "Check and send",
                                 "agency_conversation", {"client_id": r["client_id"], "conversation_id": r["id"]}, "#draft"))
                later[id(rows[-1])] = (r["id"], zone[r["client_id"]])
            seen: set[tuple[int, int]] = set()   # one row per customer, the oldest draft
            for r in conn.execute(
                    f"SELECT j.client_id, j.contact_id, w.name AS flow, {who}, (SELECT v.id FROM conversations v WHERE "
                    "v.client_id = j.client_id AND v.contact_id = j.contact_id) AS conversation_id FROM agent_jobs j "
                    "JOIN contacts c ON c.id = j.contact_id JOIN workflows w ON w.id = j.workflow_id "
                    f"WHERE j.status = 'draft' AND j.client_id IN ({marks}) ORDER BY j.created_at, j.id", ids):
                key = (r["client_id"], r["contact_id"])
                if r["conversation_id"] is not None:   # one row per conversation: no Missed call row as well
                    shown_conversations.add(r["conversation_id"])
                if key in seen or r["conversation_id"] in sol_conversations:   # Sol's draft shows first (R25)
                    continue
                seen.add(key)
                detail = f"Agent draft: {r['flow']}"
                if r["conversation_id"] is None:
                    rows.append(_row("agent_draft", clients[r["client_id"]], _person(r), detail, "mail", "Check and send",
                                     "agency_ai_agents", {"client_id": r["client_id"]}))
                else:
                    rows.append(_row("agent_draft", clients[r["client_id"]], _person(r), detail, "mail", "Check and send",
                                     "agency_conversation", {"client_id": r["client_id"],
                                                             "conversation_id": r["conversation_id"]}, "#draft"))

        if can_read:   # Missed call: the newest in the last 48 hours, with no later call out or text from a member
            cutoff = now_at - timedelta(hours=48)
            latest: dict[int, datetime] = {}
            window = (cutoff - timedelta(days=1)).isoformat(timespec="seconds")   # a rough cut in SQL; exact check below
            for r in conn.execute(
                    "SELECT conversation_id, at FROM calls WHERE direction = 'in' AND outcome IN ('missed', 'voicemail') "
                    f"AND conversation_id IS NOT NULL AND client_id IN ({marks}) AND substr(at, 1, 19) >= ? "
                    "ORDER BY at, id", [*ids, window]):
                when = _naive_utc(r["at"])
                if cutoff <= when <= now_at and r["conversation_id"] not in shown_conversations:
                    latest[r["conversation_id"]] = when
            if latest:
                conv_marks = _marks(list(latest))
                answered: set[int] = set()
                for r in conn.execute(
                        f"SELECT conversation_id, at FROM calls WHERE direction = 'out' AND conversation_id IN ({conv_marks}) "
                        "UNION ALL SELECT conversation_id, at FROM messages WHERE direction = 'out' AND actor LIKE 'user:%' "
                        "AND status NOT IN ('cancelled', 'failed', 'undelivered') "   # never reached them
                        f"AND conversation_id IN ({conv_marks})", [*latest, *latest]):
                    if _naive_utc(r["at"]) > latest[r["conversation_id"]]:
                        answered.add(r["conversation_id"])
                for when, cid in sorted((w, c) for c, w in latest.items() if c not in answered):
                    r = conn.execute(select + "WHERE v.id = ?", (cid,)).fetchone()
                    rows.append(_row("missed_call", clients[r["client_id"]], _person(r),
                                     f"Missed call at {availability.local_label(when, zone[r['client_id']])}", "phone",
                                     "Call back or text", "agency_conversation",
                                     {"client_id": r["client_id"], "conversation_id": cid}))

        if features.money and "billing.manage" in p.allowed:   # Late invoice (R26)
            for r in conn.execute(   # the customer who owes is joined here: one query, not one per invoice
                    "SELECT i.id, i.client_id, i.number, i.due_date, i.total_cents, i.to_email, c.id AS contact_id, "
                    "c.first_name, c.last_name, c.company, c.email, c.phone FROM invoices i LEFT JOIN contacts c ON c.id = "
                    "(SELECT x.id FROM contacts x WHERE x.client_id = i.client_id AND x.email <> '' "
                    "AND lower(x.email) = lower(i.to_email) ORDER BY x.id LIMIT 1) "
                    f"WHERE i.status = 'sent' AND i.due_date <> '' AND i.client_id IN ({marks}) ORDER BY i.due_date, i.id",
                    ids):
                try:
                    late = (today_for({"timezone": zone[r["client_id"]]}, now) - date.fromisoformat(r["due_date"])).days
                except ValueError:
                    continue
                if late < 1:
                    continue
                name = (_person(r) if r["contact_id"] is not None else "") or r["to_email"]   # never the business's own name
                days = f"{late} day{'' if late == 1 else 's'}"
                rows.append(_row("late_invoice", clients[r["client_id"]], f"Invoice {r['number']}",
                                 f"${r['total_cents'] / 100:,.2f}{f' for {name}' if name else ''}, {days} late", "money", "Remind",
                                 "agency_invoice", {"client_id": r["client_id"], "invoice_id": r["id"]}))

        if "approval.decide" in p.allowed:   # Approval: its own SELECT, so a Home GET writes nothing
            for r in conn.execute(
                    "SELECT id, client_id, created_at FROM approvals WHERE agency_id = ? AND status = 'pending' AND "
                    f"(client_id IS NULL OR client_id IN ({marks})) ORDER BY created_at, id", [agency_id, *ids]):
                if _days_between(r["created_at"], now) < APPROVAL_DAYS:
                    rows.append(_row("approval", clients.get(r["client_id"]), "Approval needed", "Waiting for you to decide",
                                     "ok", "Decide", "agency_approvals", {}))
        drawn = [r for r in rows[:cap] if id(r) in later]   # detail lines only for the rows that are shown
        newest = _newest_from_customer(conn, [later[id(r)][0] for r in drawn])
        for r in drawn:
            cid, where = later[id(r)]
            r["detail"] = _what_they_did(newest.get(cid), where)
        return rows

    cap = max(0, limit - (1 if setup_row is not None else 0))
    every = crm._read(actor, agency_id, go)
    shown = every[:cap]
    return {"rows": shown + ([setup_row] if setup_row is not None else []), "more": len(every) - len(shown)}

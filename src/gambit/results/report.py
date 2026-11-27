"""Results reports (project 6): what Solwise recorded for one client in a period, as numbers a business owner reads at a
glance, sent by email on a press or monthly. Every count is for this client only. The cost line is for owners and
admins. Times are compared as naive UTC (each table keeps its own stamp style, so the first 19 characters are used)."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Any

from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid
from gambit.crm.service import CrmService, Principal
from gambit.messaging import notify

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
LABELS = (("calls", "Calls"), ("missed", "Calls the business missed"), ("ai_calls", "Answered by the AI receptionist"),
          ("voicemails", "Voicemails"), ("texts_received", "Texts received"), ("texts_sent", "Texts sent"),
          ("emails_received", "Emails received"), ("emails_sent", "Emails sent"), ("forms", "Forms sent in"),
          ("chats", "Website chats"), ("bookings", "Bookings made online"), ("completed", "Jobs done"),
          ("no_shows", "No shows"), ("new_contacts", "New contacts"), ("deals_won", "Deals won"),
          ("reviews_asked", "Review requests sent"))


def _period(start: str, end: str) -> tuple[str, str]:
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        raise Invalid("Pick the dates for the report.") from None
    if last <= first or (last - first).days > 400:
        raise Invalid("Pick a period of up to a year.")
    return first.isoformat() + "T00:00:00", last.isoformat() + "T00:00:00"


def preset(name: str, today: date) -> tuple[str, str]:
    """(start, end) dates, end not included: this month, last month, the last 7 days."""
    first = today.replace(day=1)
    if name == "last_month":
        prev = (first - timedelta(days=1)).replace(day=1)
        return prev.isoformat(), first.isoformat()
    if name == "week":
        return (today - timedelta(days=6)).isoformat(), (today + timedelta(days=1)).isoformat()
    nxt = (first + timedelta(days=32)).replace(day=1)
    return first.isoformat(), nxt.isoformat()


def _count(conn: sqlite3.Connection, sql: str, *args: Any) -> int:
    return int(conn.execute(sql, args).fetchone()[0] or 0)


# review M6: a reply still waiting for a member's approval has not answered anyone yet
AI_REPLIES_SQL = ("SELECT COUNT(*) FROM ai_reply_jobs WHERE client_id = ? AND status = 'sent' AND "
                  "reason != 'waiting for a member''s approval' AND {between}")


def _numbers(conn: sqlite3.Connection, client_id: int, lo: str, hi: str) -> dict[str, int]:
    between = "substr({col}, 1, 19) >= ? AND substr({col}, 1, 19) < ?"
    w = lambda col: between.format(col=col)   # noqa: E731
    n: dict[str, int] = {}
    n["calls"] = _count(conn, f"SELECT COUNT(*) FROM calls WHERE client_id = ? AND {w('at')}", client_id, lo, hi)
    n["missed"] = _count(conn, f"SELECT COUNT(*) FROM calls WHERE client_id = ? AND outcome IN ('missed', 'voicemail', "
                               f"'retell') AND {w('at')}", client_id, lo, hi)
    n["voicemails"] = _count(conn, f"SELECT COUNT(*) FROM calls WHERE client_id = ? AND outcome = 'voicemail' AND {w('at')}",
                             client_id, lo, hi)
    n["ai_calls"] = _count(conn, f"SELECT COUNT(*) FROM ai_calls WHERE client_id = ? AND {w('at')}", client_id, lo, hi)
    for channel, word in (("sms", "texts"), ("email", "emails")):
        n[f"{word}_received"] = _count(conn, f"SELECT COUNT(*) FROM messages WHERE client_id = ? AND channel = ? AND "
                                             f"direction = 'in' AND {w('at')}", client_id, channel, lo, hi)
        n[f"{word}_sent"] = _count(conn, f"SELECT COUNT(*) FROM messages WHERE client_id = ? AND channel = ? AND direction = "
                                         f"'out' AND status IN ('sent', 'delivered') AND {w('at')}", client_id, channel, lo, hi)
    n["forms"] = _count(conn, f"SELECT COUNT(*) FROM form_submissions WHERE client_id = ? AND {w('at')}", client_id, lo, hi)
    n["chats"] = _count(conn, f"SELECT COUNT(DISTINCT conversation_id) FROM chat_messages WHERE client_id = ? AND "
                              f"direction = 'in' AND {w('at')}", client_id, lo, hi)
    n["bookings"] = _count(conn, f"SELECT COUNT(*) FROM appointments WHERE client_id = ? AND source = 'booking' AND "
                                 f"{w('created_at')}", client_id, lo, hi)
    n["completed"] = _count(conn, f"SELECT COUNT(*) FROM appointments WHERE client_id = ? AND status = 'completed' AND "
                                  f"{w('start_utc')}", client_id, lo, hi)
    n["no_shows"] = _count(conn, f"SELECT COUNT(*) FROM appointments WHERE client_id = ? AND status = 'no_show' AND "
                                 f"{w('start_utc')}", client_id, lo, hi)
    n["new_contacts"] = _count(conn, f"SELECT COUNT(*) FROM contacts WHERE client_id = ? AND {w('created_at')}", client_id, lo, hi)
    n["deals_won"] = _count(conn, f"SELECT COUNT(*) FROM opportunities WHERE client_id = ? AND status = 'won' AND "
                                  f"{w('closed_at')}", client_id, lo, hi)
    n["won_cents"] = _count(conn, f"SELECT COALESCE(SUM(value_cents), 0) FROM opportunities WHERE client_id = ? AND status = "
                                  f"'won' AND {w('closed_at')}", client_id, lo, hi)
    # value lift (2026-11-26): what the AI did, from its own records
    n["ai_replies"] = _count(conn, AI_REPLIES_SQL.format(between=w("updated_at")), client_id, lo, hi)
    n["agent_sent"] = _count(conn, f"SELECT COUNT(*) FROM agent_jobs WHERE client_id = ? AND status = 'sent' AND "
                                   f"{w('updated_at')}", client_id, lo, hi)
    link = conn.execute("SELECT review_link FROM review_settings WHERE client_id = ?", (client_id,)).fetchone()
    n["reviews_asked"] = _count(conn, f"SELECT COUNT(*) FROM messages WHERE client_id = ? AND direction = 'out' AND "
                                      f"instr(body, ?) > 0 AND {w('at')}", client_id, link[0], lo, hi) \
        if link and link[0] else 0
    return n


def build(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, start: str, end: str) -> dict[str, Any]:
    lo, hi = _period(start, end)

    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        client = dict(crm._client(conn, p, client_id))
        out: dict[str, Any] = {"client": client, "start": start, "end": end, "numbers": _numbers(conn, client_id, lo, hi)}
        if not p.is_agent and "messaging.setup" in p.allowed:   # what it cost: owners and admins only
            months = sorted({lo[:7], (datetime.fromisoformat(hi) - timedelta(seconds=1)).isoformat()[:7]})
            out["cost_micro"] = _count(conn, "SELECT COALESCE(SUM(cost_micro), 0) FROM usage WHERE client_id = ? AND month "
                                             "BETWEEN ? AND ?", client_id, months[0], months[-1])
            out["cost_months"] = months
        return out
    return crm._read(actor, agency_id, go, client_id=client_id)


WINS = (("ai_calls", "calls answered by the AI receptionist", "call answered by the AI receptionist"),
        ("ai_replies", "customer messages answered by AI", "customer message answered by AI"),
        ("agent_sent", "follow ups sent by AI agents", "follow up sent by AI agents"),
        ("bookings", "jobs booked online", "job booked online"), ("completed", "jobs done", "job done"),
        ("reviews_asked", "customers asked for a review", "customer asked for a review"),
        ("deals_won", "deals won", "deal won"))   # (key, many, one): the singular sits beside its plural


def wins(n: dict[str, int]) -> list[tuple[int, str]]:
    """Value lift (2026-11-26): what Solwise did for the business, recorded numbers only, the ones above zero."""
    out = [(int(n.get(k) or 0), many, one) for k, many, one in WINS]
    return [(v, one if v == 1 else many) for v, many, one in out if v > 0]


def as_text(found: dict[str, Any], url: str = "") -> str:
    n = found["numbers"]
    end = (date.fromisoformat(found["end"]) - timedelta(days=1)).isoformat()
    lines = [f"Results for {found['client']['name']}, {found['start']} to {end}", ""]
    did = wins(n)
    if did:
        lines += ["What we did for you:"] + [f"  {v} {w}" for v, w in did] + [""]
    for key, label in LABELS:
        if key == "deals_won":
            lines.append(f"{label}: {n[key]} (${n['won_cents'] / 100:,.0f})")
        else:
            lines.append(f"{label}: {n[key]}")
    if url:
        lines += ["", f"More detail: {url}"]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ settings and sending
def _require_admin(p: Principal) -> None:
    if p.is_agent or "messaging.setup" not in p.allowed:
        raise Forbidden("messaging.setup")


def set_reporting(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, summary_email: str, report_email: str,
                  monthly: bool) -> None:
    emails = [(summary_email or "").strip().lower(), (report_email or "").strip().lower()]
    if any(e and not _EMAIL.match(e) for e in emails):
        raise Invalid("That email does not look right.")

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        _require_admin(p)
        crm._client(conn, p, client_id)
        conn.execute("INSERT INTO client_reporting (client_id, agency_id, summary_email, report_email, monthly, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(client_id) DO UPDATE SET summary_email = excluded.summary_email, "
                     "report_email = excluded.report_email, monthly = excluded.monthly, updated_at = excluded.updated_at",
                     (client_id, agency_id, emails[0], emails[1], int(bool(monthly)), crm._now()))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="client.update",
                 target_type="client", target_id=client_id, summary="Report settings changed")
    crm._run(actor, agency_id, "client.update", client_id=client_id, apply=go)


def reporting(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> dict[str, Any]:
    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        row = conn.execute("SELECT summary_email, report_email, monthly FROM client_reporting WHERE client_id = ?",
                           (client_id,)).fetchone()
        return dict(row) if row else {"summary_email": "", "report_email": "", "monthly": 0}
    return crm._read(actor, agency_id, go, client_id=client_id)


def _stamp_now(crm: CrmService) -> str:
    return datetime.fromisoformat(crm._now().replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None,
                                                                                            microsecond=0).isoformat()


def email_report(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, start: str, end: str, url: Any) -> str:
    def allowed(conn: sqlite3.Connection, p: Principal) -> None:
        _require_admin(p)   # sending goes outside the agency: owners and admins only, like the settings
    crm._read(actor, agency_id, allowed, client_id=client_id)
    found = build(crm, actor, agency_id, client_id, start=start, end=end)
    settings = reporting(crm, actor, agency_id, client_id)
    if not settings["report_email"]:
        raise Invalid("Add the address that gets the report first.")
    with crm.transaction() as conn:
        notify.queue_notice(conn, agency_id, client_id, to=settings["report_email"],
                            subject=f"{found['client']['name']}: your results", body=as_text(found),
                            key=f"report:{client_id}:{start}:{end}:{_stamp_now(crm)}", now=_stamp_now(crm))
    return settings["report_email"]


def monthly(msg: Any) -> None:
    """On the first days of a month, last month's report to each client that asked for it (once a month)."""
    crm = msg.crm
    today = datetime.fromisoformat(_stamp_now(crm)).date()
    month = today.strftime("%Y-%m")
    start, end = preset("last_month", today)
    with crm._reading() as conn:
        due = [dict(r) for r in conn.execute("SELECT r.client_id, r.agency_id, r.report_email, c.name FROM client_reporting r "
                                             "JOIN client_accounts c ON c.id = r.client_id WHERE r.monthly = 1 AND "
                                             "r.report_email <> '' AND r.last_sent_month <> ? AND c.archived_at = ''", (month,))]
    for row in due:
        with crm.transaction() as conn:
            lo, hi = _period(start, end)
            found = {"client": {"name": row["name"]}, "start": start, "end": end,
                     "numbers": _numbers(conn, row["client_id"], lo, hi)}
            notify.queue_notice(conn, row["agency_id"], row["client_id"], to=row["report_email"],
                                subject=f"{row['name']}: your results for {start[:7]}", body=as_text(found),
                                key=f"monthly:{row['client_id']}:{month}", now=_stamp_now(crm))
            conn.execute("UPDATE client_reporting SET last_sent_month = ? WHERE client_id = ?", (month, row["client_id"]))

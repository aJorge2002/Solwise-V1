"""Monthly client reports (Stage 7, 2026-11-27; plan docs/superpowers/plans/2026-11-27-monthly-results.md).

``draft_due``: on days 1 to 7 of a month, one draft per active, non sample client for the month before, from the numbers
the results report already counts. Never sends. ``ready``: the drafts an owner or admin may see. ``send``: on a member's
press only, the report to the client's login email (or the report address) through the existing notice path."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, datetime
from typing import Any

from gambit.crm import phases
from gambit.crm.errors import Invalid, NotFound
from gambit.messaging import notify
from gambit.results import report

CATCH_UP_DAYS = 7
FAILED = ("failed", "cancelled", "undelivered")   # a delivery that did not go: Send again   # the server may be down on the 1st; later in the month a draft would be stale news
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


def month_words(month: str) -> str:
    year, number = month.split("-")
    return f"{MONTHS[int(number) - 1]} {year}"


def day_words(stamp: str) -> str:
    """Review M7: "2026-12-01..." as "December 1, 2026"."""
    try:
        day = date.fromisoformat(str(stamp)[:10])
    except ValueError:
        return ""
    return f"{MONTHS[day.month - 1]} {day.day}, {day.year}"


def draft_due(crm: Any, today: date | None = None) -> int:
    """Draft last month's report for every active client that has none. Returns how many were made."""
    day = today or datetime.fromisoformat(report._stamp_now(crm)).date()
    if day.day > CATCH_UP_DAYS:
        return 0
    start, end = report.preset("last_month", day)
    month = start[:7]
    lo, hi = report._period(start, end)
    made = 0
    working = ",".join(f"'{phase}'" for phase in phases.WORKING)
    with crm._reading() as conn:
        # review I3: working clients who were clients before the month ended; I4: not those on the automatic email
        due = [dict(r) for r in conn.execute(
            "SELECT c.id, c.agency_id FROM client_accounts c WHERE c.archived_at = '' AND "
            f"c.phase IN ({working}) AND substr(c.created_at, 1, 10) < ? AND NOT EXISTS (SELECT 1 FROM "
            "results_drafts d WHERE d.client_id = c.id AND d.month = ?) AND c.id NOT IN (SELECT sample_client_id FROM "
            "agency_onboarding WHERE sample_client_id IS NOT NULL) AND c.id NOT IN (SELECT client_id FROM "
            "client_reporting WHERE monthly = 1 AND report_email <> '') ORDER BY c.id", (end, month))]
    for row in due:
        with crm.transaction() as conn:
            numbers = report._numbers(conn, row["id"], lo, hi)
            made += conn.execute(
                "INSERT OR IGNORE INTO results_drafts (agency_id, client_id, month, start, end, numbers, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", (row["agency_id"], row["id"], month, start, end, json.dumps(numbers),
                                                 crm._now())).rowcount
    return made


def draft_job(msg: Any) -> None:
    """The worker's periodic job (beside the existing monthly report)."""
    draft_due(msg.crm)


def ready(crm: Any, actor: Any, agency_id: int) -> list[dict[str, Any]]:
    """Every draft waiting to be sent, and those of the newest month already sent, of the member's visible clients,
    newest month first (review I2: no cap that would hide a ready report). Owners and admins only. A sent one whose
    delivery failed can be sent again (review I1)."""
    def go(conn: sqlite3.Connection, p: Any) -> list[dict[str, Any]]:
        report._require_admin(p)
        newest = conn.execute("SELECT MAX(month) FROM results_drafts WHERE agency_id = ?", (agency_id,)).fetchone()[0]
        found = conn.execute(
            "SELECT d.*, c.name AS client_name, o.status AS went FROM results_drafts d JOIN client_accounts c ON "
            "c.id = d.client_id LEFT JOIN outbox o ON d.outbox_key <> '' AND o.idempotency_key = 'notice:' || d.outbox_key "
            "WHERE d.agency_id = ? AND c.archived_at = '' AND (d.status = 'ready' OR d.month = ?) "
            "ORDER BY d.month DESC, lower(c.name), d.id", (agency_id, newest or "")).fetchall()
        out = []
        for r in found:
            if p.clients is not None and r["client_id"] not in p.clients:
                continue
            numbers = json.loads(r["numbers"] or "{}")
            out.append({**dict(r), "numbers": numbers, "month_words": month_words(r["month"]),
                        "wins": report.wins(numbers)[:3], "sent_words": day_words(r["sent_at"]),
                        "did_not_go": r["status"] == "sent" and r["went"] in FAILED})
        return out
    return crm._read(actor, agency_id, go)


def _login_email(conn: sqlite3.Connection, agency_id: int, client_id: int) -> str:
    row = conn.execute(   # review M6: a client login that joined (an invite never taken may be mistyped)
        "SELECT m.email FROM members m JOIN member_clients x ON x.member_id = m.id WHERE m.agency_id = ? AND "
        "m.role = 'client' AND x.client_id = ? AND m.joined_at <> '' ORDER BY m.id LIMIT 1",
        (agency_id, client_id)).fetchone()
    return row[0] if row else ""


def send(crm: Any, actor: Any, agency_id: int, draft_id: int, *, app_link: Any) -> str:
    """Send one draft to its client, on the member's press. ``app_link(client_id)`` is the client's app address.
    Returns the address it went to; raises ``Invalid`` with what to do when it cannot go, ``NotFound`` when the draft is
    not this member's to see."""
    with crm.transaction() as conn:
        p = crm._principal(conn, actor, agency_id)
        if not p.allowed:
            raise NotFound()
        report._require_admin(p)
        d = conn.execute("SELECT * FROM results_drafts WHERE id = ? AND agency_id = ?", (draft_id, agency_id)).fetchone()
        if d is None:
            raise NotFound()
        client = crm._client(conn, p, d["client_id"])   # a hidden client: NotFound
        if client["archived_at"]:
            raise NotFound()
        if d["status"] == "sent":
            went = conn.execute("SELECT status FROM outbox WHERE idempotency_key = ?",
                                (f"notice:{d['outbox_key']}",)).fetchone()
            if went is None or went[0] not in FAILED:   # review I1: only one that did not go may go again
                raise Invalid(f"Already sent to {d['sent_to']} on {day_words(d['sent_at'])}. Nothing was sent again.")
        sender = conn.execute("SELECT sender_email FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()
        if sender is None or not sender[0]:   # review I1: without it the email fails after the page says sent
            raise Invalid("Set up your sending address first (Set up, then Email), then send the report. Nothing was sent.")
        to = _login_email(conn, agency_id, d["client_id"])
        if not to:
            row = conn.execute("SELECT report_email FROM client_reporting WHERE client_id = ?", (d["client_id"],)).fetchone()
            to = row[0] if row and row[0] else ""
        if not to:
            raise Invalid("Invite the business owner to their app, or add a report address in this client's report "
                          "settings, then send it.")
        lo, hi = report._period(d["start"], d["end"])   # review M10: the numbers as they are now, as Open shows
        numbers = report._numbers(conn, d["client_id"], lo, hi)
        found = {"client": {"name": client["name"]}, "start": d["start"], "end": d["end"], "numbers": numbers}
        now = crm._now()
        key = f"results:{d['id']}:{uuid.uuid4().hex[:12]}"   # each try its own key (a failed one may go again)
        notify.queue_notice(conn, agency_id, d["client_id"], to=to,
                            subject=f"{client['name']}: your results for {month_words(d['month'])}",
                            body=report.as_text(found, app_link(d["client_id"])), key=key, now=report._stamp_now(crm))
        conn.execute("UPDATE results_drafts SET status = 'sent', sent_at = ?, sent_to = ?, sent_by = ?, outbox_key = ?, "
                     "numbers = ? WHERE id = ?", (now, to, str(actor), key, json.dumps(numbers), d["id"]))
        crm._log(conn, agency_id=agency_id, client_id=d["client_id"], batch_id=uuid.uuid4().hex, actor=str(actor),
                 action="report.send", target_type="client", target_id=d["client_id"],
                 summary=f"Results for {month_words(d['month'])} sent")
        return to

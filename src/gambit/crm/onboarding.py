"""A new agency's first run (Stage 2, 2026-11-27; plan docs/superpowers/plans/2026-11-27-first-run-wins.md).

The Get started card's four steps tick from real data only (never from the sample), and Dismiss hides the card for good.
The sample client ("Valley Plumbing (Sample)") shows every page filled in. It is written straight into crm.db in one
transaction, so no automation, agent, booking notice or activity line fires; it has no workflows, booking types, AI or
report settings and no consents, its emails are @example.com and its phones 555 numbers, and its invoice is already paid.
It never counts toward limits (``service._SAMPLE_IDS``) and one press removes all of it. Logs name ids only."""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from gambit.crm.store import unique_slug

log = logging.getLogger(__name__)

SAMPLE_NAME = "Valley Plumbing (Sample)"
STEP_KEYS = ("leads", "email", "client", "turn_on")
_PEOPLE = (("Maria", "Lopez", "maria.lopez@example.com", "+15595550101"),
           ("James", "Chen", "james.chen@example.com", "+15595550102"),
           ("Priya", "Patel", "priya.patel@example.com", "+15595550103"))


def _row(conn: Any, agency_id: int) -> Any:
    return conn.execute("SELECT * FROM agency_onboarding WHERE agency_id = ?", (agency_id,)).fetchone()


def _mark(conn: Any, agency_id: int, now: str, **fields: Any) -> None:
    conn.execute("INSERT INTO agency_onboarding (agency_id, updated_at) VALUES (?, ?) ON CONFLICT (agency_id) DO NOTHING",
                 (agency_id, now))
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE agency_onboarding SET {sets}, updated_at = ? WHERE agency_id = ?", (*fields.values(), now, agency_id))


def is_sample(conn: Any, client_id: int) -> bool:
    """Whether a client is a sample (review I2: notices, invoice emails and pay links check this)."""
    return conn.execute("SELECT 1 FROM agency_onboarding WHERE sample_client_id = ?", (client_id,)).fetchone() is not None


def sample_id(svc: Any, agency_id: int) -> int | None:
    with svc.transaction() as conn:
        row = _row(conn, agency_id)
        return int(row["sample_client_id"]) if row is not None and row["sample_client_id"] is not None else None


def dismiss(svc: Any, agency_id: int) -> None:
    with svc.transaction() as conn:
        _mark(conn, agency_id, svc._now(), dismissed_at=svc._now())


def steps(svc: Any, agency_id: int, *, leads: int, sent: int) -> list[dict[str, Any]]:
    """The four steps, each with ``done`` from real data. ``leads`` and ``sent`` are the member's own counts from Leads."""
    with svc.transaction() as conn:
        mark = _row(conn, agency_id)
        sample = mark["sample_client_id"] if mark is not None else None
        real = [int(r[0]) for r in conn.execute("SELECT id FROM client_accounts WHERE agency_id = ? AND id IS NOT ?",
                                                (agency_id, sample))]
        turned_on = False
        if real:
            marks = ",".join("?" * len(real))
            turned_on = bool(conn.execute(
                f"SELECT 1 FROM booking_types WHERE active = 1 AND client_id IN ({marks}) UNION ALL "
                f"SELECT 1 FROM workflows WHERE active = 1 AND client_id IN ({marks}) AND "
                "(steps LIKE '%\"ai_text\"%' OR steps LIKE '%\"ai_email\"%') LIMIT 1", (*real, *real)).fetchone())
    done = {"leads": leads > 0, "email": sent > 0, "client": bool(real), "turn_on": turned_on}
    return [{"key": k, "done": done[k], "first_client": real[0] if real else None} for k in STEP_KEYS]


def card_open(svc: Any, agency_id: int, *, leads: int, sent: int) -> bool:
    with svc.transaction() as conn:
        mark = _row(conn, agency_id)
    if mark is not None and mark["dismissed_at"]:
        return False
    return not all(s["done"] for s in steps(svc, agency_id, leads=leads, sent=sent))


def _stamp(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()


def add_sample(svc: Any, agency_id: int) -> int:
    """Fill the sample client (once per agency) and return its id."""
    with svc.transaction() as conn:
        mark = _row(conn, agency_id)
        if mark is not None and mark["sample_client_id"] is not None:
            return int(mark["sample_client_id"])
        now = svc._now()
        day = datetime.now(UTC).replace(tzinfo=None, minute=0, second=0, microsecond=0)
        cid = int(conn.execute(
            "INSERT INTO client_accounts (agency_id, name, website, phone, address, timezone, phase, phase_started_at, "
            "created_at, updated_at, slug) VALUES (?, ?, '', '+15595550100', '1 Main St, Fresno, CA 93721', "
            "'America/Los_Angeles', 'retainer', ?, ?, ?, ?)",
            (agency_id, SAMPLE_NAME, now, now, now, unique_slug(conn, "valley-plumbing-sample"))).lastrowid)
        people = []
        for first, last, email, phone in _PEOPLE:
            people.append(int(conn.execute(
                "INSERT INTO contacts (agency_id, client_id, first_name, last_name, email, phone, source, created_by, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'sample', 'sample', ?, ?)",
                (agency_id, cid, first, last, email, phone, now, now)).lastrowid))
        asked = _stamp(day - timedelta(hours=2))
        conv = int(conn.execute(
            "INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, last_message_at, last_inbound_sms, "
            "unread, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
            (agency_id, cid, people[0], "sample-" + secrets.token_hex(12), asked, asked, now)).lastrowid)
        for direction, body, status, at in (
                ("out", "Hi Maria, thanks for calling Valley Plumbing. When is a good time to look at the leak?", "delivered",
                 _stamp(day - timedelta(hours=3))),
                ("in", "Tomorrow morning works. The kitchen sink is still dripping.", "received", asked)):
            conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, status, "
                         "actor, at) VALUES (?, ?, ?, 'sms', ?, ?, ?, 'sample', ?)",
                         (agency_id, cid, conv, direction, body, status, at))
        for contact, title, start in ((people[0], "Leak repair visit", day + timedelta(days=1, hours=2)),
                                      (people[1], "Water heater estimate", day + timedelta(days=3, hours=4))):
            conn.execute("INSERT INTO appointments (agency_id, client_id, contact_id, title, start_utc, end_utc, status, "
                         "manage_token, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'booked', ?, 'booking', ?, ?)",
                         (agency_id, cid, contact, title, _stamp(start), _stamp(start + timedelta(hours=1)),
                          secrets.token_urlsafe(24), now, now))
        # review I1: below every real number (real ones start at 1001 and only go up), so it never takes one
        number = int(conn.execute("SELECT MIN(COALESCE(MIN(number), 1001), 1001) - 1 FROM invoices WHERE agency_id = ?",
                                  (agency_id,)).fetchone()[0])
        invoice = int(conn.execute(
            "INSERT INTO invoices (agency_id, client_id, number, title, to_email, due_date, status, total_cents, pay_token, "
            "paid_at, paid_how, created_at, updated_at) VALUES (?, ?, ?, 'Monthly marketing', 'owner@example.com', ?, "
            "'paid', 49800, ?, ?, 'sample', ?, ?)",
            (agency_id, cid, number, now[:10], secrets.token_urlsafe(24), now, now, now)).lastrowid)
        conn.execute("INSERT INTO invoice_lines (invoice_id, description, quantity, unit_cents, position) "
                     "VALUES (?, 'Monthly marketing', 1, 49800, 0)", (invoice,))
        conn.execute("INSERT INTO payments (agency_id, client_id, invoice_id, amount_cents, reference, how, at) "
                     "VALUES (?, ?, ?, 49800, ?, 'sample', ?)", (agency_id, cid, invoice, f"sample:{invoice}", now))
        _mark(conn, agency_id, now, sample_client_id=cid)
    log.info("Sample client %s added for agency %s", cid, agency_id)
    return cid


def remove_sample(svc: Any, agency_id: int) -> bool:
    """Delete this agency's marked sample client and everything under it. False when there is none."""
    with svc.transaction() as conn:
        mark = _row(conn, agency_id)
        if mark is None or mark["sample_client_id"] is None:
            return False
        cid = int(mark["sample_client_id"])
        # review I3: what members did on the sample is blanked as Delete client does (activity and approvals have no
        # cascade), then the client and everything under it goes
        contacts = [r[0] for r in conn.execute("SELECT id FROM contacts WHERE client_id = ?", (cid,))]
        svc._blank_contact_activity(conn, contacts)
        conn.execute("UPDATE activity SET summary = 'Client deleted', changes = NULL WHERE client_id = ?", (cid,))
        conn.execute("UPDATE approvals SET status = 'expired', payload = '{}', note = 'The client was deleted' "
                     "WHERE client_id = ? AND agency_id = ?", (cid, agency_id))
        conn.execute("DELETE FROM client_accounts WHERE id = ? AND agency_id = ?", (cid, agency_id))   # cascades
        _mark(conn, agency_id, svc._now(), sample_client_id=None)
    svc._checkpoint()
    log.info("Sample client %s removed for agency %s", cid, agency_id)
    return True

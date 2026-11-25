"""Inserts several UI revamp test files need. Every helper takes plain arguments (a CrmService, a MessagingService, ids),
so it works with `messaging_support.World` and with a web test's own service. Fakes only."""

from __future__ import annotations

import secrets
from contextlib import closing

from test_agents import ENV, FakeLedger, FakeSdk

from gambit.automations import agents, engine, workflows


def stamp(crm) -> str:
    return crm._now()


def unread_text(crm, msg, agency_id: int, client_id: int, contact_id: int, body: str = "Do you do drains?",
                provider_id: str = "", at: str = "") -> int:
    """A customer's text through `MessagingService.record_inbound`: the conversation is unread. Returns its id."""
    with crm.transaction() as conn:
        message = msg.record_inbound(conn, agency_id=agency_id, client_id=client_id, contact_id=contact_id, channel="sms",
                                     body=body, provider_id=provider_id or f"SM{secrets.token_hex(6)}", at=at or stamp(crm))
        return int(conn.execute("SELECT conversation_id FROM messages WHERE id = ?", (message,)).fetchone()[0])


def conversation_of(crm, client_id: int, contact_id: int) -> int | None:
    with closing(crm.store.connect()) as conn:
        row = conn.execute("SELECT id FROM conversations WHERE client_id = ? AND contact_id = ?",
                           (client_id, contact_id)).fetchone()
    return None if row is None else int(row[0])


def sol_suggestion(crm, agency_id: int, client_id: int, conversation_id: int, draft: str = "Yes, we do drains.") -> int:
    """A waiting Sol suggestion row (`ai_reply_jobs.status = 'suggested'`)."""
    now = stamp(crm)
    with crm.transaction() as conn:
        return int(conn.execute(
            "INSERT INTO ai_reply_jobs (agency_id, client_id, conversation_id, channel, status, draft, created_at, "
            "updated_at) VALUES (?, ?, ?, 'sms', 'suggested', ?, ?, ?)",
            (agency_id, client_id, conversation_id, draft, now, now)).lastrowid)


def verified_domain(crm, agency_id: int, client_id: int, domain: str = "valleyplumbing.example") -> None:
    with crm.transaction() as conn:
        if conn.execute("SELECT 1 FROM email_domains WHERE client_id = ?", (client_id,)).fetchone() is None:
            conn.execute("INSERT INTO email_domains (agency_id, client_id, domain, from_name, status, created_at) "
                         "VALUES (?, ?, ?, 'Valley Plumbing', 'verified', 'now')", (agency_id, client_id, domain))


def agent_draft(crm, msg, actor, agency_id: int, client_id: int, contact_id: int, monkeypatch, sdk=None) -> dict:
    """An approve each win back agent run for one contact, Claude's draft waiting (as `test_agents_web.a_draft` does).
    Turns GAMBIT_AI_AGENTS on with `monkeypatch` and adds a verified email domain. The contact needs an email.
    Pass ``sdk`` (a ``FakeSdk``) to read its calls afterwards. Returns the draft row."""
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    verified_domain(crm, agency_id, client_id)
    agents.configure(msg, client=agents.client_from_env(ENV, sdk=sdk or FakeSdk()), ledger=FakeLedger(), limits=object())
    wf = agents.make_agent(crm, actor, agency_id, client_id, "win_back", "Win back", "Warm, short, offer 10 percent off.",
                           "email", True)
    workflows.enroll_list(crm, actor, agency_id, client_id, wf, contact_ids=[contact_id])
    engine.run_due(msg)
    agents.run_due(msg)
    [draft] = [d for d in agents.drafts(crm, actor, agency_id, client_id) if d["contact_id"] == contact_id]
    return draft


def appointment(crm, agency_id: int, client_id: int, contact_id: int, start_utc: str, status: str = "booked",
                minutes: int = 60, source: str = "booking", created_at: str = "") -> int:
    from datetime import datetime, timedelta
    end = (datetime.fromisoformat(start_utc) + timedelta(minutes=minutes)).isoformat()
    now = created_at or stamp(crm)
    with crm.transaction() as conn:
        return int(conn.execute(
            "INSERT INTO appointments (agency_id, client_id, contact_id, title, start_utc, end_utc, status, manage_token, "
            "source, created_at, updated_at) VALUES (?, ?, ?, 'Visit', ?, ?, ?, ?, ?, ?, ?)",
            (agency_id, client_id, contact_id, start_utc, end, status, secrets.token_urlsafe(12), source, now, now)).lastrowid)


def invoice(crm, agency_id: int, client_id: int, number: int, total_cents: int = 24900, status: str = "sent",
            due_date: str = "", title: str = "Drain repair") -> int:
    now = stamp(crm)
    with crm.transaction() as conn:
        return int(conn.execute(
            "INSERT INTO invoices (agency_id, client_id, number, title, due_date, status, total_cents, pay_token, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (agency_id, client_id, number, title, due_date, status, total_cents, secrets.token_urlsafe(12), now, now)).lastrowid)


def payment(crm, agency_id: int, client_id: int, amount_cents: int, at: str = "", invoice_id: int | None = None) -> int:
    with crm.transaction() as conn:
        return int(conn.execute(
            "INSERT INTO payments (agency_id, client_id, invoice_id, amount_cents, reference, how, at) "
            "VALUES (?, ?, ?, ?, ?, 'card', ?)",
            (agency_id, client_id, invoice_id, amount_cents, f"ref:{secrets.token_hex(6)}", at or stamp(crm))).lastrowid)


def missed_call(crm, agency_id: int, client_id: int, conversation_id: int | None, outcome: str = "missed",
                at: str = "", direction: str = "in") -> int:
    with crm.transaction() as conn:
        return int(conn.execute(
            "INSERT INTO calls (agency_id, client_id, conversation_id, twilio_sid, from_number, to_number, direction, "
            "outcome, at) VALUES (?, ?, ?, ?, '+15595551234', '+15595550000', ?, ?, ?)",
            (agency_id, client_id, conversation_id, f"CA{secrets.token_hex(8)}", direction, outcome, at or stamp(crm))).lastrowid)


class _Counting:
    """Wraps a store connection: counts statements and the rows each one hands back."""

    def __init__(self, conn, log):
        self._conn, self._log = conn, log

    def execute(self, sql, *args):
        cursor = self._conn.execute(sql, *args)
        entry = [" ".join(sql.split()), 0]
        self._log.append(entry)
        return _CountingCursor(cursor, entry)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _CountingCursor:
    def __init__(self, cursor, entry):
        self._cursor, self._entry = cursor, entry

    def __iter__(self):
        for row in self._cursor:
            self._entry[1] += 1
            yield row

    def fetchone(self):
        row = self._cursor.fetchone()
        self._entry[1] += row is not None
        return row

    def fetchall(self):
        rows = self._cursor.fetchall()
        self._entry[1] += len(rows)
        return rows

    def __getattr__(self, name):
        return getattr(self._cursor, name)


def count_statements(store, monkeypatch, fn):
    """Run ``fn()`` with every statement on ``store`` recorded: ``(result, [[sql, rows], ...])``."""
    log: list = []
    real = store.connect
    monkeypatch.setattr(store, "connect", lambda: _Counting(real(), log))
    try:
        return fn(), log
    finally:
        monkeypatch.setattr(store, "connect", real)

"""Phase 2 independent review fixes (2026-11-23): R1 suspending cancels queued messages, R2 only messages are held for a
suspended agency (deletes and notices still run), R4 moving an appointment drops only its reminders, R5 the approvals
page never names another agency's template."""

from __future__ import annotations

import pytest
from messaging_support import World

from gambit.automations import engine
from gambit.crm.service import Principal
from gambit.messaging import outbox

SYSTEM = "system"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.ready_sms()
    world.ann = world.contact(first_name="Ann", phone="559-555-0100")
    world.crm.record_consent(world.owner, world.a, world.client, world.ann, channel="sms", status="opted_in",
                             source="form", evidence="ticked the text box on the quote form")
    return world


def queue(w, key, body="Hi"):
    p = Principal(SYSTEM, w.a, frozenset(), "system", None)
    with w.crm.transaction() as conn:
        return w.msg._queue(conn, "batch-" + key, p, w.client, w.ann, "sms", body, "", True, False, key)


def status_of(w, key):
    return w.rows("SELECT status FROM outbox WHERE idempotency_key = ?", key)[0]["status"]


def test_r1_suspending_cancels_queued_messages(w):
    queue(w, "blast-1")
    w.crm.suspend_agency(w.a, "spam")
    assert status_of(w, "blast-1") == "cancelled"
    w.crm.unsuspend_agency(w.a)
    assert status_of(w, "blast-1") == "cancelled"   # nothing queued before the suspension goes out afterwards


def test_r2_a_suspended_agencys_deletes_and_notices_still_run(w, monkeypatch):
    monkeypatch.setitem(outbox.MAINTENANCE, 'twilio_delete_message', lambda *a: 'ok')
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO outbox (agency_id, client_id, kind, channel, status, send_after, idempotency_key, payload, "
                     "created_at) VALUES (?, ?, 'maintenance', 'twilio_delete_message', 'queued', '2000-01-01T00:00:00', "
                     "'del-1', '{}', '2000-01-01T00:00:00')", (w.a, w.client))
    w.crm.suspend_agency(w.a)
    with w.crm.transaction() as conn:
        claimed = outbox.claim_due(conn, "2100-01-01T00:00:00")
    assert [r["idempotency_key"] for r in claimed] == ["del-1"]


def test_r4_moving_drops_only_reminders(w):
    queue(w, "wf:7:0:sms")                                  # a welcome text waiting for quiet hours to end
    queue(w, "wf:7:3:sms:2026-12-01T17:00:00")              # the reminder for the old time
    with w.crm.transaction() as conn:
        dropped = engine._drop_queued(conn, 7, "appointment moved", reminders_only=True)
    assert dropped == [3]
    assert status_of(w, "wf:7:0:sms") == "queued" and status_of(w, "wf:7:3:sms:2026-12-01T17:00:00") == "cancelled"


def test_r5_approvals_never_name_another_agencys_template(w):
    with w.crm.transaction() as conn:
        tid = conn.execute("INSERT INTO templates (agency_id, name, body, created_at, updated_at) VALUES (?, "
                           "'Agency B secret plan', '{}', '2026-01-01', '2026-01-01')", (w.b,)).lastrowid
        described = w.crm._describe_request(conn, {"agency_id": w.a, "client_id": w.client, "payload": {"template_id": tid}})
    assert "Agency B secret plan" not in str(described)


def test_r8_report_abuse_never_keeps_a_private_token(w):
    rid = w.crm.report_abuse("https://solwise.org/b/m/SECRETTOKEN1234567890?x=1", "spam")
    page = w.rows("SELECT page_url FROM abuse_reports WHERE id = ?", rid)[0]["page_url"]
    assert "SECRETTOKEN" not in page and "?" not in page and page.startswith("https://solwise.org/b/m/")
    from pathlib import Path
    template = (Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates" / "capture" / "_page.html").read_text("utf-8")
    assert "request.url" not in template   # the link carries the page's path only, with private tokens hidden

"""Phase 2 fixes in results (2026-11-23): Retell calls are always looked up within the agency that sent them, a deleted
contact's AI calls are listed for the member to delete in Retell too, and only owners and admins email the report."""

from __future__ import annotations

import json

import pytest
from cryptography.fernet import Fernet
from messaging_support import World
from test_results import KEY, NUMBER, RETELL, event, signed

from gambit.crm.errors import Forbidden, NotFound
from gambit.messaging import numbers
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.results import report, retell

RETELL_B, KEY_B = "+15595557777", "retell-key-b"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.x", None, Fernet.generate_key().decode(), None), world.crm,
                                start_worker=False)
    world.msg = world.rt.msg
    numbers.buy(world.rt, world.owner, world.a, world.client, NUMBER)
    with world.crm.transaction() as conn:
        conn.execute("UPDATE phone_numbers SET retell_number = ?", (RETELL,))
    retell.set_key(world.crm, world.rt.sealer, world.a, KEY)
    return world


def test_another_agency_cannot_change_a_call_with_the_same_retell_id(w):
    body = json.dumps(event(summary="Agency A's caller wants a quote."))
    assert retell.handle(w.crm, w.rt.sealer, body, signed(body)) == "stored"
    client_b = w.crm.create_client(w.owner_b, w.b, name="Other Plumbing")
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO phone_numbers (agency_id, client_id, number, twilio_sid, retell_number, created_at) "
                     "VALUES (?, ?, '+15595550001', 'PN2', ?, 'now')", (w.b, client_b, RETELL_B))
    retell.set_key(w.crm, w.rt.sealer, w.b, KEY_B)
    forged = event(summary="Overwritten by agency B.")
    forged["call"]["to_number"] = RETELL_B
    body_b = json.dumps(forged)
    assert retell.handle(w.crm, w.rt.sealer, body_b, signed(body_b, KEY_B)) == "ignored"
    rows = w.rows("SELECT agency_id, summary FROM ai_calls")
    assert rows == [{"agency_id": w.a, "summary": "Agency A's caller wants a quote."}]


def test_deleting_a_contact_lists_their_calls_to_delete_in_retell(w):
    for call_id in ("call_1", "call_2"):
        body = json.dumps(event(call_id=call_id))
        retell.handle(w.crm, w.rt.sealer, body, signed(body))
    contact = w.rows("SELECT id FROM contacts")[0]["id"]
    assert retell.calls_to_delete(w.crm, w.owner, w.a, w.client) == []
    w.crm.delete_contact(w.owner, w.a, w.client, contact)
    assert w.rows("SELECT id FROM ai_calls") == []
    assert retell.calls_to_delete(w.crm, w.owner, w.a, w.client) == ["call_1", "call_2"]
    with pytest.raises(NotFound):   # another agency never sees them
        retell.calls_to_delete(w.crm, w.owner_b, w.b, w.client)
    with pytest.raises(Forbidden):
        retell.calls_to_delete(w.crm, w.staff(), w.a, w.client)
    retell.deleted_in_retell(w.crm, w.owner, w.a, w.client)
    assert retell.calls_to_delete(w.crm, w.owner, w.a, w.client) == []


def test_staff_cannot_email_the_report(w):
    report.set_reporting(w.crm, w.owner, w.a, w.client, summary_email="", report_email="owner@valley.example",
                         monthly=False)
    with pytest.raises(Forbidden):
        report.email_report(w.crm, w.staff(), w.a, w.client, start="2026-11-01", end="2026-12-01", url=w.msg.url)
    assert w.rows("SELECT id FROM outbox WHERE channel = 'notify_email'") == []
    report.email_report(w.crm, w.owner, w.a, w.client, start="2026-11-01", end="2026-12-01", url=w.msg.url)
    assert len(w.rows("SELECT id FROM outbox WHERE channel = 'notify_email'")) == 1

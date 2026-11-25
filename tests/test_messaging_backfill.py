"""Catching up after downtime (project 2): outbound status and price finalized from Twilio; inbound hooks called."""

from __future__ import annotations

import pytest
from messaging_support import World

from gambit.messaging import backfill


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.ready_sms()
    return world


def test_outbound_status_and_price_finalized(w):
    ann = w.contact(first_name="Ann", phone="559-555-0101")
    w.crm.record_consent(w.owner, w.a, w.client, ann, channel="sms", status="opted_in", source="form", evidence="Form")
    w.msg.queue(w.owner, w.a, w.client, ann, channel="sms", body="Hi")
    sent = w.twilio.send_sms(to="+15595550101", body="Hi", messaging_service_sid="MGsvc", status_url="u")
    w.twilio.messages[sent["sid"]].update(status="delivered", price="-0.00830")
    with w.crm.transaction() as conn:
        conn.execute("UPDATE messages SET provider_id = ?, status = 'sent' WHERE direction = 'out'", (sent["sid"],))
    backfill.run(w.msg)
    assert w.rows("SELECT status, price_micro FROM messages WHERE direction = 'out'")[0] == {"status": "delivered",
                                                                                         "price_micro": 8300}


def test_inbound_hooks_get_each_clients_provider_and_since(w):
    seen = []
    backfill.INBOUND.append(lambda msg, agency_id, client_id, providers, since: seen.append((agency_id, client_id)))
    try:
        backfill.run(w.msg)
    finally:
        backfill.INBOUND.pop()
    assert seen == [(w.a, w.client)]


def test_price_text_to_micro():
    assert backfill.price_micro("-0.00830") == 8300
    assert backfill.price_micro(None) is None
    assert backfill.price_micro("") is None

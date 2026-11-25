"""Outbox and worker (project 2): sends once, re-checks at send time, retries, recovers stuck rows, alerts, health."""

from __future__ import annotations

import threading

import pytest
from messaging_support import World

from gambit.integrations.http import ProviderError
from gambit.messaging import alerts, outbox
from gambit.messaging.worker import Worker


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.ready_sms()
    world.ann = world.contact(first_name="Ann", phone="559-555-0101")
    world.crm.record_consent(world.owner, world.a, world.client, world.ann, channel="sms", status="opted_in",
                             source="form", evidence="Quote form")
    world.sent = []

    def fake_sms(conn, row, msg):
        world.sent.append(row["id"])
        if getattr(world, "fail", None):
            raise ProviderError(world.fail.pop(0))
        return f"SMout{row['id']}"
    real = outbox.SENDERS.get("sms")
    outbox.SENDERS["sms"] = fake_sms
    yield world
    if real is None:
        outbox.SENDERS.pop("sms", None)
    else:
        outbox.SENDERS["sms"] = real


def worker(w, name="w1"):
    return Worker(w.crm.store, w.msg, holder=name, backfill_every=10**9)


def test_due_row_sent_once_even_with_two_workers(w):
    row = w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    one, two = worker(w, "w1"), worker(w, "w2")
    threads = [threading.Thread(target=x.tick) for x in (one, two, one, two)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert w.sent == [row]
    assert w.rows("SELECT status, provider_id FROM outbox")[0] == {"status": "sent", "provider_id": f"SMout{row}"}
    assert w.rows("SELECT status FROM messages WHERE direction = 'out'")[0]["status"] == "sent"


def test_queued_then_opted_out_is_cancelled(w):
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    w.crm.record_consent(w.owner, w.a, w.client, w.ann, channel="sms", status="opted_out", source="phone", evidence="Asked")
    worker(w).tick()
    assert w.sent == []
    row = w.rows("SELECT status, error FROM outbox")[0]
    assert row["status"] == "cancelled" and "opted out" in row["error"]


def test_queued_then_contact_deleted_is_never_sent(w):
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    w.crm.delete_contact(w.owner, w.a, w.client, w.ann)
    worker(w).tick()
    assert w.sent == [] and w.rows("SELECT id FROM outbox") == []


def test_queued_then_client_archived_is_cancelled(w):
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    w.crm.archive_client(w.owner, w.a, w.client)
    worker(w).tick()
    assert w.sent == [] and w.rows("SELECT status FROM outbox")[0]["status"] == "cancelled"


def test_not_due_waits(w):
    w.clock.now = "2026-11-24T06:00:00+00:00"   # 22:00 Los Angeles
    bot = w.agent(["message.send"])
    with w.crm.transaction() as conn:
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=w.ann, channel="sms", body="?",
                             provider_id="SMin", at=w.clock())
    w.msg.queue(bot, w.a, w.client, w.ann, channel="sms", body="Morning reply")
    worker(w).tick()
    assert w.sent == []
    w.clock.now = "2026-11-24T16:00:01+00:00"
    worker(w).tick()
    assert len(w.sent) == 1


def test_transient_failure_retries_then_fails(w):
    w.fail = ["network", "rate", "network"]   # only failures that surely never landed are retried (C2)
    w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    for minute in ("18:00:00", "18:01:01", "18:06:02"):
        w.clock.now = f"2026-11-23T{minute}+00:00"
        worker(w).tick()
    row = w.rows("SELECT status, attempts FROM outbox")[0]
    assert row == {"status": "failed", "attempts": 3}
    assert len(w.sent) == 3


def test_stuck_sending_not_resent_when_provider_has_it(w):
    row = w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    with w.crm.transaction() as conn:
        conn.execute("UPDATE outbox SET status = 'sending', claimed_at = '2026-11-23T17:40:00' WHERE id = ?", (row,))
    real = outbox.FINDERS.get("sms")
    outbox.FINDERS["sms"] = lambda conn, r, msg: "SMfound"
    try:
        worker(w).tick()
    finally:
        outbox.FINDERS["sms"] = real
        if real is None:
            outbox.FINDERS.pop("sms")
    assert w.sent == []
    assert w.rows("SELECT status, provider_id FROM outbox")[0] == {"status": "sent", "provider_id": "SMfound"}


def test_stuck_without_a_way_to_check_is_failed_not_resent(w, monkeypatch):
    row = w.msg.queue(w.owner, w.a, w.client, w.ann, channel="sms", body="Hi")
    with w.crm.transaction() as conn:
        conn.execute("UPDATE outbox SET status = 'sending', claimed_at = '2026-11-23T17:40:00' WHERE id = ?", (row,))
    monkeypatch.delitem(outbox.FINDERS, "sms", raising=False)
    worker(w).tick()
    assert w.sent == [] and w.rows("SELECT status FROM outbox")[0]["status"] == "failed"


def test_alert_once_per_hour(w):
    sent = []
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO worker_lease (id, holder, heartbeat_at) VALUES (1, 'old', '2026-11-23T17:50:00')")
    for minute in ("18:00:00", "18:30:00", "19:01:00"):
        w.clock.now = f"2026-11-23T{minute}+00:00"
        alerts.run(w.crm.store, now=w.msg.now(), notify=lambda reasons: sent.append(reasons), check_heartbeat=True)
    assert len(sent) == 2 and "worker" in sent[0][0]

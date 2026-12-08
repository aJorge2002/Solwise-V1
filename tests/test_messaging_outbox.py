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


class _Twilio:
    def __init__(self, remote):
        self.remote = remote

    def list_messages(self, *, since):
        return self.remote   # Twilio filters DateSent by day only, so earlier texts that day come back too


class _Msg:
    def __init__(self, remote):
        self.twilio = _Twilio(remote)

    def now(self):
        return "2026-11-23T18:00:00+00:00"

    def providers(self, agency_id, client_id):
        return self


def _finder_db():
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("CREATE TABLE messages (id INTEGER PRIMARY KEY, body TEXT, provider_id TEXT);"
                       "CREATE TABLE contacts (id INTEGER PRIMARY KEY, phone TEXT);"
                       "INSERT INTO contacts VALUES (1, '+15595550101');"
                       "INSERT INTO messages VALUES (1, 'Reminder: see you at 3', 'SMold');"   # this morning's, sent
                       "INSERT INTO messages VALUES (2, 'Reminder: see you at 3', NULL);")    # the stuck one
    return conn


STUCK = {"message_id": 2, "contact_id": 1, "claimed_at": "2026-11-23T17:40:00", "agency_id": 1, "client_id": 1}


def test_sms_finder_ignores_an_identical_text_sent_earlier_that_day():
    """2026-12-07 audit: the finder matched on recipient and body only, so this morning's identical reminder was taken
    as proof that the stuck one went out, and the customer never got the second text."""
    from gambit.messaging import sms
    earlier = {"sid": "SMmorning", "to": "+15595550101", "body": "Reminder: see you at 3", "direction": "outbound-api",
               "date_created": "Mon, 23 Nov 2026 09:00:00 +0000"}
    assert sms.find_sent(_finder_db(), STUCK, _Msg([earlier])) is None


def test_sms_finder_ignores_a_sid_another_message_already_has():
    from gambit.messaging import sms
    known = {"sid": "SMold", "to": "+15595550101", "body": "Reminder: see you at 3", "direction": "outbound-api"}
    assert sms.find_sent(_finder_db(), STUCK, _Msg([known])) is None


def test_sms_finder_still_finds_the_text_sent_after_the_claim():
    from gambit.messaging import sms
    ours = {"sid": "SMours", "to": "+15595550101", "body": "Reminder: see you at 3", "direction": "outbound-api",
            "date_created": "Mon, 23 Nov 2026 17:40:05 +0000"}
    assert sms.find_sent(_finder_db(), STUCK, _Msg([ours])) == "SMours"


def test_worker_beats_between_tick_jobs(w, monkeypatch):
    """2026-12-07 audit: the worker beat only before the outbox and periodic jobs, never between TICK jobs (automations,
    AI replies, agents). A few slow Claude calls could push the heartbeat past the 2 minute limit: /healthz said 503 and
    every agency got a "worker stopped" alert while the worker was fine."""
    from gambit.messaging import worker as worker_mod
    seen = []

    def slow_job(msg):
        w.clock.now = "2026-11-23T18:03:00+00:00"   # three minutes of AI calls

    def next_job(msg):
        seen.append(w.rows("SELECT heartbeat_at FROM worker_lease")[0]["heartbeat_at"])

    monkeypatch.setattr(worker_mod, "TICK", [slow_job, next_job])
    w.clock.now = "2026-11-23T18:00:00+00:00"
    worker(w).tick()
    assert seen == ["2026-11-23T18:03:00"]

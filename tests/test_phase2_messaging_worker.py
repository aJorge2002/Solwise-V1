"""Phase 2 messaging fixes (2026-11-23): the stopped-worker alert, alerts and health split by agency, one client's
provider failure never stops the others' status polls, and a held number's monthly fee counted every month."""

from __future__ import annotations

import json
import logging

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.messaging import a2p, alerts, numbers, porting, reports
from gambit.messaging import worker as worker_mod
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.worker import Worker

NUMBER = "+15595550000"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.demo.invalid", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.twilio = world.rt.msg, world.rt.fake_twilio
    world.crm.set_agency_messaging(world.a, world.rt.sealer, twilio_sid="ACaaa")
    world.crm.set_agency_messaging(world.b, world.rt.sealer, twilio_sid="ACbbb", aws_account="222222222222")
    world.heard = []
    return world


def agency_worker(w, holder="w1"):
    return Worker(w.crm.store, w.msg, holder=holder, backfill_every=10**9,
                  notify_agency=lambda agency, reasons: w.heard.append((agency, reasons)))


# ---------------------------------------------------------------- 1. a stopped worker produces the alert email
def test_phase2_stopped_worker_alert_fires_once(w):
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO worker_lease (id, holder, heartbeat_at) VALUES (1, 'dead', '2026-11-23T17:50:00')")
    watcher = agency_worker(w, "watcher")
    watcher.watch()
    assert sorted(a for a, _ in w.heard) == [w.a, w.b]
    assert all("stopped" in reasons[0] for _, reasons in w.heard)
    w.heard.clear()
    w.clock.now = "2026-11-23T18:05:00+00:00"
    watcher.watch()   # still stopped: not sent again
    assert w.heard == []


def test_phase2_live_worker_never_alerts_about_itself(w):
    live = agency_worker(w)
    live.tick()
    live.watch()
    assert w.heard == []


def test_phase2_watchdog_runs_beside_the_worker(w):
    live = Worker(w.crm.store, w.msg, holder="w1", interval=3600, watch_every=3600,
                  notify_agency=lambda agency, reasons: None)
    live.start()
    try:
        assert live._watch_thread is not None and live._watch_thread.is_alive()
    finally:
        live.stop()


# ---------------------------------------------------------------- 3. alerts and health split by agency
def test_phase2_failed_sends_alert_only_their_agency(w):
    client_b = w.crm.create_client(w.owner_b, w.b, name="Bay Roofing")
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO outbox (agency_id, client_id, channel, send_after, status, claimed_at, idempotency_key, "
                     "created_at) VALUES (?, ?, 'sms', 'now', 'failed', ?, 'k1', 'now')", (w.b, client_b, w.msg.now()))
    agency_worker(w).tick()
    assert [(a, r) for a, r in w.heard if any("could not be sent" in x for x in r)] == \
        [(w.b, ["1 messages could not be sent in the last hour."])]


def failed_event(w, n, account_sid):
    with w.crm.transaction() as conn:
        for i in range(n):
            conn.execute("INSERT INTO webhook_events (provider, event_id, kind, payload, status, received_at) "
                         "VALUES ('twilio', ?, 'sms', ?, 'failed', ?)",
                         (f"{account_sid}:{i}", json.dumps({"AccountSid": account_sid}), w.msg.now()))


def test_phase2_failed_webhooks_alert_and_count_only_their_agency(w):
    failed_event(w, 6, "ACbbb")
    agency_worker(w).tick()
    hooks = [(a, r) for a, r in w.heard if any("incoming" in x for x in r)]
    assert [a for a, _ in hooks] == [w.b]
    assert reports.health(w.rt, w.owner_b, w.b)["failed_hooks"] == 6
    assert reports.health(w.rt, w.owner, w.a)["failed_hooks"] == 0
    assert reports.health(w.rt, w.owner, w.a)["last_webhook"] == ""


def test_phase2_old_global_alert_still_works(w):
    sent = []
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO worker_lease (id, holder, heartbeat_at) VALUES (1, 'old', '2026-11-23T17:50:00')")
    alerts.run(w.crm.store, now=w.msg.now(), notify=sent.append, check_heartbeat=True)
    assert len(sent) == 1


# ---------------------------------------------------------------- 7. one client's provider failure is isolated
def pending_a2p(w, client_id, brand):
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO messaging_accounts (client_id, agency_id, messaging_service_sid, a2p_brand_sid, "
                     "a2p_status, updated_at) VALUES (?, ?, 'MG1', ?, 'submitted', 'now')", (client_id, w.a, brand))


def test_phase2_a2p_poll_isolates_each_client(w, caplog):
    second = w.crm.create_client(w.owner, w.a, name="Hill Electric")
    pending_a2p(w, w.client, "BN1")
    pending_a2p(w, second, "BN2")
    w.twilio.brand_status = "APPROVED"
    w.twilio.fail_next("rate")
    with caplog.at_level(logging.WARNING):
        a2p.poll_all(w.msg, w.rt)
    rows = {r["client_id"]: r for r in w.rows("SELECT client_id, a2p_status, last_checked FROM messaging_accounts")}
    assert rows[w.client]["a2p_status"] == "submitted" and rows[w.client]["last_checked"] == ""
    assert rows[second]["last_checked"] != ""   # the second client was still checked
    assert any(r.levelno == logging.WARNING and "rate" in r.getMessage() for r in caplog.records)


def test_phase2_port_poll_isolates_each_client(w, caplog):
    second = w.crm.create_client(w.owner, w.a, name="Hill Electric")
    with w.crm.transaction() as conn:
        for cid, sid in ((w.client, "KW1"), (second, "KW2")):
            conn.execute("INSERT INTO port_requests (agency_id, client_id, number, twilio_sid, status, created_at, "
                         "updated_at) VALUES (?, ?, ?, ?, 'submitted', 'now', 'now')", (w.a, cid, f"+1559555{cid:04d}", sid))
    w.twilio.port_status = "Waiting for Signature"
    w.twilio.fail_next("network")
    with caplog.at_level(logging.WARNING):
        porting.poll_all(w.msg, w.rt)
    rows = {r["client_id"]: r["status"] for r in w.rows("SELECT client_id, status FROM port_requests")}
    assert rows[w.client] == "submitted" and rows[second] == "waiting_for_signature"
    assert any(r.levelno == logging.WARNING and "network" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------- 8. a held number costs every month
def test_phase2_number_fee_counted_every_month_held(w):
    numbers.buy(w.rt, w.owner, w.a, w.client, NUMBER)
    w.clock.now = "2026-12-05T18:00:00+00:00"
    numbers.charge_held(w.msg)
    numbers.charge_held(w.msg)   # the worker runs it every 15 minutes: counted once a month
    rows = w.rows("SELECT month, quantity, cost_micro FROM usage WHERE kind = 'number' ORDER BY month")
    assert rows == [{"month": "2026-11", "quantity": 1, "cost_micro": 1_150_000},
                    {"month": "2026-12", "quantity": 1, "cost_micro": 1_150_000}]
    assert numbers.charge_held in worker_mod.PERIODIC


def test_phase2_released_number_not_charged_later(w):
    number_id = numbers.buy(w.rt, w.owner, w.a, w.client, NUMBER)
    numbers.release(w.rt, w.owner, w.a, w.client, number_id, confirm=NUMBER)
    w.clock.now = "2026-12-05T18:00:00+00:00"
    numbers.charge_held(w.msg)
    assert w.rows("SELECT month FROM usage WHERE kind = 'number'") == [{"month": "2026-11"}]

"""Phase 2 fixes in booking and reminders (2026-11-23): every move sends its own confirmation, and a reminder already
queued for the morning is dropped when the appointment is cancelled or moved overnight."""

from __future__ import annotations

from datetime import date

import pytest
from messaging_support import World

from gambit.automations import engine, workflows
from gambit.capture.booking import Capture

HOURS = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")}


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")   # Friday 10:00 in Los Angeles
    world.ready_sms()
    world.ready_email()
    world.cap = Capture(world.crm, msg=world.msg)
    world.pat = world.cap.add_person(world.owner, world.a, world.client, name="Pat", hours=HOURS)
    world.cap.add_type(world.owner, world.a, world.client, name="Free estimate", minutes=60, people=[world.pat])
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    return world


def slot(w, day: str, label: str) -> str:
    times = w.cap.free_times(w.slug, "free-estimate", start=date.fromisoformat(day), days=1)[day]
    return next(t["start"] for t in times if t["label"] == label)


def outbox(w):
    return w.rows("SELECT o.status, o.idempotency_key, m.body FROM outbox o JOIN messages m ON m.id = o.message_id "
                  "WHERE o.kind = 'message' ORDER BY o.id")


def test_each_reschedule_sends_its_own_confirmation(w):
    booked = w.cap.book(w.slug, "free-estimate", slot(w, "2026-12-01", "10:00 am"), name="Ann Lee", phone="",
                        email="ann@x.example")
    w.cap.reschedule_by_token(booked["token"], slot(w, "2026-12-02", "10:00 am"))
    w.cap.reschedule_by_token(booked["token"], slot(w, "2026-12-03", "10:00 am"))
    moved = [r["body"] for r in outbox(w) if ":moved" in r["idempotency_key"]]
    assert len(moved) == 2
    assert "Dec 2" in moved[0] and "Dec 3" in moved[1]


def reminder_flow(w):
    return workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Night reminder", trigger="booked", steps=[
        {"type": "before_appointment", "hours": 12},
        {"type": "text", "body": "Reminder: {business} at {appointment_time}. Reply STOP to opt out."}])


def test_reminder_queued_for_the_morning_is_dropped_when_cancelled_overnight(w):
    reminder_flow(w)
    booked = w.cap.book(w.slug, "free-estimate", slot(w, "2026-12-02", "10:00 am"), name="Ann Lee",
                        phone="559-555-0101", email="")
    engine.run_due(w.msg)
    w.clock.now = "2026-12-02T06:00:00+00:00"   # 22:00 in Los Angeles: the reminder waits for 8 am
    engine.run_due(w.msg)
    queued = [r for r in outbox(w) if r["idempotency_key"].startswith("wf:")]
    assert len(queued) == 1 and queued[0]["status"] == "queued"
    w.clock.now = "2026-12-02T10:00:00+00:00"   # 2 am: the customer cancels
    w.cap.cancel_by_token(booked["token"])
    after = [r for r in outbox(w) if r["idempotency_key"].startswith("wf:")]
    assert [r["status"] for r in after] == ["cancelled"]


def test_reminder_queued_for_the_morning_is_dropped_and_measured_again_when_moved(w):
    reminder_flow(w)
    booked = w.cap.book(w.slug, "free-estimate", slot(w, "2026-12-02", "10:00 am"), name="Ann Lee",
                        phone="559-555-0101", email="")
    engine.run_due(w.msg)
    w.clock.now = "2026-12-02T06:00:00+00:00"
    engine.run_due(w.msg)
    w.clock.now = "2026-12-02T10:00:00+00:00"
    new_start = slot(w, "2026-12-03", "10:00 am")
    w.cap.reschedule_by_token(booked["token"], new_start)
    reminders = [r for r in outbox(w) if r["idempotency_key"].startswith("wf:")]
    assert [r["status"] for r in reminders] == ["cancelled"]
    run = w.rows("SELECT status, step FROM workflow_runs")[0]
    assert run == {"status": "active", "step": 0}   # waits again for 12 hours before the new time
    w.clock.now = "2026-12-03T06:00:00+00:00"
    engine.run_due(w.msg)
    fresh = [r for r in outbox(w) if r["idempotency_key"].startswith("wf:") and r["status"] == "queued"]
    assert len(fresh) == 1 and "Dec 3" in fresh[0]["body"]

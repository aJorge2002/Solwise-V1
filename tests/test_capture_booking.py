"""Booking (project 4): bookable people and their hours, booking types, free times, booking, cancelling and moving,
Google Calendar both ways (fake), confirmations, and who may change what."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from messaging_support import World

from gambit.capture import availability
from gambit.capture.booking import Capture
from gambit.capture.google import FakeGoogle
from gambit.crm.errors import Forbidden, Invalid, NotFound

MON_TO_FRI = {d: [["09:00", "12:00"]] for d in ("mon", "tue", "wed", "thu", "fri")}


# ---------------------------------------------------------------- free times (pure)
def test_free_times_respect_hours_length_and_gap():
    starts = availability.free_starts(
        day=date(2026, 11, 30), hours=MON_TO_FRI, tz="America/Los_Angeles", minutes=60, buffer=15,
        busy=[(datetime(2026, 11, 30, 18, 0), datetime(2026, 11, 30, 18, 30))],   # 10:00 to 10:30 local
        earliest=datetime(2026, 11, 1), latest=datetime(2026, 12, 31))
    local = [availability.local_label(s, "America/Los_Angeles") for s in starts]
    # 9:00 would end 10:00 (needs a 15 minute gap before 10:00); 10:45 is the first start after the busy time and gap
    assert local == ["10:45 am", "11:00 am"] or local[:1] == ["10:45 am"]
    assert "9:00 am" not in local and "10:00 am" not in local


def test_free_times_respect_notice_and_days_ahead():
    day = date(2026, 11, 30)
    starts = availability.free_starts(day=day, hours=MON_TO_FRI, tz="America/Los_Angeles", minutes=30, buffer=0,
                                      busy=[], earliest=datetime(2026, 11, 30, 19, 0), latest=datetime(2026, 12, 1))
    assert [availability.local_label(s, "America/Los_Angeles") for s in starts] == ["11:00 am", "11:15 am", "11:30 am"]
    assert availability.free_starts(day=date(2026, 11, 29), hours=MON_TO_FRI, tz="America/Los_Angeles", minutes=30,
                                    buffer=0, busy=[], earliest=datetime(2026, 11, 1),
                                    latest=datetime(2026, 12, 31)) == []   # Sunday: no hours


# ---------------------------------------------------------------- booking
@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")   # Friday 10:00 in Los Angeles
    world.google = FakeGoogle()
    world.cap = Capture(world.crm, google=world.google, msg=None)
    world.plumber = world.cap.add_person(world.owner, world.a, world.client, name="Pat Plumber", email="pat@valley.example",
                                         hours=MON_TO_FRI)
    world.estimate = world.cap.add_type(world.owner, world.a, world.client, name="Free estimate", minutes=60,
                                        people=[world.plumber])
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    return world


def first_free(w, type_slug="free-estimate", day="2026-11-30"):
    times = w.cap.free_times(w.slug, type_slug, start=date.fromisoformat(day), days=1)
    return times[day][0]["start"]


def test_booking_creates_contact_conversation_and_appointment(w):
    start = first_free(w)
    booked = w.cap.book(w.slug, "free-estimate", start, name="Ann Lee", phone="559-555-0101", email="ann@x.example",
                        note="Leaky heater")
    assert booked["status"] == "booked" and booked["token"]
    row = w.rows("SELECT a.status, a.title, c.first_name, c.email, c.source FROM appointments a JOIN contacts c "
                 "ON c.id = a.contact_id")[0]
    assert row == {"status": "booked", "title": "Free estimate", "first_name": "Ann", "email": "ann@x.example",
                   "source": "online booking"}
    conv = w.rows("SELECT last_inbound_sms, last_inbound_email FROM conversations")[0]
    assert conv["last_inbound_sms"] and conv["last_inbound_email"]   # booking counts as the customer reaching out


def test_same_time_cannot_be_booked_twice(w):
    start = first_free(w)
    w.cap.book(w.slug, "free-estimate", start, name="Ann Lee", phone="559-555-0101", email="")
    with pytest.raises(Invalid):
        w.cap.book(w.slug, "free-estimate", start, name="Bo Diaz", phone="559-555-0102", email="")
    assert start not in [t["start"] for t in w.cap.free_times(w.slug, "free-estimate", start=date(2026, 11, 30), days=1)
                         .get("2026-11-30", [])]


def test_returning_customer_is_matched_not_duplicated(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    w.cap.book(w.slug, "free-estimate", first_free(w), name="Ann Lee", phone="", email="ANN@x.example")
    assert w.rows("SELECT contact_id FROM appointments")[0]["contact_id"] == ann
    assert len(w.rows("SELECT id FROM contacts")) == 1


def test_a_time_outside_the_offered_ones_is_refused(w):
    with pytest.raises(Invalid):
        w.cap.book(w.slug, "free-estimate", "2026-11-30T03:00:00", name="Ann", phone="559-555-0101", email="")
    with pytest.raises(Invalid):
        w.cap.book(w.slug, "free-estimate", first_free(w), name="", phone="", email="")


def test_confirm_first_makes_a_request(w):
    w.cap.update_type(w.owner, w.a, w.client, w.estimate, confirm_first=True)
    booked = w.cap.book(w.slug, "free-estimate", first_free(w), name="Ann", phone="559-555-0101", email="")
    assert booked["status"] == "requested"
    appt = w.rows("SELECT id FROM appointments")[0]["id"]
    w.cap.set_status(w.owner, w.a, w.client, appt, "booked")
    assert w.rows("SELECT status FROM appointments")[0]["status"] == "booked"


def test_google_busy_times_block_and_bookings_are_written_there(w):
    w.cap.connect_google_done(w.cap.person_token(w.owner, w.a, w.client, w.plumber), tokens={"access": "a", "refresh": "r",
                                                                                            "expires_at": 9999999999},
                              email="pat@gmail.example")
    w.google.busy = [("2026-11-30T17:00:00", "2026-11-30T18:30:00")]   # 9:00 to 10:30 local
    times = [t["label"] for t in w.cap.free_times(w.slug, "free-estimate", start=date(2026, 11, 30), days=1)["2026-11-30"]]
    assert "9:00 am" not in times and "10:00 am" not in times and "10:45 am" in times
    start = w.cap.free_times(w.slug, "free-estimate", start=date(2026, 11, 30), days=1)["2026-11-30"][0]["start"]
    booked = w.cap.book(w.slug, "free-estimate", start, name="Ann Lee", phone="559-555-0101", email="")
    inserted = w.google.inserted[0]
    assert inserted["title"].startswith("Free estimate") and "Ann Lee" in inserted["title"]
    assert w.rows("SELECT google_event_id FROM appointments")[0]["google_event_id"] == inserted["id"]
    w.cap.cancel_by_token(booked["token"])
    assert w.google.deleted == [inserted["id"]]
    assert w.rows("SELECT status FROM appointments")[0]["status"] == "cancelled"


def test_customer_moves_the_appointment_with_their_link(w):
    booked = w.cap.book(w.slug, "free-estimate", first_free(w), name="Ann", phone="559-555-0101", email="")
    later = w.cap.free_times(w.slug, "free-estimate", start=date(2026, 12, 1), days=1)["2026-12-01"][0]["start"]
    w.cap.reschedule_by_token(booked["token"], later)
    assert w.rows("SELECT start_utc FROM appointments")[0]["start_utc"] == later
    with pytest.raises(NotFound):
        w.cap.reschedule_by_token("nope", later)


def test_staff_manage_appointments_but_not_setup(w):
    staff = w.staff()
    w.cap.book(w.slug, "free-estimate", first_free(w), name="Ann", phone="559-555-0101", email="")
    appt = w.rows("SELECT id FROM appointments")[0]["id"]
    w.cap.set_status(staff, w.a, w.client, appt, "completed")
    assert w.rows("SELECT status FROM appointments")[0]["status"] == "completed"
    with pytest.raises(Forbidden):
        w.cap.add_type(staff, w.a, w.client, name="Other", minutes=30, people=[w.plumber])
    with pytest.raises(NotFound):
        w.cap.set_status(w.owner_b, w.b, w.client, appt, "cancelled")


def test_unknown_or_archived_client_has_no_public_page(w):
    assert w.cap.free_times("no-such-client", "free-estimate", start=date(2026, 11, 30), days=1) is None
    w.crm.archive_client(w.owner, w.a, w.client)
    assert w.cap.public_page(w.slug) is None


def test_appointments_show_on_the_one_calendar(w):
    w.cap.book(w.slug, "free-estimate", first_free(w), name="Ann Lee", phone="559-555-0101", email="")
    items = w.cap.calendar_items(w.owner, w.a, datetime(2026, 11, 29), datetime(2026, 12, 2))
    assert [(i["title"], i["client_name"]) for i in items] == [("Free estimate: Ann Lee", "Valley Plumbing")]
    assert w.cap.calendar_items(w.owner_b, w.b, datetime(2026, 11, 29), datetime(2026, 12, 2)) == []


def test_contact_delete_removes_their_appointments_from_google(w):
    w.cap.connect_google_done(w.cap.person_token(w.owner, w.a, w.client, w.plumber),
                              tokens={"access": "a", "refresh": "r", "expires_at": 9999999999}, email="pat@gmail.example")
    w.cap.book(w.slug, "free-estimate", first_free(w), name="Ann Lee", phone="559-555-0101", email="")
    contact = w.rows("SELECT id FROM contacts")[0]["id"]
    event = w.google.inserted[0]["id"]
    w.crm.delete_contact(w.owner, w.a, w.client, contact)
    assert w.rows("SELECT id FROM appointments") == []
    w.cap.run_pending_deletes()
    assert w.google.deleted == [event]


def test_booking_confirmation_goes_by_email_at_once(w):
    w.ready_email()
    w.cap.msg = w.msg
    w.clock.now = "2026-11-28T06:30:00+00:00"   # 22:30 in Los Angeles: still sent at once (the customer just booked)
    w.cap.book(w.slug, "free-estimate", first_free(w), name="Ann Lee", phone="559-555-0101", email="ann@x.example")
    rows = w.rows("SELECT o.channel, o.send_after, m.subject, m.body FROM outbox o JOIN messages m ON m.id = o.message_id")
    assert len(rows) == 1 and rows[0]["channel"] == "email" and rows[0]["send_after"] == "2026-11-28T06:30:00"
    assert "Valley Plumbing" in rows[0]["subject"] and "/b/m/" in rows[0]["body"]


def test_no_confirmation_to_someone_opted_out(w):
    w.ready_email()
    w.cap.msg = w.msg
    ann = w.contact(first_name="Ann", email="ann@x.example")
    w.crm.record_consent(w.owner, w.a, w.client, ann, channel="email", status="opted_out", source="phone", evidence="")
    w.cap.book(w.slug, "free-estimate", first_free(w), name="Ann Lee", phone="", email="ann@x.example")
    assert w.rows("SELECT id FROM outbox") == [] and len(w.rows("SELECT id FROM appointments")) == 1

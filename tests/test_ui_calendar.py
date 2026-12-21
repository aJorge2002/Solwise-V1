"""Calendar and Book a time (UI revamp phase 3b; spec 8.7, 10, R6, R23). Fakes only."""

from __future__ import annotations

from datetime import date

import pytest
from messaging_support import World

from gambit.capture.booking import Capture, send_confirmation
from gambit.crm.errors import Forbidden, Invalid, NotFound

MON_TO_FRI = {d: [["09:00", "12:00"]] for d in ("mon", "tue", "wed", "thu", "fri")}


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")   # Friday 10:00 in Los Angeles
    world.cap = Capture(world.crm, msg=world.msg)
    world.plumber = world.cap.add_person(world.owner, world.a, world.client, name="Pat Plumber",
                                         email="pat@valley.example", hours=MON_TO_FRI)
    world.estimate = world.cap.add_type(world.owner, world.a, world.client, name="Free estimate", minutes=60,
                                        people=[world.plumber])
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    return world


def member_times(w, actor=None, day="2026-11-30"):
    return w.cap.member_free_times(actor or w.owner, w.a, w.client, w.estimate, start=date.fromisoformat(day), days=1)


def first_member_time(w, actor=None):
    return member_times(w, actor)["2026-11-30"][0]["start"]


def manual_appointment(w, contact):
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO appointments (agency_id, client_id, contact_id, title, start_utc, end_utc, status, "
                     "source, manage_token, created_at, updated_at) VALUES (?, ?, ?, 'Visit', '2026-11-30T17:00:00', "
                     "'2026-11-30T18:00:00', 'booked', 'manual', 'tok1', 'now', 'now')", (w.a, w.client, contact))


# ---------------------------------------------------------------- 3b.1 consent rules (R6, R23)


def test_a_member_booking_opens_no_reply_window(w):
    ann = w.contact(first_name="Ann", phone="+15595550101", email="ann@x.example")
    with w.crm.transaction() as conn:   # she reached out long ago, by text and email, so only a booking could open it
        conv = w.msg.conversation_for(conn, w.a, w.client, ann)
        conn.execute("UPDATE conversations SET last_inbound_sms = '2026-09-01T00:00:00', "
                     "last_inbound_email = '2026-09-01T00:00:00' WHERE id = ?", (conv,))
    manual_appointment(w, ann)
    with w.crm._reading() as conn:
        for channel in ("sms", "email"):
            assert w.msg._reply_state(conn, w.client, ann, channel) == (False, False), channel


def test_send_confirmation_returns_the_channel_and_follows_consent_when_the_member_acted(w):
    w.ready_sms()
    ann = w.contact(first_name="Ann", phone="+15595550101")
    assert send_confirmation(w.cap, w.a, w.client, ann, "Booked.", subject="s", key="k1") == "sms"   # the customer acted
    bo = w.contact(first_name="Bo", phone="+15595550102")
    assert send_confirmation(w.cap, w.a, w.client, bo, "Booked.", subject="s", key="k2", customer_acted=False) is None
    assert len(w.rows("SELECT id FROM outbox WHERE contact_id = ?", bo)) == 0
    w.crm.record_consent(w.owner, w.a, w.client, bo, channel="sms", status="opted_in", source="phone", evidence="said yes")
    assert send_confirmation(w.cap, w.a, w.client, bo, "Booked.", subject="s", key="k3", customer_acted=False) == "sms"


# ---------------------------------------------------------------- 3b.2 member_free_times and book_for


def test_book_for_matches_a_public_booking_but_marks_the_member(w):
    start = first_member_time(w)
    got = w.cap.book_for(w.owner, w.a, w.client, w.estimate, start, name="Ann Lee", phone="559-555-0101",
                         email="ann@x.example", note="Leaky heater")
    assert got["status"] == "booked" and got["start"] == start and got["person"] == w.plumber and "told" in got
    row = w.rows("SELECT a.status, a.title, a.source, a.note, c.first_name, c.source AS csource FROM appointments a "
                 "JOIN contacts c ON c.id = a.contact_id")[0]
    assert row == {"status": "booked", "title": "Free estimate", "source": "manual", "note": "Leaky heater",
                   "first_name": "Ann", "csource": "booked by a member"}
    conv = w.rows("SELECT unread, last_inbound_sms, last_inbound_email FROM conversations")[0]
    assert (conv["unread"], conv["last_inbound_sms"], conv["last_inbound_email"]) == (0, "", "")   # R6: nothing opened
    assert w.rows("SELECT summary, actor FROM activity WHERE target_type = 'appointment'")[-1]["summary"] == \
        "Free estimate booked by a member"


def test_book_for_refusals(w):
    start = first_member_time(w)
    with pytest.raises(Invalid, match="Add their name and a phone number or email."):
        w.cap.book_for(w.owner, w.a, w.client, w.estimate, start, name="", phone="", email="")
    with pytest.raises(Invalid, match="Pick one of the times shown."):
        w.cap.book_for(w.owner, w.a, w.client, w.estimate, "not a time", name="Ann", phone="5595550101", email="")
    w.cap.book_for(w.owner, w.a, w.client, w.estimate, start, name="Ann", phone="5595550101", email="")
    with pytest.raises(Invalid, match="That time was just taken. Pick another time."):
        w.cap.book_for(w.owner, w.a, w.client, w.estimate, start, name="Bo", phone="5595550102", email="")
    other = w.crm.create_client(w.owner, w.a, name="Westside Dental")
    with pytest.raises(NotFound):
        w.cap.book_for(w.owner, w.a, other, w.estimate, start, name="Bo", phone="5595550102", email="")


def test_staff_may_book_but_client_logins_and_agents_may_not(w):
    staff = w.staff()
    assert w.cap.book_for(staff, w.a, w.client, w.estimate, first_member_time(w, staff), name="Ann",
                          phone="5595550101", email="")["status"] == "booked"
    for actor in (w.agent(["appointment.update"]),):
        with pytest.raises(Forbidden):
            w.cap.book_for(actor, w.a, w.client, w.estimate, first_member_time(w), name="Bo", phone="5595550102",
                           email="")
        with pytest.raises(Forbidden):
            member_times(w, actor)
    w.crm.add_member(w.a, "pat@valley.example", "client")
    with w.crm.transaction() as conn:
        conn.execute("UPDATE members SET user_id = 'u-pat' WHERE email = 'pat@valley.example'")
    from gambit.crm.access import Actor
    with pytest.raises((Forbidden, NotFound)):
        w.cap.book_for(Actor.user("u-pat"), w.a, w.client, w.estimate, first_member_time(w), name="Bo",
                       phone="5595550102", email="")


# ---------------------------------------------------------------- 3b.3 and 3b.4 the pages


from test_ui_home import menv, world  # noqa: E402,F401 - fixtures (demo messaging; capture on)
from ui_helpers import card_of, find_card, find_main, forms, main_choices, parse, plain_text, text_links  # noqa: E402

ALL_WEEK = {d: [["00:00", "23:59"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}


def tomorrow():
    """Tomorrow in Los Angeles (polish batch): from about 9 pm today has no time left after the notice, which made
    the Book a time tests fail every evening."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    return (datetime.now(ZoneInfo("America/Los_Angeles")) + timedelta(days=1)).date().isoformat()


def bookable(menv, world):
    owner, agency, actor, c, _rt = world
    cap = menv.app.config["CAPTURE"]
    pat = cap.add_person(actor, agency, c, name="Pat Plumber", email="pat@valley.example", hours=ALL_WEEK)
    kind = cap.add_type(actor, agency, c, name="Free estimate", minutes=60, people=[pat])
    return cap, kind


def test_calendar_page_has_the_book_a_time_card(menv, world):
    owner, agency, actor, c, _rt = world
    _cap, kind = bookable(menv, world)
    html = owner.get(f"/agency/c/{c}/appointments").get_data(as_text=True)
    h1 = next(n for n in find_main(parse(html)).descendants() if n.tag == "h1")
    assert plain_text(h1) == "Calendar"
    card = card_of(html, "Book a time")
    words = plain_text(card)
    assert "Name" in words and "Phone" in words and "Email" in words
    [book] = [f for f in forms(html, f"/agency/c/{c}/appointments") if f.action.endswith("/book")]
    assert book.fields["type"] == [str(kind)] and len(book.buttons) == 6
    assert all(b.name == "start" and b.value for b in book.buttons)
    assert "More times" in plain_text(find_main(parse(html))) and "Past appointments" in plain_text(find_main(parse(html)))
    assert main_choices(html) <= 5 and len(text_links(html)) <= 2


def test_calendar_groups_today_tomorrow_later(menv, world):
    import ui_support as ui
    from datetime import UTC, datetime, timedelta
    owner, agency, actor, c, _rt = world
    now = datetime.now(UTC).replace(tzinfo=None)
    for n, hours in ((1, 0.5), (2, 24), (3, 24 * 5)):
        person = menv.svc.create_contact(actor, agency, c, first_name=f"P{n}", phone=f"+1559555010{n}")
        ui.appointment(menv.svc, agency, c, person, (now + timedelta(hours=hours)).isoformat(timespec="seconds"))
    html = owner.get(f"/agency/c/{c}/appointments").get_data(as_text=True)
    headings = [plain_text(n) for n in find_main(parse(html)).descendants() if n.tag == "h2"]
    assert [h for h in headings if h in ("Today", "Tomorrow", "Later")] == ["Today", "Tomorrow", "Later"] or \
        [h for h in headings if h in ("Today", "Tomorrow", "Later")] == ["Tomorrow", "Later"]   # near midnight


def test_no_booking_types_says_set_it_up(menv, world):
    from test_messaging_web import staff_client
    owner, agency, _actor, c, _rt = world
    card = card_of(owner.get(f"/agency/c/{c}/appointments").get_data(as_text=True), "Book a time")
    assert "Set up booking to book times here." in plain_text(card) and "Set up booking" in [
        plain_text(n) for n in card.descendants() if n.tag == "a"]
    staff_card = card_of(staff_client(menv, agency).get(f"/agency/c/{c}/appointments").get_data(as_text=True),
                         "Book a time")
    assert "Set up booking to book times here." in plain_text(staff_card)
    assert not [n for n in staff_card.descendants() if n.tag == "a"]


def test_book_a_time_page_books_and_tells(menv, world):
    owner, agency, actor, c, rt = world
    _cap, kind = bookable(menv, world)
    page = owner.get(f"/agency/c/{c}/book?type={kind}&date={tomorrow()}").get_data(as_text=True)
    words = plain_text(find_main(parse(page)))
    assert "Which kind" in words and "Pick a time" in words
    [form] = [f for f in forms(page, f"/agency/c/{c}/book") if f.action.endswith("/book") and f.method == "post"]
    start = form.buttons[0].value
    got = owner.post(f"/agency/c/{c}/book", data={"csrf": menv.csrf(owner), "type": str(kind), "start": start,
                                                 "name": "Ann Lee", "phone": "", "email": "ann@x.example"})
    assert got.status_code == 302 and got.headers["Location"].endswith(f"/agency/c/{c}/appointments")
    with owner.session_transaction() as s:
        assert s["agency_notice"].startswith("Booked Ann Lee for ")
        assert s["agency_notice"].endswith(("We sent her the details.", "We could not send her the details, so tell her yourself."))
    again = owner.post(f"/agency/c/{c}/book", data={"csrf": menv.csrf(owner), "type": str(kind), "start": start,
                                                   "name": "Bo Ray", "phone": "+15595550102", "email": ""})
    assert again.status_code == 200   # spec 10: rendered with what was typed, not a redirect
    html = again.get_data(as_text=True)
    assert "That time was just taken. Pick another time." in html and 'value="Bo Ray"' in html
    assert owner.get(f"/agency/c/{c}/book?type=999999").status_code == 404


# ---------------------------------------------------------------- 3b review fixes (I1, I2, I3)


def test_review_i2_a_double_post_books_once_and_says_booked(menv, world):
    owner, agency, actor, c, rt = world
    _cap, kind = bookable(menv, world)
    page = owner.get(f"/agency/c/{c}/book?type={kind}&date={tomorrow()}").get_data(as_text=True)
    [form] = [f for f in forms(page, f"/agency/c/{c}/book") if f.action.endswith("/book") and f.method == "post"]
    data = {"csrf": menv.csrf(owner), "type": str(kind), "start": next(b.value for b in form.buttons if b.value),
            "name": "Ann Lee", "phone": "", "email": "ann@x.example"}
    assert owner.post(f"/agency/c/{c}/book", data=data).status_code == 302
    owner.get(f"/agency/c/{c}/appointments")   # the first notice is shown
    again = owner.post(f"/agency/c/{c}/book", data=data)
    assert again.status_code == 302 and again.headers["Location"].endswith(f"/agency/c/{c}/appointments")
    with owner.session_transaction() as s:
        assert s["agency_notice"].startswith("Booked Ann Lee for ") and "details" not in s["agency_notice"]
    with menv.svc.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM appointments WHERE client_id = ?", (c,)).fetchone()[0] == 1
    other = dict(data, name="Bo Ray", email="bo@x.example")
    taken = owner.post(f"/agency/c/{c}/book", data=other)
    assert taken.status_code == 200 and "That time was just taken." in taken.get_data(as_text=True)


def test_review_i1_enter_in_a_field_books_nothing(menv, world):
    """Pressing Enter submits with the form's first submit button; a disabled one blocks it (HTML implicit submission)."""
    owner, agency, actor, c, rt = world
    _cap, kind = bookable(menv, world)
    for url in (f"/agency/c/{c}/appointments", f"/agency/c/{c}/book?type={kind}"):
        root = parse(owner.get(url).get_data(as_text=True))
        [form] = [n for n in root.descendants() if n.tag == "form" and (n.attrs.get("action") or "").endswith("/book")]
        first = next(n for n in form.descendants() if n.tag == "button" or (n.tag == "input" and n.attrs.get("type") == "submit"))
        assert "disabled" in first.attrs and first.attrs.get("name") is None, url


def outbox_of(w, contact):
    return [r["channel"] for r in w.rows("SELECT channel FROM outbox WHERE contact_id = ? AND kind = 'message'", contact)]


def contact_named(w, first):
    return w.rows("SELECT id FROM contacts WHERE client_id = ? AND first_name = ?", w.client, first)[0]["id"]


def test_review_i3_a_member_booking_does_not_text_someone_who_never_agreed(w):
    w.ready_sms()
    got = w.cap.book_for(w.owner, w.a, w.client, w.estimate, first_member_time(w), name="Ann Lee", phone="5595550101",
                         email="")
    assert got["told"] is None and outbox_of(w, contact_named(w, "Ann")) == []


def test_review_i3_a_member_booking_emails_the_details(w):
    w.ready_email()
    got = w.cap.book_for(w.owner, w.a, w.client, w.estimate, first_member_time(w), name="Ann Lee", phone="",
                         email="ann@x.example")
    assert got["told"] == "email" and outbox_of(w, contact_named(w, "Ann")) == ["email"]


def test_review_i3_a_customer_who_texted_lately_gets_a_text(w):
    w.ready_sms()
    ann = w.contact(first_name="Ann", last_name="Lee", phone="+15595550101")
    with w.crm.transaction() as conn:   # she texted half an hour ago
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=ann, channel="sms",
                             body="Can you come out?", provider_id="SM1", at="2026-11-27T17:30:00")
    got = w.cap.book_for(w.owner, w.a, w.client, w.estimate, first_member_time(w), name="Ann Lee", phone="5595550101",
                         email="")
    assert got["told"] == "sms" and outbox_of(w, ann) == ["sms"]


def test_review_i3_a_client_login_with_access_to_the_client_is_refused(w):
    from gambit.crm.access import Actor
    w.crm.add_member(w.a, "pat@valley.example", "client")
    with w.crm.transaction() as conn:
        conn.execute("UPDATE members SET user_id = 'u-pat' WHERE email = 'pat@valley.example'")
        member = conn.execute("SELECT id FROM members WHERE email = 'pat@valley.example'").fetchone()[0]
        conn.execute("INSERT INTO member_clients (member_id, client_id) VALUES (?, ?)", (member, w.client))
    with pytest.raises(Forbidden):
        w.cap.book_for(Actor.user("u-pat"), w.a, w.client, w.estimate, first_member_time(w), name="Bo",
                       phone="5595550102", email="")


def test_review_i3_member_times_match_the_public_times_and_keep_the_notice_window(w):
    day = date.fromisoformat("2026-11-27")   # today, 10:00 in Los Angeles; the type needs 120 minutes' notice
    public = w.cap.free_times(w.slug, w.crm.get_client(w.owner, w.a, w.client) and
                              w.rows("SELECT slug FROM booking_types WHERE id = ?", w.estimate)[0]["slug"], start=day, days=3)
    member = w.cap.member_free_times(w.owner, w.a, w.client, w.estimate, start=day, days=3)
    assert member == public
    too_soon = "2026-11-27T18:30:00"   # 10:30 am today, inside the notice window
    assert all(t["start"] != too_soon for t in member.get("2026-11-27", []))
    with pytest.raises(Invalid):
        w.cap.book_for(w.owner, w.a, w.client, w.estimate, too_soon, name="Ann", phone="5595550101", email="")

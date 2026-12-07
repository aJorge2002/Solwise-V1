"""Capture pages (project 4): public booking, change and cancel links, forms and chat (embeddable, bot-checked), the
members' setup pages, and appointments on the one Calendar page."""

from __future__ import annotations

import re
import time

import pytest
from test_agency_web import AgencyEnv, text

import gambit.web.capture_routes as capture_routes
from gambit.capture import chat, forms

HOURS = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}


@pytest.fixture
def env(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setattr(capture_routes, "MIN_SECONDS", 0)   # tests post straight away
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    cap = env.app.config["CAPTURE"]
    pat = cap.add_person(actor, agency, c, name="Pat Plumber", email="pat@valley.example", hours=HOURS)
    cap.add_type(actor, agency, c, name="Free estimate", minutes=60, notice_minutes=0, people=[pat])
    return client, agency, actor, c, cap


def token_from(page):
    return re.search(r'name="t" value="([^"]+)"', page).group(1)


def first_start(page):
    return re.search(r'name="start" value="([^"]+)"', page).group(1)


# ---------------------------------------------------------------- public booking
def test_booking_page_books_and_the_link_cancels(env, world):
    _client, _agency, _actor, c, cap = world
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing", follow_redirects=True))
    assert "Free estimate" in page and "Pick a time" in page   # one type: straight to its page
    response = visitor.post("/b/valley-plumbing/free-estimate", data={"t": token_from(page), "start": first_start(page),
                                                                      "name": "Ann Lee", "phone": "559-555-0101"})
    assert response.status_code == 302 and "/b/m/" in response.headers["Location"]
    manage = text(visitor.get(response.headers["Location"]))
    assert "You are booked" in manage
    token = response.headers["Location"].split("/b/m/")[1].split("?")[0]
    visitor.post(f"/b/m/{token}", data={"t": token_from(manage), "op": "cancel"})
    assert "Cancelled" in text(visitor.get(f"/b/m/{token}"))


def test_bots_and_stale_pages_are_refused(env, world):
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    base = {"start": first_start(page), "name": "Ann", "phone": "559-555-0101"}
    assert visitor.post("/b/valley-plumbing/free-estimate", data={**base, "t": "1.bad"}).status_code == 400
    assert visitor.post("/b/valley-plumbing/free-estimate", data={**base, "t": token_from(page),
                                                                  "website": "spam"}).status_code == 400
    old = str(int(time.time()) - 3 * 60 * 60)
    assert visitor.post("/b/valley-plumbing/free-estimate", data={**base, "t": old + ".x"}).status_code == 400


def test_public_pages_can_be_framed_but_member_pages_cannot(env, world):
    client = world[0]
    visitor = env.app.test_client()
    booking = visitor.get("/b/valley-plumbing/free-estimate")
    assert "X-Frame-Options" not in booking.headers and "frame-ancestors *" in booking.headers["Content-Security-Policy"]
    member = client.get(f"/agency/c/{world[3]}/booking")
    assert member.headers["X-Frame-Options"] == "DENY"


def test_unknown_client_and_hidden_form_are_404(env, world):
    visitor = env.app.test_client()
    for url in ("/b/nobody", "/b/valley-plumbing/nope", "/f/valley-plumbing/nope", "/w/valley-plumbing", "/b/m/nope",
                "/connect/nope"):
        assert visitor.get(url).status_code == 404, url


# ---------------------------------------------------------------- forms and chat
def test_form_page_submits(env, world):
    _client, agency, actor, c, cap = world
    forms.add_form(cap, actor, agency, c, name="Quote request", fields=[
        {"key": "name", "label": "Name", "required": True}, {"key": "email", "label": "Email", "required": True}])
    visitor = env.app.test_client()
    page = text(visitor.get("/f/valley-plumbing/quote-request"))
    sent = text(visitor.post("/f/valley-plumbing/quote-request", data={"t": token_from(page), "name": "Ann Lee",
                                                                       "email": "ann@x.example"}))
    assert "got your request" in sent
    assert env.svc.store.connect().execute("SELECT COUNT(*) FROM form_submissions").fetchone()[0] == 1


def test_chat_round_trip_through_the_inbox(env, world):
    client, agency, actor, c, cap = world
    chat.set_chat(cap, actor, agency, c, on=True, greeting="Hi!")
    visitor = env.app.test_client()
    assert "solwiseChat" in text(visitor.get("/w/valley-plumbing.js"))
    window = text(visitor.get("/w/valley-plumbing"))
    assert "Hi!" in window
    assert "Replies may come from an automated assistant" in window
    stamp = re.search(r'data-t="([^"]+)"', window).group(1)   # 2026-11-23: a new chat needs the window's signed time token
    token = visitor.post("/w/valley-plumbing/send", json={"body": "Do you fix heaters?", "t": stamp}).get_json()["token"]
    conv = env.svc.store.connect().execute("SELECT id FROM conversations").fetchone()[0]
    page = text(client.get(f"/agency/c/{c}/inbox/{conv}"))
    assert "Do you fix heaters?" in page and 'name="channel" value="chat"' in page
    client.post(f"/agency/c/{c}/inbox/{conv}", data={"csrf": env.csrf(client), "channel": "chat", "body": "Yes!"})
    got = visitor.get(f"/w/valley-plumbing/poll?token={token}&after=0").get_json()["messages"]
    assert [m["body"] for m in got] == ["Do you fix heaters?", "Yes!"]


# ---------------------------------------------------------------- members
def test_booking_setup_page_owner_only(env, world):
    client, agency, _actor, c, _cap = world
    page = text(client.get(f"/agency/c/{c}/booking"))
    assert "Pat Plumber" in page and "/b/valley-plumbing" in page and "/connect/" in page
    client.post(f"/agency/c/{c}/booking", data={"csrf": env.csrf(client), "op": "type_add", "name": "Repair visit",
                                                "minutes": "90", "people": "1"})
    assert "Repair visit" in text(client.get(f"/agency/c/{c}/booking"))
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.get(f"/agency/c/{c}/booking").status_code == 404
    assert staff.get(f"/agency/c/{c}/appointments").status_code == 200


def test_appointments_page_and_calendar(env, world):
    client, agency, actor, c, cap = world
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    visitor.post("/b/valley-plumbing/free-estimate", data={"t": token_from(page), "start": first_start(page),
                                                           "name": "Ann Lee", "phone": "559-555-0101"})
    listing = text(client.get(f"/agency/c/{c}/appointments"))
    assert "Ann Lee" in listing
    appt = env.svc.store.connect().execute("SELECT id, start_utc FROM appointments").fetchone()
    client.post(f"/agency/c/{c}/appointments/{appt[0]}", data={"csrf": env.csrf(client), "status": "completed"})
    assert env.svc.store.connect().execute("SELECT status FROM appointments").fetchone()[0] == "completed"
    day = appt[1][:10]
    calendar = text(client.get(f"/work/calendar?view=agenda&date={day}"))
    assert "Free estimate: Ann Lee" in calendar and "Valley Plumbing" in calendar


def test_forms_and_chat_setup_pages(env, world):
    client, _agency, _actor, c, _cap = world
    client.post(f"/agency/c/{c}/forms", data={"csrf": env.csrf(client), "op": "form_add", "name": "Quote request",
                                              "field_name": "required", "field_email": "required", "field_phone": "optional",
                                              "field_message": "optional", "sms_text": "Text me. Reply STOP to opt out."})
    page = text(client.get(f"/agency/c/{c}/forms"))
    assert "Quote request" in page and "/f/valley-plumbing/quote-request" in page
    client.post(f"/agency/c/{c}/chat", data={"csrf": env.csrf(client), "on": "1", "greeting": "Hello there"})
    page = text(client.get(f"/agency/c/{c}/chat"))
    assert "/w/valley-plumbing.js" in page and "Hello there" in page


def test_member_posts_need_csrf(env, world):
    client, _agency, _actor, c, _cap = world
    for url in (f"/agency/c/{c}/booking", f"/agency/c/{c}/forms", f"/agency/c/{c}/chat", f"/agency/c/{c}/appointments/1"):
        assert client.post(url, data={"op": "x"}).status_code == 403, url


def test_review_r6_an_old_chat_window_refreshes_its_token_and_sends(env, world):
    """Review R6 (2026-11-23): the time token in a chat window expires after 2 hours, so a visitor who types later got
    "reload the page" and lost their message. The server marks that error with code "stale"; the chat script then reads a
    fresh token from its own window address and sends once more (only once, so a broken page cannot loop)."""
    from pathlib import Path
    client, agency, actor, c, cap = world
    chat.set_chat(cap, actor, agency, c, on=True, greeting="Hi!")
    visitor = env.app.test_client()
    old = visitor.post("/w/valley-plumbing/send", json={"body": "Hello?", "t": "0.expired"})
    assert old.status_code == 400 and old.get_json()["code"] == "stale"
    script = (Path(__file__).parents[1] / "src" / "gambit" / "web" / "static" / "capture_chat.js").read_text("utf-8")
    assert '"stale"' in script and "fetch(base)" in script and "retried" in script


def test_review_r6_the_retry_waits_until_the_fresh_token_is_old_enough():
    """Review of R6: a token fetched just now is refused as too new (MIN_SECONDS), so the retry must wait longer than
    that before sending again, or every retry fails."""
    import re as re_
    from pathlib import Path
    script = (Path(__file__).parents[1] / "src" / "gambit" / "web" / "static" / "capture_chat.js").read_text("utf-8")
    wait = re_.search(r"sendText\(box, text, true\); \}, (\d+)\)", script)
    assert wait and int(wait.group(1)) > 2 * 1000   # the real MIN_SECONDS is 2

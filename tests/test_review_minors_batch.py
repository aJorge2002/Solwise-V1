"""Held back Minor review items from UI revamp phases 1 to 3e, fixed 2026-11-26 (owner: "just do whatever you need to
do"). Each test names its review item. Fakes only."""

from __future__ import annotations

import re
from pathlib import Path

from test_agency_web import text
from test_capture_web import env, world  # noqa: F401  (fixtures)

CSS = Path(__file__).parents[1] / "src" / "gambit" / "web" / "static" / "ui.css"


def test_3b_m5_a_far_future_day_on_book_a_time_is_not_an_error(env, world):
    client, _agency, _actor, c, _cap = world
    for day in ("9999-12-31", "2099-01-01"):
        response = client.get(f"/agency/c/{c}/book?date={day}")
        assert response.status_code == 200, day


def test_3b_m1_the_time_buttons_have_a_rule():
    from test_ui_css import spaced_css
    css = spaced_css(CSS.read_text(encoding="utf-8"))
    rule = re.search(r"\.ui-times\s*\{([^}]*)\}", css)
    assert rule and "flex-wrap: wrap" in rule.group(1) and "gap:" in rule.group(1)


def test_3b_m12_calendar_times_name_the_date_not_only_the_weekday(env, world):
    client, _agency, _actor, c, _cap = world
    page = text(client.get(f"/agency/c/{c}/appointments"))
    labels = re.findall(r'name="start" value="[^"]+"><span>([^<]+)</span>', page)
    assert labels, page
    for label in labels:
        assert re.match(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{1,2}, \d", label), label


def test_3b_m9_an_archived_client_offers_no_booking(env, world):
    client, agency, actor, c, _cap = world
    assert "Book a time" in text(client.get(f"/agency/c/{c}/appointments"))
    env.svc.archive_client(actor, agency, c)
    page = text(client.get(f"/agency/c/{c}/appointments"))
    assert 'id="cal-book"' not in page and 'name="start"' not in page


def test_3c_m7_consent_pills_show_their_state(env, world):
    client, agency, actor, c, _cap = world
    k = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    client.post(f"/agency/c/{c}/contacts/{k}/consent", data={"csrf": env.csrf(client), "channel": "sms",
                                                               "status": "opted_out"})
    page = text(client.get(f"/agency/c/{c}/contacts/{k}"))
    assert '<span class="ui-pill ui-pill--bad">Text: Opted out</span>' in page
    assert '<span class="ui-pill">Call: Unknown</span>' in page   # unknown stays quiet
    source = (Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates" / "agency" / "contact.html").read_text(
        encoding="utf-8")
    assert "'opted_in': ' ui-pill--good'" in source   # a member cannot opt someone in here; the page still shows it green


def test_3a_m5_an_empty_filter_does_not_say_no_calls_yet(env, world):
    client, _agency, _actor, c, _cap = world
    assert "No calls yet." in text(client.get(f"/agency/c/{c}/calls"))
    for show, words in (("missed", "No missed calls."), ("answered", "No answered calls."),
                        ("recorded", "No recorded calls.")):
        page = text(client.get(f"/agency/c/{c}/calls?show={show}"))
        assert words in page and "No calls yet." not in page, show


# ---------------------------------------------------------------- review fixes (minors batch review: M-a to M-d)
def test_review_ma_a_crafted_far_start_is_refused_not_an_error(env, world):
    client, _agency, _actor, c, _cap = world
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    token = re.search(r'name="t" value="([^"]+)"', page).group(1)
    for start in ("9999-12-31T12:00:00", "0001-01-01T00:00:00"):
        response = visitor.post("/b/valley-plumbing/free-estimate", data={"t": token, "start": start, "name": "Ann Lee",
                                                                          "phone": "559-555-0101"})
        assert response.status_code in (200, 400) and "Pick one of the times shown." in text(response), start
    booked = client.post(f"/agency/c/{c}/book", data={"csrf": env.csrf(client), "type": "1", "name": "Ann Lee",
                                                      "phone": "559-555-0101", "start": "9999-12-31T12:00:00"})
    assert booked.status_code in (200, 302, 400)


def test_review_mb_the_workspace_calendar_survives_far_dates(env, world):
    client, *_ = world
    for query in ("date=9999-12-15", "date=9999-12-31&view=week", "date=0001-01-01&view=week", "date=0001-01-01"):
        assert client.get(f"/work/calendar?{query}").status_code == 200, query


def test_review_mc_an_archived_client_has_no_book_a_time_link_or_page(env, world):
    client, agency, actor, c, _cap = world
    k = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", phone="+15595550101")
    assert f"/agency/c/{c}/book?contact={k}" in text(client.get(f"/agency/c/{c}/contacts/{k}"))
    env.svc.archive_client(actor, agency, c)
    assert f"/agency/c/{c}/book?contact={k}" not in text(client.get(f"/agency/c/{c}/contacts/{k}"))
    response = client.get(f"/agency/c/{c}/book")
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/agency/c/{c}/appointments")

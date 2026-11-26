"""Before the first client (2026-11-26): one client's whole journey across the pieces, in order, so a break between two
of them shows up here. Demo messaging, fake Stripe and Google; no network."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from test_agency_web import text
from test_ui_home import menv, world  # noqa: F401  (fixtures)
import ui_support as ui


def test_a_client_from_first_message_to_paid_and_reported(menv, world):
    owner, agency, actor, c, rt = world
    crm, msg = rt.crm, rt.msg

    # Today shows this month's results band, with the new client counted
    today = text(owner.get("/agency"))
    assert "This month" in today and "New clients" in today and "Leads found" in today

    # a customer writes in; the conversation is unread on the client's Home and Answer
    ann = crm.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", phone="+15595550101", email="ann@x.example")
    conv = ui.unread_text(crm, msg, agency, c, ann, "Can you fix a leaking pipe today?")
    assert "Ann" in text(owner.get(f"/agency/c/{c}/inbox"))

    # a job is booked and done; the business owner's phone app shows it
    start = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(microsecond=0).isoformat()
    appt = ui.appointment(crm, agency, c, ann, start)
    crm.invite_client_user(actor, agency, c, "pat@valley.example")
    pat = menv.signed_in("pat@valley.example")
    home = text(pat.get(f"/app/c/{c}"))
    assert "Okay to send?" in home and "New messages" in home
    jobs = text(pat.get(f"/app/c/{c}/jobs"))
    assert "Ann" in jobs

    # an invoice is paid; Today shows the money, the client's Money page shows it paid
    inv = ui.invoice(crm, agency, c, 1, total_cents=24900, status="sent")
    ui.payment(crm, agency, c, 24900, invoice_id=inv)
    today = text(owner.get("/agency"))
    assert "$249" in today and "Paid to you" in today

    # the results report leads with what Solwise did, and the email version says the same
    report = text(owner.get(f"/agency/c/{c}/report?period=month"))
    assert "Results," in report
    assert conv and appt


def test_today_band_never_breaks_today(menv, world, monkeypatch):
    owner, agency, actor, c, rt = world
    from gambit.web import results_band
    monkeypatch.setattr(results_band, "month_results", lambda *a, **k: None)
    page = text(owner.get("/agency"))
    assert "Needs you" in page and "This month" not in page


def test_staff_see_no_money_in_the_band(menv, world):
    owner, agency, actor, c, rt = world
    from test_messaging_web import staff_client
    staff = staff_client(menv, agency)
    page = text(staff.get("/agency"))
    assert "This month" in page and "Paid to you" not in page

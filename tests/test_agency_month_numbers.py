"""The agency's own numbers this month (2026-12-09): follow ups sent, leads won, emails received and AI answers sent,
on Today and on Client reports. Demo messaging; no network."""

from __future__ import annotations

import secrets

from test_agency_web import text
from test_ui_home import menv, world  # noqa: F401  (fixtures)
import ui_support as ui


def _email_in(crm, msg, agency, client, contact):
    with crm.transaction() as conn:
        msg.record_inbound(conn, agency_id=agency, client_id=client, contact_id=contact, channel="email",
                           body="How much is it?", provider_id=f"EM{secrets.token_hex(6)}", at=ui.stamp(crm))


def _answer(crm, agency, client, conversation):
    job = ui.sol_suggestion(crm, agency, client, conversation)
    with crm.transaction() as conn:
        conn.execute("UPDATE ai_reply_jobs SET status = 'sent' WHERE id = ?", (job,))


def _followup_sent(store, owner, now):
    with store._open() as conn:
        conn.execute("INSERT INTO followups (owner_id, draft_id, step, due_at, status, created_at, finished_at) "
                     "VALUES (?, 1, 1, ?, 'sent', ?, ?)", (owner, now, now, now))
        conn.commit()


def _band(menv, rt, agency, actor):
    from gambit.web.results_band import month_results
    every = rt.crm.visible_clients(actor, agency, include_archived=True)
    return month_results(rt.crm, agency, frozenset(), menv.app.config["OUTREACH_STORE"], str(actor.id), every, False)


def test_the_band_counts_won_emails_in_ai_answers_and_follow_ups(menv, world):
    owner, agency, actor, c, rt = world
    crm, msg = rt.crm, rt.msg
    crm.create_contact(actor, agency, c, first_name="Won", email="won@lead.example", source="outreach")
    ann = crm.create_contact(actor, agency, c, first_name="Ann", email="ann@x.example", phone="+15595550101")
    _email_in(crm, msg, agency, c, ann)
    conv = ui.unread_text(crm, msg, agency, c, ann)
    _answer(crm, agency, c, conv)
    ui.sol_suggestion(crm, agency, c, conv)   # a waiting suggestion is not an answer sent
    _followup_sent(menv.app.config["OUTREACH_STORE"](), str(actor.id), crm._now())

    got = _band(menv, rt, agency, actor)
    assert got["won"] == 1 and got["emails_in"] == 1 and got["ai_answers"] == 1 and got["followups"] == 1


def test_the_band_counts_only_this_agencys_clients(menv, world):
    owner, agency, actor, c, rt = world
    crm, msg = rt.crm, rt.msg
    other = crm.create_agency("Other Agency", "other@agency.example")
    other_client = menv.signed_in("other@agency.example")
    other_actor = menv.owner_actor(other_client, "other@agency.example")
    oc = crm.create_client(other_actor, other, name="Elsewhere Co")
    crm.create_contact(other_actor, other, oc, first_name="X", email="x@lead.example", source="outreach")
    bob = crm.create_contact(other_actor, other, oc, first_name="Bob", email="bob@x.example")
    _email_in(crm, msg, other, oc, bob)

    got = _band(menv, rt, agency, actor)
    assert got["won"] == 0 and got["emails_in"] == 0 and got["ai_answers"] == 0


def test_today_and_client_reports_show_the_new_numbers(menv, world):
    owner, agency, actor, c, rt = world
    today = text(owner.get("/agency"))
    for word in ("Follow ups sent", "Leads won", "Emails received", "AI answers sent", "Your leads found"):
        assert word in today
    reports = text(owner.get("/agency/results"))
    assert "This month" in reports and "Leads won" in reports and "Monthly reports" in reports


def test_client_reports_still_show_when_the_band_breaks(menv, world, monkeypatch):
    owner, agency, actor, c, rt = world
    from gambit.web import results_band
    monkeypatch.setattr(results_band, "month_results", lambda *a, **k: None)
    page = text(owner.get("/agency/results"))
    assert "Monthly reports" in page and "Leads won" not in page

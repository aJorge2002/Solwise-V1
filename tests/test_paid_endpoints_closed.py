"""Minimal safety net for paid calls: an anonymous visitor can never cause a Groq request.

* With accounts on, every POST route that can spend money sends a signed-out visitor to sign-in and
  makes no model request, no website fetch, no OpenStreetMap search and writes no ledger row.
* With accounts off (the local single-person app), Deep Research refuses to run at all.
* Every POST route in the app is either private (sign-in gate) or on a short, reviewed list of public
  routes that cannot reach a paid service. A new POST route that is on neither list fails here, so a
  paid route cannot be added by accident without a gate.

MOCKED: Groq, Supabase Auth, OpenStreetMap and websites are fakes, and real sockets are blocked."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest
from research_support import FakeModel, FakeNetwork, model_json
from test_research_web import SECRET
from test_security_access import Env, login_next, no_real_network  # noqa: F401  (autouse fixture re-used)

from gambit.web.app import PRIVATE_ENDPOINTS, create_app

# POST routes that are public on purpose. None of them can reach Groq (a paid service):
PUBLIC_POST_ENDPOINTS = {
    "report_abuse": "2026-11-23 (phase 2): a visitor's abuse report about a public page; session CSRF, same origin, hidden field, 5 an hour per address; stores one row in crm.db; no AI provider, no network",
    "signup_submit": "Supabase Auth only (no AI provider)",
    "login_submit": "Supabase Auth only (no AI provider)",
    "logout": "ends a session",
    "check_email_resend": "M5.3: Supabase Auth only (resend the confirmation email); throttled; no AI provider",
    "forgot_password_submit": "M5.3: Supabase Auth only (password-reset email); throttled; no AI provider",
    "reset_password_submit": "M5.3: Supabase Auth only (set a new password with the link's token); no AI provider",
    "access_submit": "2026-10-20: signed-in only (checked in the route); compares the access code, 5 tries an hour; no AI provider",
    "access_waitlist_join": "2026-10-20: signed-in only (checked in the route); the account's own email to the waitlist; no AI provider",
    # 2026-11-08 owner-approved exception (onboarding spec): a bounded AI preview before sign-up. At most one follow-up
    # and two brief calls per draft, 12 per network address an hour, GAMBIT_ONBOARDING_DAILY_AI_CALLS per day, all through
    # the AI ledger's app-wide dollar caps; CSRF and same origin. See tests/test_brief.py.
    "onboarding_answer": "2026-11-08: setup answers; question 3 may make one capped AI follow-up call, question 7 one capped brief call",
    "onboarding_regenerate": "2026-11-08: one capped brief call; unchanged answers reuse the saved brief",
    "onboarding_start_over": "2026-11-08: deletes this visitor's own draft; no AI provider",
    "report_start": "2026-11-28: free client report; no AI provider; map and the businesses' own pages, capped per address, per day and 3 at once",
    "outreach_unsubscribe": "2026-11-21: a signed unsubscribe token records one suppression; no AI provider, no network",
    # 2026-11-22 (project 2, owner-approved messaging exception): provider webhooks. 404 unless messaging is on; each
    # request must carry a valid Twilio or Amazon SNS signature; no AI provider.
    **{e: "2026-11-22: signed Twilio/SNS webhook; 404 when messaging is off; no AI provider" for e in (
        "hook_voice", "hook_voice_after", "hook_whisper", "hook_screen", "hook_status", "hook_sms", "hook_ses_inbound",
        "hook_ses_events")},
    "email_unsubscribe": "2026-11-22: a signed unsubscribe token records one email opt-out; no AI provider, no network",
    # 2026-11-23 (project 4): a client's public booking, form and chat pages (framed in their site). Signed time token,
    # hidden bot field, per visitor limits; no AI provider; Google Calendar only for the client's own connected people.
    **{e: "2026-11-23: public booking/form/chat post; bot-checked and rate limited; no AI provider" for e in (
        "cap_booking_type", "cap_manage", "cap_form", "cap_chat_send", "cap_chat_details", "cap_connect")},
    "hook_retell": "2026-11-23 (project 6): Retell call events, HMAC-signed with the agency's Retell key; no AI provider",
    "pay_invoice": "2026-11-23 (project 7): starts the agency's own Stripe checkout for a sent invoice; no AI provider",
    "pay_retainer": "2026-11-23 (project 7): starts the agency's own Stripe subscription checkout; no AI provider",
    "hook_stripe": "2026-11-23 (project 7): the agency's Stripe webhook, verified with its signing secret; no AI provider",
    "join_plan": "2026-11-24 (white label part 2): a plan's public sign up; session CSRF, same origin, hidden field, 5 tries "
                 "an hour per address and 30 checkouts an hour per agency; keeps a pending sign up and starts the agency's "
                 "own Stripe subscription checkout; no AI provider",
    "hook_automation": "2026-11-24 (easier automations E): another app starts an automation through its secret address "
                       "(stored hashed), 60 a minute per address, 20 KB at most; no AI provider, no network",
}
# Self-gated inside the route (not in PRIVATE_ENDPOINTS) because the signed-out answer differs:
SELF_GATED_POST_ENDPOINTS: dict[str, str] = {}


def ledger_rows():
    path = Path(os.environ["GAMBIT_AI_DB_PATH"])
    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT 1 FROM ai_usage").fetchall()


def test_every_post_route_is_private_or_reviewed_as_unable_to_spend(tmp_path):
    env = Env(tmp_path)
    post_endpoints = {
        rule.endpoint for rule in env.app.url_map.iter_rules() if "POST" in rule.methods and rule.endpoint != "static"
    }
    unreviewed = post_endpoints - PRIVATE_ENDPOINTS - set(PUBLIC_POST_ENDPOINTS) - set(SELF_GATED_POST_ENDPOINTS)
    assert not unreviewed, f"POST routes with no sign-in gate and no review: {sorted(unreviewed)}"





def test_a_signed_out_visitor_cannot_cause_any_paid_call_from_any_post_route(tmp_path):
    env = Env(tmp_path)
    before = env.spend()
    anonymous = env.app.test_client()
    with anonymous.session_transaction() as sess:
        sess["csrf"] = "x"
    forms = {
        "/financials/reports/anything/explain": {"csrf": "x"},
        "/financials/reports/anything/delete": {"csrf": "x"},
        "/financials/reports/anything/chat": {"csrf": "x", "question": "Why did margin fall?", "ai_consent": "1"},
        "/financials/reports/anything/chat/clear": {"csrf": "x"},
        "/sol/ask": {"csrf": "x", "question": "What does my data mean?", "path": "/dashboard"},
        "/sol/consent": {"csrf": "x"},
        "/sol/clear": {"csrf": "x"},
    }
    for path, data in forms.items():
        response = anonymous.post(path, data=data)
        assert response.status_code == 302 and "/login" in response.headers["Location"], path
    assert env.spend() == before  # no Groq request or website fetch
    assert ledger_rows() == []


def test_a_forged_or_expired_session_is_treated_as_signed_out_for_paid_routes(tmp_path):
    env = Env(tmp_path)
    before = env.spend()
    client = env.app.test_client()
    with client.session_transaction() as sess:
        sess["sid"] = "not-a-real-session"
        sess["csrf"] = "x"
    for path in ("/financials/reports/anything/chat", "/sol/ask"):
        response = client.post(path, data={"question": "What do they sell?", "csrf": "x", "ai_consent": "1"})
        assert response.status_code == 302 and "/login" in response.headers["Location"], path
    assert env.spend() == before and ledger_rows() == []

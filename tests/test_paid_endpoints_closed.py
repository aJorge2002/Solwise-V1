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
    "signup_submit": "Supabase Auth only (no AI provider)",
    "login_submit": "Supabase Auth only (no AI provider)",
    "logout": "ends a session",
    "owner_find_on_map": "one free OpenStreetMap search; never Groq",
    "check_email_resend": "M5.3: Supabase Auth only (resend the confirmation email); throttled; no AI provider",
    "forgot_password_submit": "M5.3: Supabase Auth only (password-reset email); throttled; no AI provider",
    "reset_password_submit": "M5.3: Supabase Auth only (set a new password with the link's token); no AI provider",
    "waitlist_join": "2026-10-12: stores an email address only; CSRF, spam trap, 5 per visitor an hour; no AI provider",
    "access_submit": "2026-10-20: signed-in only (checked in the route); compares the access code, 5 tries an hour; no AI provider",
    "access_waitlist_join": "2026-10-20: signed-in only (checked in the route); the account's own email to the waitlist; no AI provider",
    # 2026-11-08 owner-approved exception (onboarding spec): a bounded AI preview before sign-up. At most one follow-up
    # and two brief calls per draft, 12 per network address an hour, GAMBIT_ONBOARDING_DAILY_AI_CALLS per day, all through
    # the AI ledger's app-wide dollar caps; CSRF and same origin. See tests/test_brief.py.
    "onboarding_answer": "2026-11-08: setup answers; question 3 may make one capped AI follow-up call, question 7 one capped brief call",
    "onboarding_regenerate": "2026-11-08: one capped brief call; unchanged answers reuse the saved brief",
    "onboarding_start_over": "2026-11-08: deletes this visitor's own draft; no AI provider",
}
# Self-gated inside the route (not in PRIVATE_ENDPOINTS) because the signed-out answer differs:
SELF_GATED_POST_ENDPOINTS = {"deep_research_start": "refuses when accounts are off, redirects to sign-in when signed out"}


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
    business_id = env.saved()
    before = env.spend()
    anonymous = env.app.test_client()
    with anonymous.session_transaction() as sess:
        sess["csrf"] = "x"
    forms = {
        f"/research/{business_id}": {"search_again": "1"},
        f"/website/{business_id}": {"url": "https://example.test"},
        "/deep-research": {"question": "What do they sell?", "business_id": business_id, "csrf": "x"},
        "/discover": {"category": "cafe", "area": "san-luis-obispo"},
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
    login_next(anonymous.post("/research/" + business_id))
    assert env.spend() == before  # no OpenStreetMap search, Groq request or website fetch
    assert ledger_rows() == []


def test_a_forged_or_expired_session_is_treated_as_signed_out_for_paid_routes(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    before = env.spend()
    client = env.app.test_client()
    with client.session_transaction() as sess:
        sess["sid"] = "not-a-real-session"
        sess["csrf"] = "x"
    for path in (f"/research/{business_id}", "/deep-research"):
        response = client.post(path, data={"question": "What do they sell?", "business_id": business_id, "csrf": "x"})
        assert response.status_code == 302 and "/login" in response.headers["Location"], path
    assert env.spend() == before and ledger_rows() == []


def test_with_accounts_off_deep_research_refuses_to_run_and_makes_no_call(tmp_path):
    model, network = FakeModel(model_json(), search="NONE"), FakeNetwork()
    app = create_app(
        db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
        research_dir=str(tmp_path / "research"), deep_research_dir=str(tmp_path / "deep_research"),
        site_fetcher_factory=network.factory(), client_factory=lambda key: model,
        environ={"GROQ_API_KEY": SECRET},  # a key is present and accounts are off: the local single-person app
    )
    app.testing = True
    assert app.extensions["gambit"].auth_on is False
    client = app.test_client()
    client.get("/deep-research")
    with client.session_transaction() as sess:
        sess["csrf"] = "x"
    response = client.post("/deep-research", data={"question": "What do they sell?", "csrf": "x"})
    assert response.status_code == 404 and "Sign-in is not set up" in response.get_data(as_text=True)
    assert not model.calls and not model.search_calls and not network.requests
    assert ledger_rows() == []


def test_no_provider_key_means_no_paid_call_even_when_signed_in(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()
    analyst = env.signed_in("keyless@test.co")
    analyst.post(f"/research/{business_id}", data={"search_again": "1"})
    assert env.spend()[1] > 0  # control: with the key, the signed-in analyst's run does reach the model
    after_keyed = env.spend()
    env.app.extensions["gambit"].environ.pop("GROQ_API_KEY")  # the master switch: no key, no paid call
    analyst.post(f"/research/{business_id}", data={"search_again": "1"})
    analyst.get("/deep-research")
    assert env.spend()[1:3] == after_keyed[1:3]

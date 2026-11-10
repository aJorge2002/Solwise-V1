"""2026-11-10: the owner's funnel, homepage visit to paid, recorded once per visitor with no content, and the admin
report that prints it in journey order."""

from __future__ import annotations

from test_billing import STRIPE_ENV
from test_brief import FakeModel, finish
from test_financial_upload_web import FinEnv

from gambit.billing.admin import JOURNEY, funnel_lines


def make_env(tmp_path):
    return FinEnv(tmp_path, model=FakeModel(), extra_env={"GAMBIT_PAYWALL": "1", **STRIPE_ENV})


def test_homepage_and_questions_are_counted_once_per_visitor(tmp_path):
    env = make_env(tmp_path)
    client = env.app.test_client()
    client.get("/")
    client.get("/")
    client.get("/get-started")          # the homepage button
    finish(client)
    client.get("/get-started/brief")
    counts = env.app.extensions["gambit"].billing.store.funnel_counts()
    assert counts["home_viewed"] == 1 and counts["onboarding_started"] == 1 and counts["preview_viewed"] == 1
    assert all(counts[f"question_answered:q{n}"] == 1 for n in range(1, 5))


def test_the_first_upload_is_counted_for_the_account(tmp_path):
    env = make_env(tmp_path)
    client = env.signed_in("owner@test.co")
    billing = env.app.extensions["gambit"].billing
    billing.store.add_grant("id-owner@test.co", "growth", source="admin", days=7)
    env.upload(client)
    env.upload(client, name="again.csv")
    assert billing.store.funnel_counts().get("first_upload") == 1


def test_the_admin_report_lists_the_journey_in_order_with_shares():
    lines = funnel_lines({"home_viewed": 200, "onboarding_started": 50, "subscription_activated": 1, "checkout_started": 2})
    assert lines[0].startswith("Homepage visit") and "200" in lines[0]
    assert lines[1].startswith("Started the questions") and "25% of previous" in lines[1]
    assert lines[len(JOURNEY) - 1].startswith("Paid")
    assert lines[len(JOURNEY)] == "Other steps:" and "checkout_started" in lines[-1]

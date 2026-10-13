"""The AI cost ledger: pricing, spending limits, reservations that cannot be raced, failure handling,
and the owner-scoped store for saved interpretations. Offline; no provider is contacted."""

from __future__ import annotations

import sqlite3
import threading

import pytest

from gambit.insights.ledger import (
    AiLedger,
    BudgetExceeded,
    LedgerSchemaError,
    Limits,
    Pricing,
    limits_from_env,
    pricing_from_env,
)

USD = 1_000_000  # micro-USD per dollar
PRICING = Pricing(input_micro_per_mtok=75_000, output_micro_per_mtok=300_000)  # $0.075 / $0.30 per million


class Clock:
    def __init__(self, text="2026-10-10T12:00:00+00:00"):
        self.text = text

    def __call__(self):
        return self.text


def make_ledger(tmp_path, clock=None):
    return AiLedger(tmp_path / "ai_usage.db", clock=clock or Clock())


def limits(**overrides):
    base = dict(user_daily_micro=USD, user_total_micro=10 * USD, user_credits=100, app_daily_micro=10 * USD,
                app_monthly_micro=100 * USD)
    return Limits(**{**base, **overrides})


def reserve(ledger, owner="u1", cost=1000, lim=None, **kwargs):
    return ledger.reserve(owner, provider="groq", model="m", purpose="interpretation", max_cost_micro=cost,
                          limits=lim or limits(), **kwargs)


# ---------------------------------------------------------------- pricing


def test_cost_is_exact_integer_micro_dollars_rounded_up():
    assert PRICING.cost_micro(1000, 500) == 225  # 75 + 150 micro-dollars
    assert PRICING.cost_micro(1, 0) == 1  # a fraction of a micro-dollar is never rounded down to free
    assert PRICING.cost_micro(0, 0) == 0
    assert isinstance(PRICING.cost_micro(123, 456), int)


def test_pricing_comes_from_configuration_and_never_from_floats():
    assert pricing_from_env({}) == Pricing(75_000, 300_000)  # documented default
    custom = pricing_from_env({"GAMBIT_AI_PRICE_INPUT_USD_PER_MTOK": "0.10", "GAMBIT_AI_PRICE_OUTPUT_USD_PER_MTOK": "0.5"})
    assert custom == Pricing(100_000, 500_000)
    for bad in ("abc", "-1", "nan", "1e3", "0.1234567"):
        with pytest.raises(ValueError):
            pricing_from_env({"GAMBIT_AI_PRICE_INPUT_USD_PER_MTOK": bad})


def test_limits_have_conservative_defaults_and_can_be_configured():
    default = limits_from_env({})
    assert default.user_daily_micro <= USD and default.user_total_micro <= 5 * USD
    assert default.app_daily_micro <= 10 * USD and default.user_credits <= 50
    custom = limits_from_env({"GAMBIT_AI_USER_DAILY_USD": "0.25", "GAMBIT_AI_APP_DAILY_USD": "3", "GAMBIT_AI_USER_CREDITS": "7"})
    assert (custom.user_daily_micro, custom.app_daily_micro, custom.user_credits) == (250_000, 3 * USD, 7)
    with pytest.raises(ValueError):
        limits_from_env({"GAMBIT_AI_USER_DAILY_USD": "-1"})


# ---------------------------------------------------------------- reserve, settle, fail


def test_a_settled_request_records_provider_model_tokens_and_cost(tmp_path):
    ledger = make_ledger(tmp_path)
    rid = reserve(ledger, cost=5000, report_id="rep_1")
    ledger.settle(rid, input_tokens=1000, output_tokens=500, tokens_reported=True, cost_micro=225)
    with sqlite3.connect(tmp_path / "ai_usage.db") as conn:
        row = conn.execute("SELECT owner_id, provider, model, purpose, report_id, status, reserved_micro, cost_micro, "
                           "input_tokens, output_tokens, tokens_reported, credits_charged FROM ai_usage").fetchone()
    assert row == ("u1", "groq", "m", "interpretation", "rep_1", "settled", 5000, 225, 1000, 500, 1, 1)
    usage = ledger.usage_for("u1")
    assert (usage.spent_today_micro, usage.spent_total_micro, usage.credits_used) == (225, 225, 1)


def test_provider_cost_and_user_credits_are_tracked_separately(tmp_path):
    ledger = make_ledger(tmp_path)
    rid = reserve(ledger, cost=5000, credits=2)
    ledger.settle(rid, input_tokens=10, output_tokens=10, tokens_reported=True, cost_micro=4)
    usage = ledger.usage_for("u1")
    assert usage.spent_total_micro == 4 and usage.credits_used == 2


def test_the_reserved_amount_counts_immediately_and_is_replaced_by_the_actual_cost(tmp_path):
    ledger = make_ledger(tmp_path)
    rid = reserve(ledger, cost=5000)
    assert ledger.usage_for("u1").spent_today_micro == 5000
    ledger.settle(rid, input_tokens=1, output_tokens=1, tokens_reported=True, cost_micro=2)
    assert ledger.usage_for("u1").spent_today_micro == 2


def test_a_failed_request_that_cost_nothing_is_refunded_in_money_and_credits(tmp_path):
    ledger = make_ledger(tmp_path)
    rid = reserve(ledger, cost=5000)
    ledger.fail(rid, error_code="rate_limited")
    usage = ledger.usage_for("u1")
    assert (usage.spent_today_micro, usage.credits_used) == (0, 0)


def test_a_timeout_may_still_have_been_billed_so_its_reservation_stays_charged(tmp_path):
    ledger = make_ledger(tmp_path)
    rid = reserve(ledger, cost=5000)
    ledger.fail(rid, error_code="timeout", charge_micro=5000)
    usage = ledger.usage_for("u1")
    assert usage.spent_today_micro == 5000 and usage.credits_used == 0  # the user is not charged a credit


def test_settling_twice_or_an_unknown_reservation_is_rejected(tmp_path):
    ledger = make_ledger(tmp_path)
    rid = reserve(ledger)
    ledger.settle(rid, input_tokens=1, output_tokens=1, tokens_reported=True, cost_micro=1)
    with pytest.raises(ValueError):
        ledger.settle(rid, input_tokens=1, output_tokens=1, tokens_reported=True, cost_micro=1)
    with pytest.raises(ValueError):
        ledger.fail(999, error_code="x")


# ---------------------------------------------------------------- limits


@pytest.mark.parametrize("scope, lim", [
    ("user_daily", dict(user_daily_micro=1500)),
    ("user_total", dict(user_total_micro=1500)),
    ("user_credits", dict(user_credits=1)),
    ("app_daily", dict(app_daily_micro=1500)),
    ("app_monthly", dict(app_monthly_micro=1500)),
])
def test_each_limit_blocks_the_next_request_and_names_which_one(tmp_path, scope, lim):
    ledger = make_ledger(tmp_path)
    reserve(ledger, cost=1000, lim=limits(**lim))  # fits
    with pytest.raises(BudgetExceeded) as info:
        reserve(ledger, cost=1000, lim=limits(**lim))
    assert info.value.scope == scope
    assert ledger.usage_for("u1").credits_used == 1  # the blocked request left no row behind


def test_one_users_limit_does_not_block_another_user_but_the_app_limit_blocks_everyone(tmp_path):
    ledger = make_ledger(tmp_path)
    lim = limits(user_daily_micro=1500, app_daily_micro=2500)
    reserve(ledger, "alice", 1000, lim)
    with pytest.raises(BudgetExceeded):
        reserve(ledger, "alice", 1000, lim)
    reserve(ledger, "bob", 1000, lim)
    with pytest.raises(BudgetExceeded) as info:
        reserve(ledger, "carol", 1000, lim)
    assert info.value.scope == "app_daily"


def test_daily_limits_reset_the_next_day_but_the_total_allowance_does_not(tmp_path):
    clock = Clock()
    ledger = make_ledger(tmp_path, clock)
    lim = limits(user_daily_micro=1500, user_total_micro=2500)
    rid = reserve(ledger, cost=1000, lim=lim)
    ledger.settle(rid, input_tokens=1, output_tokens=1, tokens_reported=True, cost_micro=1000)
    clock.text = "2026-10-11T00:00:01+00:00"
    rid = reserve(ledger, cost=1000, lim=lim)  # a new day: allowed
    ledger.settle(rid, input_tokens=1, output_tokens=1, tokens_reported=True, cost_micro=1000)
    clock.text = "2026-10-12T00:00:01+00:00"
    with pytest.raises(BudgetExceeded) as info:
        reserve(ledger, cost=1000, lim=lim)  # the lifetime allowance is spent
    assert info.value.scope == "user_total"


def test_concurrent_requests_cannot_overspend_the_budget(tmp_path):
    ledger = make_ledger(tmp_path)
    lim = limits(user_daily_micro=3500)  # room for exactly three reservations of 1000
    results = []
    gate = threading.Barrier(12)

    def attempt():
        gate.wait()
        try:
            reserve(ledger, cost=1000, lim=lim)
            results.append("ok")
        except BudgetExceeded:
            results.append("blocked")

    threads = [threading.Thread(target=attempt) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 3 and results.count("blocked") == 9
    assert ledger.usage_for("u1").spent_today_micro == 3000


def test_an_owner_id_is_required(tmp_path):
    ledger = make_ledger(tmp_path)
    for bad in ("", "   ", None):
        with pytest.raises(ValueError):
            reserve(ledger, owner=bad)


# ---------------------------------------------------------------- saved interpretations


def test_interpretations_are_owner_scoped_and_deleted_with_their_report(tmp_path):
    ledger = make_ledger(tmp_path)
    ledger.save_interpretation("alice", "rep_1", "key1", '{"items": []}', ledger_id=None)
    assert ledger.get_interpretation("alice", "rep_1", "key1") == '{"items": []}'
    assert ledger.get_interpretation("bob", "rep_1", "key1") is None  # not yours = not found
    assert ledger.get_interpretation("alice", "rep_1", "other") is None
    assert ledger.delete_interpretations("bob", "rep_1") == 0
    assert ledger.get_interpretation("alice", "rep_1", "key1") is not None
    assert ledger.delete_interpretations("alice", "rep_1") == 1
    assert ledger.get_interpretation("alice", "rep_1", "key1") is None


def test_deleting_a_report_keeps_the_cost_record_but_it_holds_no_financial_content(tmp_path):
    ledger = make_ledger(tmp_path)
    rid = reserve(ledger, cost=100, report_id="rep_1")
    ledger.settle(rid, input_tokens=1, output_tokens=1, tokens_reported=True, cost_micro=1)
    ledger.save_interpretation("u1", "rep_1", "k", "{}", ledger_id=rid)
    ledger.delete_interpretations("u1", "rep_1")
    assert ledger.usage_for("u1").spent_total_micro == 1  # the audit trail of spend remains
    with sqlite3.connect(tmp_path / "ai_usage.db") as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_usage)")}
    assert columns.isdisjoint({"prompt", "response", "content", "text", "payload"})


def test_summary_reports_cost_failures_and_cost_per_request(tmp_path):
    ledger = make_ledger(tmp_path)
    for tokens_cost in (100, 300):
        rid = reserve(ledger, cost=1000)
        ledger.settle(rid, input_tokens=10, output_tokens=10, tokens_reported=True, cost_micro=tokens_cost)
    ledger.fail(reserve(ledger, "u2", cost=1000), error_code="network")
    summary = ledger.summary()
    assert summary["requests"] == 3 and summary["settled"] == 2 and summary["failed"] == 1
    assert summary["cost_micro"] == 400 and summary["average_cost_micro"] == 200
    assert summary["by_error"] == {"network": 1} and summary["by_model"] == {"m": 400}


def test_a_database_that_is_not_an_ai_ledger_is_refused_and_left_unchanged(tmp_path):
    path = tmp_path / "other.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE precious (x)")
        conn.execute("PRAGMA user_version = 7")
    with pytest.raises(LedgerSchemaError):
        AiLedger(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 7
        assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master")] == ["precious"]

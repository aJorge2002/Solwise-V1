"""Sol's per-account daily question cap (owner: "a user cap, this is for testing")."""

from __future__ import annotations

import pytest

from gambit.web import sol_limits


def test_the_default_is_30_and_the_env_var_sets_it():
    assert sol_limits.daily_questions_from_env({}) == 30
    assert sol_limits.daily_questions_from_env({"GAMBIT_SOL_USER_DAILY_QUESTIONS": " 5 "}) == 5


@pytest.mark.parametrize("bad", ["0", "-1", "ten", "1.5", "10000", "5 questions"])
def test_a_bad_value_is_refused(bad):
    with pytest.raises(ValueError):
        sol_limits.daily_questions_from_env({"GAMBIT_SOL_USER_DAILY_QUESTIONS": bad})


def test_the_cap_counts_per_owner_and_reports_the_wait():
    now = [1000.0]
    from gambit.web.chat_limits import ChatRateLimit
    limit = ChatRateLimit(clock=lambda: now[0], per_hour=2, per_day=2)
    for _ in range(2):
        limit.record("alice")
    kind, wait = limit.check("alice")
    assert kind == "day" and wait > 0
    assert limit.check("bob") is None
    assert "2 questions" in sol_limits.limit_message(wait, 2) and "Nothing was charged" in sol_limits.limit_message(wait, 2)


def test_make_limit_uses_the_same_number_for_hour_and_day():
    limit = sol_limits.make_limit(7)
    assert limit.per_day == 7 and limit.per_hour == 7

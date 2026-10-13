"""Report chat limits per account (D4, design D5): 20 messages an hour, 60 a day, one at a time. In memory, like the
upload limit. MOCKED: an injected clock; nothing else."""

from __future__ import annotations

from gambit.web.chat_limits import ChatRateLimit, limit_message


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_21st_message_in_an_hour_is_refused_with_the_wait():
    clock = Clock()
    limits = ChatRateLimit(clock)
    for _ in range(20):
        assert limits.check("alice") is None
        limits.record("alice")
    kind, wait = limits.check("alice")
    assert kind == "hour" and 0 < wait <= 3600
    assert "20 questions in the last hour" in limit_message(kind, wait, limits)


def test_the_window_slides():
    clock = Clock()
    limits = ChatRateLimit(clock)
    for _ in range(20):
        limits.record("alice")
    clock.now += 3600
    assert limits.check("alice") is None


def test_the_61st_message_in_a_day_is_refused():
    clock = Clock()
    limits = ChatRateLimit(clock)
    for _ in range(3):
        for _ in range(20):
            limits.record("alice")
        clock.now += 3600
    kind, wait = limits.check("alice")
    assert kind == "day" and wait > 3600
    assert "60 questions today" in limit_message(kind, wait, limits)
    clock.now += 24 * 3600
    assert limits.check("alice") is None


def test_bob_is_not_affected_by_alice():
    limits = ChatRateLimit(Clock())
    for _ in range(20):
        limits.record("alice")
    assert limits.check("bob") is None


def test_one_message_at_a_time_per_account():
    limits = ChatRateLimit(Clock())
    assert limits.try_begin("alice") is True
    assert limits.try_begin("alice") is False
    assert limits.try_begin("bob") is True
    limits.end("alice")
    assert limits.try_begin("alice") is True

"""Who may be contacted, and when (project 2): the owner's consent rule and quiet hours."""

from __future__ import annotations

from datetime import datetime

import pytest

from gambit.messaging.rules import can_send, next_allowed


@pytest.mark.parametrize("channel, consent, reply, undeliverable, ready, expected", [
    ("sms", "opted_in", False, False, True, None),
    ("sms", "unknown", False, False, True, "not opted in for texts"),
    ("sms", "unknown", True, False, True, None),
    ("sms", "opted_out", True, False, True, "opted out"),
    ("sms", "opted_in", False, False, False, "texting not approved yet"),
    ("email", "unknown", False, False, True, None),
    ("email", "opted_in", False, False, True, None),
    ("email", "opted_out", True, False, True, "opted out"),
    ("email", "unknown", False, True, True, "undeliverable"),
    ("email", "unknown", False, False, False, "email domain not verified"),
])
def test_can_send(channel, consent, reply, undeliverable, ready, expected):
    assert can_send(channel=channel, consent_status=consent, is_reply=reply, undeliverable=undeliverable,
                    channel_ready=ready) == expected


def test_quiet_hours_next_allowed():
    la = "America/Los_Angeles"
    # 21:30 in Los Angeles (05:30 UTC next day) -> 08:00 Los Angeles = 16:00 UTC
    assert next_allowed(datetime(2026, 11, 23, 5, 30), la) == datetime(2026, 11, 23, 16, 0)
    # 07:59 in New York (12:59 UTC) -> 08:00 New York = 13:00 UTC
    assert next_allowed(datetime(2026, 11, 23, 12, 59), "America/New_York") == datetime(2026, 11, 23, 13, 0)
    # inside the window: now
    assert next_allowed(datetime(2026, 11, 23, 20, 0), la) == datetime(2026, 11, 23, 20, 0)
    # 20:59 Los Angeles is still allowed, 21:00 is not
    assert next_allowed(datetime(2026, 11, 24, 4, 59), la) == datetime(2026, 11, 24, 4, 59)
    assert next_allowed(datetime(2026, 11, 24, 5, 0), la) == datetime(2026, 11, 24, 16, 0)

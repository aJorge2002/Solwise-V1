"""2026-10-20: ``python -m gambit.waitlist_sync`` sends the local waitlist copy (waitlist.db) to the Supabase table once,
for the addresses collected before the waitlist moved to Supabase and any saved while Supabase was unreachable."""

from __future__ import annotations

import pytest

from gambit import waitlist_sync
from gambit.auth.client import AuthError
from gambit.web.waitlist import Waitlist


class Recorder:
    def __init__(self, fail_on=()):
        self.sent, self.fail_on = [], set(fail_on)

    def join_waitlist(self, email, source, user_id=None):
        if email in self.fail_on:
            raise AuthError("waitlist_unavailable", "down", retryable=True)
        self.sent.append((email, source, user_id))


def test_every_local_address_is_sent_and_failures_are_counted(tmp_path):
    store = Waitlist(tmp_path / "waitlist.db")
    for email in ("a@example.com", "b@example.com", "c@example.com"):
        store.add(email)
    client = Recorder(fail_on={"b@example.com"})
    assert waitlist_sync.sync(tmp_path / "waitlist.db", client) == (2, 1)
    assert sorted(client.sent) == [("a@example.com", "local copy", None), ("c@example.com", "local copy", None)]


def test_no_local_copy_sends_nothing(tmp_path):
    client = Recorder()
    assert waitlist_sync.sync(tmp_path / "waitlist.db", client) == (0, 0)
    assert client.sent == []


def test_the_command_needs_the_supabase_settings(tmp_path, monkeypatch, capsys):
    for name in ("GAMBIT_AUTH_ENABLED", "SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "GAMBIT_FLASK_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert waitlist_sync.main(["--data", str(tmp_path)]) == 2
    assert "SUPABASE_URL" in capsys.readouterr().err

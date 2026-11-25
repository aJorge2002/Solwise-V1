"""A bookable person's own Google Calendar (project 4): busy times read, bookings written and removed. The real adapter
reuses the calendar connection's Google calls (``integrations.providers``, the same allowed hosts and OAuth client) and
refreshes the access token when it is about to expire; the fake records what was asked, for tests and demo mode.

Tokens travel as {"access", "refresh", "expires_at"}; callers store them sealed."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from gambit.integrations import providers

Tokens = dict[str, Any]


class GoogleCalendars:
    fake = False

    def __init__(self, opener: Any, client_id: str, secret: str) -> None:
        self.opener, self.client_id, self.secret = opener, client_id, secret

    def auth_url(self, redirect_uri: str, state: str, challenge: str) -> str:
        return providers.google_auth_url(self.client_id, redirect_uri, state, challenge)

    def exchange(self, code: str, redirect_uri: str, verifier: str) -> tuple[Tokens, str]:
        t = providers.google_exchange(self.opener, self.client_id, self.secret, code, redirect_uri, verifier)
        return {"access": t.access, "refresh": t.refresh, "expires_at": t.expires_at}, t.account

    def _fresh(self, tokens: Tokens) -> Tokens:
        if int(tokens.get("expires_at") or 0) > time.time() + 60 or not tokens.get("refresh"):
            return tokens
        t = providers.google_refresh(self.opener, self.client_id, self.secret, tokens["refresh"])
        return {"access": t.access, "refresh": t.refresh, "expires_at": t.expires_at}

    def busy(self, tokens: Tokens, time_min: str, time_max: str) -> tuple[list[tuple[str, str]], Tokens]:
        tokens = self._fresh(tokens)
        events = providers.google_list(self.opener, tokens["access"], time_min + "Z", time_max + "Z")
        out = []
        for e in events:
            if e.all_day:
                out.append((e.date + "T00:00:00", (e.end_date or e.date) + "T00:00:00"))
            elif e.start_utc and e.end_utc:
                out.append((e.start_utc.rstrip("Z")[:19], e.end_utc.rstrip("Z")[:19]))
        return out, tokens

    def insert(self, tokens: Tokens, event: dict[str, Any]) -> tuple[str, Tokens]:
        tokens = self._fresh(tokens)
        return providers.google_insert(self.opener, tokens["access"], event), tokens

    def delete(self, tokens: Tokens, event_id: str) -> Tokens:
        tokens = self._fresh(tokens)
        providers.google_delete(self.opener, tokens["access"], event_id)
        return tokens


class FakeGoogle:
    """In memory: ``busy`` is a list of (start, end) naive UTC strings; inserts and deletes are recorded."""
    fake = True

    def __init__(self) -> None:
        self.busy: list[tuple[str, str]] = []
        self.inserted: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.reads = 0

    def auth_url(self, redirect_uri: str, state: str, challenge: str) -> str:
        return f"https://accounts.google.com/o/oauth2/v2/auth?fake=1&state={state}&redirect_uri={redirect_uri}"

    def exchange(self, code: str, redirect_uri: str, verifier: str) -> tuple[Tokens, str]:
        return {"access": "fake-access", "refresh": "fake-refresh", "expires_at": 9_999_999_999}, "person@gmail.example"

    def busy_between(self, time_min: str, time_max: str) -> list[tuple[str, str]]:
        return [(s, e) for s, e in self.busy if s < time_max and e > time_min]

    def busy_for(self, tokens: Tokens, time_min: str, time_max: str) -> tuple[list[tuple[str, str]], Tokens]:
        self.reads += 1
        return self.busy_between(time_min, time_max), tokens

    def insert(self, tokens: Tokens, event: dict[str, Any]) -> tuple[str, Tokens]:
        event_id = f"gev{len(self.inserted) + 1}"
        self.inserted.append({**event, "id": event_id})
        return event_id, tokens

    def delete(self, tokens: Tokens, event_id: str) -> Tokens:
        self.deleted.append(event_id)
        return tokens


def busy(google: Any, tokens: Tokens, time_min: str, time_max: str) -> tuple[list[tuple[str, str]], Tokens]:
    """One call shape for both adapters."""
    if getattr(google, "fake", False):
        return google.busy_for(tokens, time_min, time_max)
    return google.busy(tokens, time_min, time_max)


def stamp(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()

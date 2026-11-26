"""Calendar connections, end to end (2026-10-20). Called only from routes the owner triggered: Connect (and the provider's
redirect back), Refresh, Also add to Google, Delete from Google, Disconnect. Nothing here runs on a page view or in the
background. Success is reported only after the provider confirmed it; a refused sign-in marks the connection "reconnect"."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from gambit.integrations import providers as p
from gambit.integrations.config import IntegrationsConfig
from gambit.integrations.http import Opener, ProviderError
from gambit.integrations.store import IntegrationsStore, fingerprint

log = logging.getLogger(__name__)
WINDOW_BACK_DAYS = 7
WINDOW_AHEAD_DAYS = 60


class Calendars:
    def __init__(self, config: IntegrationsConfig, store: Callable[[], IntegrationsStore], opener: Callable[[], Opener],
                 clock: Callable[[], float] = time.time) -> None:
        self.config, self._store, self._opener, self._clock = config, store, opener, clock

    def offered(self, provider: str) -> bool:
        return self.config.offered(provider)

    def store(self) -> IntegrationsStore:
        return self._store()

    # ---------------------------------------------------------------- connect

    def start(self, provider: str, redirect_uri: str, state: str) -> tuple[str, str]:
        """(the provider's sign-in address, the PKCE verifier to keep server-side until the owner comes back)."""
        client = self.config.clients[provider]
        verifier, challenge = p.pkce()
        builder = {"google": p.google_auth_url, "gmail": p.gmail_auth_url}.get(provider, p.calendly_auth_url)
        return builder(client.client_id, redirect_uri, state, challenge), verifier

    def finish(self, owner: str, provider: str, code: str, redirect_uri: str, verifier: str) -> p.Tokens:
        client = self.config.clients[provider]
        exchange = {"google": p.google_exchange, "gmail": p.gmail_exchange}.get(provider, p.calendly_exchange)
        tokens = exchange(self._opener(), client.client_id, client.client_secret, code, redirect_uri, verifier)
        self.store().save_connection(owner, provider, tokens)
        return tokens

    # ---------------------------------------------------------------- tokens

    def _access(self, owner: str, provider: str) -> p.Tokens:
        tokens = self.store().tokens(owner, provider)
        if tokens is None:
            raise ProviderError("auth")
        if tokens.expires_at > self._clock() + 60:
            return tokens
        if not tokens.refresh:
            self.store().mark_reconnect(owner, provider)
            raise ProviderError("auth")
        client = self.config.clients[provider]
        refresher = p.google_refresh if provider in ("google", "gmail") else p.calendly_refresh
        try:
            fresh = refresher(self._opener(), client.client_id, client.client_secret, tokens.refresh)
        except ProviderError as error:
            if error.code in ("auth", "denied"):   # invalid_grant: access was withdrawn on the provider's side
                self.store().mark_reconnect(owner, provider)
                raise ProviderError("auth") from None
            raise
        self.store().update_tokens(owner, provider, fresh)
        return p.Tokens(fresh.access, fresh.refresh, fresh.expires_at, tokens.account, tokens.user_uri)

    def _with_token(self, owner: str, provider: str, action: Callable[[p.Tokens], Any]) -> Any:
        tokens = self._access(owner, provider)
        try:
            return action(tokens)
        except ProviderError as error:
            if error.code == "auth":
                self.store().mark_reconnect(owner, provider)
            raise

    # ---------------------------------------------------------------- read

    def window(self, today: date) -> tuple[str, str]:
        start = datetime.combine(today - timedelta(days=WINDOW_BACK_DAYS), datetime.min.time(), tzinfo=timezone.utc)
        end = datetime.combine(today + timedelta(days=WINDOW_AHEAD_DAYS), datetime.min.time(), tzinfo=timezone.utc)
        return start.strftime("%Y-%m-%dT%H:%M:%SZ"), end.strftime("%Y-%m-%dT%H:%M:%SZ")

    def refresh(self, owner: str, provider: str, today: date) -> int:
        """Re-read the owner's events (and Calendly's booking links) for the window around ``today``."""
        time_min, time_max = self.window(today)
        opener = self._opener()
        if provider == "google":
            items = self._with_token(owner, provider, lambda t: p.google_list(opener, t.access, time_min, time_max))
        else:
            def read(t: p.Tokens) -> list[p.External]:
                self.store().replace_links(owner, p.calendly_links(opener, t.access, t.user_uri))
                return p.calendly_meetings(opener, t.access, t.user_uri, time_min, time_max)
            items = self._with_token(owner, provider, read)
        return self.store().replace_events(owner, provider, items, time_min[:10], time_max[:10])

    # ---------------------------------------------------------------- write (Google only, on request)

    def push(self, owner: str, event: dict[str, Any]) -> str:
        """Add a Solwise event to Google, or update the copy added earlier. "added" | "updated" | "unchanged"."""
        store, opener = self.store(), self._opener()
        done = store.pushed(owner, event["id"])
        print_ = fingerprint(event)
        if done and done["fingerprint"] == print_:
            return "unchanged"
        if done:
            try:
                self._with_token(owner, "google", lambda t: p.google_update(opener, t.access, done["external_id"], event))
            except ProviderError as error:
                if error.code != "not_found":
                    raise
                done = None   # deleted on Google since: add it again
        if not done:
            external_id = self._with_token(owner, "google", lambda t: p.google_insert(opener, t.access, event))
            store.record_push(owner, event["id"], external_id, print_)
            return "added"
        store.record_push(owner, event["id"], done["external_id"], print_)
        return "updated"

    def remove_from_google(self, owner: str, event_id: str) -> bool:
        done = self.store().pushed(owner, event_id)
        if not done:
            return False
        opener = self._opener()
        self._with_token(owner, "google", lambda t: p.google_delete(opener, t.access, done["external_id"]))
        self.store().forget_push(owner, event_id)
        return True

    # ---------------------------------------------------------------- disconnect and privacy

    def disconnect(self, owner: str, provider: str) -> None:
        """Delete the tokens and everything cached; tell the provider to revoke them (best effort: the local copy goes anyway)."""
        try:
            tokens = self.store().tokens(owner, provider)
        except Exception:
            tokens = None
        if tokens is not None:
            client = self.config.clients.get(provider)
            try:
                if provider in ("google", "gmail"):
                    p.google_revoke(self._opener(), tokens.refresh or tokens.access)
                elif client is not None:
                    p.calendly_revoke(self._opener(), client.client_id, client.client_secret, tokens.access)
            except ProviderError as error:
                log.warning("Revoking a %s connection failed (code=%s); the local tokens are deleted anyway", provider, error.code)
        self.store().disconnect(owner, provider)

    def delete_owner(self, owner: str) -> None:
        for provider in ("google", "calendly", "gmail"):
            if self.store().connection(owner, provider):
                self.disconnect(owner, provider)
        self.store().delete_owner(owner)

    # ---------------------------------------------------------------- Gmail (outreach tab, 2026-11-21)

    def send_gmail_thread(self, owner: str, raw_b64url: str, thread_id: str = "") -> tuple[str, str]:
        """As send_gmail, returning (message id, thread id); a follow up passes the first email's thread (2026-11-26)."""
        return self._with_token(owner, "gmail", lambda tokens: p.gmail_send_thread(self._opener(), tokens.access, raw_b64url,
                                                                                   thread_id))

    def send_gmail(self, owner: str, raw_b64url: str) -> str:
        """Send one RFC 822 message from the owner's own Gmail. Only called from the outreach tab's Send press."""
        return self._with_token(owner, "gmail", lambda tokens: p.gmail_send(self._opener(), tokens.access, raw_b64url))

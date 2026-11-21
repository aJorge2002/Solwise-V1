"""Which calendar connections this server offers, from its environment (2026-10-20).

A provider is offered only when its OAuth client id and secret AND the token key are all set. ``GAMBIT_INTEGRATIONS_KEY`` is
a Fernet key (``python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"``); a key that is set
but not valid stops startup (fail closed), like a bad sign-in setting. Secrets come from the environment only and are never
printed or logged."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

KEY_VAR = "GAMBIT_INTEGRATIONS_KEY"
PROVIDERS = {
    "google": ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"),
    "calendly": ("CALENDLY_OAUTH_CLIENT_ID", "CALENDLY_OAUTH_CLIENT_SECRET"),
}
NAMES = {"google": "Google Calendar", "calendly": "Calendly"}


class IntegrationsConfigError(ValueError):
    """A calendar-connection setting is present but unusable. Startup stops; nothing is offered half set up."""


@dataclass(frozen=True, slots=True)
class Client:
    client_id: str
    client_secret: str


@dataclass(frozen=True, slots=True)
class IntegrationsConfig:
    key: str | None
    clients: dict[str, Client]

    def offered(self, provider: str) -> bool:
        return self.key is not None and provider in self.clients


def load(environ: Mapping[str, str] | None = None) -> IntegrationsConfig:
    source = environ if environ is not None else os.environ
    key = str(source.get(KEY_VAR, "") or "").strip() or None
    if key is not None:
        from cryptography.fernet import Fernet
        try:
            Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError):
            raise IntegrationsConfigError(f"{KEY_VAR} is not a valid key. Make one with Fernet.generate_key().") from None
    clients: dict[str, Client] = {}
    for provider, (id_var, secret_var) in PROVIDERS.items():
        client_id, secret = str(source.get(id_var, "") or "").strip(), str(source.get(secret_var, "") or "").strip()
        if bool(client_id) != bool(secret):
            raise IntegrationsConfigError(f"Set both {id_var} and {secret_var}, or neither.")
        if client_id:
            clients[provider] = Client(client_id, secret)
    if "google" in clients:   # 2026-11-21: Gmail sending for the outreach tab uses the same Google OAuth client, separate consent
        clients["gmail"] = clients["google"]
    return IntegrationsConfig(key, clients)

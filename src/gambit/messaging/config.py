"""Messaging settings from the environment. Per-agency credentials live sealed in crm.db (``agency_messaging``).

``GAMBIT_MESSAGING_MODE``: ``off`` (the default, also in production: messaging is not offered and the app starts as
before), ``demo`` (fake Twilio and SES, no network) or ``live``. Live needs ``GAMBIT_INTEGRATIONS_KEY`` (sealing), ``GAMBIT_SES_REPLY_DOMAIN`` (where
customer email replies arrive) and ``GAMBIT_PUBLIC_URL`` (webhook addresses); a missing one stops startup."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

MODE_VAR = "GAMBIT_MESSAGING_MODE"
REPLY_DOMAIN_VAR = "GAMBIT_SES_REPLY_DOMAIN"
OUTBOX_VAR = "GAMBIT_MESSAGING_OUTBOX_DIR"


class MessagingConfigError(RuntimeError):
    """Live messaging was asked for but a setting is missing or invalid."""


@dataclass(frozen=True)
class MessagingConfig:
    mode: Literal["off", "demo", "live"]
    reply_domain: str
    public_url: str | None
    key: str | None
    outbox_dir: Path | None

    @property
    def live(self) -> bool:
        return self.mode == "live"

    @property
    def on(self) -> bool:
        return self.mode != "off"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> MessagingConfig:
        mode = str(env.get(MODE_VAR, "") or "off").strip().lower()
        if mode not in ("off", "demo", "live"):
            raise MessagingConfigError(f"{MODE_VAR} must be off, demo or live.")
        reply = str(env.get(REPLY_DOMAIN_VAR, "") or "").strip().lower()
        public = str(env.get("GAMBIT_PUBLIC_URL", "") or "").strip().rstrip("/") or None
        key = str(env.get("GAMBIT_INTEGRATIONS_KEY", "") or "").strip() or None
        outbox = env.get(OUTBOX_VAR)
        if mode == "live":
            missing = [name for name, value in (("GAMBIT_INTEGRATIONS_KEY", key), (REPLY_DOMAIN_VAR, reply),
                                                ("GAMBIT_PUBLIC_URL", public)) if not value]
            if missing:
                raise MessagingConfigError("Live messaging needs: " + ", ".join(missing) + ".")
            if not public.startswith("https://"):
                raise MessagingConfigError("GAMBIT_PUBLIC_URL must be https for live messaging.")
        return cls(mode, reply or "reply.demo.invalid", public, key, Path(outbox) if outbox else None)

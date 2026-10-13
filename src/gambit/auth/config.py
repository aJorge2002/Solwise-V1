"""Validated, environment-based configuration for authentication.

Auth is OFF unless ``GAMBIT_AUTH_ENABLED`` is truthy AND the required values are present and valid.
``load_auth_config`` returns ``None`` for missing or invalid configuration; when auth was asked for,
the web app then refuses to start (``create_app`` raises) rather than running with every private
page open. The Supabase URL must be
HTTPS. Only the *publishable* (anon) key is used here — never a service-role key or DB password;
those must never reach this module or the browser.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

ENABLED_ENV_VAR = "GAMBIT_AUTH_ENABLED"
URL_ENV_VAR = "SUPABASE_URL"
KEY_ENV_VAR = "SUPABASE_PUBLISHABLE_KEY"
SECRET_ENV_VAR = "GAMBIT_FLASK_SECRET_KEY"

_TRUTHY = ("1", "true", "True", "yes", "on")
MIN_SECRET_LEN = 32  # the session-signing secret must be long enough not to be guessed


@dataclass(frozen=True)
class AuthConfig:
    """Everything the auth layer needs, all validated. ``publishable_key`` is the anon key."""

    supabase_url: str          # e.g. https://<ref>.supabase.co  (no trailing slash)
    publishable_key: str       # the public anon/publishable key (safe to send from the server)
    flask_secret_key: str      # signs the session cookie that carries only an opaque id

    @property
    def auth_base(self) -> str:
        """The GoTrue REST base, e.g. https://<ref>.supabase.co/auth/v1."""
        return f"{self.supabase_url}/auth/v1"


def _get(environ: Any, name: str) -> str:
    source = environ if environ is not None else os.environ  # the started app reads the real environment
    try:
        value = source.get(name)
    except AttributeError:
        return ""
    return (value or "").strip() if isinstance(value, str) else ""


def auth_enabled(environ: Any) -> bool:
    return _get(environ, ENABLED_ENV_VAR) in _TRUTHY


def _valid_supabase_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    # Must be HTTPS and have a host; refuse anything that is not a real https endpoint.
    return parsed.scheme == "https" and bool(parsed.netloc)


def load_auth_config(environ: Any) -> AuthConfig | None:
    """Return a validated AuthConfig, or None when auth is disabled or misconfigured.

    ``environ`` defaults to the process environment. Callers tell "disabled" from "misconfigured"
    with ``auth_enabled``; the web app refuses to start in the second case.
    """
    if not auth_enabled(environ):
        return None
    url = _get(environ, URL_ENV_VAR).rstrip("/")
    key = _get(environ, KEY_ENV_VAR)
    secret = _get(environ, SECRET_ENV_VAR)
    if not url or not key or len(secret) < MIN_SECRET_LEN:
        return None  # fail closed: incomplete configuration or a guessable secret
    if not _valid_supabase_url(url):
        return None  # fail closed: must be an https Supabase endpoint
    return AuthConfig(supabase_url=url, publishable_key=key, flask_secret_key=secret)

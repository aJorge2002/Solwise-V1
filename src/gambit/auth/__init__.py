"""Milestone 7, Phase 2: secure email/password authentication via Supabase Auth (GoTrue).

Gambit remains a local, single-process app. This package adds optional user accounts backed by
Supabase Auth: Supabase stores and verifies passwords (Gambit never does), while Flask keeps only
an opaque, server-side session. Since the launch gate (D1, D2) Supabase checks the password once at
sign-in and its tokens are dropped; the session (account id and email) lives in ``sessions.db``,
keyed by sha256 of a random id. The browser only ever sees an HttpOnly cookie holding that opaque
id, never a Supabase token.

Everything is disabled by default: with ``GAMBIT_AUTH_ENABLED`` unset the auth routes return a
"not configured" page and no existing public page changes. The GoTrue client talks to the REST API
with stdlib ``urllib`` (no new dependency) and takes an injected ``opener`` so tests never hit the
network. There is no shared mutable auth client holding a user session — each call passes its own
tokens explicitly, so one user's session can never leak into another's request.
"""

from gambit.auth.client import (
    AuthClient,
    AuthError,
    AuthUser,
    AuthTokens,
    SignupResult,
)
from gambit.auth.config import AuthConfig, load_auth_config
from gambit.auth.sessions import SessionStore, Session
from gambit.auth.security import (
    new_csrf_token,
    csrf_ok,
    safe_redirect,
    looks_like_email,
)

__all__ = [
    "AuthClient",
    "AuthError",
    "AuthUser",
    "AuthTokens",
    "SignupResult",
    "AuthConfig",
    "load_auth_config",
    "SessionStore",
    "Session",
    "new_csrf_token",
    "csrf_ok",
    "safe_redirect",
    "looks_like_email",
]

"""A thin, stateless client for the Supabase Auth (GoTrue) REST API.

Mirrors the cautious external-client style used elsewhere in gambit (``discovery.overpass``,
``discovery.geocoding``): a fixed base URL from config, an injected ``opener`` for tests, bounded
timeout and response size, no automatic retries, and user-safe ``AuthError(code, message)``.

It is deliberately STATELESS: no instance holds a user's session. Each operation takes the tokens
it needs as arguments and returns new tokens, so there is no shared mutable client that could leak
one user's session into another request. Supabase performs all password hashing/verification;
this module never stores or hashes a password.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from gambit.auth.config import AuthConfig

REQUEST_TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 1_000_000


class AuthError(Exception):
    """An auth operation failed. ``message`` is safe (and generic) to show a person.

    ``code`` is for the app's own branching, never shown raw. ``retryable`` marks a temporary
    service problem (so routes can distinguish "wrong password" from "auth is down" and fail
    closed without implying the credentials were valid).
    """

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass(frozen=True)
class AuthUser:
    """The verified identity of a signed-in user."""

    id: str
    email: str
    email_confirmed: bool
    created_at: float | None = None  # unix seconds when the account was made, when Supabase says (2026-10-20: access code)


@dataclass(frozen=True)
class AuthTokens:
    """Supabase access + refresh tokens. These live only in the server-side session store."""

    access_token: str
    refresh_token: str
    expires_at: int | None  # unix seconds, when known


@dataclass(frozen=True)
class SignupResult:
    """Outcome of a registration attempt.

    ``needs_confirmation`` is True when Supabase created the user but returned no session because
    email confirmation is required — the user must confirm by email, then log in.
    """

    user: AuthUser | None
    tokens: AuthTokens | None
    needs_confirmation: bool


def _timestamp(value: object) -> float | None:
    """Supabase's ISO time (e.g. 2026-10-01T12:00:00.123456Z) as unix seconds, or None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


class AuthClient:
    def __init__(
        self,
        config: AuthConfig,
        *,
        opener: Callable[..., Any] = urllib.request.urlopen,
    ) -> None:
        self._config = config
        self._opener = opener

    # -- low-level request -----------------------------------------------------------------

    def _post(self, path: str, body: dict[str, Any], *, access_token: str | None = None) -> dict[str, Any]:
        return self._request("POST", path, body=body, access_token=access_token)

    def _get(self, path: str, *, access_token: str | None = None) -> dict[str, Any]:
        return self._request("GET", path, body=None, access_token=access_token)

    def _request(self, method: str, path: str, *, body: dict[str, Any] | None, access_token: str | None) -> dict[str, Any]:
        url = f"{self._config.auth_base}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {
            "apikey": self._config.publishable_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with self._opener(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            status = 200
        except urllib.error.HTTPError as error:
            # GoTrue returns 4xx with a JSON body for auth failures; read it to classify, but
            # never surface the raw text to the user.
            raw = error.read(MAX_RESPONSE_BYTES + 1) if hasattr(error, "read") else b""
            status = error.code
        except TimeoutError:
            raise AuthError("auth_unavailable", "The sign-in service is not responding. Try again shortly.", retryable=True) from None
        except (urllib.error.URLError, OSError):
            raise AuthError("auth_unavailable", "Solwise could not reach the sign-in service. Try again shortly.", retryable=True) from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise AuthError("auth_unavailable", "The sign-in service sent an unexpectedly large reply.", retryable=True)
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, ValueError):
            payload = {}
        if status >= 500:
            raise AuthError("auth_unavailable", "The sign-in service had a problem. Try again shortly.", retryable=True)
        if status >= 400:
            raise self._classify(status, payload)
        if not isinstance(payload, dict):
            raise AuthError("auth_unavailable", "The sign-in service sent an unexpected reply.", retryable=True)
        return payload

    @staticmethod
    def _classify(status: int, payload: dict[str, Any]) -> AuthError:
        code = str(payload.get("error_code") or payload.get("error") or "").lower()
        msg = str(payload.get("msg") or payload.get("error_description") or "").lower()
        if "not confirmed" in msg or code in ("email_not_confirmed",):
            return AuthError("email_not_confirmed", "Please confirm your email address, then sign in.")
        if status in (400, 401) or "invalid" in msg or "credential" in msg:
            # Generic on purpose: do not reveal whether the email exists or the password was wrong.
            return AuthError("invalid_credentials", "That email or password is not correct.")
        if status == 422:
            return AuthError("invalid_input", "Please check the details you entered.")
        if status == 429:
            return AuthError("rate_limited", "Too many attempts. Please wait a moment and try again.", retryable=True)
        return AuthError("auth_error", "Sign-in could not be completed. Try again.")

    # -- parsing helpers -------------------------------------------------------------------

    @staticmethod
    def _user_from(obj: dict[str, Any]) -> AuthUser | None:
        if not isinstance(obj, dict) or not obj.get("id") or not obj.get("email"):
            return None
        return AuthUser(
            id=str(obj["id"]),
            email=str(obj["email"]),
            email_confirmed=bool(obj.get("email_confirmed_at") or obj.get("confirmed_at")),
            created_at=_timestamp(obj.get("created_at")),
        )

    @staticmethod
    def _tokens_from(obj: dict[str, Any]) -> AuthTokens | None:
        access = obj.get("access_token")
        refresh = obj.get("refresh_token")
        if not access or not refresh:
            return None
        expires_at = obj.get("expires_at")
        return AuthTokens(
            access_token=str(access),
            refresh_token=str(refresh),
            expires_at=int(expires_at) if isinstance(expires_at, (int, float)) else None,
        )

    # -- public operations -----------------------------------------------------------------

    @staticmethod
    def _back_to(path: str, redirect_to: str | None) -> str:
        """``path`` with Supabase's ``redirect_to``: where its email link sends the owner afterwards. Supabase uses it only
        when it is on the project's allow list (Authentication > URL Configuration > Redirect URLs), else its Site URL."""
        return f"{path}?redirect_to={urllib.parse.quote(redirect_to, safe='')}" if redirect_to else path

    def sign_up(self, email: str, password: str, redirect_to: str | None = None) -> SignupResult:
        """Register a new account. With email confirmation enabled, Supabase returns a user but
        no session, so ``needs_confirmation`` is True and no tokens are issued."""
        payload = self._post(self._back_to("/signup", redirect_to), {"email": email, "password": password})
        # A signup response may be the user object directly, or {user, access_token, ...}.
        user = self._user_from(payload.get("user", payload) if isinstance(payload, dict) else {})
        tokens = self._tokens_from(payload) if isinstance(payload, dict) else None
        needs_confirmation = tokens is None or (user is not None and not user.email_confirmed)
        return SignupResult(user=user, tokens=tokens, needs_confirmation=needs_confirmation)

    def resend_confirmation(self, email: str, redirect_to: str | None = None) -> None:
        """Ask Supabase to send the sign-up confirmation email again (a fresh, one-time link)."""
        self._post(self._back_to("/resend", redirect_to), {"type": "signup", "email": email})

    def recover(self, email: str, redirect_to: str | None = None) -> None:
        """Ask Supabase to email a password-reset link."""
        self._post(self._back_to("/recover", redirect_to), {"email": email})

    def update_password(self, access_token: str, password: str) -> None:
        """Set a new password with the one-time token from a reset link."""
        self._request("PUT", "/user", body={"password": password}, access_token=access_token)

    def sign_in(self, email: str, password: str) -> tuple[AuthUser, AuthTokens]:
        """Authenticate with email + password, returning the verified user and fresh tokens."""
        payload = self._post("/token?grant_type=password", {"email": email, "password": password})
        user = self._user_from(payload.get("user", {}))
        tokens = self._tokens_from(payload)
        if user is None or tokens is None:
            raise AuthError("invalid_credentials", "That email or password is not correct.")
        if not user.email_confirmed:
            raise AuthError("email_not_confirmed", "Please confirm your email address, then sign in.")
        return user, tokens

    def get_user(self, access_token: str) -> AuthUser:
        """Verify an access token with Supabase and return the identity it represents.

        This is the trusted identity check used by the route guard — it validates the token with
        Supabase rather than trusting unverified session metadata.
        """
        payload = self._get("/user", access_token=access_token)
        user = self._user_from(payload)
        if user is None:
            raise AuthError("invalid_session", "Your session is no longer valid. Please sign in again.")
        return user

    def refresh(self, refresh_token: str) -> AuthTokens:
        """Exchange a refresh token for a new access+refresh pair (refresh-token rotation)."""
        payload = self._post("/token?grant_type=refresh_token", {"refresh_token": refresh_token})
        tokens = self._tokens_from(payload)
        if tokens is None:
            raise AuthError("invalid_session", "Your session has expired. Please sign in again.")
        return tokens

    def join_waitlist(self, email: str, source: str, user_id: str | None = None) -> None:
        """Add one address to the ``waitlist`` table in Supabase (2026-10-20; made by ``deploy/supabase_waitlist.sql``).
        Sent with the public key only: the table lets anyone add a row and nobody read one. An address already there is
        fine. Any other failure raises AuthError; the caller keeps its own copy."""
        url = f"{self._config.supabase_url}/rest/v1/waitlist"
        body = json.dumps({"email": email, "source": source, "user_id": user_id}).encode("utf-8")
        headers = {"apikey": self._config.publishable_key, "Content-Type": "application/json", "Prefer": "return=minimal"}
        request = urllib.request.Request(url, data=body, method="POST", headers=headers)
        try:
            with self._opener(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                response.read(MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as error:
            if error.code == 409:  # already on the list
                return
            raise AuthError("waitlist_unavailable", "The waitlist could not be saved.", retryable=True) from None
        except (urllib.error.URLError, OSError):
            raise AuthError("waitlist_unavailable", "The waitlist could not be reached.", retryable=True) from None

    def sign_out(self, access_token: str) -> None:
        """Revoke the session for an access token at Supabase. Best-effort: a failure here still
        lets the caller clear the local session."""
        try:
            self._post("/logout", {}, access_token=access_token)
        except AuthError:
            pass  # local session is cleared regardless; never block logout on the remote call

"""Small security helpers for the auth layer: CSRF tokens, safe redirects, input checks, and a
bounded in-process login throttle.

LIMITATION: the throttle lives in process memory and only slows brute force on a single local
process. It is NOT a distributed rate limiter and must not be relied on in a multi-worker or
production deployment.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from collections import deque
from typing import Callable

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EMAIL_LEN = 254
MAX_PASSWORD_LEN = 200   # a sane upper bound; Supabase enforces the real policy
MIN_PASSWORD_LEN = 8


def new_csrf_token() -> str:
    """A fresh, random CSRF token to embed in a form and store in the session cookie."""
    return secrets.token_urlsafe(32)


def csrf_ok(session_token: str | None, form_token: str | None) -> bool:
    """Constant-time comparison of the session's CSRF token with the one the form submitted."""
    if not session_token or not form_token:
        return False
    return secrets.compare_digest(str(session_token), str(form_token))


def looks_like_email(value: str | None) -> bool:
    return bool(value) and len(value) <= MAX_EMAIL_LEN and bool(_EMAIL.fullmatch(value.strip()))


def password_acceptable(value: str | None) -> bool:
    """A minimal client-side length gate; Supabase enforces the authoritative password policy."""
    return bool(value) and MIN_PASSWORD_LEN <= len(value) <= MAX_PASSWORD_LEN


def safe_redirect(target: str | None, *, default: str = "/account") -> str:
    """Return a safe, same-site relative path to redirect to, or the default.

    Only local, single-segment-leading paths are allowed. Anything with a scheme, a host, a
    protocol-relative "//" prefix, or a backslash is rejected to prevent open-redirects to an
    untrusted site.
    """
    if not target or not isinstance(target, str):
        return default
    t = target.strip()
    if not t.startswith("/") or t.startswith("//") or "\\" in t or "://" in t:
        return default
    # 2026-12-07 audit: browsers strip tab/CR/LF from URLs, so "/\t/evil.test" would leave the site as "//evil.test".
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in t):
        return default
    return t


class LoginThrottle:
    """A tiny fixed-window throttle keyed by an identifier (e.g. email). In-process only."""

    def __init__(self, *, max_attempts: int = 5, window_seconds: float = 60.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._max = max_attempts
        self._window = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def blocked(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                return False
            while hits and (now - hits[0]) > self._window:
                hits.popleft()
            return len(hits) >= self._max

    def record(self, key: str) -> None:
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and (now - hits[0]) > self._window:
                hits.popleft()
            hits.append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

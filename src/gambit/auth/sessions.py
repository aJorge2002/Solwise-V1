"""Server-side sign-in sessions: the shared contract, the lifetime and the in-memory store.

The browser cookie holds ONLY an opaque, cryptographically-random session id (via Flask's signed cookie). The
account's id and email live on the server, keyed by that id. Since the launch gate (owner, 2026-10-12, D2) a session
is Solwise's own record of a sign-in that Supabase checked once: Supabase's access and refresh tokens are dropped at
sign-in and never kept, and no page asks Supabase again.

Lifetime (owner, 2026-10-12): a session ends after 12 hours without a request, and 7 days after sign-in at most. The
constants below are the one place this is set; the SQLite store (``gambit.auth.session_db``) uses them too.

``SessionStore`` keeps sessions in process memory: they do not survive a restart and it is single-process only. The
web app uses it when accounts are off and tests inject it; with accounts on the app uses ``SQLiteSessionStore``.
The store is thread-safe (a lock guards all mutations), capacity-bounded (oldest sessions evicted when full, at most
five per account), and time-bounded (idle and absolute expiry). ``create`` returns a fresh id; ``rotate`` issues a
new id for the same session (used right after login to prevent fixation).
"""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable

from gambit.auth.client import AuthTokens, AuthUser

SESSION_ID_BYTES = 32          # 256 bits of entropy in the opaque id
DEFAULT_IDLE_TTL_SECONDS = 12 * 60 * 60          # 12 hours without a request (owner, 2026-10-12)
DEFAULT_ABSOLUTE_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days after sign-in, however active (owner, 2026-10-12)
DEFAULT_MAX_SESSIONS = 1000     # capacity bound for the whole store
DEFAULT_MAX_PER_USER = 5        # sessions one account may hold; the oldest goes first


@dataclass
class Session:
    user_id: str
    email: str
    email_confirmed: bool
    created_at: float
    last_seen: float
    extra: dict[str, Any] = field(default_factory=dict)


def new_session_id() -> str:
    return secrets.token_urlsafe(SESSION_ID_BYTES)


def is_expired(created_at: float, last_seen: float, now: float, *, idle_ttl: float, absolute_ttl: float) -> bool:
    """Idle for ``idle_ttl`` seconds or older than ``absolute_ttl``: the session is over. A clock moved back makes
    ``last_seen`` newer than now, which counts as fresh (the absolute limit still holds)."""
    return (now - last_seen) >= idle_ttl or (now - created_at) >= absolute_ttl


class SessionStore:
    def __init__(
        self,
        *,
        idle_ttl: float = DEFAULT_IDLE_TTL_SECONDS,
        absolute_ttl: float = DEFAULT_ABSOLUTE_TTL_SECONDS,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
        max_per_user: int = DEFAULT_MAX_PER_USER,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._idle_ttl = idle_ttl
        self._absolute_ttl = absolute_ttl
        self._max = max_sessions
        self._max_per_user = max_per_user
        self._clock = clock
        self._lock = threading.Lock()
        self._store: "OrderedDict[str, Session]" = OrderedDict()

    def _expired(self, session: Session, now: float) -> bool:
        return is_expired(session.created_at, session.last_seen, now,
                          idle_ttl=self._idle_ttl, absolute_ttl=self._absolute_ttl)

    def _evict_if_full(self, user_id: str) -> None:
        mine = [sid for sid, s in self._store.items() if s.user_id == user_id]
        while len(mine) >= self._max_per_user:
            del self._store[mine.pop(0)]  # this account's oldest
        while len(self._store) >= self._max:
            self._store.popitem(last=False)  # drop the oldest

    def create(self, user: AuthUser, tokens: AuthTokens | None = None) -> str:
        """Store a new session for a freshly authenticated user; return its opaque id. ``tokens`` is ignored: Supabase
        tokens are never kept (D2)."""
        now = self._clock()
        with self._lock:
            self._evict_if_full(user.id)
            sid = new_session_id()
            self._store[sid] = Session(
                user_id=user.id, email=user.email, email_confirmed=user.email_confirmed,
                created_at=now, last_seen=now,
            )
            self._store.move_to_end(sid)
            return sid

    def get(self, sid: str | None) -> Session | None:
        """Return a live session for an id, or None if missing/expired. Touches ``last_seen``."""
        if not sid:
            return None
        now = self._clock()
        with self._lock:
            session = self._store.get(sid)
            if session is None:
                return None
            if self._expired(session, now):
                del self._store[sid]
                return None
            session.last_seen = now
            self._store.move_to_end(sid)
            return session

    def rotate(self, sid: str) -> str | None:
        """Move a session to a brand-new id (session-fixation defense after login). Returns the
        new id, or None if the old id was unknown."""
        with self._lock:
            session = self._store.pop(sid, None)
            if session is None:
                return None
            new_sid = new_session_id()
            self._store[new_sid] = session
            self._store.move_to_end(new_sid)
            return new_sid

    def destroy(self, sid: str | None) -> Session | None:
        """Invalidate a session (logout). Returns the removed session, if any."""
        if not sid:
            return None
        with self._lock:
            return self._store.pop(sid, None)

    def destroy_user(self, user_id: str) -> int:
        """End every session of one account (password reset, data deletion). Returns how many ended."""
        with self._lock:
            mine = [sid for sid, s in self._store.items() if s.user_id == user_id]
            for sid in mine:
                del self._store[sid]
            return len(mine)

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)

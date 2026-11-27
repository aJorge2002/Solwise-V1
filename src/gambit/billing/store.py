"""billing.db: who has paid or test access, what they have used this period, and the Stripe events already handled.

One SQLite file beside the other databases (``GAMBIT_BILLING_DB_PATH`` overrides it). It holds account ids, Stripe ids,
plan ids, dates and counts; never card details, file contents, prompts or financial figures. Access codes are kept only
as SHA-256 hashes. Every write that checks a limit runs in one ``BEGIN IMMEDIATE`` transaction, so parallel requests
(even from several processes) cannot all slip in under it.

Times are unix seconds (floats) throughout."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from gambit.db.connection import resolve_db_path

DB_FILENAME = "billing.db"
DB_PATH_ENV_VAR = "GAMBIT_BILLING_DB_PATH"
SCHEMA_VERSION = 1
RESERVATION_SECONDS = 15 * 60   # a reservation nobody completed or released stops counting after this
CHECKOUT_CREATING_SECONDS = 30  # a checkout another request is still creating
DAY = 24 * 60 * 60

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE customers (
    user_id TEXT PRIMARY KEY,
    stripe_customer_id TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
);
CREATE TABLE subscriptions (
    user_id TEXT PRIMARY KEY,
    stripe_subscription_id TEXT NOT NULL UNIQUE,
    stripe_customer_id TEXT NOT NULL,
    plan_id TEXT,
    status TEXT NOT NULL,
    period_start REAL NOT NULL,
    period_end REAL NOT NULL,
    paid_through REAL NOT NULL,
    cancel_at_period_end INTEGER NOT NULL DEFAULT 0 CHECK (cancel_at_period_end IN (0, 1)),
    updated_at REAL NOT NULL
);
CREATE TABLE grants (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    plan_id TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('code', 'beta', 'admin')),
    code_id INTEGER,
    starts_at REAL NOT NULL,
    ends_at REAL NOT NULL,
    revoked_at REAL,
    created_at REAL NOT NULL
);
CREATE INDEX grants_by_user ON grants (user_id, ends_at);
CREATE TABLE codes (
    id INTEGER PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    plan_id TEXT NOT NULL,
    grant_days INTEGER NOT NULL CHECK (grant_days BETWEEN 1 AND 90),
    max_redemptions INTEGER NOT NULL CHECK (max_redemptions BETWEEN 1 AND 100),
    redemptions INTEGER NOT NULL DEFAULT 0,
    emails TEXT NOT NULL,
    expires_at REAL NOT NULL,
    revoked_at REAL,
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE redemptions (
    code_id INTEGER NOT NULL,
    user_id TEXT NOT NULL,
    grant_id INTEGER NOT NULL,
    at REAL NOT NULL,
    PRIMARY KEY (code_id, user_id)
);
CREATE TABLE events (
    event_id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    received_at REAL NOT NULL,
    processed_at REAL
);
CREATE TABLE usage (
    user_id TEXT NOT NULL,
    period TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('analysis', 'reply')),
    op_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('reserved', 'done')),
    at REAL NOT NULL,
    PRIMARY KEY (user_id, kind, op_id)
);
CREATE INDEX usage_by_period ON usage (user_id, period, kind);
CREATE TABLE checkouts (
    user_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    nonce TEXT NOT NULL,
    session_id TEXT,
    url TEXT,
    expires_at REAL,
    created_at REAL NOT NULL
);
CREATE TABLE setups (
    user_id TEXT PRIMARY KEY,
    answers TEXT NOT NULL,
    plan_id TEXT,
    updated_at REAL NOT NULL
);
CREATE TABLE funnel (
    name TEXT NOT NULL,
    subject TEXT NOT NULL,
    plan_id TEXT NOT NULL DEFAULT '',
    tester INTEGER NOT NULL DEFAULT 0,
    at REAL NOT NULL,
    PRIMARY KEY (name, subject)
);
"""


class BillingStoreError(Exception):
    """The file is not a billing database this code understands. It is left untouched."""


@dataclass(frozen=True, slots=True)
class Subscription:
    user_id: str
    stripe_subscription_id: str
    stripe_customer_id: str
    plan_id: str | None
    status: str
    period_start: float
    period_end: float
    paid_through: float
    cancel_at_period_end: bool
    updated_at: float


@dataclass(frozen=True, slots=True)
class Grant:
    id: int
    user_id: str
    email: str
    plan_id: str
    source: str
    code_id: int | None
    starts_at: float
    ends_at: float
    revoked_at: float | None
    created_at: float


@dataclass(frozen=True, slots=True)
class Code:
    id: int
    plan_id: str
    grant_days: int
    max_redemptions: int
    redemptions: int
    emails: tuple[str, ...]
    expires_at: float
    revoked_at: float | None
    note: str
    created_at: float


@dataclass(frozen=True, slots=True)
class Checkout:
    user_id: str
    plan_id: str
    nonce: str
    session_id: str | None
    url: str | None
    expires_at: float | None
    created_at: float


class RedeemError(Exception):
    """Why a code was not redeemed. ``code`` is stable for the page; nothing about the code itself is in it."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def code_hash(code: str) -> str:
    """Codes are compared by hash only. Spaces and dashes are ignored and letters are case-blind, so a code read aloud or
    retyped still matches."""
    cleaned = "".join(ch for ch in (code or "").upper() if ch.isalnum())[:64]
    return hashlib.sha256(cleaned.encode("ascii", "ignore")).hexdigest()


def new_code() -> str:
    """A new access code: 100 random bits as 20 letters/digits (no 0/O/1/I), shown in groups of four."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(20))
    return "-".join(raw[i:i + 4] for i in range(0, 20, 4))


def _subscription(row: sqlite3.Row | None) -> Subscription | None:
    if row is None:
        return None
    return Subscription(row["user_id"], row["stripe_subscription_id"], row["stripe_customer_id"], row["plan_id"],
                        row["status"], row["period_start"], row["period_end"], row["paid_through"],
                        bool(row["cancel_at_period_end"]), row["updated_at"])


def _grant(row: sqlite3.Row | None) -> Grant | None:
    if row is None:
        return None
    return Grant(row["id"], row["user_id"], row["email"], row["plan_id"], row["source"], row["code_id"], row["starts_at"],
                 row["ends_at"], row["revoked_at"], row["created_at"])


def _code(row: sqlite3.Row) -> Code:
    return Code(row["id"], row["plan_id"], row["grant_days"], row["max_redemptions"], row["redemptions"],
                tuple(json.loads(row["emails"])), row["expires_at"], row["revoked_at"], row["note"], row["created_at"])


def default_path() -> Path:
    chosen = os.environ.get(DB_PATH_ENV_VAR)
    return resolve_db_path(chosen) if chosen else resolve_db_path(resolve_db_path(None).with_name(DB_FILENAME))  # beside gambit.db, as the app


class BillingStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], float] = time.time) -> None:
        self.path = resolve_db_path(path) if path else default_path()
        self.clock = clock
        with closing(self._connect()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if version == 0 and not tables:
                conn.executescript(f"BEGIN;\n{_SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            elif version != SCHEMA_VERSION:
                raise BillingStoreError(f"{self.path.name} has schema version {version}; expected {SCHEMA_VERSION}.")

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """One serialised write transaction: nothing else writes until it commits."""
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    def _read(self) -> sqlite3.Connection:
        return self._connect()

    # ------------------------------------------------------------------ meta

    def fixed_time(self, key: str) -> float:
        """A moment fixed the first time it is asked for (e.g. when the paywall first ran on this server)."""
        with self._write() as conn:
            conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)", (key, repr(self.clock())))
            return float(conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()[0])

    # ------------------------------------------------------------- customers

    def customer_id(self, user_id: str) -> str | None:
        with closing(self._read()) as conn:
            row = conn.execute("SELECT stripe_customer_id FROM customers WHERE user_id = ?", (user_id,)).fetchone()
            return row[0] if row else None

    def user_for_customer(self, customer_id: str) -> str | None:
        with closing(self._read()) as conn:
            row = conn.execute("SELECT user_id FROM customers WHERE stripe_customer_id = ?", (customer_id,)).fetchone()
            return row[0] if row else None

    def save_customer(self, user_id: str, customer_id: str) -> str:
        """Record this account's Stripe customer; an account keeps its first one. Returns the one on file."""
        with self._write() as conn:
            conn.execute("INSERT OR IGNORE INTO customers (user_id, stripe_customer_id, created_at) VALUES (?, ?, ?)",
                         (user_id, customer_id, self.clock()))
            return conn.execute("SELECT stripe_customer_id FROM customers WHERE user_id = ?", (user_id,)).fetchone()[0]

    # --------------------------------------------------------- subscriptions

    def subscription(self, user_id: str) -> Subscription | None:
        with closing(self._read()) as conn:
            return _subscription(conn.execute("SELECT * FROM subscriptions WHERE user_id = ?", (user_id,)).fetchone())

    def apply_subscription(self, sub: Subscription, *, grants_access: Callable[[Subscription], bool]) -> bool:
        """Store the current state of a Stripe subscription for its account. A different subscription that is still
        granting access is never replaced by one that is not (a late event about an older subscription cannot revoke a
        current one). Returns True when the row changed."""
        with self._write() as conn:
            current = _subscription(conn.execute("SELECT * FROM subscriptions WHERE user_id = ?", (sub.user_id,)).fetchone())
            if (current is not None and current.stripe_subscription_id != sub.stripe_subscription_id
                    and grants_access(current) and not grants_access(sub)):
                return False
            conn.execute("DELETE FROM subscriptions WHERE stripe_subscription_id = ? AND user_id != ?",
                         (sub.stripe_subscription_id, sub.user_id))
            conn.execute(
                "INSERT INTO subscriptions (user_id, stripe_subscription_id, stripe_customer_id, plan_id, status, period_start, "
                "period_end, paid_through, cancel_at_period_end, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET stripe_subscription_id = excluded.stripe_subscription_id, "
                "stripe_customer_id = excluded.stripe_customer_id, plan_id = excluded.plan_id, status = excluded.status, "
                "period_start = excluded.period_start, period_end = excluded.period_end, paid_through = excluded.paid_through, "
                "cancel_at_period_end = excluded.cancel_at_period_end, updated_at = excluded.updated_at",
                (sub.user_id, sub.stripe_subscription_id, sub.stripe_customer_id, sub.plan_id, sub.status, sub.period_start,
                 sub.period_end, sub.paid_through, int(sub.cancel_at_period_end), self.clock()))
            return True

    # ---------------------------------------------------------------- grants

    def active_grant(self, user_id: str, now: float | None = None, *,
                     plan_ids: Iterable[str] | None = None) -> Grant | None:
        """The longest running grant in force now; with ``plan_ids``, only among those plans (review I1, 2026-11-27: an
        owner plan grant and an agency tier grant never hide each other)."""
        moment = self.clock() if now is None else now
        wanted = tuple(plan_ids) if plan_ids is not None else None
        only = f" AND plan_id IN ({','.join('?' * len(wanted))})" if wanted else ""
        if wanted is not None and not wanted:
            return None
        with closing(self._read()) as conn:
            return _grant(conn.execute(
                "SELECT * FROM grants WHERE user_id = ? AND revoked_at IS NULL AND starts_at <= ? AND ends_at > ?"
                f"{only} ORDER BY ends_at DESC LIMIT 1", (user_id, moment, moment, *(wanted or ()))).fetchone())

    def has_history(self, user_id: str) -> bool:
        """Whether this account ever had a subscription or a grant (it then keeps reading its saved work)."""
        with closing(self._read()) as conn:
            return (conn.execute("SELECT 1 FROM subscriptions WHERE user_id = ?", (user_id,)).fetchone() is not None
                    or conn.execute("SELECT 1 FROM grants WHERE user_id = ?", (user_id,)).fetchone() is not None)

    def add_grant(self, user_id: str, plan_id: str, *, source: str, days: float | None = None, ends_at: float | None = None,
                  email: str = "", only_once: bool = False) -> Grant | None:
        """A grant starting now. ``only_once``: none if this account ever had a grant from ``source`` (beta grace is given
        once). Returns the grant, or None when ``only_once`` stopped it."""
        now = self.clock()
        end = ends_at if ends_at is not None else now + float(days or 0) * DAY
        if end <= now:
            return None
        with self._write() as conn:
            if only_once and conn.execute("SELECT 1 FROM grants WHERE user_id = ? AND source = ?", (user_id, source)).fetchone():
                return None
            cursor = conn.execute(
                "INSERT INTO grants (user_id, email, plan_id, source, starts_at, ends_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user_id, email, plan_id, source, now, end, now))
            return _grant(conn.execute("SELECT * FROM grants WHERE id = ?", (cursor.lastrowid,)).fetchone())

    def revoke_grant(self, grant_id: int) -> bool:
        with self._write() as conn:
            return conn.execute("UPDATE grants SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                                (self.clock(), grant_id)).rowcount == 1

    def grants(self, *, user_id: str | None = None, limit: int = 200) -> list[Grant]:
        with closing(self._read()) as conn:
            if user_id:
                rows = conn.execute("SELECT * FROM grants WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit))
            else:
                rows = conn.execute("SELECT * FROM grants ORDER BY id DESC LIMIT ?", (limit,))
            return [g for g in (_grant(r) for r in rows.fetchall()) if g is not None]

    # ----------------------------------------------------------------- codes

    def create_code(self, code: str, *, plan_id: str, emails: Iterable[str], grant_days: int = 7, max_redemptions: int = 1,
                    valid_hours: float = 24, note: str = "") -> Code:
        allowed = sorted({e.strip().casefold() for e in emails if e and e.strip()})
        if not allowed:
            raise ValueError("A code needs at least one tester email.")
        now = self.clock()
        with self._write() as conn:
            cursor = conn.execute(
                "INSERT INTO codes (code_hash, plan_id, grant_days, max_redemptions, emails, expires_at, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (code_hash(code), plan_id, int(grant_days), int(max_redemptions), json.dumps(allowed),
                 now + float(valid_hours) * 3600, note[:200], now))
            return _code(conn.execute("SELECT * FROM codes WHERE id = ?", (cursor.lastrowid,)).fetchone())

    def revoke_code(self, code_id: int, *, with_grants: bool = False) -> bool:
        """Stop a code from being redeemed again; ``with_grants`` also ends the access it already gave."""
        now = self.clock()
        with self._write() as conn:
            changed = conn.execute("UPDATE codes SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL", (now, code_id)).rowcount
            if with_grants:
                conn.execute("UPDATE grants SET revoked_at = ? WHERE code_id = ? AND revoked_at IS NULL", (now, code_id))
            return changed == 1

    def codes(self, limit: int = 200) -> list[Code]:
        with closing(self._read()) as conn:
            return [_code(r) for r in conn.execute("SELECT * FROM codes ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]

    def redeem(self, code: str, *, user_id: str, email: str) -> Grant:
        """Redeem ``code`` for this verified account, atomically. Raises RedeemError with a stable reason."""
        now = self.clock()
        wanted = (email or "").strip().casefold()
        with self._write() as conn:
            row = conn.execute("SELECT * FROM codes WHERE code_hash = ?", (code_hash(code),)).fetchone()
            if row is None:
                raise RedeemError("invalid")
            found = _code(row)
            if conn.execute("SELECT 1 FROM redemptions WHERE code_id = ? AND user_id = ?", (found.id, user_id)).fetchone():
                raise RedeemError("already_redeemed")
            if found.revoked_at is not None:
                raise RedeemError("revoked")
            if found.expires_at <= now:
                raise RedeemError("expired")
            if wanted not in found.emails:
                raise RedeemError("wrong_account")
            if found.redemptions >= found.max_redemptions:
                raise RedeemError("used_up")
            if conn.execute("SELECT 1 FROM grants WHERE user_id = ? AND revoked_at IS NULL AND ends_at > ? AND source = 'code'",
                            (user_id, now)).fetchone():
                raise RedeemError("already_testing")
            cursor = conn.execute(
                "INSERT INTO grants (user_id, email, plan_id, source, code_id, starts_at, ends_at, created_at) "
                "VALUES (?, ?, ?, 'code', ?, ?, ?, ?)",
                (user_id, wanted, found.plan_id, found.id, now, now + found.grant_days * DAY, now))
            conn.execute("INSERT INTO redemptions (code_id, user_id, grant_id, at) VALUES (?, ?, ?, ?)",
                         (found.id, user_id, cursor.lastrowid, now))
            conn.execute("UPDATE codes SET redemptions = redemptions + 1 WHERE id = ?", (found.id,))
            grant = _grant(conn.execute("SELECT * FROM grants WHERE id = ?", (cursor.lastrowid,)).fetchone())
            assert grant is not None
            return grant

    # ---------------------------------------------------------------- events

    def event_seen(self, event_id: str) -> bool:
        """True when this Stripe event was already handled to the end."""
        with closing(self._read()) as conn:
            row = conn.execute("SELECT processed_at FROM events WHERE event_id = ?", (event_id,)).fetchone()
            return row is not None and row[0] is not None

    def event_done(self, event_id: str, event_type: str) -> None:
        now = self.clock()
        with self._write() as conn:
            conn.execute("INSERT INTO events (event_id, type, received_at, processed_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT (event_id) DO UPDATE SET processed_at = excluded.processed_at",
                         (event_id, event_type[:80], now, now))

    # ----------------------------------------------------------------- usage

    def used(self, user_id: str, period: str, kind: str) -> int:
        """Completed uses this period, plus reservations still in flight."""
        with closing(self._read()) as conn:
            return self._used(conn, user_id, period, kind)

    def _used(self, conn: sqlite3.Connection, user_id: str, period: str, kind: str) -> int:
        fresh = self.clock() - RESERVATION_SECONDS
        return conn.execute("SELECT COUNT(*) FROM usage WHERE user_id = ? AND period = ? AND kind = ? "
                            "AND (state = 'done' OR at > ?)", (user_id, period, kind, fresh)).fetchone()[0]

    def reserve(self, user_id: str, period: str, kind: str, op_id: str, limit: int) -> bool:
        """Hold one use for ``op_id`` if the allowance has room. The same ``op_id`` again is the same hold (a retry never
        counts twice)."""
        with self._write() as conn:
            if conn.execute("SELECT 1 FROM usage WHERE user_id = ? AND kind = ? AND op_id = ?", (user_id, kind, op_id)).fetchone():
                return True
            if self._used(conn, user_id, period, kind) >= limit:
                return False
            conn.execute("INSERT INTO usage (user_id, period, kind, op_id, state, at) VALUES (?, ?, ?, ?, 'reserved', ?)",
                         (user_id, period, kind, op_id, self.clock()))
            return True

    def complete(self, user_id: str, kind: str, op_id: str) -> None:
        with self._write() as conn:
            conn.execute("UPDATE usage SET state = 'done', at = ? WHERE user_id = ? AND kind = ? AND op_id = ?",
                         (self.clock(), user_id, kind, op_id))

    def release(self, user_id: str, kind: str, op_id: str) -> None:
        with self._write() as conn:
            conn.execute("DELETE FROM usage WHERE user_id = ? AND kind = ? AND op_id = ? AND state = 'reserved'",
                         (user_id, kind, op_id))

    # ------------------------------------------------------------- checkouts

    def checkout(self, user_id: str) -> Checkout | None:
        with closing(self._read()) as conn:
            row = conn.execute("SELECT * FROM checkouts WHERE user_id = ?", (user_id,)).fetchone()
            return Checkout(**dict(row)) if row else None

    def claim_checkout(self, user_id: str, plan_id: str) -> tuple[str, Checkout | None]:
        """Decide what one click on a plan does, atomically: ("reuse", open checkout for this plan), ("wait", another
        request is creating one right now) or ("create", None) after recording a fresh nonce for the new one."""
        now = self.clock()
        with self._write() as conn:
            row = conn.execute("SELECT * FROM checkouts WHERE user_id = ?", (user_id,)).fetchone()
            current = Checkout(**dict(row)) if row else None
            if current is not None and current.plan_id == plan_id:
                if current.url and current.expires_at and current.expires_at > now + 120:
                    return "reuse", current
                if not current.url and now - current.created_at < CHECKOUT_CREATING_SECONDS:
                    return "wait", current
            conn.execute("INSERT INTO checkouts (user_id, plan_id, nonce, created_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT (user_id) DO UPDATE SET plan_id = excluded.plan_id, nonce = excluded.nonce, "
                         "session_id = NULL, url = NULL, expires_at = NULL, created_at = excluded.created_at",
                         (user_id, plan_id, secrets.token_hex(16), now))
            return "create", Checkout(**dict(conn.execute("SELECT * FROM checkouts WHERE user_id = ?", (user_id,)).fetchone()))

    def finish_checkout(self, user_id: str, nonce: str, session_id: str, url: str, expires_at: float) -> None:
        with self._write() as conn:
            conn.execute("UPDATE checkouts SET session_id = ?, url = ?, expires_at = ? WHERE user_id = ? AND nonce = ?",
                         (session_id, url, expires_at, user_id, nonce))

    def drop_checkout(self, user_id: str, nonce: str | None = None) -> None:
        with self._write() as conn:
            if nonce is None:
                conn.execute("DELETE FROM checkouts WHERE user_id = ?", (user_id,))
            else:
                conn.execute("DELETE FROM checkouts WHERE user_id = ? AND nonce = ?", (user_id, nonce))

    # ---------------------------------------------------------------- trials

    def trial_used(self, user_id: str) -> bool:
        """Whether this account already had its one agency trial (or any agency subscription, which counts too)."""
        from gambit.billing import agency_tiers
        with closing(self._read()) as conn:
            if conn.execute("SELECT 1 FROM meta WHERE key = ?", (f"trial_used:{user_id}",)).fetchone():
                return True
            row = conn.execute("SELECT plan_id FROM subscriptions WHERE user_id = ?", (user_id,)).fetchone()
            return row is not None and agency_tiers.get(row[0]) is not None

    def mark_trial_used(self, user_id: str) -> None:
        with self._write() as conn:
            conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)", (f"trial_used:{user_id}", str(self.clock())))

    # ---------------------------------------------------------------- setups

    def save_setup(self, user_id: str, answers: dict[str, str], plan_id: str | None) -> None:
        with self._write() as conn:
            conn.execute("INSERT INTO setups (user_id, answers, plan_id, updated_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT (user_id) DO UPDATE SET answers = excluded.answers, "
                         "plan_id = COALESCE(excluded.plan_id, setups.plan_id), updated_at = excluded.updated_at",
                         (user_id, json.dumps(answers, sort_keys=True), plan_id, self.clock()))

    def setup(self, user_id: str) -> tuple[dict[str, str], str | None] | None:
        with closing(self._read()) as conn:
            row = conn.execute("SELECT answers, plan_id FROM setups WHERE user_id = ?", (user_id,)).fetchone()
            return (json.loads(row[0]), row[1]) if row else None

    # ---------------------------------------------------------------- funnel

    def record(self, name: str, subject: str, *, plan_id: str = "", tester: bool = False) -> bool:
        """One funnel step per subject (repeats are ignored). Never file contents, figures, prompts, codes or payment
        details: only the step's name, an opaque id, a plan id and whether it was test access."""
        if not subject:
            return False
        with self._write() as conn:
            return conn.execute("INSERT OR IGNORE INTO funnel (name, subject, plan_id, tester, at) VALUES (?, ?, ?, ?, ?)",
                                (name[:40], subject[:80], plan_id[:20], int(tester), self.clock())).rowcount == 1

    def funnel_counts(self) -> dict[str, int]:
        with closing(self._read()) as conn:
            return {r[0]: r[1] for r in conn.execute("SELECT name, COUNT(*) FROM funnel WHERE tester = 0 GROUP BY name")}

    # --------------------------------------------------------------- account

    def forget_user(self, user_id: str) -> None:
        """Delete this account's setup answers and funnel rows (account data deletion). Subscription, customer and grant
        rows stay: they are the record of what was bought and must not let a deleted-and-recreated account restart."""
        with self._write() as conn:
            conn.execute("DELETE FROM setups WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM funnel WHERE subject = ?", (user_id,))

"""The AI cost ledger: what was spent, by whom, with a hard stop before the money is spent.

One small SQLite file of its own (``ai_usage.db`` next to the other databases; ``GAMBIT_AI_DB_PATH``
overrides it). It is separate from ``gambit.db`` and ``books.db`` and changes neither. It holds usage
accounting and saved AI interpretations, never uploaded files, prompts or raw model replies.

Money is an integer count of micro-dollars (1 USD = 1,000,000). Prices and limits come from the
environment as decimal text and never pass through a float.

How a paid request is made safe:

1. ``reserve`` checks every limit and records the request's worst-case cost in ONE ``BEGIN IMMEDIATE``
   transaction. SQLite lets only one such transaction write at a time, so concurrent requests, even
   from several processes, cannot all squeeze in under a limit: each sees the earlier reservations.
2. The provider is called once. There are no retries.
3. ``settle`` replaces the reservation with the real cost; ``fail`` releases it (a timeout may still
   have been billed, so the caller can keep a charge).

``cost_micro`` is what the provider is estimated to have charged. ``credits_charged`` is the user's
allowance, a separate number. Cost rows outlive the reports they were made for (they are the audit
trail of spend) and hold no financial content, only ids, token counts and amounts.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from gambit.db.connection import default_db_path, resolve_db_path

MICRO = 1_000_000
SCHEMA_VERSION = 1
AI_DB_FILENAME = "ai_usage.db"
AI_DB_PATH_ENV_VAR = "GAMBIT_AI_DB_PATH"

# Price per million tokens in micro-dollars. Defaults are Groq's list price for openai/gpt-oss-20b: $0.075 input,
# $0.30 output, checked on 2026-10-11 against Groq's own model page (console.groq.com/docs/model/openai/gpt-oss-20b).
# Prices change: set the environment variables to the figures on your invoice. The browser-search fee is still
# unverified (that page does not state it), see metering.py.
DEFAULT_INPUT_MICRO_PER_MTOK = 75_000
DEFAULT_OUTPUT_MICRO_PER_MTOK = 300_000

_DECIMAL = re.compile(r"\d{1,9}(\.\d{1,6})?")


class LedgerSchemaError(Exception):
    """The file is not an AI ledger this code understands. It is left untouched."""


class BudgetExceeded(Exception):
    """A spending or credit limit would be crossed. ``scope`` names which one."""

    def __init__(self, scope: str):
        super().__init__(f"AI budget exhausted ({scope}).")
        self.scope = scope


def usd_to_micro(text: str, name: str = "value") -> int:
    """Exact conversion of decimal dollars to micro-dollars; refuses signs, exponents and extra digits."""
    cleaned = (text or "").strip()
    if not _DECIMAL.fullmatch(cleaned):
        raise ValueError(f"{name} must be a plain non-negative decimal amount in USD with at most 6 decimals.")
    whole, _, fraction = cleaned.partition(".")
    return int(whole) * MICRO + int((fraction + "000000")[:6])


@dataclass(frozen=True, slots=True)
class Pricing:
    input_micro_per_mtok: int
    output_micro_per_mtok: int

    def cost_micro(self, input_tokens: int, output_tokens: int) -> int:
        """Estimated provider charge in micro-dollars, rounded UP so cost is never understated."""
        numerator = max(0, input_tokens) * self.input_micro_per_mtok + max(0, output_tokens) * self.output_micro_per_mtok
        return -(-numerator // MICRO)


@dataclass(frozen=True, slots=True)
class Limits:
    user_daily_micro: int
    user_total_micro: int  # the beta allowance for one account
    user_credits: int  # investigations an account may run in total
    app_daily_micro: int
    app_monthly_micro: int


def _env(environ: Mapping[str, str] | None, name: str) -> str | None:
    source = environ if environ is not None else os.environ
    value = source.get(name)
    return value.strip() if isinstance(value, str) and value.strip() else None


def pricing_from_env(environ: Mapping[str, str] | None = None) -> Pricing:
    def read(name: str, default: int) -> int:
        text = _env(environ, name)
        return default if text is None else usd_to_micro(text, name)

    return Pricing(
        read("GAMBIT_AI_PRICE_INPUT_USD_PER_MTOK", DEFAULT_INPUT_MICRO_PER_MTOK),
        read("GAMBIT_AI_PRICE_OUTPUT_USD_PER_MTOK", DEFAULT_OUTPUT_MICRO_PER_MTOK),
    )


def limits_from_env(environ: Mapping[str, str] | None = None) -> Limits:
    """Conservative defaults for an invite-only beta: about $0.10 a day and $1 in total per account,
    $2 a day and $20 a month for the whole application."""
    def usd(name: str, default: str) -> int:
        return usd_to_micro(_env(environ, name) or default, name)

    credits_text = _env(environ, "GAMBIT_AI_USER_CREDITS") or "20"
    if not re.fullmatch(r"\d{1,6}", credits_text):
        raise ValueError("GAMBIT_AI_USER_CREDITS must be a whole number.")
    return Limits(
        user_daily_micro=usd("GAMBIT_AI_USER_DAILY_USD", "0.10"),
        user_total_micro=usd("GAMBIT_AI_USER_TOTAL_USD", "1.00"),
        user_credits=int(credits_text),
        app_daily_micro=usd("GAMBIT_AI_APP_DAILY_USD", "2.00"),
        app_monthly_micro=usd("GAMBIT_AI_APP_MONTHLY_USD", "20.00"),
    )


@dataclass(frozen=True, slots=True)
class UserUsage:
    spent_today_micro: int
    spent_total_micro: int
    credits_used: int


def default_ai_db_path() -> Path:
    return default_db_path().with_name(AI_DB_FILENAME)


def utc_now_text() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


_SCHEMA = f"""
CREATE TABLE ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    purpose TEXT NOT NULL,
    report_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'failed')),
    reserved_micro INTEGER NOT NULL CHECK (reserved_micro >= 0),
    cost_micro INTEGER NOT NULL DEFAULT 0 CHECK (cost_micro >= 0),
    input_tokens INTEGER,
    output_tokens INTEGER,
    tokens_reported INTEGER NOT NULL DEFAULT 0 CHECK (tokens_reported IN (0, 1)),
    credits_charged INTEGER NOT NULL DEFAULT 1 CHECK (credits_charged >= 0),
    error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX ai_usage_owner ON ai_usage (owner_id, created_at);
CREATE INDEX ai_usage_created ON ai_usage (created_at);
CREATE TABLE ai_interpretations (
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    report_id TEXT NOT NULL,
    cache_key TEXT NOT NULL,
    payload TEXT NOT NULL,
    ledger_id INTEGER,
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, report_id, cache_key)
);
PRAGMA user_version = {SCHEMA_VERSION};
"""

# What a row counts for, in money and in credits, whatever state it is in.
_SPEND = "CASE status WHEN 'reserved' THEN reserved_micro ELSE cost_micro END"
_CREDITS = "CASE WHEN status IN ('reserved', 'settled') THEN credits_charged ELSE 0 END"


def _require_owner(owner_id: object) -> str:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("An owner id is required.")
    return owner_id


class AiLedger:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] | None = None):
        chosen = path or os.environ.get(AI_DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_ai_db_path())
        self._clock = clock or utc_now_text
        self._init_lock = threading.Lock()
        with self._init_lock:
            conn = self._open()
            try:
                self._initialise(conn)
            finally:
                conn.close()

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)  # we issue BEGIN ourselves
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @staticmethod
    def _initialise(conn: sqlite3.Connection) -> None:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
        if version == 0 and tables == 0:
            conn.executescript("BEGIN;\n" + _SCHEMA + "\nCOMMIT;")
        elif version != SCHEMA_VERSION:
            raise LedgerSchemaError(f"This file is not an AI ledger (schema version {version}). It was not changed.")

    def _transaction(self) -> sqlite3.Connection:
        conn = self._open()
        conn.execute("BEGIN IMMEDIATE")
        return conn

    # ---- the paid-request lifecycle

    def reserve(
        self, owner_id: str, *, provider: str, model: str, purpose: str, max_cost_micro: int, limits: Limits,
        credits: int = 1, report_id: str | None = None,
    ) -> int:
        """Check every limit and record the worst-case cost, atomically. Raises BudgetExceeded."""
        owner = _require_owner(owner_id)
        now = self._clock()
        day, month = now[:10], now[:7]
        conn = self._transaction()
        try:
            used = conn.execute(
                f"""SELECT
                      COALESCE(SUM(CASE WHEN owner_id = :o AND substr(created_at, 1, 10) = :d THEN {_SPEND} END), 0),
                      COALESCE(SUM(CASE WHEN owner_id = :o THEN {_SPEND} END), 0),
                      COALESCE(SUM(CASE WHEN owner_id = :o THEN {_CREDITS} END), 0),
                      COALESCE(SUM(CASE WHEN substr(created_at, 1, 10) = :d THEN {_SPEND} END), 0),
                      COALESCE(SUM(CASE WHEN substr(created_at, 1, 7) = :m THEN {_SPEND} END), 0)
                    FROM ai_usage""",
                {"o": owner, "d": day, "m": month},
            ).fetchone()
            user_day, user_total, user_credits, app_day, app_month = used
            checks = (
                ("user_credits", user_credits + credits, limits.user_credits),
                ("user_daily", user_day + max_cost_micro, limits.user_daily_micro),
                ("user_total", user_total + max_cost_micro, limits.user_total_micro),
                ("app_daily", app_day + max_cost_micro, limits.app_daily_micro),
                ("app_monthly", app_month + max_cost_micro, limits.app_monthly_micro),
            )
            for scope, would_be, limit in checks:
                if would_be > limit:
                    conn.execute("ROLLBACK")
                    raise BudgetExceeded(scope)
            cursor = conn.execute(
                "INSERT INTO ai_usage (owner_id, provider, model, purpose, report_id, status, reserved_micro, "
                "credits_charged, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'reserved', ?, ?, ?, ?)",
                (owner, provider, model, purpose, report_id, max_cost_micro, credits, now, now),
            )
            reservation_id = cursor.lastrowid
            conn.execute("COMMIT")
            return int(reservation_id)
        except BudgetExceeded:
            raise
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def settle(self, reservation_id: int, *, input_tokens: int, output_tokens: int, tokens_reported: bool, cost_micro: int) -> None:
        """Replace a reservation with the request's real (estimated) cost."""
        self._finish(
            reservation_id, "settled",
            "cost_micro = ?, input_tokens = ?, output_tokens = ?, tokens_reported = ?",
            (max(0, cost_micro), input_tokens, output_tokens, int(bool(tokens_reported))),
        )

    def fail(self, reservation_id: int, *, error_code: str, charge_micro: int = 0) -> None:
        """Release a reservation after a failed request. ``charge_micro`` keeps part of the cost when the
        provider may still have billed it (a timeout). The user's credit is always returned."""
        self._finish(reservation_id, "failed", "cost_micro = ?, error_code = ?", (max(0, charge_micro), error_code[:60]))

    def _finish(self, reservation_id: int, status: str, assignments: str, values: tuple) -> None:
        conn = self._transaction()
        try:
            cursor = conn.execute(
                f"UPDATE ai_usage SET status = ?, {assignments}, updated_at = ? WHERE id = ? AND status = 'reserved'",
                (status, *values, self._clock(), reservation_id),
            )
            if cursor.rowcount != 1:
                conn.execute("ROLLBACK")
                raise ValueError("That reservation does not exist or was already finished.")
            conn.execute("COMMIT")
        except ValueError:
            raise
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # ---- reading

    def usage_for(self, owner_id: str) -> UserUsage:
        owner = _require_owner(owner_id)
        day = self._clock()[:10]
        conn = self._open()
        try:
            today, total, credits = conn.execute(
                f"""SELECT
                      COALESCE(SUM(CASE WHEN substr(created_at, 1, 10) = ? THEN {_SPEND} END), 0),
                      COALESCE(SUM({_SPEND}), 0),
                      COALESCE(SUM({_CREDITS}), 0)
                    FROM ai_usage WHERE owner_id = ?""",
                (day, owner),
            ).fetchone()
            return UserUsage(today, total, credits)
        finally:
            conn.close()

    def latest_request(self) -> dict[str, object] | None:
        """The most recent request's status and token counts (no content), or None."""
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT status, input_tokens, output_tokens, cost_micro FROM ai_usage ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return None if row is None else {"status": row[0], "input_tokens": row[1], "output_tokens": row[2], "cost_micro": row[3]}
        finally:
            conn.close()

    def summary(self) -> dict[str, object]:
        """Application-wide totals for the operator: requests, incurred cost, failures, cost per request."""
        conn = self._open()
        try:
            requests, settled, failed, pending, cost, settled_cost = conn.execute(
                """SELECT COUNT(*),
                          COALESCE(SUM(status = 'settled'), 0), COALESCE(SUM(status = 'failed'), 0),
                          COALESCE(SUM(CASE WHEN status = 'reserved' THEN reserved_micro END), 0),
                          COALESCE(SUM(CASE WHEN status != 'reserved' THEN cost_micro END), 0),
                          COALESCE(SUM(CASE WHEN status = 'settled' THEN cost_micro END), 0)
                   FROM ai_usage"""
            ).fetchone()
            by_error = dict(conn.execute(
                "SELECT error_code, COUNT(*) FROM ai_usage WHERE status = 'failed' AND error_code IS NOT NULL GROUP BY error_code"
            ).fetchall())
            by_model = dict(conn.execute(
                "SELECT model, SUM(cost_micro) FROM ai_usage WHERE status != 'reserved' GROUP BY model"
            ).fetchall())
            return {
                "requests": requests, "settled": settled, "failed": failed, "pending_micro": pending,
                "cost_micro": cost, "average_cost_micro": settled_cost // settled if settled else 0,
                "by_error": by_error, "by_model": by_model,
            }
        finally:
            conn.close()

    # ---- saved interpretations (owner-scoped; removed with their report)

    def save_interpretation(self, owner_id: str, report_id: str, cache_key: str, payload: str, *, ledger_id: int | None) -> None:
        owner = _require_owner(owner_id)
        conn = self._transaction()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO ai_interpretations (owner_id, report_id, cache_key, payload, ledger_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (owner, report_id, cache_key, payload, ledger_id, self._clock()),
            )
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_interpretation(self, owner_id: str, report_id: str, cache_key: str) -> str | None:
        owner = _require_owner(owner_id)
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT payload FROM ai_interpretations WHERE owner_id = ? AND report_id = ? AND cache_key = ?",
                (owner, report_id, cache_key),
            ).fetchone()
            return None if row is None else row[0]
        finally:
            conn.close()

    def delete_interpretations(self, owner_id: str, report_id: str) -> int:
        owner = _require_owner(owner_id)
        conn = self._transaction()
        try:
            count = conn.execute(
                "DELETE FROM ai_interpretations WHERE owner_id = ? AND report_id = ?", (owner, report_id)
            ).rowcount
            conn.execute("COMMIT")
            return count
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

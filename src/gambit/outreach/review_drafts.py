"""The proposal review-draft store (2026-12-17): ``proposal_preview.db``, an outreach store that holds one draft per owner
and request for human review (the fixture preview and the one manually entered request). Nothing here sends.

One draft per owner and request is kept by the database itself, at the point it is saved:

* A trigger refuses a second draft for the same owner and request, whatever code writes it.
* A press first claims (owner, request) and gets a random token. Every row the press writes (its run, the prospect and
  evidence, the draft) is inserted in a transaction that first checks that token, so a press that lost its claim
  writes nothing. The draft insert also marks the claim saved, in the same transaction.
* A claim whose save never finished is taken over after ``STALE_SECONDS``. The takeover removes the rows the old
  press wrote and gives the claim a new token, so the old press, if it is still alive, can neither save under the new
  claim nor release it.
* Start over (``forget``) and Delete all data (``delete_owner``) remove the claim and the rows in one transaction and
  leave a reset marker. A press that began before the marker can no longer claim or write, so no draft is recreated
  after the deletion completes. The marker keeps a hash of the owner id, not the id, and is kept only for
  ``MAX_PRESS_SECONDS``; a press older than that is refused anyway."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from typing import Any

from gambit.outreach.buyers import RunInputs
from gambit.outreach.qualify import Decision
from gambit.outreach.store import _TABLES, OutreachStore, OutreachStoreError

_REVIEW_SCHEMA = """
CREATE TABLE IF NOT EXISTS review_claims (
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    request_key TEXT NOT NULL CHECK (length(request_key) > 0),
    token TEXT NOT NULL,
    started_at REAL NOT NULL,
    claimed_at REAL NOT NULL,
    run_id INTEGER,
    draft_id INTEGER,
    PRIMARY KEY (owner_id, request_key)
);
CREATE TABLE IF NOT EXISTS review_resets (
    scope TEXT NOT NULL,
    request_key TEXT NOT NULL,
    reset_at REAL NOT NULL,
    PRIMARY KEY (scope, request_key)
);
CREATE TRIGGER IF NOT EXISTS review_one_draft BEFORE INSERT ON drafts
WHEN EXISTS (SELECT 1 FROM drafts d JOIN runs r ON r.owner_id = d.owner_id AND r.id = d.run_id
             WHERE d.owner_id = NEW.owner_id AND json_extract(r.inputs, '$.extra_words') =
                   (SELECT json_extract(inputs, '$.extra_words') FROM runs WHERE owner_id = NEW.owner_id AND id = NEW.run_id))
BEGIN SELECT RAISE(ABORT, 'one review draft per owner and request'); END;
CREATE TRIGGER IF NOT EXISTS review_saved_once BEFORE UPDATE OF draft_id ON review_claims
WHEN OLD.draft_id IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'a saved review draft is not replaced'); END;
"""


class ClaimLost(OutreachStoreError):
    """This press no longer holds the request: another press took it over, or the user deleted it."""


def _scope(owner: str) -> str:
    return hashlib.sha256(owner.encode("utf-8")).hexdigest()


def _words(key: str) -> list[str]:
    return [f"preview:{key}"]


class ReviewDraftStore(OutreachStore):
    STALE_SECONDS = 600
    MAX_PRESS_SECONDS = 3600
    seconds: Callable[[], float] = time.time   # the claim clock; tests replace it

    def __init__(self, path: str | os.PathLike[str]) -> None:
        super().__init__(path)
        with closing(self._open()) as conn:
            conn.executescript(_REVIEW_SCHEMA)

    # ------------------------------------------------------------------ claims
    def _fresh(self, conn: sqlite3.Connection, owner: str, key: str, started_at: float, now: float) -> bool:
        """False when the press is too old, or its owner or request was deleted after it began."""
        if now - started_at > self.MAX_PRESS_SECONDS:
            return False
        return conn.execute("SELECT 1 FROM review_resets WHERE scope = ? AND request_key IN ('', ?) AND reset_at >= ?",
                            (_scope(owner), key, started_at)).fetchone() is None

    def _runs_for(self, conn: sqlite3.Connection, owner: str, key: str) -> list[int]:
        return [r["id"] for r in conn.execute("SELECT id, inputs FROM runs WHERE owner_id = ?", (owner,))
                if json.loads(r["inputs"]).get("extra_words") == _words(key)]

    def claim(self, owner: str, key: str, started_at: float) -> str | None:
        """A token when this press, begun at ``started_at``, now holds (owner, key). None when another press holds it
        or its draft is saved. Raises ``ClaimLost`` when the request was deleted after the press began."""
        if not owner or not key:
            raise ValueError("An owner and a request are required.")
        now, token = self.seconds(), secrets.token_hex(16)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM review_resets WHERE reset_at < ?", (now - self.MAX_PRESS_SECONDS,))
                if not self._fresh(conn, owner, key, started_at, now):
                    raise ClaimLost("The request was removed after this press began.")
                row = conn.execute("SELECT * FROM review_claims WHERE owner_id = ? AND request_key = ?",
                                   (owner, key)).fetchone()
                if row is None:
                    conn.execute("INSERT INTO review_claims (owner_id, request_key, token, started_at, claimed_at) "
                                 "VALUES (?, ?, ?, ?, ?)", (owner, key, token, started_at, now))
                elif row["draft_id"] is None and row["claimed_at"] < now - self.STALE_SECONDS:
                    # Takeover: the old press's unfinished rows go, and its token stops working.
                    if row["run_id"] is not None:
                        self._delete_runs(conn, owner, [row["run_id"]])
                    conn.execute("UPDATE review_claims SET token = ?, started_at = ?, claimed_at = ?, run_id = NULL "
                                 "WHERE owner_id = ? AND request_key = ?", (token, started_at, now, owner, key))
                else:
                    conn.execute("ROLLBACK")
                    return None
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        return token

    def _hold(self, conn: sqlite3.Connection, owner: str, key: str, token: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM review_claims WHERE owner_id = ? AND request_key = ? AND token = ? AND "
                           "draft_id IS NULL", (owner, key, token)).fetchone()
        if row is None or not self._fresh(conn, owner, key, row["started_at"], self.seconds()):
            raise ClaimLost("This press no longer holds the request.")
        return row

    def abandon(self, owner: str, key: str, token: str) -> bool:
        """Release a claim this press still holds and remove what it wrote. False (nothing changed) when the claim was
        taken over, deleted or saved: a stale press never releases or removes a newer press's work."""
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT run_id FROM review_claims WHERE owner_id = ? AND request_key = ? AND token = ? AND "
                               "draft_id IS NULL", (owner, key, token)).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return False
            if row["run_id"] is not None:
                self._delete_runs(conn, owner, [row["run_id"]])
            conn.execute("DELETE FROM review_claims WHERE owner_id = ? AND request_key = ? AND token = ?",
                         (owner, key, token))
            conn.execute("COMMIT")
            return True

    def claimed(self, owner: str, key: str, token: str) -> ClaimedDrafts:
        return ClaimedDrafts(self, owner, key, token)

    # ------------------------------------------------------------------ deletion
    def _reset(self, conn: sqlite3.Connection, owner: str, key: str) -> None:
        now = self.seconds()
        conn.execute("DELETE FROM review_resets WHERE reset_at < ?", (now - self.MAX_PRESS_SECONDS,))
        conn.execute("INSERT INTO review_resets (scope, request_key, reset_at) VALUES (?, ?, ?) ON CONFLICT "
                     "(scope, request_key) DO UPDATE SET reset_at = MAX(reset_at, excluded.reset_at)",
                     (_scope(owner), key, now))

    def forget(self, owner: str, key: str) -> None:
        """Start over: this owner's claim and every run for ``key`` (any status, with its prospect, evidence and draft)
        in one transaction, and a reset marker so a press already under way writes nothing more."""
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM review_claims WHERE owner_id = ? AND request_key = ?", (owner, key))
            self._delete_runs(conn, owner, self._runs_for(conn, owner, key))
            self._reset(conn, owner, key)
            conn.execute("COMMIT")

    def delete_owner(self, owner_id: str) -> None:
        """Delete all data: every row of this owner, claims included, in one transaction, and a reset marker so a press
        already under way writes nothing more. Other owners' rows stay."""
        if not owner_id:
            raise ValueError("An owner id is required.")
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            for table in (*_TABLES, "review_claims"):
                conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (owner_id,))
            self._reset(conn, owner_id, "")
            conn.execute("COMMIT")


class ClaimedDrafts:
    """The store as one press that holds (owner, key) sees it: each insert it makes checks the claim in its own
    transaction, and the draft insert marks the claim saved. Reads and updates go to the store unchanged."""

    def __init__(self, store: ReviewDraftStore, owner: str, key: str, token: str) -> None:
        self.store, self.owner, self.key, self.token = store, owner, key, token

    def __getattr__(self, name: str) -> Any:
        return getattr(self.store, name)

    def _held(self, conn: sqlite3.Connection, _row_id: int) -> None:
        self.store._hold(conn, self.owner, self.key, self.token)

    def create_run(self, owner_id: str, inputs: RunInputs) -> int:
        def check(conn: sqlite3.Connection, run_id: int) -> None:
            self._held(conn, run_id)
            conn.execute("UPDATE review_claims SET run_id = ? WHERE owner_id = ? AND request_key = ? AND token = ?",
                         (run_id, self.owner, self.key, self.token))
        # Not "running": a review draft never blocks a Leads run, and Start over may remove it at any point.
        return self.store.create_run(owner_id, inputs, status="done", check=check)

    def add_prospect(self, owner_id: str, run_id: int, organization: str, domain: str, website: str, source: str,
                     d: Decision) -> int | None:
        return self.store.add_prospect(owner_id, run_id, organization, domain, website, source, d, check=self._held)

    def add_draft(self, owner_id: str, run_id: int, *args: Any, **kwargs: Any) -> int:
        def check(conn: sqlite3.Connection, draft_id: int) -> None:
            self._held(conn, draft_id)
            saved = conn.execute("UPDATE review_claims SET draft_id = ? WHERE owner_id = ? AND request_key = ? AND "
                                 "token = ? AND run_id = ? AND draft_id IS NULL",
                                 (draft_id, self.owner, self.key, self.token, run_id)).rowcount
            if saved != 1:
                raise ClaimLost("This press no longer holds the request.")
        try:
            return self.store.add_draft(owner_id, run_id, *args, check=check, **kwargs)
        except sqlite3.IntegrityError as exc:   # the one-draft trigger: another press's draft is already saved
            raise ClaimLost("This request's draft is already saved.") from exc

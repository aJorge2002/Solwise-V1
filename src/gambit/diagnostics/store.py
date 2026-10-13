"""Save a page diagnosis into the existing sources, findings and finding_evidence tables.

One call is one transaction: the source row, every fact with its evidence and every hypothesis
with the facts it rests on are saved together or not at all.

Provenance rules:

* The page is recorded as a user-supplied observation (collection_method = 'user_supplied'),
  never as fetched or checked by Gambit. sources.outcome stays NULL because no page or link
  was tested.
* An observation is identified by business, original URL, observation time and content hash.
  Saving the same observation again changes nothing. The same URL and time with different
  content raises ContentConflictError instead of being ignored. The same content seen at a
  later time is a new observation.
* Facts become observed_fact signals (task T08) and hypotheses become hypothesis problems
  (task T10), both from fixed rules and not AI. Page-level unknowns are not stored. Each
  finding's uncertainty column carries the limits that apply to it.
"""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .html_signals import SCHEMA


class ContentConflictError(Exception):
    """The same business, URL and observation time already exist with different content."""


@dataclass
class SaveResult:
    status: str  # "saved" or "unchanged"
    source_id: str
    finding_ids: dict[str, str] = field(default_factory=dict)  # diagnosis id -> database id


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_ready_connection(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        raise RuntimeError(
            "Foreign key enforcement is off. Open the database with gambit.db.connection.connect()."
        )
    if conn.in_transaction:
        raise RuntimeError("The connection already has an open transaction.")


def _validate(diagnosis: dict[str, Any]) -> None:
    """Refuse anything that could not be stored with full provenance. Nothing is guessed."""
    if diagnosis.get("schema") != SCHEMA:
        raise ValueError("This is not a Solwise HTML diagnosis.")
    page = diagnosis.get("page") or {}
    for key in ("url", "retrieved_at", "content_sha256"):
        if not page.get(key):
            raise ValueError(f"page.{key} is required to save a diagnosis with its provenance.")
    if page.get("provenance") != "user_supplied_file":
        raise ValueError("Only user-supplied files can be saved by this function.")
    fact_ids = [fact["id"] for fact in diagnosis["facts"]]
    if len(set(fact_ids)) != len(fact_ids):
        raise ValueError("Fact ids must be unique.")
    for fact in diagnosis["facts"]:
        if not fact["evidence"]:
            raise ValueError(f"{fact['id']} has no evidence.")
    for hypothesis in diagnosis["hypotheses"]:
        supporting = hypothesis["supported_by"]
        if not supporting or not set(supporting) <= set(fact_ids):
            raise ValueError(f"{hypothesis['id']} is not supported by facts in this diagnosis.")


def _insert_finding(
    conn: sqlite3.Connection,
    business_id: str,
    tier: str,
    kind: str,
    signal_type: str | None,
    statement: str,
    uncertainty: str | None,
    task: str,
    now: str,
) -> str:
    finding_id = _new_id("fnd")
    conn.execute(
        "INSERT INTO findings (id, business_id, tier, kind, signal_type, statement, "
        "verification_status, uncertainty, produced_by_task, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
        (finding_id, business_id, tier, kind, signal_type, statement, uncertainty, task, now),
    )
    return finding_id


def _insert_evidence(
    conn: sqlite3.Connection,
    finding_id: str,
    *,
    source_id: str | None = None,
    supporting_finding_id: str | None = None,
    excerpt: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO finding_evidence (id, finding_id, source_id, supporting_finding_id, excerpt) "
        "VALUES (?, ?, ?, ?, ?)",
        (_new_id("evd"), finding_id, source_id, supporting_finding_id, excerpt),
    )


def _save(conn: sqlite3.Connection, business_id: str, diagnosis: dict[str, Any]) -> SaveResult:
    page = diagnosis["page"]
    existing = conn.execute(
        "SELECT id, content_sha256 FROM sources WHERE business_id = ? AND url = ? AND retrieved_at = ?",
        (business_id, page["url"], page["retrieved_at"]),
    ).fetchall()
    for source_id, digest in existing:
        if digest == page["content_sha256"]:
            return SaveResult("unchanged", source_id)  # the identical observation: nothing to do
    if existing:
        raise ContentConflictError(
            "This business, URL and observation time were already saved with different content."
        )

    now = _now()
    source_id = _new_id("src")
    conn.execute(
        "INSERT INTO sources (id, business_id, url, final_url, source_type, collection_method, "
        "retrieved_at, http_status, outcome, content_sha256) "
        "VALUES (?, ?, ?, NULL, 'html_page', 'user_supplied', ?, NULL, NULL, ?)",
        (source_id, business_id, page["url"], page["retrieved_at"], page["content_sha256"]),
    )

    saved: dict[str, str] = {}
    for fact in diagnosis["facts"]:
        finding_id = _insert_finding(
            conn, business_id, "observed_fact", "signal", fact["signal_type"],
            fact["statement"], fact["uncertainty"], "T08", now,
        )
        saved[fact["id"]] = finding_id
        for item in fact["evidence"]:
            _insert_evidence(conn, finding_id, source_id=source_id, excerpt=item["excerpt"])
    for hypothesis in diagnosis["hypotheses"]:
        finding_id = _insert_finding(
            conn, business_id, "hypothesis", "problem", None,
            hypothesis["statement"], hypothesis["uncertainty"], "T10", now,
        )
        saved[hypothesis["id"]] = finding_id
        for fact_id in hypothesis["supported_by"]:
            _insert_evidence(conn, finding_id, supporting_finding_id=saved[fact_id])
    return SaveResult("saved", source_id, saved)


def save_diagnosis(conn: sqlite3.Connection, business_id: str, diagnosis: dict[str, Any]) -> SaveResult:
    """Save one diagnosis atomically.

    ``conn`` must come from gambit.db.connection.connect() on an initialised database.
    Raises ValueError for a diagnosis that lacks provenance, evidence or support,
    ContentConflictError when the same observation time holds different content, and
    sqlite3.IntegrityError (for example for an unknown business). Nothing is written on error.
    """
    _require_ready_connection(conn)
    _validate(diagnosis)
    conn.execute("BEGIN IMMEDIATE")
    try:
        result = _save(conn, business_id, diagnosis)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return result

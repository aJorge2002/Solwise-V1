"""Outreach store (2026-11-21, owner approved): ``outreach.db`` beside the other databases (``GAMBIT_OUTREACH_DB_PATH``).

Per owner: the sender details and approved sender facts, runs, prospects with their evidence, drafts, sends and
suppressions. This store intentionally keeps business contact emails that the organization published on its own website;
the rest of Solwise never stores contact details, and these never leave this store. Every query filters by owner;
another owner's record reads as missing. ``secure_delete`` is on. Version 1."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from typing import Any

from gambit.db.connection import default_db_path, resolve_db_path
from gambit.insights.ledger import utc_now_text
from gambit.outreach.buyers import RunInputs
from gambit.outreach.qualify import Decision, shown_reason

DB_FILENAME = "outreach.db"
DB_PATH_ENV_VAR = "GAMBIT_OUTREACH_DB_PATH"
SCHEMA_VERSION = 7
MAX_SENDER_FACTS = 50  # Matches the proposal matcher’s fact budget.
DRAFT_STATUSES = ("proposed", "accepted", "rejected", "held", "submitting", "sent", "uncertain", "failed")
_SCHEMA_V1 = f"""
CREATE TABLE sender_profiles (
    owner_id TEXT PRIMARY KEY CHECK (length(owner_id) > 0),
    business_name TEXT NOT NULL DEFAULT '',
    sender_name TEXT NOT NULL DEFAULT '',
    postal_address TEXT NOT NULL DEFAULT '',
    reply_to TEXT NOT NULL DEFAULT '',
    facts TEXT NOT NULL DEFAULT '[]',
    alternatives TEXT NOT NULL DEFAULT '{{}}',
    updated_at TEXT NOT NULL
);
CREATE TABLE runs (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    inputs TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'stopped', 'interrupted', 'failed')),
    message TEXT NOT NULL DEFAULT '',
    found INTEGER NOT NULL DEFAULT 0,
    qualified INTEGER NOT NULL DEFAULT 0,
    held INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    drafted INTEGER NOT NULL DEFAULT 0,
    cost_micro INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX runs_owner ON runs (owner_id, id);
CREATE TABLE prospects (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL,
    run_id INTEGER NOT NULL,
    organization TEXT NOT NULL,
    domain TEXT NOT NULL,
    website TEXT NOT NULL,
    source TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('qualified', 'held', 'skipped', 'approved')),
    reason TEXT NOT NULL,
    next_action TEXT NOT NULL DEFAULT '',
    demand_level TEXT NOT NULL DEFAULT '',
    site_city TEXT NOT NULL DEFAULT '',
    site_zip TEXT NOT NULL DEFAULT '',
    contact_name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    contact_email TEXT,
    email_status TEXT NOT NULL DEFAULT '' CHECK (email_status IN ('', 'published')),
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX prospects_contact ON prospects (owner_id, contact_email) WHERE contact_email IS NOT NULL;
CREATE INDEX prospects_run ON prospects (owner_id, run_id);
CREATE TABLE evidence (
    owner_id TEXT NOT NULL,
    prospect_id INTEGER NOT NULL,
    evidence_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    url TEXT NOT NULL,
    excerpt TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{{}}',
    PRIMARY KEY (owner_id, prospect_id, evidence_id)
);
CREATE TABLE drafts (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL,
    run_id INTEGER NOT NULL,
    prospect_id INTEGER NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    facts_used TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL CHECK (status IN ({", ".join(repr(s) for s in DRAFT_STATUSES)})),
    problems TEXT NOT NULL DEFAULT '[]',
    edited INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX drafts_run ON drafts (owner_id, run_id);
CREATE TABLE sends (
    owner_id TEXT NOT NULL,
    draft_id INTEGER NOT NULL,
    send_key TEXT NOT NULL UNIQUE,
    recipient TEXT NOT NULL,
    message_id TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitting',
    created_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE suppressions (
    owner_id TEXT NOT NULL,
    email TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, email)
);
PRAGMA user_version = 1;
"""
# Version 2 (2026-11-22): the user's website and what was read from it, the AI fit score per prospect, live run events.
_V2_CHANGES = """
ALTER TABLE sender_profiles ADD COLUMN website TEXT NOT NULL DEFAULT '';
ALTER TABLE sender_profiles ADD COLUMN profile TEXT NOT NULL DEFAULT '{}';
ALTER TABLE prospects ADD COLUMN fit_score INTEGER;
ALTER TABLE prospects ADD COLUMN fit_reason TEXT NOT NULL DEFAULT '';
CREATE TABLE run_events (
    owner_id TEXT NOT NULL,
    run_id INTEGER NOT NULL,
    seq INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX run_events_run ON run_events (owner_id, run_id, seq);
"""
# Version 3 (2026-11-23, owner approved with the Outreach on Claude design): a prospect's phone, address and background.
_V3_CHANGES = """
ALTER TABLE prospects ADD COLUMN details TEXT NOT NULL DEFAULT '{}';
"""
# Version 4 (2026-11-26, Outreach Pro, owner approved): a call opener and a text beside each email, the user's last
# "Write it again" instruction, and the in app daily count of Google listing requests.
_V4_CHANGES = """
ALTER TABLE drafts ADD COLUMN call_opener TEXT NOT NULL DEFAULT '';
ALTER TABLE drafts ADD COLUMN text_message TEXT NOT NULL DEFAULT '';
ALTER TABLE drafts ADD COLUMN instruction TEXT NOT NULL DEFAULT '';
CREATE TABLE places_usage (
    owner_id TEXT NOT NULL,
    day TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (owner_id, day)
);
"""
# Version 5 (2026-11-26, follow ups, owner: "2"): two follow ups written with each first email, and their schedule.
_V5_CHANGES = """
ALTER TABLE sends ADD COLUMN thread_id TEXT NOT NULL DEFAULT '';
ALTER TABLE sends ADD COLUMN rfc_message_id TEXT NOT NULL DEFAULT '';
ALTER TABLE sends ADD COLUMN from_addr TEXT NOT NULL DEFAULT '';
ALTER TABLE drafts ADD COLUMN followup_1 TEXT NOT NULL DEFAULT '';
ALTER TABLE drafts ADD COLUMN followup_2 TEXT NOT NULL DEFAULT '';
CREATE TABLE followups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    draft_id INTEGER NOT NULL,
    step INTEGER NOT NULL CHECK (step IN (1, 2)),
    due_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'submitting', 'sent', 'uncertain', 'failed',
                                                             'skipped', 'stopped')),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT '',
    UNIQUE (owner_id, draft_id, step)
);
CREATE INDEX followups_due ON followups (owner_id, status, due_at);
"""
# Version 6 (2026-11-27, Stage 4 leads pipeline): the stage a member chose for a lead ('' = worked out), and the search
# a Run again repeats.
_V6_CHANGES = """
ALTER TABLE prospects ADD COLUMN stage TEXT NOT NULL DEFAULT '';
ALTER TABLE runs ADD COLUMN again_of INTEGER NOT NULL DEFAULT 0;
"""
# Version 7 (2026-12-13, call list, owner approved): one queue entry per lead per workspace, every logged call kept as
# its own history event, and "Do not call" held against the normalized phone number (10 digits) for the workspace.
_V7_CHANGES = """
CREATE TABLE call_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    prospect_id INTEGER NOT NULL,
    phone TEXT NOT NULL,
    organization TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'blocked')),
    callback_at TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL,
    UNIQUE (owner_id, prospect_id)
);
CREATE INDEX call_queue_phone ON call_queue (owner_id, phone);
CREATE TABLE call_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    queue_id INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    callback_at TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
CREATE INDEX call_events_queue ON call_events (owner_id, queue_id, id);
CREATE TABLE do_not_call (
    owner_id TEXT NOT NULL,
    phone TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, phone)
);
"""
_SCHEMA = _SCHEMA_V1.replace("PRAGMA user_version = 1;", _V2_CHANGES + _V3_CHANGES + _V4_CHANGES + _V5_CHANGES + _V6_CHANGES
                             + _V7_CHANGES + f"PRAGMA user_version = {SCHEMA_VERSION};")
# 2026-12-23: who must never be emailed (again), as codes that hold no address. It belongs to the people written to, not to the
# account, so "Delete all my data" leaves it, and it covers everyone at the sender's agency. Added without a new version number:
# the code before it ignores the table, so going back to it is safe.
_KEPT = """
CREATE TABLE do_not_email (
    code TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('opted_out', 'emailed')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (code, kind)
);
INSERT OR IGNORE INTO do_not_email SELECT code_of(owner_id, email), 'opted_out', created_at FROM suppressions;
INSERT OR IGNORE INTO do_not_email SELECT code_of(owner_id, recipient), 'emailed', created_at FROM sends WHERE status IN ('sent', 'uncertain');
"""
_V6_TABLES = ("sender_profiles", "runs", "prospects", "evidence", "drafts", "sends", "suppressions", "run_events",
              "places_usage", "followups")
_TABLES = (*_V6_TABLES, "call_queue", "call_events", "do_not_call")
_V4_TABLES = _V6_TABLES[:-1]
_V3_TABLES = _V6_TABLES[:-2]
_V1_TABLES = _V6_TABLES[:-3]


class OutreachStoreError(Exception):
    """The file is not an outreach store, or a request is not allowed."""


class RunActive(OutreachStoreError):
    """The owner already has a run in progress."""


def _owner(owner_id: object) -> str:
    if not isinstance(owner_id, str) or not owner_id:
        raise ValueError("An owner id is required.")
    return owner_id


def _details(text: Any) -> dict[str, Any]:
    try:
        found = json.loads(text or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _code(scope: str, email: str) -> str:
    """One address for one sender, as a code: it can be checked and never read back as an address."""
    return hashlib.sha256(f"do_not_email|{scope}|{email.strip().lower()}".encode()).hexdigest()


class OutreachStore:
    # Who else sends for the same business (set by the app): the user ids of an agency's other members, and "agency:<id>"
    same_business: Callable[[str], tuple[str, ...]] = staticmethod(lambda owner: ())

    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text) -> None:
        chosen = path or os.environ.get(DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name(DB_FILENAME))
        self._clock = clock
        with closing(self._open()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if version == 0 and not tables:
                conn.executescript("BEGIN;\n" + _SCHEMA + "\nCOMMIT;")
            elif version == 1 and set(_V1_TABLES) <= tables:   # additive, forward only, one transaction
                conn.executescript("BEGIN IMMEDIATE;\n" + _V2_CHANGES + _V3_CHANGES + _V4_CHANGES + _V5_CHANGES + _V6_CHANGES + _V7_CHANGES
                                   + f"PRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            elif version == 2 and set(_V3_TABLES) <= tables:
                conn.executescript("BEGIN IMMEDIATE;\n" + _V3_CHANGES + _V4_CHANGES + _V5_CHANGES + _V6_CHANGES + _V7_CHANGES
                                   + f"PRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            elif version == 3 and set(_V3_TABLES) <= tables:
                conn.executescript("BEGIN IMMEDIATE;\n" + _V4_CHANGES + _V5_CHANGES + _V6_CHANGES + _V7_CHANGES
                                   + f"PRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            elif version == 4 and set(_V4_TABLES) <= tables:
                conn.executescript("BEGIN IMMEDIATE;\n" + _V5_CHANGES + _V6_CHANGES + _V7_CHANGES + f"PRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            elif version == 5 and set(_V6_TABLES) <= tables:
                conn.executescript("BEGIN IMMEDIATE;\n" + _V6_CHANGES + _V7_CHANGES + f"PRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            elif version == 6 and set(_V6_TABLES) <= tables:
                conn.executescript("BEGIN IMMEDIATE;\n" + _V7_CHANGES + f"PRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            elif version != SCHEMA_VERSION or not set(_TABLES) <= tables:
                raise OutreachStoreError(f"This file is not a Solwise outreach store (version {version}). It was not changed.")
            if "do_not_email" not in tables:
                conn.create_function("code_of", 2, _code, deterministic=True)
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'do_not_email'").fetchone() is None:   # another worker may be first
                    for statement in _KEPT.strip().split(";\n"):
                        if statement.strip():
                            conn.execute(statement)
                conn.execute("COMMIT")

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    # ------------------------------------------------------------------ sender
    def sender(self, owner_id: str) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = _row(conn.execute("SELECT * FROM sender_profiles WHERE owner_id = ?", (_owner(owner_id),)).fetchone())
        if row:
            row["facts"], row["alternatives"] = json.loads(row["facts"]), json.loads(row["alternatives"])
            row["profile"] = json.loads(row.get("profile") or "{}")
        return row

    def save_profile(self, owner_id: str, *, website: str, profile: dict[str, Any], business_name: str,
                     facts: list[dict[str, Any]]) -> None:
        """Refresh only unsaved website suggestions. Profile facts keep their IDs and approval decisions."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT business_name, facts FROM sender_profiles WHERE owner_id = ?", (owner,)).fetchone()
            previous = json.loads(row["facts"]) if row else []
            kept = [f for f in previous if not f.get("suggested")]
            known = {f["text"].strip().casefold() for f in kept}
            last = max((int(f["id"][1:]) for f in kept if str(f.get("id", "")).startswith("S")
                        and f["id"][1:].isdigit()), default=0)
            for candidate in facts:
                if len(kept) >= MAX_SENDER_FACTS:
                    break
                key = candidate["text"].strip().casefold()
                if key and key not in known:
                    last += 1
                    kept.append({**candidate, "id": f"S{last}", "approved": False, "suggested": True})
                    known.add(key)
            facts = kept
            profile = {**profile, "confirmed": False}   # the AI's picks become defaults only after the user presses Save
            if row is None:
                conn.execute("INSERT INTO sender_profiles (owner_id, business_name, facts, website, profile, updated_at) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (owner, business_name, json.dumps(facts), website, json.dumps(profile),
                                                           self._clock()))
            else:
                conn.execute("UPDATE sender_profiles SET business_name = ?, facts = ?, website = ?, profile = ?, updated_at = ? "
                             "WHERE owner_id = ?", (row["business_name"] or business_name, json.dumps(facts), website,
                                                    json.dumps(profile), self._clock(), owner))
            conn.execute("COMMIT")

    def save_sender(self, owner_id: str, *, business_name: str, sender_name: str, postal_address: str, reply_to: str,
                    facts: list[dict[str, Any]], alternatives: dict[str, str]) -> None:
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._recheck_accepted(conn, _owner(owner_id), facts)
            conn.execute(
                "INSERT INTO sender_profiles (owner_id, business_name, sender_name, postal_address, reply_to, facts, alternatives, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(owner_id) DO UPDATE SET business_name = excluded.business_name, "
                "sender_name = excluded.sender_name, postal_address = excluded.postal_address, reply_to = excluded.reply_to, "
                "facts = excluded.facts, alternatives = excluded.alternatives, updated_at = excluded.updated_at",
                (_owner(owner_id), business_name, sender_name, postal_address, reply_to, json.dumps(facts), json.dumps(alternatives),
                 self._clock()))
            conn.execute("COMMIT")

    def save_website(self, owner_id: str, website: str) -> None:
        """2026-12-19 (business profiles): the owner's own website, the one place it is kept. Every other sender field
        stays as it was; an owner with no sender details yet gets an empty record holding it."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM sender_profiles WHERE owner_id = ?", (owner,)).fetchone() is None:
                conn.execute("INSERT INTO sender_profiles (owner_id, business_name, facts, website, profile, updated_at) "
                             "VALUES (?, '', '[]', ?, '{}', ?)", (owner, website, self._clock()))
            else:
                conn.execute("UPDATE sender_profiles SET website = ?, updated_at = ? WHERE owner_id = ?",
                             (website, self._clock(), owner))
            conn.execute("COMMIT")

    def edit_sender_facts(self, owner_id: str, change: Any) -> list[dict[str, Any]] | None:
        """Read, change and save the sender's facts in one transaction (2026-12-18, résumé reader), so two presses
        never lose each other's fact. ``change`` gets the saved list and returns the list to keep. None (nothing
        changed) when the owner has no sender details yet; every other sender field is left as it was."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT facts FROM sender_profiles WHERE owner_id = ?", (owner,)).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            facts = change(json.loads(row[0] or "[]"))
            self._recheck_accepted(conn, owner, facts)
            conn.execute("UPDATE sender_profiles SET facts = ?, updated_at = ? WHERE owner_id = ?",
                         (json.dumps(facts), self._clock(), owner))
            conn.execute("COMMIT")
        return facts

    def confirm_profile(self, owner_id: str) -> None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT profile FROM sender_profiles WHERE owner_id = ?", (owner,)).fetchone()
            if row is not None and row["profile"] not in ("", "{}"):
                conn.execute("UPDATE sender_profiles SET profile = ? WHERE owner_id = ?",
                             (json.dumps({**json.loads(row["profile"]), "confirmed": True}), owner))
            conn.execute("COMMIT")

    # ------------------------------------------------------------------ runs
    def create_run(self, owner_id: str, inputs: RunInputs, *, again_of: int = 0, status: str = "running",
                   check: Callable[[sqlite3.Connection, int], None] | None = None) -> int:
        """A new run. Only a ``running`` run is refused while another is in progress. ``check`` (2026-12-17) runs in
        the same transaction after the insert; when it raises, nothing is saved."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if status == "running" and conn.execute("SELECT 1 FROM runs WHERE owner_id = ? AND status = 'running'",
                                                    (owner,)).fetchone():
                conn.execute("ROLLBACK")
                raise RunActive("A run is already in progress.")
            try:
                cur = conn.execute("INSERT INTO runs (owner_id, inputs, status, created_at, again_of) VALUES (?, ?, ?, ?, ?)",
                                   (owner, json.dumps(inputs.as_dict()), status, self._clock(), int(again_of or 0)))
                if check is not None:
                    check(conn, int(cur.lastrowid))
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
            return int(cur.lastrowid)

    def _run_dict(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        out = _row(row)
        if out:
            out["inputs"] = json.loads(out["inputs"])
        return out

    def run(self, owner_id: str, run_id: int) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            return self._run_dict(conn.execute("SELECT * FROM runs WHERE owner_id = ? AND id = ?", (_owner(owner_id), run_id)).fetchone())

    def runs(self, owner_id: str) -> list[dict[str, Any]]:
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT * FROM runs WHERE owner_id = ? ORDER BY id DESC LIMIT 50", (_owner(owner_id),)).fetchall()
        return [self._run_dict(r) for r in rows]  # type: ignore[misc]

    def reserve_run_spend(self, owner_id: str, run_id: int, amount: int, budget: int) -> bool:
        """2026-12-14 (owner): take ``amount`` from a paid search's approved budget in one atomic step, or refuse when
        less is left. Two actions at once (or a bulk Write them again) can never both spend the same remainder."""
        with closing(self._open()) as conn:
            cur = conn.execute("UPDATE runs SET cost_micro = cost_micro + ? WHERE owner_id = ? AND id = ? "
                               "AND cost_micro + ? <= ?", (int(amount), _owner(owner_id), run_id, int(amount), int(budget)))
            return cur.rowcount == 1

    def adjust_run_spend(self, owner_id: str, run_id: int, delta: int) -> None:
        """Settle a reservation: give back what a call did not cost (``delta`` below zero) or add what it did."""
        with closing(self._open()) as conn:
            conn.execute("UPDATE runs SET cost_micro = MAX(0, cost_micro + ?) WHERE owner_id = ? AND id = ?",
                         (int(delta), _owner(owner_id), run_id))

    def update_run(self, owner_id: str, run_id: int, **fields: Any) -> None:
        allowed = {"status", "message", "found", "qualified", "held", "skipped", "drafted", "cost_micro"}
        if not fields or not set(fields) <= allowed:
            raise ValueError("Unknown run field.")
        if fields.get("status") not in (None, "running"):
            fields["finished_at"] = self._clock()
        sets = ", ".join(f"{k} = ?" for k in fields)
        with closing(self._open()) as conn:
            conn.execute(f"UPDATE runs SET {sets} WHERE owner_id = ? AND id = ?", (*fields.values(), _owner(owner_id), run_id))

    def mark_interrupted(self) -> int:
        """At startup: a run still marked running was cut off by a restart. Its drafts are kept."""
        with closing(self._open()) as conn:
            return conn.execute("UPDATE runs SET status = 'interrupted', finished_at = ?, message = 'The server restarted during "
                                "this run. The drafts made so far are kept.' WHERE status = 'running'", (self._clock(),)).rowcount

    def _delete_runs(self, conn: sqlite3.Connection, owner: str, run_ids: list[int]) -> None:
        """Remove runs with their prospects, evidence and drafts. Sends and suppressions stay (no second email, opt-outs kept)."""
        for rid in run_ids:
            pids = [r[0] for r in conn.execute("SELECT id FROM prospects WHERE owner_id = ? AND run_id = ?", (owner, rid))]
            conn.executemany("DELETE FROM evidence WHERE owner_id = ? AND prospect_id = ?", [(owner, p) for p in pids])
            conn.execute("DELETE FROM followups WHERE owner_id = ? AND draft_id IN (SELECT id FROM drafts WHERE owner_id = ? AND "
                         "run_id = ?)", (owner, owner, rid))   # review 1: never left behind for a reused draft id
            conn.execute("DELETE FROM drafts WHERE owner_id = ? AND run_id = ?", (owner, rid))
            conn.execute("DELETE FROM prospects WHERE owner_id = ? AND run_id = ?", (owner, rid))
            conn.execute("DELETE FROM runs WHERE owner_id = ? AND id = ?", (owner, rid))
            conn.execute("DELETE FROM run_events WHERE owner_id = ? AND run_id = ?", (owner, rid))

    @staticmethod
    def _unresolved(conn: sqlite3.Connection, owner: str, run_id: int) -> bool:
        """A draft whose send is in flight or uncertain keeps its search, so the user can still answer for it."""
        return conn.execute("SELECT 1 FROM drafts WHERE owner_id = ? AND run_id = ? AND status IN ('submitting', 'uncertain')",
                            (owner, run_id)).fetchone() is not None or conn.execute(
            "SELECT 1 FROM followups f JOIN drafts d ON d.id = f.draft_id AND d.owner_id = f.owner_id WHERE f.owner_id = ? AND "
            "d.run_id = ? AND f.status IN ('submitting', 'uncertain')", (owner, run_id)).fetchone() is not None

    def delete_run(self, owner_id: str, run_id: int) -> bool:
        """False when the run is not this owner's or is still running."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT status FROM runs WHERE owner_id = ? AND id = ?", (owner, run_id)).fetchone()
            if row is None or row["status"] == "running" or self._unresolved(conn, owner, run_id):
                conn.execute("ROLLBACK")
                return False
            self._delete_runs(conn, owner, [run_id])
            conn.execute("COMMIT")
            return True

    def delete_all_runs(self, owner_id: str) -> int:
        """Every finished run of this owner; a run still in progress is left alone. Returns how many were deleted."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            ids = [r[0] for r in conn.execute("SELECT id FROM runs WHERE owner_id = ? AND status != 'running'", (owner,))
                   if not self._unresolved(conn, owner, r[0])]
            self._delete_runs(conn, owner, ids)
            conn.execute("COMMIT")
            return len(ids)

    # ------------------------------------------------------------------ live events
    def add_event(self, owner_id: str, run_id: int, kind: str, text: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("INSERT INTO run_events (owner_id, run_id, kind, text, created_at) VALUES (?, ?, ?, ?, ?)",
                         (_owner(owner_id), run_id, kind[:20], " ".join(str(text).split())[:600], self._clock()))

    def events(self, owner_id: str, run_id: int, after: int = 0, limit: int = 300) -> list[dict[str, Any]]:
        with closing(self._open()) as conn:
            return [dict(r) for r in conn.execute("SELECT seq, kind, text, created_at FROM run_events WHERE owner_id = ? AND "
                                                  "run_id = ? AND seq > ? ORDER BY seq LIMIT ?",
                                                  (_owner(owner_id), run_id, after, limit))]

    def release_submitting(self) -> int:
        """At startup: a draft left 'submitting' by a restart mid Send may or may not have gone out: mark it uncertain."""
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            n = conn.execute("UPDATE drafts SET status = 'uncertain', updated_at = ? WHERE status = 'submitting'",
                             (self._clock(),)).rowcount
            conn.execute("UPDATE sends SET status = 'uncertain' WHERE status = 'submitting'")
            conn.execute("UPDATE followups SET status = 'uncertain', note = 'The server restarted while it was sending' "
                         "WHERE status = 'submitting'")   # review 5
            conn.execute("COMMIT")
            return n

    # ------------------------------------------------------------------ prospects
    def add_prospect(self, owner_id: str, run_id: int, organization: str, domain: str, website: str, source: str,
                     d: Decision, *, check: Callable[[sqlite3.Connection, int], None] | None = None) -> int | None:
        """None when this owner already has a prospect with the same published email. ``check`` (2026-12-17) runs in the
        same transaction after the prospect and its evidence are inserted; when it raises, nothing is saved."""
        owner, now = _owner(owner_id), self._clock()
        email = d.contact_email.lower() if d.contact_email else None
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute(
                    "INSERT INTO prospects (owner_id, run_id, organization, domain, website, source, decision, reason, next_action, "
                    "demand_level, site_city, site_zip, contact_name, role, contact_email, email_status, created_at, fit_score, "
                    "fit_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (owner, run_id, organization, domain, website, source, d.decision, d.reason, d.next_action or "",
                     d.demand_level or "", d.site_city or "", d.site_zip or "", d.contact_name or "", d.role or "", email,
                     (d.email_status or "") if email else "", now, d.fit_score, d.fit_reason or ""))
            except sqlite3.IntegrityError:
                conn.execute("ROLLBACK")
                return None
            pid = int(cur.lastrowid)
            try:
                for e in d.evidence:
                    conn.execute("INSERT INTO evidence (owner_id, prospect_id, evidence_id, kind, url, excerpt, retrieved_at, "
                                 "data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                 (owner, pid, e.evidence_id, e.kind, e.url, e.excerpt, e.retrieved_at, json.dumps(e.data)))
                if check is not None:
                    check(conn, pid)
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
            return pid

    def known_call_lead(self, owner_id: str, organization: str) -> bool:
        """A call lead (no email) for the same business name in an earlier run (2026-11-25): not listed twice."""
        from gambit.outreach.sources import name_key
        key = name_key(organization)
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT organization FROM prospects WHERE owner_id = ? AND contact_email IS NULL "
                                "AND next_action = 'Call them'", (_owner(owner_id),)).fetchall()
        return any(name_key(r[0]) == key for r in rows)

    def _evidence(self, conn: sqlite3.Connection, owner: str, pid: int) -> list[dict[str, Any]]:
        rows = conn.execute("SELECT evidence_id, kind, url, excerpt, retrieved_at, data FROM evidence WHERE owner_id = ? AND "
                            "prospect_id = ? ORDER BY evidence_id", (owner, pid)).fetchall()
        return [{**dict(r), "data": json.loads(r["data"])} for r in rows]

    def prospect(self, owner_id: str, prospect_id: int) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            row = _row(conn.execute("SELECT * FROM prospects WHERE owner_id = ? AND id = ?", (owner, prospect_id)).fetchone())
            if row:
                row["evidence"] = self._evidence(conn, owner, prospect_id)
                row["details"] = _details(row.get("details"))
                row["reason"] = shown_reason(row.get("reason") or "")
        return row

    def set_stage(self, owner_id: str, prospect_id: int, stage: str) -> bool:
        """Stage 4: the stage the member chose for a lead ("": none, so it is worked out). False when it is not this
        owner's prospect."""
        from gambit.outreach.pipeline import LABEL
        if stage and stage not in LABEL:
            raise ValueError("Unknown stage.")
        with closing(self._open()) as conn:
            return conn.execute("UPDATE prospects SET stage = ? WHERE owner_id = ? AND id = ?",
                                (stage, _owner(owner_id), prospect_id)).rowcount == 1

    def known_businesses(self, owner_id: str, before_run: int) -> tuple[set[str], set[str]]:
        """Stage 4 Run again: the websites (domains) every earlier search of this owner found, and the names (``name_key``)
        earlier runs of the same search found (review I1, M4: a common name in another city is a different business, and
        the search's "already found" list stays about this place)."""
        from gambit.outreach.sources import name_key
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            domains = {r[0] for r in conn.execute("SELECT domain FROM prospects WHERE owner_id = ? AND run_id < ? AND "
                                                  "domain != ''", (owner, before_run))}
            names = {name_key(r[0]) for r in conn.execute(
                "SELECT p.organization FROM prospects p JOIN runs r ON r.id = p.run_id AND r.owner_id = p.owner_id "
                "WHERE p.owner_id = ? AND p.run_id < ? AND r.inputs = (SELECT inputs FROM runs WHERE owner_id = ? AND "
                "id = ?)", (owner, before_run, owner, before_run)) if r[0]}
        return names, domains

    def leads_since(self, owner_ids: list[str], since: str) -> int:
        """Businesses found (saved, not skipped) since ``since`` (ISO date) by these accounts: the plan's monthly leads."""
        owners = [_owner(o) for o in owner_ids if o]
        if not owners:
            return 0
        with closing(self._open()) as conn:
            marks = ",".join("?" * len(owners))
            return int(conn.execute(f"SELECT COUNT(*) FROM prospects WHERE owner_id IN ({marks}) AND created_at >= ? "
                                    "AND decision != 'skipped'", (*owners, since)).fetchone()[0])

    def research_spend_since(self, owner_ids: list[str], since: str) -> int:
        """Paid research spent (micro dollars) on searches these accounts started since ``since`` (ISO date): the plan's
        monthly paid research allowance (2026-12-21). Free searches spend nothing, so they never count."""
        owners = [_owner(o) for o in owner_ids if o]
        if not owners:
            return 0
        with closing(self._open()) as conn:
            marks = ",".join("?" * len(owners))
            return int(conn.execute(f"SELECT COALESCE(SUM(cost_micro), 0) FROM runs WHERE owner_id IN ({marks}) "
                                    "AND created_at >= ?", (*owners, since)).fetchone()[0])

    def prospects(self, owner_id: str, run_id: int) -> list[dict[str, Any]]:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM prospects WHERE owner_id = ? AND run_id = ? ORDER BY id",
                                                   (owner, run_id))]
            for r in rows:
                r["evidence"] = self._evidence(conn, owner, r["id"])
                r["details"] = _details(r.get("details"))
                r["reason"] = shown_reason(r.get("reason") or "")
        return rows

    def leads(self, owner_id: str, *, in_hand: bool = False) -> list[dict[str, Any]]:
        """2026-12-22 (Your leads): every business this owner's searches found and did not skip, across all searches,
        each with its email (``draft``), its earliest open follow up (``follow``), its open call list entry (``call``) and
        its search's settings (``inputs``). Read only, a fixed number of queries whatever the count; evidence holds only
        the kinds a lead's reason can come from (``cards.reason``). ``in_hand``: only leads something could be waiting
        on, and only the columns that decide it (no evidence, no search settings, two keys of ``details``): Home and Find
        buyers count from these on every visit."""
        owner = _owner(owner_id)
        only = (" AND (stage = 'replied' OR id IN (SELECT prospect_id FROM drafts WHERE owner_id = :o AND status NOT IN "
                "('rejected', 'sent')) OR id IN (SELECT d.prospect_id FROM followups f JOIN drafts d ON d.id = f.draft_id AND "
                "d.owner_id = f.owner_id WHERE f.owner_id = :o AND f.status IN ('waiting', 'submitting', 'uncertain')) OR id IN "
                "(SELECT prospect_id FROM call_queue WHERE owner_id = :o AND status = 'open'))") if in_hand else ""
        columns = ("id, run_id, organization, contact_email, decision, stage, json_object('lead', json_extract(details, '$.lead'), "
                   "'client_id', json_extract(details, '$.client_id')) AS details") if in_hand else "*"
        with closing(self._open()) as conn:
            rows = [dict(r) for r in conn.execute(
                f"SELECT {columns} FROM prospects WHERE owner_id = :o AND decision != 'skipped'{only} ORDER BY id DESC", {"o": owner})]
            drafts = {r["prospect_id"]: dict(r) for r in conn.execute(
                "SELECT id, prospect_id, status, updated_at, call_opener FROM drafts WHERE owner_id = ? ORDER BY id", (owner,))}
            follows: dict[int, dict[str, Any]] = {}
            for r in conn.execute("SELECT f.*, d.prospect_id FROM followups f JOIN drafts d ON d.id = f.draft_id AND "
                                  "d.owner_id = f.owner_id WHERE f.owner_id = ? AND f.status IN ('waiting', 'submitting', "
                                  "'uncertain') ORDER BY f.step", (owner,)):
                follows.setdefault(r["prospect_id"], dict(r))
            queue = {r["prospect_id"]: dict(r) for r in conn.execute(
                "SELECT q.*, (SELECT note FROM call_events e WHERE e.owner_id = q.owner_id AND e.queue_id = q.id AND e.note != '' "
                "ORDER BY e.id DESC LIMIT 1) AS last_note FROM call_queue q WHERE q.owner_id = ? AND q.status = 'open'", (owner,))}
            evidence: dict[int, list[dict[str, Any]]] = {}
            for r in conn.execute("SELECT prospect_id, kind, url, excerpt FROM evidence WHERE owner_id = ? AND kind IN "
                                  "('vendor_page', 'fit') ORDER BY prospect_id, evidence_id", (owner,)) if not in_hand else ():
                evidence.setdefault(r["prospect_id"], []).append(dict(r))
            inputs = {} if in_hand else {r["id"]: json.loads(r["inputs"]) for r in conn.execute(
                "SELECT id, inputs FROM runs WHERE owner_id = ?", (owner,))}
            closed = self._closed(conn, owner, {r["contact_email"] for r in rows if r["contact_email"]})
        for r in rows:
            r["details"] = _details(r.get("details"))
            r["evidence"] = evidence.get(r["id"], [])
            r["draft"], r["follow"], r["call"] = drafts.get(r["id"]), follows.get(r["id"]), queue.get(r["id"])
            if r["call"] and r["call"]["organization"] != r["organization"][:200]:
                r["call"] = None   # deleting a search frees its ids but keeps the call list: another business's entry
            r["inputs"] = inputs.get(r["run_id"], {})
            r["blocked"] = bool(r["contact_email"]) and r["contact_email"] in closed
        return rows

    def lead_history(self, owner_id: str, prospect_id: int) -> dict[str, Any]:
        """2026-12-22 (a lead's page): what already happened with one lead: its send, every follow up, its open call list
        entry and each logged call, oldest first. Read only. Sends and call list entries outlive a deleted search, whose ids
        are then used again, so each is matched to this lead's own address or name as well."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            send = _row(conn.execute("SELECT s.* FROM sends s JOIN drafts d ON d.id = s.draft_id AND d.owner_id = s.owner_id "
                                     "JOIN prospects p ON p.id = d.prospect_id AND p.owner_id = d.owner_id AND p.contact_email = s.recipient "
                                     "WHERE s.owner_id = ? AND d.prospect_id = ? AND d.status IN ('sent', 'submitting', "
                                     "'uncertain') ORDER BY s.created_at DESC LIMIT 1",
                                     (owner, prospect_id)).fetchone())
            follows = [dict(r) for r in conn.execute(
                "SELECT f.* FROM followups f JOIN drafts d ON d.id = f.draft_id AND d.owner_id = f.owner_id WHERE "
                "f.owner_id = ? AND d.prospect_id = ? ORDER BY f.step", (owner, prospect_id))]
            entry = _row(conn.execute("SELECT q.* FROM call_queue q JOIN prospects p ON p.id = q.prospect_id AND p.owner_id = "
                                      "q.owner_id AND substr(p.organization, 1, 200) = q.organization WHERE q.owner_id = ? "
                                      "AND q.prospect_id = ?", (owner, prospect_id)).fetchone())
            calls = [dict(r) for r in conn.execute("SELECT outcome, note, callback_at, at FROM call_events WHERE owner_id = ? "
                                                   "AND queue_id = ? ORDER BY id", (owner, entry["id"]))] if entry else []
        return {"send": send, "follows": follows, "call": entry, "calls": calls}

    def set_prospect_details(self, owner_id: str, prospect_id: int, details_json: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("UPDATE prospects SET details = ? WHERE owner_id = ? AND id = ?",
                         (details_json, _owner(owner_id), prospect_id))

    def save_contact_research(self, owner_id: str, prospect_id: int, research: dict[str, Any],
                              website: str | None = None) -> bool:
        """Only update this review panel. A concurrent edit to the lead must survive. ``website`` (review, 2026-12-19):
        save only while the lead still uses the website that was read; False when it changed meanwhile."""
        value = json.dumps({**research, "checked_at": self._clock()})
        same = "" if website is None else " AND COALESCE(website, '') = ?"
        with closing(self._open()) as conn:
            cur = conn.execute("UPDATE prospects SET details = json_set(details, '$.contact_research', json(?)) "
                               "WHERE owner_id = ? AND id = ? AND decision != 'skipped'" + same,
                               (value, _owner(owner_id), prospect_id) + (() if website is None else (website or "",)))
            return cur.rowcount > 0

    def save_website_research(self, owner_id: str, prospect_id: int, research: dict[str, Any]) -> None:
        """2026-12-19: a website finding beside the lead. The lead's own website is not changed here."""
        value = json.dumps({**research, "checked_at": research.get("checked_at") or self._clock()})
        with closing(self._open()) as conn:
            conn.execute("UPDATE prospects SET details = json_set(details, '$.website_research', json(?)) "
                         "WHERE owner_id = ? AND id = ? AND decision != 'skipped'",
                         (value, _owner(owner_id), prospect_id))

    def set_prospect_website(self, owner_id: str, prospect_id: int, website: str, domain: str,
                             research: dict[str, Any]) -> bool:
        """2026-12-19: the website a lead is read from, changed only on the user's press (Use this website, Correct
        website, Restore). The listing's own website stays in ``website_research.listing_website``; earlier contact
        research is marked as coming from the previous website. Recipient, drafts and status are not touched."""
        value = json.dumps({**research, "changed_at": self._clock()})
        with closing(self._open()) as conn:
            cur = conn.execute(
                "UPDATE prospects SET website = ?, domain = ?, details = json_set("
                "CASE WHEN json_type(details, '$.contact_research') = 'object' "
                "THEN json_set(details, '$.contact_research.stale', json('true')) ELSE details END, "
                "'$.website_research', json(?)) WHERE owner_id = ? AND id = ? AND decision != 'skipped'",
                (website, domain, value, _owner(owner_id), prospect_id))
            return cur.rowcount == 1

    def unavailable_contacts(self, owner_id: str, addresses: set[str]) -> set[str]:
        """Check a whole results page in one connection, including opt-outs since the research."""
        if not addresses:
            return set()
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            return self._closed(conn, owner, addresses) | {r[0] for r in conn.execute(
                "SELECT contact_email FROM prospects WHERE owner_id = ? AND contact_email IN (SELECT value FROM json_each(?))",
                (owner, json.dumps(list(addresses))))}

    def _closed(self, conn: sqlite3.Connection, owner: str, addresses: set[str], scopes: tuple[str, ...] | None = None) -> set[str]:
        """Of these addresses, the ones this business may not write a first email to: opted out, or already emailed, by anyone in it."""
        scopes = scopes or (owner, *self.same_business(owner))
        codes = {_code(s, a): a for a in addresses for s in scopes}
        held = {codes[r[0]] for r in conn.execute("SELECT code FROM do_not_email WHERE code IN (SELECT value FROM json_each(?))", (json.dumps(list(codes)),))}
        return held | {r[0] for r in conn.execute(
            "WITH candidates(email) AS (SELECT value FROM json_each(:a)), senders(id) AS (SELECT value FROM json_each(:s)) "
            "SELECT email FROM suppressions WHERE owner_id IN senders AND email IN candidates UNION SELECT recipient FROM sends WHERE "
            "owner_id IN senders AND recipient IN candidates AND status IN ('sent', 'uncertain', 'submitting')",
            {"a": json.dumps(list(addresses)), "s": json.dumps(list(scopes))})}

    def _keep(self, conn: sqlite3.Connection, scopes: tuple[str, ...], email: str, kind: str) -> None:
        """``scopes``: the sender first, then who else sends for the business. They are asked for before the transaction opens, because
        asking may itself write (``cover``)."""
        for scope in (scopes[0], *(s for s in scopes[1:] if s.startswith("agency:"))):
            conn.execute("INSERT OR IGNORE INTO do_not_email (code, kind, created_at) VALUES (?, ?, ?)", (_code(scope, email), kind, self._clock()))

    def set_recipient(self, owner_id: str, prospect_id: int, email: str) -> bool:
        """2026-11-26: the address the user typed for a lead with none (checked by the caller). False when this owner
        already has a prospect with that address."""
        try:
            with closing(self._open()) as conn:
                return conn.execute("UPDATE prospects SET contact_email = ?, email_status = 'published' WHERE owner_id = ? "
                                    "AND id = ?", (email.strip().lower(), _owner(owner_id), prospect_id)).rowcount == 1
        except sqlite3.IntegrityError:
            return False

    def places_used(self, owner_id: str, day: str) -> int:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT count FROM places_usage WHERE owner_id = ? AND day = ?", (_owner(owner_id), day)).fetchone()
        return int(row[0]) if row else 0

    def places_used_total(self, day: str) -> int:
        """Google listings requests made today by every owner together (the server-wide daily ceiling)."""
        with closing(self._open()) as conn:
            row = conn.execute("SELECT COALESCE(SUM(count), 0) FROM places_usage WHERE day = ?", (day,)).fetchone()
        return int(row[0])

    def count_places(self, owner_id: str, day: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("INSERT INTO places_usage (owner_id, day, count) VALUES (?, ?, 1) ON CONFLICT(owner_id, day) "
                         "DO UPDATE SET count = count + 1", (_owner(owner_id), day))

    def has_contact(self, owner_id: str, email: str) -> bool:
        """This owner already has a prospect with this published address (from any search)."""
        with closing(self._open()) as conn:
            return conn.execute("SELECT 1 FROM prospects WHERE owner_id = ? AND contact_email = ?",
                                (_owner(owner_id), email.strip().lower())).fetchone() is not None

    def set_prospect_decision(self, owner_id: str, prospect_id: int, decision: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("UPDATE prospects SET decision = ? WHERE owner_id = ? AND id = ?", (decision, _owner(owner_id), prospect_id))

    # ------------------------------------------------------------------ drafts
    def add_draft(self, owner_id: str, run_id: int, prospect_id: int, subject: str, body: str, facts_used: list[str],
                  status: str, problems: list[str], call_opener: str = "", text_message: str = "",
                  followup_1: str = "", followup_2: str = "",
                  check: Callable[[sqlite3.Connection, int], None] | None = None) -> int:
        """``check`` (2026-12-17) runs in the same transaction after the insert; when it raises, nothing is saved."""
        now = self._clock()
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute("INSERT INTO drafts (owner_id, run_id, prospect_id, subject, body, facts_used, status, "
                                   "problems, created_at, updated_at, call_opener, text_message, followup_1, followup_2) "
                                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                   (_owner(owner_id), run_id, prospect_id, subject, body, json.dumps(facts_used), status,
                                    json.dumps(problems), now, now, call_opener, text_message, followup_1, followup_2))
                if check is not None:
                    check(conn, int(cur.lastrowid))
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
            return int(cur.lastrowid)

    _DRAFT_SELECT = ("SELECT d.*, p.organization, p.domain, p.website, p.source, p.contact_name, p.role, p.contact_email, "
                     "p.email_status, p.site_city, p.site_zip, p.demand_level, p.decision AS prospect_decision, p.reason "
                     "FROM drafts d JOIN prospects p ON p.id = d.prospect_id AND p.owner_id = d.owner_id ")

    def _draft_dict(self, conn: sqlite3.Connection, owner: str, row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        out["facts_used"], out["problems"] = json.loads(out["facts_used"]), json.loads(out["problems"])
        out["evidence"] = self._evidence(conn, owner, out["prospect_id"])
        out["reason"] = shown_reason(out.get("reason") or "")   # 2026-12-12: a saved "asking for providers" reads as a fit
        return out

    def draft(self, owner_id: str, draft_id: int) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            row = conn.execute(self._DRAFT_SELECT + "WHERE d.owner_id = ? AND d.id = ?", (owner, draft_id)).fetchone()
            return self._draft_dict(conn, owner, row) if row else None

    def drafts(self, owner_id: str, run_id: int) -> list[dict[str, Any]]:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            rows = conn.execute(self._DRAFT_SELECT + "WHERE d.owner_id = ? AND d.run_id = ? ORDER BY d.id", (owner, run_id)).fetchall()
            return [self._draft_dict(conn, owner, r) for r in rows]

    def _recheck_accepted(self, conn: sqlite3.Connection, owner: str, facts: list[dict[str, Any]]) -> None:
        """An accepted email that rests on a fact the person has since changed or taken out waits for them to read it again."""
        row = conn.execute("SELECT facts FROM sender_profiles WHERE owner_id = ?", (owner,)).fetchone()
        now = {str(f.get("text") or "").strip().casefold() for f in facts if f.get("approved")}
        gone = {str(f.get("id")) for f in (json.loads(row["facts"]) if row else []) if f.get("approved") and str(f.get("text") or "").strip().casefold() not in now}
        for r in conn.execute("SELECT id, facts_used FROM drafts WHERE owner_id = ? AND status = 'accepted'", (owner,)).fetchall() if gone else ():
            if gone & {str(x) for x in json.loads(r["facts_used"] or "[]")}:
                conn.execute("UPDATE drafts SET status = 'held', problems = ?, updated_at = ? WHERE owner_id = ? AND id = ?",
                             (json.dumps(["You changed a fact about you that this email uses. Read it again before you accept it."]), self._clock(), owner, r["id"]))

    def set_draft(self, owner_id: str, draft_id: int, *, status: str, subject: str | None = None, body: str | None = None,
                  problems: list[str] | None = None, edited: bool | None = None, facts_used: list[str] | None = None,
                  call_opener: str | None = None, text_message: str | None = None, instruction: str | None = None,
                  followup_1: str | None = None, followup_2: str | None = None) -> None:
        if status not in DRAFT_STATUSES:
            raise ValueError("Unknown draft status.")
        fields: dict[str, Any] = {"status": status, "updated_at": self._clock()}
        for key, value in (("call_opener", call_opener), ("text_message", text_message), ("instruction", instruction),
                           ("followup_1", followup_1), ("followup_2", followup_2)):
            if value is not None:
                fields[key] = value
        if subject is not None:
            fields["subject"] = subject
        if body is not None:
            fields["body"] = body
        if problems is not None:
            fields["problems"] = json.dumps(problems)
        if edited is not None:
            fields["edited"] = int(edited)
        if facts_used is not None:
            fields["facts_used"] = json.dumps(facts_used)
        sets = ", ".join(f"{k} = ?" for k in fields)
        with closing(self._open()) as conn:
            conn.execute(f"UPDATE drafts SET {sets} WHERE owner_id = ? AND id = ? AND status NOT IN ('sent', 'submitting')",
                         (*fields.values(), _owner(owner_id), draft_id))

    # ------------------------------------------------------------------ sending
    def claim_send(self, owner_id: str, draft_id: int, send_key: str) -> bool:
        """Atomically move one accepted draft to submitting and record its unique send key. False if not claimable."""
        owner, now = _owner(owner_id), self._clock()
        scopes = (owner, *self.same_business(owner))
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT d.status, p.contact_email FROM drafts d JOIN prospects p ON p.id = d.prospect_id "
                               "WHERE d.owner_id = ? AND d.id = ?", (owner, draft_id)).fetchone()
            # an opt out, or a colleague's email, that landed after the last check still stops this one (2026-12-23)
            if row is None or row["status"] != "accepted" or not row["contact_email"] or self._closed(conn, owner, {row["contact_email"].lower()}, scopes):
                conn.execute("ROLLBACK")
                return False
            try:
                conn.execute("INSERT INTO sends (owner_id, draft_id, send_key, recipient, created_at) VALUES (?, ?, ?, ?, ?)",
                             (owner, draft_id, send_key, row["contact_email"], now))
            except sqlite3.IntegrityError:
                conn.execute("ROLLBACK")
                return False
            conn.execute("UPDATE drafts SET status = 'submitting', updated_at = ? WHERE owner_id = ? AND id = ?", (now, owner, draft_id))
            conn.execute("COMMIT")
            return True

    def finish_send(self, owner_id: str, draft_id: int, *, status: str, message_id: str | None = None,
                    provider: str | None = None) -> None:
        """status: sent | uncertain | failed | accepted (released for another try)."""
        owner, now = _owner(owner_id), self._clock()
        scopes = (owner, *self.same_business(owner))
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE drafts SET status = ?, updated_at = ? WHERE owner_id = ? AND id = ?", (status, now, owner, draft_id))
            to = conn.execute("SELECT recipient FROM sends WHERE owner_id = ? AND draft_id = ?", (owner, draft_id)).fetchone()
            if to and status in ("sent", "uncertain"):
                self._keep(conn, scopes, to[0], "emailed")
            if status in ("failed", "accepted"):
                for scope in scopes if to else ():   # it did not go out, so it may be tried again
                    conn.execute("DELETE FROM do_not_email WHERE code = ? AND kind = 'emailed'", (_code(scope, to[0]),))
                conn.execute("DELETE FROM sends WHERE owner_id = ? AND draft_id = ?", (owner, draft_id))
            else:
                conn.execute("UPDATE sends SET status = ?, message_id = COALESCE(?, message_id), provider = COALESCE(?, provider), "
                             "finished_at = ? WHERE owner_id = ? AND draft_id = ?", (status, message_id, provider, now, owner, draft_id))
            if status == "sent":   # 2026-11-26: the follow ups written with it are due on day 3 and day 7
                started = conn.execute("SELECT created_at FROM sends WHERE owner_id = ? AND draft_id = ?", (owner, draft_id)).fetchone()
                self._schedule(conn, owner, draft_id, started[0] if started and started[0] else now)   # review 8
            conn.execute("COMMIT")

    FOLLOW_DAYS = (3, 7)

    def _schedule(self, conn: sqlite3.Connection, owner: str, draft_id: int, now: str) -> None:
        from datetime import datetime, timedelta
        row = conn.execute("SELECT followup_1, followup_2 FROM drafts WHERE owner_id = ? AND id = ?", (owner, draft_id)).fetchone()
        if row is None:
            return
        start = datetime.fromisoformat(now.replace("Z", "+00:00"))
        for step, (text, days) in enumerate(zip((row[0], row[1]), self.FOLLOW_DAYS), 1):
            if text.strip():
                due = (start + timedelta(days=days)).isoformat()[:19]
                conn.execute("INSERT OR IGNORE INTO followups (owner_id, draft_id, step, due_at, created_at) VALUES (?, ?, ?, ?, ?)",
                             (owner, draft_id, step, due, now))

    def record_thread(self, owner_id: str, draft_id: int, *, thread_id: str, rfc_message_id: str, from_addr: str) -> None:
        """What was really sent for a first email, so its follow ups join that thread (review 6)."""
        with closing(self._open()) as conn:
            conn.execute("UPDATE sends SET thread_id = ?, rfc_message_id = ?, from_addr = ? WHERE owner_id = ? AND draft_id = ?",
                         (thread_id[:200], rfc_message_id[:300], from_addr[:254], _owner(owner_id), draft_id))

    def open_followups(self, owner_id: str) -> list[dict[str, Any]]:
        """Follow ups that may or may not have gone out (review 5): the user answers for each."""
        with closing(self._open()) as conn:
            return [dict(r) for r in conn.execute(
                "SELECT f.id, f.step, f.note, d.prospect_id, p.organization FROM followups f JOIN drafts d ON d.id = f.draft_id AND "
                "d.owner_id = f.owner_id JOIN prospects p ON p.id = d.prospect_id AND p.owner_id = d.owner_id WHERE "
                "f.owner_id = ? AND f.status = 'uncertain' ORDER BY f.id", (_owner(owner_id),))]

    def due_followups(self, owner_id: str, now: str) -> list[dict[str, Any]]:
        """Follow ups due now (first one per draft only: step 2 waits until step 1 is decided), with what Send needs."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            rows = conn.execute(
                "SELECT f.*, d.subject, d.followup_1, d.followup_2, d.run_id, d.prospect_id, p.organization, p.contact_email, "
                "p.contact_name, s.thread_id, s.rfc_message_id, s.from_addr AS first_from FROM followups f JOIN drafts d ON "
                "d.id = f.draft_id AND d.owner_id = f.owner_id JOIN prospects p ON p.id = d.prospect_id AND p.owner_id = d.owner_id "
                "JOIN sends s ON s.owner_id = d.owner_id AND s.draft_id = d.id AND s.status = 'sent' "   # review 1: a first email went
                "WHERE f.owner_id = ? AND f.status = 'waiting' AND d.status = 'sent' AND "
                "f.due_at <= ? AND NOT EXISTS (SELECT 1 FROM followups e WHERE e.owner_id = f.owner_id AND e.draft_id = "
                "f.draft_id AND e.step < f.step AND e.status IN ('waiting', 'submitting', 'uncertain')) ORDER BY f.due_at, f.id",
                (owner, now[:19])).fetchall()
        return [{**dict(r), "text": r["followup_1"] if r["step"] == 1 else r["followup_2"]} for r in rows]

    def followup(self, owner_id: str, followup_id: int) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            return _row(conn.execute("SELECT * FROM followups WHERE owner_id = ? AND id = ?",
                                     (_owner(owner_id), followup_id)).fetchone())

    def claim_followup(self, owner_id: str, followup_id: int) -> bool:
        with closing(self._open()) as conn:
            return conn.execute("UPDATE followups SET status = 'submitting' WHERE owner_id = ? AND id = ? AND status = 'waiting'",
                                (_owner(owner_id), followup_id)).rowcount == 1

    def finish_followup(self, owner_id: str, followup_id: int, status: str, note: str = "") -> None:
        if status not in ("waiting", "sent", "uncertain", "failed", "skipped"):
            raise ValueError("Unknown follow up status.")
        with closing(self._open()) as conn:
            conn.execute("UPDATE followups SET status = ?, note = ?, finished_at = ? WHERE owner_id = ? AND id = ?",
                         (status, note[:200], self._clock(), _owner(owner_id), followup_id))

    def stop_followups(self, owner_id: str, *, draft_id: int | None = None, email: str | None = None, reason: str) -> int:
        """They replied, or unsubscribed: every waiting follow up for that draft (or that address) stops."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            if draft_id is not None:
                return conn.execute("UPDATE followups SET status = 'stopped', note = ?, finished_at = ? WHERE owner_id = ? AND "
                                    "draft_id = ? AND status = 'waiting'",
                                    (reason[:200], self._clock(), owner, draft_id)).rowcount
            return conn.execute("UPDATE followups SET status = 'stopped', note = ? WHERE owner_id = ? AND status = 'waiting' AND "
                                "draft_id IN (SELECT d.id FROM drafts d JOIN prospects p ON p.id = d.prospect_id AND p.owner_id = "
                                "d.owner_id WHERE d.owner_id = ? AND lower(p.contact_email) = ?)",
                                (reason[:200], owner, owner, (email or "").strip().lower())).rowcount

    def send_record(self, owner_id: str, draft_id: int) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            return _row(conn.execute("SELECT * FROM sends WHERE owner_id = ? AND draft_id = ?", (_owner(owner_id), draft_id)).fetchone())

    def contacted(self, owner_id: str, email: str, *, by_me: bool = False) -> bool:
        """Whether this business already emailed the address: this person, or (unless ``by_me``) anyone at their agency."""
        owner = _owner(owner_id)
        scopes = (owner,) if by_me else (owner, *self.same_business(owner))
        with closing(self._open()) as conn:
            return conn.execute("SELECT 1 FROM sends WHERE owner_id IN (SELECT value FROM json_each(?)) AND recipient = ? AND status IN "
                                "('sent', 'uncertain', 'submitting')", (json.dumps(scopes), email.strip().lower())).fetchone() is not None \
                or self._has_code(conn, scopes, email, "emailed")

    @staticmethod
    def _has_code(conn: sqlite3.Connection, scopes: tuple[str, ...], email: str, kind: str) -> bool:
        return conn.execute("SELECT 1 FROM do_not_email WHERE kind = ? AND code IN (SELECT value FROM json_each(?))",
                            (kind, json.dumps([_code(s, email) for s in scopes]))).fetchone() is not None

    def suppress(self, owner_id: str, email: str, reason: str) -> None:
        """An opt out: for this sender, everyone at their agency, and for good (it outlives "Delete all my data")."""
        owner = _owner(owner_id)
        scopes = (owner, *self.same_business(owner))
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT OR IGNORE INTO suppressions (owner_id, email, reason, created_at) VALUES (?, ?, ?, ?)",
                         (owner, email.strip().lower(), reason[:60], self._clock()))
            self._keep(conn, scopes, email, "opted_out")
            conn.execute("COMMIT")
        for sender in (s for s in scopes if not s.startswith("agency:")):
            self.stop_followups(sender, email=email, reason="unsubscribed")   # 2026-11-26: no follow up after an opt out

    def cover(self, people: tuple[str, ...], agencies: tuple[str, ...]) -> None:
        """What these people's own records say of opt outs and first emails, kept for their agency too. It holds when one of them leaves,
        and for what was recorded before the agency was there."""
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            for table, column, kind, extra in (("suppressions", "email", "opted_out", ""), ("sends", "recipient", "emailed", " AND status IN ('sent', 'uncertain')")):
                for (email,) in conn.execute(f"SELECT DISTINCT {column} FROM {table} WHERE owner_id IN (SELECT value FROM json_each(?)){extra}", (json.dumps(people),)).fetchall():
                    for scope in agencies:
                        conn.execute("INSERT OR IGNORE INTO do_not_email (code, kind, created_at) VALUES (?, ?, ?)", (_code(scope, email), kind, self._clock()))
            conn.execute("COMMIT")

    def is_suppressed(self, owner_id: str, email: str) -> bool:
        owner = _owner(owner_id)
        scopes = (owner, *self.same_business(owner))
        with closing(self._open()) as conn:
            return conn.execute("SELECT 1 FROM suppressions WHERE owner_id IN (SELECT value FROM json_each(?)) AND email = ?",
                                (json.dumps(scopes), email.strip().lower())).fetchone() is not None \
                or self._has_code(conn, scopes, email, "opted_out")

    # ------------------------------------------------------------------ call list (2026-12-13, schema 7)
    def _lead_phones(self, conn: sqlite3.Connection, owner: str, prospect_id: int) -> tuple[str, list[str]] | None:
        """(business name, its normalized phone numbers) for one of this owner's prospects, or None."""
        from gambit.outreach.details import normalize_phone

        row = conn.execute("SELECT organization, details FROM prospects WHERE owner_id = ? AND id = ?",
                           (owner, int(prospect_id))).fetchone()
        if row is None:
            return None
        phones = [normalize_phone(str((c or {}).get("value") or "")) for c in _details(row["details"]).get("phones") or []
                  if isinstance(c, dict)]
        return str(row["organization"] or ""), list(dict.fromkeys(p for p in phones if p))

    def call_add(self, owner_id: str, prospect_ids: list[int] | tuple[int, ...]) -> dict[str, int]:
        """Put leads on the call list: one entry per lead, ever (adding again changes nothing). Refused on the server for a
        lead with no usable phone, and for a lead any of whose numbers is on this workspace's Do not call list, whatever
        lead or search that number was marked on. Returns how many were added, already listed, do not call, no phone."""
        owner, now = _owner(owner_id), self._clock()
        out = {"added": 0, "already": 0, "do_not_call": 0, "no_phone": 0}
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            blocked = {r[0] for r in conn.execute("SELECT phone FROM do_not_call WHERE owner_id = ?", (owner,))}
            for pid in dict.fromkeys(int(p) for p in prospect_ids):
                lead = self._lead_phones(conn, owner, pid)
                if lead is None or not lead[1]:
                    out["no_phone"] += 1
                    continue
                name, phones = lead
                if blocked & set(phones):
                    out["do_not_call"] += 1
                    continue
                cur = conn.execute("INSERT OR IGNORE INTO call_queue (owner_id, prospect_id, phone, organization, added_at)"
                                   " VALUES (?, ?, ?, ?, ?)", (owner, pid, phones[0], name[:200], now))
                out["added" if cur.rowcount else "already"] += 1
            conn.execute("COMMIT")
        return out

    def do_not_call(self, owner_id: str, phone: str, reason: str = "") -> bool:
        """Mark a number Do not call for the whole workspace. Every listed lead on that number leaves the list (its history
        is kept). False when the text is not a US phone number."""
        from gambit.outreach.details import normalize_phone

        owner, number = _owner(owner_id), normalize_phone(phone)
        if not number:
            return False
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT OR IGNORE INTO do_not_call (owner_id, phone, reason, created_at) VALUES (?, ?, ?, ?)",
                         (owner, number, reason[:80], self._clock()))
            conn.execute("UPDATE call_queue SET status = 'blocked', callback_at = '' WHERE owner_id = ? AND phone = ?",
                         (owner, number))
            conn.execute("COMMIT")
        return True

    def is_do_not_call(self, owner_id: str, phone: str) -> bool:
        from gambit.outreach.details import normalize_phone

        number = normalize_phone(phone)
        with closing(self._open()) as conn:
            return bool(number) and conn.execute("SELECT 1 FROM do_not_call WHERE owner_id = ? AND phone = ?",
                                                 (_owner(owner_id), number)).fetchone() is not None

    def call_entry(self, owner_id: str, queue_id: int) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            return _row(conn.execute("SELECT * FROM call_queue WHERE owner_id = ? AND id = ?",
                                     (_owner(owner_id), int(queue_id))).fetchone())

    def call_log(self, owner_id: str, queue_id: int, outcome: str, note: str = "", callback_at: str = "") -> bool:
        """One logged call, kept as its own history event. ``callback_at`` (UTC text, or "") becomes the entry's callback;
        a finished outcome closes the entry; "do_not_call" marks its number for the whole workspace. False when the entry
        is not this owner's or is no longer open."""
        from gambit.outreach.calls import CALL_OUTCOMES, FINISHED

        owner = _owner(owner_id)
        if outcome not in CALL_OUTCOMES:
            raise ValueError("Pick what happened on the call.")
        entry = self.call_entry(owner, queue_id)
        if entry is None or entry["status"] != "open":
            return False
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO call_events (owner_id, queue_id, outcome, note, callback_at, at) VALUES (?, ?, ?, ?, ?, ?)",
                         (owner, entry["id"], outcome, note[:500], callback_at, self._clock()))
            conn.execute("UPDATE call_queue SET callback_at = ?, status = ? WHERE owner_id = ? AND id = ?",
                         ("" if outcome in FINISHED else callback_at, "done" if outcome in FINISHED else "open", owner,
                          entry["id"]))
            conn.execute("COMMIT")
        if outcome == "do_not_call":
            self.do_not_call(owner, entry["phone"], "asked on a call")
        return True

    def call_set_callback(self, owner_id: str, queue_id: int, callback_at: str) -> bool:
        """Reschedule (``callback_at`` UTC text) or clear ("") an open entry's callback, noted in its history."""
        owner = _owner(owner_id)
        entry = self.call_entry(owner, queue_id)
        if entry is None or entry["status"] != "open":
            return False
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE call_queue SET callback_at = ? WHERE owner_id = ? AND id = ?", (callback_at, owner, entry["id"]))
            conn.execute("INSERT INTO call_events (owner_id, queue_id, outcome, callback_at, at) VALUES (?, ?, ?, ?, ?)",
                         (owner, entry["id"], "callback_moved" if callback_at else "callback_cleared", callback_at,
                          self._clock()))
            conn.execute("COMMIT")
        return True

    def call_list(self, owner_id: str, now: str) -> list[dict[str, Any]]:
        """Open entries: callbacks due now first (oldest due first), then never called, then callbacks still to come, each
        with its call history (newest first)."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM call_queue WHERE owner_id = ? AND status = 'open'", (owner,))]
            for r in rows:
                r["history"] = [dict(e) for e in conn.execute(
                    "SELECT outcome, note, callback_at, at FROM call_events WHERE owner_id = ? AND queue_id = ? ORDER BY id DESC",
                    (owner, r["id"]))]
                r["due"] = bool(r["callback_at"]) and r["callback_at"] <= now
        rank = {True: 0}
        rows.sort(key=lambda r: (rank.get(r["due"], 2 if r["callback_at"] else 1), r["callback_at"] or r["added_at"], r["id"]))
        return rows

    def delete_owner(self, owner_id: str) -> None:
        """Everything this person has here. ``do_not_email`` stays: it holds codes, no addresses, and it is what keeps the promise made
        to the people who opted out (2026-12-23)."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            for table in _TABLES:
                conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (owner,))
            conn.execute("COMMIT")

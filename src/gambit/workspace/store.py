"""The Workspace store (2026-10-20): ``workspace.db``, a SQLite file of its own beside the other databases
(``GAMBIT_WORKSPACE_DB_PATH`` overrides it, like ``chat.db``).

What is kept, per owner: settings (timezone, AI consent, what the assistant may read), conversations and their messages
(the owner's words as written, the assistant's checked reply as JSON), saved ideas, plans, tasks and calendar events, and the
links between them, and (version 2, 2026-10-20) each plan's Plan Builder model. Never a prompt or a raw model reply. Every read and write filters by ``owner_id``, and a link to another
item (a task's plan, an event's task) is accepted only when that item is the same owner's: another account's id is treated as
missing. Every create takes an optional ``request_key``, unique per owner, so a retried request or a double click returns the
item it already made instead of a second one. ``secure_delete`` is on; one connection per call. Version 2: a version-1 file gains the ``plan_models`` table in place, in one
transaction that also bumps the version (additive, forward-only). Version 3 (2026-10-20): a task's ``checklist``, its smaller
steps ([{"text", "done"}]), added the same way."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from typing import Any

from gambit.db.connection import default_db_path, resolve_db_path
from gambit.insights.ledger import utc_now_text

DB_FILENAME = "workspace.db"
DB_PATH_ENV_VAR = "GAMBIT_WORKSPACE_DB_PATH"
SCHEMA_VERSION = 3

IDEA_STATUSES = ("exploring", "planned", "archived")
PLAN_STATUSES = ("draft", "active", "completed", "archived")
TASK_STATUSES = ("todo", "in_progress", "done")
EVENT_KINDS = ("event", "session")
ROLES = ("owner", "assistant")
REPLY_STATES = ("pending", "answered", "failed")
MAX_CONVERSATIONS = 300
MAX_MESSAGES_PER_CONVERSATION = 400
MAX_ITEMS = 2000   # per owner and kind (ideas, plans, tasks, events)

_SCHEMA = f"""
CREATE TABLE settings (
    owner_id TEXT PRIMARY KEY CHECK (length(owner_id) > 0),
    timezone TEXT NOT NULL DEFAULT '',
    consent_version INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE conversations (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    title TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    use_reports INTEGER NOT NULL DEFAULT 1 CHECK (use_reports IN (0, 1)),
    use_items INTEGER NOT NULL DEFAULT 1 CHECK (use_items IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX conversations_by_owner ON conversations (owner_id, archived, updated_at);
CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('owner', 'assistant')),
    reply_to TEXT,
    body TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'answered' CHECK (state IN ('pending', 'answered', 'failed')),
    request_key TEXT,
    seq INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (owner_id, request_key)
);
CREATE INDEX messages_by_conversation ON messages (owner_id, conversation_id, seq);
CREATE TABLE ideas (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'exploring' CHECK (status IN ('exploring', 'planned', 'archived')),
    conversation_id TEXT,
    message_id TEXT,
    request_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (owner_id, request_key)
);
CREATE TABLE plans (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    title TEXT NOT NULL,
    goal TEXT NOT NULL DEFAULT '',
    rationale TEXT NOT NULL DEFAULT '',
    steps TEXT NOT NULL DEFAULT '[]',
    target_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'completed', 'archived')),
    idea_id TEXT,
    conversation_id TEXT,
    source_kind TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    source_label TEXT NOT NULL DEFAULT '',
    request_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (owner_id, request_key)
);
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    plan_id TEXT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo', 'in_progress', 'done')),
    due_date TEXT NOT NULL DEFAULT '',
    minutes INTEGER CHECK (minutes IS NULL OR (minutes > 0 AND minutes <= 1440)),
    position INTEGER NOT NULL DEFAULT 0,
    request_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (owner_id, request_key)
);
CREATE INDEX tasks_by_owner ON tasks (owner_id, status, due_date);
CREATE TABLE events (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'event' CHECK (kind IN ('event', 'session')),
    date TEXT NOT NULL,
    start_time TEXT NOT NULL DEFAULT '',
    end_time TEXT NOT NULL DEFAULT '',
    all_day INTEGER NOT NULL DEFAULT 0 CHECK (all_day IN (0, 1)),
    timezone TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    plan_id TEXT,
    task_id TEXT,
    conversation_id TEXT,
    request_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (owner_id, request_key)
);
CREATE INDEX events_by_owner ON events (owner_id, date);
PRAGMA user_version = {SCHEMA_VERSION};
"""
_V2 = """
CREATE TABLE plan_models (
    plan_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    model TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX plan_models_by_owner ON plan_models (owner_id);
"""
_V3 = """
ALTER TABLE tasks ADD COLUMN checklist TEXT NOT NULL DEFAULT '[]';
"""

V1_TABLES = {"ideas", "plans", "tasks", "events", "conversations", "messages", "settings"}
TABLES = V1_TABLES | {"plan_models"}
_FIELDS = {
    "ideas": ("title", "description", "tags", "status"),
    "plans": ("title", "goal", "rationale", "steps", "target_date", "status", "idea_id"),
    "tasks": ("title", "description", "status", "due_date", "minutes", "plan_id", "checklist"),
    "events": ("title", "kind", "date", "start_time", "end_time", "all_day", "timezone", "notes", "plan_id", "task_id"),
}
_JSON = {"tags", "steps", "checklist"}


class WorkspaceStoreError(Exception):
    """The file is not a Workspace store this code understands, or SQLite refused a safety setting. It is left untouched."""


class LimitReached(Exception):
    """An owner has as many of these items as Solwise keeps. Nothing was saved."""


def cap_message(error: BaseException, fallback: str) -> str:
    """The owner-facing words for a refused plan: the plan cap explained, or ``fallback``."""
    if isinstance(error, PlanCapReached):
        noun = "plan" if error.cap == 1 else "plans"
        return (f"Your subscription keeps {error.cap} active {noun} at a time. Archive one (it stays readable), "
                "or choose a larger plan in Billing.")
    return fallback


class PlanCapReached(LimitReached):
    """2026-11-08: the owner's plan allows this many unarchived saved plans at once. Nothing was saved."""

    def __init__(self, cap: int):
        super().__init__("plans")
        self.cap = cap


def _owner(owner_id: object) -> str:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("An owner id is required.")
    return owner_id


def _new_id() -> str:
    return secrets.token_urlsafe(12)


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    out = dict(row)
    for key in _JSON & out.keys():
        try:
            out[key] = json.loads(out[key] or "[]")
        except ValueError:
            out[key] = []
    if "all_day" in out:
        out["all_day"] = bool(out["all_day"])
    if "archived" in out:
        out["archived"] = bool(out["archived"])
    for key in ("use_reports", "use_items"):
        if key in out:
            out[key] = bool(out[key])
    return out


class WorkspaceStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text) -> None:
        chosen = path or os.environ.get(DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name(DB_FILENAME))
        self._clock = clock
        # 2026-11-08: set by the app when the paywall is on: owner id -> most unarchived plans allowed (None: no cap)
        self.plan_cap: Callable[[str], int | None] | None = None
        self.plan_saved: Callable[[str], Any] | None = None  # told after a new plan is saved (the launch funnel)
        with closing(self._open()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if version == 0 and not tables:
                conn.executescript("BEGIN;\n" + _SCHEMA + _V2 + _V3 + "\nCOMMIT;")
            elif version in (1, 2, SCHEMA_VERSION) and V1_TABLES <= tables:
                # additive upgrades in one transaction: version 2 adds the Plan Builder's table, version 3 a task's
                # checklist; each piece only when missing, so a version-2 file made before its table existed is repaired
                columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
                missing = ("" if "plan_models" in tables else _V2) + ("" if "checklist" in columns else _V3)
                if missing or version != SCHEMA_VERSION:
                    conn.executescript("BEGIN IMMEDIATE;\n" + missing + f"PRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            else:
                raise WorkspaceStoreError(f"This file is not a Solwise workspace store (version {version}). It was not changed.")

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA secure_delete = ON")
            if conn.execute("PRAGMA secure_delete").fetchone()[0] != 1:
                raise WorkspaceStoreError("SQLite did not enable secure_delete.")
        except BaseException:
            conn.close()
            raise
        return conn

    # ---------------------------------------------------------------- settings

    def settings(self, owner_id: str) -> dict[str, Any]:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            row = conn.execute("SELECT timezone, consent_version FROM settings WHERE owner_id = ?", (owner,)).fetchone()
        return {"timezone": row["timezone"] if row else "", "consent_version": row["consent_version"] if row else 0}

    def set_settings(self, owner_id: str, *, timezone: str | None = None, consent_version: int | None = None) -> None:
        owner = _owner(owner_id)
        now = self._clock()
        with closing(self._open()) as conn:
            conn.execute("INSERT INTO settings (owner_id, updated_at) VALUES (?, ?) ON CONFLICT (owner_id) DO NOTHING", (owner, now))
            if timezone is not None:
                conn.execute("UPDATE settings SET timezone = ?, updated_at = ? WHERE owner_id = ?", (timezone, now, owner))
            if consent_version is not None:
                conn.execute("UPDATE settings SET consent_version = ?, updated_at = ? WHERE owner_id = ?", (consent_version, now, owner))

    # ---------------------------------------------------------------- conversations

    def create_conversation(self, owner_id: str, title: str) -> dict[str, Any]:
        owner = _owner(owner_id)
        now = self._clock()
        with closing(self._open()) as conn:
            if conn.execute("SELECT COUNT(*) FROM conversations WHERE owner_id = ?", (owner,)).fetchone()[0] >= MAX_CONVERSATIONS:
                raise LimitReached("conversations")
            cid = _new_id()
            conn.execute("INSERT INTO conversations (id, owner_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                         (cid, owner, title, now, now))
            return _row(conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone())

    def conversations(self, owner_id: str, *, archived: bool = False, query: str = "", limit: int = 100) -> list[dict[str, Any]]:
        """This owner's conversations, most recently active first; ``query`` matches the title or any message."""
        owner = _owner(owner_id)
        sql = "SELECT * FROM conversations WHERE owner_id = ? AND archived = ?"
        params: list[Any] = [owner, 1 if archived else 0]
        if query:
            like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            sql += (" AND (title LIKE ? ESCAPE '\\' OR id IN (SELECT conversation_id FROM messages WHERE owner_id = ? "
                    "AND role = 'owner' AND body LIKE ? ESCAPE '\\'))")
            params += [like, owner, like]
        sql += " ORDER BY updated_at DESC, id LIMIT ?"
        params.append(limit)
        with closing(self._open()) as conn:
            return [_row(r) for r in conn.execute(sql, params).fetchall()]

    def conversation(self, owner_id: str, conversation_id: str) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            return _row(conn.execute("SELECT * FROM conversations WHERE id = ? AND owner_id = ?", (conversation_id, owner)).fetchone())

    def update_conversation(self, owner_id: str, conversation_id: str, **changes: Any) -> bool:
        owner = _owner(owner_id)
        allowed = {"title", "archived", "use_reports", "use_items"}
        if not changes or set(changes) - allowed:
            raise ValueError(f"not a conversation field: {sorted(set(changes) - allowed)}")
        values = {k: (int(bool(v)) if k != "title" else v) for k, v in changes.items()}
        assignments = ", ".join(f"{k} = ?" for k in values)
        with closing(self._open()) as conn:
            cur = conn.execute(f"UPDATE conversations SET {assignments}, updated_at = ? WHERE id = ? AND owner_id = ?",
                               (*values.values(), self._clock(), conversation_id, owner))
            return cur.rowcount == 1

    def delete_conversation(self, owner_id: str, conversation_id: str) -> bool:
        """The conversation and its messages. Ideas, plans and events made from it stay, without the link."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                found = conn.execute("DELETE FROM conversations WHERE id = ? AND owner_id = ?", (conversation_id, owner)).rowcount
                if found:
                    conn.execute("DELETE FROM messages WHERE conversation_id = ? AND owner_id = ?", (conversation_id, owner))
                    for table in ("ideas", "plans", "events"):
                        conn.execute(f"UPDATE {table} SET conversation_id = NULL WHERE conversation_id = ? AND owner_id = ?",
                                     (conversation_id, owner))
                    conn.execute("UPDATE ideas SET message_id = NULL WHERE owner_id = ? AND message_id IS NOT NULL AND message_id "
                                 "NOT IN (SELECT id FROM messages WHERE owner_id = ?)", (owner, owner))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return bool(found)

    # ---------------------------------------------------------------- messages

    def add_owner_message(self, owner_id: str, conversation_id: str, text: str, request_key: str | None) -> tuple[dict[str, Any], bool]:
        """Save what the owner wrote. The same ``request_key`` again returns the first message (``created`` False)."""
        owner = _owner(owner_id)
        now = self._clock()
        with closing(self._open()) as conn:
            if request_key:
                existing = conn.execute("SELECT * FROM messages WHERE owner_id = ? AND request_key = ?", (owner, request_key)).fetchone()
                if existing is not None:
                    return _row(existing), False
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute("SELECT 1 FROM conversations WHERE id = ? AND owner_id = ?", (conversation_id, owner)).fetchone() is None:
                    raise KeyError(conversation_id)
                count = conn.execute("SELECT COUNT(*), COALESCE(MAX(seq), 0) FROM messages WHERE owner_id = ? AND conversation_id = ?",
                                     (owner, conversation_id)).fetchone()
                if count[0] >= MAX_MESSAGES_PER_CONVERSATION:
                    raise LimitReached("messages")
                mid = _new_id()
                conn.execute("INSERT INTO messages (id, owner_id, conversation_id, role, body, state, request_key, seq, created_at, "
                             "updated_at) VALUES (?, ?, ?, 'owner', ?, 'answered', ?, ?, ?, ?)",
                             (mid, owner, conversation_id, text, request_key, count[1] + 1, now, now))
                conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
                conn.execute("COMMIT")
            except sqlite3.IntegrityError:
                conn.execute("ROLLBACK")
                return _row(conn.execute("SELECT * FROM messages WHERE owner_id = ? AND request_key = ?", (owner, request_key)).fetchone()), False
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            return _row(conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()), True

    def save_reply(self, owner_id: str, owner_message_id: str, body: Mapping[str, Any], state: str) -> dict[str, Any]:
        """The assistant's reply to one owner message (one per message: a retry replaces a failed one)."""
        owner = _owner(owner_id)
        if state not in REPLY_STATES:
            raise ValueError(state)
        now = self._clock()
        text = json.dumps(body, sort_keys=True, ensure_ascii=False)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                asked = conn.execute("SELECT conversation_id, seq FROM messages WHERE id = ? AND owner_id = ? AND role = 'owner'",
                                     (owner_message_id, owner)).fetchone()
                if asked is None:
                    raise KeyError(owner_message_id)
                existing = conn.execute("SELECT id FROM messages WHERE owner_id = ? AND reply_to = ?", (owner, owner_message_id)).fetchone()
                if existing is not None:
                    rid = existing["id"]
                    conn.execute("UPDATE messages SET body = ?, state = ?, updated_at = ? WHERE id = ?", (text, state, now, rid))
                else:
                    rid = _new_id()
                    seq = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM messages WHERE owner_id = ? AND conversation_id = ?",
                                       (owner, asked["conversation_id"])).fetchone()[0] + 1
                    conn.execute("INSERT INTO messages (id, owner_id, conversation_id, role, reply_to, body, state, seq, created_at, "
                                 "updated_at) VALUES (?, ?, ?, 'assistant', ?, ?, ?, ?, ?, ?)",
                                 (rid, owner, asked["conversation_id"], owner_message_id, text, state, seq, now, now))
                conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, asked["conversation_id"]))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            return _row(conn.execute("SELECT * FROM messages WHERE id = ?", (rid,)).fetchone())

    def messages(self, owner_id: str, conversation_id: str) -> list[dict[str, Any]]:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            return [_row(r) for r in conn.execute("SELECT * FROM messages WHERE owner_id = ? AND conversation_id = ? ORDER BY seq",
                                                  (owner, conversation_id)).fetchall()]

    def message(self, owner_id: str, message_id: str) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            return _row(conn.execute("SELECT * FROM messages WHERE id = ? AND owner_id = ?", (message_id, owner)).fetchone())

    def reply_to(self, owner_id: str, owner_message_id: str) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            return _row(conn.execute("SELECT * FROM messages WHERE owner_id = ? AND reply_to = ?", (owner, owner_message_id)).fetchone())

    # ---------------------------------------------------------------- ideas, plans, tasks, events

    def _owned(self, conn: sqlite3.Connection, table: str, item_id: Any, owner: str) -> str | None:
        """``item_id`` when it is one of this owner's ``table`` rows; None for empty. Another owner's id raises KeyError."""
        if item_id in (None, ""):
            return None
        if conn.execute(f"SELECT 1 FROM {table} WHERE id = ? AND owner_id = ?", (item_id, owner)).fetchone() is None:
            raise KeyError(f"{table}:{item_id}")
        return str(item_id)

    def _links(self, conn: sqlite3.Connection, owner: str, fields: dict[str, Any]) -> dict[str, Any]:
        for key, table in (("plan_id", "plans"), ("task_id", "tasks"), ("idea_id", "ideas"), ("conversation_id", "conversations"),
                           ("message_id", "messages")):
            if key in fields:
                fields[key] = self._owned(conn, table, fields[key], owner)
        return fields

    def _create(self, table: str, owner_id: str, fields: dict[str, Any], request_key: str | None) -> tuple[dict[str, Any], bool]:
        owner = _owner(owner_id)
        now = self._clock()
        with closing(self._open()) as conn:
            if request_key:
                existing = conn.execute(f"SELECT * FROM {table} WHERE owner_id = ? AND request_key = ?", (owner, request_key)).fetchone()
                if existing is not None:
                    return _row(existing), False
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute(f"SELECT COUNT(*) FROM {table} WHERE owner_id = ?", (owner,)).fetchone()[0] >= MAX_ITEMS:
                    raise LimitReached(table)
                if table == "plans":
                    self._check_plan_cap(conn, owner, fields.get("status", "draft"))
                values = self._links(conn, owner, dict(fields))
                values = {k: (json.dumps(v, ensure_ascii=False) if k in _JSON else (int(v) if k == "all_day" else v))
                          for k, v in values.items()}
                item_id = _new_id()
                columns = ["id", "owner_id", *values, "request_key", "created_at", "updated_at"]
                conn.execute(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                             (item_id, owner, *values.values(), request_key or None, now, now))
                conn.execute("COMMIT")
            except sqlite3.IntegrityError:
                conn.execute("ROLLBACK")
                if request_key:
                    existing = conn.execute(f"SELECT * FROM {table} WHERE owner_id = ? AND request_key = ?", (owner, request_key)).fetchone()
                    if existing is not None:
                        return _row(existing), False
                raise
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            return _row(conn.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()), True

    def _get(self, table: str, owner_id: str, item_id: str) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            return _row(conn.execute(f"SELECT * FROM {table} WHERE id = ? AND owner_id = ?", (item_id, owner)).fetchone())

    def _update(self, table: str, owner_id: str, item_id: str, changes: Mapping[str, Any]) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        unknown = set(changes) - set(_FIELDS[table])
        if unknown:
            raise ValueError(f"not a {table} field: {sorted(unknown)}")
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute(f"SELECT 1 FROM {table} WHERE id = ? AND owner_id = ?", (item_id, owner)).fetchone() is None:
                    conn.execute("ROLLBACK")
                    return None
                values = self._links(conn, owner, dict(changes))
                values = {k: (json.dumps(v, ensure_ascii=False) if k in _JSON else (int(v) if k == "all_day" else v))
                          for k, v in values.items()}
                if values:
                    assignments = ", ".join(f"{k} = ?" for k in values)
                    conn.execute(f"UPDATE {table} SET {assignments}, updated_at = ? WHERE id = ? AND owner_id = ?",
                                 (*values.values(), self._clock(), item_id, owner))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            return _row(conn.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone())

    def _delete(self, table: str, owner_id: str, item_id: str, unlink: Iterable[tuple[str, str]] = ()) -> bool:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                found = conn.execute(f"DELETE FROM {table} WHERE id = ? AND owner_id = ?", (item_id, owner)).rowcount
                if found:
                    for other, column in unlink:   # what pointed at it is kept, without the link
                        conn.execute(f"UPDATE {other} SET {column} = NULL WHERE {column} = ? AND owner_id = ?", (item_id, owner))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return bool(found)

    def by_request_key(self, table: str, owner_id: str, request_key: str) -> dict[str, Any] | None:
        if table not in _FIELDS:
            raise ValueError(table)
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            return _row(conn.execute(f"SELECT * FROM {table} WHERE owner_id = ? AND request_key = ?", (owner, request_key)).fetchone())

    def items_from_message(self, owner_id: str, message_id: str) -> dict[str, list[dict[str, Any]]]:
        """Everything saved from one assistant message (by its proposal's request keys)."""
        owner = _owner(owner_id)
        prefix = f"proposal:{message_id}:%"
        out: dict[str, list[dict[str, Any]]] = {}
        with closing(self._open()) as conn:
            for table in _FIELDS:
                rows = conn.execute(f"SELECT * FROM {table} WHERE owner_id = ? AND request_key LIKE ? ORDER BY created_at",
                                    (owner, prefix)).fetchall()
                if rows:
                    out[table] = [_row(r) for r in rows]
        return out

    # ideas
    def create_idea(self, owner_id: str, request_key: str | None = None, **fields: Any) -> tuple[dict[str, Any], bool]:
        return self._create("ideas", owner_id, fields, request_key)

    def idea(self, owner_id: str, idea_id: str) -> dict[str, Any] | None:
        return self._get("ideas", owner_id, idea_id)

    def ideas(self, owner_id: str, *, status: str | None = None) -> list[dict[str, Any]]:
        owner = _owner(owner_id)
        sql, params = "SELECT * FROM ideas WHERE owner_id = ?", [owner]
        if status:
            sql += " AND status = ?"
            params.append(status)
        with closing(self._open()) as conn:
            return [_row(r) for r in conn.execute(sql + " ORDER BY updated_at DESC, id", params).fetchall()]

    def update_idea(self, owner_id: str, idea_id: str, **changes: Any) -> dict[str, Any] | None:
        return self._update("ideas", owner_id, idea_id, changes)

    def delete_idea(self, owner_id: str, idea_id: str) -> bool:
        return self._delete("ideas", owner_id, idea_id, (("plans", "idea_id"),))

    # plans
    def create_plan(self, owner_id: str, request_key: str | None = None, **fields: Any) -> tuple[dict[str, Any], bool]:
        item, created = self._create("plans", owner_id, fields, request_key)
        if created and self.plan_saved is not None:
            self.plan_saved(owner_id)
        return item, created

    def plan(self, owner_id: str, plan_id: str) -> dict[str, Any] | None:
        return self._get("plans", owner_id, plan_id)

    def plans(self, owner_id: str, *, statuses: Iterable[str] | None = None) -> list[dict[str, Any]]:
        owner = _owner(owner_id)
        wanted = list(statuses or PLAN_STATUSES)
        with closing(self._open()) as conn:
            return [_row(r) for r in conn.execute(
                f"SELECT * FROM plans WHERE owner_id = ? AND status IN ({', '.join('?' * len(wanted))}) ORDER BY updated_at DESC, id",
                (owner, *wanted)).fetchall()]

    def update_plan(self, owner_id: str, plan_id: str, **changes: Any) -> dict[str, Any] | None:
        if self.plan_cap is not None and changes.get("status") not in (None, "archived"):
            current = self.plan(owner_id, plan_id)
            if current is not None and current.get("status") == "archived":   # bringing an archived plan back
                with closing(self._open()) as conn:
                    self._check_plan_cap(conn, _owner(owner_id), changes["status"])
        return self._update("plans", owner_id, plan_id, changes)

    def open_plans(self, owner_id: str) -> int:
        with closing(self._open()) as conn:
            return conn.execute("SELECT COUNT(*) FROM plans WHERE owner_id = ? AND status != 'archived'",
                                (_owner(owner_id),)).fetchone()[0]

    def _check_plan_cap(self, conn: sqlite3.Connection, owner: str, status: object) -> None:
        if self.plan_cap is None or status == "archived":
            return
        cap = self.plan_cap(owner)
        if cap is not None and conn.execute("SELECT COUNT(*) FROM plans WHERE owner_id = ? AND status != 'archived'",
                                            (owner,)).fetchone()[0] >= cap:
            raise PlanCapReached(cap)

    def delete_plan(self, owner_id: str, plan_id: str) -> bool:
        found = self._delete("plans", owner_id, plan_id, (("tasks", "plan_id"), ("events", "plan_id")))
        if found:
            with closing(self._open()) as conn:
                conn.execute("DELETE FROM plan_models WHERE plan_id = ? AND owner_id = ?", (plan_id, _owner(owner_id)))
        return found

    # plan models (the Plan Builder)
    def plan_model(self, owner_id: str, plan_id: str) -> dict[str, Any] | None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            row = conn.execute("SELECT model FROM plan_models WHERE plan_id = ? AND owner_id = ?", (plan_id, owner)).fetchone()
        if row is None:
            return None
        try:
            model = json.loads(row["model"])
        except ValueError:
            return None
        return model if isinstance(model, dict) else None

    def plan_models(self, owner_id: str) -> dict[str, dict[str, Any]]:
        owner = _owner(owner_id)
        out: dict[str, dict[str, Any]] = {}
        with closing(self._open()) as conn:
            for row in conn.execute("SELECT plan_id, model FROM plan_models WHERE owner_id = ?", (owner,)).fetchall():
                try:
                    model = json.loads(row["model"])
                except ValueError:
                    continue
                if isinstance(model, dict):
                    out[row["plan_id"]] = model
        return out

    def save_plan_model(self, owner_id: str, plan_id: str, model: Mapping[str, Any]) -> bool:
        """Insert or replace a plan's model. False when the plan is not this owner's (nothing is saved)."""
        owner = _owner(owner_id)
        now = self._clock()
        text = json.dumps(model, sort_keys=True, ensure_ascii=False)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute("SELECT 1 FROM plans WHERE id = ? AND owner_id = ?", (plan_id, owner)).fetchone() is None:
                    conn.execute("ROLLBACK")
                    return False
                conn.execute("INSERT INTO plan_models (plan_id, owner_id, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?) "
                             "ON CONFLICT (plan_id) DO UPDATE SET model = excluded.model, updated_at = excluded.updated_at "
                             "WHERE plan_models.owner_id = excluded.owner_id", (plan_id, owner, text, now, now))
                conn.execute("UPDATE plans SET updated_at = ? WHERE id = ? AND owner_id = ?", (now, plan_id, owner))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return True

    # tasks
    def create_task(self, owner_id: str, request_key: str | None = None, **fields: Any) -> tuple[dict[str, Any], bool]:
        return self._create("tasks", owner_id, fields, request_key)

    def task(self, owner_id: str, task_id: str) -> dict[str, Any] | None:
        return self._get("tasks", owner_id, task_id)

    def tasks(self, owner_id: str, *, plan_id: str | None = None) -> list[dict[str, Any]]:
        owner = _owner(owner_id)
        sql, params = "SELECT * FROM tasks WHERE owner_id = ?", [owner]
        if plan_id is not None:
            sql += " AND plan_id = ?"
            params.append(plan_id)
        with closing(self._open()) as conn:
            return [_row(r) for r in conn.execute(
                sql + " ORDER BY CASE WHEN due_date = '' THEN 1 ELSE 0 END, due_date, position, created_at, id", params).fetchall()]

    def update_task(self, owner_id: str, task_id: str, **changes: Any) -> dict[str, Any] | None:
        return self._update("tasks", owner_id, task_id, changes)

    def delete_task(self, owner_id: str, task_id: str) -> bool:
        return self._delete("tasks", owner_id, task_id, (("events", "task_id"),))

    # events
    def create_event(self, owner_id: str, request_key: str | None = None, **fields: Any) -> tuple[dict[str, Any], bool]:
        return self._create("events", owner_id, fields, request_key)

    def event(self, owner_id: str, event_id: str) -> dict[str, Any] | None:
        return self._get("events", owner_id, event_id)

    def events(self, owner_id: str, start: str, end: str) -> list[dict[str, Any]]:
        """Events whose stored date is from ``start`` to ``end`` (ISO dates, inclusive)."""
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            return [_row(r) for r in conn.execute(
                "SELECT * FROM events WHERE owner_id = ? AND date >= ? AND date <= ? ORDER BY date, all_day DESC, start_time, id",
                (owner, start, end)).fetchall()]

    def update_event(self, owner_id: str, event_id: str, **changes: Any) -> dict[str, Any] | None:
        return self._update("events", owner_id, event_id, changes)

    def delete_event(self, owner_id: str, event_id: str) -> bool:
        return self._delete("events", owner_id, event_id)

    # ---------------------------------------------------------------- privacy

    def delete_owner(self, owner_id: str) -> int:
        """Everything this owner has in the workspace ("Delete all my data")."""
        owner = _owner(owner_id)
        removed = 0
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for table in ("messages", "conversations", "ideas", "plans", "plan_models", "tasks", "events", "settings"):
                    removed += conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (owner,)).rowcount
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return removed

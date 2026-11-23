"""CRM store (2026-11-22, owner approved): ``crm.db`` beside the other databases (``GAMBIT_CRM_DB_PATH``).

Agencies, their members and agents, client accounts, the 5-phase checklist, contacts with tags, custom fields, notes and
consent history, templates, the append-only activity log and agent approvals. This store holds the contact details of
client businesses' customers (the second owner-approved exception after ``outreach.db``); they never leave it except
through an owner-pressed CSV export. Only ``gambit.crm.service`` reads or writes it. Version 1."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from contextlib import closing

from gambit.db.connection import default_db_path, resolve_db_path
from gambit.insights.ledger import utc_now_text

DB_FILENAME = "crm.db"
DB_PATH_ENV_VAR = "GAMBIT_CRM_DB_PATH"
SCHEMA_VERSION = 2

_PHASES = "'free_week', 'get_found', 'never_lose', 'ai_calls_chat', 'retainer', 'prospect', 'paused', 'ended'"
_WORKING = "'free_week', 'get_found', 'never_lose', 'ai_calls_chat', 'retainer'"

_SCHEMA = f"""
CREATE TABLE agencies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(name) > 0),
    kind TEXT NOT NULL DEFAULT 'agency' CHECK (kind IN ('agency', 'business')),
    created_at TEXT NOT NULL
);
CREATE TABLE members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    email TEXT NOT NULL CHECK (length(email) > 0),
    user_id TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'staff', 'client')),
    all_clients INTEGER NOT NULL DEFAULT 1 CHECK (all_clients IN (0, 1)),
    created_at TEXT NOT NULL,
    joined_at TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX members_email ON members (agency_id, email);
CREATE INDEX members_user ON members (user_id);
CREATE UNIQUE INDEX members_one_per_user ON members (agency_id, user_id) WHERE user_id <> '';
CREATE TABLE client_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) > 0),
    website TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT 'America/Los_Angeles',
    phase TEXT NOT NULL DEFAULT 'prospect' CHECK (phase IN ({_PHASES})),
    phase_started_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX clients_agency ON client_accounts (agency_id);
CREATE TABLE member_clients (
    member_id INTEGER NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    PRIMARY KEY (member_id, client_id)
);
CREATE TABLE agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) > 0),
    purpose TEXT NOT NULL DEFAULT '',
    allowed_actions TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused')),
    all_clients INTEGER NOT NULL DEFAULT 1 CHECK (all_clients IN (0, 1)),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE agent_clients (
    agent_id INTEGER NOT NULL REFERENCES agents (id) ON DELETE CASCADE,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    PRIMARY KEY (agent_id, client_id)
);
CREATE TABLE checklist_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    phase TEXT NOT NULL CHECK (phase IN ({_WORKING})),
    position INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL CHECK (length(title) > 0),
    tool TEXT NOT NULL DEFAULT '',
    done_at TEXT NOT NULL DEFAULT '',
    done_by TEXT NOT NULL DEFAULT ''
);
CREATE INDEX checklist_client ON checklist_items (client_id, phase, position);
CREATE TABLE contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    first_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '',
    company TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    phone_ok INTEGER NOT NULL DEFAULT 1 CHECK (phone_ok IN (0, 1)),
    source TEXT NOT NULL DEFAULT 'manual',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX contacts_client ON contacts (client_id, id);
CREATE UNIQUE INDEX contacts_email ON contacts (client_id, email) WHERE email <> '';
CREATE UNIQUE INDEX contacts_phone ON contacts (client_id, phone) WHERE phone_ok = 1 AND phone <> '';
CREATE TABLE tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) > 0),
    color TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX tags_name ON tags (client_id, lower(name));
CREATE TABLE contact_tags (
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags (id) ON DELETE CASCADE,
    PRIMARY KEY (contact_id, tag_id)
);
CREATE TABLE custom_fields (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    key TEXT NOT NULL CHECK (length(key) > 0),
    label TEXT NOT NULL CHECK (length(label) > 0),
    type TEXT NOT NULL CHECK (type IN ('text', 'number', 'date', 'choice', 'yes_no')),
    choices TEXT NOT NULL DEFAULT '[]',
    position INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX fields_key ON custom_fields (client_id, key);
CREATE TABLE field_values (
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    field_id INTEGER NOT NULL REFERENCES custom_fields (id) ON DELETE CASCADE,
    value TEXT NOT NULL,
    PRIMARY KEY (contact_id, field_id)
);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    body TEXT NOT NULL CHECK (length(body) > 0),
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX notes_contact ON notes (contact_id, id);
CREATE TABLE consents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    channel TEXT NOT NULL CHECK (channel IN ('email', 'sms', 'call')),
    status TEXT NOT NULL CHECK (status IN ('opted_in', 'opted_out', 'unknown')),
    source TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX consents_contact ON consents (contact_id, channel, id);
CREATE TABLE templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) > 0),
    body TEXT NOT NULL DEFAULT '{{}}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER,
    batch_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id INTEGER,
    summary TEXT NOT NULL DEFAULT '',
    changes TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX activity_agency ON activity (agency_id, created_at);
CREATE INDEX activity_target ON activity (target_type, target_id);
CREATE INDEX activity_batch ON activity (batch_id);
CREATE TABLE approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    client_id INTEGER,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{{}}',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'expired')),
    decided_by TEXT NOT NULL DEFAULT '',
    decided_at TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX approvals_agency ON approvals (agency_id, status, id);
PRAGMA user_version = 1
"""

_V2_CHANGES = """
CREATE TABLE agency_messaging (
    agency_id INTEGER PRIMARY KEY REFERENCES agencies (id) ON DELETE CASCADE,
    twilio_sid TEXT NOT NULL DEFAULT '',
    twilio_token TEXT NOT NULL DEFAULT '',
    aws_key_id TEXT NOT NULL DEFAULT '',
    aws_secret TEXT NOT NULL DEFAULT '',
    inbound_bucket TEXT NOT NULL DEFAULT '',
    aws_account_id TEXT NOT NULL DEFAULT '',
    sender_domain TEXT NOT NULL DEFAULT '',
    sender_email TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE messaging_accounts (
    client_id INTEGER PRIMARY KEY REFERENCES client_accounts (id) ON DELETE CASCADE,
    agency_id INTEGER NOT NULL,
    subaccount_sid TEXT NOT NULL DEFAULT '',
    subaccount_token TEXT NOT NULL DEFAULT '',
    messaging_service_sid TEXT NOT NULL DEFAULT '',
    fallback_service_sid TEXT NOT NULL DEFAULT '',
    fallback_base_url TEXT NOT NULL DEFAULT '',
    a2p_kind TEXT NOT NULL DEFAULT '' CHECK (a2p_kind IN ('', 'standard', 'sole_proprietor')),
    a2p_details TEXT NOT NULL DEFAULT '',
    a2p_profile_sid TEXT NOT NULL DEFAULT '',
    a2p_brand_sid TEXT NOT NULL DEFAULT '',
    a2p_campaign_sid TEXT NOT NULL DEFAULT '',
    a2p_status TEXT NOT NULL DEFAULT 'not_started'
        CHECK (a2p_status IN ('not_started', 'submitted', 'waiting_for_code', 'in_review', 'approved', 'rejected')),
    a2p_reason TEXT NOT NULL DEFAULT '',
    last_checked TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE phone_numbers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    number TEXT NOT NULL,
    twilio_sid TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'forwarding' CHECK (mode IN ('forwarding', 'main_line')),
    business_phone TEXT NOT NULL DEFAULT '',
    ring_seconds INTEGER NOT NULL DEFAULT 20 CHECK (ring_seconds BETWEEN 5 AND 60),
    retell_number TEXT NOT NULL DEFAULT '',
    textback TEXT NOT NULL DEFAULT '',
    recording INTEGER NOT NULL DEFAULT 0 CHECK (recording IN (0, 1)),
    screening INTEGER NOT NULL DEFAULT 1 CHECK (screening IN (0, 1)),
    monthly_micro INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'released')),
    created_at TEXT NOT NULL,
    released_at TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX phone_numbers_number ON phone_numbers (number) WHERE status = 'active';
CREATE TABLE email_domains (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    domain TEXT NOT NULL,
    from_name TEXT NOT NULL DEFAULT '',
    local_part TEXT NOT NULL DEFAULT 'hello',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'verified', 'failed')),
    dns_records TEXT NOT NULL DEFAULT '[]',
    last_checked TEXT NOT NULL DEFAULT '',
    verified_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX email_domains_domain ON email_domains (domain);
CREATE TABLE conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    reply_token TEXT NOT NULL,
    last_message_at TEXT NOT NULL DEFAULT '',
    last_inbound_sms TEXT NOT NULL DEFAULT '',
    last_inbound_email TEXT NOT NULL DEFAULT '',
    unread INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX conversations_contact ON conversations (client_id, contact_id);
CREATE UNIQUE INDEX conversations_token ON conversations (reply_token);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    conversation_id INTEGER NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    channel TEXT NOT NULL CHECK (channel IN ('sms', 'email')),
    direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    media TEXT NOT NULL DEFAULT '[]',
    provider_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'received'
        CHECK (status IN ('received', 'queued', 'sending', 'sent', 'delivered', 'undelivered', 'failed', 'cancelled')),
    error TEXT NOT NULL DEFAULT '',
    price_micro INTEGER,
    actor TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
CREATE UNIQUE INDEX messages_provider ON messages (provider_id) WHERE provider_id <> '';
CREATE INDEX messages_conversation ON messages (conversation_id, at);
CREATE TABLE calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    conversation_id INTEGER REFERENCES conversations (id) ON DELETE CASCADE,
    twilio_sid TEXT NOT NULL,
    from_number TEXT NOT NULL DEFAULT '',
    to_number TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'in' CHECK (direction IN ('in', 'out')),
    forwarded_from TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT 'ringing' CHECK (outcome IN ('ringing', 'answered', 'missed', 'voicemail', 'retell')),
    duration INTEGER NOT NULL DEFAULT 0,
    recording_sid TEXT NOT NULL DEFAULT '',
    price_micro INTEGER,
    at TEXT NOT NULL
);
CREATE UNIQUE INDEX calls_sid ON calls (twilio_sid);
CREATE TABLE outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    contact_id INTEGER REFERENCES contacts (id) ON DELETE CASCADE,
    message_id INTEGER REFERENCES messages (id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'message' CHECK (kind IN ('message', 'maintenance')),
    channel TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    automatic INTEGER NOT NULL DEFAULT 0,
    is_reply INTEGER NOT NULL DEFAULT 0,
    send_after TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sending', 'sent', 'failed', 'cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    claimed_at TEXT NOT NULL DEFAULT '',
    provider_id TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL,
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX outbox_key ON outbox (idempotency_key);
CREATE INDEX outbox_due ON outbox (status, send_after);
CREATE TABLE webhook_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    event_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'done', 'failed', 'retrying')),
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    received_at TEXT NOT NULL,
    claimed_at TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX webhook_events_id ON webhook_events (provider, event_id);
CREATE TABLE undeliverable (
    agency_id INTEGER NOT NULL,
    channel TEXT NOT NULL,
    address TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL,
    PRIMARY KEY (agency_id, channel, address)
);
CREATE TABLE port_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    number TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    twilio_sid TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted', 'waiting_for_signature', 'in_progress',
                                                               'foc_set', 'completed', 'rejected', 'cancelled')),
    foc_date TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE usage (
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    kind TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0,
    cost_micro INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (client_id, month, kind)
);
CREATE TABLE worker_lease (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    holder TEXT NOT NULL DEFAULT '',
    heartbeat_at TEXT NOT NULL DEFAULT '',
    alerts TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE unmatched_email (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER,
    s3_key TEXT NOT NULL,
    sender TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    received_at TEXT NOT NULL
);
CREATE UNIQUE INDEX unmatched_key ON unmatched_email (s3_key)
"""
SCHEMA_V1 = _SCHEMA

TABLES = ("agencies", "members", "member_clients", "agent_clients", "client_accounts", "checklist_items", "contacts",
          "tags", "contact_tags", "custom_fields", "field_values", "notes", "consents", "templates", "agents", "activity",
          "approvals")
TABLES_V1 = TABLES
TABLES = TABLES_V1 + ("agency_messaging", "messaging_accounts", "phone_numbers", "email_domains", "conversations", "messages",
                      "calls", "outbox", "webhook_events", "undeliverable", "port_requests", "usage", "worker_lease",
                      "unmatched_email")


def _run_script(conn: sqlite3.Connection, script: str) -> None:
    for statement in script.split(";\n"):
        if statement.strip():
            conn.execute(statement)


class CrmStoreError(Exception):
    """The file is not a Solwise CRM store."""


class CrmStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text) -> None:
        chosen = path or os.environ.get(DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name(DB_FILENAME))
        self._clock = clock
        with closing(self._open(fresh=True)) as conn:
            conn.execute("BEGIN IMMEDIATE")   # two first opens at once: the second waits, then sees the tables
            try:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 0 and not tables:
                    _run_script(conn, SCHEMA_V1)
                    version = 1
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 1 and set(TABLES_V1) <= tables and not (set(TABLES) - set(TABLES_V1)) & tables:
                    _run_script(conn, _V2_CHANGES)   # additive, forward only, inside this transaction
                    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    version = SCHEMA_VERSION
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version != SCHEMA_VERSION or not set(TABLES) <= tables:
                    raise CrmStoreError(f"This file is not a Solwise CRM store (version {version}). It was not changed.")
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        with closing(self.connect()) as conn:
            conn.execute("PRAGMA journal_mode = WAL")

    def clock(self) -> str:
        return self._clock()

    def _open(self, *, fresh: bool = False) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        if not fresh:
            conn.execute("PRAGMA busy_timeout = 15000")
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def connect(self) -> sqlite3.Connection:
        """A connection with the store's pragmas. Autocommit; callers open ``BEGIN IMMEDIATE`` for writes."""
        return self._open()

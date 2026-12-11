"""CRM store (2026-11-22, owner approved): ``crm.db`` beside the other databases (``GAMBIT_CRM_DB_PATH``).

Agencies, their members and agents, client accounts, the 5-phase checklist, contacts with tags, custom fields, notes and
consent history, templates, the append-only activity log and agent approvals. This store holds the contact details of
client businesses' customers (the second owner-approved exception after ``outreach.db``); they never leave it except
through an owner-pressed CSV export. Only ``gambit.crm.service`` reads or writes it. Version 1."""

from __future__ import annotations

import os
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing

from gambit.db.connection import default_db_path, resolve_db_path
from gambit.insights.ledger import utc_now_text

DB_FILENAME = "crm.db"
DB_PATH_ENV_VAR = "GAMBIT_CRM_DB_PATH"
SCHEMA_VERSION = 21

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

# Version 3 (2026-11-23, project 4: capture): bookable people, booking types, appointments, forms and their submissions,
# website chat, and a public slug per client (booking and form links). Additive, forward only.
_V3_CHANGES = """
ALTER TABLE client_accounts ADD COLUMN slug TEXT NOT NULL DEFAULT '';
CREATE UNIQUE INDEX client_slug ON client_accounts (slug) WHERE slug <> '';
CREATE TABLE calendar_people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT 'America/Los_Angeles',
    hours TEXT NOT NULL DEFAULT '{}',
    notify TEXT NOT NULL DEFAULT 'email' CHECK (notify IN ('google', 'email')),
    google_email TEXT NOT NULL DEFAULT '',
    google_tokens TEXT NOT NULL DEFAULT '',
    connect_token TEXT NOT NULL,
    busy TEXT NOT NULL DEFAULT '[]',
    busy_at TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX calendar_people_token ON calendar_people (connect_token);
CREATE TABLE booking_types (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    minutes INTEGER NOT NULL DEFAULT 60 CHECK (minutes BETWEEN 5 AND 480),
    notice_minutes INTEGER NOT NULL DEFAULT 120 CHECK (notice_minutes BETWEEN 0 AND 20160),
    buffer_minutes INTEGER NOT NULL DEFAULT 15 CHECK (buffer_minutes BETWEEN 0 AND 240),
    days_ahead INTEGER NOT NULL DEFAULT 30 CHECK (days_ahead BETWEEN 1 AND 365),
    confirm_first INTEGER NOT NULL DEFAULT 0 CHECK (confirm_first IN (0, 1)),
    people TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX booking_types_slug ON booking_types (client_id, slug);
CREATE TABLE appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    person_id INTEGER REFERENCES calendar_people (id) ON DELETE SET NULL,
    booking_type_id INTEGER REFERENCES booking_types (id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    start_utc TEXT NOT NULL,
    end_utc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'booked'
        CHECK (status IN ('requested', 'booked', 'cancelled', 'completed', 'no_show')),
    note TEXT NOT NULL DEFAULT '',
    google_event_id TEXT NOT NULL DEFAULT '',
    manage_token TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'booking' CHECK (source IN ('booking', 'manual')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX appointments_token ON appointments (manage_token);
CREATE INDEX appointments_client ON appointments (client_id, start_utc);
CREATE INDEX appointments_person ON appointments (person_id, start_utc);
CREATE TABLE forms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    fields TEXT NOT NULL DEFAULT '[]',
    sms_text TEXT NOT NULL DEFAULT '',
    thank_you TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX forms_slug ON forms (client_id, slug);
CREATE TABLE form_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    form_id INTEGER NOT NULL REFERENCES forms (id) ON DELETE CASCADE,
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    answers TEXT NOT NULL DEFAULT '{}',
    at TEXT NOT NULL
);
CREATE INDEX form_submissions_contact ON form_submissions (contact_id, at);
CREATE TABLE capture_settings (
    client_id INTEGER PRIMARY KEY REFERENCES client_accounts (id) ON DELETE CASCADE,
    agency_id INTEGER NOT NULL,
    chat_on INTEGER NOT NULL DEFAULT 0 CHECK (chat_on IN (0, 1)),
    chat_greeting TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE chat_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    token TEXT NOT NULL,
    contact_id INTEGER REFERENCES contacts (id) ON DELETE CASCADE,
    conversation_id INTEGER REFERENCES conversations (id) ON DELETE CASCADE,
    last_seen TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX chat_sessions_token ON chat_sessions (token);
CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    conversation_id INTEGER NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    body TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
CREATE INDEX chat_messages_conversation ON chat_messages (conversation_id, id)
"""

# Version 4 (2026-11-23, project 5: automations): pipelines and deals, automations and their runs, review settings.
_V4_CHANGES = """
CREATE TABLE pipelines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE pipeline_stages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pipeline_id INTEGER NOT NULL REFERENCES pipelines (id) ON DELETE CASCADE,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    position INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'open' CHECK (kind IN ('open', 'won', 'lost'))
);
CREATE INDEX pipeline_stages_pipeline ON pipeline_stages (pipeline_id, position);
CREATE TABLE opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    pipeline_id INTEGER NOT NULL REFERENCES pipelines (id) ON DELETE CASCADE,
    stage_id INTEGER NOT NULL REFERENCES pipeline_stages (id),
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    value_cents INTEGER NOT NULL DEFAULT 0 CHECK (value_cents >= 0),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'won', 'lost')),
    owner TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    closed_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX opportunities_pipeline ON opportunities (pipeline_id, stage_id);
CREATE INDEX opportunities_contact ON opportunities (contact_id);
CREATE TABLE workflows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    trigger TEXT NOT NULL,
    trigger_ref INTEGER,
    steps TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX workflows_trigger ON workflows (client_id, trigger, active);
CREATE TABLE workflow_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    workflow_id INTEGER NOT NULL REFERENCES workflows (id) ON DELETE CASCADE,
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    appointment_id INTEGER REFERENCES appointments (id) ON DELETE SET NULL,
    opportunity_id INTEGER REFERENCES opportunities (id) ON DELETE SET NULL,
    step INTEGER NOT NULL DEFAULT 0,
    next_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'done', 'stopped')),
    note TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX workflow_runs_due ON workflow_runs (status, next_at);
CREATE INDEX workflow_runs_contact ON workflow_runs (workflow_id, contact_id, status);
CREATE TABLE review_settings (
    client_id INTEGER PRIMARY KEY REFERENCES client_accounts (id) ON DELETE CASCADE,
    agency_id INTEGER NOT NULL,
    review_link TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
)
"""

# Version 5 (2026-11-23, project 6: results): the agency's Retell key, AI receptionist calls, report settings per client.
_V5_CHANGES = """
CREATE TABLE agency_ai (
    agency_id INTEGER PRIMARY KEY REFERENCES agencies (id) ON DELETE CASCADE,
    retell_key TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE ai_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    contact_id INTEGER REFERENCES contacts (id) ON DELETE CASCADE,
    conversation_id INTEGER REFERENCES conversations (id) ON DELETE CASCADE,
    retell_call_id TEXT NOT NULL,
    from_number TEXT NOT NULL DEFAULT '',
    to_number TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL DEFAULT '',
    duration INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    successful INTEGER,
    sentiment TEXT NOT NULL DEFAULT '',
    transcript TEXT NOT NULL DEFAULT '',
    recording_url TEXT NOT NULL DEFAULT '',
    notified INTEGER NOT NULL DEFAULT 0 CHECK (notified IN (0, 1)),
    at TEXT NOT NULL
);
CREATE UNIQUE INDEX ai_calls_retell ON ai_calls (retell_call_id);
CREATE INDEX ai_calls_client ON ai_calls (client_id, at);
CREATE TABLE client_reporting (
    client_id INTEGER PRIMARY KEY REFERENCES client_accounts (id) ON DELETE CASCADE,
    agency_id INTEGER NOT NULL,
    summary_email TEXT NOT NULL DEFAULT '',
    report_email TEXT NOT NULL DEFAULT '',
    monthly INTEGER NOT NULL DEFAULT 0 CHECK (monthly IN (0, 1)),
    last_sent_month TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
)
"""

# Version 6 (2026-11-23, project 7: money): the agency's Stripe keys, invoices and their lines, retainers, payments.
_V6_CHANGES = """
CREATE TABLE agency_payments (
    agency_id INTEGER PRIMARY KEY REFERENCES agencies (id) ON DELETE CASCADE,
    stripe_key TEXT NOT NULL DEFAULT '',
    webhook_secret TEXT NOT NULL DEFAULT '',
    markup_percent INTEGER NOT NULL DEFAULT 0 CHECK (markup_percent BETWEEN 0 AND 500),
    next_number INTEGER NOT NULL DEFAULT 1001,
    updated_at TEXT NOT NULL
);
CREATE TABLE invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    number INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    to_email TEXT NOT NULL DEFAULT '',
    due_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'sent', 'paid', 'void')),
    total_cents INTEGER NOT NULL DEFAULT 0,
    pay_token TEXT NOT NULL,
    stripe_session_id TEXT NOT NULL DEFAULT '',
    paid_at TEXT NOT NULL DEFAULT '',
    paid_how TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX invoices_token ON invoices (pay_token);
CREATE UNIQUE INDEX invoices_number ON invoices (agency_id, number);
CREATE TABLE invoice_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices (id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity BETWEEN 1 AND 100000),
    unit_cents INTEGER NOT NULL CHECK (unit_cents >= 0),
    position INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE retainers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    monthly_cents INTEGER NOT NULL CHECK (monthly_cents > 0),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'cancelled')),
    pay_token TEXT NOT NULL,
    stripe_subscription_id TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL DEFAULT '',
    cancelled_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX retainers_token ON retainers (pay_token);
CREATE TABLE payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    invoice_id INTEGER REFERENCES invoices (id) ON DELETE SET NULL,
    retainer_id INTEGER REFERENCES retainers (id) ON DELETE SET NULL,
    amount_cents INTEGER NOT NULL,
    reference TEXT NOT NULL,
    how TEXT NOT NULL DEFAULT 'card',
    at TEXT NOT NULL
);
CREATE UNIQUE INDEX payments_reference ON payments (reference)
"""

# Version 7 (2026-11-23, phase 2 safety for open sign-up): the owner's switches per agency (suspended, the limits of an
# agency started through open sign-up) and the reports visitors send from public pages.
_V7_CHANGES = """
CREATE TABLE agency_controls (
    agency_id INTEGER PRIMARY KEY REFERENCES agencies (id) ON DELETE CASCADE,
    suspended_at TEXT NOT NULL DEFAULT '',
    suspend_reason TEXT NOT NULL DEFAULT '',
    limited_until TEXT NOT NULL DEFAULT '',
    max_clients INTEGER CHECK (max_clients IS NULL OR max_clients >= 0),
    max_contacts INTEGER CHECK (max_contacts IS NULL OR max_contacts >= 0),
    updated_at TEXT NOT NULL
);
CREATE TABLE abuse_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    page_url TEXT NOT NULL CHECK (length(page_url) > 0),
    agency_id INTEGER,
    reason TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at TEXT NOT NULL
);
CREATE INDEX abuse_reports_status ON abuse_reports (status, id);
ALTER TABLE agency_messaging ADD COLUMN primary_profile_sid TEXT NOT NULL DEFAULT '';
DROP INDEX ai_calls_retell;
CREATE UNIQUE INDEX ai_calls_retell ON ai_calls (agency_id, retell_call_id)
"""

# Version 8 (2026-11-24, easier automations part E): the secret address another app uses to start an automation (only
# the token's SHA-256 is kept) and the queue of "Send to another app" posts the messaging worker sends.
_V8_CHANGES = """
CREATE TABLE workflow_hooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id INTEGER NOT NULL UNIQUE REFERENCES workflows (id) ON DELETE CASCADE,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    agency_id INTEGER NOT NULL,
    token_hash TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE webhook_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    workflow_id INTEGER NOT NULL REFERENCES workflows (id) ON DELETE CASCADE,
    run_id INTEGER REFERENCES workflow_runs (id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sent', 'failed')),
    tries INTEGER NOT NULL DEFAULT 0,
    next_at TEXT NOT NULL,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    sent_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX webhook_deliveries_due ON webhook_deliveries (status, next_at)
"""

# Version 9 (2026-11-24, account templates): a client's setup saved per agency as JSON (never its business data), to give
# another client the same setup. Spec docs/superpowers/specs/2026-11-24-account-templates-design.md.
_V9_CHANGES = """
CREATE TABLE account_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) > 0),
    description TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX account_templates_name ON account_templates (agency_id, lower(name))
"""

# Version 10 (2026-11-24, white label part 1): the agency's brand on its clients' public pages, the phone app and emails
# (logo bytes kept here, PNG, JPEG or WebP only), and the custom domains it asked for (trusted only once connected).
_V10_CHANGES = """
CREATE TABLE agency_brand (
    agency_id INTEGER PRIMARY KEY REFERENCES agencies (id) ON DELETE CASCADE,
    display_name TEXT NOT NULL DEFAULT '',
    logo BLOB,
    logo_type TEXT NOT NULL DEFAULT '' CHECK (logo_type IN ('', 'image/png', 'image/jpeg', 'image/webp')),
    accent TEXT NOT NULL DEFAULT '',
    support_email TEXT NOT NULL DEFAULT '',
    show_powered INTEGER NOT NULL DEFAULT 1 CHECK (show_powered IN (0, 1)),
    updated_at TEXT NOT NULL
);
CREATE TABLE agency_domains (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    host TEXT NOT NULL UNIQUE CHECK (length(host) > 0 AND host = lower(host)),
    status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'connected')),
    created_at TEXT NOT NULL,
    connected_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX agency_domains_agency ON agency_domains (agency_id)
"""

# Version 11 (2026-11-24, white label part 2, earn on it): each agency's public link name (its sign up pages), rebilling
# markups per usage kind (agency and per client), the one usage invoice per client and month, the agency's plans and the
# public sign ups that wait for the agency's Stripe to say paid (nothing else is made before that).
_V11_CHANGES = """
CREATE TABLE agency_slugs (
    agency_id INTEGER PRIMARY KEY REFERENCES agencies (id) ON DELETE CASCADE,
    slug TEXT NOT NULL UNIQUE CHECK (length(slug) BETWEEN 3 AND 40),
    updated_at TEXT NOT NULL
);
CREATE TABLE rebill_settings (
    agency_id INTEGER PRIMARY KEY REFERENCES agencies (id) ON DELETE CASCADE,
    texts INTEGER NOT NULL DEFAULT 0 CHECK (texts BETWEEN 0 AND 300),
    calls INTEGER NOT NULL DEFAULT 0 CHECK (calls BETWEEN 0 AND 300),
    ai INTEGER NOT NULL DEFAULT 0 CHECK (ai BETWEEN 0 AND 300),
    email INTEGER NOT NULL DEFAULT 0 CHECK (email BETWEEN 0 AND 300),
    auto_send INTEGER NOT NULL DEFAULT 0 CHECK (auto_send IN (0, 1)),
    last_auto_month TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE rebill_client_markups (
    client_id INTEGER PRIMARY KEY REFERENCES client_accounts (id) ON DELETE CASCADE,
    agency_id INTEGER NOT NULL,
    texts INTEGER CHECK (texts IS NULL OR texts BETWEEN 0 AND 300),
    calls INTEGER CHECK (calls IS NULL OR calls BETWEEN 0 AND 300),
    ai INTEGER CHECK (ai IS NULL OR ai BETWEEN 0 AND 300),
    email INTEGER CHECK (email IS NULL OR email BETWEEN 0 AND 300),
    updated_at TEXT NOT NULL
);
CREATE TABLE usage_invoices (
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    agency_id INTEGER NOT NULL,
    invoice_id INTEGER REFERENCES invoices (id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (client_id, month)
);
CREATE TABLE agency_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) > 0),
    slug TEXT NOT NULL CHECK (length(slug) > 0),
    monthly_cents INTEGER NOT NULL CHECK (monthly_cents > 0),
    description TEXT NOT NULL DEFAULT '',
    template_ref TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX agency_plans_slug ON agency_plans (agency_id, slug);
CREATE TABLE plan_signups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    plan_id INTEGER NOT NULL REFERENCES agency_plans (id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    business_name TEXT NOT NULL DEFAULT '',
    owner_name TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    consent TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'expired', 'refunded')),
    stripe_session_id TEXT NOT NULL DEFAULT '',
    stripe_subscription_id TEXT NOT NULL DEFAULT '',
    client_id INTEGER REFERENCES client_accounts (id) ON DELETE SET NULL,
    retainer_id INTEGER REFERENCES retainers (id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    completed_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX plan_signups_status ON plan_signups (status, expires_at)
"""

# Version 12 (2026-11-24, Sol answers texts and chats): each client's Sol reply settings (off, suggest or answer by
# itself; texts and chat; what Sol knows; a tone line), the reply jobs (at most one waiting per conversation; a draft and
# a short reason) and the conversations Sol stays quiet in after handing over to a person.
_V12_CHANGES = """
CREATE TABLE ai_reply_settings (
    client_id INTEGER PRIMARY KEY REFERENCES client_accounts (id) ON DELETE CASCADE,
    agency_id INTEGER NOT NULL,
    mode TEXT NOT NULL DEFAULT 'off' CHECK (mode IN ('off', 'suggest', 'answer')),
    texts INTEGER NOT NULL DEFAULT 1 CHECK (texts IN (0, 1)),
    chat INTEGER NOT NULL DEFAULT 1 CHECK (chat IN (0, 1)),
    knows TEXT NOT NULL DEFAULT '' CHECK (length(knows) <= 4000),
    tone TEXT NOT NULL DEFAULT '' CHECK (length(tone) <= 200),
    updated_at TEXT NOT NULL
);
CREATE TABLE ai_reply_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    conversation_id INTEGER NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    channel TEXT NOT NULL CHECK (channel IN ('sms', 'chat')),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'working', 'suggested', 'sent', 'handed_over',
                                                              'skipped', 'dismissed', 'failed')),
    draft TEXT NOT NULL DEFAULT '' CHECK (length(draft) <= 2000),
    reason TEXT NOT NULL DEFAULT '' CHECK (length(reason) <= 200),
    sent_ref INTEGER,
    created_at TEXT NOT NULL,
    started_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX ai_reply_jobs_waiting ON ai_reply_jobs (conversation_id) WHERE status = 'queued';
CREATE INDEX ai_reply_jobs_status ON ai_reply_jobs (status, created_at);
CREATE INDEX ai_reply_jobs_conversation ON ai_reply_jobs (conversation_id, created_at);
CREATE TABLE ai_reply_quiet (
    conversation_id INTEGER PRIMARY KEY REFERENCES conversations (id) ON DELETE CASCADE,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    until TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '' CHECK (length(reason) <= 200),
    created_at TEXT NOT NULL
)
"""


# Version 13 (2026-11-24, agents): the AI step's jobs. A run that reaches an AI text or email step waits (parked) while
# the worker writes the message with Claude; the job keeps the draft for "I approve each message" agents, and why a step
# was skipped. At most one open job per run step.
_V13_CHANGES = """
CREATE TABLE agent_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    run_id INTEGER NOT NULL REFERENCES workflow_runs (id) ON DELETE CASCADE,
    workflow_id INTEGER NOT NULL REFERENCES workflows (id) ON DELETE CASCADE,
    step_index INTEGER NOT NULL CHECK (step_index >= 0),
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    channel TEXT NOT NULL CHECK (channel IN ('sms', 'email')),
    approve INTEGER NOT NULL DEFAULT 0 CHECK (approve IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'working', 'draft', 'sent', 'skipped', 'failed')),
    subject TEXT NOT NULL DEFAULT '' CHECK (length(subject) <= 200),
    body TEXT NOT NULL DEFAULT '' CHECK (length(body) <= 2000),
    reason TEXT NOT NULL DEFAULT '' CHECK (length(reason) <= 200),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_by TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX agent_jobs_open ON agent_jobs (run_id, step_index) WHERE status IN ('queued', 'working', 'draft');
CREATE INDEX agent_jobs_status ON agent_jobs (status, created_at);
CREATE INDEX agent_jobs_client ON agent_jobs (client_id, workflow_id, status)
"""

# Version 14 (2026-11-27, first run): per agency, the Get started card's Dismiss and the one sample client's id. The
# sample needs a real mark (Remove deletes the marked client; a name could be typed by anyone).
_V14_CHANGES = """
CREATE TABLE agency_onboarding (
    agency_id INTEGER PRIMARY KEY REFERENCES agencies (id) ON DELETE CASCADE,
    dismissed_at TEXT NOT NULL DEFAULT '',
    sample_client_id INTEGER REFERENCES client_accounts (id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
)
"""

# Version 15 (2026-11-27, Stage 5 one inbox): who a conversation is assigned to (a member's user id, '' = nobody), and
# when each member last opened Today (the "Since you last looked" digest). No new table.
# Version 16 (2026-11-27, Stage 7 monthly results): last month's report per client, drafted on the 1st, sent on a press.
_V16_CHANGES = """
CREATE TABLE results_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL REFERENCES agencies (id) ON DELETE CASCADE,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    numbers TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'ready' CHECK (status IN ('ready', 'sent')),
    created_at TEXT NOT NULL,
    sent_at TEXT NOT NULL DEFAULT '',
    sent_to TEXT NOT NULL DEFAULT '',
    sent_by TEXT NOT NULL DEFAULT '',
    outbox_key TEXT NOT NULL DEFAULT '',
    UNIQUE (client_id, month)
);
CREATE INDEX results_drafts_agency ON results_drafts (agency_id, month)
"""

# Version 17 (2026-12-04, agent skills): an agent can listen for the customer's reply. agent_jobs gains the turn (0-4), the
# listen window, the channel the reply came in on and the actions taken, and its status gains 'listening' and 'done'.
# SQLite cannot widen a CHECK, so the table is rebuilt (the migration connection has foreign keys off; nothing points at
# agent_jobs). The open index now covers 'listening' too: one open job per run step.
_V17_CHANGES = """
CREATE TABLE agent_jobs_v17 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    run_id INTEGER NOT NULL REFERENCES workflow_runs (id) ON DELETE CASCADE,
    workflow_id INTEGER NOT NULL REFERENCES workflows (id) ON DELETE CASCADE,
    step_index INTEGER NOT NULL CHECK (step_index >= 0),
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    channel TEXT NOT NULL CHECK (channel IN ('sms', 'email')),
    approve INTEGER NOT NULL DEFAULT 0 CHECK (approve IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'working', 'draft', 'listening', 'sent', 'done', 'skipped', 'failed')),
    subject TEXT NOT NULL DEFAULT '' CHECK (length(subject) <= 200),
    body TEXT NOT NULL DEFAULT '' CHECK (length(body) <= 2000),
    reason TEXT NOT NULL DEFAULT '' CHECK (length(reason) <= 200),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_by TEXT NOT NULL DEFAULT '',
    turn INTEGER NOT NULL DEFAULT 0 CHECK (turn BETWEEN 0 AND 4),
    listen_until TEXT NOT NULL DEFAULT '',
    channel_in TEXT NOT NULL DEFAULT '' CHECK (channel_in IN ('', 'sms', 'email')),
    actions TEXT NOT NULL DEFAULT '{}'
);
INSERT INTO agent_jobs_v17 (id, agency_id, client_id, run_id, workflow_id, step_index, contact_id, channel, approve, status, subject, body, reason, created_at, updated_at, decided_by)
    SELECT id, agency_id, client_id, run_id, workflow_id, step_index, contact_id, channel, approve, status, subject, body, reason, created_at, updated_at, decided_by FROM agent_jobs;
DROP TABLE agent_jobs;
ALTER TABLE agent_jobs_v17 RENAME TO agent_jobs;
CREATE UNIQUE INDEX agent_jobs_open ON agent_jobs (run_id, step_index) WHERE status IN ('queued', 'working', 'draft', 'listening');
CREATE INDEX agent_jobs_status ON agent_jobs (status, created_at);
CREATE INDEX agent_jobs_client ON agent_jobs (client_id, workflow_id, status);
CREATE INDEX agent_jobs_contact ON agent_jobs (client_id, contact_id, status)
"""

_V15_COLUMNS = (   # (table, column, definition): review M8, named rather than parsed back out of the SQL
    ("conversations", "assigned_to", "TEXT NOT NULL DEFAULT ''"),
    ("members", "today_seen_at", "TEXT NOT NULL DEFAULT ''"),
)

TABLES = ("agencies", "members", "member_clients", "agent_clients", "client_accounts", "checklist_items", "contacts",
          "tags", "contact_tags", "custom_fields", "field_values", "notes", "consents", "templates", "agents", "activity",
          "approvals")
TABLES_V1 = TABLES
TABLES = TABLES_V1 + ("agency_messaging", "messaging_accounts", "phone_numbers", "email_domains", "conversations", "messages",
                      "calls", "outbox", "webhook_events", "undeliverable", "port_requests", "usage", "worker_lease",
                      "unmatched_email")
TABLES_V2 = TABLES
TABLES = TABLES_V2 + ("calendar_people", "booking_types", "appointments", "forms", "form_submissions", "capture_settings",
                      "chat_sessions", "chat_messages")
TABLES_V3 = TABLES
TABLES = TABLES_V3 + ("pipelines", "pipeline_stages", "opportunities", "workflows", "workflow_runs", "review_settings")
TABLES_V4 = TABLES
TABLES = TABLES_V4 + ("agency_ai", "ai_calls", "client_reporting")
TABLES_V5 = TABLES
TABLES = TABLES_V5 + ("agency_payments", "invoices", "invoice_lines", "retainers", "payments")
TABLES_V6 = TABLES
TABLES = TABLES_V6 + ("agency_controls", "abuse_reports")
TABLES_V7 = TABLES
TABLES = TABLES_V7 + ("workflow_hooks", "webhook_deliveries")
TABLES_V8 = TABLES
TABLES = TABLES_V8 + ("account_templates",)
TABLES_V9 = TABLES
TABLES = TABLES_V9 + ("agency_brand", "agency_domains")
TABLES_V10 = TABLES
TABLES = TABLES_V10 + ("agency_slugs", "rebill_settings", "rebill_client_markups", "usage_invoices", "agency_plans",
                       "plan_signups")
TABLES_V11 = TABLES
TABLES = TABLES_V11 + ("ai_reply_settings", "ai_reply_jobs", "ai_reply_quiet")
TABLES_V12 = TABLES
TABLES = TABLES_V12 + ("agent_jobs",)
TABLES_V13 = TABLES
TABLES = TABLES_V13 + ("agency_onboarding",)
TABLES_V14 = TABLES   # v15 adds columns only
TABLES_V15 = TABLES_V14
TABLES = TABLES_V15 + ("results_drafts",)
TABLES_V16 = TABLES   # v17 rebuilds agent_jobs, no new table
TABLES_V17 = TABLES   # v18 adds columns only
TABLES_V18 = TABLES   # v19 to v21 add columns only

_V18_COLUMNS = (   # 2026-12-07: an email's Message-ID and References, so replies stay in the customer's thread
    ("messages", "email_ref", "TEXT NOT NULL DEFAULT ''"),
    ("messages", "email_refs", "TEXT NOT NULL DEFAULT ''"),
)
_V19_COLUMNS = (   # 2026-12-07: the agency's shared sending domain, and which outbox emails went out through it
    ("agency_messaging", "shared_domain", "TEXT NOT NULL DEFAULT ''"),
    ("agency_messaging", "shared_status", "TEXT NOT NULL DEFAULT ''"),
    ("agency_messaging", "shared_records", "TEXT NOT NULL DEFAULT '[]'"),
    ("outbox", "via", "TEXT NOT NULL DEFAULT ''"),
)
_V20_COLUMNS = (   # 2026-12-11: text the owner's mobile when an agent hands a conversation to a person
    ("agency_messaging", "alert_phone", "TEXT NOT NULL DEFAULT ''"),
    ("agency_messaging", "alert_from", "TEXT NOT NULL DEFAULT ''"),
)
_V21_COLUMNS = (   # 2026-12-11: or a free phone push (ntfy.sh topic) when an agent hands over
    ("agency_messaging", "alert_push", "TEXT NOT NULL DEFAULT ''"),
)


def _run_script(conn: sqlite3.Connection, script: str) -> None:
    for statement in script.split(";\n"):
        if statement.strip():
            conn.execute(statement)


def slugify(text: str) -> str:
    """A public link name: lowercase letters, digits and single dashes, at most 40 characters."""
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (text or "").lower())).strip("-")[:40].strip("-")


def unique_slug(conn: sqlite3.Connection, base: str, skip: int | None = None) -> str:
    """``base`` (or ``base-2``, ``base-3`` ...) not yet used by another client."""
    root = slugify(base) or "client"
    if len(root) < 3:
        root = (root + "-client")[:40]
    slug, n = root, 1
    while conn.execute("SELECT 1 FROM client_accounts WHERE slug = ? AND id IS NOT ?", (slug, skip)).fetchone():
        n += 1
        slug = f"{root[:36]}-{n}"
    return slug


def _fill_slugs(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT id, name FROM client_accounts WHERE slug = '' ORDER BY id").fetchall():
        conn.execute("UPDATE client_accounts SET slug = ? WHERE id = ?", (unique_slug(conn, row[1], row[0]), row[0]))


def unique_agency_slug(conn: sqlite3.Connection, base: str, skip: int | None = None) -> str:
    """``base`` (or ``base-2`` ...) not yet used by another agency: its sign up pages live at /join/<slug>/<plan>."""
    root = slugify(base) or "agency"
    if len(root) < 3:
        root = (root + "-agency")[:40]
    slug, n = root, 1
    while conn.execute("SELECT 1 FROM agency_slugs WHERE slug = ? AND agency_id IS NOT ?", (slug, skip)).fetchone():
        n += 1
        slug = f"{root[:36]}-{n}"
    return slug


def add_agency_slug(conn: sqlite3.Connection, agency_id: int, name: str, now: str) -> str:
    slug = unique_agency_slug(conn, name, agency_id)
    conn.execute("INSERT INTO agency_slugs (agency_id, slug, updated_at) VALUES (?, ?, ?) ON CONFLICT(agency_id) DO NOTHING",
                 (agency_id, slug, now))
    return str(conn.execute("SELECT slug FROM agency_slugs WHERE agency_id = ?", (agency_id,)).fetchone()[0])


def _fill_agency_slugs(conn: sqlite3.Connection, now: str) -> None:
    for row in conn.execute("SELECT id, name FROM agencies ORDER BY id").fetchall():
        add_agency_slug(conn, row[0], row[1], now)


def _switch_to_wal(conn: sqlite3.Connection, *, wait: float = 15.0) -> None:
    """Turn on the write-ahead log. Switching needs the whole file to itself and SQLite answers "locked" at once (its busy
    wait does not cover this step) while another first open still holds it, so several first opens at once (the app and
    the worker starting together) retry here instead of failing (2026-11-23, the flaky first-run race)."""
    deadline = time.monotonic() + wait
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as problem:
            if "locked" not in str(problem) and "busy" not in str(problem):
                raise
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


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
                    conn.execute("PRAGMA user_version = 2")
                    version = 2
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 2 and set(TABLES_V2) <= tables and not (set(TABLES) - set(TABLES_V2)) & tables:
                    _run_script(conn, _V3_CHANGES)
                    _fill_slugs(conn)
                    conn.execute("PRAGMA user_version = 3")
                    version = 3
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 3 and set(TABLES_V3) <= tables and not (set(TABLES) - set(TABLES_V3)) & tables:
                    _run_script(conn, _V4_CHANGES)
                    conn.execute("PRAGMA user_version = 4")
                    version = 4
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 4 and set(TABLES_V4) <= tables and not (set(TABLES) - set(TABLES_V4)) & tables:
                    _run_script(conn, _V5_CHANGES)
                    conn.execute("PRAGMA user_version = 5")
                    version = 5
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 5 and set(TABLES_V5) <= tables and not (set(TABLES) - set(TABLES_V5)) & tables:
                    _run_script(conn, _V6_CHANGES)
                    conn.execute("PRAGMA user_version = 6")
                    version = 6
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 6 and set(TABLES_V6) <= tables and not (set(TABLES) - set(TABLES_V6)) & tables:
                    _run_script(conn, _V7_CHANGES)
                    conn.execute("PRAGMA user_version = 7")
                    version = 7
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 7 and set(TABLES_V7) <= tables and not (set(TABLES) - set(TABLES_V7)) & tables:
                    _run_script(conn, _V8_CHANGES)
                    conn.execute("PRAGMA user_version = 8")
                    version = 8
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 8 and set(TABLES_V8) <= tables and not (set(TABLES) - set(TABLES_V8)) & tables:
                    _run_script(conn, _V9_CHANGES)
                    conn.execute("PRAGMA user_version = 9")
                    version = 9
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 9 and set(TABLES_V9) <= tables and not (set(TABLES) - set(TABLES_V9)) & tables:
                    _run_script(conn, _V10_CHANGES)
                    conn.execute("PRAGMA user_version = 10")
                    version = 10
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 10 and set(TABLES_V10) <= tables and not (set(TABLES) - set(TABLES_V10)) & tables:
                    _run_script(conn, _V11_CHANGES)
                    _fill_agency_slugs(conn, self._clock())
                    conn.execute("PRAGMA user_version = 11")
                    version = 11
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 11 and set(TABLES_V11) <= tables and not (set(TABLES) - set(TABLES_V11)) & tables:
                    _run_script(conn, _V12_CHANGES)
                    conn.execute("PRAGMA user_version = 12")
                    version = 12
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 12 and set(TABLES_V12) <= tables and not (set(TABLES) - set(TABLES_V12)) & tables:
                    _run_script(conn, _V13_CHANGES)
                    conn.execute("PRAGMA user_version = 13")
                    version = 13
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 13 and set(TABLES_V13) <= tables and not (set(TABLES) - set(TABLES_V13)) & tables:
                    _run_script(conn, _V14_CHANGES)
                    conn.execute("PRAGMA user_version = 14")
                    version = 14
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 14 and set(TABLES_V14) <= tables:
                    for table, column, definition in _V15_COLUMNS:   # each column once (a file may already hold one)
                        if column not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    conn.execute("PRAGMA user_version = 15")
                    version = 15
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 15 and set(TABLES_V15) <= tables and not (set(TABLES) - set(TABLES_V15)) & tables:
                    _run_script(conn, _V16_CHANGES)
                    conn.execute("PRAGMA user_version = 16")
                    version = 16
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 16 and set(TABLES_V16) <= tables:
                    _run_script(conn, _V17_CHANGES)
                    conn.execute("PRAGMA user_version = 17")
                    version = 17
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if version == 17 and set(TABLES_V17) <= tables:
                    for table, column, definition in _V18_COLUMNS:   # each column once
                        if column not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    conn.execute("PRAGMA user_version = 18")
                    version = 18
                if version == 18 and set(TABLES_V18) <= tables:
                    for table, column, definition in _V19_COLUMNS:   # each column once
                        if column not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    conn.execute("PRAGMA user_version = 19")
                    version = 19
                if version == 19 and set(TABLES_V18) <= tables:
                    for table, column, definition in _V20_COLUMNS:   # each column once
                        if column not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    conn.execute("PRAGMA user_version = 20")
                    version = 20
                if version == 20 and set(TABLES_V18) <= tables:
                    for table, column, definition in _V21_COLUMNS:   # each column once
                        if column not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    conn.execute("PRAGMA user_version = 21")
                    version = 21
                if version != SCHEMA_VERSION or not set(TABLES) <= tables:
                    raise CrmStoreError(f"This file is not a Solwise CRM store (version {version}). It was not changed.")
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        with closing(self.connect()) as conn:
            _switch_to_wal(conn)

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

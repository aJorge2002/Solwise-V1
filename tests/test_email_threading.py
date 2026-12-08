"""Email threading (live 2026-12-07: every agent answer started a new thread in Gmail). A reply to a customer who
emailed in the last 14 days is sent as "Re: <their subject>" with In-Reply-To and References from their email."""

from __future__ import annotations

import email
import email.policy
import sqlite3
from contextlib import closing
from email.message import EmailMessage

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.store import CrmStore
from gambit.messaging import email_domains, email_inbound
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.worker import Worker

REF_COLUMNS = {"email_ref", "email_refs"}


def _message_columns(conn: sqlite3.Connection) -> set[str]:
    return {r[1] for r in conn.execute("PRAGMA table_info(messages)")}


def test_new_store_has_v18_message_columns(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 18
        assert REF_COLUMNS <= _message_columns(conn)


def test_v17_file_upgrades_to_v18(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.isolation_level = None
        for column in REF_COLUMNS:
            conn.execute(f"ALTER TABLE messages DROP COLUMN {column}")
        conn.execute("PRAGMA user_version = 17")
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 18
        assert REF_COLUMNS <= _message_columns(conn)
    CrmStore(path)   # opening again changes nothing


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.solwise.example", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.aws = world.rt.msg, world.rt.fake_aws
    email_domains.add(world.rt, world.owner, world.a, world.client, "valleyplumbing.example", "Valley Plumbing", "hello")
    world.aws.identities["valleyplumbing.example"] = "SUCCESS"
    email_domains.check(world.rt, world.owner, world.a, world.client)
    world.bo = world.contact(first_name="Bo", email="bo@customer.example")
    world.worker = Worker(world.crm.store, world.msg, backfill_every=10**9)   # one lease holder
    return world


def _send(w, body: str, subject: str):
    w.msg.queue(w.owner, w.a, w.client, w.bo, channel="email", body=body, subject=subject)
    w.worker.tick()
    return email.message_from_bytes(w.aws.sent[-1]["raw"], policy=email.policy.default)


def _their_email(w, subject: str, message_id: str, references: str = "", key: str = "mail/1") -> None:
    conv = w.rows("SELECT id, reply_token FROM conversations")[0]
    mail = EmailMessage()
    mail["From"], mail["Subject"] = "bo@customer.example", subject
    mail["To"] = f"c{conv['id']}.{conv['reply_token']}@reply.solwise.example"
    mail["Message-ID"] = message_id
    if references:
        mail["References"] = references
    mail.set_content("Hi! How can I help?")
    w.aws.objects[("solwise-inbound", key)] = mail.as_bytes()
    email_inbound.process_object(w.rt, w.a, "solwise-inbound", key, w.aws)


def test_a_reply_stays_in_their_thread(w):
    _send(w, "Hello", "Checking in")
    _their_email(w, "Re: Checking in", "<abc@mail.gmail.example>", references="<first@valleyplumbing.example>")
    assert w.rows("SELECT email_ref FROM messages WHERE direction = 'in'")[0]["email_ref"] == "<abc@mail.gmail.example>"
    sent = _send(w, "Good to hear from you", "Good to hear from you")
    assert sent["Subject"] == "Re: Checking in"
    assert sent["In-Reply-To"] == "<abc@mail.gmail.example>"
    assert sent["References"] == "<first@valleyplumbing.example> <abc@mail.gmail.example>"
    assert w.rows("SELECT subject FROM messages ORDER BY id DESC LIMIT 1")[0]["subject"] == "Re: Checking in"


def test_a_first_email_keeps_its_subject_and_has_no_thread(w):
    sent = _send(w, "Hello", "Checking in")
    assert sent["Subject"] == "Checking in" and sent["In-Reply-To"] is None and sent["References"] is None


def test_our_own_message_id_is_saved(w):
    sent = _send(w, "Hello", "Checking in")
    assert w.rows("SELECT email_ref FROM messages WHERE direction = 'out'")[0]["email_ref"] == sent["Message-ID"]


def test_an_old_email_from_them_does_not_thread_a_new_one(w):
    _send(w, "Hello", "Checking in")
    with w.crm.transaction() as conn:   # World's clock is 2026-11-23; this is 22 days earlier
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=w.bo, channel="email", body="Hi",
                             subject="Re: Checking in", provider_id="s3:old", at="2026-11-01T10:00:00",
                             email_ref="<old@mail.gmail.example>")
    sent = _send(w, "Spring tune ups", "Spring tune ups")
    assert sent["Subject"] == "Spring tune ups" and sent["In-Reply-To"] is None


def test_re_is_not_repeated(w):
    _send(w, "Hello", "Checking in")
    _their_email(w, "RE: Re: Checking in", "<abc@mail.gmail.example>")
    assert _send(w, "Thanks", "Thanks")["Subject"] == "Re: Checking in"


def test_odd_references_are_dropped(w):
    _send(w, "Hello", "Checking in")
    _their_email(w, "Re: Checking in", "<abc@mail.gmail.example>", references="junk <ok@x.example> <bad id@x> <>")
    sent = _send(w, "Thanks", "Thanks")
    assert sent["References"] == "<ok@x.example> <abc@mail.gmail.example>"


def test_their_email_without_a_message_id_still_gets_the_subject(w):
    _send(w, "Hello", "Checking in")
    _their_email(w, "Re: Checking in", "")
    sent = _send(w, "Thanks", "Thanks")
    assert sent["Subject"] == "Re: Checking in" and sent["In-Reply-To"] is None

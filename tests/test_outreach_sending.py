"""Outreach (2026-11-21): sending accepted drafts (local outbox and Gmail), once per recipient, with send time rechecks;
integrations.db v2 (Gmail connection)."""

from __future__ import annotations

import base64
import email
import email.policy
import json
import sqlite3

import pytest
from cryptography.fernet import Fernet

from gambit.integrations import providers as p
from gambit.integrations.config import load as load_integrations
from gambit.integrations.http import ProviderError
from gambit.integrations.service import Calendars
from gambit.integrations.store import IntegrationsStore
from gambit.outreach import runs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.sending import GmailAdapter, LocalOutbox, ProviderTimeout, adapter_for, resolve_uncertain, send_accepted
from gambit.outreach.sources import fixture_candidates, fixture_fetcher
from gambit.outreach.store import OutreachStore
from test_outreach_runs import LIMITS, SENDER, make_inputs

KEY = Fernet.generate_key().decode()


def unsub(email_addr):
    return "https://solwise.example/u/tok"


@pytest.fixture
def env(tmp_path):
    from gambit.insights.ledger import AiLedger
    store = OutreachStore(tmp_path / "o.db")
    store.save_sender("alice", **SENDER)
    config = OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo", "GAMBIT_OUTREACH_OUTBOX_DIR": str(tmp_path / "outbox")})
    deps = runs.RunDeps(config=config, ledger=AiLedger(tmp_path / "ai.db"), limits=LIMITS,
                        candidates=lambda i: fixture_candidates(config.fixtures_dir, i), fetcher_factory=fixture_fetcher(config.fixtures_dir))
    run = store.create_run("alice", make_inputs())
    runs.execute("alice", run, store=store, deps=deps)
    return store, config, run, tmp_path


def accept_all(store, run):
    for d in store.drafts("alice", run):
        store.set_draft("alice", d["id"], status="accepted")


def send(store, config, run, adapter):
    return send_accepted("alice", run, store=store, adapter=adapter, sender=store.sender("alice"),
                         inputs=make_inputs(), unsubscribe_url=unsub)


def test_outbox_writes_eml_with_headers(env):
    store, config, run, tmp = env
    first = store.drafts("alice", run)[0]
    store.set_draft("alice", first["id"], status="accepted")
    summary = send(store, config, run, LocalOutbox(config.outbox_dir, "alice"))
    assert summary.sent == 1 and summary.held == summary.failed == summary.uncertain == 0
    files = list((tmp / "outbox").rglob("*.eml"))
    assert len(files) == 1
    msg = email.message_from_bytes(files[0].read_bytes(), policy=email.policy.default)
    assert msg["To"] == first["contact_email"]
    assert msg["List-Unsubscribe"] == "<https://solwise.example/u/tok>"
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert "This email is an advertisement from Clear View Windows" in msg.get_content()
    assert store.draft("alice", first["id"])["status"] == "sent"
    assert {d["status"] for d in store.drafts("alice", run)[1:]} == {"proposed"}


def test_send_twice_sends_once(env):
    store, config, run, tmp = env
    accept_all(store, run)
    outbox = LocalOutbox(config.outbox_dir, "alice")
    assert send(store, config, run, outbox).sent == 3
    assert send(store, config, run, outbox).sent == 0
    assert len(list((tmp / "outbox").rglob("*.eml"))) == 3


def test_suppressed_at_send_time(env):
    store, config, run, tmp = env
    accept_all(store, run)
    target = store.drafts("alice", run)[0]
    store.suppress("alice", target["contact_email"], "unsubscribe")
    summary = send(store, config, run, LocalOutbox(config.outbox_dir, "alice"))
    assert summary.sent == 2 and summary.held == 1
    held = store.draft("alice", target["id"])
    assert held["status"] == "held" and any("unsubscribed" in x for x in held["problems"])


class TimeoutAdapter:
    from_addr = "sam@clearview.example"

    def send(self, msg, key):
        raise ProviderTimeout("timeout")


def test_timeout_marks_uncertain_then_resolve(env):
    store, config, run, tmp = env
    d = store.drafts("alice", run)[0]
    store.set_draft("alice", d["id"], status="accepted")
    assert send(store, config, run, TimeoutAdapter()).uncertain == 1
    assert store.draft("alice", d["id"])["status"] == "uncertain"
    assert store.contacted("alice", d["contact_email"])   # never retried silently
    resolve_uncertain("alice", d["id"], "retry", store=store)
    assert store.draft("alice", d["id"])["status"] == "accepted" and not store.contacted("alice", d["contact_email"])
    send(store, config, run, TimeoutAdapter())
    resolve_uncertain("alice", d["id"], "sent", store=store)
    assert store.draft("alice", d["id"])["status"] == "sent"


def test_live_mode_requires_gmail(tmp_path):
    live = OutreachConfig.from_env({"GAMBIT_OUTREACH_OUTBOX_DIR": str(tmp_path)})
    assert adapter_for(live, None, "alice") is None
    demo = OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo", "GAMBIT_OUTREACH_OUTBOX_DIR": str(tmp_path)})
    assert isinstance(adapter_for(demo, None, "alice"), LocalOutbox)


class Reply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *e):
        return False

    def read(self, n=-1):
        return json.dumps(self.data).encode()


class Google:
    def __init__(self):
        self.calls = []

    def __call__(self, request, timeout=None):
        self.calls.append(request)
        if request.full_url.startswith(p.GOOGLE_TOKEN):
            payload = base64.urlsafe_b64encode(json.dumps({"email": "sam@clearview.example"}).encode()).decode().rstrip("=")
            return Reply({"access_token": "at", "refresh_token": "rt", "expires_in": 3600,
                          "scope": "openid email https://www.googleapis.com/auth/gmail.send", "id_token": f"x.{payload}.y"})
        return Reply({"id": "gmail-msg-1"})


def calendars(tmp_path, opener):
    config = load_integrations({"GAMBIT_INTEGRATIONS_KEY": KEY, "GOOGLE_OAUTH_CLIENT_ID": "g", "GOOGLE_OAUTH_CLIENT_SECRET": "s"})
    store = IntegrationsStore(KEY, tmp_path / "integrations.db")
    return Calendars(config, lambda: store, lambda: opener)


def test_gmail_connect_and_send_uses_raw_and_token(env):
    store, config, run, tmp = env
    google = Google()
    cal = calendars(tmp, google)
    assert cal.offered("gmail")
    url, verifier = cal.start("gmail", "https://solwise.example/cb", "state1")
    assert "gmail.send" in url and "calendar" not in url
    cal.finish("alice", "gmail", "code", "https://solwise.example/cb", verifier)
    adapter = adapter_for(OutreachConfig.from_env({"GAMBIT_OUTREACH_OUTBOX_DIR": str(tmp)}), cal, "alice")
    assert isinstance(adapter, GmailAdapter) and adapter.from_addr == "sam@clearview.example"
    d = store.drafts("alice", run)[0]
    store.set_draft("alice", d["id"], status="accepted")
    assert send(store, config, run, adapter).sent == 1
    req = google.calls[-1]
    assert req.full_url == "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
    assert req.get_header("Authorization") == "Bearer at"
    raw = base64.urlsafe_b64decode(json.loads(req.data)["raw"] + "==")
    assert email.message_from_bytes(raw)["From"].endswith("<sam@clearview.example>")
    assert store.send_record("alice", d["id"])["message_id"] == "gmail-msg-1"


def test_gmail_exchange_requires_send_scope():
    class NoScope(Google):
        def __call__(self, request, timeout=None):
            return Reply({"access_token": "at", "expires_in": 3600, "scope": "openid email"})
    with pytest.raises(ProviderError) as e:
        p.gmail_exchange(NoScope(), "g", "s", "code", "https://x/cb", "v")
    assert e.value.code == "denied"


def test_v1_store_migrates_to_v2(tmp_path):
    path = tmp_path / "integrations.db"
    with sqlite3.connect(path) as conn:
        from gambit.integrations import store as s
        conn.executescript(s._SCHEMA_V1)
        conn.execute("INSERT INTO connections (owner_id, provider, access_sealed, expires_at, connected_at) VALUES "
                     "('alice', 'google', 'x', 1, 'now')")
    IntegrationsStore(KEY, path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        assert conn.execute("SELECT owner_id FROM connections").fetchall() == [("alice",)]
        conn.execute("INSERT INTO connections (owner_id, provider, access_sealed, expires_at, connected_at) VALUES "
                     "('alice', 'gmail', 'y', 1, 'now')")


class BrokenAdapter:
    from_addr = "sam@clearview.example"
    name = "broken"

    def send(self, msg, key):
        raise OSError("disk full")


def test_unexpected_send_error_marks_uncertain_not_stuck(env):
    store, config, run, tmp = env
    d = store.drafts("alice", run)[0]
    store.set_draft("alice", d["id"], status="accepted")
    summary = send(store, config, run, BrokenAdapter())
    assert summary.uncertain == 1 and store.draft("alice", d["id"])["status"] == "uncertain"


def test_restart_moves_submitting_to_uncertain(env):
    store, config, run, tmp = env
    d = store.drafts("alice", run)[0]
    store.set_draft("alice", d["id"], status="accepted")
    assert store.claim_send("alice", d["id"], "k-restart")
    runs.recover(store)
    assert store.draft("alice", d["id"])["status"] == "uncertain"


def test_gmail_unreadable_success_or_5xx_is_uncertain_not_failed():
    from gambit.outreach.sending import ProviderRejected

    class Cal:
        def __init__(self, err):
            self.err = err

        def send_gmail(self, owner, raw):
            raise self.err

    import email.message as em
    msg = em.EmailMessage()
    msg.set_content("x")
    for err in (ProviderError("malformed"), ProviderError("failed", 503)):
        with pytest.raises(ProviderTimeout):
            GmailAdapter(Cal(err), "alice", "a@b.example").send(msg, "k")
    with pytest.raises(ProviderRejected):
        GmailAdapter(Cal(ProviderError("denied", 400)), "alice", "a@b.example").send(msg, "k")

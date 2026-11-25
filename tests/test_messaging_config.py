"""Messaging settings (project 2): sealing, demo/live mode, per-agency credentials via the admin command."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from gambit.crm.admin import main as admin
from gambit.messaging.config import MessagingConfig, MessagingConfigError
from gambit.messaging.secrets import Sealer

KEY = Fernet.generate_key().decode()


def test_seal_round_trip_and_mask():
    s = Sealer(KEY)
    sealed = s.seal("secret-token")
    assert sealed != "secret-token" and s.open(sealed) == "secret-token"
    assert Sealer.mask("AC1234567890") == "********7890"
    assert Sealer.mask("") == ""


def test_live_needs_key_reply_domain_public_url():
    base = {"GAMBIT_MESSAGING_MODE": "live", "GAMBIT_INTEGRATIONS_KEY": KEY, "GAMBIT_SES_REPLY_DOMAIN": "reply.example.com",
            "GAMBIT_PUBLIC_URL": "https://solwise.example"}
    assert MessagingConfig.from_env(base).mode == "live"
    for missing in ("GAMBIT_INTEGRATIONS_KEY", "GAMBIT_SES_REPLY_DOMAIN", "GAMBIT_PUBLIC_URL"):
        with pytest.raises(MessagingConfigError):
            MessagingConfig.from_env({k: v for k, v in base.items() if k != missing})


def test_off_unless_asked_for():
    assert MessagingConfig.from_env({}).mode == "off"
    assert MessagingConfig.from_env({"GAMBIT_DEPLOY_ENV": "production"}).mode == "off"   # the live server starts as before
    assert MessagingConfig.from_env({"GAMBIT_MESSAGING_MODE": "demo"}).mode == "demo"
    with pytest.raises(MessagingConfigError):
        MessagingConfig.from_env({"GAMBIT_MESSAGING_MODE": "sometimes"})


def test_set_messaging_stores_sealed_and_show_masks(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_KEY", KEY)
    monkeypatch.setenv("MY_TWILIO_TOKEN", "tok-very-secret-123")
    db = str(tmp_path / "crm.db")
    assert admin(["--db", db, "new-agency", "--name", "A", "--owner-email", "o@a.com"]) == 0
    assert admin(["--db", db, "set-messaging", "--agency", "1", "--twilio-sid", "AC00000000000000000000000000000001",
                  "--twilio-token", "env:MY_TWILIO_TOKEN", "--sender-domain", "agency.example",
                  "--sender-email", "alerts@agency.example"]) == 0
    assert admin(["--db", db, "show-messaging", "--agency", "1"]) == 0
    out = capsys.readouterr().out
    assert "tok-very-secret-123" not in out and "set" in out and "agency.example" in out
    assert b"tok-very-secret-123" not in (tmp_path / "crm.db").read_bytes()


def test_set_messaging_without_key_refused(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GAMBIT_INTEGRATIONS_KEY", raising=False)
    db = str(tmp_path / "crm.db")
    admin(["--db", db, "new-agency", "--name", "A", "--owner-email", "o@a.com"])
    assert admin(["--db", db, "set-messaging", "--agency", "1", "--twilio-token", "plain"]) == 1

"""Rotating the unsubscribe secret (2026-12-13).

After a rotation the old secret moves to GAMBIT_OUTREACH_OPTOUT_SECRET_PREVIOUS. New links are signed with the new
secret. A link from an email sent before the rotation still unsubscribes, but only an address the business really
emailed, so whoever holds the old secret cannot unsubscribe anyone else. Lead audit links never accept the old secret. A
link that does not work says how to stop the emails."""

from __future__ import annotations

import sqlite3

import pytest
from test_outreach_web import OutEnv, text

from gambit.outreach.config import OutreachConfig
from gambit.outreach.optout import make_audit_token, make_token, read_token, read_token_rotated

NEW, OLD, OLDER = "a" * 64, "b" * 64, "c" * 64


def test_a_token_reads_with_the_current_secret_or_a_previous_one():
    assert read_token_rotated(make_token("o", "x@y.example", NEW), NEW, (OLD,)) == ("o", "x@y.example", True)
    assert read_token_rotated(make_token("o", "x@y.example", OLDER), NEW, (OLD, OLDER)) == ("o", "x@y.example", False)
    assert read_token_rotated(make_token("o", "x@y.example", "z" * 64), NEW, (OLD,)) is None
    assert read_token_rotated("00.11", NEW, (OLD,)) is None
    assert read_token(make_token("o", "x@y.example", OLD), NEW) is None   # the plain reader is unchanged


def test_the_previous_secrets_setting_is_read_and_cleaned():
    cfg = OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo", "GAMBIT_OUTREACH_OPTOUT_SECRET": NEW,
                                   "GAMBIT_OUTREACH_OPTOUT_SECRET_PREVIOUS": f" {OLD}, ,{NEW},{OLD},{OLDER}"})
    assert cfg.optout_secret == NEW and cfg.optout_previous == (OLD, OLDER)   # blanks, repeats and the current one dropped
    assert OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}).optout_previous == ()


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path, {"GAMBIT_OUTREACH_OPTOUT_SECRET": NEW, "GAMBIT_OUTREACH_OPTOUT_SECRET_PREVIOUS": OLD})


def emailed(env, owner, address):
    store = env.app.config["OUTREACH_STORE"]()
    with sqlite3.connect(store.path) as conn:
        conn.execute("INSERT INTO sends (owner_id, draft_id, send_key, recipient, status, created_at) VALUES (?, 1, ?, ?, 'sent', '2026-12-01')",
                     (owner, f"k-{address}", address))
    return store


def test_a_new_link_unsubscribes(env):
    anon = env.app.test_client()
    link = f"/u/{make_token('alice', 'new@shop.example', NEW)}"
    assert anon.get(link).status_code == 200
    assert anon.post(link).status_code == 200
    assert env.app.config["OUTREACH_STORE"]().is_suppressed("alice", "new@shop.example")


def test_an_old_link_still_unsubscribes_an_address_that_was_emailed(env):
    store = emailed(env, "alice", "old@shop.example")
    anon = env.app.test_client()
    link = f"/u/{make_token('alice', 'old@shop.example', OLD)}"
    assert anon.get(link).status_code == 200 and "Unsubscribe" in text(anon.get(link))
    assert anon.post(link, data={"List-Unsubscribe": "One-Click"}).status_code == 200   # the mail provider's one click
    assert store.is_suppressed("alice", "old@shop.example")


def test_the_old_secret_cannot_unsubscribe_an_address_that_was_never_emailed(env):
    anon = env.app.test_client()
    link = f"/u/{make_token('alice', 'stranger@shop.example', OLD)}"
    response = anon.post(link)
    assert response.status_code == 404
    assert not env.app.config["OUTREACH_STORE"]().is_suppressed("alice", "stranger@shop.example")
    page = text(response)
    assert "does not work" in page and "reply to the email you received" in page   # how to stop the emails anyway


def test_a_broken_link_says_how_to_stop_the_emails(env):
    response = env.app.test_client().get("/u/00.11")
    assert response.status_code == 404 and "unsubscribe" in text(response).lower()


def test_lead_audit_links_never_accept_the_old_secret(tmp_path):
    from test_one_product import ENV
    from test_outreach_pro_web import add_lead, owner_of
    from test_outreach_web import setup_run

    lift = OutEnv(tmp_path, extra_env={**ENV, "GAMBIT_AGENCY_SIGNUP": "open", "GAMBIT_OUTREACH_OPTOUT_SECRET": NEW,
                                       "GAMBIT_OUTREACH_OPTOUT_SECRET_PREVIOUS": OLD})
    client = lift.signed_in("owner@agency.com")
    _csrf, run_id = setup_run(lift, client)
    owner, store = owner_of(lift, run_id)
    pid, _ = add_lead(store, owner, run_id, email="office@altec.example")
    emailed(lift, owner, "office@altec.example")
    anon = lift.app.test_client()
    current = lift.app.config["OUTREACH_OPTOUT_SECRET"]()
    assert anon.get(f"/a/{make_audit_token(owner, pid, current)}").status_code == 200   # the page exists
    assert anon.get(f"/a/{make_audit_token(owner, pid, OLD)}").status_code == 404      # but not with the old secret

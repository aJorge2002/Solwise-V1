"""Results pages (project 6): the Retell webhook route, the client's report page, AI calls in the inbox, set-retell."""

from __future__ import annotations

import json

import pytest
from test_agency_web import AgencyEnv, text
from test_results import KEY, NUMBER, RETELL, event, signed

from gambit.messaging import numbers
from gambit.results import retell


@pytest.fixture
def env(tmp_path):
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    rt = env.app.config["MESSAGING_RUNTIME"]
    numbers.buy(rt, actor, agency, c, NUMBER)
    with rt.crm.transaction() as conn:
        conn.execute("UPDATE phone_numbers SET retell_number = ?", (RETELL,))
    retell.set_key(rt.crm, rt.sealer, agency, KEY)
    return client, agency, actor, c, rt


def test_retell_hook_verifies_and_stores(env, world):
    client, _agency, _actor, c, _rt = world
    caller = env.app.test_client()
    body = json.dumps(event())
    assert caller.post("/hooks/retell", data=body, headers={"x-retell-signature": signed(body, "nope")}).status_code == 403
    response = caller.post("/hooks/retell", data=body, headers={"x-retell-signature": signed(body),
                                                                "Content-Type": "application/json"})
    assert response.status_code == 200
    conv = env.svc.store.connect().execute("SELECT id FROM conversations").fetchone()[0]
    assert "Wants a quote for a water heater." in text(client.get(f"/agency/c/{c}/inbox/{conv}"))


def test_report_page_settings_and_send(env, world):
    client, agency, _actor, c, _rt = world
    page = text(client.get(f"/agency/c/{c}/report?period=month"))
    assert "Calls the business missed" in page and "What it cost" in page
    client.post(f"/agency/c/{c}/report", data={"csrf": env.csrf(client), "op": "settings", "summary_email":
                                                "owner@valley.example", "report_email": "owner@valley.example",
                                                "monthly": "1"})
    assert "owner@valley.example" in text(client.get(f"/agency/c/{c}/report"))
    client.post(f"/agency/c/{c}/report", data={"csrf": env.csrf(client), "op": "send", "start": "2026-11-01",
                                                "end": "2026-12-01"})
    assert env.svc.store.connect().execute("SELECT COUNT(*) FROM outbox WHERE channel = 'notify_email'").fetchone()[0] == 1
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    staff_page = text(staff.get(f"/agency/c/{c}/report"))
    assert "Calls the business missed" in staff_page and "What it cost" not in staff_page
    assert client.post(f"/agency/c/{c}/report", data={"op": "send"}).status_code == 403


def test_set_retell_admin_command(tmp_path, monkeypatch, capsys):
    from cryptography.fernet import Fernet

    from gambit.crm.admin import main as admin
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("MY_RETELL", "retell-secret-123")
    db = str(tmp_path / "crm.db")
    admin(["--db", db, "new-agency", "--name", "A", "--owner-email", "o@a.com"])
    assert admin(["--db", db, "set-retell", "--agency", "1", "--key", "env:MY_RETELL"]) == 0
    assert b"retell-secret-123" not in (tmp_path / "crm.db").read_bytes()
    assert "retell-secret-123" not in capsys.readouterr().out


def test_set_messaging_saves_the_aws_account(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet

    from gambit.crm.admin import main as admin
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_KEY", Fernet.generate_key().decode())
    db = str(tmp_path / "crm.db")
    admin(["--db", db, "new-agency", "--name", "A", "--owner-email", "o@a.com"])
    assert admin(["--db", db, "set-messaging", "--agency", "1", "--aws-account", "123456789012"]) == 0
    import sqlite3
    assert sqlite3.connect(db).execute("SELECT aws_account_id FROM agency_messaging").fetchone()[0] == "123456789012"

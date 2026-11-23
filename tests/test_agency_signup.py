"""Open agency sign-up (2026-11-23, owner: "make the site live so anyone that signs up can use the agency portion").
With GAMBIT_AGENCY_SIGNUP=open, any signed-in user who is not yet in an agency can start one and becomes its owner.
Without it, the Agency area stays invite-only as before."""

from __future__ import annotations

import pytest
from test_agency_web import AgencyEnv, text


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_AGENCY_SIGNUP": "open"})


def test_anyone_signed_in_can_start_an_agency(env):
    client = env.signed_in("newcomer@shop.example")
    assert ">Clients<" in text(client.get("/workspace"))   # the sidebar invites them in
    page = text(client.get("/agency"))
    assert "Start your agency" in page
    response = client.post("/agency/start", data={"csrf": env.csrf(client), "name": "Newcomer Marketing"})
    assert response.status_code == 302
    rows = env.svc.store.connect().execute("SELECT a.name, m.email, m.role FROM agencies a JOIN members m ON "
                                           "m.agency_id = a.id").fetchall()
    assert [tuple(r) for r in rows] == [("Newcomer Marketing", "newcomer@shop.example", "owner")]
    assert "Start your agency" not in text(client.get("/agency"))


def test_one_agency_per_person_and_a_name_is_needed(env):
    client = env.signed_in("newcomer@shop.example")
    assert "Start your agency" in text(client.get("/agency"))
    client.post("/agency/start", data={"csrf": env.csrf(client), "name": ""})
    assert env.svc.store.connect().execute("SELECT COUNT(*) FROM agencies").fetchone()[0] == 0
    client.post("/agency/start", data={"csrf": env.csrf(client), "name": "One"})
    client.post("/agency/start", data={"csrf": env.csrf(client), "name": "Two"})
    assert env.svc.store.connect().execute("SELECT COUNT(*) FROM agencies").fetchone()[0] == 1


def test_start_needs_sign_in_and_csrf(env):
    visitor = env.app.test_client()
    assert visitor.post("/agency/start", data={"name": "X"}).status_code in (302, 403, 404)
    client = env.signed_in("newcomer@shop.example")
    assert client.post("/agency/start", data={"name": "X"}).status_code == 403


def test_closed_by_default(tmp_path):
    closed = AgencyEnv(tmp_path)
    client = closed.signed_in("someone@x.example")
    assert client.get("/agency").status_code == 404
    assert client.post("/agency/start", data={"csrf": closed.csrf(client), "name": "X"}).status_code == 404
    assert ">Clients<" not in text(client.get("/workspace"))

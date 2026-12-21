"""Agency pages (project 1): hidden without membership, private and agency-scoped, CSRF, paywall exemption, flows."""

from __future__ import annotations

import csv
import io

import pytest
from test_auth import AUTH_ENV, FakeAuthClient

from gambit.crm.access import Actor
from gambit.crm.service import CrmService
from gambit.crm.store import CrmStore
from gambit.web.app import create_app


def text(response):
    return response.get_data(as_text=True)


class AgencyEnv:
    def __init__(self, tmp_path, extra_env=None, auth=True):
        self.crm_path = tmp_path / "crm.db"
        holder: dict = {}

        def auth_factory(cfg):
            holder.setdefault("client", FakeAuthClient(cfg))
            return holder["client"]

        self.holder = holder
        env = {**(AUTH_ENV if auth else {}), "GAMBIT_AUTO_SAVE": "off", "GAMBIT_CRM_DB_PATH": str(self.crm_path),
               **(extra_env or {})}
        self.app = create_app(
            db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), books_db_path=str(tmp_path / "books.db"),
            ai_db_path=str(tmp_path / "ai.db"), auth_client_factory=auth_factory, environ=env)
        self.app.testing = True
        self.svc = CrmService(CrmStore(self.crm_path))

    def signed_in(self, email_addr):
        client = self.app.test_client()
        client.get("/login")
        with client.session_transaction() as sess:
            csrf = sess["csrf"]
        client.post("/signup", data={"csrf": csrf, "email": email_addr, "password": "longenough"})
        self.holder["client"].confirm(email_addr)
        client.post("/login", data={"csrf": csrf, "email": email_addr, "password": "longenough"})
        return client

    @staticmethod
    def csrf(client):
        with client.session_transaction() as sess:
            return sess["csrf"]

    def owner_actor(self, client, email_addr):
        client.get("/agency")   # signing in to the area claims the membership
        rows = self.svc.store.connect().execute("SELECT user_id FROM members WHERE email = ?", (email_addr,)).fetchone()
        return Actor.user(rows[0])


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path)


@pytest.fixture
def owner(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    return client, agency, actor


def test_hidden_and_404_without_membership(env):
    client = env.signed_in("someone@x.com")
    assert client.get("/agency").status_code == 404
    page = text(client.get("/workspace"))
    assert ">Clients<" not in page and "/agency" not in page


def test_404_with_accounts_off(tmp_path):
    env = AgencyEnv(tmp_path, auth=False)
    assert env.app.test_client().get("/agency").status_code == 404


def test_signed_out_goes_to_login(env):
    response = env.app.test_client().get("/agency")
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_member_sees_nav_and_list(env, owner):
    client, agency, actor = owner
    env.svc.create_client(actor, agency, name="Acme Plumbing", phase="free_week")
    page = text(client.get("/agency"))
    assert "Acme Plumbing" in page and "Free week" in page
    assert 'href="/agency"' in text(client.get("/workspace"))
    assert client.get("/agency").headers["Cache-Control"] == "no-store"


def test_other_agency_client_404_on_every_route(env, owner):
    client, agency, actor = owner
    other = env.svc.create_agency("Other", "boss@other.com")
    boss_client = env.signed_in("boss@other.com")
    boss = env.owner_actor(boss_client, "boss@other.com")
    foreign = env.svc.create_client(boss, other, name="Secret Co")
    contact = env.svc.create_contact(boss, other, foreign, first_name="Hidden")
    for url in (f"/agency/c/{foreign}", f"/agency/c/{foreign}/contacts", f"/agency/c/{foreign}/contacts/{contact}",
                f"/agency/c/{foreign}/import", f"/agency/c/{foreign}/settings"):
        response = client.get(url)
        assert response.status_code == 404, url
        assert "Secret Co" not in text(response) and "Hidden" not in text(response)
    csrf = env.csrf(client)
    assert client.post(f"/agency/c/{foreign}/phase", data={"csrf": csrf, "phase": "retainer"}).status_code == 404


def test_post_needs_csrf(env, owner):
    client, agency, actor = owner
    assert client.post("/agency/clients/new", data={"name": "X"}).status_code == 403


def test_create_client_with_default_template_shows_checklist(env, owner):
    client, agency, actor = owner
    [tpl] = env.svc.list_templates(actor, agency)
    response = client.post("/agency/clients/new", data={"csrf": env.csrf(client), "name": "Acme", "phase": "free_week",
                                                        "timezone": "America/Los_Angeles", "template_id": str(tpl["id"])})
    assert response.status_code == 302
    page = text(client.get(response.headers["Location"].removesuffix("/setup") + "/about"))
    assert "Acme" in page and "AI receptionist on missed calls" in page and "Monthly retainer" in page


def test_checklist_and_phase_posts(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    item = env.svc.add_checklist_item(actor, agency, c, phase="free_week", title="Google profile cleanup")
    csrf = env.csrf(client)
    client.post(f"/agency/c/{c}/checklist/{item}", data={"csrf": csrf, "done": "1"})
    client.post(f"/agency/c/{c}/phase", data={"csrf": csrf, "phase": "free_week"})
    got = env.svc.get_client(actor, agency, c)
    assert got["phase"] == "free_week" and env.svc.checklist(actor, agency, c)["free_week"][0]["done_at"]


def test_contact_create_duplicate_message(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    csrf = env.csrf(client)
    client.post(f"/agency/c/{c}/contacts/new", data={"csrf": csrf, "first_name": "Ann", "email": "ann@x.com"})
    response = client.post(f"/agency/c/{c}/contacts/new", data={"csrf": csrf, "first_name": "Ann", "email": "ANN@x.com"},
                           follow_redirects=True)
    assert "already exists" in text(response)
    assert env.svc.list_contacts(actor, agency, c)[1] == 1


def test_contact_page_note_consent_and_bulk(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    cid = env.svc.create_contact(actor, agency, c, first_name="Ann", email="ann@x.com")
    tag = env.svc.create_tag(actor, agency, c, name="VIP")
    csrf = env.csrf(client)
    client.post(f"/agency/c/{c}/contacts/{cid}/note", data={"csrf": csrf, "body": "Wants a quote"})
    client.post(f"/agency/c/{c}/contacts/{cid}/consent", data={"csrf": csrf, "channel": "sms", "status": "opted_out",
                                                               "source": "phone", "evidence": "Asked us to stop"})
    client.post(f"/agency/c/{c}/contacts", data={"csrf": csrf, "ids": [str(cid)], "add_tag": str(tag)})
    page = text(client.get(f"/agency/c/{c}/contacts/{cid}"))
    assert "Wants a quote" in page and "Opted out" in page and "VIP" in page


def _csv(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


def test_import_preview_then_confirm(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    data = _csv([["Name", "Email"], ["Ann Lee", "ann@x.com"], ["Bo Diaz", "bo@x.com"]])
    response = client.post(f"/agency/c/{c}/import", data={"csrf": env.csrf(client), "file": (io.BytesIO(data), "list.csv")},
                           content_type="multipart/form-data")
    page = text(response)
    assert response.status_code == 200 and "2 new" in page
    token = page.split('name="token" value="')[1].split('"')[0]
    response = client.post(f"/agency/c/{c}/import/confirm", data={"csrf": env.csrf(client), "token": token,
                                                                 "map_0": "full_name", "map_1": "email"})
    assert response.status_code == 302
    assert env.svc.list_contacts(actor, agency, c)[1] == 2


def test_export_staff_404_owner_csv(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    env.svc.create_contact(actor, agency, c, first_name="Ann", email="ann@x.com")
    response = client.post(f"/agency/c/{c}/export", data={"csrf": env.csrf(client)})
    assert response.status_code == 200 and response.mimetype == "text/csv"
    assert response.data.startswith(b"\xef\xbb\xbf") and b"ann@x.com" in response.data
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.post(f"/agency/c/{c}/export", data={"csrf": env.csrf(staff)}).status_code == 404


def test_not_behind_paywall(tmp_path):
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_PAYWALL": "1"})
    env.svc.create_agency("A", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    response = client.get("/agency")
    assert response.status_code == 200, response.headers.get("Location")


def test_stale_switcher_client_cleared(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Gone Soon")
    client.get(f"/agency/c/{c}")
    env.svc.delete_client(actor, agency, c, confirm_name="Gone Soon")
    response = client.get("/agency")
    assert response.status_code == 200 and "Gone Soon" not in text(response)
    with client.session_transaction() as sess:
        assert str(c) not in str(sess.get("agency_client", {}))


def test_approvals_page_approve(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    bot = Actor.agent(env.svc.register_agent(actor, agency, name="Bot", purpose="", allowed_actions=["client.archive"]))
    from gambit.crm.service import Queued
    with pytest.raises(Queued) as q:
        env.svc.archive_client(bot, agency, c)
    page = text(client.get("/agency/approvals"))
    assert "Bot" in page and "Archive clients" in page and "client.archive" not in page
    client.post("/agency/approvals", data={"csrf": env.csrf(client), "approval_id": str(q.value.approval_id),
                                           "decision": "approve"})
    assert env.svc.get_client(actor, agency, c)["archived_at"]


def test_activity_and_agents_pages(env, owner):
    client, agency, actor = owner
    env.svc.create_client(actor, agency, name="Acme")
    assert "client.create" in text(client.get("/agency/activity")) or "Acme" in text(client.get("/agency/activity"))
    csrf = env.csrf(client)
    client.post("/agency/agents", data={"csrf": csrf, "op": "register", "name": "Lead bot", "purpose": "tags leads",
                                        "actions": ["contact.create", "note.create"]})
    assert "Lead bot" in text(client.get("/agency/agents"))


def test_existing_owner_pages_unchanged(env):
    client = env.signed_in("plain@owner.com")
    assert client.get("/workspace").status_code == 200
    assert "Agency" not in text(client.get("/workspace")).split("Plan and act")[0][-400:]

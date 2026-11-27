"""Phase 2 CRM safety for open sign-up (2026-11-23): the owner suspends an agency, new agencies have limits for 14 days,
and visitors can report a public page."""

from __future__ import annotations

import pytest
from agency_support import Clock, make_service, member
from test_agency_web import AgencyEnv, text

from gambit.crm import admin
from gambit.crm import service as service_mod
from gambit.crm.errors import Invalid


@pytest.fixture
def world(tmp_path):
    clock = Clock()
    svc = make_service(tmp_path, clock)
    a = svc.create_agency("Agency A", "owner@a.com")
    owner = member(svc, a, "owner@a.com", "owner")
    return svc, a, owner, clock, tmp_path / "crm.db"


# ---------------------------------------------------------------- 11. suspend
def test_phase2_suspend_and_unsuspend_with_the_admin_command(world, capsys):
    svc, a, owner, _clock, path = world
    assert svc.agency_active(a) and not svc.agency_active(999)
    assert admin.main(["--db", str(path), "suspend-agency", "--agency", str(a), "--reason", "spam pages"]) == 0
    assert not svc.agency_active(a) and svc.agency_status(a)["reason"] == "spam pages"
    assert admin.main(["--db", str(path), "unsuspend-agency", "--agency", str(a)]) == 0
    assert svc.agency_active(a)
    assert "agency.suspend" in [r["action"] for r in svc.activity(owner, a)]


def test_phase2_suspended_agency_sends_nothing(world):
    svc, a, owner, _clock, _path = world
    c = svc.create_client(owner, a, name="Acme")
    svc.suspend_agency(a)
    with pytest.raises(Invalid):
        svc._run(owner, a, "message.send", client_id=c, apply=lambda conn, batch, p: "sent")
    svc.create_contact(owner, a, c, first_name="Ann")   # the CRM itself keeps working
    svc.unsuspend_agency(a)
    assert svc._run(owner, a, "message.send", client_id=c, apply=lambda conn, batch, p: "sent") == "sent"


def test_phase2_public_address_names_its_agency(world):
    svc, a, owner, _clock, _path = world
    c = svc.create_client(owner, a, name="Valley Plumbing")
    slug = svc.get_client(owner, a, c)["slug"]
    for path in (f"/b/{slug}", f"/b/{slug}/repair", f"/f/{slug}/quote", f"/w/{slug}", f"/w/{slug}.js"):
        assert svc.agency_for_public_path(path) == a, path
    assert svc.agency_for_public_path("/b/nobody") is None and svc.agency_for_public_path("/pay/nothing") is None


def test_phase2_suspended_public_pages_say_not_available_and_members_see_a_notice(tmp_path):
    env = AgencyEnv(tmp_path)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    slug = env.svc.get_client(actor, agency, c)["slug"]
    env.svc.suspend_agency(agency)
    visitor = env.app.test_client()
    for url in (f"/b/{slug}", f"/f/{slug}/quote", f"/w/{slug}"):
        response = visitor.get(url)
        assert response.status_code == 404 and "not available" in text(response), url
    assert "Solwise has paused this agency" in text(client.get("/agency"))
    env.svc.unsuspend_agency(agency)
    assert "not available" not in text(visitor.get(f"/b/{slug}"))
    assert "Solwise has paused this agency" not in text(client.get("/agency"))


# ---------------------------------------------------------------- 12. limits for a new open sign-up agency
def test_phase2_new_agency_limits_and_the_owner_raises_them(world, capsys):
    svc, _a, _owner, clock, path = world
    assert (service_mod.NEW_MAX_CLIENTS, service_mod.NEW_MAX_CONTACTS, service_mod.NEW_AGENCY_DAYS) == (3, 500, 14)
    b = svc.create_agency("Newcomer", "new@b.com", limited=True)
    newcomer = member(svc, b, "new@b.com", "owner")
    clients = [svc.create_client(newcomer, b, name=f"C{n}") for n in range(3)]
    with pytest.raises(Invalid, match="up to 3 clients"):
        svc.create_client(newcomer, b, name="Fourth")
    assert admin.main(["--db", str(path), "set-limits", "--agency", str(b), "--clients", "5", "--contacts", "2"]) == 0
    svc.create_client(newcomer, b, name="Fourth")
    svc.create_contact(newcomer, b, clients[0], first_name="Ann")
    svc.create_contact(newcomer, b, clients[1], first_name="Bo")
    with pytest.raises(Invalid, match="up to 2 contacts"):
        svc.create_contact(newcomer, b, clients[0], first_name="Cy")
    out = svc.import_records(newcomer, b, clients[0], [{"row": 2, "first_name": "Di", "last_name": "", "company": "",
                                                        "email": "", "phone": "", "phone_ok": 1, "tags": [], "consent": {},
                                                        "fields": {}}], overwrite=False, consent_confirmed=False,
                             file_name="x.csv")
    assert out["created"] == 0 and "up to 2 contacts" in out["problems"][0]["message"]
    assert admin.main(["--db", str(path), "set-limits", "--agency", str(b), "--reset"]) == 0
    clock.now = "2026-12-07T12:00:00+00:00"   # 15 days later: no limits
    svc.create_client(newcomer, b, name="Fifth")
    svc.create_contact(newcomer, b, clients[0], first_name="Cy")


def test_phase2_default_contact_limit_is_500(world, monkeypatch):
    svc, *_ = world
    b = svc.create_agency("Newcomer", "new@b.com", limited=True)
    newcomer = member(svc, b, "new@b.com", "owner")
    c = svc.create_client(newcomer, b, name="C")
    with svc.transaction() as conn:
        conn.executemany("INSERT INTO contacts (agency_id, client_id, first_name, created_by, created_at, updated_at) "
                         "VALUES (?, ?, ?, 'test', 'now', 'now')", [(b, c, f"P{n}") for n in range(500)])
    with pytest.raises(Invalid, match="up to 500 contacts"):
        svc.create_contact(newcomer, b, c, first_name="One more")


def test_phase2_admin_made_agencies_and_customers_are_not_limited(world):
    svc, a, owner, _clock, _path = world
    for n in range(4):
        svc.create_client(owner, a, name=f"C{n}")   # made by the owner's command: no limit
    b = svc.create_agency("Newcomer", "new@b.com", limited=True)
    newcomer = member(svc, b, "new@b.com", "owner")
    c = svc.create_client(newcomer, b, name="C")
    svc.set_agency_limits(b, contacts=0)
    from gambit.crm.access import Actor
    with svc.transaction() as conn:   # a customer who writes in is never turned away
        svc._insert_contact(conn, "batch", Actor("system", "sms"), b, c, {"phone": "+15595550101", "phone_ok": 1}, "sms")


def test_phase2_open_sign_up_starts_a_limited_agency(tmp_path):
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_AGENCY_SIGNUP": "open"})
    client = env.signed_in("newcomer@shop.example")
    client.post("/agency/start", data={"csrf": env.csrf(client), "name": "Newcomer Marketing"})
    agency = env.svc.store.connect().execute("SELECT id FROM agencies").fetchone()[0]
    assert env.svc.agency_status(agency)["max_clients"] == 3


# ---------------------------------------------------------------- 13. report abuse
def test_phase2_report_abuse_form_stores_and_lists_for_the_owner(tmp_path, capsys):
    env = AgencyEnv(tmp_path)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner_client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner_client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    slug = env.svc.get_client(actor, agency, c)["slug"]
    visitor = env.app.test_client()
    page_url = f"https://solwise.org/b/{slug}"
    page = text(visitor.get("/report-abuse", query_string={"page": page_url}))
    assert "Report a page" in page and page_url in page
    csrf = env.csrf(visitor)
    response = visitor.post("/report-abuse", data={"csrf": csrf, "page": page_url, "reason": "scam",
                                                   "details": "Asks for card numbers", "email": "me@x.example"})
    assert response.status_code == 200 and "Thank you" in text(response)
    [report] = env.svc.abuse_reports()
    assert report["agency_id"] == agency and report["reason"] == "scam" and report["email"] == "me@x.example"
    assert admin.main(["--db", str(env.crm_path), "abuse-reports"]) == 0
    out = capsys.readouterr().out
    assert page_url in out and f"agency #{agency}" in out
    assert admin.main(["--db", str(env.crm_path), "close-abuse-report", "--id", str(report["id"])]) == 0
    assert env.svc.abuse_reports() == []


def test_phase2_report_abuse_needs_csrf_checks_input_and_is_rate_limited(tmp_path):
    env = AgencyEnv(tmp_path)
    visitor = env.app.test_client()
    visitor.get("/report-abuse")
    assert visitor.post("/report-abuse", data={"page": "https://solwise.org/b/x", "reason": "spam"}).status_code == 403
    csrf = env.csrf(visitor)
    bad = visitor.post("/report-abuse", data={"csrf": csrf, "page": "not a link", "reason": "spam"})
    assert bad.status_code == 400 and "Paste the address" in text(bad)
    assert visitor.post("/report-abuse", data={"csrf": csrf, "page": "https://solwise.org/b/x", "reason": "spam",
                                               "website": "bot"}).status_code == 400   # the hidden field
    codes = [visitor.post("/report-abuse", data={"csrf": csrf, "page": f"https://solwise.org/b/x{n}", "reason": "spam"}
                          ).status_code for n in range(7)]
    assert codes[:4] == [200] * 4 and codes[-1] == 429
    assert len(env.svc.abuse_reports()) <= 5


# ---------------------------------------------------------------- schema v7: additive, forward only
def test_phase2_v6_file_moves_to_v7_and_keeps_its_rows(tmp_path):
    from contextlib import closing

    from gambit.crm.store import SCHEMA_VERSION, CrmStore
    svc = make_service(tmp_path)
    a = svc.create_agency("Agency A", "owner@a.com")
    with closing(svc.store.connect()) as conn:   # make it a version 6 file again
        conn.execute("DROP TABLE agency_onboarding")   # 2026-11-27: and the v14 table (first run)
        conn.execute("DROP TABLE results_drafts")   # 2026-11-27: and the v14 table (first run)
        conn.execute("DROP TABLE agent_jobs")   # 2026-11-24: and the v13 table (agents)
        conn.execute("DROP TABLE ai_reply_quiet")   # 2026-11-24: and the v12 tables (Sol answers texts and chats)
        conn.execute("DROP TABLE ai_reply_jobs")
        conn.execute("DROP TABLE ai_reply_settings")
        conn.execute("DROP TABLE plan_signups")   # 2026-11-24: and the v11 tables (white label part 2)
        conn.execute("DROP TABLE agency_plans")
        conn.execute("DROP TABLE usage_invoices")
        conn.execute("DROP TABLE rebill_client_markups")
        conn.execute("DROP TABLE rebill_settings")
        conn.execute("DROP TABLE agency_slugs")
        conn.execute("DROP TABLE agency_domains")   # 2026-11-24: v10 tables too
        conn.execute("DROP TABLE agency_brand")
        conn.execute("DROP TABLE account_templates")   # 2026-11-24: v9 table too
        conn.execute("DROP TABLE webhook_deliveries")   # 2026-11-24: v8 tables too
        conn.execute("DROP TABLE workflow_hooks")
        conn.execute("DROP TABLE abuse_reports")
        conn.execute("DROP TABLE agency_controls")
        conn.execute("ALTER TABLE agency_messaging DROP COLUMN primary_profile_sid")
        conn.execute("PRAGMA user_version = 6")
    CrmStore(tmp_path / "crm.db", clock=Clock())
    with closing(svc.store.connect()) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 16
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"agency_controls", "abuse_reports"} <= tables
        assert "primary_profile_sid" in {r[1] for r in conn.execute("PRAGMA table_info(agency_messaging)")}
        assert conn.execute("SELECT name FROM agencies WHERE id = ?", (a,)).fetchone()[0] == "Agency A"
    assert svc.agency_active(a)


def test_phase2_v7_retell_call_ids_are_unique_per_agency(tmp_path):
    import sqlite3
    from contextlib import closing
    svc = make_service(tmp_path)
    a = svc.create_agency("Agency A", "owner@a.com")
    b = svc.create_agency("Agency B", "owner@b.com")
    owner_a, owner_b = member(svc, a, "owner@a.com", "owner"), member(svc, b, "owner@b.com", "owner")
    ca, cb = svc.create_client(owner_a, a, name="A1"), svc.create_client(owner_b, b, name="B1")
    with closing(svc.store.connect()) as conn:
        cols = [r[2] for r in conn.execute("PRAGMA index_info(ai_calls_retell)")]
        assert cols == ["agency_id", "retell_call_id"]
        insert = "INSERT INTO ai_calls (agency_id, client_id, retell_call_id, at) VALUES (?, ?, 'call-1', 'now')"
        conn.execute(insert, (a, ca))
        conn.execute(insert, (b, cb))   # the same id from another agency's Retell account is not a clash
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert, (a, ca))

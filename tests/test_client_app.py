"""Client phone app (project 8): a business owner (role "client") signs in on their phone, sees only their own business,
reads and answers the inbox, and marks jobs done. The app installs from the browser (web app manifest, offline page)."""

from __future__ import annotations

import pytest
from agency_support import Clock, make_service, setup_two_agencies
from test_agency_web import AgencyEnv, text

from gambit.crm.access import ROLE_ACTIONS, decide
from gambit.crm.errors import Forbidden, Invalid


# ---------------------------------------------------------------- the client role
def test_client_role_can_work_the_inbox_but_not_run_the_agency():
    allowed = ROLE_ACTIONS["client"]
    for action in ("message.read", "message.send", "appointment.update", "note.create", "contact.create", "contact.update"):
        assert decide(allowed, action, is_agent=False) == "allow", action
    for action in ("contact.delete", "contact.export", "messaging.setup", "capture.setup", "billing.manage", "member.manage",
                   "client.create", "workflow.manage"):
        assert decide(allowed, action, is_agent=False) == "deny", action


def test_a_client_member_never_sees_every_client(tmp_path):
    svc = make_service(tmp_path, Clock())
    a, _b, owner, _ = setup_two_agencies(svc)
    one = svc.create_client(owner, a, name="Valley Plumbing")
    svc.create_client(owner, a, name="Other Co")
    svc.add_member(a, "pat@valley.example", "client")   # added without a client: sees nothing, not everything
    svc.memberships_for("u-pat", "pat@valley.example", True)
    from gambit.crm.access import Actor
    pat = Actor.user("u-pat")
    assert svc.visible_clients(pat, a) == []
    svc.invite_client_user(owner, a, one, "pat@valley.example")
    assert [c["name"] for c in svc.visible_clients(pat, a)] == ["Valley Plumbing"]


def test_only_owners_and_admins_invite_and_emails_are_checked(tmp_path):
    svc = make_service(tmp_path, Clock())
    a, _b, owner, _ = setup_two_agencies(svc)
    one = svc.create_client(owner, a, name="Valley Plumbing")
    from agency_support import member
    staff = member(svc, a, "sam@a.com")
    with pytest.raises(Forbidden):
        svc.invite_client_user(staff, a, one, "pat@valley.example")
    with pytest.raises(Invalid):
        svc.invite_client_user(owner, a, one, "not an email")
    with pytest.raises(Invalid):
        svc.invite_client_user(owner, a, one, "sam@a.com")   # already a member with another role


# ---------------------------------------------------------------- the app
@pytest.fixture
def env(tmp_path):
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    from gambit.crm.access import Actor
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner_client = env.signed_in("owner@agency.com")
    owner = env.owner_actor(owner_client, "owner@agency.com")
    c = env.svc.create_client(owner, agency, name="Valley Plumbing")
    other = env.svc.create_client(owner, agency, name="Other Co")
    owner_client.post(f"/agency/c/{c}", data={"csrf": env.csrf(owner_client), "op": "invite_app",
                                               "email": "pat@valley.example"})
    pat = env.signed_in("pat@valley.example")
    ann = env.svc.create_contact(owner, agency, c, first_name="Ann", phone="559-555-0101", email="ann@x.example")
    rt = env.app.config["MESSAGING_RUNTIME"]
    env.svc.update_client(owner, agency, c, address="1 Main St, Fresno, CA 93721")
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO email_domains (agency_id, client_id, domain, from_name, status, created_at) VALUES "
                     "(?, ?, 'valley.example', 'Valley Plumbing', 'verified', 'now')", (agency, c))
        conv = rt.msg.conversation_for(conn, agency, c, ann)
        rt.msg.record_inbound(conn, agency_id=agency, client_id=c, contact_id=ann, channel="email", body="Can you come today?",
                              provider_id="s3:k1", at=rt.msg.now())
    return pat, agency, c, other, conv, owner


def test_business_owner_lands_in_the_app_not_the_agency(env, world):
    pat, _agency, c, _other, _conv, _owner = world
    response = pat.get("/agency")
    assert response.status_code == 302 and response.headers["Location"].endswith("/app")
    page = text(pat.get("/app", follow_redirects=True))
    assert "Valley Plumbing" in page and "Can you come today?" in page and "Other Co" not in page


def test_business_owner_reads_and_answers(env, world):
    pat, _agency, c, _other, conv, _owner = world
    page = text(pat.get(f"/app/c/{c}/inbox/{conv}"))
    assert "Can you come today?" in page
    pat.post(f"/app/c/{c}/inbox/{conv}", data={"csrf": env.csrf(pat), "channel": "email", "subject": "Re: today",
                                                "body": "Yes, at 3pm."})
    assert "Yes, at 3pm." in text(pat.get(f"/app/c/{c}/inbox/{conv}"))


def test_other_clients_and_agency_pages_stay_closed(env, world):
    pat, _agency, c, other, conv, _owner = world
    for url in (f"/app/c/{other}", f"/app/c/{other}/inbox/{conv}", f"/agency/c/{c}/messaging", f"/agency/c/{c}/billing"):
        assert pat.get(url).status_code in (302, 404), url
    assert pat.get(f"/agency/c/{c}/contacts").status_code == 302   # the agency area sends them to the app


def test_jobs_today_and_marking_one_done(env, world):
    pat, agency, c, _other, _conv, owner = world
    cap = env.app.config["CAPTURE"]
    person = cap.add_person(owner, agency, c, name="Pat",
                            hours={d: [["00:00", "23:45"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")})
    cap.add_type(owner, agency, c, name="Repair", minutes=30, notice_minutes=0, people=[person])
    from datetime import date, timedelta
    slug = env.svc.get_client(owner, agency, c)["slug"]
    times = cap.free_times(slug, "repair", start=date.today(), days=2)
    start = next(iter(times.values()))[0]["start"]
    cap.book(slug, "repair", start, name="Bo Diaz", phone="559-555-0102", email="")
    page = text(pat.get(f"/app/c/{c}/jobs"))
    assert "Repair" in page and "Bo Diaz" in page
    appt = env.svc.store.connect().execute("SELECT id FROM appointments").fetchone()[0]
    pat.post(f"/app/c/{c}/jobs", data={"csrf": env.csrf(pat), "appointment_id": str(appt), "status": "completed"})
    assert env.svc.store.connect().execute("SELECT status FROM appointments").fetchone()[0] == "completed"
    assert timedelta


def test_the_app_installs_without_a_service_worker(env, world):
    pat = world[0]
    manifest = pat.get("/app/manifest.webmanifest")
    assert manifest.status_code == 200 and manifest.get_json()["start_url"] == "/app"
    assert pat.get("/app/sw.js").status_code == 404   # no service worker (the 2026-10-15 security rule)
    page = text(pat.get("/app", follow_redirects=True))
    assert 'rel="manifest"' in page and "serviceWorker" not in page

"""Stage 7 (2026-11-27): monthly results that sell the renewal. Drafted on the 1st for the month before, waiting on the
agency's Client reports page; sent to the client only on a member's press. Plan:
docs/superpowers/plans/2026-11-27-monthly-results.md. Fakes only (demo messaging, the outbox table)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import date

import pytest
from agency_support import Clock, make_service, member
from test_ui_home import menv, world  # noqa: F401  (fixtures)
from ui_helpers import main_choices

from gambit.crm import store as store_mod
from gambit.crm.store import CrmStore
from gambit.results import drafts


def text(response):
    return response.get_data(as_text=True)


def outbox(svc):
    with closing(svc.store.connect()) as conn:
        return [json.loads(r[0]) for r in conn.execute("SELECT payload FROM outbox")]


def rows(svc, sql, *args):
    with closing(svc.store.connect()) as conn:
        return [dict(r) for r in conn.execute(sql, args)]


# ---------------------------------------------------------------- the database

def test_a_new_store_is_v16_with_results_drafts(tmp_path):
    store = CrmStore(tmp_path / "crm.db")
    assert store_mod.SCHEMA_VERSION == 21
    with closing(store.connect()) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 21
        cols = {r[1] for r in conn.execute("PRAGMA table_info(results_drafts)")}
    assert {"client_id", "month", "numbers", "status", "sent_to", "sent_by"} <= cols


def test_a_v15_store_upgrades_and_keeps_rows(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("DROP TABLE results_drafts")
        conn.execute("PRAGMA user_version = 15")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('Kept', 'agency', 'now')")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 21
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "Kept"
        assert conn.execute("SELECT COUNT(*) FROM results_drafts").fetchone()[0] == 0


# ---------------------------------------------------------------- drafting on the 1st

@pytest.fixture
def w(tmp_path):
    clock = Clock("2026-10-15T09:00:00+00:00")   # the clients joined before November
    svc = make_service(tmp_path, clock)
    agency = svc.create_agency("Solwise Agency", "owner@a.com")
    owner = member(svc, agency, "owner@a.com", "owner")
    valley = svc.create_client(owner, agency, name="Valley Plumbing", phase="retainer")
    bright = svc.create_client(owner, agency, name="Bright Dental", phase="free_week")
    gone = svc.create_client(owner, agency, name="Gone Co", phase="retainer")
    svc.archive_client(owner, agency, gone)
    clock.now = "2026-12-01T09:00:00+00:00"
    return svc, clock, agency, owner, valley, bright


def test_drafts_on_the_first_for_the_month_before_once(w):
    svc, clock, agency, owner, valley, bright = w
    assert drafts.draft_due(svc) == 2
    made = rows(svc, "SELECT client_id, month, start, end, status FROM results_drafts ORDER BY client_id")
    assert made == [{"client_id": valley, "month": "2026-11", "start": "2026-11-01", "end": "2026-12-01", "status": "ready"},
                    {"client_id": bright, "month": "2026-11", "start": "2026-11-01", "end": "2026-12-01", "status": "ready"}]
    assert drafts.draft_due(svc) == 0                       # never twice
    clock.now = "2026-12-01T23:59:00+00:00"
    assert drafts.draft_due(svc) == 0
    assert outbox(svc) == []                                # nothing sends by itself


def test_never_outside_the_first_week_and_catches_up_inside_it(w):
    svc, clock, *_ = w
    clock.now = "2026-11-27T12:00:00+00:00"
    assert drafts.draft_due(svc) == 0
    clock.now = "2026-12-04T08:00:00+00:00"   # the server was down on the 1st
    assert drafts.draft_due(svc) == 2
    clock.now = "2026-12-08T08:00:00+00:00"
    svc.store.connect().execute("DELETE FROM results_drafts")   # even with none, day 8 drafts nothing
    assert drafts.draft_due(svc) == 0


def test_january_drafts_december(w):
    svc, clock, *_ = w
    clock.now = "2027-01-01T07:00:00+00:00"
    drafts.draft_due(svc)
    assert {r["month"] for r in rows(svc, "SELECT month FROM results_drafts")} == {"2026-12"}


def test_the_sample_business_gets_no_draft(w):
    svc, clock, agency, owner, valley, bright = w
    from gambit.crm import onboarding
    onboarding.add_sample(svc, agency)
    drafts.draft_due(svc)
    assert {r["client_id"] for r in rows(svc, "SELECT client_id FROM results_drafts")} == {valley, bright}


def test_a_draft_holds_the_numbers_the_report_counts(w):
    svc, clock, agency, owner, valley, bright = w
    svc.create_contact(owner, agency, valley, first_name="Ann")   # a new customer in November
    with closing(svc.store.connect()) as conn:
        conn.execute("UPDATE contacts SET created_at = '2026-11-15T10:00:00+00:00'")
        conn.commit()
    drafts.draft_due(svc)
    numbers = json.loads(rows(svc, "SELECT numbers FROM results_drafts WHERE client_id = ?", valley)[0]["numbers"])
    assert isinstance(numbers, dict) and numbers


def test_the_worker_runs_the_drafting(menv, world):   # the messaging runtime registers its periodic jobs
    from gambit.messaging import worker
    assert drafts.draft_job in worker.PERIODIC


# ---------------------------------------------------------------- the page and the press

def working(rt, agency, *clients):
    """A working phase for the clients, and the agency's sending address (sends need both). The clients joined on a
    fixed day before November: the web app uses the real clock, and only clients who joined before the month ended
    get a report, so these tests would break once the real date passed 2026-11-30."""
    with closing(rt.crm.store.connect()) as conn:
        for c in clients:
            conn.execute("UPDATE client_accounts SET phase = 'retainer', created_at = '2026-10-15T09:00:00+00:00' "
                         "WHERE id = ?", (c,))
        conn.execute("INSERT OR REPLACE INTO agency_messaging (agency_id, sender_email, updated_at) VALUES (?, ?, 'x')",
                     (agency, "hello@solwise.example"))
        conn.commit()


@pytest.fixture
def ready(menv, world):
    client, agency, actor, valley, rt = world
    working(rt, agency, valley)
    menv.svc.invite_client_user(actor, agency, valley, "pat@valley.example")
    menv.signed_in("pat@valley.example").get("/app")   # the business owner joined
    drafts.draft_due(rt.crm, today=date(2026, 12, 1))
    draft_id = rows(rt.crm, "SELECT id FROM results_drafts WHERE client_id = ?", valley)[0]["id"]
    return client, agency, actor, valley, rt, draft_id


def test_the_page_lists_ready_reports(menv, ready):
    client, agency, actor, valley, rt, draft_id = ready
    html = text(client.get("/agency/results"))
    assert "Valley Plumbing" in html and "November 2026" in html and "Ready to send" in html
    assert f'action="/agency/results/{draft_id}/send"' in html
    assert f'/agency/c/{valley}/report?start=2026-11-01&amp;end=2026-12-01' in html
    assert main_choices(html) <= 5


def test_send_goes_to_the_client_login_only_on_the_press(menv, ready):
    client, agency, actor, valley, rt, draft_id = ready
    assert outbox(rt.crm) == []
    response = client.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(client)})
    assert response.status_code == 302
    sent = outbox(rt.crm)
    assert len(sent) == 1 and sent[0]["to"] == "pat@valley.example"
    assert "Valley Plumbing" in sent[0]["subject"] and "/app/c/" in sent[0]["body"]
    got = rows(rt.crm, "SELECT status, sent_to, sent_by FROM results_drafts WHERE id = ?", draft_id)[0]
    assert got["status"] == "sent" and got["sent_to"] == "pat@valley.example" and got["sent_by"]
    client.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(client)})
    assert len(outbox(rt.crm)) == 1                          # a second press sends nothing
    assert "Already sent" in text(client.get("/agency/results"))


def test_send_falls_back_to_the_report_address_then_says_what_to_do(menv, world):
    client, agency, actor, valley, rt = world
    working(rt, agency, valley)
    menv.svc.invite_client_user(actor, agency, valley, "never@joined.example")   # review M6: an invite never taken
    drafts.draft_due(rt.crm, today=date(2026, 12, 1))
    draft_id = rows(rt.crm, "SELECT id FROM results_drafts WHERE client_id = ?", valley)[0]["id"]
    client.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(client)})
    assert outbox(rt.crm) == [] and "Invite the business owner" in text(client.get("/agency/results"))
    from gambit.results import report
    report.set_reporting(rt.crm, actor, agency, valley, summary_email="", report_email="boss@valley.example", monthly=False)
    client.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(client)})
    assert [m["to"] for m in outbox(rt.crm)] == ["boss@valley.example"]


def test_send_needs_csrf(menv, ready):
    client, *_rest, draft_id = ready
    assert client.post(f"/agency/results/{draft_id}/send", data={}).status_code in (400, 403)
    assert outbox(ready[4].crm) == []


def test_staff_and_other_agencies_cannot_see_or_send(menv, ready):
    client, agency, actor, valley, rt, draft_id = ready
    menv.svc.add_member(agency, "sam@agency.com", "staff")
    staff = menv.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.get("/agency/results").status_code == 404
    assert staff.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(staff)}).status_code == 404
    other = menv.svc.create_agency("Other Agency", "boss@other.com")
    boss = menv.signed_in("boss@other.com")
    boss.get("/agency")
    assert other and "Valley Plumbing" not in text(boss.get("/agency/results"))
    assert boss.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(boss)}).status_code == 404
    assert outbox(rt.crm) == []


def test_sidebar_offers_client_reports_to_owners(menv, ready):
    html = text(ready[0].get("/agency"))
    nav = html.split('aria-label="Places"', 1)[1].split("</nav>", 1)[0]
    assert 'href="/agency/results"' in nav and "Client reports" in nav


def test_new_endpoints_follow_the_results_plan():
    from gambit.billing import agency_tiers
    from gambit.web.results_pages import ENDPOINTS
    for endpoint in ("agency_results", "agency_results_send"):
        assert endpoint in ENDPOINTS and agency_tiers.FEATURE_OF[endpoint] == "results"


# ---------------------------------------------------------------- review fixes (2026-11-27)

def test_review_i3_only_working_clients_who_were_clients_that_month(w):
    svc, clock, agency, owner, valley, bright = w
    clock.now = "2026-10-15T09:00:00+00:00"
    svc.create_client(owner, agency, name="Just A Prospect")                     # phase prospect
    svc.create_client(owner, agency, name="Ended Co", phase="ended")
    clock.now = "2026-12-01T08:00:00+00:00"
    svc.create_client(owner, agency, name="New Today", phase="retainer")       # joined after November
    clock.now = "2026-12-01T09:00:00+00:00"
    assert drafts.draft_due(svc) == 2
    assert {r["client_id"] for r in rows(svc, "SELECT client_id FROM results_drafts")} == {valley, bright}


def test_review_i4_clients_on_the_automatic_monthly_email_get_no_draft(w):
    svc, clock, agency, owner, valley, bright = w
    from gambit.results import report
    report.set_reporting(svc, owner, agency, valley, summary_email="", report_email="boss@valley.example", monthly=True)
    drafts.draft_due(svc)
    assert {r["client_id"] for r in rows(svc, "SELECT client_id FROM results_drafts")} == {bright}


def test_review_i1_no_sending_address_means_no_send(menv, ready):
    client, agency, actor, valley, rt, draft_id = ready
    with closing(rt.crm.store.connect()) as conn:
        conn.execute("UPDATE agency_messaging SET sender_email = '' WHERE agency_id = ?", (agency,))
        conn.commit()
    client.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(client)})
    assert outbox(rt.crm) == [] and "Set up your sending address" in text(client.get("/agency/results"))
    assert rows(rt.crm, "SELECT status FROM results_drafts WHERE id = ?", draft_id)[0]["status"] == "ready"


def test_review_i1_a_report_that_did_not_go_can_be_sent_again(menv, ready):
    client, agency, actor, valley, rt, draft_id = ready
    client.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(client)})
    with closing(rt.crm.store.connect()) as conn:
        conn.execute("UPDATE outbox SET status = 'failed'")
        conn.commit()
    html = text(client.get("/agency/results"))
    assert "Did not go" in html and f'action="/agency/results/{draft_id}/send"' in html
    client.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(client)})
    assert len(outbox(rt.crm)) == 2


def test_review_i2_every_ready_report_is_listed(menv, world):
    client, agency, actor, valley, rt = world
    ids = [valley] + [menv.svc.create_client(actor, agency, name=f"Shop {n:03d}") for n in range(104)]
    working(rt, agency, *ids)
    drafts.draft_due(rt.crm, today=date(2026, 12, 1))
    html = text(client.get("/agency/results"))
    assert html.count('action="/agency/results/') == 105
    assert main_choices(html) <= 5


def test_review_m7_m8_plain_dates_and_named_buttons(menv, ready):
    client, agency, actor, valley, rt, draft_id = ready
    html = text(client.get("/agency/results"))
    assert 'aria-label="Send Valley Plumbing, November 2026"' in html
    assert 'aria-label="Open Valley Plumbing, November 2026"' in html
    client.post(f"/agency/results/{draft_id}/send", data={"csrf": menv.csrf(client)})
    sent = text(client.get("/agency/results"))
    import re
    assert re.search(r"Already sent to pat@valley\.example on [A-Z][a-z]+ \d{1,2}, \d{4}", sent)

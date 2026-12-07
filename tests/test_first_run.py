"""Stage 2 (2026-11-27): a new agency's first run. crm.db v14 (`agency_onboarding`), the Get started steps that tick from
real data only, and the sample client that adds and removes cleanly, never sends and never counts toward limits."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from gambit.crm import onboarding
from gambit.crm import store as store_mod
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid
from gambit.crm.service import CrmService
from gambit.crm.store import CrmStore


@pytest.fixture
def w(tmp_path):
    svc = CrmService(CrmStore(tmp_path / "crm.db"))
    agency = svc.create_agency("Solwise Agency", "owner@agency.com")
    with closing(svc.store.connect()) as conn:
        conn.execute("UPDATE members SET user_id = 'u1' WHERE email = 'owner@agency.com'")
        conn.commit()
    return svc, agency, Actor.user("u1")


def counts(svc) -> dict[str, int]:
    with closing(svc.store.connect()) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {n: conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names if n != "agency_onboarding"}


def test_fresh_file_is_v14_with_the_onboarding_table(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION == 17
        cols = {r[1] for r in conn.execute("PRAGMA table_info(agency_onboarding)")}
    assert {"agency_id", "dismissed_at", "sample_client_id", "updated_at"} <= cols


def test_v13_file_moves_to_v14_and_keeps_rows(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("DROP TABLE agency_onboarding")
        conn.execute("DROP TABLE results_drafts")
        conn.execute("PRAGMA user_version = 13")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('Kept', 'agency', 'now')")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 17
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "Kept"
    CrmStore(path)


def test_sample_adds_every_kind_of_row_and_removes_to_zero(w):
    svc, agency, actor = w
    before = counts(svc)
    cid = onboarding.add_sample(svc, agency)
    assert onboarding.sample_id(svc, agency) == cid
    after = counts(svc)
    for table in ("client_accounts", "contacts", "conversations", "messages", "appointments", "invoices", "invoice_lines",
                  "payments"):
        assert after[table] > before[table], table
    assert after["outbox"] == before["outbox"] == 0   # nothing queued, nothing sends
    assert after["workflows"] == after["booking_types"] == after["activity"] - before["activity"] == 0
    client = svc.get_client(actor, agency, cid)
    assert client["name"] == "Valley Plumbing (Sample)"
    with closing(svc.store.connect()) as conn:
        emails = [r[0] for r in conn.execute("SELECT email FROM contacts WHERE client_id = ?", (cid,))]
        assert emails and all(e.endswith("@example.com") for e in emails)
        assert conn.execute("SELECT status, paid_how FROM invoices WHERE client_id = ?", (cid,)).fetchone()[:] == ("paid", "sample")
    assert onboarding.remove_sample(svc, agency) is True
    assert counts(svc) == before
    assert onboarding.sample_id(svc, agency) is None
    assert onboarding.remove_sample(svc, agency) is False


def test_adding_twice_keeps_one_sample(w):
    svc, agency, _actor = w
    first = onboarding.add_sample(svc, agency)
    assert onboarding.add_sample(svc, agency) == first
    with closing(svc.store.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM client_accounts").fetchone()[0] == 1


def test_remove_never_touches_a_real_client_with_the_same_name(w):
    svc, agency, actor = w
    real = svc.create_client(actor, agency, name="Valley Plumbing (Sample)")
    onboarding.add_sample(svc, agency)
    onboarding.remove_sample(svc, agency)
    assert svc.get_client(actor, agency, real)["name"] == "Valley Plumbing (Sample)"


def test_another_agencys_sample_is_not_removed(w):
    svc, agency, _actor = w
    other = svc.create_agency("Other", "o@other.com")
    theirs = onboarding.add_sample(svc, other)
    assert onboarding.remove_sample(svc, agency) is False
    assert onboarding.sample_id(svc, other) == theirs


def test_sample_never_counts_toward_new_agency_limits(w):
    svc, _agency, _actor = w
    agency = svc.create_agency("New", "new@agency.com", limited=True)
    with closing(svc.store.connect()) as conn:
        conn.execute("UPDATE members SET user_id = 'u2' WHERE email = 'new@agency.com'")
        conn.execute("UPDATE agency_controls SET max_clients = 1, max_contacts = 1 WHERE agency_id = ?", (agency,))
        conn.commit()
    onboarding.add_sample(svc, agency)
    actor = Actor.user("u2")
    cid = svc.create_client(actor, agency, name="First real client")   # the sample took no place
    svc.create_contact(actor, agency, cid, first_name="Ann")
    with pytest.raises(Invalid):
        svc.create_client(actor, agency, name="Second real client")


def step_done(svc, agency, **over) -> dict[str, bool]:
    values = {"leads": 0, "sent": 0, **over}
    return {s["key"]: s["done"] for s in onboarding.steps(svc, agency, **values)}


def test_steps_tick_from_real_data_and_never_from_the_sample(w):
    svc, agency, actor = w
    onboarding.add_sample(svc, agency)
    assert step_done(svc, agency) == {"leads": False, "email": False, "client": False, "turn_on": False}
    assert step_done(svc, agency, leads=3, sent=1) == {"leads": True, "email": True, "client": False, "turn_on": False}
    cid = svc.create_client(actor, agency, name="Real")
    assert step_done(svc, agency)["client"] is True
    assert step_done(svc, agency)["turn_on"] is False
    with closing(svc.store.connect()) as conn:
        conn.execute("INSERT INTO workflows (agency_id, client_id, name, trigger, steps, active, created_at, updated_at) "
                     "VALUES (?, ?, 'Texts', 'contact_created', '[{\"type\": \"send_text\"}]', 1, 'now', 'now')", (agency, cid))
        conn.commit()
    assert step_done(svc, agency)["turn_on"] is False   # an automation with no AI step is not an agent
    with closing(svc.store.connect()) as conn:
        conn.execute("INSERT INTO workflows (agency_id, client_id, name, trigger, steps, active, created_at, updated_at) "
                     "VALUES (?, ?, 'Agent', 'contact_created', '[{\"type\": \"ai_text\"}]', 1, 'now', 'now')", (agency, cid))
        conn.commit()
    assert step_done(svc, agency)["turn_on"] is True


def test_dismiss_holds_and_the_card_shows_until_then(w):
    svc, agency, _actor = w
    assert onboarding.card_open(svc, agency, leads=0, sent=0) is True
    onboarding.dismiss(svc, agency)
    assert onboarding.card_open(svc, agency, leads=0, sent=0) is False
    other = svc.create_agency("Other", "o@other.com")
    assert onboarding.card_open(svc, other, leads=0, sent=0) is True


def test_card_closes_when_all_four_are_done(w):
    svc, agency, actor = w
    cid = svc.create_client(actor, agency, name="Real")
    with closing(svc.store.connect()) as conn:
        conn.execute("INSERT INTO workflows (agency_id, client_id, name, trigger, steps, active, created_at, updated_at) "
                     "VALUES (?, ?, 'Agent', 'contact_created', '[{\"type\": \"ai_email\"}]', 1, 'now', 'now')", (agency, cid))
        conn.commit()
    assert onboarding.card_open(svc, agency, leads=1, sent=1) is False


# ---- review fixes (2026-11-27)

def test_c1_two_agencies_can_each_have_a_sample(w):
    svc, agency, _actor = w
    other = svc.create_agency("Other", "o@other.com")
    first, second = onboarding.add_sample(svc, agency), onboarding.add_sample(svc, other)
    assert first != second


def test_i1_the_sample_invoice_never_takes_a_real_invoice_number(w):
    from gambit.money import billing
    svc, agency, actor = w
    real = svc.create_client(actor, agency, name="Real", address="1 Main St, Fresno, CA")
    billing.create_invoice(svc, actor, agency, real, title="One", to_email="a@b.example", due_date="",
                           lines=[{"description": "Work", "quantity": 1, "unit": "10"}])
    onboarding.add_sample(svc, agency)
    billing.create_invoice(svc, actor, agency, real, title="Two", to_email="a@b.example", due_date="",
                           lines=[{"description": "Work", "quantity": 1, "unit": "10"}])
    with closing(svc.store.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM invoices WHERE client_id = ?", (real,)).fetchone()[0] == 2


def test_i2_no_notice_or_invoice_email_ever_leaves_for_the_sample(w):
    from gambit.messaging import notify
    from gambit.money import billing
    svc, agency, actor = w
    sample = onboarding.add_sample(svc, agency)
    inv = billing.create_invoice(svc, actor, agency, sample, title="Real looking", to_email="boss@real.example",
                                 due_date="", lines=[{"description": "Work", "quantity": 1, "unit": "10"}])
    with pytest.raises(Invalid, match="sample"):
        billing.send_invoice(svc, actor, agency, sample, inv, url=lambda path: "https://x.example" + path)
    with svc.transaction() as conn:
        notify.queue_notice(conn, agency, sample, to="boss@real.example", subject="Report", body="x", key="k", now="now")
    with closing(svc.store.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0
        assert conn.execute("SELECT status FROM invoices WHERE id = ?", (inv,)).fetchone()[0] == "draft"


def test_i3_remove_blanks_what_members_did_on_the_sample(w):
    svc, agency, actor = w
    sample = onboarding.add_sample(svc, agency)
    with closing(svc.store.connect()) as conn:
        contact = conn.execute("SELECT id FROM contacts WHERE client_id = ? ORDER BY id LIMIT 1", (sample,)).fetchone()[0]
    svc.add_note(actor, agency, sample, contact, "Maria wants Tuesday")
    onboarding.remove_sample(svc, agency)
    with closing(svc.store.connect()) as conn:
        left = [tuple(r) for r in conn.execute("SELECT summary, changes FROM activity WHERE client_id = ?", (sample,))]
    assert left and all(r == ("Client deleted", None) for r in left), left   # as Delete client leaves them


def test_m2_money_page_leaves_the_sample_out(w):
    from gambit.money import billing
    svc, agency, actor = w
    onboarding.add_sample(svc, agency)
    assert billing.overview(svc, actor, agency)["paid_month_cents"] == 0


def test_i2_no_retainer_pay_link_on_the_sample(w):
    from gambit.money import billing
    svc, agency, actor = w
    sample = onboarding.add_sample(svc, agency)
    with pytest.raises(Invalid, match="sample"):
        billing.create_retainer(svc, actor, agency, sample, name="Monthly", monthly="99")

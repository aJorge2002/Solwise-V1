"""Stage 3 (2026-11-27): one search over clients, customers, conversations, invoices, the member's own leads and pages.
Scoping, the statement budget and the shape of the results. Fakes only."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from gambit.crm import search
from gambit.crm.access import Actor
from gambit.crm.service import CrmService
from gambit.crm.store import CrmStore


@pytest.fixture
def w(tmp_path):
    svc = CrmService(CrmStore(tmp_path / "crm.db"))
    agency = svc.create_agency("Solwise Agency", "owner@agency.com")
    with closing(svc.store.connect()) as conn:
        conn.execute("UPDATE members SET user_id = 'u1' WHERE email = 'owner@agency.com'")
        conn.commit()
    actor = Actor.user("u1")
    valley = svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA")
    bright = svc.create_client(actor, agency, name="Bright Dental", address="2 Oak St, Fresno, CA")
    ann = svc.create_contact(actor, agency, valley, first_name="Ann", last_name="Lee", email="ann@lee.example",
                             phone="+15595550101")
    svc.create_contact(actor, agency, bright, first_name="Bob", last_name="Valley", email="bob@bright.example")
    return svc, agency, actor, valley, bright, ann


def groups(results):
    return [(r["group"], r["label"]) for r in results]


def test_finds_clients_customers_and_pages_grouped(w):
    svc, agency, actor, valley, _bright, ann = w
    found = search.search(svc, actor, agency, "valley")
    assert ("Clients", "Valley Plumbing") in groups(found)
    assert ("Customers", "Bob Valley") in groups(found)
    assert all(set(r) == {"group", "label", "sub", "url"} for r in found)
    by_email = search.search(svc, actor, agency, "ann@lee")
    assert ("Customers", "Ann Lee") in groups(by_email)
    assert any(r["url"] == f"/agency/c/{valley}/contacts/{ann}" for r in by_email)
    by_phone = search.search(svc, actor, agency, "555-0101")
    assert ("Customers", "Ann Lee") in groups(by_phone)


def test_pages_only_under_two_letters_and_pages_match_words(w):
    svc, agency, actor, *_ = w
    short = search.search(svc, actor, agency, "a")
    assert short and {r["group"] for r in short} == {"Pages"}
    assert ("Pages", "Add a client") in groups(search.search(svc, actor, agency, "add a"))
    assert ("Pages", "Money") in groups(search.search(svc, actor, agency, "money"))


def test_at_most_twenty_results(w):
    svc, agency, actor, valley, *_ = w
    for n in range(30):
        svc.create_contact(actor, agency, valley, first_name=f"Pat{n:02d}", last_name="Smith")
    found = search.search(svc, actor, agency, "smith")
    assert len(found) <= 20 and [r["label"] for r in found if r["group"] == "Customers"] and "Bob Valley" not in str(found)
    for n in range(30):
        svc.create_client(actor, agency, name=f"Smith Shop {n:02d}")
    found = search.search(svc, actor, agency, "smith")
    assert len(found) <= 20 and {"Clients", "Customers"} <= {r["group"] for r in found}   # 8 per group, 20 in all


def test_never_another_agencys_rows(w):
    svc, agency, actor, *_ = w
    other = svc.create_agency("Other", "o@other.com")
    with closing(svc.store.connect()) as conn:
        conn.execute("UPDATE members SET user_id = 'u9' WHERE email = 'o@other.com'")
        conn.commit()
    theirs = svc.create_client(Actor.user("u9"), other, name="Valley Secret")
    svc.create_contact(Actor.user("u9"), other, theirs, first_name="Hidden", last_name="Valley")
    labels = [r["label"] for r in search.search(svc, actor, agency, "valley")]
    assert "Valley Secret" not in labels and "Hidden Valley" not in labels


def test_staff_limited_to_some_clients_never_see_the_others(w):
    svc, agency, _actor, valley, bright, _ann = w
    member = svc.add_member(agency, "staff@agency.com", "staff")
    with closing(svc.store.connect()) as conn:
        conn.execute("UPDATE members SET user_id = 'u2', all_clients = 0 WHERE id = ?", (member,))
        conn.execute("INSERT INTO member_clients (member_id, client_id) VALUES (?, ?)", (member, bright))
        conn.commit()
    labels = [r["label"] for r in search.search(svc, Actor.user("u2"), agency, "valley")]
    assert "Valley Plumbing" not in labels and "Bob Valley" in labels
    assert "Add a client" not in [r["label"] for r in search.search(svc, Actor.user("u2"), agency, "add")]


def test_archived_customers_are_left_out(w):
    svc, agency, actor, valley, _bright, ann = w
    svc.archive_contact(actor, agency, valley, ann)
    assert "Ann Lee" not in [r["label"] for r in search.search(svc, actor, agency, "ann")]


def test_conversations_and_invoices(w):
    from gambit.money import billing
    svc, agency, actor, valley, _bright, ann = w
    with closing(svc.store.connect()) as conn:
        conv = conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, created_at) "
                            "VALUES (?, ?, ?, 'tok', 'now')", (agency, valley, ann)).lastrowid
        conn.commit()
    found = search.search(svc, actor, agency, "ann lee")
    assert any(r["group"] == "Conversations" and r["url"] == f"/agency/c/{valley}/inbox/{conv}" for r in found)
    inv = billing.create_invoice(svc, actor, agency, valley, title="Spring tune up", to_email="a@b.example", due_date="",
                                 lines=[{"description": "Work", "quantity": 1, "unit": "10"}])
    found = search.search(svc, actor, agency, "tune up")
    assert any(r["group"] == "Invoices" and r["url"].endswith(f"/invoices/{inv}") for r in found), found


def test_leads_come_from_the_given_reader(w):
    svc, agency, actor, *_ = w
    seen = {}

    def leads(words, limit):
        seen["words"] = words
        return [{"label": "Altec Roofing", "sub": "Lead, Fresno", "url": "/work/outreach/runs/1#prospect-4"}]
    found = search.search(svc, actor, agency, "altec", leads=leads)
    assert ("Leads", "Altec Roofing") in groups(found) and seen["words"] == "altec"


def test_statement_budget_does_not_grow_with_clients(w, monkeypatch):
    svc, agency, actor, *_ = w
    counted: list[str] = []
    real_connect = svc.store.connect

    def counting():
        conn = real_connect()
        conn.set_trace_callback(lambda sql: counted.append(sql))
        return conn
    monkeypatch.setattr(svc.store, "connect", counting)
    search.search(svc, actor, agency, "valley")
    few = len([s for s in counted if s.lstrip().upper().startswith("SELECT")])
    monkeypatch.setattr(svc.store, "connect", real_connect)
    for n in range(30):
        svc.create_client(actor, agency, name=f"Shop {n:02d}")
    counted.clear()
    monkeypatch.setattr(svc.store, "connect", counting)
    search.search(svc, actor, agency, "valley")
    many = len([s for s in counted if s.lstrip().upper().startswith("SELECT")])
    assert few == many and many <= 12, (few, many)


# ---- review fixes (2026-11-27)

def test_i1_pages_and_invoices_follow_what_is_switched_on(w):
    from gambit.money import billing
    svc, agency, actor, valley, *_ = w
    billing.create_invoice(svc, actor, agency, valley, title="Money matters", to_email="a@b.example", due_date="",
                           lines=[{"description": "Work", "quantity": 1, "unit": "10"}])
    off = search.search(svc, actor, agency, "money", offered=frozenset({"Today", "Leads"}))
    assert "Money" not in [r["label"] for r in off] and not [r for r in off if r["group"] == "Invoices"]
    on = search.search(svc, actor, agency, "money")
    assert "Money" in [r["label"] for r in on] and [r for r in on if r["group"] == "Invoices"]


def test_i3_a_phone_kept_as_typed_is_found_by_its_digits(w):
    svc, agency, _actor, valley, *_ = w
    with closing(svc.store.connect()) as conn:
        conn.execute("INSERT INTO contacts (agency_id, client_id, first_name, phone, phone_ok, created_by, created_at, "
                     "updated_at) VALUES (?, ?, 'Raw', '(559) 555-0177', 0, 'u1', 'now', 'now')", (agency, valley))
        conn.commit()
    assert "Raw" in [r["label"] for r in search.search(svc, w[2], agency, "5550177")]

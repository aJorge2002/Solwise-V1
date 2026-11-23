"""CRM service core (project 1): agencies, members, client accounts, phases, checklist, activity."""

from __future__ import annotations

import pytest
from agency_support import Clock, count_rows, make_service, member, setup_two_agencies

from gambit.crm.service import Forbidden, Invalid, NotFound


@pytest.fixture
def svc(tmp_path):
    return make_service(tmp_path)


def test_other_agency_client_is_not_found(svc):
    a, b, owner_a, owner_b = setup_two_agencies(svc)
    cb = svc.create_client(owner_b, b, name="Bravo Plumbing")
    with pytest.raises(NotFound):
        svc.get_client(owner_a, b, cb)
    with pytest.raises(NotFound):
        svc.get_client(owner_a, a, cb)   # right agency of the caller, client from the other one
    for call in (lambda: svc.update_client(owner_a, a, cb, name="x"), lambda: svc.set_phase(owner_a, a, cb, "free_week"),
                 lambda: svc.checklist(owner_a, a, cb)):
        with pytest.raises(NotFound):
            call()


def test_limited_staff_sees_only_their_clients(svc):
    a, _b, owner_a, _ = setup_two_agencies(svc)
    c1 = svc.create_client(owner_a, a, name="One")
    c2 = svc.create_client(owner_a, a, name="Two")
    staff = member(svc, a, "sam@a.com")
    assert {c["id"] for c in svc.visible_clients(staff, a)} == {c1, c2}
    svc.limit_member(a, "sam@a.com", [c1])
    assert [c["id"] for c in svc.visible_clients(staff, a)] == [c1]
    with pytest.raises(NotFound):
        svc.get_client(staff, a, c2)
    assert {c["id"] for c in svc.visible_clients(owner_a, a)} == {c1, c2}


def test_staff_cannot_create_or_delete_client(svc):
    a, _b, owner_a, _ = setup_two_agencies(svc)
    c1 = svc.create_client(owner_a, a, name="One")
    staff = member(svc, a, "sam@a.com")
    with pytest.raises(Forbidden):
        svc.create_client(staff, a, name="Nope")
    with pytest.raises(Forbidden):
        svc.delete_client(staff, a, c1, confirm_name="One")


def test_non_member_is_not_found(svc):
    a, _b, _owner_a, owner_b = setup_two_agencies(svc)
    with pytest.raises(NotFound):
        svc.visible_clients(owner_b, a)


def test_last_owner_cannot_be_removed(svc):
    a, *_ = setup_two_agencies(svc)
    with pytest.raises(Invalid):
        svc.remove_member(a, "owner@a.com")
    svc.add_member(a, "second@a.com", "owner")
    svc.remove_member(a, "owner@a.com")


def test_membership_claimed_on_confirmed_email_only(svc):
    a = svc.create_agency("Agency A", "ann@x.com")
    assert svc.memberships_for("u1", "ANN@x.com", False) == []
    rows = svc.memberships_for("u1", " ANN@x.com", True)
    assert [(r["agency_id"], r["role"]) for r in rows] == [(a, "owner")]
    assert svc.memberships_for("u2", "ann@x.com", True) == []   # already claimed by u1


def test_every_change_logs_one_row(svc):
    a, _b, owner_a, _ = setup_two_agencies(svc)
    before = count_rows(svc, "activity")
    c1 = svc.create_client(owner_a, a, name="One")
    svc.update_client(owner_a, a, c1, website="https://one.example")
    svc.set_phase(owner_a, a, c1, "free_week")
    rows = svc.activity(owner_a, a, client_id=c1)
    assert count_rows(svc, "activity") == before + 3
    assert [r["action"] for r in rows] == ["client.set_phase", "client.update", "client.create"]
    assert all(r["actor"] == str(owner_a) for r in rows)
    assert rows[1]["changes"] == {"website": ["", "https://one.example"]}


def test_set_item_done_logs_and_shows(svc, tmp_path):
    a, _b, owner_a, _ = setup_two_agencies(svc)
    c1 = svc.create_client(owner_a, a, name="One")
    item = svc.add_checklist_item(owner_a, a, c1, phase="free_week", title="Google profile cleanup", tool="Google")
    svc.set_item_done(owner_a, a, c1, item, True)
    groups = svc.checklist(owner_a, a, c1)
    assert list(groups) == ["free_week", "get_found", "never_lose", "ai_calls_chat", "retainer"]
    assert groups["free_week"][0]["done_at"]
    assert svc.activity(owner_a, a, client_id=c1)[0]["action"] == "checklist.update"


def test_delete_client_needs_typed_name(svc):
    a, _b, owner_a, _ = setup_two_agencies(svc)
    c1 = svc.create_client(owner_a, a, name="One")
    with pytest.raises(Invalid):
        svc.delete_client(owner_a, a, c1, confirm_name="one ")
    svc.delete_client(owner_a, a, c1, confirm_name="One")
    with pytest.raises(NotFound):
        svc.get_client(owner_a, a, c1)


def test_set_phase_rejects_unknown(svc):
    a, _b, owner_a, _ = setup_two_agencies(svc)
    c1 = svc.create_client(owner_a, a, name="One")
    with pytest.raises(Invalid):
        svc.set_phase(owner_a, a, c1, "build")


def test_days_in_phase(tmp_path):
    clock = Clock("2026-11-01T00:00:00+00:00")
    svc = make_service(tmp_path, clock)
    a, _b, owner_a, _ = setup_two_agencies(svc)
    c1 = svc.create_client(owner_a, a, name="One", phase="free_week")
    clock.now = "2026-11-08T09:00:00+00:00"
    assert svc.visible_clients(owner_a, a)[0]["days_in_phase"] == 7


def test_archived_hidden_unless_asked(svc):
    a, _b, owner_a, _ = setup_two_agencies(svc)
    c1 = svc.create_client(owner_a, a, name="One")
    svc.archive_client(owner_a, a, c1)
    assert svc.visible_clients(owner_a, a) == []
    assert [c["id"] for c in svc.visible_clients(owner_a, a, include_archived=True)] == [c1]

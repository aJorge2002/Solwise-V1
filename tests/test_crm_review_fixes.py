"""Fixes from the checkpoint review of CRM tasks 1-3 (2026-11-22)."""

from __future__ import annotations

import threading
from contextlib import closing

import pytest
from agency_support import Clock, make_service, member, setup_two_agencies

from gambit.crm import service as service_mod
from gambit.crm.access import Actor
from gambit.crm.service import Invalid, NotFound


@pytest.fixture
def world(tmp_path):
    svc = make_service(tmp_path)
    a, b, owner_a, owner_b = setup_two_agencies(svc)
    return svc, a, owner_a


def _agent(svc, agency_id, actions, clients=()):
    with closing(svc.store.connect()) as conn:
        cur = conn.execute("INSERT INTO agents (agency_id, name, allowed_actions, all_clients, created_by, created_at) "
                           "VALUES (?, 'Bot', ?, ?, 'test', 'now')", (agency_id, __import__("json").dumps(actions),
                                                                     0 if clients else 1))
        agent_id = cur.lastrowid
        conn.executemany("INSERT INTO agent_clients (agent_id, client_id) VALUES (?, ?)", [(agent_id, c) for c in clients])
    return Actor.agent(agent_id)


def test_c1_deleting_the_only_allowed_client_does_not_widen_staff(world):
    svc, a, owner = world
    one = svc.create_client(owner, a, name="One")
    svc.create_client(owner, a, name="Secret")
    staff = member(svc, a, "sam@a.com")
    svc.limit_member(a, "sam@a.com", [one])
    svc.delete_client(owner, a, one, confirm_name="One")
    assert svc.visible_clients(staff, a) == []


def test_c1_deleting_the_only_allowed_client_does_not_widen_agent(world):
    svc, a, owner = world
    one = svc.create_client(owner, a, name="One")
    secret = svc.create_client(owner, a, name="Secret")
    bot = _agent(svc, a, ["note.create"], clients=[one])
    svc.delete_client(owner, a, one, confirm_name="One")
    with pytest.raises(NotFound):
        svc.get_client(bot, a, secret)


def test_c2_ids_are_not_reused_after_delete(world):
    svc, a, owner = world
    svc.create_client(owner, a, name="Keep")
    old = svc.create_client(owner, a, name="Secret")
    svc.delete_client(owner, a, old, confirm_name="Secret")
    new = svc.create_client(owner, a, name="Brand new")
    assert new != old
    assert all(r["summary"] != "Secret" for r in svc.activity(owner, a, client_id=new))


def test_c2_delete_client_closes_its_pending_approvals(world):
    svc, a, owner = world
    secret = svc.create_client(owner, a, name="Secret")
    bot = _agent(svc, a, ["client.archive"])
    with pytest.raises(service_mod.Queued) as q:
        svc.archive_client(bot, a, secret)
    svc.delete_client(owner, a, secret, confirm_name="Secret")
    with closing(svc.store.connect()) as conn:
        row = conn.execute("SELECT status, payload FROM approvals WHERE id = ?", (q.value.approval_id,)).fetchone()
    assert row["status"] == "expired" and row["payload"] == "{}"


def test_i1_delete_client_blanks_every_summary(world):
    svc, a, owner = world
    c = svc.create_client(owner, a, name="Zebra Dental")
    svc.update_client(owner, a, c, address="1 Zebra Way")
    svc.delete_client(owner, a, c, confirm_name="Zebra Dental")
    with closing(svc.store.connect()) as conn:
        text = " ".join(str(v) for r in conn.execute("SELECT summary, changes FROM activity") for v in tuple(r))
    assert "Zebra" not in text


def test_i2_approved_tag_does_not_leak_across_threads(world):
    svc, a, owner = world
    c = svc.create_client(owner, a, name="One")
    seen = []
    token = service_mod._APPROVED_FOR.set("agent:9")
    try:
        t = threading.Thread(target=lambda: seen.append(svc.update_client(owner, a, c, website="https://x.example")))
        t.start()
        t.join()
    finally:
        service_mod._APPROVED_FOR.reset(token)
    assert "approved request" not in svc.activity(owner, a, client_id=c)[0]["summary"]


def test_i3_service_calls_nest_inside_one_transaction(world):
    svc, a, owner = world
    c = svc.create_client(owner, a, name="One")
    with svc.transaction() as conn:
        svc.update_client(owner, a, c, website="https://x.example")
        svc.set_phase(owner, a, c, "free_week")
        conn.execute("SELECT 1")
    assert svc.get_client(owner, a, c)["phase"] == "free_week"
    with pytest.raises(RuntimeError):
        with svc.transaction():
            svc.set_phase(owner, a, c, "retainer")
            raise RuntimeError("boom")
    assert svc.get_client(owner, a, c)["phase"] == "free_week"   # rolled back together


def test_i4_mixed_time_formats_do_not_crash():
    assert service_mod._days_between("2026-11-01T00:00:00", "2026-11-08T00:00:00+00:00") == 7


def test_i5_memberships_for_does_not_write_when_nothing_to_claim(world):
    svc, a, owner = world
    svc.memberships_for("u-owner@a.com", "owner@a.com", True)
    calls = []
    real = svc.store.connect

    def spy():
        conn = real()
        conn.set_trace_callback(calls.append)
        return conn
    svc.store.connect = spy
    svc.memberships_for("u-owner@a.com", "owner@a.com", True)
    assert not any(c.lstrip().upper().startswith(("BEGIN", "UPDATE")) for c in calls)


def test_m4_one_user_one_row_per_agency(world):
    svc, a, owner = world
    svc.add_member(a, "second-address@a.com", "staff")
    svc.memberships_for("u-owner@a.com", "second-address@a.com", True)   # same person, second email
    rows = svc.memberships_for("u-owner@a.com", "owner@a.com", True)
    assert [r["role"] for r in rows] == ["owner"]


def test_m6_bad_kind_is_invalid(world):
    svc, *_ = world
    with pytest.raises(Invalid):
        svc.create_agency("X", "x@x.com", kind="reseller")


def test_m7_timezone_checked(world):
    svc, a, owner = world
    with pytest.raises(Invalid):
        svc.create_client(owner, a, name="One", timezone="Mars/Olympus")
    c = svc.create_client(owner, a, name="Two", timezone="")
    assert svc.get_client(owner, a, c)["timezone"] == "America/Los_Angeles"


def test_m8_archived_client_is_read_only_until_restored(world):
    svc, a, owner = world
    c = svc.create_client(owner, a, name="One")
    svc.archive_client(owner, a, c)
    with pytest.raises(Invalid):
        svc.set_phase(owner, a, c, "free_week")
    svc.archive_client(owner, a, c, archived=False)
    svc.set_phase(owner, a, c, "free_week")


def test_m3_limited_agent_gets_the_client_it_creates(world):
    svc, a, owner = world
    one = svc.create_client(owner, a, name="One")
    bot = _agent(svc, a, ["client.create"], clients=[one])
    new = svc.create_client(bot, a, name="Made by bot")
    assert svc.get_client(bot, a, new)["name"] == "Made by bot"


def test_m2_activity_limit_capped(world):
    svc, a, owner = world
    for i in range(3):
        svc.create_client(owner, a, name=f"C{i}")
    assert len(svc.activity(owner, a, limit=-1)) <= 500
    assert len(svc.activity(owner, a, limit=1)) == 1


def test_store_first_run_race(tmp_path):
    from gambit.crm.store import CrmStore
    errors = []

    def open_it():
        try:
            CrmStore(tmp_path / "race.db", clock=Clock())
        except Exception as e:   # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=open_it) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

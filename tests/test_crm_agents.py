"""Agents and approvals (project 1): registering agents, queued requests, approving, rejecting, expiry."""

from __future__ import annotations

import pytest
from agency_support import Clock, make_service, member, setup_two_agencies

from gambit.crm.access import Actor
from gambit.crm.service import Forbidden, Invalid, NotFound, Queued


@pytest.fixture
def world(tmp_path):
    clock = Clock("2026-11-22T12:00:00+00:00")
    svc = make_service(tmp_path, clock)
    a, _b, owner, _ = setup_two_agencies(svc)
    client = svc.create_client(owner, a, name="Acme")
    return svc, a, owner, client, clock


def _bot(svc, a, owner, actions, clients=()):
    return Actor.agent(svc.register_agent(owner, a, name="Lead bot", purpose="Tags new leads",
                                          allowed_actions=actions, client_ids=clients))


def _contacts(svc, a, owner, client, n):
    return [svc.create_contact(owner, a, client, first_name=f"P{i:02d}") for i in range(n)]


def test_register_refuses_unknown_and_never_actions(world):
    svc, a, owner, *_ = world
    with pytest.raises(Invalid):
        svc.register_agent(owner, a, name="Bad", purpose="", allowed_actions=["contact.teleport"])
    with pytest.raises(Invalid):
        svc.register_agent(owner, a, name="Bad", purpose="", allowed_actions=["contact.delete"])


def test_staff_cannot_register_agents(world):
    svc, a, owner, *_ = world
    staff = member(svc, a, "sam@a.com")
    with pytest.raises(Forbidden):
        svc.register_agent(staff, a, name="X", purpose="", allowed_actions=["note.create"])


def test_agent_bulk_over_25_queued_then_approved_runs(world):
    svc, a, owner, client, _ = world
    ids = _contacts(svc, a, owner, client, 30)
    tag = svc.create_tag(owner, a, client, name="Hot lead")
    bot = _bot(svc, a, owner, ["contact.bulk_update"])
    with pytest.raises(Queued) as q:
        svc.bulk_update(bot, a, client, ids, add_tags=[tag])
    assert [p["id"] for p in svc.pending_approvals(owner, a)] == [q.value.approval_id]
    note = svc.decide_approval(owner, a, q.value.approval_id, approve=True)
    assert "30" in note
    assert svc.list_contacts(owner, a, client, tag_id=tag)[1] == 30
    rows = svc.activity(owner, a, action="contact.bulk_update")
    assert len(rows) == 30 and all(r["actor"] == str(owner) and "approved request from agent:" in r["summary"] for r in rows)
    assert svc.pending_approvals(owner, a) == []


def test_agent_small_bulk_runs_at_once(world):
    svc, a, owner, client, _ = world
    ids = _contacts(svc, a, owner, client, 3)
    tag = svc.create_tag(owner, a, client, name="T")
    bot = _bot(svc, a, owner, ["contact.bulk_update"])
    assert svc.bulk_update(bot, a, client, ids, add_tags=[tag]) == 3
    assert svc.activity(owner, a, action="contact.bulk_update")[0]["actor"] == str(bot)


def test_rejected_does_nothing(world):
    svc, a, owner, client, _ = world
    ids = _contacts(svc, a, owner, client, 26)
    tag = svc.create_tag(owner, a, client, name="T")
    bot = _bot(svc, a, owner, ["contact.bulk_update"])
    with pytest.raises(Queued) as q:
        svc.bulk_update(bot, a, client, ids, add_tags=[tag])
    svc.decide_approval(owner, a, q.value.approval_id, approve=False)
    assert svc.list_contacts(owner, a, client, tag_id=tag)[1] == 0
    with pytest.raises(Invalid):
        svc.decide_approval(owner, a, q.value.approval_id, approve=True)   # already decided


def test_expired_after_7_days(world):
    svc, a, owner, client, clock = world
    bot = _bot(svc, a, owner, ["client.archive"])
    with pytest.raises(Queued) as q:
        svc.archive_client(bot, a, client)
    clock.now = "2026-11-29T12:00:01+00:00"
    assert svc.pending_approvals(owner, a) == []
    with pytest.raises(Invalid):
        svc.decide_approval(owner, a, q.value.approval_id, approve=True)
    assert not svc.get_client(owner, a, client)["archived_at"]


def test_paused_agent_refused_and_logged(world):
    svc, a, owner, client, _ = world
    bot = _bot(svc, a, owner, ["note.create", "contact.create"])
    svc.set_agent_status(owner, a, int(bot.id), "paused")
    with pytest.raises(Forbidden):
        svc.create_contact(bot, a, client, first_name="X")
    row = svc.activity(owner, a, actor_filter=str(bot))[0]
    assert row["target_type"] == "refused"
    svc.set_agent_status(owner, a, int(bot.id), "active")
    svc.create_contact(bot, a, client, first_name="X")


def test_agent_outside_its_clients_not_found(world):
    svc, a, owner, client, _ = world
    other = svc.create_client(owner, a, name="Other")
    bot = _bot(svc, a, owner, ["contact.create"], clients=[client])
    with pytest.raises(NotFound):
        svc.create_contact(bot, a, other, first_name="X")


def test_approve_skips_deleted_contacts(world):
    svc, a, owner, client, _ = world
    ids = _contacts(svc, a, owner, client, 30)
    tag = svc.create_tag(owner, a, client, name="T")
    bot = _bot(svc, a, owner, ["contact.bulk_update"])
    with pytest.raises(Queued) as q:
        svc.bulk_update(bot, a, client, ids, add_tags=[tag])
    svc.delete_contact(owner, a, client, ids[0])
    svc.archive_contact(owner, a, client, ids[1])
    note = svc.decide_approval(owner, a, q.value.approval_id, approve=True)
    assert "28" in note and "1 skipped" in note   # the deleted one was already taken out of the request
    assert svc.list_contacts(owner, a, client, tag_id=tag)[1] == 28


def test_approve_when_target_gone_is_not_an_error(world):
    svc, a, owner, client, _ = world
    contact = svc.create_contact(owner, a, client, first_name="Ann")
    bot = _bot(svc, a, owner, ["consent.record"])
    with pytest.raises(Queued) as q:
        svc.record_consent(bot, a, client, contact, channel="sms", status="opted_in", source="chat", evidence="Said yes")
    svc.delete_contact(owner, a, client, contact)   # (final review) a request about one deleted person is closed and emptied
    assert svc.pending_approvals(owner, a) == []
    with pytest.raises(Invalid):
        svc.decide_approval(owner, a, q.value.approval_id, approve=True)


def test_approved_opt_in_is_recorded(world):
    svc, a, owner, client, _ = world
    contact = svc.create_contact(owner, a, client, first_name="Ann")
    bot = _bot(svc, a, owner, ["consent.record"])
    with pytest.raises(Queued) as q:
        svc.record_consent(bot, a, client, contact, channel="sms", status="opted_in", source="chat", evidence="Said yes")
    svc.decide_approval(owner, a, q.value.approval_id, approve=True)
    assert svc.current_consent(owner, a, client, contact)["sms"] == "opted_in"


def test_staff_cannot_decide(world):
    svc, a, owner, client, _ = world
    staff = member(svc, a, "sam@a.com")
    bot = _bot(svc, a, owner, ["client.archive"])
    with pytest.raises(Queued) as q:
        svc.archive_client(bot, a, client)
    with pytest.raises(Forbidden):
        svc.decide_approval(staff, a, q.value.approval_id, approve=True)
    with pytest.raises(Forbidden):
        svc.pending_approvals(staff, a)

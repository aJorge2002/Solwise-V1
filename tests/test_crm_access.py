"""Who may do what (project 1): the role matrix and the agent rules, pure."""

from __future__ import annotations

import pytest

from gambit.crm.access import ACTIONS, AGENT_NEVER, ROLE_ACTIONS, Actor, decide, needs_approval

STAFF_ALLOWED = {
    "client.update", "client.set_phase", "checklist.update", "contact.create", "contact.update", "contact.archive",
    "contact.bulk_update", "contact.import", "tag.create", "tag.update", "tag.delete", "tag.assign", "field.create",
    "field.update", "field.delete", "field.set_value", "note.create", "consent.record", "template.apply", "activity.read",
    "message.send", "message.read",   # project 2
    "appointment.update",             # project 4
    "pipeline.update", "workflow.enroll",   # project 5
}

# R20 (UI revamp 4, spec 9.4 item 10): the one named change. Old set: the six actions; new set: the six plus draft.decide.
CLIENT_ALLOWED = {"message.read", "message.send", "appointment.update", "note.create", "contact.create", "contact.update",
                  "draft.decide"}


def test_catalog_is_complete():
    assert {"client.create", "client.delete", "contact.export", "template.create", "member.manage", "agent.manage",
            "approval.decide"} <= ACTIONS
    assert STAFF_ALLOWED <= ACTIONS


@pytest.mark.parametrize("action", sorted(ACTIONS))
def test_role_matrix(action):
    assert decide(ROLE_ACTIONS["owner"], action, is_agent=False) == "allow"
    assert decide(ROLE_ACTIONS["admin"], action, is_agent=False) == "allow"
    assert decide(ROLE_ACTIONS["staff"], action, is_agent=False) == ("allow" if action in STAFF_ALLOWED else "deny")
    assert decide(ROLE_ACTIONS["client"], action, is_agent=False) == ("allow" if action in CLIENT_ALLOWED else "deny")


def test_agent_never_even_if_listed():
    assert decide(frozenset({"contact.delete"}), "contact.delete", is_agent=True) == "deny"
    assert {"client.delete", "contact.delete", "contact.export", "draft.decide"} <= AGENT_NEVER   # spec 9.4 item 11


def test_agent_not_listed_denied():
    assert decide(frozenset({"note.create"}), "contact.update", is_agent=True) == "deny"


def test_agent_bulk_26_queues_25_allows():
    allowed = frozenset({"contact.bulk_update"})
    assert decide(allowed, "contact.bulk_update", is_agent=True, count=25) == "allow"
    assert decide(allowed, "contact.bulk_update", is_agent=True, count=26) == "queue"


def test_agent_opt_in_queues_opt_out_allows():
    allowed = frozenset({"consent.record"})
    assert decide(allowed, "consent.record", is_agent=True, consent_status="opted_in") == "queue"
    assert decide(allowed, "consent.record", is_agent=True, consent_status="opted_out") == "allow"


def test_agent_import_and_archive_queue():
    allowed = frozenset({"contact.import", "client.archive"})
    assert decide(allowed, "contact.import", is_agent=True) == "queue"
    assert decide(allowed, "client.archive", is_agent=True) == "queue"


def test_members_never_queue():
    assert not needs_approval("note.create")
    assert decide(ROLE_ACTIONS["staff"], "contact.import", is_agent=False, count=5000) == "allow"


def test_actor_text():
    assert str(Actor.user("u1")) == "user:u1"
    assert str(Actor.agent(4)) == "agent:4"

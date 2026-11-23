"""Admin command for agencies (project 1): python -m gambit.crm.admin ..."""

from __future__ import annotations

import json

from gambit.crm.admin import main


def run(tmp_path, *args):
    return main(["--db", str(tmp_path / "crm.db"), *args])


def test_new_agency_then_list(tmp_path, capsys):
    assert run(tmp_path, "new-agency", "--name", "Solwise Agency", "--owner-email", "Owner@Example.com") == 0
    assert run(tmp_path, "add-member", "--agency", "1", "--email", "sam@example.com", "--role", "staff") == 0
    capsys.readouterr()
    assert run(tmp_path, "list") == 0
    out = capsys.readouterr().out
    assert "Solwise Agency" in out and "owner@example.com" in out and "sam@example.com" in out
    assert "not yet" in out   # neither has signed in


def test_act_as_agent_bulk_queues(tmp_path, capsys):
    run(tmp_path, "new-agency", "--name", "A", "--owner-email", "o@a.com")
    from gambit.crm.access import Actor
    from gambit.crm.service import CrmService
    from gambit.crm.store import CrmStore
    svc = CrmService(CrmStore(tmp_path / "crm.db"))
    svc.memberships_for("u1", "o@a.com", True)
    owner = Actor.user("u1")
    client = svc.create_client(owner, 1, name="Acme")
    ids = [svc.create_contact(owner, 1, client, first_name=f"P{i}") for i in range(30)]
    tag = svc.create_tag(owner, 1, client, name="Hot")
    assert run(tmp_path, "add-agent", "--agency", "1", "--name", "Tagger", "--purpose", "tags leads",
               "--actions", "contact.bulk_update") == 0
    capsys.readouterr()
    payload = json.dumps({"client_id": client, "contact_ids": ids, "add_tags": [tag]})
    assert run(tmp_path, "act-as-agent", "--agency", "1", "--agent", "1", "--action", "contact.bulk_update",
               "--json", payload) == 0
    assert "Queued for approval #1" in capsys.readouterr().out


def test_act_as_agent_small_runs(tmp_path, capsys):
    run(tmp_path, "new-agency", "--name", "A", "--owner-email", "o@a.com")
    run(tmp_path, "add-agent", "--agency", "1", "--name", "Maker", "--actions", "client.create")
    capsys.readouterr()
    assert run(tmp_path, "act-as-agent", "--agency", "1", "--agent", "1", "--action", "client.create",
               "--json", '{"name": "Made by agent"}') == 0
    assert "Done" in capsys.readouterr().out


def test_remove_last_owner_refused_exit_1(tmp_path, capsys):
    run(tmp_path, "new-agency", "--name", "A", "--owner-email", "o@a.com")
    assert run(tmp_path, "remove-member", "--agency", "1", "--email", "o@a.com") == 1
    assert "at least one owner" in capsys.readouterr().err


def test_unknown_action_exit_2(tmp_path, capsys):
    run(tmp_path, "new-agency", "--name", "A", "--owner-email", "o@a.com")
    run(tmp_path, "add-agent", "--agency", "1", "--name", "Maker", "--actions", "client.create")
    assert run(tmp_path, "act-as-agent", "--agency", "1", "--agent", "1", "--action", "contact.teleport",
               "--json", "{}") == 2


def test_limit_member(tmp_path, capsys):
    run(tmp_path, "new-agency", "--name", "A", "--owner-email", "o@a.com")
    run(tmp_path, "add-member", "--agency", "1", "--email", "s@a.com", "--role", "staff")
    assert run(tmp_path, "limit-member", "--agency", "1", "--email", "s@a.com", "--clients", "") == 0
    assert run(tmp_path, "limit-member", "--agency", "1", "--email", "s@a.com", "--clients", "99") == 1

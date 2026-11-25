"""Templates (project 1): the 5-phase default, copying a setup onto a new client, additive and idempotent apply."""

from __future__ import annotations

import pytest
from agency_support import make_service, member, setup_two_agencies

from gambit.crm.service import Forbidden, Invalid, NotFound
from gambit.crm.templates import DEFAULT_BODY, DEFAULT_NAME


@pytest.fixture
def world(tmp_path):
    svc = make_service(tmp_path)
    a, b, owner, owner_b = setup_two_agencies(svc)
    return svc, a, owner, (b, owner_b)


def test_new_agency_has_default_template(world):
    svc, a, owner, _ = world
    [tpl] = svc.list_templates(owner, a)
    assert tpl["name"] == DEFAULT_NAME == "AI consulting (5 phases)"
    items = tpl["body"]["checklist"]
    assert len(items) == 24
    assert [i["phase"] for i in items][:1] == ["free_week"]
    assert items[0]["title"] == "AI receptionist on missed calls"
    assert {i["phase"] for i in items} == {"free_week", "get_found", "never_lose", "ai_calls_chat", "retainer"}
    assert items == DEFAULT_BODY["checklist"]


def test_new_client_from_default_template_gets_checklist(world):
    svc, a, owner, _ = world
    [tpl] = svc.list_templates(owner, a)
    c = svc.create_client(owner, a, name="Acme", phase="free_week", template_id=tpl["id"])
    groups = svc.checklist(owner, a, c)
    assert [len(groups[p]) for p in groups] == [5, 4, 6, 4, 5]
    assert svc.visible_clients(owner, a)[0]["open_items"] == 5


def test_apply_is_additive_and_idempotent(world):
    svc, a, owner, _ = world
    source = svc.create_client(owner, a, name="Source")
    svc.create_tag(owner, a, source, name="VIP")
    svc.create_field(owner, a, source, key="size", label="Size", type="choice", choices=["S", "L"])
    svc.add_checklist_item(owner, a, source, phase="get_found", title="Logo refresh", tool="Canva")
    tpl = svc.create_template_from_client(owner, a, source, "Small shop")
    target = svc.create_client(owner, a, name="Target")
    svc.create_tag(owner, a, target, name="vip")   # already there, different case
    first = svc.apply_template(owner, a, target, tpl)
    assert first == {"tags": 0, "fields": 1, "checklist": 1}
    assert svc.apply_template(owner, a, target, tpl) == {"tags": 0, "fields": 0, "checklist": 0}
    assert [t["name"] for t in svc.list_tags(owner, a, target)] == ["vip"]   # never changed or removed


def test_create_from_client_round_trips(world):
    svc, a, owner, _ = world
    source = svc.create_client(owner, a, name="Source")
    svc.create_tag(owner, a, source, name="Spring", color="#00aa00")
    svc.create_field(owner, a, source, key="vip", label="VIP", type="yes_no")
    tpl = svc.create_template_from_client(owner, a, source, "Copy")
    body = svc.get_template(owner, a, tpl)["body"]
    assert body["tags"] == [{"name": "Spring", "color": "#00aa00"}]
    assert body["fields"] == [{"key": "vip", "label": "VIP", "type": "yes_no", "choices": []}]


def test_staff_can_apply_cannot_create(world):
    svc, a, owner, _ = world
    c = svc.create_client(owner, a, name="C")
    staff = member(svc, a, "sam@a.com")
    [tpl] = svc.list_templates(staff, a)
    svc.apply_template(staff, a, c, tpl["id"])
    with pytest.raises(Forbidden):
        svc.create_template_from_client(staff, a, c, "Mine")


def test_other_agency_template_not_found(world):
    svc, a, owner, (b, owner_b) = world
    [tpl_b] = svc.list_templates(owner_b, b)
    c = svc.create_client(owner, a, name="C")
    with pytest.raises(NotFound):
        svc.apply_template(owner, a, c, tpl_b["id"])


def test_update_template_checks_body(world):
    svc, a, owner, _ = world
    [tpl] = svc.list_templates(owner, a)
    with pytest.raises(Invalid):
        svc.update_template(owner, a, tpl["id"], name="X", body={"checklist": [{"phase": "build", "title": "t"}]})
    svc.update_template(owner, a, tpl["id"], name="Renamed", body={"checklist": [{"phase": "retainer", "title": "t"}]})
    assert svc.get_template(owner, a, tpl["id"])["body"] == {"tags": [], "fields": [],
                                                              "checklist": [{"phase": "retainer", "title": "t", "tool": ""}]}

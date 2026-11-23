"""CRM contacts (project 1): normalizing, duplicates, tags, custom fields, notes, bulk changes, permanent delete."""

from __future__ import annotations

from contextlib import closing

import pytest
from agency_support import make_service, member, setup_two_agencies

from gambit.crm import normalize
from gambit.crm.service import Forbidden, Invalid, NotFound


@pytest.fixture
def world(tmp_path):
    svc = make_service(tmp_path)
    a, b, owner_a, owner_b = setup_two_agencies(svc)
    client = svc.create_client(owner_a, a, name="Acme Plumbing")
    return svc, a, owner_a, client, (b, owner_b)


@pytest.mark.parametrize("raw, expected", [
    ("(559) 555-0101", ("+15595550101", True)),
    ("559.555.0101 x23", ("+15595550101", True)),
    ("559-555-0101 ext. 4", ("+15595550101", True)),
    ("+1 559 555 0101", ("+15595550101", True)),
    ("15595550101", ("+15595550101", True)),
    ("+44 20 7946 0958", ("+44 20 7946 0958", False)),
    ("555-0101", ("555-0101", False)),
    ("", ("", True)),
])
def test_phone_normalize(raw, expected):
    assert normalize.phone(raw) == expected


def test_email_normalize():
    assert normalize.email("  Ann@X.com ") == "ann@x.com"
    assert normalize.email("") == ""
    for bad in ("ann", "ann@x", "a@@x.com", "a b@x.com"):
        with pytest.raises(Invalid):
            normalize.email(bad)


def test_duplicate_email_case_and_space(world):
    svc, a, owner, client, _ = world
    first = svc.create_contact(owner, a, client, first_name="Ann", email="Ann@X.com ")
    with pytest.raises(Invalid) as err:
        svc.create_contact(owner, a, client, first_name="Ann again", email="ann@x.com")
    assert err.value.existing_id == first
    assert "email" in str(err.value)


def test_duplicate_phone_formats(world):
    svc, a, owner, client, _ = world
    first = svc.create_contact(owner, a, client, first_name="Bo", phone="559-555-0101")
    with pytest.raises(Invalid) as err:
        svc.create_contact(owner, a, client, first_name="Bo", phone="+15595550101")
    assert err.value.existing_id == first
    other = svc.create_contact(owner, a, client, first_name="Cy", email="cy@x.com")
    with pytest.raises(Invalid):
        svc.update_contact(owner, a, client, other, phone="(559) 555 0101")


def test_same_email_allowed_in_another_client(world):
    svc, a, owner, client, _ = world
    other_client = svc.create_client(owner, a, name="Other")
    svc.create_contact(owner, a, client, email="ann@x.com")
    svc.create_contact(owner, a, other_client, email="ann@x.com")


def test_contact_needs_something(world):
    svc, a, owner, client, _ = world
    with pytest.raises(Invalid):
        svc.create_contact(owner, a, client, company="   ")


def test_other_agency_contact_not_found(world):
    svc, a, owner, client, (b, owner_b) = world
    cid = svc.create_contact(owner, a, client, first_name="Ann")
    with pytest.raises(NotFound):
        svc.get_contact(owner_b, b, client, cid)
    with pytest.raises(NotFound):
        svc.get_contact(owner_b, a, client, cid)
    other_client = svc.create_client(owner, a, name="Other")
    with pytest.raises(NotFound):
        svc.get_contact(owner, a, other_client, cid)   # contact belongs to a different client


def test_update_logs_changes(world):
    svc, a, owner, client, _ = world
    cid = svc.create_contact(owner, a, client, first_name="Ann")
    svc.update_contact(owner, a, client, cid, last_name="Lee", email="ann@x.com")
    row = svc.activity(owner, a, target=("contact", cid))[0]
    assert row["action"] == "contact.update"
    assert row["changes"] == {"last_name": ["", "Lee"], "email": ["", "ann@x.com"]}


def test_field_value_type_checks(world):
    svc, a, owner, client, _ = world
    cid = svc.create_contact(owner, a, client, first_name="Ann")
    num = svc.create_field(owner, a, client, key="jobs", label="Jobs done", type="number")
    day = svc.create_field(owner, a, client, key="last_job", label="Last job", type="date")
    pick = svc.create_field(owner, a, client, key="size", label="Size", type="choice", choices=["Small", "Large"])
    yes = svc.create_field(owner, a, client, key="vip", label="VIP", type="yes_no")
    svc.set_field_value(owner, a, client, cid, num, "12.5")
    svc.set_field_value(owner, a, client, cid, day, "2026-11-01")
    svc.set_field_value(owner, a, client, cid, pick, "Large")
    svc.set_field_value(owner, a, client, cid, yes, "yes")
    for field, bad in ((num, "twelve"), (day, "11/01/2026"), (pick, "Medium"), (yes, "maybe")):
        with pytest.raises(Invalid):
            svc.set_field_value(owner, a, client, cid, field, bad)
    values = {v["key"]: v["value"] for v in svc.get_contact(owner, a, client, cid)["fields"]}
    assert values == {"jobs": "12.5", "last_job": "2026-11-01", "size": "Large", "vip": "yes"}
    with pytest.raises(Invalid):
        svc.create_field(owner, a, client, key="jobs", label="Again", type="text")


def test_tags_unique_case_insensitive(world):
    svc, a, owner, client, _ = world
    svc.create_tag(owner, a, client, name="VIP")
    with pytest.raises(Invalid):
        svc.create_tag(owner, a, client, name="vip")


def test_bulk_update_one_row_per_contact_shared_batch(world):
    svc, a, owner, client, _ = world
    ids = [svc.create_contact(owner, a, client, first_name=f"P{i}") for i in range(3)]
    tag = svc.create_tag(owner, a, client, name="Spring promo")
    assert svc.bulk_update(owner, a, client, ids, add_tags=[tag]) == 3
    rows = svc.activity(owner, a, action="contact.bulk_update")
    assert len(rows) == 3 and len({r["batch_id"] for r in rows}) == 1
    assert all(t["name"] == "Spring promo" for i in ids for t in svc.get_contact(owner, a, client, i)["tags"])
    svc.bulk_update(owner, a, client, ids[:1], remove_tags=[tag], archive=True)
    assert svc.get_contact(owner, a, client, ids[0])["tags"] == []
    assert svc.get_contact(owner, a, client, ids[0])["archived_at"]


def test_bulk_update_ignores_other_clients_contacts(world):
    svc, a, owner, client, _ = world
    other_client = svc.create_client(owner, a, name="Other")
    foreign = svc.create_contact(owner, a, other_client, first_name="X")
    tag = svc.create_tag(owner, a, client, name="T")
    with pytest.raises(NotFound):
        svc.bulk_update(owner, a, client, [foreign], add_tags=[tag])


def test_delete_contact_leaves_no_details(world):
    svc, a, owner, client, _ = world
    cid = svc.create_contact(owner, a, client, first_name="Zelda", last_name="Quist", email="zelda.quist@x.com",
                             phone="559-555-0199", company="Quist Farms")
    svc.update_contact(owner, a, client, cid, email="zq@x.com")
    svc.add_note(owner, a, client, cid, "Zelda wants a quote for zelda.quist@x.com")
    field = svc.create_field(owner, a, client, key="code", label="Code", type="text")
    svc.set_field_value(owner, a, client, cid, field, "Quist-77")
    svc.delete_contact(owner, a, client, cid)
    with closing(svc.store.connect()) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for table in tables:
            for row in conn.execute(f"SELECT * FROM {table}"):
                text = " ".join(str(v) for v in tuple(row))
                for secret in ("Zelda", "Quist", "zq@x.com", "5595550199", "Quist-77"):
                    assert secret not in text, (table, secret)


def test_staff_cannot_delete_contact(world):
    svc, a, owner, client, _ = world
    staff = member(svc, a, "sam@a.com")
    cid = svc.create_contact(staff, a, client, first_name="Ann")
    with pytest.raises(Forbidden):
        svc.delete_contact(staff, a, client, cid)


def test_search_by_phone_digits_and_name(world):
    svc, a, owner, client, _ = world
    svc.create_contact(owner, a, client, first_name="Ann", phone="559-555-0101")
    svc.create_contact(owner, a, client, first_name="Bob", company="Bobcat Co")
    rows, total = svc.list_contacts(owner, a, client, q="555 0101")
    assert total == 1 and rows[0]["first_name"] == "Ann"
    rows, total = svc.list_contacts(owner, a, client, q="bobcat")
    assert total == 1 and rows[0]["first_name"] == "Bob"


def test_filter_by_tag_and_page_size_50(world):
    svc, a, owner, client, _ = world
    ids = [svc.create_contact(owner, a, client, first_name=f"P{i:03d}") for i in range(60)]
    tag = svc.create_tag(owner, a, client, name="T")
    svc.bulk_update(owner, a, client, ids[:7], add_tags=[tag])
    rows, total = svc.list_contacts(owner, a, client)
    assert total == 60 and len(rows) == 50
    rows, total = svc.list_contacts(owner, a, client, page=2)
    assert len(rows) == 10
    rows, total = svc.list_contacts(owner, a, client, tag_id=tag)
    assert total == 7


def test_archived_hidden_from_list(world):
    svc, a, owner, client, _ = world
    cid = svc.create_contact(owner, a, client, first_name="Ann")
    svc.archive_contact(owner, a, client, cid)
    assert svc.list_contacts(owner, a, client)[1] == 0
    assert svc.list_contacts(owner, a, client, include_archived=True)[1] == 1


def test_notes_listed_newest_first(world):
    svc, a, owner, client, _ = world
    cid = svc.create_contact(owner, a, client, first_name="Ann")
    svc.add_note(owner, a, client, cid, "first")
    svc.add_note(owner, a, client, cid, "second")
    assert [n["body"] for n in svc.get_contact(owner, a, client, cid)["notes"]] == ["second", "first"]
    with pytest.raises(Invalid):
        svc.add_note(owner, a, client, cid, "   ")

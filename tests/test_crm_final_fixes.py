"""Fixes from the final review of the CRM foundation (2026-11-22)."""

from __future__ import annotations

import csv
import io
from contextlib import closing

import pytest
from agency_support import make_service, setup_two_agencies

from gambit.crm import csvio
from gambit.crm.access import Actor
from gambit.crm.service import Queued


def _csv(rows) -> bytes:
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


@pytest.fixture
def world(tmp_path):
    svc = make_service(tmp_path)
    a, _b, owner, _ = setup_two_agencies(svc)
    client = svc.create_client(owner, a, name="Acme")
    return svc, a, owner, client


def _bot(svc, a, owner, actions):
    return Actor.agent(svc.register_agent(owner, a, name="Bot", purpose="", allowed_actions=actions))


def test_i1_shared_office_phone_is_not_one_person_in_a_file(world):
    svc, a, owner, client = world
    data = _csv([["Name", "Email", "Phone"], ["Jane Roe", "jane@acme.com", "559-555-0100 x12"],
                 ["Bob Poe", "bob@acme.com", "559-555-0100 x14"]])
    preview = svc.preview_import(owner, a, client, data, None)
    assert preview["in_file_duplicates"] == 0
    result = svc.run_import(owner, a, client, data, None, overwrite=False, consent_confirmed=False, file_name="f.csv")
    emails = {r["email"] for r in svc.list_contacts(owner, a, client)[0]}
    assert "jane@acme.com" in emails and (("bob@acme.com" in emails) or result["problems"])


def test_i1_overwrite_never_turns_one_person_into_another(world):
    svc, a, owner, client = world
    jane = svc.create_contact(owner, a, client, first_name="Jane", email="jane@acme.com", phone="(559) 555-0100")
    svc.run_import(owner, a, client, _csv([["Name", "Email", "Phone"], ["Carl Doe", "carl@acme.com", "559-555-0100"]]),
                   None, overwrite=True, consent_confirmed=False, file_name="f.csv")
    got = svc.get_contact(owner, a, client, jane)
    assert (got["first_name"], got["email"]) == ("Jane", "jane@acme.com")


def test_i2_failed_approved_import_leaves_nothing_behind(world, monkeypatch):
    svc, a, owner, client = world
    bot = _bot(svc, a, owner, ["contact.import"])
    with pytest.raises(Queued) as q:
        svc.run_import(bot, a, client, _csv([["Email"], ["ann@x.com"], ["bo@x.com"]]), None, overwrite=False,
                       consent_confirmed=False, file_name="f.csv")
    from gambit.crm import service as service_mod
    from gambit.crm.errors import Invalid
    real = service_mod.CrmService._import_extras
    calls = {"n": 0}

    def boom(self, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise Invalid("Something went wrong on row 3.")
        return real(self, *args, **kwargs)
    monkeypatch.setattr(service_mod.CrmService, "_import_extras", boom)
    note = svc.decide_approval(owner, a, q.value.approval_id, approve=True)
    assert note.startswith("Not done")
    assert svc.list_contacts(owner, a, client)[1] == 0


def test_i3_symbol_only_header_does_not_stop_the_import(world):
    svc, a, owner, client = world
    assert 0 not in csvio.guess_mapping(["#", "Name", "Email"])
    result = svc.run_import(owner, a, client, _csv([["#", "Name", "Email"], ["1", "Ann Lee", "ann@x.com"]]),
                            {0: "field:#", 1: "full_name", 2: "email"}, overwrite=False, consent_confirmed=False,
                            file_name="f.csv")
    assert result["created"] == 1


def test_i4_imported_opt_in_never_overrides_an_opt_out(world):
    svc, a, owner, client = world
    cid = svc.create_contact(owner, a, client, email="ann@x.com")
    svc.record_consent(owner, a, client, cid, channel="email", status="opted_out", source="reply", evidence="Unsubscribed")
    result = svc.run_import(owner, a, client, _csv([["Email", "Email opt in"], ["ann@x.com", "yes"]]), None, overwrite=True,
                            consent_confirmed=True, file_name="old.csv")
    assert svc.current_consent(owner, a, client, cid)["email"] == "opted_out"
    assert result["problems"]


def test_i5_agent_cannot_clear_an_opt_out(world):
    svc, a, owner, client = world
    cid = svc.create_contact(owner, a, client, email="ann@x.com")
    svc.record_consent(owner, a, client, cid, channel="sms", status="opted_out", source="reply", evidence="STOP")
    bot = _bot(svc, a, owner, ["consent.record"])
    with pytest.raises(Queued):
        svc.record_consent(bot, a, client, cid, channel="sms", status="unknown", source="chat")
    assert svc.current_consent(owner, a, client, cid)["sms"] == "opted_out"


def test_i6_imported_opt_outs_kept_without_the_consent_tick(world):
    svc, a, owner, client = world
    svc.run_import(owner, a, client, _csv([["Email", "Email consent"], ["bob@x.com", "unsubscribed"], ["ann@x.com", "yes"]]),
                   None, overwrite=False, consent_confirmed=False, file_name="crm.csv")
    by_email = {r["email"]: r["id"] for r in svc.list_contacts(owner, a, client)[0]}
    assert svc.current_consent(owner, a, client, by_email["bob@x.com"])["email"] == "opted_out"
    assert svc.current_consent(owner, a, client, by_email["ann@x.com"])["email"] == "unknown"


def test_i7_deleting_a_contact_closes_requests_that_name_them(world):
    svc, a, owner, client = world
    cid = svc.create_contact(owner, a, client, first_name="Jane", email="jane@x.com")
    bot = _bot(svc, a, owner, ["consent.record", "contact.import"])
    with pytest.raises(Queued) as q1:
        svc.record_consent(bot, a, client, cid, channel="sms", status="opted_in", source="chat", evidence="jane said yes")
    with pytest.raises(Queued) as q2:
        svc.run_import(bot, a, client, _csv([["Email"], ["jane@x.com"]]), None, overwrite=False, consent_confirmed=False,
                       file_name="f.csv")
    svc.delete_contact(owner, a, client, cid)
    with closing(svc.store.connect()) as conn:
        rows = conn.execute("SELECT status, payload FROM approvals WHERE id IN (?, ?)",
                            (q1.value.approval_id, q2.value.approval_id)).fetchall()
    assert rows[0]["status"] == "expired" and rows[0]["payload"] == "{}"
    assert rows[1]["status"] == "pending" and "jane" not in rows[1]["payload"]   # the import goes on without her


def test_skip_every_column_imports_nothing(world):
    svc, a, owner, client = world
    result = svc.run_import(owner, a, client, _csv([["Email"], ["ann@x.com"]]), {}, overwrite=False,
                            consent_confirmed=False, file_name="f.csv")
    assert result["created"] == 0 and svc.list_contacts(owner, a, client)[1] == 0


def test_export_field_named_like_a_column_does_not_collide(world):
    svc, a, owner, client = world
    cid = svc.create_contact(owner, a, client, email="ann@x.com", source="manual")
    field = svc.create_field(owner, a, client, key="source", label="source", type="text")
    svc.set_field_value(owner, a, client, cid, field, "Facebook ad")
    header = next(csv.reader(io.StringIO(svc.export_contacts(owner, a, client).decode("utf-8-sig"))))
    assert len(header) == len(set(header))


def test_approved_bulk_with_a_deleted_tag_applies_the_rest(world):
    svc, a, owner, client = world
    ids = [svc.create_contact(owner, a, client, first_name=f"P{i}") for i in range(30)]
    keep = svc.create_tag(owner, a, client, name="Keep")
    gone = svc.create_tag(owner, a, client, name="Gone")
    bot = _bot(svc, a, owner, ["contact.bulk_update"])
    with pytest.raises(Queued) as q:
        svc.bulk_update(bot, a, client, ids, add_tags=[keep, gone])
    svc.delete_tag(owner, a, client, gone)
    svc.decide_approval(owner, a, q.value.approval_id, approve=True)
    assert svc.list_contacts(owner, a, client, tag_id=keep)[1] == 30

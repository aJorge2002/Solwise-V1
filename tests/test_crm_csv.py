"""CSV import and export (project 1): real-world files, matching, consent, the 10,000-row cap, safe export."""

from __future__ import annotations

import csv
import io

import pytest
from agency_support import make_service, member, setup_two_agencies

from gambit.crm import csvio
from gambit.crm.access import Actor
from gambit.crm.service import Forbidden, Invalid, Queued


@pytest.fixture
def world(tmp_path):
    svc = make_service(tmp_path)
    a, _b, owner, _ = setup_two_agencies(svc)
    client = svc.create_client(owner, a, name="Acme")
    return svc, a, owner, client


def _csv(rows, *, sep=",", encoding="utf-8", bom=False) -> bytes:
    out = io.StringIO()
    csv.writer(out, delimiter=sep, lineterminator="\r\n").writerows(rows)
    data = out.getvalue().encode(encoding)
    return (b"\xef\xbb\xbf" + data) if bom else data


def test_bom_and_cp1252():
    headers, rows = csvio.read_csv(_csv([["First Name", "Email"], ["Zoë", "zoe@x.com"]], bom=True))
    assert headers == ["First Name", "Email"] and rows == [["Zoë", "zoe@x.com"]]
    headers, rows = csvio.read_csv(_csv([["First Name", "Email"], ["José", "jose@x.com"]], encoding="cp1252"))
    assert rows[0][0] == "José"


def test_semicolon_and_tab_files():
    for sep in (";", "\t"):
        headers, rows = csvio.read_csv(_csv([["Name", "Phone"], ["Ann Lee", "559-555-0101"]], sep=sep))
        assert headers == ["Name", "Phone"] and rows == [["Ann Lee", "559-555-0101"]]


def test_header_guessing():
    mapping = csvio.guess_mapping([" First  name", "LAST_NAME", "E-mail", "Mobile", "Business", "Tags", "SMS consent",
                                   "Favorite color"])
    assert mapping == {0: "first_name", 1: "last_name", 2: "email", 3: "phone", 4: "company", 5: "tags",
                       6: "consent_sms", 7: "field:Favorite color"}
    assert csvio.guess_mapping(["Full Name"]) == {0: "full_name"}


def test_10001_rows_refused():
    rows = [["Email"]] + [[f"p{i}@x.com"] for i in range(10_001)]
    with pytest.raises(Invalid):
        csvio.read_csv(_csv(rows))
    csvio.read_csv(_csv(rows[:10_001]))   # exactly 10,000 data rows is fine


def test_preview_counts_and_in_file_duplicates(world):
    svc, a, owner, client = world
    svc.create_contact(owner, a, client, first_name="Old", email="old@x.com")
    data = _csv([["Name", "Email", "Phone"],
                 ["Ann Lee", "ann@x.com", "(559) 555-0101"],
                 ["Ann L.", "ANN@x.com ", ""],                 # same person, same file
                 ["Bo", "", "559.555.0101 x2"],                 # same phone as Ann
                 ["Old Friend", "old@x.com", ""],               # already a contact
                 ["", "", ""],                                  # blank row
                 ["Bad", "not-an-email", ""]])
    preview = svc.preview_import(owner, a, client, data, None)
    assert preview["total"] == 5
    assert len(preview["new"]) == 1 and preview["new"][0]["email"] == "ann@x.com"
    assert preview["in_file_duplicates"] == 2
    assert len(preview["matches"]) == 1
    assert [p["row"] for p in preview["problems"]] == [7]
    assert svc.list_contacts(owner, a, client)[1] == 1   # preview writes nothing


def test_match_fills_empty_only_unless_overwrite(world):
    svc, a, owner, client = world
    cid = svc.create_contact(owner, a, client, first_name="Ann", email="ann@x.com")
    data = _csv([["First name", "Last name", "Email"], ["Annie", "Lee", "ann@x.com"]])
    svc.run_import(owner, a, client, data, None, overwrite=False, consent_confirmed=False, file_name="list.csv")
    got = svc.get_contact(owner, a, client, cid)
    assert (got["first_name"], got["last_name"]) == ("Ann", "Lee")
    svc.run_import(owner, a, client, data, None, overwrite=True, consent_confirmed=False, file_name="list.csv")
    assert svc.get_contact(owner, a, client, cid)["first_name"] == "Annie"


def test_import_creates_tags_fields_and_is_one_batch(world):
    svc, a, owner, client = world
    data = _csv([["Name", "Email", "Tags", "Favorite color"],
                 ["Ann Lee", "ann@x.com", "VIP; Spring promo", "Blue"],
                 ["Bo Diaz", "bo@x.com", "vip", ""]])
    result = svc.run_import(owner, a, client, data, None, overwrite=False, consent_confirmed=False, file_name="list.csv")
    assert result["created"] == 2
    assert sorted(t["name"] for t in svc.list_tags(owner, a, client)) == ["Spring promo", "VIP"]
    [ann] = svc.list_contacts(owner, a, client, q="ann")[0]
    assert {f["label"]: f["value"] for f in svc.get_contact(owner, a, client, ann["id"])["fields"]} == {"Favorite color": "Blue"}
    rows = [r for r in svc.activity(owner, a, client_id=client) if r["action"] != "client.create"]
    assert len({r["batch_id"] for r in rows}) == 1


def test_consent_column_ignored_without_confirmation(world):
    svc, a, owner, client = world
    data = _csv([["Email", "SMS consent"], ["ann@x.com", "yes"], ["bo@x.com", "no"]])
    svc.run_import(owner, a, client, data, None, overwrite=False, consent_confirmed=False, file_name="list.csv")
    [ann] = svc.list_contacts(owner, a, client, q="ann")[0]
    assert svc.current_consent(owner, a, client, ann["id"])["sms"] == "unknown"
    svc.run_import(owner, a, client, data, None, overwrite=False, consent_confirmed=True, file_name="list.csv")
    got = svc.get_contact(owner, a, client, ann["id"])
    assert got["consent"]["sms"] == "opted_in"
    assert got["consent_history"][0]["source"] == "import" and got["consent_history"][0]["evidence"] == "list.csv"


def test_row_problems_do_not_stop_the_import(world):
    svc, a, owner, client = world
    svc.create_field(owner, a, client, key="jobs", label="Jobs", type="number")
    data = _csv([["Email", "Jobs"], ["ann@x.com", "three"], ["nope", "2"], ["bo@x.com", "4"]])
    result = svc.run_import(owner, a, client, data, {0: "email", 1: "field:jobs"}, overwrite=False,
                            consent_confirmed=False, file_name="f.csv")
    assert result["created"] == 2 and len(result["problems"]) == 2


def test_agent_import_is_queued_then_approved(world):
    svc, a, owner, client = world
    bot = Actor.agent(svc.register_agent(owner, a, name="Importer", purpose="", allowed_actions=["contact.import"]))
    data = _csv([["Email"], ["ann@x.com"]])
    with pytest.raises(Queued) as q:
        svc.run_import(bot, a, client, data, None, overwrite=False, consent_confirmed=False, file_name="f.csv")
    assert svc.list_contacts(owner, a, client)[1] == 0
    assert "1" in svc.decide_approval(owner, a, q.value.approval_id, approve=True)
    assert svc.list_contacts(owner, a, client)[1] == 1


def test_export_escapes_formulas(world):
    svc, a, owner, client = world
    svc.create_contact(owner, a, client, first_name='=HYPERLINK("http://evil.example","x")', company="@SUM(1)",
                       email="ann@x.com")
    data = svc.export_contacts(owner, a, client)
    assert data.startswith(b"\xef\xbb\xbf")
    text = data.decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "'@SUM(1)" in text
    assert csvio.safe_cell("-1") == "'-1" and csvio.safe_cell("+1 559") == "'+1 559" and csvio.safe_cell("ok") == "ok"
    assert svc.activity(owner, a, action="contact.export")[0]["summary"] == "Exported 1 contacts"


def test_staff_cannot_export(world):
    svc, a, owner, client = world
    staff = member(svc, a, "sam@a.com")
    with pytest.raises(Forbidden):
        svc.export_contacts(staff, a, client)


def test_decided_import_request_keeps_no_rows(world):
    svc, a, owner, client = world
    bot = Actor.agent(svc.register_agent(owner, a, name="Importer", purpose="", allowed_actions=["contact.import"]))
    with pytest.raises(Queued) as q:
        svc.run_import(bot, a, client, _csv([["Email"], ["secret.person@x.com"]]), None, overwrite=False,
                       consent_confirmed=False, file_name="f.csv")
    svc.decide_approval(owner, a, q.value.approval_id, approve=False)
    from contextlib import closing
    with closing(svc.store.connect()) as conn:
        assert conn.execute("SELECT payload FROM approvals WHERE id = ?", (q.value.approval_id,)).fetchone()[0] == "{}"

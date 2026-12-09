"""Phase 2 CRM fixes (2026-11-23): the deferred minor gaps from the CRM foundation review, one test (or two) per gap."""

from __future__ import annotations

import csv
import io

import pytest
from test_agency_web import AgencyEnv, text

from gambit.crm.access import Actor
from gambit.crm.errors import Queued

HUGE = "99999999999999999999999"


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path)


@pytest.fixture
def owner(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    return client, agency, actor


def _staff(env, agency, email="sam@agency.com", role="staff"):
    env.svc.add_member(agency, email, role)
    client = env.signed_in(email)
    client.get("/agency")
    return client


def _csv(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


# ---------------------------------------------------------------- 1. open redirect through "back"
@pytest.mark.parametrize("back", ["https://evil.example/x", "//evil.example/x", "/\\evil.example", "javascript:alert(1)",
                                  "http:/evil.example"])
def test_phase2_back_after_invalid_stays_on_this_site(env, owner, back):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    csrf = env.csrf(client)
    for url, data in ((f"/agency/c/{c}/contacts/new", {}), (f"/agency/c/{c}/contacts", {})):
        response = client.post(url, data={"csrf": csrf, "back": back, **data})
        assert response.status_code == 302
        location = response.headers["Location"]
        assert "evil" not in location and not location.startswith("javascript"), (url, location)


def test_phase2_back_to_a_page_here_still_works(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    response = client.post(f"/agency/c/{c}/contacts", data={"csrf": env.csrf(client), "back": f"/agency/c/{c}/contacts?page=2"})
    assert response.headers["Location"].endswith(f"/agency/c/{c}/contacts?page=2")


# ---------------------------------------------------------------- 2. huge numbers in the address
def test_phase2_huge_numbers_are_not_a_server_error(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    env.svc.create_contact(actor, agency, c, first_name="Ann")
    assert client.get(f"/agency/c/{c}/contacts?page={HUGE}").status_code == 200
    assert client.get(f"/agency/c/{c}/contacts?page=-5").status_code == 200
    assert client.get(f"/agency/c/{c}/contacts?tag={HUGE}").status_code in (200, 404)
    assert client.get(f"/agency/activity?client={HUGE}").status_code == 404
    assert client.get(f"/agency/c/{HUGE}").status_code == 404
    assert client.get(f"/agency/c/{c}/contacts/{HUGE}").status_code == 404


def test_phase2_service_clamps_a_huge_page(env, owner):
    _client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    rows, total = env.svc.list_contacts(actor, agency, c, page=10**30)
    assert rows == [] and total == 0


# ---------------------------------------------------------------- 3. duplicate email on edit links the existing contact
def test_phase2_duplicate_email_on_edit_links_the_existing_contact(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", email="ann@x.com")
    bo = env.svc.create_contact(actor, agency, c, first_name="Bo", email="bo@x.com")
    response = client.post(f"/agency/c/{c}/contacts/{bo}", data={"csrf": env.csrf(client), "first_name": "Bo",
                                                                 "email": "ann@x.com"}, follow_redirects=True)
    page = text(response)
    assert "already exists" in page
    assert f'href="/agency/c/{c}/contacts/{ann}"' in page and "Open the contact that has it" in page


# ---------------------------------------------------------------- 4. a client-role login never sees the Clients item
def test_phase2_client_role_does_not_see_the_clients_nav(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    env.svc.invite_client_user(actor, agency, c, "pat@valley.example")
    pat = env.signed_in("pat@valley.example")
    page = text(pat.get("/workspace"))
    assert ">Clients<" not in page
    assert ">Clients<" in text(client.get("/workspace"))   # the owner still does


# ---------------------------------------------------------------- 5. an edited mapping is previewed again before import
def test_phase2_edited_mapping_is_previewed_again(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    data = _csv([["Name", "Email"], ["Ann Lee", "ann@x.com"], ["Bo Diaz", "bo@x.com"], ["", "bo@x.com"]])
    page = text(client.post(f"/agency/c/{c}/import", data={"csrf": env.csrf(client), "file": (io.BytesIO(data), "l.csv")},
                            content_type="multipart/form-data"))
    assert "2 new" in page
    token = page.split('name="token" value="')[1].split('"')[0]
    # the email column is now skipped: the third row has nothing left, so the counts change
    response = client.post(f"/agency/c/{c}/import/confirm", data={"csrf": env.csrf(client), "token": token,
                                                                 "map_0": "full_name", "map_1": ""})
    assert response.status_code == 200
    again = text(response)
    assert "You changed the columns" in again and "1 rows with a problem" in again
    assert env.svc.list_contacts(actor, agency, c)[1] == 0   # nothing saved yet
    response = client.post(f"/agency/c/{c}/import/confirm", data={"csrf": env.csrf(client), "token": token,
                                                                 "map_0": "full_name", "map_1": ""})
    assert response.status_code == 302
    assert env.svc.list_contacts(actor, agency, c)[1] == 2


# ---------------------------------------------------------------- 6. approvals say what will change
def test_phase2_approvals_show_the_change(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    tag = env.svc.create_tag(actor, agency, c, name="VIP")
    ids = [env.svc.create_contact(actor, agency, c, first_name=f"Person{n:02d}") for n in range(26)]
    bot = Actor.agent(env.svc.register_agent(actor, agency, name="Bot", purpose="",
                                             allowed_actions=["contact.bulk_update", "consent.record"]))
    with pytest.raises(Queued):
        env.svc.bulk_update(bot, agency, c, ids, add_tags=[tag])
    with pytest.raises(Queued):
        env.svc.record_consent(bot, agency, c, ids[0], channel="sms", status="opted_in", source="form",
                               evidence="Ticked the box")
    page = text(client.get("/agency/approvals"))
    assert "Add tag VIP" in page and "26 contacts" in page
    assert "Person00" in page and "Person01" in page and "Person25" not in page   # only the first few names
    assert "Text: opted in" in page and "Ticked the box" in page


def test_phase2_approvals_count_import_rows(env, owner):
    _client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    bot = Actor.agent(env.svc.register_agent(actor, agency, name="Bot", purpose="", allowed_actions=["contact.import"]))
    data = _csv([["Name", "Email"], ["Ann Lee", "ann@x.com"], ["Bo Diaz", "bo@x.com"]])
    with pytest.raises(Queued):
        env.svc.run_import(bot, agency, c, data, None, overwrite=False, consent_confirmed=False, file_name="l.csv")
    [row] = env.svc.pending_approvals(actor, agency)
    assert row["count"] == 2 and "Ann Lee" in row["names"] and any("l.csv" in line for line in row["changes"])


# ---------------------------------------------------------------- 7. edit an agent, edit a template, staff may apply
def test_phase2_owner_edits_an_agents_permissions(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    bot = env.svc.register_agent(actor, agency, name="Bot", purpose="", allowed_actions=["note.create"])
    page = text(client.get(f"/agency/agents/{bot}"))
    assert "Bot" in page and 'value="note.create" checked' in page
    response = client.post(f"/agency/agents/{bot}", data={"csrf": env.csrf(client), "actions": ["contact.create", "tag.create"],
                                                          "clients": [str(c)]})
    assert response.status_code == 302
    [agent] = env.svc.list_agents(actor, agency)
    assert agent["allowed_actions"] == ["contact.create", "tag.create"] and agent["clients"] == [c]
    assert f'href="/agency/agents/{bot}"' in text(client.get("/agency/agents"))


def test_phase2_owner_edits_a_template(env, owner):
    client, agency, actor = owner
    [tpl] = env.svc.list_templates(actor, agency)
    page = text(client.get(f"/agency/templates/{tpl['id']}"))
    assert "AI receptionist on missed calls" in page
    form = {"csrf": env.csrf(client), "name": "Short board", "tags": "VIP\nLead", "fields": "Budget | number\nSize | choice | S, M, L",
            **{f"checklist_{p}": "" for p in ("free_week", "get_found", "never_lose", "ai_calls_chat", "retainer")}}
    form["checklist_free_week"] = "Call them | Phone\nSend a recap"
    assert client.post(f"/agency/templates/{tpl['id']}", data=form).status_code == 302
    got = env.svc.get_template(actor, agency, tpl["id"])
    assert got["name"] == "Short board"
    assert [t["name"] for t in got["body"]["tags"]] == ["VIP", "Lead"]
    assert got["body"]["fields"][1] == {"key": "size", "label": "Size", "type": "choice", "choices": ["S", "M", "L"]}
    assert got["body"]["checklist"] == [{"phase": "free_week", "title": "Call them", "tool": "Phone"},
                                        {"phase": "free_week", "title": "Send a recap", "tool": ""}]


def test_phase2_staff_cannot_edit_agents_or_templates_but_may_apply(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    bot = env.svc.register_agent(actor, agency, name="Bot", purpose="", allowed_actions=["note.create"])
    [tpl] = env.svc.list_templates(actor, agency)
    staff = _staff(env, agency)
    assert staff.get(f"/agency/agents/{bot}").status_code == 404
    assert staff.get(f"/agency/templates/{tpl['id']}").status_code == 404
    page = text(staff.get(f"/agency/c/{c}/about"))
    assert "Copy in a template" in page and "Save this setup as a template" not in page
    staff.post("/agency/templates", data={"csrf": env.csrf(staff), "op": "apply", "client_id": str(c),
                                          "template_id": str(tpl["id"])})
    assert env.svc.checklist(actor, agency, c)["free_week"]


# ---------------------------------------------------------------- 8. activity names people and filters
def test_phase2_activity_names_members_and_filters(env, owner):
    client, agency, actor = owner
    env.svc.create_client(actor, agency, name="Acme")
    bot = env.svc.register_agent(actor, agency, name="Lead bot", purpose="", allowed_actions=["client.create"])
    env.svc.create_client(Actor.agent(bot), agency, name="Bot Co")
    page = text(client.get("/agency/activity"))
    assert "owner@agency.com" in page and f"by {actor}" not in page and "Lead bot" in page
    # R20 (UI revamp 3f): old words '<ul class="ag-items">' and '<select name="actor"'; the same list and filters, restyled
    page = text(client.get(f"/agency/activity?actor=agent:{bot}"))
    assert "Bot Co" in page and "Acme" not in page.split('aria-labelledby="act-list"')[1]
    page = text(client.get("/agency/activity?action=agent.manage"))
    assert "Registered Lead bot" in page and "Bot Co" not in page.split('aria-labelledby="act-list"')[1]
    assert 'name="actor"' in page and 'name="action"' in page


# ---------------------------------------------------------------- 9. contact search stays out of the address
def test_phase2_contact_search_is_a_post_and_not_in_the_url(env, owner):
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    env.svc.create_contact(actor, agency, c, first_name="Ann", email="ann@x.com")
    env.svc.create_contact(actor, agency, c, first_name="Bo", email="bo@x.com")
    page = text(client.get(f"/agency/c/{c}/contacts"))
    # R20 (UI revamp 3c, spec 8.8): old words 'method="post" class="ag-row" role="search"'; the search is still a posted form
    # 2026-12-09: the search row is "ui-form ui-search"; still a posted form
    assert 'class="ui-form ui-search" method="post" role="search"' in page
    response = client.post(f"/agency/c/{c}/contacts", data={"csrf": env.csrf(client), "op": "search", "q": "ann@x.com"})
    assert response.status_code == 302 and "ann" not in response.headers["Location"]
    page = text(client.get(response.headers["Location"]))
    assert "ann@x.com" in page and "bo@x.com" not in page
    assert "ann%40x.com" not in page and "q=ann" not in page   # paging links carry no search words
    assert client.post(f"/agency/c/{c}/contacts", data={"op": "search", "q": "ann"}).status_code == 403   # CSRF
    client.post(f"/agency/c/{c}/contacts", data={"csrf": env.csrf(client), "op": "search", "q": ""})
    assert "bo@x.com" in text(client.get(f"/agency/c/{c}/contacts"))


def test_phase2_review_r3_search_words_stay_out_of_the_cookie(env, owner):
    """Review R3 (2026-11-23): Flask's session is a signed, readable cookie, so searched names and emails must not be kept
    in it (and one search per client could overflow the browser's 4 KB cookie)."""
    import base64
    import zlib
    client, agency, actor = owner
    c = env.svc.create_client(actor, agency, name="Acme")
    env.svc.create_contact(actor, agency, c, first_name="Ann", email="ann@x.com")
    client.post(f"/agency/c/{c}/contacts", data={"csrf": env.csrf(client), "op": "search", "q": "ann@x.com"})
    cookie = client.get_cookie("gambit_session")
    raw = cookie.value.split(".")[1] if cookie.value.startswith(".") else cookie.value.split(".")[0]
    raw += "=" * (-len(raw) % 4)
    data = base64.urlsafe_b64decode(raw)
    data = zlib.decompress(data) if cookie.value.startswith(".") else data
    assert b"ann@x.com" not in data
    assert "ann@x.com" in text(client.get(f"/agency/c/{c}/contacts"))   # the search still applies

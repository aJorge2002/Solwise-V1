"""Account templates pages (2026-11-24): the agency Account templates page (packs and saved: rename, delete, download,
upload), the per client page (save, preview, apply, "Turn them all on") and the template select on the add client form.
Owner and admin only; other agencies' templates and clients are 404; every POST needs CSRF."""

from __future__ import annotations

import io
import json
import re

import pytest
from test_agency_web import AgencyEnv, text

from gambit.automations import account_templates as at


@pytest.fixture
def env(tmp_path):
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    return client, agency, actor, c


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def visible(html):
    body = html.split("<main", 1)[-1].split("</main>", 1)[0]
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))


def no_dashes(page):
    for dash in ("–", "—", " - "):
        assert dash not in visible(page), dash


def rows(env, sql, *args):
    return [dict(r) for r in env.svc.store.connect().execute(sql, args)]


def test_agency_page_lists_packs_and_saved_with_no_dashes(env, world):
    client, agency, actor, _c = world
    at.save_upload(env.svc, actor, agency, name="Plumber setup", description="Our best", body=at.PACKS["any_business"]["body"])
    page = text(client.get("/agency/account-templates"))
    for name in ("Home services", "Health and beauty", "Restaurants and shops", "Any business", "Plumber setup"):
        assert name in page
    # R20 (UI revamp 2.7): the menu link moved to Agency More; only that assertion's fetch address changes
    assert "Upload" in page and 'href="/agency/account-templates"' in text(client.get("/agency/more"))
    no_dashes(page)


def test_upload_rename_download_and_delete(env, world):
    client, agency, actor, _c = world
    data = at.to_file("Uploaded", "From a file", at.PACKS["home_services"]["body"])
    got = client.post("/agency/account-templates", data={"csrf": env.csrf(client), "op": "upload",
                                                         "file": (io.BytesIO(data), "t.json")})
    assert got.status_code == 302
    [saved] = at.list_saved(env.svc, actor, agency)
    assert (saved["name"], saved["description"]) == ("Uploaded", "From a file")
    post(env, client, "/agency/account-templates", op="rename", template_id=str(saved["id"]), name="Renamed",
         description="")
    assert at.get_saved(env.svc, actor, agency, saved["id"])["name"] == "Renamed"
    down = post(env, client, "/agency/account-templates", op="download", ref=f"saved:{saved['id']}")
    assert down.status_code == 200 and "attachment" in down.headers["Content-Disposition"]
    assert down.headers["Cache-Control"] == "no-store"
    assert at.read_file(down.get_data())[0] == "Renamed"
    pack = post(env, client, "/agency/account-templates", op="download", ref="pack:health_beauty")
    assert at.read_file(pack.get_data())[0] == "Health and beauty"
    post(env, client, "/agency/account-templates", op="delete", template_id=str(saved["id"]))
    assert at.list_saved(env.svc, actor, agency) == []
    assert rows(env, "SELECT COUNT(*) AS n FROM activity WHERE target_type = 'account_template'")[0]["n"] == 3


def test_a_bad_upload_is_refused_with_a_notice(env, world):
    client, agency, actor, _c = world
    bad = json.loads(at.to_file("Bad", "", at.PACKS["any_business"]["body"]))
    bad["body"]["tags"].append({"name": "<script>alert(1)</script>"})
    got = client.post("/agency/account-templates", data={"csrf": env.csrf(client), "op": "upload",
                                                         "file": (io.BytesIO(json.dumps(bad).encode()), "t.json")})
    assert got.status_code == 302 and at.list_saved(env.svc, actor, agency) == []
    page = text(client.get("/agency/account-templates"))
    assert "cannot hold" in page and "<script>alert" not in page
    big = client.post("/agency/account-templates", data={"csrf": env.csrf(client), "op": "upload",
                                                         "file": (io.BytesIO(b"x" * (at.MAX_FILE + 10)), "t.json")})
    assert big.status_code == 302 and at.list_saved(env.svc, actor, agency) == []


def test_client_page_saves_previews_applies_and_turns_them_on(env, world):
    client, agency, actor, c = world
    env.svc.create_tag(actor, agency, c, name="Lead")
    page = text(client.get(f"/agency/c/{c}/account-template"))
    assert "Save this client as a template" in page and "Home services" in page
    no_dashes(page)
    post(env, client, f"/agency/c/{c}/account-template", op="save", name="Valley", description="")
    assert [t["name"] for t in at.list_saved(env.svc, actor, agency)] == ["Valley"]
    shown = text(client.get(f"/agency/c/{c}/account-template?ref=pack:home_services"))
    assert "Will be added" in shown and "Already here" in shown and "Reply to every quote request" in shown
    no_dashes(shown)
    assert rows(env, "SELECT COUNT(*) AS n FROM workflows")[0]["n"] == 0
    got = post(env, client, f"/agency/c/{c}/account-template", op="apply", ref="pack:home_services")
    assert got.status_code == 302 and "done=" in got.headers["Location"]
    done = text(client.get(got.headers["Location"]))
    assert "Turn them all on" in done and "Reply to every quote request" in done
    no_dashes(done)
    batch = got.headers["Location"].split("done=", 1)[1]
    assert all(r["active"] == 0 for r in rows(env, "SELECT active FROM workflows"))
    post(env, client, f"/agency/c/{c}/account-template", op="turn_on", batch=batch)
    assert all(r["active"] == 1 for r in rows(env, "SELECT active FROM workflows"))
    assert "Turn them all on" not in text(client.get(got.headers["Location"]))


def test_add_client_with_a_template_applies_it(env, world):
    client, agency, actor, _c = world
    form = text(client.get("/agency/clients/new"))
    assert "pack:any_business" in form
    got = post(env, client, "/agency/clients/new", name="New Co", phase="prospect", timezone="America/Los_Angeles",
               account_template="pack:any_business")
    assert got.status_code == 302
    new = rows(env, "SELECT id FROM client_accounts WHERE name = 'New Co'")[0]["id"]
    assert f"/agency/c/{new}/account-template?done=" in got.headers["Location"]
    flows = rows(env, "SELECT active FROM workflows WHERE client_id = ?", new)
    assert len(flows) == len(at.PACKS["any_business"]["body"]["automations"]) and all(f["active"] == 0 for f in flows)
    assert rows(env, "SELECT COUNT(*) AS n FROM forms WHERE client_id = ?", new)[0]["n"] == 1
    # a template that cannot be found leaves no client behind
    ghost = post(env, client, "/agency/clients/new", name="Ghost Co", phase="prospect", timezone="America/Los_Angeles",
                 account_template="saved:999")
    assert ghost.status_code == 302 and "not there any more" in text(client.get("/agency/clients/new"))
    assert rows(env, "SELECT COUNT(*) AS n FROM client_accounts WHERE name = 'Ghost Co'")[0]["n"] == 0


def test_staff_get_404(env, world):
    client, agency, actor, c = world
    tid = at.save_upload(env.svc, actor, agency, name="Mine", description="", body=at.PACKS["any_business"]["body"])
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.get("/agency/account-templates").status_code == 404
    assert staff.get(f"/agency/c/{c}/account-template").status_code == 404
    for url, data in (("/agency/account-templates", {"op": "delete", "template_id": str(tid)}),
                      (f"/agency/c/{c}/account-template", {"op": "apply", "ref": "pack:any_business"})):
        assert post(env, staff, url, **data).status_code == 404
    assert at.list_saved(env.svc, actor, agency) and rows(env, "SELECT COUNT(*) AS n FROM workflows")[0]["n"] == 0
    assert "/agency/account-templates" not in text(staff.get("/agency"))


def test_other_agency_templates_and_clients_are_404(env, world):
    client, agency, actor, _c = world
    other = env.svc.create_agency("Other", "boss@other.com")
    boss_client = env.signed_in("boss@other.com")
    boss = env.owner_actor(boss_client, "boss@other.com")
    foreign = env.svc.create_client(boss, other, name="Secret Co")
    theirs = at.save_upload(env.svc, boss, other, name="Their secret", description="", body=at.PACKS["any_business"]["body"])
    assert client.get(f"/agency/c/{foreign}/account-template").status_code == 404
    assert post(env, client, f"/agency/c/{foreign}/account-template", op="apply", ref="pack:any_business").status_code == 404
    for op in ("rename", "delete"):
        assert post(env, client, "/agency/account-templates", op=op, template_id=str(theirs), name="Mine",
                    description="").status_code == 404
    assert post(env, client, "/agency/account-templates", op="download", ref=f"saved:{theirs}").status_code == 404
    mine = env.svc.create_client(actor, agency, name="Mine Co")
    assert post(env, client, f"/agency/c/{mine}/account-template", op="apply", ref=f"saved:{theirs}").status_code == 404
    assert "Their secret" not in text(client.get("/agency/account-templates"))
    assert at.get_saved(env.svc, boss, other, theirs)["name"] == "Their secret"


def test_posts_need_csrf(env, world):
    client, _agency, _actor, c = world
    for url in ("/agency/account-templates", f"/agency/c/{c}/account-template"):
        assert client.post(url, data={"op": "apply", "ref": "pack:any_business"}).status_code == 403, url
    assert client.post("/agency/clients/new", data={"name": "X", "account_template": "pack:any_business"}).status_code == 403
    assert rows(env, "SELECT COUNT(*) AS n FROM workflows")[0]["n"] == 0


# ---------------------------------------------------------------- review fixes (2026-11-24)
def test_preview_says_booking_types_go_live_with_the_clients_person(env, world):
    from gambit.capture.booking import Capture
    client, agency, actor, c = world
    page = visible(text(client.get(f"/agency/c/{c}/account-template?ref=pack:home_services")))
    assert "Booking types stay off until this client has a person who can be booked." in page
    assert "will book with" not in page
    Capture(env.svc).add_person(actor, agency, c, name="Kim Booker")
    page = visible(text(client.get(f"/agency/c/{c}/account-template?ref=pack:home_services")))
    assert "stay off" not in page
    assert "Booking types will book with Kim Booker and go live at once." in page
    no_dashes(text(client.get(f"/agency/c/{c}/account-template?ref=pack:home_services")))


def test_a_huge_template_id_is_404_not_a_crash(env, world):
    client, _agency, _actor, _c = world
    for op in ("rename", "delete"):
        for tid in ("9" * 19, "9" * 40, "²"):
            got = post(env, client, "/agency/account-templates", op=op, template_id=tid, name="X", description="")
            assert got.status_code == 404, (op, tid)
    assert post(env, client, "/agency/account-templates", op="download", ref="saved:²").status_code == 404


def test_turning_on_one_automation_says_one_automation(env, world):
    client, agency, actor, c = world
    body = at.validate({"format": at.FORMAT, "version": 1,
                        "automations": [{"name": "Ask", "trigger": "completed", "steps": [{"type": "review"}]}]})
    tid = at.save_upload(env.svc, actor, agency, name="One flow", description="", body=body)
    got = post(env, client, f"/agency/c/{c}/account-template", op="apply", ref=f"saved:{tid}")
    batch = got.headers["Location"].split("done=", 1)[1]
    on = post(env, client, f"/agency/c/{c}/account-template", op="turn_on", batch=batch)
    page = visible(text(client.get(on.headers["Location"])))
    assert "Turned on 1 automation." in page and "1 automations" not in page

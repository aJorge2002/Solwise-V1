"""Your leads and a lead's own page (2026-12-22, product experience), through the real app with fictional owners: demo mode,
a temporary data folder, no network. Every lead from every search in one place, one next step each, a press returns to the
page it was made on, and nobody sees another owner's lead."""

from __future__ import annotations

import re
import sqlite3
from urllib.parse import unquote

import pytest
from test_outreach_followups import make_due, sent_lead
from test_outreach_pro_web import add_lead, owner_of
from test_outreach_web import OutEnv, setup_run, text

from gambit.crm.service import CrmService
from gambit.crm.store import CrmStore

LEADS = "/work/outreach/leads"


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def start(env, email="a@example.com", n=1, **lead):
    client = env.signed_in(email)
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    made = [add_lead(store, owner, run_id, name=f"Biz {i}", email=f"m{i}@biz{i}.example", **lead) for i in range(n)]
    return client, csrf, run_id, store, owner, made


def main(html):
    return html.split('<main id="main"', 1)[1].split("</main>", 1)[0]


def status(store, did, value):
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE drafts SET status = ? WHERE id = ?", (value, did))


def test_every_lead_is_listed_across_searches_with_its_next_step(env):
    client, csrf, run_id, store, owner, made = start(env, n=2)
    status(store, made[0][1], "accepted")
    page = main(text(client.get(LEADS)))
    assert "Emails to send (1)" in page and re.search(r"Emails to review \(\d+\)", page)
    assert page.index("Biz 0") < page.index("Biz 1")   # what is ready to go comes before what is still to read
    for pid, _did in made:
        assert f'href="{LEADS}/{pid}"' in page
    everything = main(text(client.get(LEADS + "?show=all")))
    assert "Biz 0" in everything and "Biz 1" in everything
    assert 'aria-current="page">All' in everything


def test_an_unknown_view_or_count_is_harmless(env):
    client, *_ = start(env)
    for query in ("?show=nonsense", "?show=all&n=-5", "?show=all&n=abc", "?show=won"):
        assert client.get(LEADS + query).status_code == 200, query


def test_someone_with_no_leads_is_sent_to_find_some(env):
    client = env.signed_in("new@example.com")
    page = main(text(client.get(LEADS)))
    assert "No leads yet" in page and re.search(r'ui-button--primary" href="/work/outreach">Find buyers', page)


def test_a_lead_has_its_own_page(env):
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    html = text(client.get(f"{LEADS}/{pid}"))
    page = main(html)
    assert html.count("<h1") == 1 and re.search(r"<h1[^>]*>\s*Biz 0\s*</h1>", html)
    for words in ("Next step", "Is it a fit?", "What Solwise found", "Contact", "Manage", "What happened", "m0@biz0.example"):
        assert words in page, words
    assert f'/work/outreach/runs/{run_id}#prospect-{pid}' in page   # where it came from
    assert re.search(r'aria-label="Breadcrumb".*?Your leads.*?Biz 0', html, re.S)
    assert "or-bulk" not in page and "or-calls-pick" not in page   # the list's tick boxes stay on the list


def test_a_press_on_the_leads_page_comes_back_to_it(env):
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    here = f"{LEADS}/{pid}"
    forms = re.findall(r"<form[^>]*method=\"post\".*?</form>", main(text(client.get(here))), re.S)
    assert forms and all('name="back" value="lead"' in f for f in forms)
    presses = [(f"/work/outreach/drafts/{did}/accept", {}), (f"/work/outreach/drafts/{did}/reject", {}),
               (f"/work/outreach/prospects/{pid}/stage", {"stage": "replied"}),
               (f"/work/outreach/runs/{run_id}/send", {"lead": pid})]
    for url, data in presses:
        response = client.post(url, data={"csrf": csrf, "back": "lead", **data})
        assert response.status_code == 302 and response.headers["Location"].endswith(here), (url, response.headers["Location"])
    back = client.post(f"/work/outreach/prospects/{pid}/stage", data={"csrf": csrf, "stage": "new"})
    assert f"/work/outreach/runs/{run_id}#" in back.headers["Location"]   # pressed in the results: back to the results


def test_the_way_back_is_never_taken_from_the_form(env):
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    other = start(env, email="b@example.com")[5][0][0]
    for back in ("https://evil.example/", "//evil.example", f"/work/outreach/leads/{other}"):
        got = client.post(f"/work/outreach/drafts/{did}/accept", data={"csrf": csrf, "back": back}).headers["Location"]
        assert "evil" not in got and f"/runs/{run_id}#" in got
    sent = client.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf, "back": "lead", "lead": other})
    assert sent.status_code == 404   # another owner's lead is not a place to go, and nothing is sent


def test_another_owners_lead_and_a_skipped_one_are_not_found(env):
    client, csrf, run_id, store, owner, [(pid, _did)] = start(env)
    bob = env.signed_in("b@example.com")
    assert bob.get(f"{LEADS}/{pid}").status_code == 404 and "Biz 0" not in text(bob.get(LEADS + "?show=all"))
    assert env.app.test_client().get(f"{LEADS}/{pid}").status_code == 302   # signed out: sign in first
    store.set_prospect_decision(owner, pid, "skipped")
    assert client.get(f"{LEADS}/{pid}").status_code == 404
    assert client.get(f"{LEADS}/999999").status_code == 404


def test_a_held_business_with_an_address_says_so_and_can_be_approved(env):
    client, csrf, run_id, store, owner, _ = start(env, n=0)
    held = next(p for p in store.prospects(owner, run_id) if p["decision"] == "held" and p["contact_email"]
                and p["email_status"] == "published" and not any(d["prospect_id"] == p["id"] for d in store.drafts(owner, run_id)))
    page = main(text(client.get(f"{LEADS}/{held['id']}")))
    assert held["contact_email"] in page and "No email or phone was published" not in page
    assert f'/prospects/{held["id"]}/approve' in page and "Approve and write" in page


def test_a_reused_id_never_brings_another_business_history(env):
    """Deleting a search frees its lead ids, while its sends and call list entries are kept on purpose."""
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    store.call_add(owner, [pid])
    client.post(f"/work/outreach/drafts/{did}/accept", data={"csrf": csrf})
    client.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf})
    assert "Added to your call list" in text(client.get(f"{LEADS}/{pid}")) and store.delete_run(owner, run_id)
    client.post("/work/outreach/runs", data={"csrf": csrf, "service": "window cleaning", "cities": "Fresno", "zips": "",
                                             "buyer_kind": "property_managers", "extra_words": "", "next_step": "a call", "count": "3"})
    new_run = store.runs(owner)[0]["id"]
    with sqlite3.connect(store.path) as conn:   # the new search's lead takes the freed ids
        conn.execute("DELETE FROM drafts WHERE id = ?", (did,))
        conn.execute("DELETE FROM prospects WHERE id = ?", (pid,))
        conn.execute("INSERT INTO prospects (id, owner_id, run_id, organization, domain, website, source, decision, reason, "
                     "contact_email, email_status, created_at, details) VALUES (?, ?, ?, 'Someone Else', 'x.example', "
                     "'https://x.example/', 'openstreetmap', 'qualified', 'ready', 'new@x.example', 'published', "
                     "'2026-12-22T00:00:00Z', '{\"lead\": true}')", (pid, owner, new_run))
        conn.execute("INSERT INTO drafts (id, owner_id, run_id, prospect_id, subject, body, facts_used, status, created_at, "
                     "updated_at) VALUES (?, ?, ?, ?, 's', 'b', '[]', 'proposed', '2026-12-22', '2026-12-22')",
                     (did, owner, new_run, pid))
    page = main(text(client.get(f"{LEADS}/{pid}")))
    assert "Someone Else" in page and "Email sent to" not in page and "call list" not in page.split("What happened")[1]
    row = next(r for r in store.leads(owner) if r["id"] == pid)
    assert row["call"] is None and store.lead_history(owner, pid)["send"] is None


def test_find_buyers_names_what_is_waiting_and_links_to_it(env):
    client, csrf, run_id, store, owner, made = start(env)
    page = main(text(client.get("/work/outreach")))
    assert re.search(r'href="/work/outreach/leads[^"]*">\d+ emails? to review</a>', page)
    fresh = main(text(env.signed_in("new@example.com").get("/work/outreach")))
    assert "Waiting for you" not in fresh


@pytest.mark.parametrize("member", [False, True], ids=["no agency", "agency member"])
def test_every_page_of_the_area_has_the_same_tabs_and_marks_one_place(tmp_path, member):
    env = OutEnv(tmp_path, {"GAMBIT_CRM_DB_PATH": str(tmp_path / "crm.db")})
    if member:
        CrmService(CrmStore(tmp_path / "crm.db")).create_agency("Fictional Agency", "a@example.com")
    client, csrf, run_id, store, owner, [(pid, _did)] = start(env)
    seen = set()
    for path, tab in (("", "Find buyers"), (f"/runs/{run_id}", "Find buyers"), ("/profile/find", "Find buyers"),
                      ("/leads", "Your leads"), (f"/leads/{pid}", "Your leads"), ("/calls", "Call list"),
                      ("/proposal-match", "Proposals"), ("/proposal-request", "Proposals"),
                      ("/proposal-discovery", "Proposals"), ("/proposal-preview", "Proposals"),
                      ("/profile", "Business profile"), ("/profile/edit", "Business profile"),
                      ("/profile/facts", "Business profile"), ("/profile/services/new", "Business profile"),
                      ("/resume", "Business profile")):
        html = text(client.get("/work/outreach" + path))
        nav = re.search(r'<nav class="lead-nav".*?</nav>', html, re.S)
        assert nav and html.count('class="lead-nav"') == 1, path
        links = re.findall(r'<a href="([^"]+)"[^>]*>', nav.group(0))
        seen.add(tuple(links))
        current = re.findall(r'<a [^>]*aria-current="[^"]+"[^>]*>(.*?)</a>', nav.group(0), re.S)
        assert [re.sub(r"<[^>]+>", "", c).strip() for c in current] == [tab], (path, current)
        side = html.split('class="ui-side ui-frame"', 1)[1].split("</nav>", 1)[0]
        assert re.search(r'href="/work/outreach" aria-current="page"', side) and side.count('aria-current="page"') == 1, path
    assert len(seen) == 1


def test_a_lead_on_the_call_list_says_so_instead_of_offering_it_again(env):
    client, csrf, run_id, store, owner, _ = start(env, n=0)
    pid, did = add_lead(store, owner, run_id, name="Phone Only")
    with sqlite3.connect(store.path) as conn:   # no email: calling is the way in
        conn.execute("DELETE FROM drafts WHERE id = ?", (did,))
    for page in (f"/work/outreach/runs/{run_id}", f"{LEADS}/{pid}"):
        html = main(text(client.get(page)))
        assert ">Add to call list</button>" in html and "On your call list" not in html, page
    back = client.post("/work/outreach/calls/add", data={"csrf": csrf, "prospect_id": pid, "back": "lead"}).headers["Location"]
    assert back.endswith(f"{LEADS}/{pid}")
    for page in (f"/work/outreach/runs/{run_id}", f"{LEADS}/{pid}"):
        html = main(text(client.get(page)))
        assert ">Add to call list</button>" not in html and "On your call list" in html, page
        assert "to call</button>" not in html, page   # nor "Add all" when every one is on it
    calls = main(text(client.get("/work/outreach/calls")))
    assert f'href="{LEADS}/{pid}">Phone Only</a>' in calls   # the way back to why you are calling


def test_home_says_what_is_waiting_in_leads_for_a_member_and_for_someone_with_no_agency(tmp_path):
    env = OutEnv(tmp_path, {"GAMBIT_CRM_DB_PATH": str(tmp_path / "crm.db")})
    CrmService(CrmStore(tmp_path / "crm.db")).create_agency("Fictional Agency", "member@example.com")
    for email, home in (("solo@example.com", "/workspace"), ("member@example.com", "/agency")):
        client = env.signed_in(email)
        assert LEADS not in main(text(client.get(home))), home   # nothing waits yet
        csrf, run_id = setup_run(env, client)
        page = main(text(client.get(home)))
        assert re.search(r"\d+ emails? to review", page) and f'href="{LEADS}"' in page, home
        assert "Nothing needs you right now" not in page
    assert 'id="home-leads"' not in text(client.get("/workspace"))   # a member reads it on Today, once


def test_leads_trouble_never_breaks_home(tmp_path):
    env = OutEnv(tmp_path, {"GAMBIT_CRM_DB_PATH": str(tmp_path / "crm.db")})
    CrmService(CrmStore(tmp_path / "crm.db")).create_agency("Fictional Agency", "member@example.com")
    clients = [(env.signed_in("solo@example.com"), "/workspace"), (env.signed_in("member@example.com"), "/agency")]

    def broken(_owner):
        raise sqlite3.OperationalError("disk I/O error")
    env.app.extensions["leads_waiting"] = broken
    for client, home in clients:
        assert client.get(home).status_code == 200, home


def test_home_and_your_leads_count_the_same_work(env):
    """Home reads fewer rows than Your leads; every kind of work must still be counted the same."""
    from gambit.outreach import cards, worklist
    client, csrf, run_id, store, owner, made = start(env, n=9)
    for (_pid, did), value in zip(made, ("proposed", "accepted", "rejected", "held", "failed", "uncertain", "sent", "proposed", "sent")):
        status(store, did, value)
    with sqlite3.connect(store.path) as conn:
        conn.execute("INSERT INTO followups (owner_id, draft_id, step, due_at, created_at) VALUES (?, ?, 1, '2020-01-01T00:00:00', "
                     "'2020-01-01')", (owner, made[6][1]))
        conn.execute("DELETE FROM drafts WHERE id = ?", (made[7][1],))
    store.set_stage(owner, made[8][0], "replied")
    store.call_add(owner, [made[7][0]])
    [entry] = store.call_list(owner, "x")
    store.call_log(owner, entry["id"], "talked", "", "2020-01-01T00:00:00Z")

    def count(rows):
        now = store._clock()
        return worklist.summary([{"step": worklist.next_step(p, p["draft"], follow=p["follow"], call=p["call"], now=now,
                                                             blocked=p["blocked"])} for p in rows if cards.is_lead(p, p["draft"])])
    every, fewer = count(store.leads(owner)), count(store.leads(owner, in_hand=True))
    assert every == fewer and {w["kind"] for w in every} == set(worklist.NEEDS)   # every kind, once each at least
    assert len(store.leads(owner, in_hand=True)) < len(store.leads(owner))
    page = main(text(client.get(LEADS)))
    assert f'Needs you <span class="ui-num">{sum(w["n"] for w in every)}</span>' in page


def test_a_follow_up_can_be_answered_on_the_leads_page_or_in_the_list(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    pid = store.draft(owner, did)["prospect_id"]
    page = main(text(client.get(f"{LEADS}/{pid}")))
    assert "Your follow up is ready to send" in page and "Send first follow up" in page and "Email sent to" in page
    fid = re.search(r'name="followup" value="(\d+)"', page).group(1)
    where = client.post("/work/outreach/followups", data={"csrf": csrf, "followup": fid, "op": "skip"}).headers["Location"]
    assert where.endswith(LEADS + "#needs-follow_up")   # pressed in the list
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE followups SET status = 'waiting' WHERE id = ?", (fid,))
    where = client.post("/work/outreach/followups", data={"csrf": csrf, "followup": fid, "op": "replied", "back": "lead"}).headers["Location"]
    assert where.endswith(f"{LEADS}/{pid}")
    assert "Send first follow up" not in main(text(client.get(f"{LEADS}/{pid}")))


def test_a_lead_you_marked_replied_is_not_chased(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    pid = store.draft(owner, did)["prospect_id"]
    assert "Follow ups due (1)" in text(client.get(LEADS))
    client.post(f"/work/outreach/prospects/{pid}/stage", data={"csrf": csrf, "stage": "replied", "back": "lead"})
    assert "Follow ups due" not in text(client.get(LEADS)) and "Send first follow up" not in text(client.get(f"{LEADS}/{pid}"))
    client.post(f"/work/outreach/prospects/{pid}/stage", data={"csrf": csrf, "stage": "emailed"})   # moved back: due again
    assert "Follow ups due (1)" in text(client.get(LEADS))


def test_a_link_to_a_lead_survives_signing_in(env):
    client, csrf, run_id, store, owner, [(pid, _did)] = start(env)
    asked = env.app.test_client().get(f"{LEADS}/{pid}")
    assert asked.status_code == 302 and unquote(asked.headers["Location"]).endswith(f"next={LEADS}/{pid}")


def test_an_empty_call_list_points_at_the_step_that_fills_it(env):
    fresh = main(text(env.signed_in("new@example.com").get("/work/outreach/calls")))
    assert re.search(r'ui-button--primary" href="/work/outreach">Find buyers', fresh) and "Open your leads" not in fresh
    client, *_ = start(env)
    page = main(text(client.get("/work/outreach/calls")))
    assert re.search(r'ui-button--primary" href="/work/outreach/leads\?show=all">Open your leads', page)


def test_the_board_leads_to_each_lead_and_several_accepted_emails_go_together(env):
    client, csrf, run_id, store, owner, made = start(env, n=2)
    board = main(text(client.get(f"/work/outreach/runs/{run_id}?view=board")))
    assert all(f'href="{LEADS}/{pid}"' in board for pid, _ in made)
    for _pid, did in made:
        client.post(f"/work/outreach/drafts/{did}/accept", data={"csrf": csrf})
    page = main(text(client.get(LEADS)))
    assert re.search(rf'href="/work/outreach/runs/{run_id}">Send the 2 from [^<]+ together</a>', page)

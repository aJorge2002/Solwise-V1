"""Outreach tab (2026-11-21): sidebar, private routes, owner isolation, review (accept, edit, reject, approve), send to the
test outbox end to end, unsubscribe page, privacy page and delete all data. Demo mode: fixture sites, no network."""

from __future__ import annotations

import email
import json
import email.policy
import re
from pathlib import Path

import pytest
from test_auth import AUTH_ENV, FakeAuthClient

from gambit.outreach import runs
from gambit.outreach.optout import make_token
from gambit.web.app import create_app


def text(response):
    return response.get_data(as_text=True)


class OutEnv:
    def __init__(self, tmp_path, extra_env=None):
        self.tmp_path = tmp_path
        self.outbox = tmp_path / "outbox"
        holder: dict = {}

        def auth_factory(cfg):
            holder.setdefault("client", FakeAuthClient(cfg))
            return holder["client"]

        self.holder = holder
        self.app = create_app(
            db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), books_db_path=str(tmp_path / "books.db"),
            ai_db_path=str(tmp_path / "ai.db"), auth_client_factory=auth_factory,
            environ={**AUTH_ENV, "GAMBIT_AUTO_SAVE": "off", "GAMBIT_OUTREACH_MODE": "demo",
                     "GAMBIT_OUTREACH_OUTBOX_DIR": str(self.outbox), **(extra_env or {})},
            outreach_runner=lambda owner, run_id, store, deps: runs.execute(owner, run_id, store=store, deps=deps))
        self.app.testing = True

    def signed_in(self, email_addr):
        client = self.app.test_client()
        client.get("/login")
        with client.session_transaction() as sess:
            csrf = sess["csrf"]
        client.post("/signup", data={"csrf": csrf, "email": email_addr, "password": "longenough"})
        self.holder["client"].confirm(email_addr)
        client.post("/login", data={"csrf": csrf, "email": email_addr, "password": "longenough"})
        return client

    @staticmethod
    def csrf(client):
        client.get("/work/outreach")
        with client.session_transaction() as sess:
            return sess["csrf"]


SENDER_FORM = {"business_name": "Clear View Windows", "sender_name": "Sam Lee", "postal_address": "1 Main Street, Fresno, CA 93721",
               "reply_to": "", "facts": "We clean windows for 40 office buildings in the Central Valley."}
RUN_FORM = {"service": "commercial window cleaning", "cities": "Fresno, Clovis", "zips": "", "buyer_kind": "property_managers",
            "extra_words": "", "next_step": "a short call next week", "count": "3"}


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def setup_run(env, client, **over):
    csrf = env.csrf(client)
    client.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    response = client.post("/work/outreach/runs", data={"csrf": csrf, **RUN_FORM, **over})
    assert response.status_code == 302, text(response)[:400]
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    return csrf, run_id


def draft_ids(html):
    return [int(x) for x in re.findall(r'id="draft-(\d+)"', html)]


def test_sidebar_has_outreach_and_current(env):
    alice = env.signed_in("alice@test.co")
    html = text(alice.get("/work/outreach"))
    nav = html.split('class="ui-side ui-frame"', 1)[1].split("</nav>", 1)[0]   # 2026-11-27 one shell; the tab is Leads
    group = nav.split("Plan and act", 1)[1].split("ui-side-group", 1)[0]
    assert re.findall(r'<span>([^<]+)</span>', group)[-3:] == ["Leads", "Business profile", "Résumé"]   # 2026-12-19: beside Leads
    assert re.search(r'<a class="ui-side-link" href="/work/outreach" aria-current="page">', nav)
    assert nav.count('aria-current="page"') == 1


def test_routes_private_when_signed_out(env):
    anon = env.app.test_client()
    for path in ("/work/outreach", "/work/outreach/runs/1"):
        response = anon.get(path)
        assert response.status_code == 302 and "/login" in response.headers["Location"]
    response = anon.post("/work/outreach/runs", data=RUN_FORM)
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_post_needs_csrf(env):
    alice = env.signed_in("alice@test.co")
    assert alice.post("/work/outreach/runs", data={"csrf": "wrong", **RUN_FORM}).status_code == 403


def test_page_is_no_store(env):
    alice = env.signed_in("alice@test.co")
    assert alice.get("/work/outreach").headers["Cache-Control"] == "no-store"


def test_search_needs_no_sender_details(env):
    """2026-12-13 (Leads first run): finding buyers needs no sender details; Write email asks for them, and the run
    drafts nothing without them."""
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, **RUN_FORM})
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert draft_ids(page) == [] and ">Write email<" in page


def test_count_out_of_range_rejected(env):
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    alice.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, **RUN_FORM, "count": "26"})
    assert response.status_code == 302 and response.headers["Location"].endswith("/work/outreach")
    assert "between 1 and 25" in text(alice.get("/work/outreach"))


def test_demo_end_to_end(env):
    alice = env.signed_in("alice@test.co")
    csrf, run_id = setup_run(env, alice)
    html = text(alice.get(f"/work/outreach/runs/{run_id}"))
    ids = draft_ids(html)
    assert len(ids) == 3
    assert "fixture://valleypm.example/vendors.html" in html and "Retrieved" in html
    assert "This email is an advertisement from Clear View Windows" in html
    a, e, r = ids
    alice.post(f"/work/outreach/drafts/{a}/accept", data={"csrf": csrf})
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    subject = re.search(rf'id="draft-{e}".*?name="subject"[^>]*value="([^"]*)"', page, re.S).group(1)
    body = re.search(rf'id="draft-{e}".*?<textarea[^>]*name="body"[^>]*>(.*?)</textarea>', page, re.S).group(1)
    import html as h
    body = h.unescape(body).replace("Would a short call next week work for you?", "Could we set up a short call next week?")
    alice.post(f"/work/outreach/drafts/{e}/edit", data={"csrf": csrf, "subject": h.unescape(subject), "body": body})
    alice.post(f"/work/outreach/drafts/{r}/reject", data={"csrf": csrf})
    response = alice.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf})
    assert response.status_code == 302
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert "Saved 2 to the test outbox" in page
    files = list(env.outbox.rglob("*.eml"))
    assert len(files) == 2
    bodies = [email.message_from_bytes(f.read_bytes(), policy=email.policy.default).get_content() for f in files]
    assert any("Could we set up a short call next week?" in b for b in bodies)
    statuses = dict(re.findall(r'id="draft-(\d+)"[^>]*data-status="(\w+)"', page))
    assert statuses == {str(a): "sent", str(e): "sent", str(r): "rejected"}


def test_edit_rechecks_and_holds(env):
    alice = env.signed_in("alice@test.co")
    csrf, run_id = setup_run(env, alice)
    did = draft_ids(text(alice.get(f"/work/outreach/runs/{run_id}")))[0]
    alice.post(f"/work/outreach/drafts/{did}/edit",
               data={"csrf": csrf, "subject": "Hello", "body": "Quick question — can we talk? Or email? We save 99 percent."})
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert re.search(rf'id="draft-{did}"[^>]*data-status="held"', page)
    assert "Remove the dash characters." in page
    alice.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf})
    assert list(env.outbox.rglob("*.eml")) == []


def test_held_prospect_can_be_approved_and_drafted(env):
    alice = env.signed_in("alice@test.co")
    csrf, run_id = setup_run(env, alice, count="25")
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    pid = int(re.search(r'id="prospect-(\d+)">(?:(?!id="prospect-).)*?Cedar Court Apartments', page, re.S).group(1))
    alice.post(f"/work/outreach/prospects/{pid}/approve", data={"csrf": csrf})
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert len(draft_ids(page)) == 4 and "info@cedarcourt.example" in page.split('id="drafts"', 1)[1]


def test_other_owner_draft_404(env):
    alice = env.signed_in("alice@test.co")
    _, run_id = setup_run(env, alice)
    did = draft_ids(text(alice.get(f"/work/outreach/runs/{run_id}")))[0]
    bob = env.signed_in("bob@test.co")
    bob_csrf = env.csrf(bob)
    assert bob.get(f"/work/outreach/runs/{run_id}").status_code == 404
    assert bob.post(f"/work/outreach/drafts/{did}/accept", data={"csrf": bob_csrf}).status_code == 404
    assert bob.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": bob_csrf}).status_code == 404


def test_unsubscribe_confirm_then_suppressed(env):
    alice = env.signed_in("alice@test.co")
    _, run_id = setup_run(env, alice)
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    link = re.search(r"(/u/[0-9a-f]+\.[0-9a-f]+)", page).group(1)
    anon = env.app.test_client()
    confirm = anon.get(link)
    assert confirm.status_code == 200 and "Unsubscribe" in text(confirm)
    done = anon.post(link)
    assert done.status_code == 200 and "unsubscribed" in text(done).lower()
    assert anon.get("/u/00.11").status_code == 404
    owner, address = bytes.fromhex(link[3:].split(".")[0]).decode().split("\n")
    assert env.app.config["OUTREACH_STORE"]().is_suppressed(owner, address)


def test_one_click_unsubscribe_post_needs_no_csrf(env):
    token = make_token("someone", "a@b.example", env.app.config["OUTREACH_OPTOUT_SECRET"]())
    response = env.app.test_client().post(f"/u/{token}", data={"List-Unsubscribe": "One-Click"})
    assert response.status_code == 200
    assert env.app.config["OUTREACH_STORE"]().is_suppressed("someone", "a@b.example")


def test_privacy_page_lists_outreach(env):
    assert "Outreach" in text(env.app.test_client().get("/privacy"))


def test_delete_all_data_clears_outreach(env):
    alice = env.signed_in("alice@test.co")
    _, run_id = setup_run(env, alice)
    store = env.app.config["OUTREACH_STORE"]()
    rows_before = sum(len(store.runs(o)) for o in _owners(store))
    assert rows_before == 1
    csrf = env.csrf(alice)
    alice.post("/account/delete-data", data={"csrf": csrf, "confirm": "DELETE"})
    assert sum(len(store.runs(o)) for o in _owners(store)) == 0


def _owners(store):
    import sqlite3
    with sqlite3.connect(store.path) as conn:
        return [r[0] for r in conn.execute("SELECT DISTINCT owner_id FROM runs")] or ["nobody"]


def test_live_send_needs_public_address_without_dash(tmp_path):
    env = OutEnv(tmp_path, extra_env={"GAMBIT_OUTREACH_MODE": "live"})
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    store = env.app.config["OUTREACH_STORE"]()
    from gambit.outreach.buyers import RunInputs
    run = store.create_run("id-alice@test.co", RunInputs("x", ("Fresno",), (), "retail", (), "a call", 1))
    store.update_run("id-alice@test.co", run, status="done")
    alice.post(f"/work/outreach/runs/{run}/send", data={"csrf": csrf})
    assert "GAMBIT_PUBLIC_URL" in text(alice.get(f"/work/outreach/runs/{run}"))
    env2 = OutEnv(tmp_path / "b", extra_env={"GAMBIT_OUTREACH_MODE": "live", "GAMBIT_PUBLIC_URL": "https://solwise-app.example"})
    bob = env2.signed_in("bob@test.co")
    csrf2 = env2.csrf(bob)
    store2 = env2.app.config["OUTREACH_STORE"]()
    run2 = store2.create_run("id-bob@test.co", RunInputs("x", ("Fresno",), (), "retail", (), "a call", 1))
    store2.update_run("id-bob@test.co", run2, status="done")
    bob.post(f"/work/outreach/runs/{run2}/send", data={"csrf": csrf2})
    assert "dash" in text(bob.get(f"/work/outreach/runs/{run2}")).lower()


def test_live_run_without_any_search_source_says_so(tmp_path):
    env = OutEnv(tmp_path, extra_env={"GAMBIT_OUTREACH_MODE": "live"})
    alice = env.signed_in("alice@test.co")
    _, run_id = setup_run(env, alice)
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert "Live search isn&#39;t set up on this server yet" in page or "Live search isn't set up on this server yet" in page


def test_delete_search_and_delete_all(env):
    alice = env.signed_in("alice@test.co")
    csrf, run1 = setup_run(env, alice)
    run2 = int(re.search(r"/runs/(\d+)", alice.post("/work/outreach/runs", data={"csrf": csrf, **RUN_FORM}).headers["Location"]).group(1))
    page = text(alice.get("/work/outreach"))
    assert f'/work/outreach/runs/{run1}/delete' in page and "data-confirm" in page and "/work/outreach/runs/delete-all" in page
    bob = env.signed_in("bob@test.co")
    assert bob.post(f"/work/outreach/runs/{run1}/delete", data={"csrf": env.csrf(bob)}).status_code == 404
    response = alice.post(f"/work/outreach/runs/{run1}/delete", data={"csrf": csrf})
    assert response.status_code == 302 and alice.get(f"/work/outreach/runs/{run1}").status_code == 404
    alice.post("/work/outreach/runs/delete-all", data={"csrf": csrf})
    assert alice.get(f"/work/outreach/runs/{run2}").status_code == 404
    assert "Deleted" in text(alice.get("/work/outreach"))


# ---- round 2 (2026-11-22): website, short form, live feed
def test_read_my_website_suggests_details_to_approve(env):
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    response = alice.post("/work/outreach/website", data={"csrf": csrf, "website": "fixture://clearview.example/"})
    assert response.status_code == 302
    page = text(alice.get("/work/outreach"))
    assert 'value="Clear View Analytics"' in page and "Monthly profit dashboards built from QuickBooks or Xero." in page
    assert "Suggested from your website" in page
    alice.post("/work/outreach/runs", data={"csrf": csrf, "where": "Fresno", "count": "3", "buyer_kind": "property_managers"})
    assert "approve" in text(alice.get("/work/outreach")).lower()        # suggested facts are not used until saved


def test_short_form_uses_what_was_read_from_the_site(env):
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    alice.post("/work/outreach/website", data={"csrf": csrf, "website": "fixture://clearview.example/"})
    alice.post("/work/outreach/sender", data={"csrf": csrf, "business_name": "Clear View Analytics", "sender_name": "Sam Lee",
                                              "postal_address": "1 Main Street, Fresno, CA 93721", "reply_to": "",
                                              "facts": "Clear View Analytics has built dashboards for 30 local businesses since 2019."})
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, "where": "Fresno, 93611", "count": "3",
                                                       "buyer_kind": "property_managers"})
    assert response.status_code == 302 and "/work/outreach/runs/" in response.headers["Location"]
    run_id = int(response.headers["Location"].rsplit("/", 1)[-1])
    store = env.app.config["OUTREACH_STORE"]()
    run = store.run("id-alice@test.co", run_id)
    assert run["inputs"]["cities"] == ["Fresno"] and run["inputs"]["zips"] == ["93611"]
    assert run["inputs"]["service"] == "business dashboards for Central Valley companies"
    assert run["inputs"]["next_step"]


def test_live_feed_endpoint_and_page(env):
    alice = env.signed_in("alice@test.co")
    _, run_id = setup_run(env, alice)
    data = alice.get(f"/work/outreach/runs/{run_id}/events?after=0").get_json()
    assert data["status"] == "done" and data["events"] and data["events"][0]["text"].startswith("Looking for")
    last = data["events"][-1]["seq"]
    assert alice.get(f"/work/outreach/runs/{run_id}/events?after={last}").get_json()["events"] == []
    page = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert 'id="or-feed"' in page and "outreach.js" in page and "Looking for" in page
    bob = env.signed_in("bob@test.co")
    assert bob.get(f"/work/outreach/runs/{run_id}/events").status_code == 404


def test_ai_picked_service_is_only_a_default_after_save(env):
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    alice.post("/work/outreach/website", data={"csrf": csrf, "website": "fixture://clearview.example/"})
    page = text(alice.get("/work/outreach"))
    # 2026-12-13 (Leads first run): what was read from the site fills "What do you sell?", marked as editable
    assert "Filled in from your website" in page
    store = env.app.config["OUTREACH_STORE"]()
    assert store.sender("id-alice@test.co")["profile"]["confirmed"] is False
    alice.post("/work/outreach/sender", data={"csrf": csrf, "business_name": "Clear View Analytics", "sender_name": "Sam",
                                              "postal_address": "1 Main Street, Fresno, CA 93721", "reply_to": "",
                                              "facts": "Clear View Analytics has built dashboards for 30 local businesses since 2019."})
    assert store.sender("id-alice@test.co")["profile"]["confirmed"] is True


# ---------------------------------------------------------------- 2026-11-23: Outreach on Claude, prospect details
CLAUDE_ENV = {"ANTHROPIC_API_KEY": "sk-ant-test", "GAMBIT_OUTREACH_CLAUDE_MODEL": "claude-sonnet-5-5",
              "GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "2.00", "GAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK": "10.00"}


def test_claude_settings_build_a_claude_client(tmp_path):
    from gambit.outreach.claude_client import ClaudeClient
    env = OutEnv(tmp_path, extra_env=CLAUDE_ENV)
    built = env.app.config["OUTREACH_DEPS_FOR"]("alice@test.co")
    assert isinstance(built.writer, ClaudeClient) and built.detailer is built.writer and built.assessor is built.writer
    assert built.searcher is None   # demo mode never searches the web


def test_card_shows_details_and_not_published(env):
    import sqlite3
    alice = env.signed_in("alice@test.co")
    _, run_id = setup_run(env, alice)
    store = env.app.config["OUTREACH_STORE"]()
    with sqlite3.connect(store.path) as conn:
        owner = conn.execute("SELECT owner_id FROM runs WHERE id = ?", (run_id,)).fetchone()[0]
    prospects = store.prospects(owner, run_id)
    drafted = next(p for p in prospects if p["decision"] == "qualified")
    held = next(p for p in prospects if p["decision"] == "held")
    store.set_prospect_details(owner, drafted["id"], json.dumps({
        "phones": [{"value": "(559) 555-0199", "label": "Main", "source_url": "https://valleyoak.example/contact", "how": "their website"}],
        "addresses": [], "background": {"text": "Manages Fresno office buildings since 1998.", "sources": ["https://valleyoak.example/about"]},
        "checked": ["their website", "OpenStreetMap", "web search"]}))
    store.set_prospect_details(owner, held["id"], json.dumps({
        "phones": [], "addresses": [], "background": {"text": "", "sources": []}, "checked": ["their website", "OpenStreetMap"]}))
    html = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert "(559) 555-0199" in html and "Manages Fresno office buildings since 1998." in html
    assert "Not published (checked: their website, OpenStreetMap, web search)" in html
    assert "Not found yet (checked: their website, OpenStreetMap). Approve it to search the web." in html
    for block in html.split('class="or-details"')[1:]:
        block = block.split("</dl>", 1)[0]
        assert "–" not in block and " - " not in block   # no dashes in page copy


def test_run_page_shows_call_leads_with_what_they_need_and_what_to_offer(env, monkeypatch):
    """2026-11-25 (owner): a business with no website is shown, with what it lacks and what to offer it."""
    from gambit.outreach import sources
    real = sources.fixture_candidates
    monkeypatch.setattr(sources, "fixture_candidates", lambda d, inputs: real(d, inputs) + [
        sources.Candidate("Blackwell Air Conditioning Repair", "", "openstreetmap", phone="(561) 555-0142",
                          address="5380 Donald Ross Rd, Palm Beach Gardens, FL 33418")])
    client = env.signed_in("alice@example.com")
    _, run_id = setup_run(env, client, service="AI receptionist that answers calls and books jobs", count="12")
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    # 2026-12-13 (Leads first run): a call lead is a card like any other, its gap as the reason and Call as its action
    card = page[page.index("Blackwell Air Conditioning Repair"):]
    card = card[:card.index("</article>")]
    assert "No website of their own" in card and 'href="tel:5615550142"' in card and "Call (561) 555-0142" in card
    assert "Offer AI receptionist that answers calls and books jobs: they have no website." in card

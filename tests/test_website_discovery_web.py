"""Find, verify, use, correct and restore a lead's website: owner only, review only (2026-12-19, fictional data)."""
import json
import sqlite3

from test_outreach_web import OutEnv, setup_run, text
from test_website_discovery import features

from gambit.discovery import website_index
from gambit.outreach.details import Contact, Details
from gambit.outreach.qualify import Decision
from gambit.outreach.sources import FetchedPage, FixtureFetcher
from gambit.web.outreach_routes import ENDPOINTS


def lead(env, client):
    csrf, rid = setup_run(env, client)
    store = env.app.config["OUTREACH_STORE"]()
    with sqlite3.connect(store.path) as conn:
        owner = conn.execute("SELECT owner_id FROM runs WHERE id = ?", (rid,)).fetchone()[0]
    pid = store.add_prospect(owner, rid, "Fernhill Bakery", "", "", "openstreetmap",
                             Decision(decision="held", reason="no website", next_action="Call them"))
    details = Details(phones=[Contact("(503) 555-0142", "map listing", "https://www.openstreetmap.org/node/1", "OpenStreetMap")],
                      addresses=[Contact("1200 SE Alder St, Portland, OR 97214", "map listing",
                                         "https://www.openstreetmap.org/node/1", "OpenStreetMap")])
    store.set_prospect_details(owner, pid, details.to_json())
    return csrf, rid, store, owner, pid


def env_with_index(tmp_path):
    path = tmp_path / "sites.sqlite"
    website_index.build(features(), path, meta={"release": "test"})
    return OutEnv(tmp_path, {"GAMBIT_SITES_DB": str(path)})


def test_find_verify_use_and_restore(tmp_path, monkeypatch):
    env = env_with_index(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid, store, owner, pid = lead(env, alice)
    before = (store.drafts(owner, rid), store.prospect(owner, pid)["contact_email"])
    calls = []

    def fake(self, url):
        calls.append(url)
        return FetchedPage(url=url, html="<title>Fernhill Bakery</title><p>Call 503-555-0142. "
                                         + "Bread baked daily for the neighbourhood. " * 8 + "</p>")

    monkeypatch.setattr(FixtureFetcher, "fetch_page", fake)
    find = f"/work/outreach/prospects/{pid}/website/find"
    for name in ("work_outreach_website_find", "work_outreach_website_use", "work_outreach_website_correct",
                 "work_outreach_website_restore"):
        assert name in ENDPOINTS
    assert alice.get(find).status_code in (404, 405)
    assert alice.post(find, data={"csrf": "wrong"}).status_code == 403
    bob = env.signed_in("bob@test.co")
    assert bob.post(find, data={"csrf": env.csrf(bob)}).status_code == 404
    assert not calls
    html = text(alice.post(find, data={"csrf": csrf}, follow_redirects=True))
    research = store.prospect(owner, pid)["details"]["website_research"]
    assert research["status"] == "confirmed" and research["url"] == "https://fernhillbakery.test/"
    assert calls == ["https://fernhillbakery.test/"]
    assert "fernhillbakery.test" in html and "Use this website" in html
    assert store.prospect(owner, pid)["website"] == ""   # found, not applied
    use = f"/work/outreach/prospects/{pid}/website/use"
    assert bob.post(use, data={"csrf": env.csrf(bob), "url": research["url"]}).status_code == 404
    alice.post(use, data={"csrf": csrf, "url": "https://elsewhere.test/"})
    assert store.prospect(owner, pid)["website"] == ""   # only the suggestion shown can be used
    alice.post(use, data={"csrf": csrf, "url": research["url"]})
    saved = store.prospect(owner, pid)
    assert saved["website"] == "https://fernhillbakery.test/" and saved["domain"] == "fernhillbakery.test"
    assert saved["details"]["website_research"]["listing_website"] == "" and saved["details"]["phones"]
    assert (store.drafts(owner, rid), saved["contact_email"]) == before and saved["decision"] == "held"
    assert not env.outbox.exists() or not list(env.outbox.iterdir())
    alice.post(f"/work/outreach/prospects/{pid}/website/restore", data={"csrf": csrf})
    assert store.prospect(owner, pid)["website"] == ""


def test_correct_website_by_hand(tmp_path):
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid, store, owner, pid = lead(env, alice)
    route = f"/work/outreach/prospects/{pid}/website/correct"
    bad = text(alice.post(route, data={"csrf": csrf, "website": "https://www.yelp.com/biz/fernhill"}, follow_redirects=True))
    assert "cannot be used" in bad and store.prospect(owner, pid)["website"] == ""
    assert text(alice.post(route, data={"csrf": csrf, "website": "http://10.0.0.5/"}, follow_redirects=True))
    assert store.prospect(owner, pid)["website"] == ""
    alice.post(route, data={"csrf": csrf, "website": "fernhill-bread.test"})
    saved = store.prospect(owner, pid)
    assert saved["website"] == "https://fernhill-bread.test" and saved["details"]["website_research"]["applied"] == "you"
    bob = env.signed_in("bob@test.co")
    assert bob.post(route, data={"csrf": env.csrf(bob), "website": "x.test"}).status_code == 404


def test_without_an_index_find_says_so(tmp_path, monkeypatch):
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid, store, owner, pid = lead(env, alice)
    monkeypatch.setattr(FixtureFetcher, "fetch_page", lambda self, url: (_ for _ in ()).throw(AssertionError(url)))
    html = text(alice.post(f"/work/outreach/prospects/{pid}/website/find", data={"csrf": csrf}, follow_redirects=True))
    assert "not set up" in html and "website_research" not in json.dumps(store.prospect(owner, pid)["details"])


def test_contact_research_marked_stale_when_website_changes(tmp_path):
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid, store, owner, pid = lead(env, alice)
    store.save_contact_research(owner, pid, {"pages": 1, "restricted": False, "contacts": []})
    alice.post(f"/work/outreach/prospects/{pid}/website/correct", data={"csrf": csrf, "website": "fernhill.test"})
    assert store.prospect(owner, pid)["details"]["contact_research"]["stale"] is True


def test_search_records_a_finding_without_changing_the_lead(tmp_path):
    """A business with no website gets a local index lookup during the search: stored for review, nothing applied."""
    from test_outreach_runs import LIMITS, SENDER

    from gambit.insights.ledger import AiLedger
    from gambit.outreach import runs
    from gambit.outreach.buyers import RunInputs
    from gambit.outreach.config import OutreachConfig
    from gambit.outreach.sources import Candidate
    from gambit.outreach.store import OutreachStore

    path = tmp_path / "sites.sqlite"
    website_index.build(features(), path, meta={})
    fetched = []
    cand = Candidate("Fernhill Bakery", "", "openstreetmap", phone="(503) 555-0142",
                     address="1200 SE Alder St, Portland, OR 97214")
    for sites_db in (path, None):
        store = OutreachStore(tmp_path / f"o{bool(sites_db)}.db")
        store.save_sender("alice", **SENDER)
        deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}),
                            ledger=AiLedger(tmp_path / "ai.db"), limits=LIMITS, candidates=lambda inputs: [cand],
                            fetcher_factory=lambda url: fetched.append(url), writer=None, sites_db=sites_db)
        run = store.create_run("alice", RunInputs("website design", ("Portland",), (), "property_managers", (),
                                                  "a short call", 5))
        runs.execute("alice", run, store=store, deps=deps)
        (prospect,) = store.prospects("alice", run) or [None]
        assert prospect is not None and prospect["website"] == "" and not prospect["contact_email"]
        research = prospect["details"].get("website_research")
        if sites_db:
            assert research["status"] == "likely" and research["url"] == "https://fernhillbakery.test/"
            assert research["from_search"] and research["listing"]["phone"] == "(503) 555-0142"
            assert "possible website (fernhillbakery.test)" in prospect["reason"]
        else:
            assert research is None
    assert not fetched


def test_find_after_use_keeps_the_listing_website_and_says_why(tmp_path, monkeypatch):
    env = env_with_index(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid, store, owner, pid = lead(env, alice)
    monkeypatch.setattr(FixtureFetcher, "fetch_page", lambda self, url: FetchedPage(
        url=url, html="<title>Fernhill Bakery</title><p>Call 503-555-0142. " + "Bread baked daily. " * 15 + "</p>"))
    html = text(alice.post(f"/work/outreach/prospects/{pid}/website/find", data={"csrf": csrf}, follow_redirects=True))
    assert "Website found and checked" in html
    url = store.prospect(owner, pid)["details"]["website_research"]["url"]
    alice.post(f"/work/outreach/prospects/{pid}/website/use", data={"csrf": csrf, "url": url})
    html = text(alice.post(f"/work/outreach/prospects/{pid}/website/find", data={"csrf": csrf}, follow_redirects=True))
    assert "already uses a website you chose" in html
    research = store.prospect(owner, pid)["details"]["website_research"]
    assert research["applied"] and research["listing_website"] == ""
    assert alice.post(f"/work/outreach/prospects/{pid}/website/restore", data={"csrf": csrf}).status_code == 302


def test_too_long_typed_website_is_refused_not_cut():
    from gambit.outreach.website_discovery import manual
    from gambit.outreach.website_match import Listing
    assert manual("https://fernhillbakery.test/" + "a" * 300, Listing(name="Fernhill Bakery")) == "the address is too long"


def test_coverage_leaves_out_stale_and_skipped_research():
    from gambit.outreach.website_discovery import coverage
    research = {"contacts": [{"email": "maya@fernhill.test", "name": "Maya Lin"}], "phone": {"number": "1"}}
    leads = [{"decision": "held", "website": "https://fernhill.test/", "details": {"contact_research": research}},
             {"decision": "held", "website": "https://new.test/", "details": {"contact_research": {**research, "stale": True}}},
             {"decision": "skipped", "website": "https://gone.test/", "details": {"contact_research": research}}]
    assert coverage(leads) == {"leads": 2, "website": 2, "found": 0, "email": 1, "person": 1, "other": 0}


def test_run_page_counts_research_after_unavailable_and_stale(tmp_path):
    import re
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid, store, owner, pid = lead(env, alice)
    store.set_prospect_website(owner, pid, "fixture://fernhillbakery.test/", "fernhillbakery.test",
                               {"status": "corrected", "url": "fixture://fernhillbakery.test/"})
    details = store.prospect(owner, pid)["details"]
    details["contact_research"] = {"pages": 1, "checked_at": "2026-12-19 10:00", "contacts": [
        {"email": "maya@fernhillbakery.test", "name": "Maya Lin", "title": "Owner", "reason": "Business leadership",
         "method": "Staff listing", "url": "fixture://fernhillbakery.test/", "kind": "named"}]}
    store.set_prospect_details(owner, pid, json.dumps(details))

    def named():
        html = text(alice.get(f"/work/outreach/runs/{rid}"))
        return int(re.search(r"(\d+) with a named person", html).group(1)), html

    before, html = named()
    assert before >= 1 and "Maya Lin" in html
    store.suppress(owner, "maya@fernhillbakery.test", "unsubscribed")
    assert named()[0] == before - 1          # an unsubscribed address no longer counts
    env2 = OutEnv(tmp_path / "second")
    bob = env2.signed_in("bob@test.co")
    _, rid2, store2, owner2, pid2 = lead(env2, bob)
    store2.set_prospect_website(owner2, pid2, "fixture://fernhillbakery.test/", "fernhillbakery.test",
                                {"status": "corrected", "url": "fixture://fernhillbakery.test/"})
    d2 = store2.prospect(owner2, pid2)["details"]
    d2["contact_research"] = {**details["contact_research"], "stale": True}
    store2.set_prospect_details(owner2, pid2, json.dumps(d2))
    html2 = text(bob.get(f"/work/outreach/runs/{rid2}"))
    base2 = int(re.search(r"(\d+) with a named person", html2).group(1))
    assert "From the previous website" in html2 and "Maya Lin" in html2
    d2["contact_research"].pop("stale")
    store2.set_prospect_details(owner2, pid2, json.dumps(d2))
    fresh = int(re.search(r"(\d+) with a named person", text(bob.get(f"/work/outreach/runs/{rid2}"))).group(1))
    assert fresh == base2 + 1                # stale research shows, but is not counted

"""Safety limits and review-only behavior for leads without a recipient."""
import sqlite3

import pytest
from test_contact_discovery import ROOT, Site, check
from test_outreach_web import OutEnv, setup_run, text

from gambit.outreach.contacts import discover
from gambit.outreach.sources import FetchedPage, FixtureFetcher
from gambit.research.safe_fetch import FetchBlocked


def test_held_site_without_an_email_is_researchable(tmp_path, monkeypatch):
    from gambit.outreach.qualify import Decision

    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid = setup_run(env, alice)
    store = env.app.config["OUTREACH_STORE"]()
    with sqlite3.connect(store.path) as conn:
        owner = conn.execute("SELECT owner_id FROM runs WHERE id = ?", (rid,)).fetchone()[0]
    pid = store.add_prospect(owner, rid, "Fir House", "fir.test", "fixture://fir.test/", "fixture",
                             Decision(decision="held", reason="no published email on their site"))
    route = f"/work/outreach/prospects/{pid}/contacts"
    assert route in text(alice.get(f"/work/outreach/runs/{rid}"))
    before = store.drafts(owner, rid)
    calls = []

    def fake(self, url):
        calls.append(url)
        if len(calls) > 1:
            raise FetchBlocked("deadline", "Out of time")
        return FetchedPage(url=url, html="<p>office @ fir.test</p>")

    monkeypatch.setattr(FixtureFetcher, "fetch_page", fake)
    response = alice.post(route, data={"csrf": csrf}, follow_redirects=True)
    assert "office@fir.test" in text(response)
    assert store.prospect(owner, pid)["decision"] == "held" and not store.prospect(owner, pid)["contact_email"]
    failed = text(alice.post(route, data={"csrf": csrf}, follow_redirects=True))
    assert "Could not read" in failed and "office@fir.test" in failed
    assert before == store.drafts(owner, rid)
    for decision, action in [("skipped", ""), ("held", "Register through their portal")]:
        blocked = store.add_prospect(owner, rid, "Restricted", "private.test", "fixture://private.test/", "fixture",
                                     Decision(decision=decision, reason="restricted", next_action=action))
        url = f"/work/outreach/prospects/{blocked}/contacts"
        assert url not in text(alice.get(f"/work/outreach/runs/{rid}"))
        assert alice.post(url, data={"csrf": csrf}).status_code == 404
    assert len(calls) == 2


@pytest.mark.parametrize("line", ["office <span>@</span> orchard.test", "office@ orchard.test", "office @orchard.test"])
def test_explicit_at_delimiter(line):
    assert check(line)[0]["email"] == "office@orchard.test"


def test_spaced_social_handle_is_not_mail():
    assert not check("Follow us @orchard.test")
    assert not check("Find us @orchard on social media")


def test_deep_lookup_tightens_deadline():
    site = Site({ROOT: '<a href="/contact">Contact</a><a href="/staff">Staff</a>'})
    limits = []
    site.limit_total = limits.append
    original = site.fetch_page

    def fetch(url):
        if url == ROOT:
            return original(url)
        assert url == ROOT + "contact"
        raise FetchBlocked("deadline", "Timeout")

    site.fetch_page = fetch
    assert discover(site, ROOT, "Orchard", "Marketing")["partial"]
    assert limits == [15]


def test_missing_email_gets_review_suggestions_without_new_fetches(tmp_path):
    from test_outreach_runs import make_inputs, start, LIMITS
    from gambit.insights.ledger import AiLedger
    from gambit.outreach.config import OutreachConfig
    from gambit.outreach.runs import RunDeps
    from gambit.outreach.sources import Candidate
    from gambit.outreach.store import OutreachStore

    store = OutreachStore(tmp_path / "contacts.db")
    store.suppress("alice", "old@orchard.test", "unsubscribed")
    site = Site({ROOT: "<p>Office property management. Fresno, CA 93721.</p>"
                 "<p>office [at] orchard [dot] test</p><p>old [at] orchard [dot] test</p>"
                 '<a href="/directory">Leadership directory</a>'})
    deps = RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}),
                   ledger=AiLedger(tmp_path / "a.db"), limits=LIMITS,
                   candidates=lambda inputs: [Candidate("Orchard", ROOT, "fixture")],
                   fetcher_factory=lambda url: site, writer=None)
    rid = start(store, deps, make_inputs())
    assert site.calls == [ROOT]
    lead, = store.prospects("alice", rid)
    assert lead["decision"] == "held" and not lead["contact_email"] and not store.drafts("alice", rid)
    result = lead["details"]["contact_research"]
    assert [c["email"] for c in result["contacts"]] == ["office@orchard.test"]
    assert result["from_search"] and result["checked_at"]


def test_large_homepage_trades_page_count_for_bytes():
    from research_support import HOST, SITE, FakeNetwork, html_response
    from gambit.outreach.sources import collect_pages

    links = "".join(f'<a href="/contact{i}">Contact</a>' for i in range(9))
    routes = {HOST + "/": html_response("<!--" + "x" * 1100000 + "-->" + links),
              **{HOST + f"/contact{i}": html_response("Hello") for i in range(9)}}
    net = FakeNetwork(routes)
    with pytest.raises(FetchBlocked, match="larger"):
        collect_pages(net.fetcher(), SITE + "/")
    assert len(collect_pages(net.fetcher(), SITE + "/", outreach=True)) == 2
    assert discover(net.fetcher(), SITE + "/", "Harbor", "IT")["pages"] == 3
    with pytest.raises(FetchBlocked, match="larger"):
        discover(net.fetcher(max_page_bytes=1000), SITE + "/", "Harbor", "IT")
    net.routes[HOST + "/"] = html_response("x" * 2000001)
    with pytest.raises(FetchBlocked, match="larger"):
        discover(net.fetcher(), SITE + "/", "Harbor", "IT")


def test_larger_homepage_budget_still_checks_robots():
    from research_support import HOST, SITE, FakeNetwork, html_response
    net = FakeNetwork({HOST + "/robots.txt": html_response("User-agent: *\nDisallow: /")})
    with pytest.raises(FetchBlocked) as err:
        discover(net.fetcher(), SITE + "/", "Harbor", "Design")
    assert err.value.code == "robots_disallowed"
    assert net.paths() == ["/robots.txt"]


@pytest.mark.parametrize("label,allowed", [("Patient portal", True), ("Vendor portal", False),
                                            ("We do not accept proposals by email.", False)])
def test_portal_cases_stay_held_without_drafts(tmp_path, label, allowed):
    from test_outreach_runs import LIMITS, make_inputs, start
    from gambit.insights.ledger import AiLedger
    from gambit.outreach.config import OutreachConfig
    from gambit.outreach.runs import RunDeps
    from gambit.outreach.sources import Candidate
    from gambit.outreach.store import OutreachStore

    store = OutreachStore(tmp_path / "portal.db")
    site = Site({ROOT: f"<p>Fresno, CA 93721.</p><p>{label}</p><p>info@orchard.test</p>"})
    deps = RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}),
                   ledger=AiLedger(tmp_path / "a.db"), limits=LIMITS,
                   candidates=lambda inputs: [Candidate("Orchard", ROOT, "fixture")],
                   fetcher_factory=lambda url: site, writer=None)
    rid = start(store, deps, make_inputs())
    lead, = store.prospects("alice", rid)
    assert lead["decision"] == "held" and not lead["contact_email"] and not store.drafts("alice", rid)
    assert bool(lead["details"].get("contact_research")) == allowed
    assert ("portal" not in lead["next_action"].lower()) == allowed


def test_contact_qualification_rejects_phone_joined_to_email():
    from test_outreach_runs import make_inputs
    from gambit.outreach.htmlparse import parse
    from gambit.outreach.qualify import qualify

    page = parse(ROOT, "<p>Fresno, CA 93721.</p><p>555-555-0123owner@orchard.test</p>")
    assert not qualify("Orchard", "orchard.test", [page], make_inputs(), "today").contact_email


def _profile_run(tmp_path, service_for):
    from test_outreach_runs import make_inputs, start, LIMITS
    from gambit.insights.ledger import AiLedger
    from gambit.outreach.config import OutreachConfig
    from gambit.outreach.runs import RunDeps
    from gambit.outreach.sources import Candidate
    from gambit.outreach.store import OutreachStore

    store = OutreachStore(tmp_path / "contacts.db")
    site = Site({ROOT: "<p>Office property management. Fresno, CA 93721.</p>"
                       "<p>Ada Hill, Marketing Director</p><p>Ben Ruiz, Facilities Manager</p>"})
    deps = RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}),
                   ledger=AiLedger(tmp_path / "a.db"), limits=LIMITS,
                   candidates=lambda inputs: [Candidate("Orchard", ROOT, "fixture")],
                   fetcher_factory=lambda url: site, writer=None, service_for=service_for)
    rid = start(store, deps, make_inputs())
    lead, = store.prospects("alice", rid)
    return [c["name"] for c in lead["details"]["contact_research"]["contacts"]], site.calls


def test_search_research_ranks_people_by_the_profile_service(tmp_path):
    """2026-12-19: in a profile search the people found are ranked for the service the business was found for."""
    asked = []

    def service_for(owner, run_id, cand):
        asked.append((owner, cand.name))
        return "SEO and website design"

    names, calls = _profile_run(tmp_path / "profile", service_for)
    assert names[0] == "Ada Hill" and asked == [("alice", "Orchard")] and calls == [ROOT]
    typed, _ = _profile_run(tmp_path / "typed", None)        # the typed service (window cleaning) when there is none
    assert typed[0] == "Ben Ruiz"


def test_search_research_keeps_the_typed_service_when_the_profile_lookup_fails(tmp_path):
    def broken(owner, run_id, cand):
        raise RuntimeError("profile store unavailable")

    assert _profile_run(tmp_path / "a", broken)[0][0] == "Ben Ruiz"
    assert _profile_run(tmp_path / "b", lambda o, r, c: "")[0][0] == "Ben Ruiz"

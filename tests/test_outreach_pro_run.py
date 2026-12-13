"""Outreach Pro (2026-11-26): the run path with a research brief per lead. Fake researcher, writer, fetcher and
geocoder; no network, no key."""

from __future__ import annotations

import pytest

from gambit.insights.ledger import AiLedger
from gambit.outreach import runs
from gambit.outreach.area import RunArea
from gambit.outreach.buyers import RunInputs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.sources import Candidate
from gambit.outreach.store import OutreachStore
from gambit.research.safe_fetch import FetchBlocked, FetchedPage
from test_outreach_claude_client import ENV
from test_outreach_pro_area import POINTS, FakeGeocoder
from test_outreach_runs import LIMITS, SENDER

POINTS.setdefault("33458", (26.93, -80.10))   # Jupiter, about 7 miles north of 33418

SITES = {
    "https://altec.example/": "<html><head><meta name='viewport' content='width=device-width'></head><body>"
                              "<p>Altec Roofing, 1200 Main Street, West Palm Beach, FL 33401.</p>"
                              "<p>Write to office@altec.example for an estimate.</p></body></html>",
    "https://far.example/": "<html><body><p>Far Roofing, 10 Las Olas Blvd, Fort Lauderdale, FL 33301.</p>"
                            "<p>owner@far.example</p></body></html>",
    "https://lowfit.example/": "<html><body><p>Lowfit HVAC, 5 Oak Street, West Palm Beach, FL 33401.</p>"
                               "<p>owner@lowfit.example</p></body></html>",
}
CANDS = [Candidate("Altec Roofing", "https://altec.example/", "claude_search"),
         Candidate("Far Roofing", "https://far.example/", "claude_search"),
         Candidate("Lowfit HVAC", "https://lowfit.example/", "claude_search"),
         Candidate("Jupiter Plumbing", "", "claude_search", listing_url="https://www.bbb.org/jupiter-plumbing"),
         Candidate("Unknown Electric", "", "claude_search", listing_url="https://www.yelp.com/biz/unknown-electric")]
YELP = "https://www.yelp.com/biz/altec-roofing"
BBB = "https://www.bbb.org/jupiter-plumbing"
BRIEFS = {
    "Altec Roofing": ("\n".join([f"RATING: 4.6 | REVIEWS: 212 | ON: Yelp | SOURCE: {YELP}",
                                 f"SIGNAL: Calls go unanswered | QUOTE: Called three times and never got a call back | SOURCE: {YELP}",
                                 "FIT: 9"]),
                      [{"url": YELP, "cited_text": "Altec Roofing 4.6 stars 212 reviews. Called three times and never got a call back."}]),
    "Lowfit HVAC": ("FIT: 3", []),
    "Jupiter Plumbing": ("\n".join([f"PHONE: (561) 555-0142 | SOURCE: {BBB}",
                                    f"ADDRESS: 100 Center Street, Jupiter, FL 33458 | SOURCE: {BBB}",
                                    f"SIGNAL: No website | QUOTE: Jupiter Plumbing has no website listed | SOURCE: {BBB}",
                                    "FIT: 8"]),
                         [{"url": BBB, "cited_text": "Jupiter Plumbing (561) 555-0142 100 Center Street, Jupiter, FL 33458. "
                                                     "Jupiter Plumbing has no website listed."}]),
    "Unknown Electric": ("FIT: 7", []),
}


class FakeFetcher:
    def __init__(self, url):
        self.url = url

    def same_site(self, url):
        return url.startswith(self.url)

    def fetch_page(self, url):
        if url not in SITES:
            raise FetchBlocked("not_found", "no")
        return FetchedPage(url=url, html=SITES[url])


class FakeResearcher:
    def __init__(self):
        self.asked, self.last_searches, self.last_summary = [], 0, ""

    def research(self, org, website, place, service, free_needs):
        self.asked.append(org)
        self.last_searches = 2
        text, cites = BRIEFS.get(org, ("", []))
        return {"text": text, "citations": cites}, 3000, 800


class FakeWriter:
    last_summary = ""

    def __init__(self):
        self.packets = []

    def write(self, packet, repair_notes=None, previous=None, instruction=""):
        self.packets.append(packet)
        org = packet["recipient"]["organization"]
        fact = next((f for f in packet["recipient_facts"] if f["evidence_id"] == packet.get("lead_fact")),
                    packet["recipient_facts"][-1])   # the card's evidence, as the prompt asks
        body = (f"I read this about {org}: {fact['excerpt']}. We help local trade businesses answer every call and book "
                f"the job while the crew keeps working, and the setup takes very little of your time. Your customers would "
                f"reach a friendly voice instead of voicemail, and you would get a short note about each call right away. "
                f"I would be glad to show you how it would sound for your business before you decide anything. "
                f"Would a short call next week work for you?")
        return ({"subject": f"Calls for {org}"[:60], "body": body, "facts_used": [fact["evidence_id"], "S1"],
                 "call_opener": f"Hi, this is Clearview. I read about {org}. Could we talk for a minute?",
                 "text_message": f"Hi, Clearview here. We help {org} answer every call. Open to a short call?"}, 1500, 400)


def make(tmp_path, count=5, service="AI receptionist"):
    store = OutreachStore(tmp_path / "o.db")
    store.save_sender("alice", **SENDER)
    cfg = OutreachConfig.from_env({**ENV, "GAMBIT_OUTREACH_MODE": "live", "GAMBIT_OUTREACH_RUN_MAX_USD": "3.00"})
    researcher, writer = FakeResearcher(), FakeWriter()
    deps = runs.RunDeps(config=cfg, ledger=AiLedger(tmp_path / "ai.db"), limits=LIMITS, candidates=lambda i: list(CANDS),
                        fetcher_factory=FakeFetcher, writer=writer, researcher=researcher,
                        area_factory=lambda i: RunArea(i, FakeGeocoder()))
    inputs = RunInputs(service, (), ("33418",), "trades", (), "a short call next week", count)
    run = store.create_run("alice", inputs)
    return store, deps, researcher, writer, run


def by_org(store, run):
    return {p["organization"]: p for p in store.prospects("alice", run)}


def test_pro_run_researches_counts_and_drafts_every_lead(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path)
    runs.execute("alice", run, store=store, deps=deps)
    p = by_org(store, run)
    assert "Far Roofing" not in researcher.asked                       # out of area on its own site: no paid brief
    assert p["Far Roofing"]["decision"] == "skipped"
    altec = p["Altec Roofing"]
    assert altec["decision"] == "qualified" and altec["details"]["lead"] is True and altec["fit_score"] == 9
    assert altec["details"]["distance"]["from"] == "33418" and altec["details"]["brief"]["ratings"][0]["stars"] == "4.6"
    assert altec["details"]["email_from"]["how"] == "their website"
    jup = p["Jupiter Plumbing"]
    assert jup["details"]["lead"] is True and jup["contact_email"] is None and jup["next_action"] == "Call them"
    assert jup["details"]["phones"][0]["value"] == "(561) 555-0142" and jup["details"]["distance"]["from"] == "33418"
    assert p["Lowfit HVAC"]["decision"] == "held" and "3/10" in p["Lowfit HVAC"]["reason"]
    assert p["Unknown Electric"]["details"]["lead"] is False                   # no place, no phone: not a lead
    drafts = {d["organization"]: d for d in store.drafts("alice", run)}
    assert set(drafts) == {"Altec Roofing", "Jupiter Plumbing"}               # a draft for every lead, email or not
    assert drafts["Altec Roofing"]["status"] == "proposed" and drafts["Altec Roofing"]["call_opener"]
    assert drafts["Jupiter Plumbing"]["text_message"].startswith("Hi, Clearview")
    assert writer.packets[0]["pro"] is True and writer.packets[0]["demand_level"] == "fit"   # 2026-12-12: a cited signal is an observation
    r = store.run("alice", run)
    # 2026-12-13 (owner): a paid search counts businesses ready to email too; the one to call is reported apart
    assert r["status"] == "done" and r["message"].startswith("Only 1 of 5 businesses ready to email found, plus 1 to call")
    assert deps.ledger.usage_for("alice").spent_total_micro > 0


def test_pro_run_stops_at_the_count(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path, count=1)
    runs.execute("alice", run, store=store, deps=deps)
    assert len(store.drafts("alice", run)) == 1 and store.run("alice", run)["status"] == "done"
    assert store.run("alice", run)["message"] == ("1 of 1 businesses ready to email found, plus 0 to call. "
                                                     "Ready to email: 0 named contacts and 1 business inbox.")


def test_pro_run_trade_searches_then_widens(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path)
    queries = []

    class Searcher:
        last_searches, last_summary = 1, ""

        def search(self, q):
            queries.append(q)
            return [], 2000, 300
    deps.searcher = Searcher()
    runs.execute("alice", run, store=store, deps=deps)
    assert any("HVAC contractors" in q for q in queries) and any("roofing contractors" in q for q in queries)
    assert all("within 25 miles of 33418" in q for q in queries)


def test_pro_run_respects_the_cap(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path)
    deps.config = OutreachConfig.from_env({**ENV, "GAMBIT_OUTREACH_MODE": "live", "GAMBIT_OUTREACH_RUN_MAX_USD": "0.01"})
    runs.execute("alice", run, store=store, deps=deps)
    r = store.run("alice", run)
    assert r["cost_micro"] <= max(10_000, 5 * runs.PER_LEAD_BUDGET_MICRO)


def test_a_failed_brief_keeps_the_run_going(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path)
    from gambit.outreach.openai_client import OpenAIError

    def boom(*a, **k):
        raise OpenAIError("refused")
    researcher.research = boom
    runs.execute("alice", run, store=store, deps=deps)
    assert store.run("alice", run)["status"] == "done"
    assert by_org(store, run)["Altec Roofing"]["decision"] == "qualified"   # the site's own email and the free checks stand


def test_listing_email_from_the_brief_becomes_the_recipient(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path)
    BRIEFS["Jupiter Plumbing"] = (BRIEFS["Jupiter Plumbing"][0] + f"\nEMAIL: hello@jupiterplumbing.example | SOURCE: {BBB}",
                                  [{"url": BBB, "cited_text": BRIEFS["Jupiter Plumbing"][1][0]["cited_text"]
                                    .replace("Jupiter Plumbing (561)", "Jupiter Plumbing hello@jupiterplumbing.example (561)")}])
    try:
        runs.execute("alice", run, store=store, deps=deps)
    finally:
        BRIEFS["Jupiter Plumbing"] = (BRIEFS["Jupiter Plumbing"][0].rsplit("\nEMAIL", 1)[0],
                                      [{"url": BBB, "cited_text": "Jupiter Plumbing (561) 555-0142 100 Center Street, Jupiter, "
                                                                  "FL 33458. Jupiter Plumbing has no website listed."}])
    jup = by_org(store, run)["Jupiter Plumbing"]
    assert jup["contact_email"] == "hello@jupiterplumbing.example" and jup["decision"] == "qualified"
    assert jup["details"]["email_from"] == {"how": "BBB", "source_url": BBB}


def test_without_a_researcher_the_old_path_runs(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path)
    deps.researcher = None
    runs.execute("alice", run, store=store, deps=deps)
    assert researcher.asked == []


def test_website_service_researches_businesses_without_a_site_first(tmp_path):
    # 2026-11-28 (owner: the 33410 website creation run spent its budget on 10 HVAC firms that already had good sites)
    store, deps, researcher, writer, run = make(tmp_path, service="Website creation")
    runs.execute("alice", run, store=store, deps=deps)
    assert researcher.asked[:2] == ["Jupiter Plumbing", "Unknown Electric"]


def test_a_working_site_with_nothing_the_service_fixes_gets_no_paid_brief(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path, service="Website creation")
    runs.execute("alice", run, store=store, deps=deps)
    p = by_org(store, run)
    assert "Altec Roofing" not in researcher.asked                      # https, built for phones: nothing to sell them
    assert p["Altec Roofing"]["decision"] == "skipped" and "website" in p["Altec Roofing"]["reason"]
    assert "Lowfit HVAC" in researcher.asked                            # not built for phones: a website gap


def test_a_service_the_free_checks_cannot_judge_still_gets_briefs(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path, service="Bookkeeping")
    runs.execute("alice", run, store=store, deps=deps)
    assert "Altec Roofing" in researcher.asked and researcher.asked[0] == "Altec Roofing"   # order unchanged too


# ---------------------------------------------------------------- 2026-12-13 (owner): one counting rule, approved budget
def test_a_paid_search_for_3_counts_1_ready_to_email_and_2_to_call(tmp_path, monkeypatch):
    juno = "https://www.bbb.org/juno-drains"
    monkeypatch.setattr(__import__(__name__), "CANDS", CANDS + [Candidate("Juno Drains", "", "claude_search", listing_url=juno)])
    monkeypatch.setitem(BRIEFS, "Juno Drains", ("\n".join([
        f"PHONE: (561) 555-0177 | SOURCE: {juno}", f"ADDRESS: 200 Center Street, Jupiter, FL 33458 | SOURCE: {juno}",
        f"SIGNAL: No website | QUOTE: Juno Drains has no website listed | SOURCE: {juno}", "FIT: 8"]),
        [{"url": juno, "cited_text": "Juno Drains (561) 555-0177 200 Center Street, Jupiter, FL 33458. "
                                     "Juno Drains has no website listed."}]))
    store, deps, researcher, writer, run = make(tmp_path, count=3)
    runs.execute("alice", run, store=store, deps=deps)
    r = store.run("alice", run)
    leads = [p for p in store.prospects("alice", run) if p["details"].get("lead")]
    assert sorted(bool(p["contact_email"]) for p in leads) == [False, False, True]
    assert r["status"] == "done" and r["message"].startswith(
        "Only 1 of 3 businesses ready to email found, plus 2 to call: the search stopped because no more businesses "
        "were found")
    assert "(source exhausted)" in r["message"]


def test_a_paid_search_stops_at_the_amount_approved_and_never_starts_work_past_it(tmp_path):
    from dataclasses import replace
    store, deps, researcher, writer, first = make(tmp_path, count=5)
    store.update_run("alice", first, status="done")
    budget = 200_000   # $0.20: a brief's worst case fits once; after it, the next worst case would pass the amount
    inputs = replace(RunInputs.from_dict(store.run("alice", first)["inputs"]), research_budget=budget)
    run = store.create_run("alice", inputs)
    runs.execute("alice", run, store=store, deps=runs.for_search(deps, inputs))
    r = store.run("alice", run)
    assert r["status"] == "stopped" and "paid research reached the $0.20 you approved" in r["message"]
    assert "not because the list ran out" in r["message"] and 0 < r["cost_micro"] <= budget
    assert len(researcher.asked) == 1   # it stopped before a call whose worst case could pass the amount


def test_spend_at_most_is_checked_before_the_call_not_after():
    calls = []

    class Deps:   # what _Meter reads
        research_budget = 1_000_000
        config = OutreachConfig.from_env({**ENV, "GAMBIT_OUTREACH_MODE": "live", "GAMBIT_OUTREACH_RUN_MAX_USD": "6.00"})
    meter = runs._Meter("alice", Deps(), leads=20)
    assert meter.cap == 1_000_000
    meter.spent = 999_000   # $0.001 left: the worst case of any paid call is more
    with pytest.raises(runs.BudgetStop):
        meter.call(runs.PURPOSE_FIT, 2000, 500, lambda: calls.append("ran") or ({}, 1, 1))
    assert calls == []   # the work never started

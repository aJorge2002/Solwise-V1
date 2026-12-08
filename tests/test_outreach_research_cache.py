"""Brief source checks against real pages and the shared research cache (2026-12-08, owner: fix the briefs, cache like
Explee). Fake fetchers and researchers; no network, no key."""

from __future__ import annotations

from gambit.outreach import runs
from gambit.outreach.brief import add_page_sources, parse_brief
from gambit.outreach.cache import BRIEF_DAYS, ResearchCache, business_key, offer_key
from gambit.outreach.htmlparse import parse
from test_outreach_pro_run import BBB, FakeResearcher, by_org, make

SITE = "https://altec.example/"
PAGE = parse(SITE, "<html><head><title>Altec Roofing</title></head><body><h1>Altec Roofing</h1>"
                   "<p>Altec Roofing has served West Palm Beach since 1998.</p>"
                   "<p>Family owned roof repair and replacement for homes and small businesses.</p></body></html>")
YELP = "https://www.yelp.com/biz/altec-roofing"
NO_CITATIONS = {"text": "\n".join([
    f"WHAT: Family owned roof repair and replacement for homes and small businesses | SOURCE: {SITE}",
    f"SINCE: 1998 | SOURCE: {SITE}",
    f"SIGNAL: Calls go unanswered | QUOTE: Called three times and never got a call back | SOURCE: {YELP}",
    "FIT: 8"]), "citations": []}


def test_without_citations_nothing_was_kept_before():
    b = parse_brief(NO_CITATIONS, "Altec Roofing", "altec.example")
    assert not b.what and not b.since and not b.signals and b.dropped == 3


def test_lines_are_checked_against_pages_already_read():
    b = parse_brief(add_page_sources(NO_CITATIONS, [PAGE]), "Altec Roofing", "altec.example")
    assert b.what["source_url"] == SITE and b.since["text"] == "1998"
    assert not b.signals and b.dropped == 1          # the Yelp page was not read: its line is still dropped


def test_a_named_source_page_is_fetched_and_must_show_the_quote():
    fetched = []

    def fetch(url):
        fetched.append(url)
        return "Altec Roofing. 2 stars. Called three times and never got a call back."
    b = parse_brief(add_page_sources(NO_CITATIONS, [PAGE], fetch), "Altec Roofing", "altec.example")
    assert fetched == [YELP] and b.signals[0]["quote"] == "Called three times and never got a call back"

    b = parse_brief(add_page_sources(NO_CITATIONS, [PAGE], lambda url: "Altec Roofing. Great service."), "Altec Roofing",
                    "altec.example")
    assert not b.signals                              # the page does not show the quote: dropped


def test_fetch_failures_and_the_fetch_limit():
    def broken(url):
        raise OSError("blocked")
    assert add_page_sources(NO_CITATIONS, [], broken)["citations"] == []
    many = {"text": "\n".join(f"SIGNAL: x | QUOTE: some quote here | SOURCE: https://s{i}.example/" for i in range(6)),
            "citations": []}
    seen = []
    add_page_sources(many, [], lambda url: seen.append(url) or "text", max_fetches=3)
    assert len(seen) == 3


def test_a_cited_source_is_not_fetched_again():
    raw = {**NO_CITATIONS, "citations": [{"url": YELP, "cited_text": "Altec Roofing. Called three times and never got a "
                                                                      "call back."}]}
    fetched = []
    out = add_page_sources(raw, [PAGE], lambda url: fetched.append(url) or "")
    assert fetched == [] and parse_brief(out, "Altec Roofing", "altec.example").signals


def test_cache_keys():
    assert offer_key("Web design") == offer_key("design, WEB")
    assert business_key("Joe's Plumbing", "joes.example", "Fresno") == "site:joes.example"
    assert business_key("Joe's Plumbing", "", "Fresno, CA") != business_key("Joe's Plumbing", "", "Reno, NV")


def test_cache_round_trip_and_expiry(tmp_path):
    now = [1_000_000.0]
    cache = ResearchCache(tmp_path / "c.db", clock=lambda: now[0])
    cache.put_brief("site:a.example", "Web design", {"text": "FIT: 5", "citations": [{"url": "https://a.example/",
                                                                                      "cited_text": "A"}]})
    cache.put_brief("site:b.example", "Web design", {"text": "", "citations": []})      # empty answers are not kept
    assert cache.get_brief("site:a.example", "design web")["text"] == "FIT: 5"
    assert cache.get_brief("site:a.example", "SEO") is None                              # another offer: not reused
    assert cache.get_brief("site:b.example", "Web design") is None
    cache.put_search("plumbers in Fresno", [{"name": "Joe's Plumbing", "website": "", "source": "claude_search"}])
    assert cache.get_search("Plumbers in  Fresno")[0]["name"] == "Joe's Plumbing"
    now[0] += (BRIEF_DAYS + 1) * 86_400
    assert cache.get_brief("site:a.example", "Web design") is None and cache.get_search("plumbers in Fresno") is None
    ResearchCache(tmp_path / "c.db", clock=lambda: now[0])                               # expired rows are purged on open
    assert cache.counts() == {"briefs": 0, "searches": 0}


def test_cache_switch(tmp_path):
    assert ResearchCache.from_env({"GAMBIT_OUTREACH_CACHE": "off"}, tmp_path / "c.db") is None
    assert ResearchCache.from_env({}, tmp_path / "c.db") is not None


def test_a_second_run_reuses_research_without_paying(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path)
    deps.cache = ResearchCache(tmp_path / "cache.db")
    runs.execute("alice", run, store=store, deps=deps)
    first = by_org(store, run)
    asked = list(researcher.asked)
    spent = deps.ledger.usage_for("alice").spent_total_micro
    assert asked and deps.cache.counts()["briefs"] >= 1

    # a separate account (its own store and ledger), same area and offer: briefs come from the shared cache
    (tmp_path / "second").mkdir()
    store2, deps2, _, _, run2 = make(tmp_path / "second")
    researcher2 = FakeResearcher()
    deps2.cache, deps2.researcher = deps.cache, researcher2
    runs.execute("alice", run2, store=store2, deps=deps2)
    second = by_org(store2, run2)
    assert researcher2.asked == []                                       # no paid brief at all
    assert second["Altec Roofing"]["details"]["brief"]["ratings"] == first["Altec Roofing"]["details"]["brief"]["ratings"]
    assert second["Jupiter Plumbing"]["details"]["phones"][0]["value"] == "(561) 555-0142"
    assert deps2.ledger.usage_for("alice").spent_total_micro < spent      # drafts still paid, briefs not


def test_fetched_source_pages_rescue_an_uncited_brief(tmp_path, monkeypatch):
    store, deps, researcher, writer, run = make(tmp_path)

    def research(org, website, place, service, free_needs):
        researcher.asked.append(org)
        if org != "Jupiter Plumbing":
            return {"text": "FIT: 2", "citations": []}, 1000, 100
        return {"text": "\n".join([f"PHONE: (561) 555-0142 | SOURCE: {BBB}",
                                   f"SIGNAL: No website | QUOTE: Jupiter Plumbing has no website listed | SOURCE: {BBB}",
                                   "FIT: 8"]), "citations": []}, 3000, 800   # no citations at all
    researcher.research = research
    monkeypatch.setattr(runs, "_read_source", lambda deps, url: (
        "Jupiter Plumbing (561) 555-0142. Jupiter Plumbing has no website listed." if url == BBB else None))
    runs.execute("alice", run, store=store, deps=deps)
    jup = by_org(store, run)["Jupiter Plumbing"]
    assert jup["details"]["phones"][0]["value"] == "(561) 555-0142"
    assert jup["details"]["brief"]["signals"][0]["quote"] == "Jupiter Plumbing has no website listed"


def test_anywhere_needs_no_city_and_skips_the_map(tmp_path):
    import pytest
    from gambit.outreach.buyers import ANYWHERE, RunInputs
    from gambit.outreach.sources import search_query
    form = {"service": "Bookkeeping for startups", "where": "Anywhere", "buyer_kind": "other",
            "extra_words": "seed-stage SaaS startups", "next_step": "a short call", "count": "5"}
    inputs = RunInputs.parse(form)
    assert inputs.anywhere and inputs.cities == (ANYWHERE,) and inputs.zips == ()
    assert RunInputs.parse({**form, "where": "online, Fresno"}).anywhere          # anywhere wins over a city
    assert not RunInputs.parse({**form, "where": "Fresno"}).anywhere
    with pytest.raises(ValueError):
        RunInputs.parse({**form, "where": ""})
    assert "anywhere in the United States" in search_query(inputs) and "seed-stage SaaS startups" in search_query(inputs)

    store, deps, researcher, writer, first = make(tmp_path)
    store.update_run("alice", first, status="stopped")                    # make() opened a zip run; this test needs its own
    map_calls = []
    deps.candidates = lambda i: map_calls.append(i) or []
    deps.searcher = type("S", (), {"last_searches": 1, "last_summary": "",
                                   "search": lambda self, q: ([c for c in __import__("test_outreach_pro_run").CANDS], 2000, 300)})()
    run = store.create_run("alice", RunInputs("AI receptionist", (ANYWHERE,), (), "trades", (), "a short call", 5))
    runs.execute("alice", run, store=store, deps=deps)
    p = by_org(store, run)
    assert map_calls == []                                                # no map search for Anywhere
    assert p["Far Roofing"]["decision"] != "skipped"                      # no 25 mile rule
    assert p["Altec Roofing"]["details"]["lead"] is True

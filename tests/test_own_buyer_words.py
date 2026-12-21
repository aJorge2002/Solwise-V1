"""Buyers described in the owner's own words (2026-12-21).

A real search for "agencies, consultants, local, service-businesses" (words read from the owner's website, saved as the
kind "Other") said "0 found on OpenStreetMap" and "no businesses of this kind" without searching anything: "Other" has no
map tags. The words now choose what the business list is searched for, and words that name no business are said."""

from __future__ import annotations

import json

import pytest
from test_leads_map_paging import LIMITS, Fetcher
from test_outreach_web import OutEnv, text

from gambit.discovery import places_build
from gambit.insights.ledger import AiLedger
from gambit.outreach import own_words, runs, sources
from gambit.outreach.buyers import RunInputs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.store import OutreachStore

WORDS = "agencies, consultants, local, service-businesses"
FORM = {"service": "AI workspace for prospect research, outreach, customer conversations, and CRM and invoicing",
        "scope": "nationwide", "buyer_kind": "other", "extra_words": WORDS, "next_step": "a demo", "count": "3"}


def place(n, name, **tags):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-119.78, 36.73 + n * 0.001]},
            "properties": {"@type": "node", "@id": 100 + n, "name": name, "addr:state": "CA",
                           "website": f"https://b{n}.example/", **tags}}


@pytest.fixture
def places(tmp_path, monkeypatch):
    path = tmp_path / "places.sqlite"
    rows = [place(1, "Bright Ads", office="advertising_agency"), place(2, "Ridge Advisory", office="consulting"),
            place(3, "Oak Plumbing", craft="plumber"), place(4, "Corner Cafe", amenity="cafe"),
            place(5, "Valley Warehouse", building="yes", shop="wholesale")]
    places_build.write(places_build.features(["\x1e" + json.dumps(r) for r in rows]), path,
                       meta={"extract_date": "2026-12-05", "source_url": "https://x.example/us-west-latest.osm.pbf"})
    monkeypatch.setenv("GAMBIT_PLACES_DB", str(path))
    return path


def test_the_reported_words_find_agencies_consultants_and_service_businesses(places):
    inputs = own_words.resolve(RunInputs.parse(FORM))
    found = sources.osm_candidates(inputs, geocoder=None)
    assert {c.name for c in found} == {"Bright Ads", "Ridge Advisory", "Oak Plumbing"}
    assert RunInputs.from_dict(inputs.as_dict()) == inputs   # Run again searches the same


def test_words_that_name_no_business_are_reported_not_searched():
    got = own_words.read(("consultants", "local", "small businesses"))
    assert got.categories == ("consultancies",) and got.left_out == ("local", "small businesses")


@pytest.mark.parametrize("word, key", [("agencies", "marketing_agencies"), ("staffing agencies", "staffing_agencies"),
                                       ("Dentists", "dental_offices"), ("wineries", "breweries_wineries")])
def test_a_word_reads_as_its_customer_type(word, key):
    assert own_words.read((word,)).categories == (key,)


def test_a_type_without_a_category_is_searched_by_business_name(places):
    inputs = own_words.resolve(RunInputs.parse({**FORM, "extra_words": "warehouses"}))
    assert [c.name for c in sources.osm_candidates(inputs, geocoder=None)] == ["Valley Warehouse"]


def test_a_chosen_kind_and_a_web_search_are_left_alone():
    trades = RunInputs.parse({**FORM, "buyer_kind": "trades"})
    online = RunInputs.parse({**FORM, "scope": "", "where": "online"})
    assert own_words.resolve(trades) == trades and own_words.resolve(online) == online


def test_the_feed_says_what_the_words_were_read_as(places, tmp_path):
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}), ledger=AiLedger(tmp_path / "ai.db"),
                        limits=LIMITS, candidates=lambda i: sources.osm_candidates(i, geocoder=None), fetcher_factory=Fetcher)
    store = OutreachStore(tmp_path / "o.db")
    run_id = store.create_run("alice", own_words.resolve(RunInputs.parse(FORM)))
    runs.execute("alice", run_id, store=store, deps=deps)
    feed = " ".join(e["text"] for e in store.events("alice", run_id))
    assert "Marketing and advertising agencies" in feed and "Consulting firms" in feed and "Plumbing companies" in feed
    assert 'Not searched: "local"' in feed
    assert store.run("alice", run_id)["found"] == 3


@pytest.fixture
def live(tmp_path, places, monkeypatch):
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_PLACES_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    seen = []
    monkeypatch.setattr(runs, "execute", lambda owner, run_id, store, deps: seen.append((owner, run_id, store)))
    client = OutEnv(tmp_path, {"GAMBIT_OUTREACH_MODE": "live"}).signed_in("alice@example.com")
    return client, seen


def post(client, path="/work/outreach/runs", **over):
    return client.post(path, data={"csrf": OutEnv.csrf(client), **FORM, **over})


def test_the_form_searches_for_what_the_words_mean_even_with_no_kind_picked(live):
    client, seen = live
    post(client, buyer_kind="")   # "Let Solwise pick from what you sell"
    owner, run_id, store = seen[-1]
    inputs = RunInputs.from_dict(store.run(owner, run_id)["inputs"])
    assert {"marketing_agencies", "consultancies", "plumbing_companies"} <= set(inputs.plan_for("Nationwide")[0])


def test_words_that_name_no_business_are_refused_before_a_search_starts(live):
    client, seen = live
    post(client, extra_words="local, small businesses")
    assert not seen
    html = text(client.get("/work/outreach"))
    assert "Solwise cannot tell which businesses" in html and "marketing agencies" in html


def test_run_again_on_an_old_search_uses_the_words(live):
    client, seen = live
    post(client, extra_words="dentists")
    owner, _, store = seen[-1]
    store.update_run(owner, seen[-1][1], status="done")
    old = store.create_run(owner, RunInputs.parse(FORM))   # saved the way earlier searches were, with no plan
    store.update_run(owner, old, status="done")
    post(client, f"/work/outreach/runs/{old}/again")
    assert RunInputs.from_dict(store.run(owner, seen[-1][1])["inputs"]).plan


@pytest.mark.parametrize("word, key", [
    ("HVAC", "hvac_contractors"), ("plumbing", "plumbing_companies"), ("roofing", "roofers"), ("dental", "dental_offices"),
    ("law offices", "law_firms"), ("SEO agencies", "marketing_agencies"), ("web-design agencies", "marketing_agencies"),
    ("small digital agencies", "marketing_agencies"), ("SaaS companies", "it_companies"), ("real estate", "real_estate_agencies"),
    ("construction", "builders"), ("photographers", "photo_studios"), ("breweries", "breweries_wineries"),
    ("bars", "bars"), ("movers", "logistics_companies"), ("independent consultants", "consultancies")])
def test_everyday_names_read_as_the_right_customer_type(word, key):
    assert own_words.read((word,)).categories == (key,)


def test_no_customer_word_belongs_to_two_types():
    from collections import defaultdict

    from gambit.outreach import buyer_recommend as rec
    owners = defaultdict(set)
    for c in rec.categories().values():
        for name in (c.label, *c.synonyms):
            owners[name.lower()].add(c.key)
    assert {n: k for n, k in owners.items() if len(k) > 1} == {}

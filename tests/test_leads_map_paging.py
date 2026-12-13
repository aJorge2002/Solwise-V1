"""Leads map paging and city-with-state matching (2026-12-12).

A free run (no web search) used to stop after the map's first 10 listings per city, because a city search asked for
``overpass.MAX_RESULTS``. It now reads further down the map, new businesses only, until it has its leads, the map has no
more, or it reaches ``sources.MAX_MAP_PAGES``, and says which. A run city typed with its state ("Escondido, California")
keeps the state and matches a page that names the city alone; the same city name in another state does not match."""

from __future__ import annotations

import json
import urllib.parse
from types import SimpleNamespace

import pytest

from gambit.discovery import local_places, overpass, places_build
from gambit.insights.ledger import AiLedger, Limits
from gambit.outreach import runs, sources
from gambit.outreach.buyers import RunInputs, split_place
from gambit.outreach.config import OutreachConfig
from gambit.outreach.htmlparse import parse
from gambit.outreach.qualify import qualify
from gambit.outreach.sources import Candidate, Found
from gambit.outreach.store import OutreachStore
from gambit.research.safe_fetch import FetchBlocked, FetchedPage

FRESNO = (36.7378, -119.7871)
LIMITS = Limits(user_daily_micro=10_000_000, user_total_micro=10_000_000, user_credits=100, app_daily_micro=10_000_000,
                app_monthly_micro=10_000_000)


# ------------------------------------------------------------------ a business list with 25 plumbers in one city
def plumber(n):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [FRESNO[1], FRESNO[0] + n * 0.0005]},
            "properties": {"@type": "node", "@id": 1000 + n, "name": f"Plumber {n:02d}", "craft": "plumber",
                           "website": f"https://plumber{n:02d}.example/"}}


@pytest.fixture
def places(tmp_path):
    path = tmp_path / "places.sqlite"
    rows = ["\x1e" + json.dumps(plumber(n)) for n in range(25)]
    assert places_build.write(places_build.features(rows), path, meta={"extract_date": "2026-12-12"}) == 25
    return path


def city_box():
    return overpass.Area("city:Fresno", "Fresno", FRESNO[0] - 0.05, FRESNO[1] - 0.05, FRESNO[0] + 0.05, FRESNO[1] + 0.05)


class Geocoder:
    def __init__(self):
        self.asked = []

    def candidates_for(self, text):
        self.asked.append(text)
        return [SimpleNamespace(area=city_box())]

    def resolve_zip(self, _z):
        raise ValueError("no ZIPs here")


def trades(cities=("Fresno, CA",), count=5):
    return RunInputs("AI receptionist and call answering for home service trades", cities, (), "trades", (),
                     "a free demo", count)


def test_the_10_listing_cap_was_the_city_search_limit_and_a_caller_can_ask_for_more(places):
    plumbers = overpass.Category(key="p", label="p", industry="p", filters=(("craft", "plumber"),))
    usual = local_places.fetch_elements(plumbers, city_box(), path=places)
    assert len(usual) == overpass.MAX_RESULTS == 10   # what every successful benchmark city returned
    more = local_places.fetch_elements(plumbers, city_box(), path=places, limit=20)
    assert len(more) == 20 and [e["id"] for e in more[:10]] == [e["id"] for e in usual]   # nearest first, same order
    assert len(local_places.fetch_elements(plumbers, city_box(), path=places, limit=10_000)) == 25
    assert f"out body center {overpass.MAX_PAGED_RESULTS};" in overpass.build_query(plumbers, city_box(), 10_000)
    assert "out body center 10;" in overpass.build_query(plumbers, city_box())   # the map search feature is unchanged


def test_each_map_page_reaches_further_and_names_the_places_with_more(places, monkeypatch):
    monkeypatch.setenv(local_places.DB_VAR, str(places))
    monkeypatch.setattr(sources, "MAP_PAGE_SIZE", 10)
    geo = Geocoder()
    first = sources.osm_candidates(trades(), geocoder=geo)
    assert len(first) == 10 and first.more == ["Fresno, CA"]
    second = sources.osm_candidates(trades(), geocoder=geo, page=1, only=tuple(first.more))
    assert len(second) == 20 and {c.name for c in first} <= {c.name for c in second}
    last = sources.osm_candidates(trades(), geocoder=geo, page=2, only=tuple(second.more))
    assert len(last) == 25 and last.more == []   # a short page: the map has nothing further here
    assert sources.osm_candidates(trades(), geocoder=geo, page=3, only=()) == []   # no place left to ask
    assert geo.asked == ["Fresno, CA"] * 3   # the city is looked up with its state


# ------------------------------------------------------------------ a free run that pages the map
def site(n):
    return (f"<h1>Plumber {n:02d}</h1><p>Drain cleaning at 1200 Blackstone Ave, Fresno, CA 93721.</p>"
            f"<p>We answer calls 7am to 5pm. After hours, leave a message.</p>"
            f"<p>Email: <a href='mailto:office@plumber{n:02d}.example'>office@plumber{n:02d}.example</a></p>")


class Fetcher:
    def __init__(self, start_url):
        self.host = urllib.parse.urlsplit(start_url).hostname or ""

    def same_site(self, url):
        return (urllib.parse.urlsplit(url).hostname or "") == self.host

    def fetch_page(self, url):
        if not self.host.startswith("plumber"):
            raise FetchBlocked("not_found", "That page could not be read.")
        return FetchedPage(url=url, html=f"<html><body>{site(int(self.host[7:9]))}</body></html>")


def paged_run(tmp_path, count, total, *, page_size=4):
    """A free run over ``total`` plumbers served ``page_size`` more per map page (each page holds the one before)."""
    pool = [Candidate(f"Plumber {n:02d}", f"https://plumber{n:02d}.example/", "openstreetmap") for n in range(total)]
    pages_asked = []

    def more(inputs, n, only):
        pages_asked.append((n, only))
        found = Found(pool[:(n + 1) * page_size])
        found.more = list(only) if (n + 1) * page_size < total else []
        return found

    first = Found(pool[:page_size])
    first.more = ["Fresno, CA"] if page_size < total else []
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}), ledger=AiLedger(tmp_path / "ai.db"),
                        limits=LIMITS, candidates=lambda inputs: first, fetcher_factory=Fetcher, more_candidates=more)
    store = OutreachStore(tmp_path / "o.db")
    run_id = store.create_run("alice", trades(count=count))
    runs.execute("alice", run_id, store=store, deps=deps)
    return store, run_id, pages_asked


def test_a_free_run_keeps_reading_the_map_until_it_has_its_leads(tmp_path):
    store, run_id, pages_asked = paged_run(tmp_path, count=10, total=30)
    run = store.run("alice", run_id)
    prospects = store.prospects("alice", run_id)
    assert run["status"] == "done" and run["message"].startswith("10 of 10 businesses ready to email found")
    assert len({p["domain"] for p in prospects}) == len(prospects) == 10   # one per business, none read twice
    assert all(p["contact_email"] for p in prospects)
    assert [n for n, _ in pages_asked] == [1, 2] and pages_asked[0][1] == ("Fresno, CA",)


def test_a_free_run_says_when_the_map_has_no_more(tmp_path):
    store, run_id, pages_asked = paged_run(tmp_path, count=50, total=9)
    run = store.run("alice", run_id)
    assert len(store.prospects("alice", run_id)) == 9 and [n for n, _ in pages_asked] == [1, 2]
    assert "the search stopped because the map has no more businesses of this kind in your area" in run["message"]


def test_a_free_run_stops_at_its_work_limit_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "MAX_MAP_PAGES", 3)
    store, run_id, pages_asked = paged_run(tmp_path, count=50, total=100)
    run = store.run("alice", run_id)
    assert [n for n, _ in pages_asked] == [1, 2] and len(store.prospects("alice", run_id)) == 12
    assert "this run's work limit was reached (3 map pages, 12 businesses checked; the list has more)" in run["message"]


# ------------------------------------------------------------------ a city typed with its state
def test_the_form_keeps_a_state_with_its_city():
    form = {"service": "AI receptionist", "buyer_kind": "trades", "next_step": "a demo", "count": "5"}
    parsed = RunInputs.parse({**form, "where": "Escondido, California, Portland, OR, 92025, Fresno"})
    assert parsed.cities == ("Escondido, CA", "Portland, OR", "Fresno") and parsed.zips == ("92025",)
    assert RunInputs.parse({**form, "cities": "Escondido, CA"}).cities == ("Escondido, CA",)
    # the same state after each city (the splitter used to drop the repeats)
    metro = RunInputs.parse({**form, "where": "Sacramento, California, Elk Grove, California, Roseville, California"})
    assert metro.cities == ("Sacramento, CA", "Elk Grove, CA", "Roseville, CA")
    assert RunInputs.parse({**form, "where": "Fresno, CA, Fresno, CA"}).cities == ("Fresno, CA",)   # one place once
    with pytest.raises(ValueError, match="too wide"):
        RunInputs.parse({**form, "where": "California"})
    assert split_place("Escondido, CA") == ("Escondido", "CA") and split_place("Kansas City") == ("Kansas City", "")


def test_two_cities_with_the_same_name_stay_apart():
    run = trades(cities=("Portland, OR",))
    assert run.names_city("Portland") and run.names_city("Portland", "OR") and run.names_city("portland", "Oregon")
    assert not run.names_city("Portland", "ME") and not run.names_city("Beaverton", "OR")
    assert trades(cities=("Portland",)).names_city("Portland", "ME")   # typed without a state: any state, as before


def decide(text, cities=("Escondido, California",)):
    page = parse("https://roofer.example/", f"<html><body><h1>Roofer</h1><p>{text}</p>"
                                            "<p><a href='mailto:office@roofer.example'>office@roofer.example</a></p></body></html>")
    return qualify("Roofer", "roofer.example", [page], trades(cities=cities), "2026-12-12T00:00:00Z")


@pytest.mark.parametrize("cities", [("Escondido, California",), ("Escondido, CA",)])
def test_a_city_with_its_state_matches_a_page_that_names_the_city(cities):
    served = decide("Proudly serving Escondido and nearby towns.", cities)
    assert served.decision == "qualified" and served.site_city == "Escondido"
    addressed = decide("Visit us at 300 Grand Ave, Escondido, CA 92025.", cities)
    assert addressed.decision == "qualified" and addressed.site_zip == "92025"


def test_the_same_city_name_in_another_state_is_outside_the_area():
    other = decide("Visit us at 300 Main St, Escondido, TX 75001.")
    assert other.decision == "skipped" and "outside your area" in other.reason

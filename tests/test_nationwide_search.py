"""Nationwide Leads search (2026-12-13).

Nationwide reads every business of the buyer kind in Solwise's own business list (the map file), with no city and no
25 mile area check, and pages through it like a city search. What the list covers (its states, size and extract date) is
shown beside the option before a run. On the free path (no web search, no research) the count asked for is unique
businesses ready to email; businesses to call are reported apart and never fill it. A run that stops short says whether
the source ran out or a time or work limit was reached."""

from __future__ import annotations

import json
from pathlib import Path
import urllib.parse

import pytest
from test_leads_map_paging import LIMITS, Fetcher
from test_outreach_web import OutEnv, text

from gambit.discovery import local_places, places_build
from gambit.insights.ledger import AiLedger
from gambit.outreach import cards, runs, sources
from gambit.outreach.buyers import NATIONWIDE, RunInputs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.sources import Candidate, Found
from gambit.outreach.store import OutreachStore
from gambit.research.safe_fetch import FetchedPage

FORM = {"service": "AI receptionist", "buyer_kind": "trades", "next_step": "a demo", "count": "5"}
TOWNS = {"CA": (36.7378, -119.7871), "OR": (45.5152, -122.6784), "AZ": (33.4484, -112.0740)}


def plumber(n, state):
    lat, lon = TOWNS[state]
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat + n * 0.0005]},
            "properties": {"@type": "node", "@id": 5000 + n, "name": f"Plumber {n:02d}", "craft": "plumber",
                           "addr:state": state, "website": f"https://plumber{n:02d}.example/"}}


@pytest.fixture
def places(tmp_path):
    """12 plumbers: 6 in California, 4 in Oregon, 2 in Arizona."""
    path = tmp_path / "places.sqlite"
    states = ["CA"] * 6 + ["OR"] * 4 + ["AZ"] * 2
    rows = ["\x1e" + json.dumps(plumber(n, s)) for n, s in enumerate(states)]
    meta = {"extract_date": "2026-12-05", "source_url": "https://download.geofabrik.de/north-america/us-west-latest.osm.pbf"}
    assert places_build.write(places_build.features(rows), path, meta=meta) == 12
    return path


def nationwide(count=5):
    return RunInputs.parse({**FORM, "scope": "nationwide", "count": str(count)})


# ------------------------------------------------------------------ the scope
def test_nationwide_is_its_own_scope_not_anywhere():
    picked = nationwide()
    assert picked.cities == (NATIONWIDE,) and picked.nationwide and picked.no_area and not picked.anywhere
    assert RunInputs.parse({**FORM, "where": "USA"}).nationwide
    assert RunInputs.parse({**FORM, "where": "Fresno", "scope": "nationwide"}).nationwide   # the option wins over a city
    online = RunInputs.parse({**FORM, "where": "online"})
    assert online.anywhere and not online.nationwide   # Anywhere is still the web search
    assert RunInputs.parse({**FORM, "where": "Fresno"}).cities == ("Fresno",)
    with pytest.raises(ValueError, match="Add at least one city"):
        RunInputs.parse({**FORM, "where": ""})   # Where is optional in the page now, never on the server
    assert RunInputs.from_dict(picked.as_dict()).nationwide   # a saved run reads back as Nationwide


# ------------------------------------------------------------------ what the list covers
def test_coverage_names_the_states_the_list_really_holds(places, monkeypatch):
    monkeypatch.setattr(local_places, "MIN_STATE_PLACES", 3)
    local_places._coverage_cache.clear()
    info = local_places.coverage(places)
    assert info == {"states": ["CA", "OR"], "places": 12, "extract_date": "2026-12-05", "region": "us west",
                    "source": "OpenStreetMap"}   # Arizona's 2 businesses are below the bar, so it is not claimed
    assert local_places.coverage(None) is None and local_places.coverage(places.parent / "missing.sqlite") is None


def test_the_leads_form_shows_coverage_beside_nationwide_before_a_run(tmp_path, places, monkeypatch):
    monkeypatch.setattr(local_places, "MIN_STATE_PLACES", 3)
    local_places._coverage_cache.clear()
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@example.com")
    monkeypatch.delenv(local_places.DB_VAR, raising=False)
    html = text(alice.get("/work/outreach"))
    assert "Nationwide instead" in html and "Nationwide search is unavailable" in html
    assert 'value="nationwide" aria-describedby="or-scope-help" disabled' in html
    monkeypatch.setenv(local_places.DB_VAR, str(places))
    html = text(alice.get("/work/outreach"))
    assert "covers only CA, OR: 12 places from OpenStreetMap (extract 2026-12-05)" in html
    assert "Businesses in other states are not in it yet." in html and " disabled" not in html.split("Nationwide instead")[0][-200:]


# ------------------------------------------------------------------ searching the whole list
def test_nationwide_reads_the_whole_list_with_no_city_lookup(places, monkeypatch):
    monkeypatch.setenv(local_places.DB_VAR, str(places))
    monkeypatch.setattr(sources, "MAP_PAGE_SIZE", 5)

    class NoGeocoder:
        def candidates_for(self, _text):
            raise AssertionError("Nationwide looks up no city")

    first = sources.osm_candidates(nationwide(), geocoder=NoGeocoder())
    assert len(first) == 5 and first.more == [NATIONWIDE]
    second = sources.osm_candidates(nationwide(), geocoder=NoGeocoder(), page=1, only=tuple(first.more))
    assert len(second) == 10 and {c.name for c in first} <= {c.name for c in second}   # each page holds the one before
    last = sources.osm_candidates(nationwide(), geocoder=NoGeocoder(), page=2, only=tuple(second.more))
    assert len(last) == 12 and last.more == []   # the whole list, three states
    assert {c.name for c in second} & {f"Plumber {n:02d}" for n in range(6, 12)}   # not one state first: mixed


def test_nationwide_without_the_business_list_says_so(monkeypatch):
    monkeypatch.delenv(local_places.DB_VAR, raising=False)
    found = sources.osm_candidates(nationwide(), geocoder=None)
    assert list(found) == [] and found.problems == ["Nationwide search needs Solwise's business list, which this server "
                                                    "does not have."]


# ------------------------------------------------------------------ what counts toward the target
SHARED = "office@gmail.com"


class SharedFetcher(Fetcher):
    """Plumbers 00 and 01 publish the same free mailbox address; the others their own office address."""

    def fetch_page(self, url):
        n = int(self.host[7:9])
        mail = SHARED if n < 2 else f"office@plumber{n:02d}.example"
        return FetchedPage(url=url, html=f"<html><body><h1>Plumber {n:02d}</h1><p>Drain cleaning anywhere in the West.</p>"
                                         f"<p>We answer calls 7am to 5pm. After hours, leave a message.</p>"
                                         f"<p>Email: <a href='mailto:{mail}'>{mail}</a></p></body></html>")


def free_run(tmp_path, pool, count, *, more=None, clock=None, max_seconds=None):
    first = Found(pool)
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}), ledger=AiLedger(tmp_path / "ai.db"),
                        limits=LIMITS, candidates=lambda inputs: first, fetcher_factory=SharedFetcher,
                        more_candidates=more or (lambda inputs, n, only: Found()))
    if clock is not None:
        deps.clock = clock
    if max_seconds is not None:
        deps.max_seconds = max_seconds
    store = OutreachStore(tmp_path / "o.db")
    run_id = store.create_run("alice", nationwide(count))
    runs.execute("alice", run_id, store=store, deps=deps)
    return store, store.run("alice", run_id)


def sited(*ns):
    return [Candidate(f"Plumber {n:02d}", f"https://plumber{n:02d}.example/", "openstreetmap") for n in ns]


def unsited(*ns):
    return [Candidate(f"Handyman {n:02d}", "", "openstreetmap", phone=f"+1 559-555-01{n:02d}",
                      address="1200 Blackstone Ave, Fresno, CA 93721") for n in ns]


def test_businesses_to_call_never_fill_the_email_target(tmp_path):
    store, run = free_run(tmp_path, unsited(1, 2, 3, 4, 5, 6) + sited(2, 3), count=3)
    assert run["status"] == "done"
    assert run["message"].startswith("Only 2 of 3 businesses ready to email found, plus 6 to call: the search stopped "
                                     "because the business list has no more businesses of this kind (source exhausted).")


def test_one_address_counts_once(tmp_path):
    store, run = free_run(tmp_path, sited(0, 1, 2, 3), count=4)   # four businesses, three addresses
    ready = [p["contact_email"] for p in store.prospects("alice", 1) if p["decision"] == "qualified"]
    assert len(ready) == len(set(ready)) == 3 and ready.count(SHARED) == 1
    assert run["message"].startswith("Only 3 of 4 businesses ready to email found, plus 0 to call")


def test_a_time_limit_is_not_called_the_end_of_the_list(tmp_path):
    ticks = iter(range(0, 10_000, 50))
    store, run = free_run(tmp_path, sited(2, 3, 4, 5, 6, 7, 8, 9), count=8, clock=lambda: next(ticks), max_seconds=120)
    assert run["status"] == "stopped"
    assert "the search stopped because this run's time limit was reached (2 minutes" in run["message"]
    assert "not because the list ran out" in run["message"]


def test_the_finished_line_keeps_the_runs_reason_and_reports_calls_apart():
    t = {"good": 3, "weaker": 1, "total": 9, "email_found": 3, "ready_to_email": 2, "to_call": 6}
    line = cards.finish_message(t, 20, False, ready_target=True, nationwide=True,
                                run_message="Only 2 of 20 ...: the search stopped because this run's work limit was "
                                            "reached (10 map pages, 600 businesses checked; the list has more). More.")
    assert line == ("Found 2 of the 20 businesses ready to email you asked for, plus 6 to call. The search stopped because "
                    "this run's work limit was reached (10 map pages, 600 businesses checked; the list has more). "
                    "Nationwide covers only the states listed beside it.")
    assert cards.finish_message({**t, "ready_to_email": 20}, 20, False, ready_target=True) == \
        "Found 20 of the 20 businesses ready to email you asked for, plus 6 to call."
    assert cards.finish_message(t, 10, False).startswith("Found 9 of the 10 businesses you asked for")   # paid path as before


# ------------------------------------------------------------------ review (2026-12-13): the form, Run again, old searches
def started(tmp_path, places, monkeypatch, form):
    """Post the Leads form; the run is recorded, not executed. Returns (client, store, run)."""
    seen = []
    monkeypatch.setattr(runs, "execute", lambda owner, run_id, store, deps: seen.append((owner, run_id, store)))
    monkeypatch.setenv(local_places.DB_VAR, str(places))
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@example.com")
    response = alice.post("/work/outreach/runs", data={"csrf": OutEnv.csrf(alice), **form})
    assert response.status_code == 302 and seen, text(alice.get("/work/outreach"))
    owner, run_id, store = seen[-1]
    return alice, store, store.run(owner, run_id), seen


def test_ticking_nationwide_alone_starts_a_nationwide_search(tmp_path, places, monkeypatch):
    _, _, run, _ = started(tmp_path, places, monkeypatch, {**FORM, "scope": "nationwide", "where": ""})
    assert RunInputs.from_dict(run["inputs"]).nationwide


def test_the_where_field_is_hidden_while_nationwide_is_ticked(tmp_path, places, monkeypatch):
    monkeypatch.setenv(local_places.DB_VAR, str(places))
    html = text(OutEnv(tmp_path).signed_in("alice@example.com").get("/work/outreach"))
    where = html.split('<div class="or-where">')[1].split("</div>")[0]
    assert 'id="or-where"' in where and "Separate several with commas." in where
    assert "/static/leads.css" in html   # the stylesheet this page really links (outreach.css is not loaded here)
    css = (Path(__file__).parents[1] / "src/gambit/web/static/leads.css").read_text(encoding="utf-8")
    assert '.ui-buyers-find form:has(input[name="scope"]:checked) .or-where { display: none; }' in css


def test_run_again_keeps_the_nationwide_scope(tmp_path, places, monkeypatch):
    alice, store, run, seen = started(tmp_path, places, monkeypatch, {**FORM, "scope": "nationwide", "where": ""})
    store.update_run(seen[-1][0], run["id"], status="done")
    alice.post(f"/work/outreach/runs/{run['id']}/again", data={"csrf": OutEnv.csrf(alice)})
    again = store.run(seen[-1][0], seen[-1][1])
    assert again["id"] != run["id"] and RunInputs.from_dict(again["inputs"]).nationwide


def test_a_search_saved_before_nationwide_stays_local():
    saved = {"service": "AI receptionist", "cities": ["Fresno, CA"], "zips": [], "buyer_kind": "trades",
             "extra_words": [], "next_step": "a demo", "count": 5}   # the shape every earlier run was saved in
    inputs = RunInputs.from_dict(saved)
    assert inputs.cities == ("Fresno, CA",) and not inputs.nationwide and not inputs.no_area
    assert not RunInputs.parse({**FORM, "where": "Fresno"}).nationwide   # no box ticked: Local, as before


def test_a_free_local_search_returns_leads_to_call_when_it_misses_the_email_target(tmp_path):
    first = Found(unsited(1, 2, 3, 4) + sited(2))
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}), ledger=AiLedger(tmp_path / "ai.db"),
                        limits=LIMITS, candidates=lambda inputs: first, fetcher_factory=SharedFetcher,
                        more_candidates=lambda inputs, n, only: Found())
    store = OutreachStore(tmp_path / "o.db")
    local = RunInputs.parse({**FORM, "where": "Fresno, CA", "count": "5"})
    assert not local.no_area
    run_id = store.create_run("alice", local)
    runs.execute("alice", run_id, store=store, deps=deps)
    run = store.run("alice", run_id)
    assert run["status"] == "done"
    assert run["message"].startswith("Only 0 of 5 businesses ready to email found, plus 4 to call: the search stopped "
                                     "because the map has no more businesses of this kind in your area (source exhausted).")
    to_call = [p for p in store.prospects("alice", run_id) if not p["contact_email"] and (p.get("details") or {}).get("phones")]
    assert len(to_call) == 4


def test_an_empty_nationwide_run_does_not_talk_about_places(tmp_path):
    store, run = free_run(tmp_path, [], count=3)
    assert run["message"] == ("Solwise's business list has no businesses of this kind. Try another kind of buyer under "
                              "Search options.")

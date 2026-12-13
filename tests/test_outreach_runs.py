"""Outreach (2026-11-21): a run in demo mode (fixture candidates and pages), counts, budget and restarts."""

from __future__ import annotations

import pytest

from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.outreach import runs
from gambit.outreach.buyers import RunInputs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.sources import Candidate, fixture_candidates, fixture_fetcher
from gambit.outreach.store import OutreachStore

LIMITS = Limits(user_daily_micro=10_000_000, user_total_micro=10_000_000, user_credits=100, app_daily_micro=10_000_000,
                app_monthly_micro=10_000_000)
SENDER = dict(business_name="Clear View Windows", sender_name="Sam Lee", postal_address="1 Main Street, Fresno, CA 93721",
              reply_to="", alternatives={}, facts=[{"id": "S1", "text": "We clean windows for 40 office buildings.", "approved": True}])


def make_inputs(count=5, cities=("Fresno", "Clovis")):
    return RunInputs("commercial window cleaning", cities, (), "property_managers", (), "a short call next week", count)


@pytest.fixture
def env(tmp_path):
    store = OutreachStore(tmp_path / "o.db")
    store.save_sender("alice", **SENDER)
    config = OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"})
    deps = runs.RunDeps(config=config, ledger=AiLedger(tmp_path / "ai.db"), limits=LIMITS,
                        candidates=lambda inputs: fixture_candidates(config.fixtures_dir, inputs),
                        fetcher_factory=fixture_fetcher(config.fixtures_dir), writer=None)
    return store, deps


def start(store, deps, inputs):
    run = store.create_run("alice", inputs)
    runs.execute("alice", run, store=store, deps=deps)
    return run


def test_demo_run_drafts_with_evidence(env):
    store, deps = env
    run = start(store, deps, make_inputs())
    r = store.run("alice", run)
    assert r["status"] == "done" and r["found"] == 8
    drafts = store.drafts("alice", run)
    assert {d["organization"] for d in drafts} == {"Valley Oak Property Group", "Tulare Street Plaza Management",
                                                  "Rivergate Property Services"}
    assert all(d["status"] == "proposed" and d["evidence"] and d["problems"] == [] for d in drafts)
    assert r["drafted"] == 3 and r["qualified"] == 3 and r["held"] == 3 and r["skipped"] == 2


def test_count_limits_drafts(env):
    store, deps = env
    run = start(store, deps, make_inputs(count=1))
    assert len(store.drafts("alice", run)) == 1 and store.run("alice", run)["drafted"] == 1


def test_count_25_cap():
    with pytest.raises(ValueError):
        RunInputs.parse({"service": "x", "cities": "Fresno", "buyer_kind": "retail", "next_step": "a call", "count": "26"})


def test_held_and_skipped_have_reasons(env):
    store, deps = env
    run = start(store, deps, make_inputs())
    others = [p for p in store.prospects("alice", run) if p["decision"] != "qualified"]
    assert others and all(p["reason"] for p in others)


def test_second_run_skips_known_contacts(env):
    store, deps = env
    start(store, deps, make_inputs())
    run2 = start(store, deps, make_inputs())
    assert store.drafts("alice", run2) == []


class PaidWriter:
    def __init__(self):
        self.calls = 0

    def write(self, packet, repair_notes=None, previous=None):
        from gambit.outreach.drafting import offline_write
        self.calls += 1
        return offline_write(packet), 1000, 300


def test_paid_writer_uses_ledger_and_budget_stops_run(env, tmp_path):
    store, deps = env
    cfg = OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo", "OPENAI_API_KEY": "k", "GAMBIT_OUTREACH_OPENAI_MODEL": "m",
                                   "GAMBIT_OUTREACH_PRICE_INPUT_USD_PER_MTOK": "1000", "GAMBIT_OUTREACH_PRICE_OUTPUT_USD_PER_MTOK": "1000",
                                   "GAMBIT_OUTREACH_RUN_MAX_USD": "4"})
    writer = PaidWriter()
    deps = runs.RunDeps(config=cfg, ledger=deps.ledger, limits=LIMITS, candidates=deps.candidates,
                        fetcher_factory=deps.fetcher_factory, writer=writer)
    run = start(store, deps, make_inputs())
    r = store.run("alice", run)
    assert writer.calls == 1 and r["status"] == "stopped" and "budget" in r["message"].lower()
    assert deps.ledger.usage_for("alice").spent_total_micro > 0


def test_interrupted_run_marked_on_start(env):
    store, _ = env
    run = store.create_run("alice", make_inputs())
    runs.recover(store)
    assert store.run("alice", run)["status"] == "interrupted"


def test_run_without_sender_finds_leads_and_drafts_nothing(env):
    """2026-12-13 (Leads first run): searching needs no sender details; emails wait until the user adds them."""
    store, deps = env
    run = store.create_run("bob", make_inputs())
    runs.execute("bob", run, store=store, deps=deps)
    assert store.run("bob", run)["status"] == "done" and store.prospects("bob", run)
    assert store.drafts("bob", run) == []


def test_unreadable_site_is_skipped_not_fatal(env):
    store, deps = env
    deps.candidates = lambda inputs: [Candidate("Ghost Co", "fixture://ghost.example/", "fixture")]
    run = start(store, deps, make_inputs())
    r = store.run("alice", run)
    assert r["status"] == "done" and r["found"] == 1 and r["skipped"] == 1


def test_osm_candidates_keep_listings_without_websites_too():
    import io
    import json as _json

    from gambit.discovery.overpass import Area
    from gambit.outreach.sources import osm_candidates

    class Geo:
        def candidates_for(self, text):
            return [type("C", (), {"area": Area("f", "Fresno", 36.6, -119.9, 36.9, -119.6)})()]

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    elements = {"elements": [
        {"type": "node", "id": 1, "lat": 36.7, "lon": -119.8, "tags": {"name": "Valley Oak", "office": "property_management",
                                                                         "website": "https://valleyoak.example"}},
        {"type": "node", "id": 2, "lat": 36.7, "lon": -119.8, "tags": {"name": "No Site PM", "office": "property_management"}}]}
    found = osm_candidates(make_inputs(cities=("Fresno",)), geocoder=Geo(),
                           opener=lambda req, timeout=None: Resp(_json.dumps(elements).encode()))
    # 2026-11-25 (owner): a business with no website is a lead, not noise; listings with a website come first
    assert [(c.name, c.website, c.source) for c in found] == [("Valley Oak", "https://valleyoak.example", "openstreetmap"),
                                                              ("No Site PM", "", "openstreetmap")]


def test_empty_run_explains_why(env):
    store, deps = env
    deps.candidates = lambda inputs: []
    deps.empty_message = "Live search isn't set up on this server yet."
    run = start(store, deps, make_inputs())
    r = store.run("alice", run)
    assert r["status"] == "done" and r["message"] == "Live search isn't set up on this server yet."
    deps.empty_message = None
    run2 = start(store, deps, make_inputs())
    assert "No businesses were found" in store.run("alice", run2)["message"]


def test_crash_before_the_main_loop_still_ends_the_run(env):
    """2026-12-07 audit: an error before the run's own try (here the area lookup) used to leave the run 'running'
    forever, so every later Find said a run was already in progress until the server restarted."""
    store, deps = env

    def broken_area(inputs):
        raise RuntimeError("geocoder down")

    deps.area_factory = broken_area
    run = store.create_run("alice", make_inputs())
    runs.execute("alice", run, store=store, deps=deps)   # never raises into the thread
    r = store.run("alice", run)
    assert r["status"] == "failed" and "went wrong" in r["message"]
    assert store.create_run("alice", make_inputs()) != run   # the owner can start again


def test_crash_while_saving_the_result_still_ends_the_run(env, monkeypatch):
    store, deps = env
    real = store.update_run
    calls = {"n": 0}

    def flaky(owner, run_id, **fields):
        if fields.get("status") == "done" and calls["n"] == 0:   # the final save fails once (e.g. database is locked)
            calls["n"] += 1
            raise RuntimeError("database is locked")
        return real(owner, run_id, **fields)

    monkeypatch.setattr(store, "update_run", flaky)
    run = store.create_run("alice", make_inputs())
    runs.execute("alice", run, store=store, deps=deps)
    assert store.run("alice", run)["status"] == "failed"

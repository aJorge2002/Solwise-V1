"""Free searches by default (2026-12-13, owner).

Find buyers and Run again use no paid provider, even on a server with paid keys: the map and each business's own website
only. The count asked for is businesses ready to email, said on the form before the search; businesses to call are
listed apart. Paid AI research is a separate choice with the most it may spend, and Run again never repeats it."""

from __future__ import annotations

from dataclasses import replace

import pytest
from test_leads_map_paging import LIMITS
from test_nationwide_search import FORM, SharedFetcher, places, sited, started, unsited  # noqa: F401  (places: fixture)
from test_outreach_web import OutEnv, text

from gambit.insights.ledger import AiLedger
from gambit.outreach import runs
from gambit.outreach.buyers import RunInputs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.sources import Found
from gambit.outreach.store import OutreachStore


class Forbidden:
    """A paid provider that must not be used: any call fails the test."""

    def __init__(self, name):
        self.name, self.calls = name, 0

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)

        def call(*args, **kwargs):
            self.calls += 1
            raise AssertionError(f"{self.name}.{attr} was called on a free search")
        return call


def paid_deps(tmp_path, pool):
    first = Found(pool)
    paid = {n: Forbidden(n) for n in runs.PAID_PARTS}
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}), ledger=AiLedger(tmp_path / "ai.db"),
                        limits=LIMITS, candidates=lambda inputs: first, fetcher_factory=SharedFetcher,
                        more_candidates=lambda inputs, n, only: Found(), **paid)
    return deps, paid


def nationwide(count):
    return RunInputs.parse({**FORM, "scope": "nationwide", "count": str(count)})


def test_a_search_with_paid_keys_set_up_still_uses_no_paid_provider(tmp_path):
    deps, paid = paid_deps(tmp_path, unsited(1, 2) + sited(2))
    assert not runs.free_path(deps) and runs.offers_research(deps)   # the server could pay
    store = OutreachStore(tmp_path / "o.db")
    run_id = store.create_run("alice", nationwide(3))
    runs.execute("alice", run_id, store=store, deps=runs.for_search(deps, nationwide(3)))   # as Find buyers starts it
    run = store.run("alice", run_id)
    assert all(p.calls == 0 for p in paid.values()) and run["cost_micro"] == 0
    # the screenshot case: 3 asked, 1 ready to email and 2 to call, and why it stopped
    assert run["message"] == ("Only 1 of 3 businesses ready to email found, plus 2 to call: the search stopped because "
                              "the business list has no more businesses of this kind (source exhausted). Nationwide "
                              "covers only the states listed beside it. Ready to email: 0 named contacts and 1 business "
                              "inbox.")


def test_paid_research_needs_its_own_choice_and_a_budget():
    assert RunInputs.parse({**FORM, "where": "Fresno"}).research_budget == 0
    assert RunInputs.parse({**FORM, "where": "Fresno", "research": "1", "budget": "2"}).research_budget == 2_000_000
    for bad in ("", "0", "7", "x"):
        with pytest.raises(ValueError, match="how much paid research may spend"):
            RunInputs.parse({**FORM, "where": "Fresno", "research": "1", "budget": bad})
    saved = RunInputs.parse({**FORM, "where": "Fresno", "research": "1", "budget": "2"}).as_dict()
    assert RunInputs.from_dict(saved).research_budget == 2_000_000
    assert "research_budget" not in RunInputs.parse({**FORM, "where": "Fresno"}).as_dict()   # free: the old shape


def test_a_paid_search_keeps_its_providers_and_never_spends_past_its_budget(tmp_path):
    deps, _ = paid_deps(tmp_path, [])
    paid = runs.for_search(deps, replace(nationwide(3), research_budget=1_000_000))
    assert paid.researcher is deps.researcher and paid.research_budget == 1_000_000
    assert runs._Meter("alice", paid, leads=20).cap == 1_000_000   # 20 leads would allow $6; the user approved $1
    free = runs.for_search(deps, nationwide(3))
    assert all(getattr(free, n) is None for n in runs.PAID_PARTS)


def test_run_again_is_free_even_after_a_paid_search(tmp_path, places, monkeypatch):
    alice, store, run, seen = started(tmp_path, places, monkeypatch,
                                      {**FORM, "where": "Fresno", "research": "1", "budget": "2"})
    assert RunInputs.from_dict(run["inputs"]).research_budget == 2_000_000
    store.update_run(seen[-1][0], run["id"], status="done")
    alice.post(f"/work/outreach/runs/{run['id']}/again", data={"csrf": OutEnv.csrf(alice)})
    again = store.run(seen[-1][0], seen[-1][1])
    assert again["id"] != run["id"] and RunInputs.from_dict(again["inputs"]).research_budget == 0


def test_the_form_says_the_count_is_businesses_ready_to_email_before_the_search(tmp_path):
    html = text(OutEnv(tmp_path).signed_in("alice@example.com").get("/work/outreach"))
    head = html.split("Search options")[0]   # visible, not folded away
    assert "How many businesses ready to email?" in head and "Businesses you can only call are listed apart" in head
    assert "Searching is free" in head
    assert "Paid AI research" not in html   # this test server has no paid research, so it is not offered


def test_find_buyers_and_run_again_start_through_the_free_rule(tmp_path, places, monkeypatch):
    asked = []
    real = runs.for_search
    monkeypatch.setattr(runs, "for_search", lambda deps, inputs: asked.append(inputs.research_budget) or real(deps, inputs))
    alice, store, run, seen = started(tmp_path, places, monkeypatch, {**FORM, "where": "Fresno"})
    store.update_run(seen[-1][0], run["id"], status="done")
    alice.post(f"/work/outreach/runs/{run['id']}/again", data={"csrf": OutEnv.csrf(alice)})
    assert asked == [0, 0]


def test_an_ai_cost_is_shown_as_an_estimate(tmp_path, places, monkeypatch):
    alice, store, run, seen = started(tmp_path, places, monkeypatch, {**FORM, "where": "Fresno"})
    store.update_run(seen[-1][0], run["id"], status="done", cost_micro=250_000)
    html = text(alice.get(f"/work/outreach/runs/{run['id']}"))
    assert "AI cost about $0.25 (estimate)" in html and "not taken from a bill" in html

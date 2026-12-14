"""Writing to a free search's leads is free (2026-12-14, owner).

Write email, Approve and Write it again on a lead from a search with no paid research use the free writer, with no
paid phone or address lookup, even on a server with paid keys. A paid search keeps only what is left of the budget the
user approved for it, and what a lead action spends counts against that budget. Sourcing, suppression and the send
checks are unchanged, and approving a lead only writes the email: nothing is sent until Send."""

from __future__ import annotations

import pytest
from test_outreach_claude_client import ENV
from test_outreach_pro_web import BRIEF, add_lead, owner_of, paid_search
from test_outreach_web import OutEnv, setup_run, text

from gambit.insights.ledger import AiLedger
from gambit.outreach import runs
from gambit.outreach.claude_client import ClaudeClient
from gambit.outreach.qualify import Decision, EvidenceItem

PAID = ("write", "structured", "search", "analyze_site", "assess", "find_details", "research")


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path, extra_env=dict(ENV))   # Claude set up: the server could pay


@pytest.fixture
def paid_calls(monkeypatch):
    """Every paid Claude call is counted and fails; so is the paid lookup started after Approve."""
    calls: list[str] = []

    def forbid(name):
        def call(self, *args, **kwargs):
            calls.append(name)
            raise AssertionError(f"paid ClaudeClient.{name} was called")
        return call
    for name in PAID:
        monkeypatch.setattr(ClaudeClient, name, forbid(name))
    monkeypatch.setattr(runs, "fill_details_later", lambda *a, **k: calls.append("fill_details_later"))
    return calls


def bare(**parts):
    return runs.RunDeps(config=None, ledger=None, limits=None, candidates=None, fetcher_factory=None, **parts)


def held_inbox(store, owner, run_id, name="Info Plumbing", email="info@infoplumbing.example"):
    """A business inbox held for the user's approval, with no draft yet."""
    d = Decision(decision="held", reason="general inbox: approve to write", next_action="Approve and write",
                 contact_email=email, email_status="published", fit_score=8,
                 evidence=[EvidenceItem("R1", "signal", "https://infoplumbing.example/", "After hours, leave a message",
                                        "2026-12-14T00:00:00Z")])
    pid = store.add_prospect(owner, run_id, name, "infoplumbing.example", "https://infoplumbing.example/", "openstreetmap", d)
    store.set_prospect_details(owner, pid, '{"lead": true, "phones": [], "brief": {}}')
    return pid


def drafts_for(store, owner, run_id, pid):
    return [d for d in store.drafts(owner, run_id) if d["prospect_id"] == pid]


def test_write_approve_and_write_again_on_a_free_search_make_no_paid_call(env, tmp_path, paid_calls):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    ledger = AiLedger(tmp_path / "ai.db")
    before = ledger.latest_request()
    # Approve: a held business inbox
    inbox = held_inbox(store, owner, run_id)
    client.post(f"/work/outreach/prospects/{inbox}/approve", data={"csrf": csrf})
    assert store.prospect(owner, inbox)["decision"] == "approved" and len(drafts_for(store, owner, run_id, inbox)) == 1
    # Write email (a qualified lead with no draft yet)
    qualified = held_inbox(store, owner, run_id, name="Gamma Drains", email="hello@gammadrains.example")
    store.set_prospect_decision(owner, qualified, "qualified")
    client.post(f"/work/outreach/prospects/{qualified}/approve", data={"csrf": csrf})
    assert len(drafts_for(store, owner, run_id, qualified)) == 1
    # Write it again, with an instruction the free writer cannot follow
    pid, did = add_lead(store, owner, run_id, name="Altec Roofing", email="office@altec.example")
    page = client.post(f"/work/outreach/drafts/{did}/rewrite", data={"csrf": csrf, "instruction": "shorter"},
                       follow_redirects=True)
    assert "Written again by the free writer" in text(page) and "cannot follow an instruction" in text(page)
    rewritten = store.draft(owner, did)
    assert rewritten["status"] in ("proposed", "held") and rewritten["instruction"] == "shorter"
    assert paid_calls == []                                 # no paid writer, no paid lookup
    assert ledger.latest_request() == before                # no new paid ledger entry
    assert store.run(owner, run_id)["cost_micro"] == 0
    assert not any(d["status"] in ("sent", "submitting") for d in store.drafts(owner, run_id))   # approval is not sending


def test_suppressed_inbox_on_a_free_search_is_still_refused(env, paid_calls):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid = held_inbox(store, owner, run_id)
    store.suppress(owner, "info@infoplumbing.example", "unsubscribed") if hasattr(store, "suppress") else pytest.skip()
    page = client.post(f"/work/outreach/prospects/{pid}/approve", data={"csrf": csrf}, follow_redirects=True)
    assert "unsubscribed" in text(page) and drafts_for(store, owner, run_id, pid) == [] and paid_calls == []


def test_a_paid_search_spends_only_what_is_left_of_its_approved_budget(env, monkeypatch):
    written = []

    def fake_write(self, packet, repair_notes=None, previous=None, instruction=""):
        written.append(instruction)
        body = ("Mike, one of your Yelp reviewers wrote that they called three times and never got a call back. "
                "We answer calls for trades like yours, so nobody reaches voicemail during the busy season again. "
                "Would a short call next week work for you?")
        return {"subject": "Calls for Altec Roofing", "body": body, "facts_used": ["R1"],
                "call_opener": "Hi Mike, this is Sam.", "text_message": "Hi Mike, Sam here."}, 900, 300
    monkeypatch.setattr(ClaudeClient, "write", fake_write)
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, email="office@altec.example")
    paid_search(store, run_id, budget=1_000_000)
    store.update_run(owner, run_id, cost_micro=400_000)       # $0.40 of the $1 approved already spent
    assert runs.for_run(bare(), store.run(owner, run_id)).research_budget == 600_000
    client.post(f"/work/outreach/drafts/{did}/rewrite", data={"csrf": csrf, "instruction": "mention the reviews"})
    after = store.run(owner, run_id)["cost_micro"]
    assert written == ["mention the reviews"] and 400_000 < after <= 1_000_000   # the paid write counted on this search
    # the approved budget used up: the next Write it again is free, and says so
    store.update_run(owner, run_id, cost_micro=1_000_000)
    page = client.post(f"/work/outreach/drafts/{did}/rewrite", data={"csrf": csrf, "instruction": "shorter"},
                       follow_redirects=True)
    assert written == ["mention the reviews"] and "Written again by the free writer" in text(page)
    assert store.run(owner, run_id)["cost_micro"] == 1_000_000


def test_a_search_saved_before_the_paid_choice_writes_for_free():
    old = {"inputs": {"service": "AI receptionist", "cities": ["Fresno, CA"], "zips": [], "buyer_kind": "trades",
                      "extra_words": [], "next_step": "a demo", "count": 5}, "cost_micro": 250_000}
    deps = runs.for_run(bare(writer=object(), researcher=object()), old)
    assert all(getattr(deps, n) is None for n in runs.PAID_PARTS) and deps.research_budget == 0
    assert BRIEF["signals"]   # the shared lead fixture still carries its sourced evidence


# ---------------------------------------------------------------- one paid budget, shared (2026-12-14, owner)

def test_the_store_never_lets_parallel_reservations_pass_the_budget(tmp_path):
    import threading

    from gambit.outreach.store import OutreachStore
    store = OutreachStore(tmp_path / "o.db")
    run_id = store.create_run("alice", RunInputsForTest.paid())
    won, start = [], threading.Barrier(20)

    def take():
        start.wait()
        won.append(store.reserve_run_spend("alice", run_id, 300_000, 1_000_000))
    threads = [threading.Thread(target=take) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert won.count(True) == 3 and store.run("alice", run_id)["cost_micro"] == 900_000


def test_two_simultaneous_actions_cannot_spend_the_same_remaining_budget(tmp_path):
    import threading

    from test_leads_map_paging import LIMITS

    from gambit.outreach.config import OutreachConfig
    from gambit.outreach.store import OutreachStore
    store = OutreachStore(tmp_path / "o.db")
    run_id = store.create_run("alice", RunInputsForTest.paid())
    deps = runs.RunDeps(config=OutreachConfig.from_env(ENV), ledger=AiLedger(tmp_path / "ai.db"), limits=LIMITS,
                        candidates=None, fetcher_factory=None, writer=object())
    worst = deps.config.openai.route(runs.PURPOSE_WRITE)[1].cost_micro(3000, 2000)
    budget = worst + worst // 2                       # room for one call's worst case, not two
    store.update_run("alice", run_id, cost_micro=0)
    run = {"id": run_id, "inputs": {**RunInputsForTest.paid().as_dict(), "research_budget": budget}, "cost_micro": 0}
    calls, inside, results = [], threading.Event(), []

    def provider():                                   # a slow mocked provider: the second action starts meanwhile
        calls.append(1)
        inside.set()
        threading.Event().wait(0.3)
        return {"ok": True}, 1000, 500

    def act():
        meter = runs.run_meter("alice", runs.for_run(deps, run), store, run)
        try:
            results.append(meter.call(runs.PURPOSE_WRITE, 3000, 2000, provider))
        except runs.BudgetStop as stop:
            results.append(str(stop))
    first = threading.Thread(target=act)
    first.start()
    inside.wait(2)
    second = threading.Thread(target=act)
    second.start()
    first.join()
    second.join()
    assert len(calls) == 1                            # the provider was called once
    assert any("used up" in str(r) for r in results)
    assert 0 < store.run("alice", run_id)["cost_micro"] <= budget


def test_bulk_write_them_again_stops_at_the_approved_budget(env, monkeypatch):
    from test_leads_pipeline import a_run
    written = []

    def fake_write(self, packet, repair_notes=None, previous=None, instruction=""):
        written.append(instruction)
        body = ("Mike, one of your Yelp reviewers wrote that they called three times and never got a call back. "
                "We answer calls for trades like yours, so nobody reaches voicemail during the busy season again. "
                "Would a short call next week work for you?")
        return {"subject": "Calls for you", "body": body, "facts_used": ["R1"], "call_opener": "Hi, Sam here.",
                "text_message": "Hi, Sam here."}, 0, 0   # no usage reported: charged its worst case
    monkeypatch.setattr(ClaudeClient, "write", fake_write)
    client, csrf, run_id, owner, store, made = a_run(env, n=3)
    reserved = []
    real = store.reserve_run_spend
    monkeypatch.setattr(type(store), "reserve_run_spend",
                        lambda self, *a: reserved.append(a[2]) or real(*a))
    paid_search(store, run_id, budget=10_000_000)     # a probe: learn one write's worst case
    client.post(f"/work/outreach/drafts/{made[0][1]}/rewrite", data={"csrf": csrf, "instruction": "probe"})
    worst = reserved[0]
    budget = store.run(owner, run_id)["cost_micro"] + worst + worst // 2   # room for exactly one more write
    paid_search(store, run_id, budget=budget)
    written.clear()
    client.post(f"/work/outreach/runs/{run_id}/bulk",
                data={"csrf": csrf, "op": "rewrite", "instruction": "shorter", "draft": [d for _, d in made]})
    assert written.count("shorter") == 1 and store.run(owner, run_id)["cost_micro"] <= budget


class RunInputsForTest:
    @staticmethod
    def paid():
        from gambit.outreach.buyers import RunInputs
        return RunInputs.parse({"service": "AI receptionist", "buyer_kind": "trades", "next_step": "a demo",
                                "count": "3", "where": "Fresno", "research": "1", "budget": "1"})

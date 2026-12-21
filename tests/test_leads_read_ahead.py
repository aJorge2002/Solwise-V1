"""Reading several businesses' websites at once (2026-12-21). A free search read one site at a time: 18 in 70 seconds on
the live server. It now reads a few different sites side by side; results, their order and the stop are unchanged."""

from __future__ import annotations

import threading
import time

import pytest
from test_leads_map_paging import LIMITS

from gambit.insights.ledger import AiLedger
from gambit.outreach import runs
from gambit.outreach.buyers import RunInputs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.sources import Candidate, Found
from gambit.outreach.store import OutreachStore
from gambit.research.safe_fetch import FetchBlocked, FetchedPage


class Web:
    """Sites that take a moment; remembers how many were being read at once."""

    def __init__(self, delay=0.05, blocked=()):
        self.delay, self.blocked, self.now, self.most, self.read = delay, blocked, 0, 0, []
        self.lock = threading.Lock()

    def __call__(self, start):
        web = self

        class Site:
            def same_site(self, url):
                return False

            def fetch_page(self, url):
                with web.lock:
                    web.now += 1
                    web.most = max(web.most, web.now)
                    web.read.append(url)
                time.sleep(web.delay)
                with web.lock:
                    web.now -= 1
                if any(b in url for b in web.blocked):
                    raise FetchBlocked("robots", "not allowed")
                host = url.split("/")[2]
                return FetchedPage(url=url, html=f"<h1>Shop {host}</h1><p>1 Main St, Fresno, CA 93721.</p><p>Contact "
                                                 f"<a href='mailto:owner@{host}'>owner@{host}</a></p>")
        return Site()


def search(tmp_path, web, ahead, count=25, sites=12):
    cands = Found([Candidate(f"Shop {n}", f"https://shop{n}.example/", "openstreetmap") for n in range(sites)])
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}), ledger=AiLedger(tmp_path / "ai.db"),
                        limits=LIMITS, candidates=lambda i: cands, fetcher_factory=web, read_ahead=ahead)
    store = OutreachStore(tmp_path / f"o{ahead}.db")
    inputs = RunInputs.parse({"service": "bookkeeping", "where": "Fresno", "buyer_kind": "trades", "next_step": "a call",
                              "count": str(count)})
    run_id = store.create_run("alice", inputs)
    runs.execute("alice", run_id, store=store, deps=deps)
    run = store.run("alice", run_id)
    return run, [(p["organization"], p["contact_email"], p["decision"]) for p in store.prospects("alice", run_id)]


def test_several_sites_are_read_at_once_with_the_same_results(tmp_path):
    one, many = Web(blocked=("shop3.",)), Web(blocked=("shop3.",))
    run1, rows1 = search(tmp_path, one, 0)
    run2, rows2 = search(tmp_path, many, 4)
    assert one.most == 1 and 2 <= many.most <= 4
    assert rows1 == rows2 and len(rows1) >= 11
    assert {k: run1[k] for k in ("found", "qualified", "held", "skipped", "message")} == \
           {k: run2[k] for k in ("found", "qualified", "held", "skipped", "message")}


def test_reading_ahead_stops_near_the_target(tmp_path):
    web = Web()
    run, _ = search(tmp_path, web, 4, count=1, sites=40)
    assert run["message"].startswith("1 of 1") and len(web.read) <= 5   # the one it needed and at most four ahead


def test_a_surprise_error_in_one_read_is_the_runs_error_not_a_hang(tmp_path):
    def broken(start):
        raise RuntimeError("boom")
    run, _ = search(tmp_path, broken, 4)
    assert run["status"] == "failed"


@pytest.mark.parametrize("local", ["ceo", "founder", "president"])
def test_a_decision_makers_inbox_is_not_a_general_inbox(local):
    from gambit.outreach.htmlparse import parse
    from gambit.outreach.qualify import qualify
    page = parse("https://a.example/", f"<h1>A Studio</h1><p>1 Main St, Fresno, CA 93721.</p><p>{local}@a.example</p>")
    inputs = RunInputs.parse({"service": "bookkeeping", "where": "Fresno", "buyer_kind": "trades", "next_step": "a call", "count": "1"})
    d = qualify("A Studio", "a.example", [page], inputs, "2026-12-21T00:00:00Z")
    assert d.decision == "qualified" and d.contact_email == f"{local}@a.example"

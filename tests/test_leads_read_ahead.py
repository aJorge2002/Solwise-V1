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
from gambit.outreach.page_cache import PageCache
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


def search(tmp_path, web, ahead, count=25, sites=12, pages=None, name=""):
    cands = Found([Candidate(f"Shop {n}", f"https://shop{n}.example/", "openstreetmap") for n in range(sites)])
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}), ledger=AiLedger(tmp_path / "ai.db"),
                        limits=LIMITS, candidates=lambda i: cands, fetcher_factory=web, read_ahead=ahead, pages=pages)
    store = OutreachStore(tmp_path / f"o{ahead}{name}.db")
    inputs = RunInputs.parse({"service": "bookkeeping", "where": "Fresno", "buyer_kind": "retail", "next_step": "a call",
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
    assert sorted(rows1) == sorted(rows2) and len(rows1) >= 11   # the first site to answer is judged first
    assert {k: run1[k] for k in ("found", "qualified", "held", "skipped", "message")} == \
           {k: run2[k] for k in ("found", "qualified", "held", "skipped", "message")}


def test_reading_ahead_stops_near_the_target(tmp_path):
    web = Web()
    run, _ = search(tmp_path, web, 4, count=1, sites=40)
    assert run["message"].startswith("1 of 1") and len(web.read) <= 8   # the one it needed and the few under way


def test_a_surprise_error_in_one_read_is_the_runs_error_not_a_hang(tmp_path):
    def broken(start):
        raise RuntimeError("boom")
    run, _ = search(tmp_path, broken, 4)
    assert run["status"] == "failed"


def test_one_slow_site_does_not_hold_up_the_others(tmp_path):
    class OneSlow(Web):
        def __call__(self, start):
            site = super().__call__(start)
            if "shop0." in start:
                quick = site.fetch_page
                site.fetch_page = lambda url: (time.sleep(2), quick(url))[1]
            return site
    began = time.monotonic()
    run, rows = search(tmp_path, OneSlow(delay=0.01), 4, count=5)
    assert run["message"].startswith("5 of 5") and time.monotonic() - began < 1.5
    assert "Shop 0" not in [r[0] for r in rows]


def test_a_site_read_this_week_is_not_read_again(tmp_path):
    clock = [1_000_000.0]
    pages = PageCache(tmp_path / "pages.db", clock=lambda: clock[0])
    web = Web(blocked=("shop3.",))
    _, rows1 = search(tmp_path, web, 4, pages=pages)
    first = len(web.read)
    _, rows2 = search(tmp_path, web, 4, pages=pages, name="again")
    assert sorted(rows1) == sorted(rows2)
    assert web.read[first:] == ["https://shop3.example/"]   # a site that would not open is tried again
    clock[0] += 8 * 86_400
    search(tmp_path, web, 4, pages=pages, name="later")
    assert len(web.read) >= 2 * first


def test_saved_pages_are_public_page_text_only_and_bounded(tmp_path):
    pages = PageCache(tmp_path / "pages.db", max_sites=3)
    for n in range(5):
        pages.put(f"https://s{n}.example/", [FetchedPage(url=f"https://s{n}.example/", html="<p>é</p>")])
    assert pages.count() == 3 and pages.get("https://s0.example/") is None
    assert pages.get("https://s4.example/")[0].html == "<p>é</p>"


def test_warming_reads_a_buyer_type_once(tmp_path):
    from gambit.outreach.warm import warm
    web, pages = Web(), PageCache(tmp_path / "pages.db")
    cands = [Candidate(f"Shop {n}", f"https://shop{n}.example/", "openstreetmap") for n in range(6)]
    assert warm(cands, fetcher_factory=web, pages=pages, workers=3) == {"read": 6, "saved_already": 0, "could_not_read": 0}
    assert warm(cands, fetcher_factory=web, pages=pages, workers=3)["saved_already"] == 6 and len(web.read) == 6


@pytest.mark.parametrize("local", ["ceo", "founder", "president"])
def test_a_decision_makers_inbox_is_not_a_general_inbox(local):
    from gambit.outreach.htmlparse import parse
    from gambit.outreach.qualify import qualify
    page = parse("https://a.example/", f"<h1>A Studio</h1><p>1 Main St, Fresno, CA 93721.</p><p>{local}@a.example</p>")
    inputs = RunInputs.parse({"service": "bookkeeping", "where": "Fresno", "buyer_kind": "retail", "next_step": "a call", "count": "1"})
    d = qualify("A Studio", "a.example", [page], inputs, "2026-12-21T00:00:00Z")
    assert d.decision == "qualified" and d.contact_email == f"{local}@a.example"


def test_the_page_cache_is_left_out_of_backups(tmp_path):
    import tarfile

    from gambit.backup import create_backup
    data = tmp_path / "data"
    PageCache(data / "outreach_pages.db").put("https://a.example/", [FetchedPage(url="https://a.example/", html="x")])
    OutreachStore(data / "outreach.db")
    with tarfile.open(create_backup(data, tmp_path / "out")) as tar:
        assert tar.getnames() == ["outreach.db"]


def test_searches_running_at_once_share_one_limit_on_sites_being_read(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "READING", threading.BoundedSemaphore(5))
    web, results = Web(), {}
    each = [threading.Thread(target=lambda n=n: results.update({n: search(tmp_path / str(n), web, 4)[1]})) for n in range(3)]
    for n in range(3):
        (tmp_path / str(n)).mkdir()
    for t in each:
        t.start()
    for t in each:
        t.join(30)
    assert web.most <= 5 and [len(results[n]) for n in range(3)] == [12, 12, 12]

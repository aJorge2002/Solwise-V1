"""What a partial, odd or hostile answer may do (security review 1, 2026-12-23). A source that answers badly must never close what is
open, stop the others, or leave a value that breaks a page."""

import sqlite3
import threading
import time

import pytest

from gambit.opportunities import awards, degrees, profile, query, search, sources, sync, tagging
from gambit.opportunities.catalog import SHAPE, Catalog, CatalogMissing, CatalogUnreadable, status_on
from tests.opportunity_fixtures import BOARDS, FakeHttp, build, gh_job, grant, smart_job

DAY1, DAY2, DAY3 = "2026-12-23", "2026-12-24", "2026-12-25"
GH = (("greenhouse", "westbridge", "Westbridge Test Bio"),)
SM = (("smartrecruiters", "TestLab", "Test Lab"),)


def science(n, title=None, body="<p>Lead genomics work each day.</p><p>Genomics experiments.</p>", **kw):
    return gh_job(n, title or f"Scientist {n}", f"{body}<p>Project number {n} is about protein {n} and gene {n}.</p>", **kw)


def go(cat, http, day, boards=GH, only="boards"):
    return sync.run(cat, http, today=day, boards=boards, only=only)


def open_ids(cat, day):
    return {o["external_id"] for o in cat.all() if status_on(o, day) != "closed"}


@pytest.fixture
def board(tmp_path):
    http = FakeHttp()
    http.greenhouse = {"jobs": [science(n) for n in range(1, 13)]}
    cat = Catalog(tmp_path / "o.db")
    assert go(cat, http, DAY1)[0].ok and len(open_ids(cat, DAY1)) == 12
    return cat, http


# ---- 1. a partial or changed answer closes nothing

def test_a_posting_we_cannot_read_today_is_still_listed(board):
    cat, http = board
    http.greenhouse["jobs"][0]["absolute_url"] = "javascript:alert(1)"
    report = go(cat, http, DAY2)[0]
    assert report.ok and report.bad == 1 and "1" in open_ids(cat, DAY2)
    assert next(o for o in cat.all() if o["external_id"] == "1")["last_seen"] == DAY2


def test_a_renamed_field_fails_the_board_and_closes_nothing(board):
    cat, http = board
    for j in http.greenhouse["jobs"]:
        j["job_title"] = j.pop("title")
    report = go(cat, http, DAY2)[0]
    assert not report.ok and "could not be read" in report.message and len(open_ids(cat, DAY2)) == 12
    http.greenhouse = {"jobs": [{"identifier": 1}]}
    assert not go(cat, http, DAY3)[0].ok and len(open_ids(cat, DAY3)) == 12


def test_most_postings_gone_at_once_waits_for_a_second_day(board):
    cat, http = board
    http.greenhouse["jobs"] = http.greenhouse["jobs"][:4]
    first = go(cat, http, DAY2)[0]
    assert not first.ok and "second day" in first.message and len(open_ids(cat, DAY2)) == 12
    assert not go(cat, http, DAY2)[0].ok            # the same day again proves nothing
    assert go(cat, http, DAY3)[0].ok and len(open_ids(cat, DAY3)) == 4


def test_one_or_two_filled_jobs_close_the_same_day(board):
    cat, http = board
    http.greenhouse["jobs"] = http.greenhouse["jobs"][2:]
    assert go(cat, http, DAY2)[0].ok and open_ids(cat, DAY2) == {str(n) for n in range(3, 13)}


def test_a_job_that_stopped_being_science_is_not_called_taken_down(board):
    from gambit.web import discover_view as view
    cat, http = board
    http.greenhouse["jobs"][0]["title"] = "Account Manager"
    assert go(cat, http, DAY2)[0].ok
    gone = next(o for o in cat.all() if o["external_id"] == "1")
    assert status_on(gone, DAY2) == "closed" and "no longer lists it" not in view.closed_words(gone, DAY2) and "changed" in view.closed_words(gone, DAY2)


class ShortGrants(FakeHttp):
    """Grants.gov says how many notices there are, then stops early."""
    says = 8
    empty_scope = None

    def __call__(self, url, body=None):
        if url.endswith("search2") and self.empty_scope and self.empty_scope in str(body):
            return {"errorcode": 0, "data": {"hitCount": 0, "oppHits": []}}
        answer = super().__call__(url, body)
        if url.endswith("search2"):
            answer["data"]["hitCount"] = self.says
        return answer


def test_a_short_grants_list_is_a_failure_and_closes_nothing(tmp_path):
    cat = Catalog(tmp_path / "o.db")
    assert go(cat, FakeHttp(), DAY1, only="grants_gov")[0].ok
    http = ShortGrants()
    http.grants = http.grants[:1]
    report = go(cat, http, DAY2, only="grants_gov")[0]
    assert not report.ok and "part of the list" in report.message and len(open_ids(cat, DAY2)) == 4


def test_one_empty_grants_list_of_three_is_a_failure(tmp_path):
    cat = Catalog(tmp_path / "o.db")
    assert go(cat, FakeHttp(), DAY1, only="grants_gov")[0].ok
    http = ShortGrants()
    http.says, http.empty_scope = 4, "'NSF'"
    assert not go(cat, http, DAY2, only="grants_gov")[0].ok and len(open_ids(cat, DAY2)) == 4


def test_a_notice_whose_page_fails_still_gets_the_lists_new_date(tmp_path):
    http = FakeHttp()
    http.grants = [grant(n, f"Genomics Program {n}", "<p>Genomics research.</p>", close="03/05/2027") for n in (1, 2, 3)]
    cat = Catalog(tmp_path / "o.db")
    go(cat, http, DAY1, only="grants_gov")
    http.grants[0][0]["closeDate"] = "04/09/2027"
    http.grants[0][1].pop("synopsis")
    report = go(cat, http, DAY2, only="grants_gov")[0]
    moved = next(o for o in cat.all() if o["external_id"] == "1")
    assert report.bad == 1 and moved["deadline"] == "2027-04-09" and {r["field"] for r in cat.revisions(moved["id"])} == {"deadline"}


# ---- 2. no line can stop the reader

HOSTILE = ["• " * 40 + "Our team has a PhD or two.", "(" * 60_000, "* " * 5_000 + "PhD", "A" * 40_000, "Aa " * 12_000, "National Institute of " + "A" * 4_000 + "!", "National Institute of " + "Aa Bb, " * 1_500 + "!",
           "PhD or " * 4_000, "$1,000 - " * 4_000, "$" * 20_000, "1" * 30_000, "1,000," * 6_000, "3 years " * 4_000, "on-site role " * 3_000, "hybrid " * 5_000, "#LI-" * 8_000, "Master of " * 4_000, " " * 60_000 + "x", "a, " * 12_000, "MS/" * 9_000,
           "in Aa " * 9_000, "Bachelor of " * 5_000, "major Aa Bb " * 4_000, "sponsor work " * 4_000, "without a " * 6_000 + "x", "5 years (BS) " * 3_000, "5 years for candidates with a " * 1_500, "limited to recipients " * 3_000,
           "applications from " * 4_000, "nationals of " * 5_000, "only the Aa " * 5_000, "not eligible " * 5_000, "prefer " * 7_000, "ecosystem " * 5_000, "Swiss Francs monthly allowance of " * 2_000, "no a b c " * 5_000, "is a " * 9_000, "current award " * 5_000,
           "PhD (6+ years), " * 3_000, "Letters of intent due by " * 2_000, "currently studying in " * 3_000, "a b c-" * 8_000]


@pytest.mark.parametrize("text", HOSTILE, ids=lambda t: t[:12])
def test_a_hostile_line_is_read_quickly(text):
    began = time.perf_counter()
    rows = tagging.lines(f"<h3>Requirements</h3><p>{text}</p><h3>{text[:90]}</h3><li>{text}</li>", heads=True)
    tagging.read_posting(text[:300], rows)
    tagging.work_in(text[:300], rows), tagging.closing_in(rows, DAY1), tagging.term_hits(rows, blank=tagging.INSTITUTES)
    awards.find(text[:300], text[:4000], "National Institutes of Health"), awards.trains(text[:300]), sources.applicants_in(text[:8000]), degrees.subject_of(text[:4000], [text[:200]]), awards.by_person(text[:4000]), awards.closed_to(text[:300], text[:4000]), awards.first_step(text[:4000], tagging.days_in)
    profile.from_resume(f"{text}\n{text}", today=DAY1), query.read(text, frozenset({"Boston"})), degrees.read([text[:4000]], DAY1)
    assert time.perf_counter() - began < 12   # each took from seven seconds to for ever before; a busy computer needs room


def test_a_long_line_is_cut_into_parts_and_none_of_it_is_lost():
    rows = tagging.lines("<p>" + "word " * 1_500 + "Python</p>")
    assert max(len(t) for t, _ in rows) <= tagging.LONGEST_LINE and rows[-1][0].endswith("Python") and sum(t.count("word") for t, _ in rows) == 1_500


# ---- 3 and 4. one odd value or broken character

@pytest.mark.parametrize("change", [{"first_published": "0000-00-00"}, {"application_deadline": "2027-02-30"}, {"title": "Scientist \ud83e lab"}, {"title": "Scientist " + "x" * 2_000_000},
                                    {"location": {"name": "Boston\ud83e"}}, {"pay_input_ranges": [{"min_cents": 1e999, "max_cents": 1e999}]}, {"pay_input_ranges": [{"min_cents": "a", "max_cents": 5}]},
                                    {"departments": [{"name": "y" * 90_000}]}])
def test_an_odd_value_is_dropped_and_the_page_still_works(tmp_path, change):
    from gambit.web import discover_view as view
    http = FakeHttp()
    http.greenhouse = {"jobs": [science(1), science(2, **({} if "title" in change else {}))]}
    http.greenhouse["jobs"][1].update(change)
    cat = Catalog(tmp_path / "o.db")
    report = go(cat, http, DAY1)[0]
    assert report.ok and report.kept + report.bad == 2
    for o in cat.all():
        o["status"], o["fit"], o["unstated"] = status_on(o, DAY1), None, False
        assert len(o["title"]) <= 300 and len(str(o["facts"]["team"])) <= 200
        view.row(o, DAY1, frozenset(), ""), view.detail(o, DAY1, None, frozenset(), [], [], 0, [], None, "")


@pytest.mark.parametrize("pay", [{"min": "from 100k", "max": 5, "interval": "per-year-salary"}, {"min": 1, "max": float("inf"), "interval": "per-year-salary"}, {"min": 9e99, "max": 9e99, "interval": "per-year-salary"},
                                 {"min": 200000, "max": 100000, "interval": "per-year-salary"}, {"min": True, "max": [], "interval": "per-year-salary"}])
def test_pay_that_is_not_a_number_is_no_pay(tmp_path, pay):
    http = FakeHttp()
    http.lever[0]["salaryRange"] = pay
    cat = Catalog(tmp_path / "o.db")
    assert go(cat, http, DAY1, BOARDS[1:2])[0].ok
    assert [(o["pay_min"], o["pay_max"]) for o in cat.all()] == [(None, None)]


def test_a_date_that_does_not_exist_is_no_date(tmp_path):
    http = FakeHttp()
    http.grants = [grant(1, "Genomics Program", "<p>Genomics research.</p>", close="02/30/2027", who=("23",))]
    cat = Catalog(tmp_path / "o.db")
    go(cat, http, DAY1, only="grants_gov")
    assert [o["deadline"] for o in cat.all()] == [""]


def test_half_a_character_in_one_notice_does_not_lose_the_others(tmp_path):
    http = FakeHttp()
    http.grants[0][0]["title"] = http.grants[0][1]["opportunityTitle"] = "Genomics \ud83e Research"
    cat = Catalog(tmp_path / "o.db")
    report = go(cat, http, DAY1, only="grants_gov")[0]
    assert report.ok and report.kept == 4 and any(o["title"] == "Genomics ? Research" for o in cat.all())


def test_an_answer_cut_off_is_tried_again(monkeypatch):
    import http.client
    calls = []

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read1(self, n):
            calls.append(1)
            if len(calls) == 1:
                raise http.client.IncompleteRead(b"{")
            return b'{"a": 1}' if len(calls) == 2 else b""
    monkeypatch.setattr(sources.urllib.request.OpenerDirector, "open", lambda self, *a, **k: Answer())
    assert sources.get_json("https://api.lever.co/v0/x", sleep=lambda s: None) == {"a": 1}


def test_a_source_that_drips_is_given_up(monkeypatch):
    clock = iter(range(0, 100_000, 50))

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read1(self, n): return b" "
    monkeypatch.setattr(sources.urllib.request.OpenerDirector, "open", lambda self, *a, **k: Answer())
    monkeypatch.setattr(sources.time, "monotonic", lambda: next(clock))
    with pytest.raises(sources.SourceError, match="too long"):
        sources.get_json("https://api.lever.co/v0/x", sleep=lambda s: None)


# ---- 5. what an employer repeats is counted by job, not by posting

def test_one_job_in_three_places_keeps_its_own_text(tmp_path):
    http = FakeHttp()
    text = "<h3>Requirements</h3><ul><li>PhD in genomics required.</li><li>Python.</li><li>4+ years of experience.</li></ul>"
    http.greenhouse = {"jobs": [gh_job(n, "Scientist, Genomics", text, place) for n, place in ((1, "Boston, MA"), (2, "San Diego, CA"), (3, "Seattle, WA"))] + [science(4), science(5)]}
    cat = Catalog(tmp_path / "o.db")
    go(cat, http, DAY1)
    job = next(o for o in cat.all() if o["title"] == "Scientist, Genomics")
    assert "python" in {t["value"] for t in job["tags"]} and job["facts"]["years"]["least"] == 4 and "Python." in job["body"]


def test_the_last_posting_of_an_employer_keeps_its_own_text(tmp_path):
    same = "<p>We work with Python on physics every day at this laboratory.</p><p>Physics.</p>"
    http = FakeHttp()
    http.smart = [smart_job(n, f"Physicist {n}", "associate", text=same, needs=f"<p>Physics item {n}.</p>") for n in range(600, 606)]
    cat = Catalog(tmp_path / "o.db")
    go(cat, http, DAY1, SM)
    assert "python" not in {t["value"] for o in cat.all() for t in o["tags"]}       # said in every posting: the employer's words
    http.smart = http.smart[:1]
    go(cat, http, DAY2, SM), go(cat, http, DAY3, SM)
    left = next(o for o in cat.all() if o["external_id"] == "600")
    assert status_on(left, DAY3) == "open" and "python" in {t["value"] for t in left["tags"]}


def test_a_job_in_several_places_is_one_for_every_job_system(tmp_path):
    text = "<p>Run physics experiments with our detectors and write down what you see in each of them.</p><p>Physics.</p>"
    http = FakeHttp()
    http.smart = [smart_job(1, "Physicist", "associate", ("San Diego", "CA", "us"), text), smart_job(2, "Physicist", "associate", ("Boston", "MA", "us"), text), smart_job(3, "Physicist", "associate", ("Austin", "TX", "us"), "<p>Teach physics to schools all over Texas, from a van.</p><p>Physics.</p>", "<p>A driving licence.</p>")]
    cat = Catalog(tmp_path / "o.db")
    report = go(cat, http, DAY1, SM)[0]
    assert report.kept == 2 and {tuple(o["states"]) for o in cat.all()} == {("CA", "MA"), ("TX",)}
    calls = len(http.calls)
    http.smart = http.smart[1:]                                                      # San Diego is filled
    go(cat, http, DAY2, SM)
    now = next(o for o in cat.all() if "MA" in o["states"])
    assert now["external_id"] == "1" and now["states"] == ["MA"] and status_on(now, DAY2) == "open" and len(http.calls) == calls + 1    # the list, and no posting


# ---- 6. a job keeps its identity when its places change

def ashby(i, place, title="Scientist"):
    return {"id": i, "title": title, "department": "Lab", "employmentType": "FullTime", "location": place, "publishedAt": "2026-12-10T00:00:00.000+00:00", "isListed": True, "workplaceType": "OnSite",
            "jobUrl": f"https://jobs.ashbyhq.com/north/{i}", "descriptionHtml": "<h3>Requirements</h3><ul><li>BS in biology required</li><li>PCR and genomics each day in our own laboratory with friends</li></ul>"}


def test_a_saved_job_stays_the_same_when_a_place_is_added_or_filled(tmp_path):
    http, cat = FakeHttp(), Catalog(tmp_path / "o.db")
    north = BOARDS[2:]
    http.ashby = {"jobs": [ashby("bb-1", "Boston, MA")]}
    go(cat, http, DAY1, north)
    saved = cat.all()[0]["id"]
    http.ashby = {"jobs": [ashby("aa-9", "New York, NY"), ashby("bb-1", "Boston, MA")]}
    go(cat, http, DAY2, north)
    now = cat.get(saved)
    assert len(open_ids(cat, DAY2)) == 1 and status_on(now, DAY2) == "open" and set(now["states"]) == {"MA", "NY"}
    http.ashby = {"jobs": [ashby("aa-9", "New York, NY")]}     # the first place is filled
    go(cat, http, DAY3, north)
    now = cat.get(saved)
    assert len(open_ids(cat, DAY3)) == 1 and status_on(now, DAY3) == "open" and now["states"] == ["NY"] and now["url"].endswith("/aa-9")


def test_two_jobs_never_share_one_identity(tmp_path):
    http, cat = FakeHttp(), Catalog(tmp_path / "o.db")
    north = BOARDS[2:]
    http.ashby = {"jobs": [ashby("aa-9", "New York, NY"), ashby("bb-1", "Boston, MA")]}
    go(cat, http, DAY1, north)
    http.ashby["jobs"][1]["title"] = "Research Associate"      # no longer the same job
    go(cat, http, DAY2, north)
    assert len(open_ids(cat, DAY2)) == 2


# ---- 7, 10, 11, 12, 18, 21. the file and the run

def test_the_day_is_the_one_in_california():
    from datetime import datetime, timezone

    from gambit.opportunities.catalog import local_day
    assert local_day(datetime(2026, 12, 24, 0, 30, tzinfo=timezone.utc)) == "2026-12-23" and local_day(datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)) == "2026-12-24"


def test_a_file_built_again_is_noticed(tmp_path):
    path = tmp_path / "o.db"
    cat, _, _ = build(path)
    first = cat.version()
    assert search.index(cat)
    for f in tmp_path.glob("o.db*"):
        f.unlink()
    again, _, _ = build(path)
    assert again.version() != first and set(search.index(again).rows) == {o["id"] for o in again.all()}


def test_a_damaged_empty_or_older_file_is_said_to_be_unreadable(tmp_path):
    for name, content in (("damaged", b"not a database at all" * 400), ("empty", b"")):
        path = tmp_path / name
        path.write_bytes(content)
        with pytest.raises(CatalogMissing):
            Catalog.reader(path)
    older = tmp_path / "older"
    build(older)
    with sqlite3.connect(older) as conn:
        conn.execute("UPDATE meta SET value = 'old' WHERE key = 'shape'")
    with pytest.raises(CatalogUnreadable):
        Catalog.reader(older)
    with pytest.raises(CatalogUnreadable):
        Catalog(older)
    assert SHAPE != "old"


def test_a_name_the_registry_no_longer_has_is_left_out(tmp_path):
    cat, _, _ = build(tmp_path / "o.db")
    with sqlite3.connect(tmp_path / "o.db") as conn:
        conn.execute("""UPDATE opportunities SET tags = replace(tags, '"genomics"', '"no_such_field"')""")
    assert "no_such_field" not in {t["value"] for o in cat.all() for t in o["tags"]}
    assert search.run(cat, search.Ask(), DAY1).total > 0


def test_new_rules_reach_every_record_without_asking_the_source_again(tmp_path, monkeypatch):
    cat, _, http = build(tmp_path / "o.db", sources="grants_gov")
    def pages(): return sum(u.endswith("fetchOpportunity") for u in http.calls)
    before, real = pages(), sources.make_grant
    monkeypatch.setattr(sources, "make_grant", lambda hit, data: real(hit, data) | {"summary": "Read with new rules."})
    go(cat, http, DAY2, only="grants_gov")
    assert pages() == before == 4 and {o["summary"] for o in cat.all()} == {"Read with new rules."}
    go(cat, http, "2027-01-10", only="grants_gov")                                   # two weeks later each page is asked for again
    assert pages() == before + 4


def test_a_job_not_seen_for_two_months_is_closed(tmp_path):
    cat, _, _ = build(tmp_path / "o.db")
    o = cat.all()[0] | {"deadline": ""}
    assert status_on(o, "2026-12-30") == "open" and status_on(o, "2027-01-20") == "unconfirmed" and status_on(o, "2027-03-01") == "closed"


def test_a_change_does_not_read_the_whole_word_index(tmp_path):
    cat, _, _ = build(tmp_path / "o.db")
    with sqlite3.connect(tmp_path / "o.db") as conn:
        plan = " ".join(str(r) for r in conn.execute("EXPLAIN QUERY PLAN DELETE FROM words WHERE rowid = ?", (1,)))
        rows = conn.execute("SELECT rowid, id FROM words").fetchall()
    assert "INDEX 0:=" in plan and all(r == int(i, 16) for r, i in rows)


def test_never_more_than_four_requests_at_once(tmp_path):
    now, most, lock = [0], [0], threading.Lock()

    class Slow(FakeHttp):
        def __call__(self, url, body=None):
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.01)
            try:
                return super().__call__(url, body)
            finally:
                with lock:
                    now[0] -= 1
    http = Slow()
    http.smart = [smart_job(n, f"Physicist {n}", "associate") for n in range(600, 620)]
    sync.run(Catalog(tmp_path / "o.db"), http, today=DAY1, boards=(*BOARDS, *SM))
    assert most[0] <= sync.WORKERS


def test_a_run_has_a_limit_of_requests(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "MOST_REQUESTS", 3)
    reports = sync.run(Catalog(tmp_path / "o.db"), FakeHttp(), today=DAY1, boards=BOARDS)
    assert any("too many requests" in r.message or r.bad for r in reports)


def test_a_failure_that_cannot_be_written_does_not_end_the_run(tmp_path, monkeypatch):
    http = FakeHttp()
    http.down = {"greenhouse"}
    monkeypatch.setattr(Catalog, "failed", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    reports = sync.run(Catalog(tmp_path / "o.db"), http, today=DAY1, boards=BOARDS)
    assert [r.ok for r in reports].count(False) == 1 and len(reports) == 4


# ---- 14, 26. one build at a time, and a cheap "nothing found"

def test_only_one_page_builds_the_index(tmp_path, monkeypatch):
    cat, _, _ = build(tmp_path / "o.db")
    built, real = [], search._build
    monkeypatch.setattr(search, "_build", lambda *a: (built.append(1), time.sleep(0.05), real(*a))[2])
    pages = [threading.Thread(target=search.index, args=(cat,)) for _ in range(8)]
    [p.start() for p in pages], [p.join() for p in pages]
    assert len(built) == 1


def test_nothing_found_tries_a_few_wider_searches_not_all(tmp_path, monkeypatch):
    cat, _, _ = build(tmp_path / "o.db")
    tries, real = [], search.count
    monkeypatch.setattr(search, "count", lambda *a, **k: (tries.append(1), real(*a, **k))[1])
    ask = search.Ask(words="zebrafish", place="Boise", org="Nobody", paid=True, no_phd=True, within=14, about=("genomics", "chemistry"),
                     filters={"type": ("prize",), "career": ("lead",), "applicant": ("university",), "discipline": ("physics",), "skill": ("sql",), "state": ("WY",), "work": ("remote",), "status": ("forecast",)})
    search.wider(cat, ask, DAY1)
    assert len(tries) <= 30


# ---- 20. a count beside a filter is how many of these results say it

def test_counts_with_the_unstated_shown_are_those_that_say_it(tmp_path):
    cat, _, _ = build(tmp_path / "o.db")
    ix = search.index(cat)
    for work in ("remote", "hybrid", "onsite"):
        found = search.run(cat, search.Ask(filters={"work": (work,)}, unstated=True, n=200), DAY1)
        assert next(o.count for o in found.facets["work"] if o.value == work) == sum(i in ix.having.get(("work", work), ()) for i in found.ids)


# ---- 24. an address that can be read two ways is refused

@pytest.mark.parametrize("url", ["http://jobs.example.org/1", "https://192.168.1.1/reboot", "https://[::1]/x", "https://2130706433/", "https://0x7f.0.0.1/", "https://evil.example\\@boards.greenhouse.io/job", "https://user@boards.greenhouse.io/job",
                                 "https://localhost/x", "https://printer.local/x", "https://boards.greenhouse.io:8443/x", "javascript:alert(1)", "https://", "", None, "https://bad host.org/x"])
def test_a_link_must_be_a_plain_public_address(url):
    with pytest.raises(ValueError):
        sources._link(url)


@pytest.mark.parametrize("url", ["https://job-boards.greenhouse.io/x/jobs/1", "https://www.example.org/@team/jobs?id=1", "https://careers.example.co.uk/job#apply", "https://xn--bcher-kva.example/1"])
def test_an_employers_own_page_is_accepted(url):
    assert sources._link(url) == url


def test_a_redirect_that_can_be_read_two_ways_is_refused():
    with pytest.raises(sources.SourceError):
        sources._SameHosts().redirect_request(None, None, 302, "", {}, "https://evil.example\\@api.lever.co/x")

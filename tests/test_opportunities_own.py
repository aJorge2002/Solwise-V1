"""What a person keeps on Discover: searches that say what is new, and how far each application has come."""

from __future__ import annotations

from contextlib import closing

import pytest
from opportunity_fixtures import FakeHttp, build, gh_job

from gambit.opportunities import follow, own, place, prepare, profile, search

TODAY = "2026-12-23"
RESUME = "ALEX TEST\nB.S. in Biology, Test University, expected May 2099\n- Built machine learning models in Python for single-cell data.\n- Coursework in linear algebra.\n"


@pytest.fixture
def store(tmp_path):
    return own.DiscoverStore(tmp_path / "discover.db")


@pytest.fixture
def cat(tmp_path):
    return build(tmp_path / "o.db")[0]


def record(cat, title):
    return next(o for o in cat.all() if o["title"].startswith(title))


# ---- searches that remember

def test_a_saved_search_says_only_what_was_added_since_the_last_look(store, tmp_path):
    http = FakeHttp()
    cat, _, _ = build(tmp_path / "o.db", http)
    sid = store.keep_search("a", "Internships", "type=internship", TODAY)
    assert follow.whats_new(cat, store.searches("a"), TODAY)[0]["new"] == 0   # what was there when you saved it is not news
    http.greenhouse["jobs"].append(gh_job(8, "Genomics Intern", "<h3>Role</h3><p>Genomics data.</p><p>More genomics.</p>"))
    build(cat.path, http, today="2026-12-25")
    news = follow.whats_new(cat, store.searches("a"), "2026-12-25")[0]
    assert (news["new"], news["total"], news["name"]) == (1, 2, "Internships")
    store.looked("a", sid, "2026-12-25")
    assert follow.whats_new(cat, store.searches("a"), "2026-12-26")[0]["new"] == 0


def test_the_same_search_is_kept_once_and_only_for_its_owner(store):
    first = store.keep_search("a", "One", "type=grant", TODAY)
    assert store.keep_search("a", "Again", "type=grant", TODAY) == first and len(store.searches("a")) == 1
    assert store.searches("b") == [] and store.drop_search("b", first) is False and store.drop_search("a", first) is True
    for i in range(own.MAX_SEARCHES):
        assert store.keep_search("a", f"n{i}", f"words={i}", TODAY)
    assert store.keep_search("a", "one more", "words=zz", TODAY) == 0


# ---- how far it has come

def test_a_stage_and_a_note_belong_to_a_saved_one(store, cat):
    o = record(cat, "Computational Biology Intern")
    assert store.set_stage("a", o["id"], "applied", "") is False   # not saved yet
    store.save("a", o)
    assert store.saved("a")[0]["stage"] == "saved"
    assert store.set_stage("a", o["id"], "applied", "Sent on Monday") is True
    assert (store.saved("a")[0]["stage"], store.saved("a")[0]["note"]) == ("applied", "Sent on Monday")
    assert store.set_stage("a", o["id"], "hired", "") is False and store.set_stage("b", o["id"], "applied", "") is False


def test_an_older_store_gains_the_new_columns_and_keeps_its_rows(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE saved (owner_id TEXT NOT NULL, opportunity_id TEXT NOT NULL, title TEXT NOT NULL, org TEXT NOT NULL, url TEXT NOT NULL, saved_at TEXT NOT NULL, PRIMARY KEY (owner_id, opportunity_id))")
        conn.execute("INSERT INTO saved VALUES ('a', 'x1', 'T', 'O', 'https://x.example', '2026-12-01')")
    conn.close()
    store = own.DiscoverStore(path)
    assert [(s["opportunity_id"], s["stage"], s["note"]) for s in store.saved("a")] == [("x1", "saved", "")]
    own.DiscoverStore(path)   # opening it again changes nothing


def test_closing_soon_is_only_what_you_saved_and_have_not_finished(store, cat):
    grant = record(cat, "Computational Genomics Research")
    store.save("a", grant)
    assert follow.closing(cat, store.saved("a"), TODAY) == []
    with closing(cat.connect()) as conn:   # still listed at its source in 2099
        conn.execute("UPDATE opportunities SET last_seen = '2099-02-27'")
    assert follow.closing(cat, store.saved("a"), "2099-03-01")[0]["days"] == 4
    store.set_stage("a", grant["id"], "applied", "")
    assert follow.closing(cat, store.saved("a"), "2099-03-01") == []


def test_everything_goes_with_the_owner(store, cat):
    store.save("a", record(cat, "Research Associate"))
    store.keep_search("a", "One", "type=grant", TODAY)
    store.delete_owner("a")
    assert store.saved("a") == [] and store.searches("a") == []


# ---- getting ready to apply

def test_the_checklist_comes_from_the_posting(cat):
    ready = prepare.checklist(record(cat, "Senior Scientist"), profile.Profile())
    assert any("PhD" in s["words"] and s["quote"] == "PhD in molecular biology required." for s in ready)
    grant = prepare.checklist(record(cat, "Computational Genomics Research"), profile.Profile())
    assert any("research office" in s["words"] for s in grant)


def test_the_note_uses_only_the_persons_own_lines_and_the_postings_words(cat):
    me = profile.from_resume(RESUME, today=TODAY)
    o = record(cat, "Computational Biology Intern")
    note = prepare.note(o, me, name="Alex Test")
    assert o["title"] in note and o["org"] in note and "Alex Test" in note
    assert "Built machine learning models in Python for single-cell data." in note
    for invented in ("years of experience", "passionate", "proven", "expert", "PhD", "%"):
        assert invented not in note
    for line in note.splitlines():
        if line.startswith("- "):
            assert line[2:] in RESUME   # every claim about the person is their own line, whole


def test_no_note_is_written_from_nothing(cat):
    assert prepare.note(record(cat, "Computational Biology Intern"), profile.Profile(), name="") == ""
    added = profile.Profile().edited(added=["python"])   # ticked, but no line of theirs says it
    assert "- " not in prepare.note(record(cat, "Computational Biology Intern"), added, name="Al")


def test_a_note_is_not_offered_where_an_organization_applies(cat):
    me = profile.from_resume(RESUME, today=TODAY)
    text = prepare.note(record(cat, "Computational Genomics Research"), me, name="Alex")
    assert "research office" in text and "I am applying" not in text


def test_the_address_of_a_search_is_kept_without_the_open_one():
    p = place.from_query("type=grant&id=abc123&n=75&q=genomics")
    assert follow.search_text(p) == "q=genomics&type=grant"
    assert follow.name_for(place.from_query("about=genomics&type=internship&state=CA")) == "Genomics, Internship, California"
    assert follow.name_for(place.Place()) == "Everything new"
    assert search.SORTS


def test_an_older_file_of_choices_gains_the_subjects_and_loses_nothing(tmp_path):
    import sqlite3
    from contextlib import closing
    from gambit.opportunities.own import DiscoverStore, Prefs
    path = tmp_path / "discover.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE prefs (owner_id TEXT PRIMARY KEY, matching INTEGER NOT NULL DEFAULT 0, removed TEXT NOT NULL DEFAULT '[]', added TEXT NOT NULL DEFAULT '[]', goals TEXT NOT NULL DEFAULT '[]', degree TEXT NOT NULL DEFAULT '', student TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL)")
        conn.execute("INSERT INTO prefs VALUES ('u1', 1, '[]', '[\"pcr\"]', '[]', 'phd', '', 'now')")
        conn.commit()
    store = DiscoverStore(path)
    assert store.prefs("u1") == Prefs(True, (), ("pcr",), (), "phd", "")
    store.change_prefs("u1", lambda p: Prefs(True, (), ("pcr",), (), "phd", "", "  Plant   Biology " + "x" * 200, "Statistics"))
    assert store.prefs("u1").subject.startswith("Plant Biology") and len(store.prefs("u1").subject) == 80 and DiscoverStore(path).prefs("u1").study == "Statistics"

"""Tests for saving page diagnoses into SQLite. Fictional data; temporary databases only."""

from __future__ import annotations

import copy
import sqlite3
from pathlib import Path

import pytest

from gambit.db.connection import connect, init_db
from gambit.diagnostics import store
from gambit.diagnostics.html_signals import analyze_html
from gambit.diagnostics.store import ContentConflictError, save_diagnosis

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "html"
URL = "https://studio.example/"
T1 = "2026-10-01T09:00:00Z"
T2 = "2026-10-02T09:00:00Z"
TABLES = ("sources", "findings", "finding_evidence")


def diagnose(name="full_contact", url=URL, retrieved_at=T1):
    content = (FIXTURES / f"{name}.html").read_bytes()
    return analyze_html(content, url=url, retrieved_at=retrieved_at, source_file=f"{name}.html")


def count(db, table):
    return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def snapshot(db):
    return {
        table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
        for table in TABLES
    }


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path / "diagnostics-test.db")
    init_db(conn)
    conn.execute(
        "INSERT INTO businesses (id, name, created_at) VALUES ('biz1', 'Fictional Studio', "
        "'2026-01-01T00:00:00Z')"
    )
    conn.commit()
    yield conn
    conn.close()


def test_page_is_stored_as_a_user_supplied_observation(db):
    d = diagnose("no_contact")
    result = save_diagnosis(db, "biz1", d)
    row = db.execute("SELECT * FROM sources WHERE id = ?", (result.source_id,)).fetchone()
    assert result.status == "saved"
    assert (row["business_id"], row["url"], row["retrieved_at"], row["content_sha256"]) == (
        "biz1",
        URL,
        T1,
        d["page"]["content_sha256"],
    )
    assert (row["source_type"], row["collection_method"]) == ("html_page", "user_supplied")
    # Nothing was fetched or tested, so nothing is recorded as reachable, unavailable or verified.
    assert row["outcome"] is None and row["http_status"] is None and row["final_url"] is None


def test_every_fact_keeps_its_evidence_and_every_hypothesis_its_supporting_facts(db):
    d = diagnose("no_contact")  # two facts and two hypotheses
    result = save_diagnosis(db, "biz1", d)
    assert count(db, "findings") == len(d["facts"]) + len(d["hypotheses"]) == 4

    facts = db.execute("SELECT kind, produced_by_task FROM findings WHERE tier = 'observed_fact'")
    assert {tuple(row) for row in facts} == {("signal", "T08")}
    hypotheses = db.execute(
        "SELECT kind, produced_by_task, uncertainty FROM findings WHERE tier = 'hypothesis'"
    )
    assert {tuple(row) for row in hypotheses} == {
        ("problem", "T10", "unverified_hypothesis, impact_not_measured")
    }

    unevidenced = db.execute(
        "SELECT f.id FROM findings f WHERE f.tier = 'observed_fact' AND NOT EXISTS ("
        "SELECT 1 FROM finding_evidence e WHERE e.finding_id = f.id AND e.source_id = ? "
        "AND e.excerpt IS NOT NULL)",
        (result.source_id,),
    ).fetchall()
    unsupported = db.execute(
        "SELECT f.id FROM findings f WHERE f.tier = 'hypothesis' AND NOT EXISTS ("
        "SELECT 1 FROM finding_evidence e JOIN findings s ON s.id = e.supporting_finding_id "
        "WHERE e.finding_id = f.id AND s.tier = 'observed_fact')"
    ).fetchall()
    assert unevidenced == [] and unsupported == []

    for hypothesis in d["hypotheses"]:
        rows = db.execute(
            "SELECT supporting_finding_id FROM finding_evidence WHERE finding_id = ?",
            (result.finding_ids[hypothesis["id"]],),
        ).fetchall()
        assert {row[0] for row in rows} == {
            result.finding_ids[fact_id] for fact_id in hypothesis["supported_by"]
        }
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_all_facts_and_evidence_of_a_rich_page_are_saved(db):
    d = diagnose("full_contact")
    save_diagnosis(db, "biz1", d)
    assert count(db, "findings") == len(d["facts"]) == 7
    assert count(db, "finding_evidence") == sum(len(fact["evidence"]) for fact in d["facts"])


def test_saving_the_same_observation_again_changes_nothing(db):
    d = diagnose("full_contact")
    first = save_diagnosis(db, "biz1", d)
    before = snapshot(db)
    second = save_diagnosis(db, "biz1", d)
    assert (second.status, second.source_id) == ("unchanged", first.source_id)
    assert snapshot(db) == before


def test_changed_content_at_the_same_url_and_time_is_not_silently_ignored(db):
    save_diagnosis(db, "biz1", diagnose("full_contact"))
    before = snapshot(db)
    with pytest.raises(ContentConflictError):
        save_diagnosis(db, "biz1", diagnose("no_contact"))  # same url and time, different page
    assert snapshot(db) == before


def test_the_same_content_seen_later_is_a_new_observation(db):
    save_diagnosis(db, "biz1", diagnose("full_contact", retrieved_at=T1))
    save_diagnosis(db, "biz1", diagnose("full_contact", retrieved_at=T2))
    assert count(db, "sources") == 2
    hashes = db.execute("SELECT DISTINCT content_sha256 FROM sources").fetchall()
    assert len(hashes) == 1
    assert count(db, "findings") == 14
    assert db.execute("SELECT DISTINCT collection_method FROM sources").fetchall()[0][0] == "user_supplied"


def test_a_failure_part_way_leaves_nothing_behind(db, monkeypatch):
    real = store._insert_finding
    calls = []

    def fail_on_third(*args, **kwargs):
        calls.append(1)
        if len(calls) == 3:
            raise sqlite3.OperationalError("simulated failure")
        return real(*args, **kwargs)

    monkeypatch.setattr(store, "_insert_finding", fail_on_third)
    with pytest.raises(sqlite3.OperationalError):
        save_diagnosis(db, "biz1", diagnose("full_contact"))
    assert all(count(db, table) == 0 for table in TABLES)
    assert not db.in_transaction

    monkeypatch.setattr(store, "_insert_finding", real)  # the database is still usable
    assert save_diagnosis(db, "biz1", diagnose("full_contact")).status == "saved"
    assert count(db, "sources") == 1


def test_an_unknown_business_is_rejected_and_rolled_back(db):
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        save_diagnosis(db, "no_such_business", diagnose("full_contact"))
    assert all(count(db, table) == 0 for table in TABLES)


def _without_time(d):
    d["page"]["retrieved_at"] = None


def _fact_without_evidence(d):
    d["facts"][0]["evidence"] = []


def _hypothesis_without_support(d):
    d["hypotheses"][0]["supported_by"] = []


def _hypothesis_citing_a_missing_fact(d):
    d["hypotheses"][0]["supported_by"] = ["fact_99"]


def _claims_to_be_fetched(d):
    d["page"]["provenance"] = "fetched_by_gambit"


def _wrong_schema(d):
    d["schema"] = "something.else"


@pytest.mark.parametrize(
    "damage",
    [
        _without_time,
        _fact_without_evidence,
        _hypothesis_without_support,
        _hypothesis_citing_a_missing_fact,
        _claims_to_be_fetched,
        _wrong_schema,
    ],
)
def test_incomplete_provenance_evidence_or_support_is_refused_before_writing(db, damage):
    d = copy.deepcopy(diagnose("no_contact"))
    damage(d)
    with pytest.raises(ValueError):
        save_diagnosis(db, "biz1", d)
    assert all(count(db, table) == 0 for table in TABLES)


def test_connection_must_enforce_foreign_keys(tmp_path):
    path = tmp_path / "plain.db"
    setup = connect(path)
    init_db(setup)
    setup.close()
    plain = sqlite3.connect(path)
    plain.execute("PRAGMA foreign_keys = OFF")
    try:
        with pytest.raises(RuntimeError, match="Foreign key"):
            save_diagnosis(plain, "biz1", diagnose("no_contact"))
    finally:
        plain.close()


def test_database_itself_rejects_a_duplicate_observation(db):
    insert = (
        "INSERT INTO sources (id, business_id, url, source_type, collection_method, retrieved_at, "
        "content_sha256) VALUES (?, 'biz1', ?, 'html_page', 'user_supplied', ?, ?)"
    )
    assert "content_sha256" in {row["name"] for row in db.execute("PRAGMA table_info(sources)")}
    db.execute(insert, ("s1", URL, T1, "abc"))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute(insert, ("s2", URL, T1, "abc"))
    db.execute(insert, ("s3", URL, T1, "def"))  # different content is a different observation
    db.execute(insert, ("s4", URL, T1, None))  # rows without a hash keep the older behaviour
    db.execute(insert, ("s5", URL, T1, None))
    db.commit()
    assert count(db, "sources") == 4

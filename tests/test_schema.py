"""Offline tests for the Milestone 1 SQLite foundation.

Everything here is synthetic test data. There are no scoring weights, thresholds or
real ratings in this file or in the schema, because those are product decisions that
have not been made yet.
"""

from __future__ import annotations

import sqlite3

import pytest

from gambit.db import connection
from gambit.db.connection import (
    SCHEMA_VERSION,
    SEED_FILE,
    SchemaVersionError,
    UnsafeDatabasePathError,
    connect,
    init_db,
    resolve_db_path,
)

NOW = "2026-01-01T00:00:00Z"  # synthetic timestamp

EXPECTED_TABLES = {
    "service_categories",
    "services",
    "businesses",
    "sources",
    "findings",
    "finding_evidence",
    "opportunities",
    "opportunity_scores",
    # Milestone 2 ingestion tables
    "business_identifiers",
    "import_observations",
    "import_review_items",
}

SIX_CATEGORY_IDS = {
    "marketing_customer_acquisition",
    "customer_retention",
    "revenue_growth",
    "operational_efficiency",
    "demand_forecasting",
    "pricing_optimization",
}


# --- row builders: each returns a valid row that tests override as needed ---


def business_row(**overrides):
    return {"id": "biz1", "name": "Synthetic Studio", "created_at": NOW, **overrides}


def service_row(**overrides):
    row = {"id": "svc_test", "category_id": "customer_retention", **overrides}
    row.setdefault("name", f"Synthetic service {row['id']}")
    return row


def source_row(**overrides):
    return {
        "id": "src1",
        "business_id": "biz1",
        "url": "https://example.test/book",
        "source_type": "booking_link",
        "collection_method": "public_web_fetch",
        "retrieved_at": NOW,
        **overrides,
    }


def finding_row(**overrides):
    """Default: an unverified problem hypothesis. Facts must set tier and kind."""
    return {
        "id": "p1",
        "business_id": "biz1",
        "tier": "hypothesis",
        "kind": "problem",
        "statement": "Synthetic problem statement.",
        "produced_by_task": "T10",
        "created_at": NOW,
        **overrides,
    }


def opportunity_row(**overrides):
    return {
        "id": "opp1",
        "business_id": "biz1",
        "problem_finding_id": "p1",
        "service_id": "website_conversion_readiness",
        "match_status": "matched",
        "created_at": NOW,
        **overrides,
    }


def score_row(**overrides):
    return {
        "opportunity_id": "opp_base",
        "scoring_model_version": "synthetic-model",
        "status": "incomplete",
        "created_at": NOW,
        **overrides,
    }


def insert(db, table, row):
    columns = ", ".join(row)
    placeholders = ", ".join("?" for _ in row)
    db.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(row.values()))


# --- fixtures ---


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path / "gambit-test.db")
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def db_with_parents(db):
    """One business, one problem hypothesis (p1) and two extra services."""
    insert(db, "businesses", business_row())
    insert(db, "findings", finding_row())
    insert(db, "services", service_row(id="svc_retention", category_id="customer_retention"))
    insert(db, "services", service_row(id="svc_pricing", category_id="pricing_optimization"))
    return db


@pytest.fixture
def db_with_opportunity(db_with_parents):
    insert(db_with_parents, "opportunities", opportunity_row(id="opp_base"))
    return db_with_parents


# --- initialisation and seed data ---


def test_initialization_creates_the_expected_tables(db):
    rows = db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    )
    assert {row["name"] for row in rows} == EXPECTED_TABLES
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_initialization_can_be_repeated(db):
    init_db(db)
    init_db(db)
    assert db.execute("SELECT COUNT(*) FROM service_categories").fetchone()[0] == 6
    assert db.execute("SELECT COUNT(*) FROM services").fetchone()[0] == 1


def test_a_database_from_another_schema_version_is_rejected(db):
    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    with pytest.raises(SchemaVersionError):
        init_db(db)


def test_failed_initialization_leaves_no_partial_schema(tmp_path, monkeypatch):
    broken = tmp_path / "broken.sql"
    broken.write_text(
        "CREATE TABLE half_built (id TEXT);\nCREATE TABLE half_built (id TEXT);\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(connection, "SCHEMA_FILE", broken)
    conn = connect(tmp_path / "broken.db")
    try:
        with pytest.raises(sqlite3.OperationalError):
            init_db(conn)
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    finally:
        conn.close()


def test_six_approved_categories_are_seeded(db):
    rows = db.execute("SELECT id, name FROM service_categories").fetchall()
    assert {row["id"] for row in rows} == SIX_CATEGORY_IDS
    assert "Marketing & Customer Acquisition" in {row["name"] for row in rows}


def test_mvp_service_is_seeded_under_marketing(db):
    row = db.execute(
        "SELECT category_id, status FROM services WHERE id = 'website_conversion_readiness'"
    ).fetchone()
    assert row["category_id"] == "marketing_customer_acquisition"
    assert row["status"] == "active"


# --- foreign keys ---


def test_foreign_keys_are_enforced_on_every_connection(tmp_path):
    path = tmp_path / "fk.db"
    first = connect(path)
    init_db(first)
    second = connect(path)
    try:
        for conn in (first, second):
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        first.close()
        second.close()


def test_foreign_key_violations_are_rejected(db_with_parents):
    db = db_with_parents
    bad_inserts = [
        ("findings", finding_row(id="orphan", business_id="no_such_business")),
        ("sources", source_row(id="orphan", business_id="no_such_business")),
        ("services", service_row(id="orphan", category_id="no_such_category")),
        ("opportunities", opportunity_row(id="orphan", service_id="no_such_service")),
        ("finding_evidence", {"id": "e", "finding_id": "p1", "source_id": "no_such_source"}),
        ("opportunity_scores", score_row(opportunity_id="no_such_opportunity")),
    ]
    for table, row in bad_inserts:
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            insert(db, table, row)

    # A parent row that is still referenced cannot be deleted.
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute("DELETE FROM businesses WHERE id = 'biz1'")


def test_opportunity_must_use_a_problem_from_the_same_business(db_with_parents):
    db = db_with_parents
    insert(db, "businesses", business_row(id="biz2", name="Other Studio"))
    insert(db, "findings", finding_row(id="p_biz2", business_id="biz2"))
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        insert(db, "opportunities", opportunity_row(id="cross", problem_finding_id="p_biz2"))


# --- opportunities ---


def test_one_business_can_have_multiple_opportunities(db_with_parents):
    db = db_with_parents
    insert(db, "findings", finding_row(id="p2", statement="Second synthetic problem."))
    insert(db, "opportunities", opportunity_row(id="o1", problem_finding_id="p1",
                                                service_id="website_conversion_readiness"))
    insert(db, "opportunities", opportunity_row(id="o2", problem_finding_id="p1",
                                                service_id="svc_retention"))
    insert(db, "opportunities", opportunity_row(id="o3", problem_finding_id="p2",
                                                service_id="website_conversion_readiness"))
    count = db.execute("SELECT COUNT(*) FROM opportunities WHERE business_id = 'biz1'")
    assert count.fetchone()[0] == 3


def test_exact_duplicate_opportunity_is_rejected(db_with_opportunity):
    db = db_with_opportunity
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        # Same business, problem and service as opp_base, but a new id.
        insert(db, "opportunities", opportunity_row(id="duplicate"))


def test_incomplete_opportunity_is_retained_without_a_score(db_with_opportunity):
    db = db_with_opportunity
    stored = db.execute(
        "SELECT qualification_status, evidence_confidence FROM opportunities WHERE id = 'opp_base'"
    ).fetchone()
    assert stored["qualification_status"] == "research_queue"  # default for a new opportunity
    assert stored["evidence_confidence"] is None  # not assessed yet
    queue = db.execute("SELECT id FROM opportunities WHERE qualification_status = 'research_queue'")
    assert [row["id"] for row in queue] == ["opp_base"]

    insert(db, "opportunity_scores", score_row(scoring_model_version="v-incomplete"))
    score = db.execute(
        "SELECT status, total FROM opportunity_scores WHERE scoring_model_version = 'v-incomplete'"
    ).fetchone()
    assert score["status"] == "incomplete"
    assert score["total"] is None  # NULL, not 0

    # A number is only allowed on a 'scored' row, and a 'scored' row needs a number.
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(db, "opportunity_scores", score_row(scoring_model_version="v-zero", total=0))
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(db, "opportunity_scores", score_row(scoring_model_version="v-none", status="scored"))
    # Synthetic placeholder for this test only. It is not a product rating.
    insert(db, "opportunity_scores",
           score_row(scoring_model_version="v-scored", status="scored", total=1.0))


# --- findings and evidence ---


def test_problem_hypothesis_cannot_be_stored_as_observed_fact(db_with_parents):
    db = db_with_parents
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(db, "findings", finding_row(id="bad", tier="observed_fact", kind="problem"))
    insert(db, "findings", finding_row(id="fact1", tier="observed_fact", kind="signal"))
    insert(db, "findings", finding_row(id="hyp1", tier="hypothesis", kind="impact"))
    insert(db, "findings", finding_row(id="cv1", tier="client_validated", kind="impact"))


def test_findings_reference_their_supporting_evidence(db_with_parents):
    db = db_with_parents
    insert(db, "sources", source_row(id="s1", http_status=404, outcome="unavailable",
                                     retrieved_at="2026-01-02T03:04:05Z"))
    insert(db, "findings", finding_row(id="fact1", tier="observed_fact", kind="signal",
                                       signal_type="synthetic_signal", produced_by_task="T08"))
    insert(db, "finding_evidence",
           {"id": "e1", "finding_id": "fact1", "source_id": "s1", "excerpt": "Synthetic excerpt"})
    insert(db, "finding_evidence", {"id": "e2", "finding_id": "p1", "supporting_finding_id": "fact1"})

    from_source = db.execute(
        "SELECT s.url, s.retrieved_at, e.excerpt FROM finding_evidence e "
        "JOIN sources s ON s.id = e.source_id WHERE e.finding_id = 'fact1'"
    ).fetchone()
    assert from_source["retrieved_at"] == "2026-01-02T03:04:05Z"
    assert from_source["excerpt"] == "Synthetic excerpt"

    from_finding = db.execute(
        "SELECT f.tier, f.kind FROM finding_evidence e "
        "JOIN findings f ON f.id = e.supporting_finding_id WHERE e.finding_id = 'p1'"
    ).fetchone()
    assert (from_finding["tier"], from_finding["kind"]) == ("observed_fact", "signal")

    # Each evidence row has exactly one kind of support, and a finding cannot support itself.
    invalid_rows = [
        {"id": "both", "finding_id": "p1", "source_id": "s1", "supporting_finding_id": "fact1"},
        {"id": "neither", "finding_id": "p1"},
        {"id": "self", "finding_id": "p1", "supporting_finding_id": "p1"},
    ]
    for row in invalid_rows:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            insert(db, "finding_evidence", row)


def test_sources_record_retrieval_time_and_collection_method(db_with_parents):
    for column in ("retrieved_at", "collection_method"):
        row = source_row(id=f"missing_{column}")
        del row[column]
        with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"):
            insert(db_with_parents, "sources", row)


# --- status values ---

STATUS_CASES = [
    # (table, row builder, column, a valid value, an invalid value)
    ("services", lambda **o: service_row(id="svc_status", **o),
     "status", "retired", "deleted"),
    ("sources", lambda **o: source_row(id="src_status", **o),
     "collection_method", "manual_review", "guesswork"),
    ("sources", lambda **o: source_row(id="src_status", **o),
     "outcome", "unavailable", "broken"),
    ("findings", lambda **o: finding_row(id="f_status", **o),
     "tier", "client_validated", "rumour"),
    ("findings", lambda **o: finding_row(id="f_status", **o),
     "kind", "impact", "idea"),
    ("findings", lambda **o: finding_row(id="f_status", **o),
     "verification_status", "partially_supported", "verified"),
    ("opportunities", lambda **o: opportunity_row(id="opp_status", service_id="svc_retention", **o),
     "match_status", "no_match", "maybe"),
    ("opportunities", lambda **o: opportunity_row(id="opp_status", service_id="svc_retention", **o),
     "qualification_status", "human_review", "done"),
    ("opportunity_scores", lambda **o: score_row(**o),
     "status", "incomplete", "zero"),
]


@pytest.mark.parametrize(
    "table, make_row, column, valid, invalid",
    STATUS_CASES,
    ids=[f"{case[0]}.{case[2]}" for case in STATUS_CASES],
)
def test_status_values_are_validated(db_with_opportunity, table, make_row, column, valid, invalid):
    db = db_with_opportunity
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(db, table, make_row(**{column: invalid}))
    # Same ids as the rejected row: it was never written, so this one succeeds.
    insert(db, table, make_row(**{column: valid}))
    stored = db.execute(f"SELECT {column} FROM {table} WHERE {column} = ?", (valid,)).fetchone()
    assert stored[0] == valid


# --- nothing invented ---


def test_no_scoring_weights_or_ratings_are_defined_or_stored(db):
    assert db.execute("SELECT COUNT(*) FROM opportunity_scores").fetchone()[0] == 0
    for table in EXPECTED_TABLES:
        for column in db.execute(f"PRAGMA table_info({table})"):
            name = column["name"].lower()
            assert not any(word in name for word in ("weight", "threshold", "rank")), (table, name)

    total = next(c for c in db.execute("PRAGMA table_info(opportunity_scores)")
                 if c["name"] == "total")
    assert total["notnull"] == 0
    assert total["dflt_value"] is None  # no default, so a missing score can never become 0
    assert "weight" not in SEED_FILE.read_text(encoding="utf-8").lower()


# --- database location ---


def test_database_path_inside_a_onedrive_folder_is_rejected(tmp_path):
    with pytest.raises(UnsafeDatabasePathError):
        resolve_db_path(tmp_path / "OneDrive" / "Documents" / "gambit.db")


def test_database_path_inside_the_onedrive_environment_folder_is_rejected(tmp_path, monkeypatch):
    synced = tmp_path / "cloud-folder"
    synced.mkdir()
    monkeypatch.setenv("OneDrive", str(synced))
    with pytest.raises(UnsafeDatabasePathError):
        resolve_db_path(synced / "gambit.db")


def test_default_path_and_environment_override(tmp_path, monkeypatch):
    monkeypatch.delenv("GAMBIT_DB_PATH", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert resolve_db_path() == (tmp_path / "Gambit" / "gambit.db").resolve()

    monkeypatch.setenv("GAMBIT_DB_PATH", str(tmp_path / "custom.db"))
    assert resolve_db_path() == (tmp_path / "custom.db").resolve()

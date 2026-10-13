"""Offline tests for JSON ingestion.

All data is fictional and every database lives in a pytest temporary folder.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from gambit.db.connection import connect, init_db
from gambit.ingest import importer
from gambit.ingest.__main__ import main
from gambit.ingest.importer import MAX_ATTEMPTS, RETRY_BASE_DELAY, import_file
from gambit.ingest.records import domain_key, text_key

DEMO = Path(__file__).resolve().parent.parent / "examples" / "demo_businesses.json"
INGESTION_TABLES = (
    "businesses",
    "business_identifiers",
    "import_observations",
    "import_review_items",
)


def record(**overrides):
    """A minimal valid record. Override fields to vary it."""
    return {"external_id": "t-1", "name": "Test Business One", **overrides}


def write_doc(tmp_path, records, *, name="batch.json", provider="test_provider", **header):
    document = {"retrieved_at": "2026-01-01T00:00:00Z", "businesses": records, **header}
    if provider is not None:
        document["provider"] = provider
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def count(db, table):
    return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def snapshot(db):
    return {
        table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
        for table in INGESTION_TABLES
    }


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path / "ingest-test.db")
    init_db(conn)
    yield conn
    conn.close()


# --- 1. valid import ---


def test_valid_document_is_imported(db, tmp_path):
    path = write_doc(
        tmp_path,
        [
            record(external_id="t-1", name="Alpha Fitness"),
            record(external_id="t-2", name="Beta Bakery", industry="Food"),
            record(
                external_id="t-3",
                name="Gamma Dental",
                primary_domain="gamma.example",
                location="Springfield",
            ),
        ],
    )
    report = import_file(db, path)
    assert report.status == "completed"
    assert (report.total_received, report.inserted) == (3, 3)
    assert report.reconciles()
    assert count(db, "businesses") == 3
    assert count(db, "business_identifiers") == 3
    assert {row[0] for row in db.execute("SELECT outcome FROM import_observations")} == {"inserted"}


# --- 2. invalid documents ---


@pytest.mark.parametrize(
    "text, code",
    [
        ("{ this is not json", "invalid_json"),
        ('{"provider": "p", "businesses": [{"name": "Complete"}, {"name": "Cut off"', "invalid_json"),
        ("[]", "invalid_structure"),
        ('{"provider": "p"}', "invalid_structure"),
        ('{"provider": "p", "businesses": {"name": "not a list"}}', "invalid_structure"),
        ('{"provider": 7, "businesses": []}', "invalid_structure"),
        ('{"provider": "p", "retrieved_at": "yesterday", "businesses": []}', "invalid_structure"),
    ],
)
def test_unusable_document_is_rejected_without_a_partial_import(db, tmp_path, text, code):
    path = tmp_path / "bad.json"
    path.write_text(text, encoding="utf-8")
    report = import_file(db, path)
    assert report.status == "rejected"
    assert report.document_error["code"] == code
    assert report.total_received == 0 and report.reconciles()
    assert all(count(db, table) == 0 for table in INGESTION_TABLES)


def test_missing_file_is_rejected(db, tmp_path):
    report = import_file(db, tmp_path / "missing.json")
    assert (report.status, report.document_error["code"]) == ("rejected", "file_unreadable")


# --- 3. required fields ---


@pytest.mark.parametrize(
    "bad",
    [
        {"external_id": "t-2"},
        {"external_id": "t-2", "name": "   "},
        {"external_id": "t-2", "name": None},
    ],
)
def test_missing_name_is_invalid_and_isolated(db, tmp_path, bad):
    path = write_doc(tmp_path, [record(), bad, record(external_id="t-3", name="Other")])
    report = import_file(db, path)
    assert (report.inserted, report.invalid) == (2, 1)
    assert report.reconciles()
    problem = report.problems[0]
    assert (problem["index"], problem["code"], problem["field"]) == (1, "missing_required_field", "name")


def test_record_must_be_an_object_and_external_ids_need_a_provider(db, tmp_path):
    report = import_file(db, write_doc(tmp_path, ["just a string"]))
    assert report.problems[0]["code"] == "record_not_object"

    report = import_file(db, write_doc(tmp_path, [record()], provider=None, name="no_provider.json"))
    assert report.problems[0]["code"] == "external_id_requires_provider"

    # Without an external id, the provider is optional: nothing extra is demanded.
    report = import_file(
        db, write_doc(tmp_path, [{"name": "No Provider Cafe"}], provider=None, name="plain.json")
    )
    assert report.inserted == 1


# --- 4. types ---


@pytest.mark.parametrize(
    "column, value, code",
    [
        ("name", 123, "invalid_type"),
        ("industry", 42, "invalid_type"),
        ("location", ["x"], "invalid_type"),
        ("primary_domain", {"a": 1}, "invalid_type"),
        ("external_id", 12, "invalid_type"),
        ("source_url", 5, "invalid_type"),
        ("primary_domain", "not a domain", "invalid_value"),
        ("primary_domain", "example.com/path", "invalid_value"),
    ],
)
def test_wrong_types_and_values_are_invalid(db, tmp_path, column, value, code):
    report = import_file(db, write_doc(tmp_path, [record(**{column: value})]))
    problem = report.problems[0]
    assert (report.invalid, report.inserted) == (1, 0)
    assert (problem["code"], problem["field"]) == (code, column)
    assert count(db, "businesses") == 0


# --- 5. safe normalisation ---


def test_safe_normalisation_helpers():
    assert text_key("  Summit   FITNESS \t Studio ") == "summit fitness studio"
    assert text_key("Straße") == text_key("STRASSE")
    assert text_key("   ") is None
    assert domain_key("HTTPS://Summit.Example/") == "summit.example"
    assert domain_key("  ") is None
    for unsafe in ("localhost", "example.com/path", "exa mple.com", "example.com:8080", "-bad.example"):
        with pytest.raises(ValueError):
            domain_key(unsafe)


def test_display_text_is_stored_as_received_but_domains_are_normalised(db, tmp_path):
    messy = "  Summit   Fitness  "
    import_file(db, write_doc(tmp_path, [record(name=messy, primary_domain="HTTPS://Summit.Example/")]))
    name, domain = db.execute("SELECT name, primary_domain FROM businesses").fetchone()
    assert name == messy
    assert domain == "summit.example"


# --- 6. exact duplicates ---


def test_exact_duplicates_are_detected_after_safe_normalisation(db, tmp_path):
    first = record(
        name="Summit Fitness",
        primary_domain="summit.example",
        industry="Fitness",
        location="Springfield, ST",
    )
    again = record(
        name="  SUMMIT   fitness ",
        primary_domain="https://Summit.Example/",
        industry="fitness",
        location="Springfield,  ST",
    )
    report = import_file(db, write_doc(tmp_path, [first, again]))
    assert (report.inserted, report.duplicates_skipped) == (1, 1)
    assert report.reconciles()
    assert count(db, "businesses") == 1 and count(db, "import_observations") == 1
    # Normalisation never overwrites the accepted value.
    assert db.execute("SELECT name FROM businesses").fetchone()[0] == "Summit Fitness"


# --- 7. idempotency ---


def test_importing_the_same_file_again_changes_nothing(db, tmp_path):
    path = write_doc(
        tmp_path,
        [
            record(),
            record(external_id="t-2", name="Second", location="Here"),
            record(external_id="t-2", name="Second", location="There"),
            {"name": "No Id Cafe", "primary_domain": "cafe.example"},
            {"name": "No Id Cafe Two", "primary_domain": "cafe.example"},
        ],
    )
    first = import_file(db, path)
    assert (first.inserted, first.conflicts, first.possible_duplicates_flagged) == (4, 1, 1)
    before = snapshot(db)

    second = import_file(db, path)
    assert snapshot(db) == before  # not one row added, changed or removed
    assert (second.inserted, second.conflicts, second.failed) == (0, 0, 0)
    assert second.duplicates_skipped == first.total_received
    assert second.reconciles()


# --- 8. conflicts ---


def test_conflicting_value_is_preserved_for_review(db, tmp_path):
    import_file(db, write_doc(tmp_path, [record(location="Springfield", industry="Yoga")], name="a.json"))
    report = import_file(
        db, write_doc(tmp_path, [record(location="Elsewhere", industry="Yoga")], name="b.json")
    )
    assert (report.conflicts, report.inserted) == (1, 0)
    assert report.problems[0]["fields"] == ["location"]
    assert "Elsewhere" not in json.dumps(report.to_dict())  # reports carry no record values

    assert count(db, "businesses") == 1
    assert db.execute("SELECT location FROM businesses").fetchone()[0] == "Springfield"
    item = db.execute(
        "SELECT kind, field, existing_value, incoming_value, status FROM import_review_items"
    ).fetchone()
    assert tuple(item) == ("field_conflict", "location", "Springfield", "Elsewhere", "pending_review")
    observation = db.execute(
        "SELECT raw_json FROM import_observations WHERE outcome = 'conflict'"
    ).fetchone()
    assert json.loads(observation["raw_json"])["location"] == "Elsewhere"


def test_case_only_difference_is_not_a_conflict_and_a_new_value_is_queued_not_filled(db, tmp_path):
    import_file(db, write_doc(tmp_path, [record(location="Springfield")], name="a.json"))

    same = import_file(db, write_doc(tmp_path, [record(location="SPRINGFIELD")], name="b.json"))
    assert (same.duplicates_skipped, same.conflicts) == (1, 0)
    assert count(db, "import_review_items") == 0

    added = import_file(
        db, write_doc(tmp_path, [record(location="Springfield", industry="Yoga")], name="c.json")
    )
    assert added.conflicts == 1
    item = db.execute("SELECT field, existing_value, incoming_value FROM import_review_items").fetchone()
    assert tuple(item) == ("industry", None, "Yoga")
    assert db.execute("SELECT industry FROM businesses").fetchone()[0] is None  # not filled in


def test_a_repeated_conflict_does_not_open_a_second_pending_case(db, tmp_path):
    import_file(db, write_doc(tmp_path, [record(location="A", industry="Yoga")], name="a.json"))
    first = import_file(db, write_doc(tmp_path, [record(location="B", industry="Yoga")], name="b.json"))
    # Different record content (no industry) but the same disagreement about location.
    second = import_file(db, write_doc(tmp_path, [record(location="b")], name="c.json"))
    assert (first.conflicts, second.conflicts) == (1, 1)
    assert count(db, "import_observations") == 3  # both observations are kept as evidence
    assert count(db, "import_review_items") == 1  # but only one question for the reviewer

    third = import_file(db, write_doc(tmp_path, [record(location="B", industry="Yoga")], name="d.json"))
    assert (third.duplicates_skipped, third.conflicts) == (1, 0)


# --- identity rules ---


def test_similar_businesses_are_flagged_not_merged(db, tmp_path):
    import_file(
        db, write_doc(tmp_path, [record(name="Alpha Studio", primary_domain="alpha.example")], name="a.json")
    )
    report = import_file(
        db,
        write_doc(
            tmp_path,
            [
                {"name": "Alpha Studio Group", "primary_domain": "ALPHA.example"},
                {"name": "alpha   studio"},
            ],
            name="b.json",
        ),
    )
    assert (report.inserted, report.possible_duplicates_flagged) == (2, 2)
    assert count(db, "businesses") == 3
    assert count(db, "business_identifiers") == 1  # lookalikes gain no identity
    items = db.execute("SELECT kind, field FROM import_review_items ORDER BY field").fetchall()
    assert [tuple(item) for item in items] == [
        ("possible_duplicate", "name"),
        ("possible_duplicate", "primary_domain"),
    ]


def test_ids_from_different_providers_are_not_assumed_to_match(db, tmp_path):
    import_file(db, write_doc(tmp_path, [record(name="Alpha Co")], provider="provider_a", name="a.json"))
    report = import_file(
        db, write_doc(tmp_path, [record(name="Beta Co")], provider="provider_b", name="b.json")
    )
    assert (report.inserted, report.conflicts) == (1, 0)
    assert count(db, "businesses") == 2 and count(db, "business_identifiers") == 2


def test_an_approved_identity_mapping_is_honoured(db, tmp_path):
    import_file(
        db, write_doc(tmp_path, [record(location="Springfield")], provider="provider_a", name="a.json")
    )
    business_id = db.execute("SELECT id FROM businesses").fetchone()[0]
    # A person approved that provider_b's id 'b-9' is this same business.
    db.execute(
        "INSERT INTO business_identifiers (provider, external_id, business_id, created_at) "
        "VALUES ('provider_b', 'b-9', ?, '2026-01-01T00:00:00Z')",
        (business_id,),
    )
    db.commit()
    report = import_file(
        db,
        write_doc(
            tmp_path, [record(external_id="b-9", location="Elsewhere")], provider="provider_b", name="b.json"
        ),
    )
    assert (report.inserted, report.conflicts) == (0, 1)
    assert count(db, "businesses") == 1


# --- 9 and 10. per-business rollback, isolated failures ---


def patch_observation(monkeypatch, behaviour):
    """Wrap the observation insert (it runs after the business insert) to inject failures."""
    real = importer._insert_observation
    calls = []

    def wrapper(conn, candidate, *args):
        calls.append(candidate.external_id)
        behaviour(len(calls), candidate)
        return real(conn, candidate, *args)

    monkeypatch.setattr(importer, "_insert_observation", wrapper)
    return calls


def test_a_failed_business_is_rolled_back_and_the_others_survive(db, tmp_path, monkeypatch):
    def fail_for_boom(call_number, candidate):
        if candidate.external_id == "boom":
            raise sqlite3.IntegrityError("simulated failure")

    patch_observation(monkeypatch, fail_for_boom)
    path = write_doc(
        tmp_path,
        [
            record(external_id="ok-1", name="First"),
            record(external_id="boom", name="Doomed"),
            record(external_id="ok-2", name="Third"),
        ],
    )
    report = import_file(db, path)

    assert (report.inserted, report.failed, report.status) == (2, 1, "completed")
    assert report.reconciles()
    assert (report.problems[0]["index"], report.problems[0]["code"]) == (1, "db_integrity_error")
    # "Doomed" was inserted and then rolled back together with its identifier.
    assert {row[0] for row in db.execute("SELECT name FROM businesses")} == {"First", "Third"}
    assert count(db, "business_identifiers") == 2 and count(db, "import_observations") == 2
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


# --- bounded retries ---


def busy_error(code=5):
    error = sqlite3.OperationalError("database is locked")
    error.sqlite_errorcode = code
    return error


def test_a_recoverable_busy_error_is_retried(db, tmp_path, monkeypatch):
    def busy_once(call_number, candidate):
        if call_number == 1:
            raise busy_error()

    calls = patch_observation(monkeypatch, busy_once)
    sleeps = []
    report = import_file(db, write_doc(tmp_path, [record()]), sleep=sleeps.append)
    assert (report.inserted, report.failed) == (1, 0)
    assert len(calls) == 2 and sleeps == [RETRY_BASE_DELAY]
    assert count(db, "businesses") == 1  # the rolled-back first attempt left nothing behind


def test_retries_are_bounded_and_a_persistent_lock_aborts_the_run(db, tmp_path, monkeypatch):
    def always_busy(call_number, candidate):
        raise busy_error()

    calls = patch_observation(monkeypatch, always_busy)
    sleeps = []
    path = write_doc(
        tmp_path, [record(), record(external_id="t-2", name="Two"), record(external_id="t-3", name="Three")]
    )
    report = import_file(db, path, sleep=sleeps.append)
    assert len(calls) == MAX_ATTEMPTS and len(sleeps) == MAX_ATTEMPTS - 1
    assert (report.status, report.inserted, report.failed, report.not_processed) == ("aborted", 0, 1, 2)
    assert report.problems[0]["code"] == "db_busy"
    assert report.reconciles()
    assert count(db, "businesses") == 0


def test_other_database_errors_are_not_retried(db, tmp_path, monkeypatch):
    def broken(call_number, candidate):
        raise busy_error(code=10)  # SQLITE_IOERR: not a busy or locked code

    calls = patch_observation(monkeypatch, broken)
    sleeps = []
    path = write_doc(tmp_path, [record(), record(external_id="t-2", name="Two")])
    report = import_file(db, path, sleep=sleeps.append)
    assert len(calls) == 1 and sleeps == []
    assert (report.status, report.problems[0]["code"], report.not_processed) == ("aborted", "db_error", 1)


# --- 11. foreign keys ---


def test_foreign_keys_hold_after_an_import(db):
    import_file(db, DEMO)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute("DELETE FROM businesses")


def test_importer_refuses_a_connection_without_foreign_keys(tmp_path):
    path = tmp_path / "plain.db"
    setup = connect(path)
    init_db(setup)
    setup.close()
    plain = sqlite3.connect(path)
    plain.execute("PRAGMA foreign_keys = OFF")
    try:
        with pytest.raises(RuntimeError, match="Foreign key"):
            import_file(plain, write_doc(tmp_path, [record()]))
    finally:
        plain.close()


# --- 12. original values and source metadata ---


def test_raw_values_and_source_metadata_are_preserved(db, tmp_path):
    original = record(
        name="  Raw   Name ",
        primary_domain="HTTPS://Raw.Example/",
        industry="  Spa ",
        source_url="https://directory.example/raw",
        note="unknown extra field",
    )
    path = write_doc(tmp_path, [original], provider="demo_directory", retrieved_at="2026-02-03T04:05:06Z")
    report = import_file(db, path)

    row = db.execute("SELECT * FROM import_observations").fetchone()
    assert json.loads(row["raw_json"]) == original  # exactly as received, extra field included
    assert (
        row["provider"],
        row["external_id"],
        row["source_url"],
        row["retrieved_at"],
        row["source_file"],
        row["run_id"],
    ) == (
        "demo_directory",
        "t-1",
        "https://directory.example/raw",
        "2026-02-03T04:05:06Z",
        "batch.json",
        report.run_id,
    )
    assert row["received_at"]


# --- 13. summary counts on the demonstration dataset ---


def test_demo_dataset_summary_counts_reconcile(db):
    first = import_file(db, DEMO)
    assert first.status == "completed"
    assert (
        first.total_received,
        first.inserted,
        first.duplicates_skipped,
        first.conflicts,
        first.invalid,
        first.failed,
    ) == (10, 6, 1, 1, 2, 0)
    assert first.possible_duplicates_flagged == 1 and first.pending_review_items == 2
    assert first.reconciles()
    assert {problem["index"]: problem["code"] for problem in first.problems} == {
        6: "field_conflict",
        7: "possible_duplicate",
        8: "missing_required_field",
        9: "invalid_type",
    }

    second = import_file(db, DEMO)
    assert (second.inserted, second.duplicates_skipped, second.conflicts, second.invalid) == (0, 8, 0, 2)
    assert second.reconciles()
    assert count(db, "businesses") == 6


def test_command_line_prints_and_saves_the_report(tmp_path, capsys):
    report_path = tmp_path / "report.json"
    exit_code = main([str(DEMO), "--db", str(tmp_path / "cli.db"), "--report", str(report_path)])
    printed = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert (printed["total_received"], printed["inserted"], printed["reconciles"]) == (10, 6, True)
    assert json.loads(report_path.read_text(encoding="utf-8")) == printed

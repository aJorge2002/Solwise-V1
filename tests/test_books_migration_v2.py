"""M2.2A: books.db v1 -> v2 (a nullable, owner-unique ``business_ref`` on financial workspaces).

Every database here is synthetic and lives under pytest's tmp_path (tests/conftest.py also points the
app's own books.db location at a temp file). No real financial database is ever opened, migrated or
read. The v1 databases are built from the frozen ``schema_v1.sql`` and filled with reports produced by
the real engine, so the migration is exercised on genuine v1 content.
"""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from test_books_store import OWNER_A, OWNER_B, raw, save, ticking_clock

from gambit.books_store import sqlite_repository as sr
from gambit.books_store.repository import BooksSchemaVersionError, BooksStoreError, clean_business_ref
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import TABLES, SQLiteBooksRepository

SRC = Path(sr.__file__).resolve().parents[2]
V1_SCHEMA = Path(sr.__file__).with_name("schema_v1.sql")
BIZ_1 = "biz_" + "1" * 32
BIZ_2 = "biz_" + "2" * 32
V1_WORKSPACE_COLUMNS = ["id", "owner_id", "name", "created_at"]


# ---------------------------------------------------------------- synthetic databases


def make_v1(tmp_path: Path, name: str = "books.db") -> Path:
    """A genuine v1 file: built from the frozen v1 schema, then filled (by copying) with reports saved by the
    real code in a scratch database. Two owners, several workspaces, several reports, one empty workspace."""
    seed = SQLiteBooksRepository(tmp_path / "seed" / "books.db", clock=ticking_clock())
    a_main = seed.create_workspace(OWNER_A, "Sample Co").workspace_id
    a_second = seed.create_workspace(OWNER_A, "Second Co").workspace_id
    seed.create_workspace(OWNER_A, "Empty Co")
    b_main = seed.create_workspace(OWNER_B, "Other Co").workspace_id
    save(seed, OWNER_A, a_main, "valid_two_periods.csv", "Sample Co")
    save(seed, OWNER_A, a_main, "missing_values.csv", "Sample Co")
    save(seed, OWNER_A, a_second, "explicit_zeros.csv", "Second Co")
    save(seed, OWNER_B, b_main, "valid_two_periods.csv", "Other Co")
    path = tmp_path / name
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.executescript(V1_SCHEMA.read_text(encoding="utf-8"))
        conn.execute("ATTACH DATABASE ? AS seed", (str(seed.path),))
        conn.execute("BEGIN")
        for table in TABLES:
            if table == "workspaces":
                conn.execute("INSERT INTO main.workspaces (id, owner_id, name, created_at) "
                             "SELECT id, owner_id, name, created_at FROM seed.workspaces")
            else:
                conn.execute(f"INSERT INTO main.{table} SELECT * FROM seed.{table}")
        conn.execute("COMMIT")
        conn.execute("DETACH DATABASE seed")
    finally:
        conn.close()
    return path


def dump(path: Path) -> dict[str, list[tuple]]:
    """Every row of every table in a stable order (workspaces: only the four v1 columns)."""
    with raw(path, foreign_keys=False) as conn:
        out = {}
        for table in TABLES:
            columns = ", ".join(V1_WORKSPACE_COLUMNS) if table == "workspaces" else "*"
            out[table] = conn.execute(f"SELECT {columns} FROM {table} ORDER BY rowid").fetchall()
        return out


def version(path: Path) -> int:
    with raw(path) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def workspace_columns(path: Path) -> list[str]:
    with raw(path) as conn:
        return [r[1] for r in conn.execute("PRAGMA table_info(workspaces)")]


def schema_signature(path: Path) -> dict:
    """The structure of a database: columns, indexes, foreign keys, triggers and the version."""
    with raw(path) as conn:
        tables = {t: (conn.execute(f"PRAGMA table_xinfo({t})").fetchall(),
                      conn.execute(f"PRAGMA foreign_key_list({t})").fetchall()) for t in TABLES}
        indexes = {}
        for (name, table) in conn.execute("SELECT name, tbl_name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"):
            info = conn.execute(f"PRAGMA index_xinfo({name})").fetchall()
            sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()[0]
            indexes[name] = (table, info, " ".join(sql.split()))
        triggers = {n: " ".join(s.split()) for n, s in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")}
        table_sql = {n: " ".join(s.split()) for n, s in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'")}
        return {"tables": tables, "table_sql": table_sql, "indexes": indexes, "triggers": triggers,
                "version": conn.execute("PRAGMA user_version").fetchone()[0]}


@pytest.fixture
def v1(tmp_path):
    path = make_v1(tmp_path)
    assert version(path) == 1  # (checked in detail by the first test below)
    return path


# ---------------------------------------------------------------- the fixture is trustworthy


def test_the_synthetic_v1_database_really_is_the_frozen_v1_schema_with_real_data(v1):
    assert version(v1) == 1 and workspace_columns(v1) == V1_WORKSPACE_COLUMNS
    with raw(v1) as conn:
        assert {r[1] for r in conn.execute("PRAGMA table_list") if not r[1].startswith("sqlite_")} == set(TABLES)
        assert conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'trigger'").fetchone()[0] == 9
    data = dump(v1)
    assert len(data["workspaces"]) == 4 and len(data["reports"]) == 4 and len(data["snapshot_lines"]) > 10
    assert {row[1] for row in data["workspaces"]} == {OWNER_A, OWNER_B}


# ---------------------------------------------------------------- the upgrade


def test_opening_a_v1_database_adds_a_nullable_business_ref_and_moves_it_to_v2(v1):
    SQLiteBooksRepository(v1)
    assert version(v1) == 2 and workspace_columns(v1) == V1_WORKSPACE_COLUMNS + ["business_ref"]
    with raw(v1) as conn:
        info = {r[1]: r for r in conn.execute("PRAGMA table_info(workspaces)")}
        assert info["business_ref"][2] == "TEXT" and info["business_ref"][3] == 0  # nullable
        assert conn.execute("SELECT count(*) FROM workspaces WHERE business_ref IS NOT NULL").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM workspaces").fetchone()[0] == 4


def test_every_existing_row_survives_unchanged(v1):
    before = dump(v1)
    repo = SQLiteBooksRepository(v1)
    assert dump(v1) == before  # every row of every table, byte for byte, in the same order
    for owner in (OWNER_A, OWNER_B):  # ...and it still verifies through the real read path (integrity check included)
        summaries = repo.list_reports(owner)
        assert summaries
        for summary in summaries:
            assert repo.load_records(owner, summary.report_id) is not None
    names = {w.name: w.business_ref for w in repo.list_workspaces(OWNER_A)}
    assert names == {"Sample Co": None, "Second Co": None, "Empty Co": None}  # unlinked workspaces stay unlinked
    assert [w.name for w in repo.list_workspaces(OWNER_B)] == ["Other Co"]


def test_existing_unlinked_workspaces_keep_working_with_the_existing_interfaces(v1):
    service = BooksService(SQLiteBooksRepository(v1), clock=ticking_clock())
    sample = next(w for w in service.list_workspaces(OWNER_A) if w.name == "Sample Co")
    before = len(service.list_reports(OWNER_A, sample.workspace_id))
    from books_support import load

    outcome = service.analyze_and_save(OWNER_A, sample.workspace_id, load("mismatched_periods.csv"), business_label="Sample Co")
    assert outcome is not None and outcome.saved and not outcome.duplicate
    assert len(service.list_reports(OWNER_A, sample.workspace_id)) == before + 1
    duplicate = service.analyze_and_save(OWNER_A, sample.workspace_id, load("mismatched_periods.csv"), business_label="Sample Co")
    assert duplicate.duplicate and duplicate.report_id == outcome.report_id  # de-duplication is unchanged
    assert service.analyze_and_save(OWNER_B, sample.workspace_id, load("valid_two_periods.csv")) is None  # still not B's workspace


def test_a_migrated_database_has_exactly_the_structure_of_a_fresh_v2_database(v1, tmp_path):
    SQLiteBooksRepository(v1)
    SQLiteBooksRepository(tmp_path / "fresh.db")
    assert schema_signature(v1) == schema_signature(tmp_path / "fresh.db")


def test_a_fresh_database_is_v2_with_the_link_column_unique_index_and_immutability_trigger(tmp_path):
    repo = SQLiteBooksRepository(tmp_path / "fresh.db")
    sig = schema_signature(repo.path)
    assert sig["version"] == 2 == sr.BOOKS_SCHEMA_VERSION and len(TABLES) == 9
    assert "ux_workspaces_business" in sig["indexes"] and "workspaces_business_fixed" in sig["triggers"] and len(sig["triggers"]) == 10
    assert "UNIQUE" in sig["indexes"]["ux_workspaces_business"][2] and "WHERE business_ref IS NOT NULL" in sig["indexes"]["ux_workspaces_business"][2]


def test_opening_again_changes_nothing(v1):
    SQLiteBooksRepository(v1)
    first_sig, first_data = schema_signature(v1), dump(v1)
    for _ in range(3):
        SQLiteBooksRepository(v1)
    assert schema_signature(v1) == first_sig and dump(v1) == first_data and version(v1) == 2


# ---------------------------------------------------------------- recovery: nothing half-migrated, ever


def test_a_failed_step_rolls_everything_back_and_a_retry_succeeds(v1, monkeypatch):
    before_data, before_sig = dump(v1), schema_signature(v1)
    steps = sr._V1_TO_V2_STEPS
    monkeypatch.setattr(sr, "_V1_TO_V2_STEPS", steps[:2] + ("THIS IS NOT SQL",) + steps[2:])
    with pytest.raises(BooksStoreError):
        SQLiteBooksRepository(v1)
    assert version(v1) == 1 and workspace_columns(v1) == V1_WORKSPACE_COLUMNS  # the version, column and index all rolled back
    assert dump(v1) == before_data and schema_signature(v1) == before_sig
    monkeypatch.undo()
    SQLiteBooksRepository(v1)  # the retry just works
    assert version(v1) == 2 and dump(v1) == before_data


def test_a_crash_in_the_middle_of_the_upgrade_leaves_an_intact_v1_file(v1):
    before_data, before_sig = dump(v1), schema_signature(v1)
    child = f"""
import os, sys
sys.path.insert(0, {str(SRC)!r})
from gambit.books_store import sqlite_repository as sr

class Crash(tuple):
    def __iter__(self):  # die abruptly (no rollback, no cleanup) after two steps have run inside the transaction
        for i, step in enumerate(tuple.__iter__(self)):
            if i == 2:
                os._exit(3)
            yield step

sr._V1_TO_V2_STEPS = Crash(sr._V1_TO_V2_STEPS)
sr.SQLiteBooksRepository({str(v1)!r})
"""
    result = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, timeout=60)
    assert result.returncode == 3, result.stderr  # it really died mid-upgrade
    assert version(v1) == 1 and workspace_columns(v1) == V1_WORKSPACE_COLUMNS  # SQLite's journal undid the partial work
    assert dump(v1) == before_data and schema_signature(v1) == before_sig
    repo = SQLiteBooksRepository(v1)  # and the next start upgrades it normally
    assert version(v1) == 2 and dump(v1) == before_data and repo.list_reports(OWNER_A)


def test_two_processes_starting_together_upgrade_the_file_exactly_once(v1):
    before = dump(v1)
    errors: list[BaseException] = []
    barrier = threading.Barrier(6)

    def start():
        try:
            barrier.wait()
            SQLiteBooksRepository(v1)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=start) for _ in range(6)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert errors == [] and version(v1) == 2 and dump(v1) == before
    assert workspace_columns(v1).count("business_ref") == 1


def test_a_backup_taken_before_the_upgrade_stays_a_valid_v1_file_and_can_be_restored(v1, tmp_path):
    backup = tmp_path / "books.v1.backup"
    shutil.copyfile(v1, backup)
    original_bytes, before = backup.read_bytes(), dump(v1)
    repo = SQLiteBooksRepository(v1)
    repo.create_workspace(OWNER_A, "Added after the upgrade", BIZ_1)  # the live file moves on
    assert backup.read_bytes() == original_bytes and version(backup) == 1  # the backup was never touched
    shutil.copyfile(backup, v1)  # restore it
    assert version(v1) == 1 and dump(v1) == before
    restored = SQLiteBooksRepository(v1)  # it upgrades again, without the post-upgrade workspace
    assert version(v1) == 2 and dump(v1) == before
    assert restored.get_workspace_for_business(OWNER_A, BIZ_1) is None


# ---------------------------------------------------------------- files that are not an upgradable books.db are refused untouched


def test_a_v1_looking_file_with_the_wrong_tables_is_refused_and_not_modified(v1):
    with raw(v1) as conn:
        conn.execute("ALTER TABLE reports RENAME TO reports_old")
    before = v1.read_bytes()
    with pytest.raises(BooksSchemaVersionError):
        SQLiteBooksRepository(v1)
    assert v1.read_bytes() == before


def test_a_v1_file_whose_workspaces_already_differ_is_refused_and_not_modified(v1):
    with raw(v1) as conn:
        conn.execute("ALTER TABLE workspaces ADD COLUMN business_ref TEXT")  # someone already half-did it by hand
    before = v1.read_bytes()
    with pytest.raises(BooksSchemaVersionError):
        SQLiteBooksRepository(v1)
    assert v1.read_bytes() == before and version(v1) == 1


def test_a_future_version_is_refused_and_not_modified(v1):
    with raw(v1) as conn:
        conn.execute("PRAGMA user_version = 3")
    before = v1.read_bytes()
    with pytest.raises(BooksSchemaVersionError):
        SQLiteBooksRepository(v1)
    assert v1.read_bytes() == before


@pytest.mark.parametrize("damage", ["DROP INDEX ux_workspaces_business", "DROP TRIGGER workspaces_business_fixed"])
def test_a_v2_file_missing_its_uniqueness_index_or_trigger_is_refused(tmp_path, damage):
    repo = SQLiteBooksRepository(tmp_path / "books.db")
    with raw(repo.path) as conn:
        conn.execute(damage)  # without the index the one-workspace-per-business rule would silently be gone
    with pytest.raises(BooksSchemaVersionError):
        SQLiteBooksRepository(repo.path)


# ---------------------------------------------------------------- the business link: values, uniqueness, ownership


@pytest.fixture
def repo(tmp_path):
    return SQLiteBooksRepository(tmp_path / "books.db", clock=ticking_clock())


def test_a_workspace_can_be_created_linked_to_a_business_and_found_by_it(repo):
    linked = repo.create_workspace(OWNER_A, "Harbor Yoga financials", BIZ_1)
    assert linked.business_ref == BIZ_1
    found = repo.get_workspace_for_business(OWNER_A, BIZ_1)
    assert found == linked and repo.get_workspace(OWNER_A, linked.workspace_id).business_ref == BIZ_1
    assert [w.business_ref for w in repo.list_workspaces(OWNER_A)] == [BIZ_1]
    assert repo.get_workspace_for_business(OWNER_A, BIZ_2) is None  # an unlinked business has none


def test_unlinked_workspaces_are_unlimited_and_stay_unlinked(repo):
    first, second = repo.create_workspace(OWNER_A, "One"), repo.create_workspace(OWNER_A, "Two")
    assert first.business_ref is None and second.business_ref is None and first.workspace_id != second.workspace_id


def test_an_owner_cannot_have_two_workspaces_for_one_business(repo):
    repo.create_workspace(OWNER_A, "First", BIZ_1)
    with pytest.raises(BooksStoreError):
        repo.create_workspace(OWNER_A, "Second", BIZ_1)
    assert len(repo.list_workspaces(OWNER_A)) == 1
    with raw(repo.path) as conn, pytest.raises(sqlite3.IntegrityError):  # and the DATABASE enforces it, not just the code
        conn.execute("INSERT INTO workspaces (id, owner_id, name, created_at, business_ref) VALUES (?, ?, 'x', 't', ?)",
                     ("a" * 32, OWNER_A, BIZ_1))


def test_different_owners_may_link_the_same_business_and_never_see_each_others(repo):
    mine = repo.create_workspace(OWNER_A, "Mine", BIZ_1)
    theirs = repo.create_workspace(OWNER_B, "Theirs", BIZ_1)
    assert mine.workspace_id != theirs.workspace_id
    assert repo.get_workspace_for_business(OWNER_A, BIZ_1).workspace_id == mine.workspace_id
    assert repo.get_workspace_for_business(OWNER_B, BIZ_1).workspace_id == theirs.workspace_id
    assert repo.get_workspace(OWNER_B, mine.workspace_id) is None  # B cannot open A's linked workspace by id
    only_a = repo.create_workspace(OWNER_A, "Only A", BIZ_2)
    assert repo.get_workspace_for_business(OWNER_B, BIZ_2) is None and only_a.business_ref == BIZ_2


@pytest.mark.parametrize("bad", ["", " ", "biz 1", "biz/1", "biz_1;DROP TABLE workspaces", "'", "x" * 65, "biz\n1", "bíz", None, 7, b"biz_1"])
def test_only_well_formed_business_references_are_accepted(repo, bad):
    with pytest.raises((ValueError, TypeError)):
        clean_business_ref(bad)
    if bad is not None:  # None is not a bad reference for create_workspace: it means "a standalone workspace"
        with pytest.raises((ValueError, TypeError)):
            repo.create_workspace(OWNER_A, "Bad", bad)
    with pytest.raises((ValueError, TypeError)):
        repo.get_workspace_for_business(OWNER_A, bad)
    assert repo.list_workspaces(OWNER_A) == []


@pytest.mark.parametrize("how", ["fresh", "upgraded"])
def test_the_database_itself_rejects_a_malformed_reference(tmp_path, how):
    path = SQLiteBooksRepository(tmp_path / "fresh.db").path if how == "fresh" else SQLiteBooksRepository(make_v1(tmp_path)).path
    for bad in ("", "has space", "x" * 65, "semi;colon", "quote'"):
        with raw(path) as conn, pytest.raises(sqlite3.IntegrityError):  # the CHECK exists in both a fresh and an upgraded file
            conn.execute("INSERT INTO workspaces (id, owner_id, name, created_at, business_ref) VALUES (?, ?, 'x', 't', ?)",
                         ("b" * 32, OWNER_A, bad))


def test_a_link_is_permanent_it_cannot_be_changed_cleared_or_added_later(repo):
    linked = repo.create_workspace(OWNER_A, "Linked", BIZ_1)
    unlinked = repo.create_workspace(OWNER_A, "Unlinked")
    with raw(repo.path) as conn:
        for sql, args in (("UPDATE workspaces SET business_ref = ? WHERE id = ?", (BIZ_2, linked.workspace_id)),
                          ("UPDATE workspaces SET business_ref = NULL WHERE id = ?", (linked.workspace_id,)),
                          ("UPDATE workspaces SET business_ref = ? WHERE id = ?", (BIZ_2, unlinked.workspace_id))):
            with pytest.raises(sqlite3.DatabaseError):
                conn.execute(sql, args)
    assert repo.get_workspace_for_business(OWNER_A, BIZ_1).workspace_id == linked.workspace_id
    assert repo.get_workspace(OWNER_A, unlinked.workspace_id).business_ref is None


def test_get_or_create_is_idempotent_and_never_renames_or_relinks(repo):
    first = repo.get_or_create_workspace_for_business(OWNER_A, BIZ_1, "Harbor Yoga")
    again = repo.get_or_create_workspace_for_business(OWNER_A, BIZ_1, "A different name")
    assert again.workspace_id == first.workspace_id and again.name == "Harbor Yoga"
    other = repo.get_or_create_workspace_for_business(OWNER_B, BIZ_1, "Harbor Yoga")
    assert other.workspace_id != first.workspace_id  # per owner
    assert len(repo.list_workspaces(OWNER_A)) == 1 and len(repo.list_workspaces(OWNER_B)) == 1


def test_concurrent_get_or_create_for_one_business_makes_exactly_one_workspace(tmp_path):
    path = tmp_path / "books.db"
    SQLiteBooksRepository(path)
    ids, errors = [], []
    barrier = threading.Barrier(8)

    def work():
        try:
            repo = SQLiteBooksRepository(path)  # each thread has its own repository, like separate requests
            barrier.wait()
            ids.append(repo.get_or_create_workspace_for_business(OWNER_A, BIZ_1, "Harbor Yoga").workspace_id)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert errors == [] and len(ids) == 8 and len(set(ids)) == 1
    with raw(path) as conn:
        assert conn.execute("SELECT count(*) FROM workspaces WHERE owner_id = ? AND business_ref = ?", (OWNER_A, BIZ_1)).fetchone()[0] == 1


def test_every_lookup_requires_a_valid_owner_id(repo):
    for bad in ("", " ", None, "x" * 129):
        with pytest.raises((ValueError, TypeError)):
            repo.get_workspace_for_business(bad, BIZ_1)
        with pytest.raises((ValueError, TypeError)):
            repo.get_or_create_workspace_for_business(bad, BIZ_1, "n")


def test_reports_saved_into_a_linked_workspace_are_listed_for_it_and_deleting_it_frees_the_link(repo):
    linked = repo.create_workspace(OWNER_A, "Harbor Yoga", BIZ_1)
    other = repo.create_workspace(OWNER_A, "Unlinked")
    saved = save(repo, OWNER_A, linked.workspace_id, "valid_two_periods.csv")
    save(repo, OWNER_A, other.workspace_id, "missing_values.csv")
    assert [r.report_id for r in repo.list_reports(OWNER_A, linked.workspace_id)] == [saved.report_id]
    assert len(repo.list_reports(OWNER_A)) == 2  # the owner-wide list is unchanged
    assert not repo.delete_workspace(OWNER_B, linked.workspace_id).found  # B cannot delete it
    assert repo.get_workspace_for_business(OWNER_A, BIZ_1) is not None
    assert repo.delete_workspace(OWNER_A, linked.workspace_id).found
    assert repo.get_workspace_for_business(OWNER_A, BIZ_1) is None and repo.load_records(OWNER_A, saved.report_id) is None
    assert repo.create_workspace(OWNER_A, "Harbor Yoga again", BIZ_1).workspace_id != linked.workspace_id  # the business can be linked afresh
    assert len(repo.list_reports(OWNER_A)) == 1  # the unlinked workspace's report is untouched


def test_the_service_offers_the_same_lookups_and_still_refuses_foreign_workspaces(tmp_path):
    from books_support import load

    service = BooksService(SQLiteBooksRepository(tmp_path / "books.db", clock=ticking_clock()), clock=ticking_clock())
    assert service.find_workspace_for_business(OWNER_A, BIZ_1) is None  # a lookup never creates anything
    assert service.list_workspaces(OWNER_A) == []
    workspace = service.workspace_for_business(OWNER_A, BIZ_1, "Harbor Yoga")
    assert service.workspace_for_business(OWNER_A, BIZ_1, "x").workspace_id == workspace.workspace_id
    assert service.find_workspace_for_business(OWNER_A, BIZ_1).workspace_id == workspace.workspace_id
    outcome = service.analyze_and_save(OWNER_A, workspace.workspace_id, load("valid_two_periods.csv"), business_label="Harbor Yoga")
    assert outcome is not None and outcome.saved and service.get_report(OWNER_A, outcome.report_id) is not None
    assert service.analyze_and_save(OWNER_B, workspace.workspace_id, load("valid_two_periods.csv")) is None  # not B's
    assert service.get_report(OWNER_B, outcome.report_id) is None and service.find_workspace_for_business(OWNER_B, BIZ_1) is None

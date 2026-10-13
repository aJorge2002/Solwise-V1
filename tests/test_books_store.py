"""Phase 3 persistence: books.db schema (v2 since M2.2A; the v1 -> v2 upgrade is in test_books_migration_v2.py),
the SQLite repository, integrity and deletion.

All data is synthetic. Every database lives under pytest's tmp_path; the main gambit.db is
never opened.
"""

from __future__ import annotations

import itertools
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import pytest

from books_support import FIXTURES, PA, PB, build, load, pnl_rows, row
from gambit.books.contracts import Money
from gambit.books.report import analyze_csv, build_report, to_json
from gambit.books_store.records import records_from_analysis, sha256_text
from gambit.books_store.repository import (
    BooksIntegrityError,
    BooksSchemaVersionError,
    BooksStoreError,
    DeletionScope,
)
from gambit.books_store.sqlite_repository import (
    BOOKS_DB_PATH_ENV_VAR,
    TABLES,
    SQLiteBooksRepository,
    default_books_db_path,
    resolve_books_db_path,
)
from gambit.db.connection import UnsafeDatabasePathError

FIXED = "2025-01-01T00:00:00+00:00"
OWNER_A = "00000000-0000-4000-8000-00000000000a"
OWNER_B = "00000000-0000-4000-8000-00000000000b"
STORABLE = ["valid_two_periods.csv", "missing_values.csv", "mismatched_periods.csv",
            "explicit_zeros.csv", "repeated_lines.csv"]
BLOCKED = ["incorrect_totals.csv", "unsupported_currency.csv", "ambiguous_categories.csv", "malformed.csv"]
BASE = dict(revenue=10_000_00, adjustments=0, cogs=2_000_00, opex=3_000_00,
            other_income=0, other_expense=0, tax=500_00)


def ticking_clock():
    counter = itertools.count()

    def now() -> str:
        n = next(counter)
        return f"2025-01-01T{n // 3600:02d}:{n // 60 % 60:02d}:{n % 60:02d}+00:00"

    return now


@pytest.fixture
def repo(tmp_path):
    return SQLiteBooksRepository(tmp_path / "books.db", clock=ticking_clock())


@contextmanager
def raw(path, *, foreign_keys: bool = True):
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'}")
        yield conn
    finally:
        conn.close()


def counts(path) -> dict[str, int]:
    with raw(path) as conn:
        return {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in TABLES}


def report_json(analysis, label: str = "Test Co") -> str:
    return to_json(build_report(analysis, business_label=label, generated_at=FIXED))


def save(repo, owner, workspace_id, analysis_or_name, label: str = "Test Co"):
    analysis = analysis_or_name
    if isinstance(analysis_or_name, str):
        analysis = analyze_csv(load(analysis_or_name))
    return repo.save_analysis(owner, workspace_id, analysis, report_json(analysis, label))


def workspace(repo, owner=OWNER_A, name="Sample Co") -> str:
    return repo.create_workspace(owner, name).workspace_id


def snapshot_id_of(repo, report_id) -> str:
    with raw(repo.path) as conn:
        return conn.execute("SELECT snapshot_id FROM reports WHERE id = ?", (report_id,)).fetchone()[0]


# ---------------------------------------------------------------- schema and location


def test_new_database_has_exactly_the_current_schema(repo):
    with raw(repo.path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2  # v2: v1 plus workspaces.business_ref
        tables = {r[1]: r[5] for r in conn.execute("PRAGMA table_list") if not r[1].startswith("sqlite_")}
        triggers = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")]
        for table in TABLES:
            columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            assert "owner_id" in columns, table
    assert set(tables) == set(TABLES) and len(TABLES) == 9
    assert all(strict == 1 for strict in tables.values())  # STRICT typing everywhere
    assert len(triggers) == 10  # v1's nine, plus the one that makes a workspace's business link permanent


def test_reopening_an_existing_database_keeps_its_data(repo):
    ws = workspace(repo)
    saved = save(repo, OWNER_A, ws, "valid_two_periods.csv")
    reopened = SQLiteBooksRepository(repo.path)
    assert reopened.load_records(OWNER_A, saved.report_id) is not None
    assert counts(repo.path)["reports"] == 1


def test_foreign_keys_cascade_or_block_and_never_set_null(repo):
    with raw(repo.path) as conn:
        for table in TABLES:
            keys = conn.execute(f"PRAGMA foreign_key_list({table})").fetchall()
            for key in keys:
                assert key[5] == "NO ACTION", (table, key)  # on_update
                assert key[6] in ("CASCADE", "NO ACTION"), (table, key)  # on_delete: never SET NULL
            if table != "workspaces":
                owner_keys = {(k[2], k[3]) for k in keys if k[4] == "owner_id"}
                assert owner_keys, f"{table} has no composite owner foreign key"


def test_refuses_another_applications_database(tmp_path):
    main_like = tmp_path / "gambit.db"
    with raw(main_like) as conn:
        conn.execute("CREATE TABLE businesses (id TEXT PRIMARY KEY)")
        conn.execute("PRAGMA user_version = 3")
    with pytest.raises(BooksSchemaVersionError):
        SQLiteBooksRepository(main_like)
    unknown = tmp_path / "other.db"
    with raw(unknown) as conn:
        conn.execute("CREATE TABLE notes (id TEXT)")
    with pytest.raises(BooksSchemaVersionError):
        SQLiteBooksRepository(unknown)
    with raw(unknown) as conn:  # the refused file was not modified
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")] == ["notes"]


def test_refuses_a_v1_file_with_missing_tables(repo):
    with raw(repo.path) as conn:
        conn.execute("DROP TABLE finding_refs")
    with pytest.raises(BooksSchemaVersionError):
        SQLiteBooksRepository(repo.path)


def test_refuses_the_main_gambit_db_path(tmp_path, monkeypatch):
    main = tmp_path / "gambit.db"
    monkeypatch.setenv("GAMBIT_DB_PATH", str(main))
    with pytest.raises(BooksStoreError):
        SQLiteBooksRepository(main)
    assert not main.exists()


def test_refuses_a_onedrive_location(tmp_path):
    target = tmp_path / "OneDrive" / "books.db"
    with pytest.raises(UnsafeDatabasePathError):
        SQLiteBooksRepository(target)
    assert not target.parent.exists()


def test_default_location_is_beside_gambit_db_and_can_be_overridden(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.delenv(BOOKS_DB_PATH_ENV_VAR, raising=False)
    monkeypatch.delenv("GAMBIT_DB_PATH", raising=False)
    assert default_books_db_path() == tmp_path / "local" / "Gambit" / "books.db"
    assert resolve_books_db_path() == (tmp_path / "local" / "Gambit" / "books.db").resolve()
    monkeypatch.setenv(BOOKS_DB_PATH_ENV_VAR, str(tmp_path / "custom.db"))
    assert resolve_books_db_path() == (tmp_path / "custom.db").resolve()


def test_an_explicit_path_never_touches_the_main_application_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.delenv("GAMBIT_DB_PATH", raising=False)
    repo = SQLiteBooksRepository(tmp_path / "isolated" / "books.db")
    save(repo, OWNER_A, workspace(repo), "valid_two_periods.csv")
    assert not (tmp_path / "local").exists()


def test_connections_enforce_foreign_keys_and_secure_delete(repo):
    with repo._transaction(write=False) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1


# ---------------------------------------------------------------- save and reload


def test_saved_report_reloads_byte_for_byte(repo):
    analysis = analyze_csv(load("valid_two_periods.csv"))
    text = report_json(analysis, "Sample Co (synthetic data)")
    saved = repo.save_analysis(OWNER_A, workspace(repo), analysis, text)
    assert saved.created
    stored = repo.load_records(OWNER_A, saved.report_id).report.report_json
    assert stored == text
    assert stored.encode("utf-8") == (FIXTURES / "expected_two_period_report.json").read_bytes()


@pytest.mark.parametrize("name", STORABLE)
def test_reloaded_rows_equal_the_rows_built_from_the_analysis(repo, name):
    analysis = analyze_csv(load(name))
    text = report_json(analysis)
    saved = repo.save_analysis(OWNER_A, workspace(repo), analysis, text)
    assert repo.load_records(OWNER_A, saved.report_id) == records_from_analysis(analysis, text)


def test_money_round_trips_exactly_as_integer_minor_units(repo):
    analysis = analyze_csv(load("valid_two_periods.csv"))
    saved = repo.save_analysis(OWNER_A, workspace(repo), analysis, report_json(analysis))
    sid = snapshot_id_of(repo, saved.report_id)
    with raw(repo.path) as conn:
        stored = {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT metric_id, value_minor, typeof(value_minor) FROM metrics "
            "WHERE snapshot_id = ? AND value_kind = 'money' AND status = 'ok'", (sid,))}
        line_types = {r[0] for r in conn.execute(
            "SELECT typeof(amount_minor) FROM snapshot_lines WHERE snapshot_id = ?", (sid,))}
    engine = {m.metric_id: m.value.minor for m in analysis.metrics
              if m.value_kind.value == "money" and m.status.value == "ok"}
    assert {k: v[0] for k, v in stored.items()} == engine
    assert {v[1] for v in stored.values()} == {"integer"} and line_types == {"integer"}
    assert stored["net_profit.v1:" + PA][0] == 24_000_00


def test_largest_supported_amounts_round_trip_exactly(repo):
    big = 999_999_999_999_999  # $9,999,999,999,999.99, the engine's per-line ceiling
    analysis = analyze_csv(build(pnl_rows(**{**BASE, "revenue": big, "cogs": big - 1})))
    saved = repo.save_analysis(OWNER_A, workspace(repo), analysis, report_json(analysis))
    records = repo.load_records(OWNER_A, saved.report_id)
    revenue = next(m for m in records.metrics if m.metric_id == "total_revenue.v1:" + PB)
    assert revenue.value_minor == big
    assert next(m for m in records.metrics if m.metric_id == "gross_profit.v1:" + PB).value_minor == 1


def test_explicit_zero_and_missing_values_stay_distinct(repo):
    ws = workspace(repo)
    zeros = save(repo, OWNER_A, ws, "explicit_zeros.csv")
    missing = save(repo, OWNER_A, ws, "missing_values.csv")
    with raw(repo.path) as conn:
        zero_rows = conn.execute(
            "SELECT value_state, amount_minor, typeof(amount_minor) FROM snapshot_lines "
            "WHERE snapshot_id = ? AND account_label = 'Direct costs (none: services only)'",
            (snapshot_id_of(repo, zeros.report_id),)).fetchall()
        blank_rows = conn.execute(
            "SELECT value_state, amount_minor FROM snapshot_lines WHERE snapshot_id = ? AND line_id = 'L00005'",
            (snapshot_id_of(repo, missing.report_id),)).fetchall()
        cogs = conn.execute(
            "SELECT status, value_minor, reason FROM metrics WHERE snapshot_id = ? AND metric_id = ?",
            (snapshot_id_of(repo, missing.report_id), "cost_of_goods_sold.v1:" + PA)).fetchone()
    assert zero_rows == [("explicit_zero", 0, "integer")]
    assert blank_rows == [("blank", None)]
    assert cogs[0] == "missing" and cogs[1] is None and "not zero" in cogs[2]
    zero_report = {m.metric_id: m for m in repo.load_records(OWNER_A, zeros.report_id).metrics}
    assert zero_report["cost_of_goods_sold.v1:" + PB].value_minor == 0


def test_fractional_cents_are_never_rounded_into_storage(repo):
    ws = workspace(repo)
    only_bad = analyze_csv(build([row("Sales", "Revenue", "10.005")]))
    with pytest.raises(BooksStoreError, match="Blocked"):
        repo.save_analysis(OWNER_A, ws, only_bad, report_json(only_bad))
    assert counts(repo.path)["snapshots"] == 0

    mixed = analyze_csv(build(
        pnl_rows(**BASE, start="2023-01-01", end="2023-12-31")
        + pnl_rows(**BASE) + [row("Bank fee", "Operating expenses", "10.005")]
    ))
    assert mixed.result_status.value == "partial"
    saved = repo.save_analysis(OWNER_A, ws, mixed, report_json(mixed))
    records = repo.load_records(OWNER_A, saved.report_id)
    bad_line = next(l for l in records.lines if l.account_label == "Bank fee")
    assert bad_line.value_state == "unparseable" and bad_line.amount_minor is None
    blocked = next(p for p in records.periods if p.period_id == PB)
    assert blocked.status == "blocked" and "EXCESS_PRECISION" in blocked.blocked_by
    assert all(m.value_minor is None and m.ratio_numerator is None
               for m in records.metrics if m.period_id == PB and m.comparison_period_id is None)

    with pytest.raises(TypeError):
        Money(Decimal("10.005"), "USD")  # a non-integer amount cannot even be constructed


def test_ratios_keep_their_exact_fraction_and_a_documented_rounded_projection(repo):
    analysis = analyze_csv(load("valid_two_periods.csv"))
    saved = repo.save_analysis(OWNER_A, workspace(repo), analysis, report_json(analysis))
    with raw(repo.path) as conn:
        num, den, micros = conn.execute(
            "SELECT ratio_numerator, ratio_denominator, ratio_rounded_micros FROM metrics "
            "WHERE snapshot_id = ? AND metric_id = ?",
            (snapshot_id_of(repo, saved.report_id), "gross_margin.v1:" + PA)).fetchone()
    assert (num, den, micros) == (60_000_00, 95_000_00, 631_579)
    assert Fraction(num, den) == Fraction(12, 19)  # full precision kept
    assert round(Fraction(num, den) * 10**6) == micros  # the projection is the half-even rounding
    stored = repo.load_records(OWNER_A, saved.report_id)
    metric = next(m for m in json.loads(stored.report.report_json)["metrics"]
                  if m["id"] == "gross_margin.v1:" + PA)
    assert metric["value_exact"] == "6000000/9500000" and metric["value"] == "0.631579"


def test_inexact_or_inconsistent_ratios_are_refused(repo):
    ws = workspace(repo)
    analysis = analyze_csv(load("valid_period_a.csv"))
    index = next(i for i, m in enumerate(analysis.metrics) if m.formula_id == "gross_margin.v1")
    for bad in (
        replace(analysis.metrics[index], value=Decimal("0.6315789")),  # 7 places
        replace(analysis.metrics[index], exact=(60_000_01, 95_000_00)),  # fraction disagrees
        replace(analysis.metrics[index], exact=None),  # exact fraction missing
    ):
        metrics = analysis.metrics[:index] + (bad,) + analysis.metrics[index + 1:]
        tampered = replace(analysis, metrics=metrics)
        with pytest.raises(BooksStoreError):
            repo.save_analysis(OWNER_A, ws, tampered, report_json(analysis))
    assert counts(repo.path)["snapshots"] == 0


def test_an_unstorable_value_rolls_back_the_whole_save(repo):
    ws = workspace(repo)
    analysis = analyze_csv(load("valid_period_a.csv"))
    index = next(i for i, m in enumerate(analysis.metrics) if m.formula_id == "net_profit.v1")
    huge = replace(analysis.metrics[index], value=Money(2**63, "USD"))  # beyond a 64-bit integer
    tampered = replace(analysis, metrics=analysis.metrics[:index] + (huge,) + analysis.metrics[index + 1:])
    with pytest.raises(BooksStoreError, match="Nothing was saved") as caught:
        repo.save_analysis(OWNER_A, ws, tampered, report_json(tampered))
    assert isinstance(caught.value.__cause__, OverflowError)
    assert counts(repo.path) == {**dict.fromkeys(TABLES, 0), "workspaces": 1}


@pytest.mark.parametrize("name", BLOCKED)
def test_blocked_analyses_are_never_stored(repo, name):
    analysis = analyze_csv(load(name))
    with pytest.raises(BooksStoreError, match="Blocked analyses are not stored"):
        repo.save_analysis(OWNER_A, workspace(repo), analysis, report_json(analysis))
    assert counts(repo.path)["snapshots"] == 0


def test_a_report_that_does_not_match_its_analysis_is_refused(repo):
    ws = workspace(repo)
    a = analyze_csv(load("valid_period_a.csv"))
    b = analyze_csv(load("valid_period_b.csv"))
    with pytest.raises(BooksStoreError):
        repo.save_analysis(OWNER_A, ws, a, report_json(b))
    edited = report_json(a).replace('"24000.00"', '"24000.01"', 1)
    with pytest.raises(BooksStoreError):
        repo.save_analysis(OWNER_A, ws, a, edited)
    with pytest.raises(BooksStoreError):
        repo.save_analysis(OWNER_A, ws, a, "not json")
    assert counts(repo.path)["snapshots"] == 0


def test_identical_content_is_stored_once_per_workspace(repo):
    ws1, ws2 = workspace(repo), workspace(repo, name="Second")
    first = save(repo, OWNER_A, ws1, "valid_two_periods.csv")
    again = save(repo, OWNER_A, ws1, "valid_two_periods.csv", label="Another label")
    assert first.created and not again.created and again.report_id == first.report_id
    other_workspace = save(repo, OWNER_A, ws2, "valid_two_periods.csv")
    other_owner = save(repo, OWNER_B, workspace(repo, OWNER_B), "valid_two_periods.csv")
    assert other_workspace.created and other_owner.created
    assert len({first.report_id, other_workspace.report_id, other_owner.report_id}) == 3
    assert counts(repo.path)["reports"] == 3


# ---------------------------------------------------------------- owner isolation


def test_other_owners_cannot_read_list_save_into_or_delete(repo):
    ws = workspace(repo)
    saved = save(repo, OWNER_A, ws, "valid_two_periods.csv")
    analysis = analyze_csv(load("valid_period_b.csv"))
    assert repo.get_workspace(OWNER_B, ws) is None
    assert repo.list_workspaces(OWNER_B) == []
    assert repo.list_reports(OWNER_B) == [] and repo.list_reports(OWNER_B, ws) == []
    assert repo.load_records(OWNER_B, saved.report_id) is None
    content_hash = repo.load_records(OWNER_A, saved.report_id).snapshot.content_hash
    assert repo.find_report_id(OWNER_B, ws, content_hash) is None
    assert repo.save_analysis(OWNER_B, ws, analysis, report_json(analysis)) is None
    assert repo.delete_report(OWNER_B, saved.report_id).found is False
    assert repo.delete_workspace(OWNER_B, ws).found is False
    assert repo.load_records(OWNER_A, saved.report_id) is not None
    assert counts(repo.path)["reports"] == 1 and counts(repo.path)["workspaces"] == 1


def test_the_database_rejects_rows_that_cross_owners(repo):
    ws_a = workspace(repo)
    ws_b = workspace(repo, OWNER_B)
    saved = save(repo, OWNER_A, ws_a, "valid_period_a.csv")
    sid = snapshot_id_of(repo, saved.report_id)
    with raw(repo.path) as conn:
        with pytest.raises(sqlite3.IntegrityError):  # child row under another owner's snapshot
            conn.execute(
                "INSERT INTO findings (snapshot_id, owner_id, finding_id, seq, classification, status, "
                "text, limitations) VALUES (?, ?, 'F900', 900, 'CALCULATION', 'verified', 't', '[]')",
                (sid, OWNER_B))
        with pytest.raises(sqlite3.IntegrityError):  # snapshot in another owner's workspace
            conn.execute(
                "INSERT INTO snapshots SELECT ?, owner_id, ?, snapshot_key, content_hash, schema_version, "
                "parser_version, validation_state, currency, unit_scale, source_kind, source_sha256, "
                "record_count, owner_confirmation, unrecognized_columns, created_at FROM snapshots WHERE id = ?",
                ("f" * 32, ws_b, sid))
        with pytest.raises(sqlite3.IntegrityError):  # period claimed by another owner
            conn.execute(
                "INSERT INTO snapshot_periods (snapshot_id, owner_id, period_id, seq, start_date, end_date, "
                "period_type, accounting_basis, status, blocked_by) "
                "VALUES (?, ?, 'P2030-01-01_2030-12-31', 99, '2030-01-01', '2030-12-31', 'year', 'cash', "
                "'analyzed', '[]')",
                (sid, OWNER_B))
        with pytest.raises(sqlite3.IntegrityError):  # evidence edge claimed by another owner
            conn.execute(
                "INSERT INTO metric_inputs (snapshot_id, owner_id, metric_id, seq, line_id) "
                "VALUES (?, ?, ?, 99, 'L00002')",
                (sid, OWNER_B, "total_revenue.v1:" + PA))


@pytest.mark.parametrize("bad_id", ["", "x", "../../books.db", "A" * 32, "0" * 31, "0" * 33, None, 123])
def test_malformed_ids_are_simply_not_found(repo, bad_id):
    save(repo, OWNER_A, workspace(repo), "valid_period_a.csv")
    assert repo.get_workspace(OWNER_A, bad_id) is None
    assert repo.load_records(OWNER_A, bad_id) is None
    if bad_id is not None:  # None means "no workspace filter" for listing
        assert repo.list_reports(OWNER_A, bad_id) == []
    assert repo.delete_report(OWNER_A, bad_id).found is False
    assert repo.delete_workspace(OWNER_A, bad_id).found is False


@pytest.mark.parametrize("bad_owner", ["", " ", "a b", "x\x00y", "a" * 129, None, 7])
def test_every_operation_requires_a_valid_owner_id(repo, bad_owner):
    ws = workspace(repo)
    for call in (
        lambda: repo.create_workspace(bad_owner, "Name"),
        lambda: repo.get_workspace(bad_owner, ws),
        lambda: repo.list_workspaces(bad_owner),
        lambda: repo.list_reports(bad_owner),
        lambda: repo.load_records(bad_owner, ws),
        lambda: repo.delete_report(bad_owner, ws),
        lambda: repo.delete_workspace(bad_owner, ws),
        lambda: repo.find_report_id(bad_owner, ws, "0" * 64),
    ):
        with pytest.raises(ValueError):
            call()


def test_workspace_names_are_cleaned_and_required(repo):
    assert repo.create_workspace(OWNER_A, "  Acme \n\x07 Bakery\u202e ").name == "Acme Bakery"
    assert len(repo.create_workspace(OWNER_A, "x" * 200).name) == 80
    for bad in ("", "   ", "\x07", None):
        with pytest.raises(ValueError):
            repo.create_workspace(OWNER_A, bad)


# ---------------------------------------------------------------- integrity of stored data


def corrupt(repo, sql, params=(), *, drop_trigger=None, foreign_keys=True):
    """Simulate damage by someone with direct file access (the triggers block normal updates)."""
    with raw(repo.path, foreign_keys=foreign_keys) as conn:
        if drop_trigger:
            conn.execute(f"DROP TRIGGER {drop_trigger}")
        conn.execute(sql, params)


@pytest.fixture
def stored(repo):
    saved = save(repo, OWNER_A, workspace(repo), "valid_two_periods.csv", label="ZZ Canary Co")
    return saved.report_id, snapshot_id_of(repo, saved.report_id)


def assert_refused(repo, report_id):
    with pytest.raises(BooksIntegrityError) as caught:
        repo.load_records(OWNER_A, report_id)
    message = str(caught.value)
    assert "Canary" not in message and "Product sales" not in message and "$" not in message


def test_a_changed_report_text_is_never_served(repo, stored):
    report_id, _ = stored
    corrupt(repo, "UPDATE reports SET report_json = replace(report_json, '24000.00', '24000.01')",
            drop_trigger="reports_immutable")
    assert_refused(repo, report_id)


def test_a_changed_report_hash_is_never_served(repo, stored):
    report_id, _ = stored
    corrupt(repo, "UPDATE reports SET report_sha256 = ?", ("0" * 64,), drop_trigger="reports_immutable")
    assert_refused(repo, report_id)


def test_a_rewritten_report_with_a_matching_hash_is_caught_by_the_evidence_rows(repo, stored):
    report_id, _ = stored
    with raw(repo.path) as conn:
        text = conn.execute("SELECT report_json FROM reports WHERE id = ?", (report_id,)).fetchone()[0]
    forged = text.replace('"value": "24000.00"', '"value": "25000.00"', 1)
    assert forged != text
    corrupt(repo, "UPDATE reports SET report_json = ?, report_sha256 = ?", (forged, sha256_text(forged)),
            drop_trigger="reports_immutable")
    assert_refused(repo, report_id)


@pytest.mark.parametrize(
    "sql, trigger",
    [
        ("UPDATE metrics SET value_minor = value_minor + 1 WHERE metric_id LIKE 'net_profit.v1:%'", "metrics_immutable"),
        ("UPDATE metrics SET ratio_rounded_micros = ratio_rounded_micros + 1 WHERE metric_id LIKE 'gross_margin.v1:%'", "metrics_immutable"),
        ("UPDATE metrics SET ratio_numerator = ratio_numerator + 1 WHERE metric_id LIKE 'gross_margin.v1:%'", "metrics_immutable"),
        ("UPDATE snapshot_lines SET amount_minor = amount_minor + 1 WHERE line_id = 'L00002'", "snapshot_lines_immutable"),
        ("UPDATE snapshot_lines SET account_label = 'Renamed' WHERE line_id = 'L00002'", "snapshot_lines_immutable"),
        ("UPDATE snapshot_periods SET accounting_basis = 'cash'", "snapshot_periods_immutable"),
        ("UPDATE findings SET text = 'Changed' WHERE finding_id = 'F001'", "findings_immutable"),
        ("UPDATE snapshots SET content_hash = ?", "snapshots_immutable"),
    ],
)
def test_changed_evidence_rows_are_caught(repo, stored, sql, trigger):
    report_id, _ = stored
    corrupt(repo, sql, ("a" * 64,) if "?" in sql else (), drop_trigger=trigger)
    assert_refused(repo, report_id)


def test_missing_evidence_rows_are_caught(repo, stored):
    report_id, sid = stored
    corrupt(repo, "DELETE FROM metric_inputs WHERE snapshot_id = ? AND line_id = 'L00002'", (sid,),
            foreign_keys=False)
    assert_refused(repo, report_id)


def test_missing_finding_references_are_caught(repo, stored):
    report_id, sid = stored
    corrupt(repo, "DELETE FROM finding_refs WHERE snapshot_id = ? AND finding_id = 'F001' AND role = 'evidence'",
            (sid,), foreign_keys=False)
    assert_refused(repo, report_id)


def test_stored_rows_cannot_be_updated(repo, stored):
    report_id, sid = stored
    with raw(repo.path) as conn:
        for sql in (
            "UPDATE snapshot_lines SET amount_minor = 1",
            "UPDATE metrics SET reason = 'x'",
            "UPDATE metric_inputs SET seq = seq + 100",
            "UPDATE findings SET status = 'incomplete'",
            "UPDATE finding_refs SET seq = seq + 100",
            "UPDATE snapshot_periods SET status = 'analyzed'",
            "UPDATE snapshots SET record_count = 1",
            "UPDATE reports SET business_label = 'x'",
            "UPDATE workspaces SET owner_id = 'someone-else'",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                conn.execute(sql)
    assert repo.load_records(OWNER_A, report_id) is not None


def test_evidence_cannot_be_deleted_while_something_depends_on_it(repo, stored):
    _, sid = stored
    with raw(repo.path) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM snapshot_lines WHERE snapshot_id = ? AND line_id = 'L00002'", (sid,))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM metrics WHERE snapshot_id = ? AND metric_id = ?",
                         (sid, "total_revenue.v1:" + PA))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM snapshot_periods WHERE snapshot_id = ?", (sid,))


def test_the_database_itself_rejects_missing_as_zero_and_float_money(repo, stored):
    _, sid = stored
    columns = ("snapshot_id, owner_id, line_id, period_id, source_ref, source_id, account_label, "
               "original_category_label, category, subcategory, suggested_categories, mapping_status, "
               "line_role, validation_status, value_state, amount_minor, currency")
    base = [sid, OWNER_A, "L09999", PA, "csv:row 9999", None, "x", "Revenue", "revenue", None, "[]",
            "mapped", "detail", "valid"]
    sql = f"INSERT INTO snapshot_lines ({columns}) VALUES ({', '.join('?' * 17)})"
    with raw(repo.path) as conn:
        for state, amount in (("blank", 0), ("present", 0), ("explicit_zero", 5), ("present", None),
                              ("present", 1.5), ("present", "12.5")):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql, (*base, state, amount, "USD"))
        metric_sql = ("INSERT INTO metrics (snapshot_id, owner_id, metric_id, seq, formula_id, value_kind, "
                      "status, unit, period_id, value_minor, reason, missing) "
                      "VALUES (?, ?, ?, 999, 'x.v1', 'money', ?, 'USD', ?, ?, ?, '[]')")
        with pytest.raises(sqlite3.IntegrityError):  # a missing metric cannot hold a number
            conn.execute(metric_sql, (sid, OWNER_A, "x.v1:a", "missing", PA, 0, "r"))
        with pytest.raises(sqlite3.IntegrityError):  # an OK money metric must hold one
            conn.execute(metric_sql, (sid, OWNER_A, "x.v1:b", "ok", PA, None, None))


# ---------------------------------------------------------------- deletion


def test_deleting_a_report_removes_every_dependent_row_atomically(repo):
    ws = workspace(repo)
    keep = save(repo, OWNER_A, ws, "valid_period_b.csv")
    target = save(repo, OWNER_A, ws, "valid_two_periods.csv")
    sid = snapshot_id_of(repo, target.report_id)
    with raw(repo.path) as conn:
        expected = {t: conn.execute(
            f"SELECT count(*) FROM {t} WHERE {'id' if t == 'snapshots' else 'snapshot_id'} = ?", (sid,)
        ).fetchone()[0] for t in TABLES[1:]}
    result = repo.delete_report(OWNER_A, target.report_id)
    assert result.found and result.scope is DeletionScope.ORIGINAL_AND_DERIVED
    assert dict(result.derived_rows_deleted) == expected and expected["snapshot_lines"] == 44
    assert result.original_file == "not_stored"
    with raw(repo.path) as conn:
        for table in TABLES[1:]:
            column = "id" if table == "snapshots" else "snapshot_id"
            assert conn.execute(f"SELECT count(*) FROM {table} WHERE {column} = ?", (sid,)).fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert repo.load_records(OWNER_A, target.report_id) is None
    assert repo.load_records(OWNER_A, keep.report_id) is not None
    assert repo.delete_report(OWNER_A, target.report_id).found is False


def test_original_only_deletion_keeps_the_verified_analysis(repo):
    saved = save(repo, OWNER_A, workspace(repo), "valid_two_periods.csv")
    result = repo.delete_report(OWNER_A, saved.report_id, DeletionScope.ORIGINAL_ONLY)
    assert result.found and result.derived_rows_deleted == {} and result.original_file == "not_stored"
    assert repo.load_records(OWNER_A, saved.report_id) is not None
    with pytest.raises(ValueError):
        repo.delete_report(OWNER_A, saved.report_id, "everything")


def test_deleting_a_workspace_removes_only_its_own_reports(repo):
    ws1, ws2 = workspace(repo), workspace(repo, name="Other")
    a = save(repo, OWNER_A, ws1, "valid_two_periods.csv")
    b = save(repo, OWNER_A, ws1, "explicit_zeros.csv")
    c = save(repo, OWNER_A, ws2, "repeated_lines.csv")
    other_owner = save(repo, OWNER_B, workspace(repo, OWNER_B), "valid_two_periods.csv")
    result = repo.delete_workspace(OWNER_A, ws1)
    assert result.found and result.derived_rows_deleted["workspaces"] == 1
    assert result.derived_rows_deleted["reports"] == 2 and result.derived_rows_deleted["snapshots"] == 2
    assert repo.load_records(OWNER_A, a.report_id) is None and repo.load_records(OWNER_A, b.report_id) is None
    assert repo.load_records(OWNER_A, c.report_id) is not None
    assert repo.load_records(OWNER_B, other_owner.report_id) is not None
    assert [w.workspace_id for w in repo.list_workspaces(OWNER_A)] == [ws2]
    with raw(repo.path) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_a_failed_deletion_leaves_everything_in_place(repo):
    saved = save(repo, OWNER_A, workspace(repo), "valid_two_periods.csv")
    before = counts(repo.path)
    with raw(repo.path) as conn:
        conn.execute("CREATE TRIGGER fail_delete BEFORE DELETE ON finding_refs "
                     "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END")
    with pytest.raises(BooksStoreError, match="Nothing was deleted"):
        repo.delete_report(OWNER_A, saved.report_id)
    assert counts(repo.path) == before
    assert repo.load_records(OWNER_A, saved.report_id) is not None
    with raw(repo.path) as conn:
        conn.execute("DROP TRIGGER fail_delete")
    assert repo.delete_report(OWNER_A, saved.report_id).found


def test_deleted_content_is_overwritten_in_the_database_file(tmp_path):
    repo = SQLiteBooksRepository(tmp_path / "books.db")
    canary = "ZQXCANARYQZX"
    data = build(pnl_rows(**BASE) + [row(f"{canary} account", "Operating expenses", "12.34")])
    analysis = analyze_csv(data)
    saved = repo.save_analysis(OWNER_A, workspace(repo), analysis, report_json(analysis, f"{canary} Co"))
    assert canary.encode() in repo.path.read_bytes()
    repo.delete_report(OWNER_A, saved.report_id)
    # secure_delete overwrites freed pages of this file only; see the README for what it does not cover
    assert canary.encode() not in repo.path.read_bytes()

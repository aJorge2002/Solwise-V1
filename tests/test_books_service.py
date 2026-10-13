"""Phase 3 persistence: BooksService (the offline integration interface) and module boundaries.

All data is synthetic and every database lives under tmp_path.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import gambit.books_store as store_package
from books_support import FIXTURES, PA, build, load, row
from gambit.books.metrics import trace_lines
from gambit.books.report import analyze_csv
from gambit.books_store.repository import BooksIntegrityError, DeletionScope
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository

FIXED = "2025-01-01T00:00:00+00:00"
LABEL = "Sample Co (synthetic data)"
OWNER_A = "00000000-0000-4000-8000-00000000000a"
OWNER_B = "00000000-0000-4000-8000-00000000000b"
STORE_DIR = Path(store_package.__file__).resolve().parent
SRC_DIR = STORE_DIR.parents[1]


@pytest.fixture
def service(tmp_path):
    return BooksService(SQLiteBooksRepository(tmp_path / "books.db", clock=lambda: FIXED), clock=lambda: FIXED)


@pytest.fixture
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("the financial store must not touch the network")

    for name in ("connect", "connect_ex", "send", "sendall", "sendto"):
        monkeypatch.setattr(socket.socket, name, blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


def new_workspace(service, owner=OWNER_A) -> str:
    return service.create_workspace(owner, "Sample Co").workspace_id


# ---------------------------------------------------------------- analyse and save


def test_a_complete_analysis_is_saved_and_the_verified_report_returned(service, no_network):
    ws = new_workspace(service)
    outcome = service.analyze_and_save(OWNER_A, ws, load("valid_two_periods.csv"), business_label=LABEL)
    assert outcome.saved and not outcome.duplicate and outcome.result_status == "complete"
    golden = json.loads((FIXTURES / "expected_two_period_report.json").read_text(encoding="utf-8"))
    assert outcome.report == golden
    assert service.get_report_json(OWNER_A, outcome.report_id).encode("utf-8") == (
        FIXTURES / "expected_two_period_report.json").read_bytes()
    (summary,) = service.list_reports(OWNER_A, ws)
    assert (summary.report_id, summary.business_label, summary.result_status) == (outcome.report_id, LABEL, "complete")


def test_a_partial_analysis_is_saved_with_its_gaps_disclosed(service):
    outcome = service.analyze_and_save(OWNER_A, new_workspace(service), load("missing_values.csv"))
    assert outcome.saved and outcome.result_status == "partial"
    assert {e["requirement"] for e in outcome.report["missing_information"]} >= {"cost_of_goods_sold", "other_expenses"}


@pytest.mark.parametrize("name", ["incorrect_totals.csv", "unsupported_currency.csv", "ambiguous_categories.csv",
                                  "malformed.csv"])
def test_blocked_analyses_are_returned_but_never_stored(service, name):
    ws = new_workspace(service)
    outcome = service.analyze_and_save(OWNER_A, ws, load(name))
    assert not outcome.saved and not outcome.duplicate and outcome.report_id is None
    assert outcome.result_status == "blocked" and outcome.report["result_status"] == "blocked"
    assert service.list_reports(OWNER_A) == []


def test_a_fractional_cent_statement_is_blocked_and_not_stored(service):
    outcome = service.analyze_and_save(OWNER_A, new_workspace(service), build([row("Sales", "Revenue", "100.005")]))
    assert outcome.result_status == "blocked" and not outcome.saved
    codes = [i["error_code"] for i in outcome.report["validation_summary"]["issues"]]
    assert "EXCESS_PRECISION" in codes and service.list_reports(OWNER_A) == []


def test_identical_content_returns_the_existing_report(service):
    ws = new_workspace(service)
    first = service.analyze_and_save(OWNER_A, ws, load("valid_two_periods.csv"), business_label="First")
    again = service.analyze_and_save(OWNER_A, ws, load("valid_two_periods.csv"), business_label="Second")
    assert again.duplicate and not again.saved and again.report_id == first.report_id
    assert again.report["business_label"] == "First"  # the stored report is returned unchanged
    assert len(service.list_reports(OWNER_A)) == 1


def test_an_unknown_or_foreign_workspace_stores_nothing(service):
    ws_a = new_workspace(service)
    assert service.analyze_and_save(OWNER_B, ws_a, load("valid_two_periods.csv")) is None
    assert service.analyze_and_save(OWNER_A, "0" * 32, load("valid_two_periods.csv")) is None
    assert service.analyze_and_save(OWNER_A, "not-an-id", load("valid_two_periods.csv")) is None
    assert service.list_reports(OWNER_A) == [] and service.list_reports(OWNER_B) == []


def test_input_must_be_bytes(service):
    with pytest.raises(TypeError):
        service.analyze_and_save(OWNER_A, new_workspace(service), "period_start,amount\n")


# ---------------------------------------------------------------- owner isolation and evidence


def test_another_owner_sees_nothing_and_changes_nothing(service):
    ws = new_workspace(service)
    saved = service.analyze_and_save(OWNER_A, ws, load("valid_two_periods.csv"))
    metric = "net_profit.v1:" + PA
    assert service.get_report(OWNER_B, saved.report_id) is None
    assert service.get_report_json(OWNER_B, saved.report_id) is None
    assert service.get_evidence(OWNER_B, saved.report_id, metric) is None
    assert service.list_reports(OWNER_B) == [] and service.list_workspaces(OWNER_B) == []
    assert service.delete_report(OWNER_B, saved.report_id).found is False
    assert service.delete_workspace(OWNER_B, ws).found is False
    assert service.get_report(OWNER_A, saved.report_id) is not None


def test_evidence_matches_the_engine_trace_with_exact_amounts(service):
    data = load("valid_two_periods.csv")
    saved = service.analyze_and_save(OWNER_A, new_workspace(service), data)
    analysis = analyze_csv(data)
    by_id = {m.metric_id: m for m in analysis.metrics}
    engine_lines = {line.line_id: line for line in analysis.snapshot.lines}
    for metric_id in ("net_profit.v1:" + PA, "gross_margin.v1:" + PA, "total_revenue.v1:" + PA):
        evidence = service.get_evidence(OWNER_A, saved.report_id, metric_id)
        assert {e.line_id for e in evidence} == set(trace_lines(metric_id, by_id))
        for item in evidence:
            assert item.amount == engine_lines[item.line_id].amount  # exact Money, same minor units
            assert item.source_ref == engine_lines[item.line_id].source_ref
    net = service.get_evidence(OWNER_A, saved.report_id, "net_profit.v1:" + PA)
    assert [e.source_ref for e in net][:2] == ["csv:row 2", "csv:row 3"] and len(net) == 14
    assert service.get_evidence(OWNER_A, saved.report_id, "no_such.v1:P") is None
    assert service.get_evidence(OWNER_A, saved.report_id, None) is None


def test_a_corrupted_report_is_refused_by_every_read(service, tmp_path):
    saved = service.analyze_and_save(OWNER_A, new_workspace(service), load("valid_two_periods.csv"))
    conn = sqlite3.connect(tmp_path / "books.db", isolation_level=None)
    try:
        conn.execute("DROP TRIGGER snapshot_lines_immutable")
        conn.execute("UPDATE snapshot_lines SET amount_minor = amount_minor + 1 WHERE line_id = 'L00003'")
    finally:
        conn.close()
    for read in (service.get_report, service.get_report_json):
        with pytest.raises(BooksIntegrityError):
            read(OWNER_A, saved.report_id)
    with pytest.raises(BooksIntegrityError):
        service.get_evidence(OWNER_A, saved.report_id, "net_profit.v1:" + PA)
    with pytest.raises(BooksIntegrityError):  # a duplicate upload must not return the damaged report
        service.analyze_and_save(OWNER_A, saved.workspace_id, load("valid_two_periods.csv"))


def test_report_and_workspace_deletion_through_the_service(service):
    ws = new_workspace(service)
    first = service.analyze_and_save(OWNER_A, ws, load("valid_two_periods.csv"))
    second = service.analyze_and_save(OWNER_A, ws, load("explicit_zeros.csv"))
    kept = service.delete_report(OWNER_A, first.report_id, DeletionScope.ORIGINAL_ONLY)
    assert kept.found and kept.derived_rows_deleted == {} and service.get_report(OWNER_A, first.report_id)
    gone = service.delete_report(OWNER_A, first.report_id)
    assert gone.found and gone.derived_rows_deleted["reports"] == 1
    assert service.get_report(OWNER_A, first.report_id) is None
    result = service.delete_workspace(OWNER_A, ws)
    assert result.found and result.derived_rows_deleted["reports"] == 1
    assert service.get_report(OWNER_A, second.report_id) is None and service.list_workspaces(OWNER_A) == []


# ---------------------------------------------------------------- persistence across processes


WRITER = """
import sys
from pathlib import Path
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository
db, fixture = Path(sys.argv[1]), Path(sys.argv[2])
service = BooksService(SQLiteBooksRepository(db), clock=lambda: "2025-01-01T00:00:00+00:00")
ws = service.create_workspace("00000000-0000-4000-8000-00000000000a", "Sample Co").workspace_id
out = service.analyze_and_save("00000000-0000-4000-8000-00000000000a", ws, fixture.read_bytes(),
                               business_label="Sample Co (synthetic data)")
print(ws, out.report_id, out.saved)
"""

READER = """
import hashlib, sys
from pathlib import Path
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository
service = BooksService(SQLiteBooksRepository(Path(sys.argv[1])))
for report_id in sys.argv[2:]:
    text = service.get_report_json("00000000-0000-4000-8000-00000000000a", report_id)
    print(report_id, hashlib.sha256(text.encode("utf-8")).hexdigest())
"""


def run_python(code: str, *args: str, cwd: Path) -> str:
    result = subprocess.run(
        [sys.executable, "-c", code, *args], capture_output=True, text=True, cwd=cwd, timeout=120,
        env={**os.environ, "PYTHONPATH": str(SRC_DIR)},
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_reports_persist_across_process_restarts(tmp_path):
    db = tmp_path / "books.db"
    ws, report_id, saved = run_python(WRITER, str(db), str(FIXTURES / "valid_two_periods.csv"), cwd=tmp_path).split()
    assert saved == "True"
    service = BooksService(SQLiteBooksRepository(db), clock=lambda: FIXED)  # a fresh process-equivalent
    golden = (FIXTURES / "expected_two_period_report.json").read_bytes()
    assert service.get_report_json(OWNER_A, report_id).encode("utf-8") == golden
    second = service.analyze_and_save(OWNER_A, ws, load("repeated_lines.csv"))
    lines = run_python(READER, str(db), report_id, second.report_id, cwd=tmp_path).splitlines()
    hashes = dict(line.split() for line in lines)
    assert hashes[report_id] == hashlib.sha256(golden).hexdigest()
    assert hashes[second.report_id] == hashlib.sha256(
        service.get_report_json(OWNER_A, second.report_id).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- module boundaries


def store_trees():
    for path in sorted(STORE_DIR.glob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def imported_roots(tree) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module)
    return roots


SQL_MARKERS = ("SELECT ", "INSERT INTO", "DELETE FROM", "UPDATE ", "CREATE TABLE", "PRAGMA ", "BEGIN", "COMMIT")


def test_all_sql_and_the_database_driver_live_in_the_sqlite_adapter():
    for path, tree in store_trees():
        modules = imported_roots(tree)
        strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        has_sql = any(marker in text for text in strings for marker in SQL_MARKERS)
        if path.name == "sqlite_repository.py":
            assert "sqlite3" in modules and has_sql
        else:
            assert "sqlite3" not in modules and not any(m.startswith("gambit.db") for m in modules), path.name
            assert not has_sql, path.name


def test_the_store_imports_no_web_auth_network_or_ai_code():
    banned = ("flask", "werkzeug", "gambit.web", "gambit.auth", "gambit.research", "gambit.discovery",
              "socket", "ssl", "http", "urllib", "requests", "groq", "openai", "supabase", "subprocess")
    for path, tree in store_trees():
        for module in imported_roots(tree):
            assert not module.startswith(banned), (path.name, module)


def test_no_binary_float_or_true_division_in_the_store():
    for path, tree in store_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant):
                assert not isinstance(node.value, float), (path.name, node.lineno)
            if isinstance(node, ast.Name):
                assert node.id != "float", (path.name, node.lineno)
            if isinstance(node, (ast.BinOp, ast.AugAssign)):
                assert not isinstance(node.op, ast.Div), (path.name, node.lineno)


def test_importing_the_service_loads_no_database_driver(tmp_path):
    code = ("import sys\nimport gambit.books_store.service, gambit.books_store.records\n"
            "print(sorted(m for m in ('sqlite3', 'flask', 'gambit.web', 'gambit.db') if m in sys.modules))")
    assert run_python(code, cwd=tmp_path) == "[]"

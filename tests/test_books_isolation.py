"""Phase 3 financial engine: isolation guarantees and the offline demonstration.

The engine must not depend on Flask, a database, the network or an AI provider, must not use
binary floating point for money, and must run end to end with sockets disabled.
"""

from __future__ import annotations

import ast
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import gambit.books as books_package
from books_support import FIXTURES, load
from gambit.books import demo
from gambit.books.report import analyze_to_report

PACKAGE_DIR = Path(books_package.__file__).resolve().parent
SRC_DIR = PACKAGE_DIR.parents[1]
ALLOWED_IMPORTS = {
    "__future__", "argparse", "calendar", "codecs", "collections", "csv", "dataclasses", "datetime",
    "decimal", "enum", "gambit", "hashlib", "io", "json", "pathlib", "re", "sys", "unicodedata",
}
FORBIDDEN_NAMES = {"float", "eval", "exec", "compile", "__import__"}
FIXTURE_NAMES = sorted(p.name for p in FIXTURES.glob("*.csv"))


def package_trees():
    for path in sorted(PACKAGE_DIR.glob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_package_has_the_expected_modules():
    names = {p.stem for p, _ in package_trees()}
    assert {"contracts", "csv_reader", "mapping", "normalize", "validate", "reconcile", "metrics",
            "findings", "report", "demo"} <= names


def test_only_standard_library_modules_and_the_package_itself_are_imported():
    for path, tree in package_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                roots = {(node.module or "").split(".")[0]}
                if roots == {"gambit"}:
                    assert node.module.startswith("gambit.books"), (path.name, node.module)
            else:
                continue
            assert roots <= ALLOWED_IMPORTS, (path.name, roots - ALLOWED_IMPORTS)


def test_no_binary_float_or_true_division_or_dynamic_code_in_the_package():
    for path, tree in package_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant):
                assert not isinstance(node.value, float), (path.name, node.lineno)
            if isinstance(node, ast.Name):
                assert node.id not in FORBIDDEN_NAMES, (path.name, node.lineno, node.id)
            if isinstance(node, ast.BinOp):
                assert not isinstance(node.op, ast.Div), (path.name, node.lineno)
            if isinstance(node, ast.AugAssign):
                assert not isinstance(node.op, ast.Div), (path.name, node.lineno)


def test_importing_the_engine_loads_no_web_database_network_or_ai_modules(tmp_path):
    banned = ["flask", "werkzeug", "sqlite3", "socket", "ssl", "http", "urllib.request", "requests",
              "groq", "openai", "supabase", "subprocess", "gambit.web", "gambit.auth", "gambit.db"]
    code = (
        "import sys\n"
        "import gambit.books, gambit.books.demo\n"
        f"print(sorted(m for m in {banned!r} if m in sys.modules))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp_path, timeout=60,
        env={**os.environ, "PYTHONPATH": str(SRC_DIR)},
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


@pytest.fixture
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("the financial engine must not touch the network")

    for name in ("connect", "connect_ex", "send", "sendall", "sendto"):
        monkeypatch.setattr(socket.socket, name, blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_every_fixture_runs_offline_and_writes_nothing(name, no_network, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report = analyze_to_report(load(name), business_label="Offline Co", generated_at="2025-01-01T00:00:00+00:00")
    assert report["schema_version"] == "gambit.books.report.v1"
    assert list(tmp_path.iterdir()) == []  # no files, caches or databases were created


# ---------------------------------------------------------------- the offline demonstration


def test_bundled_sample_is_the_synthetic_two_period_fixture():
    assert demo.SAMPLE_CSV.read_bytes() == (FIXTURES / "valid_two_periods.csv").read_bytes()


def test_demo_runs_on_the_bundled_sample_without_arguments(capsys, no_network):
    assert demo.main(["--fixed-time"]) == 0
    out = capsys.readouterr().out
    assert "Result: COMPLETE" in out and "Validation: 0 error(s)" in out
    assert "Net profit                       USD 24000.00" in out
    assert "Gross margin                     0.631579  (63.16%)" in out
    assert "Evidence trail (net profit)" in out and "csv:row 22: Income tax [tax] 6000.00" in out
    assert "Missing information\n  (none)" in out
    assert "[HYPOTHESIS, unverified]" in out


def test_demo_reports_blocked_files_with_a_nonzero_exit_code(capsys):
    assert demo.main([str(FIXTURES / "incorrect_totals.csv")]) == 1
    out = capsys.readouterr().out
    assert "Result: BLOCKED" in out and "RECONCILIATION_MISMATCH at csv:row 7" in out
    assert "blocks calculation" in out


def test_demo_shows_missing_information_explicitly(capsys):
    assert demo.main([str(FIXTURES / "missing_values.csv")]) == 0
    out = capsys.readouterr().out
    assert "Result: PARTIAL" in out
    assert "Cost of goods sold: 1 cost of goods sold line(s) have no value" in out
    assert "[missing]" in out


def test_demo_json_artifact_is_deterministic_and_matches_the_golden_report(tmp_path, capsys):
    first, second = tmp_path / "one.json", tmp_path / "two.json"
    assert demo.main(["--fixed-time", "--json-out", str(first)]) == 0
    assert demo.main(["--fixed-time", "--json-out", str(second)]) == 0
    capsys.readouterr()
    assert first.read_bytes() == second.read_bytes() == (FIXTURES / "expected_two_period_report.json").read_bytes()
    assert json.loads(first.read_text(encoding="utf-8"))["result_status"] == "complete"


def test_demo_print_json_emits_the_report(capsys):
    assert demo.main(["--fixed-time", "--print-json"]) == 0
    assert json.loads(capsys.readouterr().out)["generated_at"] == "2025-01-01T00:00:00+00:00"


def test_demo_handles_a_missing_file_and_an_oversized_file(tmp_path, capsys):
    assert demo.main([str(tmp_path / "absent.csv")]) == 2
    assert "Could not read absent.csv" in capsys.readouterr().err
    big = tmp_path / "big.csv"
    big.write_bytes(b"x" * (5 * 1024 * 1024 + 50))
    assert demo.main([str(big)]) == 1
    assert "INPUT_TOO_LARGE" in capsys.readouterr().out


def test_documented_command_works_from_any_directory(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "gambit.books.demo", "--fixed-time"], capture_output=True, text=True,
        cwd=tmp_path, timeout=60, env={**os.environ, "PYTHONPATH": str(SRC_DIR)},
    )
    assert result.returncode == 0, result.stderr
    assert "Result: COMPLETE" in result.stdout and "No AI model was used" in result.stdout
    assert list(tmp_path.iterdir()) == []

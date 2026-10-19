"""M4.1 importer: untrusted input, limits, encodings and isolation.

The importer must refuse oversized, binary and malformed input with structured errors that never
quote row content, never evaluate cell text, never touch the network or disk, and never use binary
floating point.
"""

from __future__ import annotations

import ast
import codecs
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import gambit.books_import as package
from gambit.books_import import ImportLimits, ImportOptions, ImportStatus, import_rows, import_statement

PACKAGE_DIR = Path(package.__file__).resolve().parent
SRC_DIR = PACKAGE_DIR.parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "books_import"
USD = ImportOptions(currency="USD", unit_scale=1)
CANARY = "ZQX-CANARY-QXZ"
ALLOWED = {"__future__", "calendar", "codecs", "collections", "csv", "dataclasses", "datetime", "decimal", "enum",
           "hashlib", "io", "itertools", "json", "re", "types", "unicodedata", "gambit"}


def codes(result) -> list[str]:
    return [i.code for i in result.issues]


def rejected(data: bytes, limits: ImportLimits = ImportLimits(), code: str | None = None):
    result = import_statement(data, USD, limits=limits)
    assert result.status is ImportStatus.REJECTED and result.canonical_csv is None
    if code:
        assert [i.code for i in result.issues if i.blocking] == [code]   # LAYOUT_FINDING notes are informational
    return result


def test_size_limit_is_checked_before_anything_is_read():
    data = b",Jan - Dec 2024\nSales,1\n"
    assert import_statement(data, USD, limits=ImportLimits(max_bytes=len(data))).status is not ImportStatus.REJECTED
    rejected(data, ImportLimits(max_bytes=len(data) - 1), "INPUT_TOO_LARGE")
    rejected(b"x" * (5 * 1024 * 1024 + 1), code="INPUT_TOO_LARGE")


@pytest.mark.parametrize("data", [b"", b"   \n\n", codecs.BOM_UTF8])
def test_empty_input(data):
    rejected(data, code="EMPTY_FILE")


@pytest.mark.parametrize(
    "data", [b"PK\x03\x04" + b"\x00" * 40, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 40, b"%PDF-1.7\n", b"{\\rtf1"]
)
def test_spreadsheets_documents_and_archives_disguised_as_csv_are_refused(data):
    rejected(data, code="UNSUPPORTED_FILE_TYPE")


def test_encodings():
    text = ",Jan - Dec 2024\nSales,1\n"
    result = import_statement(text.encode("utf-16"))   # a byte-order-marked UTF-16 file is read (2026-10-18)
    assert result.status.value != "rejected" and result.encoding == "utf-16"
    rejected(text.encode("utf-16-le"), code="INVALID_ENCODING")   # no mark: never guessed, and the NUL bytes say it is not UTF-8
    rejected(text.encode("utf-32"), code="UNSUPPORTED_ENCODING")
    rejected(text.encode() + b"\x00", code="INVALID_ENCODING")
    windows = ",Jan - Dec 2024\nIncome,\nCaf\xe9 sales,100\n".encode("latin-1")
    result = import_statement(windows, USD)
    assert "DECODED_AS_WINDOWS_1252" in codes(result) and result.encoding == "cp1252"
    assert any(r.account == "Caf\u00e9 sales" for r in result.records)
    assert result.canonical_csv.decode("utf-8")  # engine input is always UTF-8
    assert import_statement(codecs.BOM_UTF8 + text.encode(), USD).encoding == "utf-8-sig"


def test_row_column_cell_and_field_limits():
    rows = ",Jan - Dec 2024\n" + "".join(f"Line {i},1\n" for i in range(10))
    rejected(rows.encode(), ImportLimits(max_rows=5), "TOO_MANY_ROWS")
    wide = ",".join(["x"] * 70) + "\n"
    rejected(wide.encode(), code="TOO_MANY_COLUMNS")
    rejected(("a" * 300 + ",1\n").encode(), code="FIELD_TOO_LONG")
    rejected(("a" * 200_000 + ",1\n").encode(), code="FIELD_TOO_LONG")
    rejected(rows.encode(), ImportLimits(max_cells=10), "TOO_MANY_CELLS")


def test_malformed_csv_is_refused_without_quoting_content():
    result = rejected(f',Jan - Dec 2024\n"{CANARY},1\nRent,2\n'.encode(), code="MALFORMED_CSV")
    assert CANARY not in str(result.to_dict())


def test_unrecognised_layouts_are_refused():
    rejected(b"hello\nworld\n", code="UNRECOGNIZED_LAYOUT")
    rejected(b"a,b,c\nd,e,f\n", code="UNRECOGNIZED_LAYOUT")


def test_cell_text_is_never_evaluated():
    data = (",Jan - Dec 2024\n"
            "\"=cmd|' /C calc'!A0\",100\n"
            "Rent,=SUM(B1:B2)\n").encode()
    result = import_statement(data, USD)
    assert result.status is not ImportStatus.READY and "CELL_SET_ASIDE" in codes(result)   # the formula cell is set aside
    assert not any("=SUM" in issue.message or "=cmd" in issue.message for issue in result.issues)   # and never repeated
    assert any(q.subject == "=cmd|' /C calc'!A0" for q in result.clarifications)  # kept as plain text


def test_control_characters_in_labels_are_refused():
    data = ",Jan - Dec 2024\nRent\u202e,100\n".encode()
    assert "INVALID_CHARACTERS" in codes(import_statement(data, USD))


def test_issue_messages_do_not_quote_rows():
    data = f",Jan - Dec 2024\nIncome,\nConsulting,100\n{CANARY} sales,not-a-number\n".encode()
    result = import_statement(data, USD)
    assert "CELL_SET_ASIDE" in codes(result)
    assert all(CANARY not in issue.message for issue in result.issues)


def test_parsed_rows_must_be_text():
    with pytest.raises(TypeError):
        import_statement("not bytes")  # type: ignore[arg-type]
    assert codes(import_rows([["a", 1]])) == ["MALFORMED_ROW"]  # type: ignore[list-item]
    assert codes(import_rows(["abc"])) == ["MALFORMED_ROW"]  # type: ignore[list-item]
    assert codes(import_rows([])) == ["EMPTY_FILE"]


def test_question_count_is_bounded():
    rows = [["", "Jan - Dec 2024"]] + [[f"Unknown {i}", "1"] for i in range(150)]
    result = import_rows(rows, USD, limits=ImportLimits(max_clarifications=20))
    assert len(result.clarifications) == 20 and result.status is ImportStatus.NEEDS_CLARIFICATION


# ---------------------------------------------------------------- isolation


@pytest.fixture
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("the importer must not touch the network")

    for name in ("connect", "connect_ex", "send", "sendall", "sendto"):
        monkeypatch.setattr(socket.socket, name, blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


@pytest.mark.parametrize("name", sorted(p.name for p in FIXTURES.glob("*.csv")))
def test_every_fixture_imports_offline_and_writes_nothing(name, no_network, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    import_statement((FIXTURES / name).read_bytes(), USD)
    assert list(tmp_path.iterdir()) == []


def package_trees():
    for path in sorted(PACKAGE_DIR.glob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_only_the_standard_library_and_the_engine_are_imported():
    for path, tree in package_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                modules = [node.module or ""]
            else:
                continue
            for module in modules:
                assert module.split(".")[0] in ALLOWED, (path.name, module)
                if module.startswith("gambit"):
                    assert module.startswith(("gambit.books.", "gambit.books_import")), (path.name, module)
                    assert not module.startswith("gambit.books_store"), (path.name, module)


def test_no_binary_float_true_division_or_dynamic_code():
    for path, tree in package_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant):
                assert not isinstance(node.value, float), (path.name, node.lineno)
            if isinstance(node, ast.Name):
                assert node.id not in {"float", "eval", "exec", "compile", "__import__"}, (path.name, node.lineno)
            if isinstance(node, (ast.BinOp, ast.AugAssign)):
                assert not isinstance(node.op, ast.Div), (path.name, node.lineno)


def test_importing_the_importer_loads_no_web_database_network_or_ai_modules(tmp_path):
    banned = ["flask", "werkzeug", "sqlite3", "socket", "ssl", "http.client", "urllib.request", "groq",
              "gambit.web", "gambit.auth", "gambit.db", "gambit.books_store", "gambit.insights"]
    code = f"import sys\nimport gambit.books_import\nprint(sorted(m for m in {banned!r} if m in sys.modules))\n"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp_path, timeout=60,
                            env={**os.environ, "PYTHONPATH": str(SRC_DIR)})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


# ---------------------------------------------------------------- M3.1 audit regressions


def test_import_rows_accepts_any_iterable_and_refuses_non_iterables():
    rows = [["", "Jan - Dec 2024"], ["Income", ""], ["Sales", "100"]]
    from_list = import_rows(rows, USD)
    from_generator = import_rows((row for row in rows), USD)
    assert from_generator.status is from_list.status
    assert from_generator.records == from_list.records and from_generator.source_sha256 == from_list.source_sha256
    with pytest.raises(TypeError):
        import_rows(42, USD)  # type: ignore[arg-type]


def test_header_search_reads_each_cell_at_most_a_few_times(monkeypatch):
    from gambit.books_import import wide_layouts

    calls = 0
    real = wide_layouts.looks_numeric

    def counting(text):
        nonlocal calls
        calls += 1
        return real(text)

    monkeypatch.setattr(wide_layouts, "looks_numeric", counting)
    width = 64
    rows = [[""] + ["Total"] * (width - 1)] * 30 + [["text"] * width] * (200_000 // width - 30)
    result = import_rows(rows, USD)
    assert result.status is ImportStatus.REJECTED
    assert calls <= 2 * len(rows) * width  # before the fix: ~30 passes over the grid (12 s on 1 MB)


def test_empty_padding_columns_from_spreadsheet_exports_are_not_columns():
    padded = (",Jan - Dec 2024" + "," * 80 + "\nIncome" + "," * 81 + "\nSales,100" + "," * 80 + "\n").encode()
    result = import_statement(padded, USD)
    assert "TOO_MANY_COLUMNS" not in codes(result) and result.layout is not None
    rejected(("a,1" + "," * 2000 + "\n").encode(), code="TOO_MANY_COLUMNS")  # the raw cap still bounds memory

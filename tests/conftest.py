"""Shared test safety net.

Gambit's financial and AI-usage databases default to the person's real app-data folder. No test may ever
read or write that folder: every test gets its own throw-away locations unless it passes explicit paths.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from gambit.db.connection import default_db_path

# The person's real data folder (%LOCALAPPDATA%\Gambit), found before any test changes the environment.
REAL_DATA_FOLDER = default_db_path().parent.resolve()
_REAL = os.path.normcase(str(REAL_DATA_FOLDER))


def _in_real_data_folder(target: object) -> bool:
    if not isinstance(target, (str, bytes, os.PathLike)):
        return False  # open() on a file descriptor
    path = os.fsdecode(target)
    if path.startswith("file:"):  # an SQLite URI
        path = path[5:].split("?", 1)[0]
    full = os.path.normcase(os.path.abspath(path))
    return full == _REAL or full.startswith(_REAL + os.sep)


def _refuse_real_data(event: str, args: tuple) -> None:
    """Fail the test that opens a file in the real data folder, before it can read or write it."""
    if event in ("open", "sqlite3.connect") and args and _in_real_data_folder(args[0]):
        raise PermissionError(f"A test tried to open the real data folder: {os.fsdecode(args[0])}")


sys.addaudithook(_refuse_real_data)  # this pytest process only; child processes are covered by the check below


def _snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    if not folder.is_dir():
        return {}
    return {str(p.relative_to(folder)): (s.st_mtime_ns, s.st_size)
            for p in folder.rglob("*") if p.is_file() for s in [p.stat()]}


_BEFORE_RUN = _snapshot(REAL_DATA_FOLDER)  # taken at import, so collection is covered too


@pytest.fixture(scope="session", autouse=True)
def real_data_folder_unchanged():
    yield
    after = _snapshot(REAL_DATA_FOLDER)
    changed = sorted(name for name in _BEFORE_RUN.keys() | after.keys() if _BEFORE_RUN.get(name) != after.get(name))
    assert not changed, (f"The test run changed files in the real data folder {REAL_DATA_FOLDER}: {changed}. "
                         "A test (or a child process it started) escaped isolation; if the app itself was running, "
                         "stop it and run the tests again.")


def _point_private_databases_at(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    monkeypatch.delenv("GAMBIT_AUTH_ENABLED", raising=False)
    monkeypatch.setenv("GAMBIT_AI_DB_PATH", str(folder / "ai_usage.db"))
    monkeypatch.setenv("GAMBIT_BOOKS_DB_PATH", str(folder / "books.db"))
    monkeypatch.setenv("GAMBIT_SALES_DB_PATH", str(folder / "sales.db"))
    monkeypatch.setenv("GAMBIT_SESSIONS_DB_PATH", str(folder / "sessions.db"))
    monkeypatch.setenv("GAMBIT_CHAT_DB_PATH", str(folder / "chat.db"))
    monkeypatch.setenv("GAMBIT_BALANCE_DB_PATH", str(folder / "balance.db"))
    monkeypatch.setenv("GAMBIT_DOCUMENTS_DB_PATH", str(folder / "documents.db"))
    monkeypatch.setenv("GAMBIT_SOURCES_DB_PATH", str(folder / "sources.db"))
    monkeypatch.setenv("GAMBIT_WORKSPACE_DB_PATH", str(folder / "workspace.db"))
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_DB_PATH", str(folder / "integrations.db"))
    monkeypatch.setenv("GAMBIT_BILLING_DB_PATH", str(folder / "billing.db"))
    monkeypatch.setenv("GAMBIT_DRAFTS_DB_PATH", str(folder / "drafts.db"))
    monkeypatch.setenv("GAMBIT_REPORTS_DB_PATH", str(folder / "reports.db"))
    monkeypatch.setenv("GAMBIT_OUTREACH_DB_PATH", str(folder / "outreach.db"))
    monkeypatch.setenv("GAMBIT_CRM_DB_PATH", str(folder / "crm.db"))


@pytest.fixture(scope="session", autouse=True)
def isolate_private_databases_for_shared_fixtures(tmp_path_factory):
    """Module- and session-scoped fixtures are set up before the per-test fixture below, so without this they built
    apps against the real folder (2026-10-20: test_insights_analysis's module fixture signed alice@test.co into the
    real sessions.db)."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        _point_private_databases_at(monkeypatch, tmp_path_factory.mktemp("shared-private-dbs"))
        yield


@pytest.fixture(autouse=True)
def isolate_private_databases(tmp_path_factory, monkeypatch):
    _point_private_databases_at(monkeypatch, tmp_path_factory.mktemp("private-dbs"))

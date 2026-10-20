"""Shared test safety net.

Gambit's financial and AI-usage databases default to the person's real app-data folder. No test may ever
read or write that folder: every test gets its own throw-away locations unless it passes explicit paths.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolate_private_databases(tmp_path_factory, monkeypatch):
    monkeypatch.delenv("GAMBIT_AUTH_ENABLED", raising=False)
    folder = tmp_path_factory.mktemp("private-dbs")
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

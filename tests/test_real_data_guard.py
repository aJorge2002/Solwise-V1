"""The conftest guard stops any test from opening the person's real data folder (%LOCALAPPDATA%\\Gambit).

Both checks only try to read files that do not exist, so even without the guard nothing in the real folder changes."""

from __future__ import annotations

import sqlite3

import pytest

from conftest import REAL_DATA_FOLDER

MISSING = REAL_DATA_FOLDER / "never-created-by-tests.db"


def test_sqlite_cannot_open_the_real_data_folder():
    with pytest.raises(PermissionError, match="real data folder"):
        sqlite3.connect(f"file:{MISSING}?mode=ro", uri=True)


def test_open_cannot_read_the_real_data_folder():
    with pytest.raises(PermissionError, match="real data folder"):
        open(MISSING, "rb")


def test_temporary_folders_are_still_allowed(tmp_path):
    sqlite3.connect(tmp_path / "ok.db").close()
    (tmp_path / "ok.txt").write_text("fine", encoding="utf-8")

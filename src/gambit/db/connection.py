"""SQLite helpers for Gambit: safe connections and reproducible initialisation.

Two SQLite facts drive this module:

* SQLite ignores FOREIGN KEY constraints unless each connection runs
  ``PRAGMA foreign_keys = ON``. ``connect()`` always does this and checks that it worked.
* A live SQLite file must not sit in a cloud-synced folder such as OneDrive. The sync
  client can copy or lock the file mid-write and corrupt it. ``resolve_db_path()``
  refuses those locations, so the active database stays on a local drive.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 3  # must match PRAGMA user_version at the end of schema.sql
DB_PATH_ENV_VAR = "GAMBIT_DB_PATH"

SCHEMA_FILE = Path(__file__).with_name("schema.sql")
SEED_FILE = Path(__file__).with_name("seed_catalog.sql")

_ONEDRIVE_ENV_VARS = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")


class UnsafeDatabasePathError(ValueError):
    """The database location is not allowed, for example inside a OneDrive folder."""


class SchemaVersionError(RuntimeError):
    """The database file was built by a different schema version."""


def default_db_path() -> Path:
    """Per-user local data folder: LOCALAPPDATA on Windows, ~/.local/share elsewhere."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / ".local" / "share"
    return base / "Gambit" / "gambit.db"


def _is_synced_location(path: Path) -> bool:
    if any("onedrive" in part.lower() for part in path.parts):
        return True
    for name in _ONEDRIVE_ENV_VARS:
        root = os.environ.get(name)
        if root and path.is_relative_to(Path(root).resolve()):
            return True
    return False


def resolve_db_path(path: str | os.PathLike[str] | None = None) -> Path:
    """Return the database path to use, or raise if the location is unsafe.

    Order of precedence: the ``path`` argument, then the GAMBIT_DB_PATH environment
    variable, then the per-user local data folder.
    """
    chosen = path or os.environ.get(DB_PATH_ENV_VAR)
    db_path = (Path(chosen) if chosen else default_db_path()).expanduser().resolve()
    if _is_synced_location(db_path):
        raise UnsafeDatabasePathError(
            f"{db_path} is inside a OneDrive folder. Keep the active database on a local "
            f"path, or set {DB_PATH_ENV_VAR} to one."
        )
    return db_path


def connect(path: str | os.PathLike[str] | None = None) -> sqlite3.Connection:
    """Open the database with foreign key enforcement switched on."""
    db_path = resolve_db_path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if conn.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        conn.close()
        raise RuntimeError("SQLite did not enable foreign key enforcement.")
    return conn


def _run_script(conn: sqlite3.Connection, sql: str) -> None:
    """Run a SQL script as one transaction, so a failure leaves nothing half-built."""
    try:
        conn.executescript(f"BEGIN;\n{sql}\nCOMMIT;")
    except sqlite3.Error:
        if conn.in_transaction:
            conn.rollback()
        raise


def init_db(conn: sqlite3.Connection) -> None:
    """Create the schema on a new database, then load the catalog seed data.

    Safe to call repeatedly. A database built by a different schema version is
    rejected: there are no migrations yet, so rebuild it from the SQL files.
    """
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        _run_script(conn, SCHEMA_FILE.read_text(encoding="utf-8"))
    elif version != SCHEMA_VERSION:
        raise SchemaVersionError(
            f"Database has schema version {version} but this code expects "
            f"{SCHEMA_VERSION}. There are no migrations yet: create a new database."
        )
    _run_script(conn, SEED_FILE.read_text(encoding="utf-8"))

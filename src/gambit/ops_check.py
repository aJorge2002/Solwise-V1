"""Offline readiness check for Solwise databases and backups.

Output contains counts and stable problem codes only, never paths or customer data.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import tarfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from gambit.backup import BackupError, PREFIX, SUFFIX, default_data_dir, verify_backup


@dataclass(frozen=True)
class Readiness:
    ok: bool
    databases: int
    backup_age_hours: int | None
    problems: tuple[str, ...]

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"), sort_keys=True)


def _database_ok(path: Path) -> bool:
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            return conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        return False


def inspect(
    data_dir: Path | str,
    backup_dir: Path | str,
    *,
    now: datetime | None = None,
    max_backup_age_hours: int = 30,
) -> Readiness:
    """Check every top-level database and the newest backup without changing either."""
    data_dir, backup_dir = Path(data_dir), Path(backup_dir)
    problems: list[str] = []
    databases = sorted(data_dir.glob("*.db")) if data_dir.is_dir() else []
    if not databases:
        problems.append("database_missing")
    elif any(not _database_ok(path) for path in databases):
        problems.append("database_unreadable")

    archives = sorted(
        backup_dir.glob(f"{PREFIX}*{SUFFIX}"), key=lambda path: path.stat().st_mtime
    ) if backup_dir.is_dir() else []
    backup_age_hours: int | None = None
    if not archives:
        problems.append("backup_missing")
    else:
        latest = archives[-1]
        current = now or datetime.now(timezone.utc)
        backup_age_hours = int(max(0, current.timestamp() - latest.stat().st_mtime) // 3600)
        if backup_age_hours > max_backup_age_hours:
            problems.append("backup_stale")
        try:
            verify_backup(latest)
        except (BackupError, OSError, sqlite3.Error, tarfile.TarError):
            problems.append("backup_unrestorable")

    unique = tuple(dict.fromkeys(problems))
    return Readiness(not unique, len(databases), backup_age_hours, unique)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.ops_check")
    parser.add_argument("--data", default=None)
    parser.add_argument("--backups", default=None)
    parser.add_argument("--max-backup-age-hours", type=int, default=30)
    args = parser.parse_args(argv)
    data = Path(args.data) if args.data else default_data_dir()
    backups = Path(args.backups) if args.backups else data.parent / "backups"
    result = inspect(data, backups, max_backup_age_hours=max(1, args.max_backup_age_hours))
    print(result.to_json())
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

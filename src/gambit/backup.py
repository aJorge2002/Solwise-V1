"""Back up and restore Solwise's data folder (every SQLite database and the saved report folders) as one .tar.gz.

Databases are copied with SQLite's own backup API, so a copy taken while the app runs is consistent and includes
rows still in a -wal file. Used nightly on the server and once to move the PC's data across (2026-10-18).

    python -m gambit.backup create [--data DIR] [--out DIR] [--keep N]
    python -m gambit.backup restore ARCHIVE [--data DIR]
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from gambit.db.connection import default_db_path

PREFIX = "solwise-backup-"
SUFFIX = ".tar.gz"
DEFAULT_KEEP = 14
_SQLITE_SIDE_FILES = ("-wal", "-shm", "-journal")


class BackupError(RuntimeError):
    """The backup or restore could not be done safely; nothing was overwritten."""


def default_data_dir() -> Path:
    return default_db_path().parent


def _is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _copy_database(source: Path, target: Path) -> None:
    src = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupError(f"the copy of {source.name} failed SQLite's integrity check")
        dst.execute("PRAGMA journal_mode = DELETE")  # one self-contained file, no -wal beside it
    finally:
        dst.close()
        src.close()


def _stage(data_dir: Path, stage: Path, skip: Path | None) -> None:
    for item in sorted(data_dir.iterdir()):
        if skip is not None and item.resolve() == skip:
            continue
        if item.is_dir():
            shutil.copytree(item, stage / item.name)
        elif item.name.endswith(_SQLITE_SIDE_FILES):
            continue
        elif _is_sqlite(item):
            _copy_database(item, stage / item.name)
        else:
            shutil.copy2(item, stage / item.name)


def create_backup(data_dir: Path | str, out_dir: Path | str, keep: int = DEFAULT_KEEP, now: datetime | None = None) -> Path:
    """Write one archive of ``data_dir`` into ``out_dir`` and keep only the newest ``keep`` archives there."""
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    if not data_dir.is_dir():
        raise BackupError(f"no data folder at {data_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    archive = out_dir / f"{PREFIX}{stamp}{SUFFIX}"
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "data"
        stage.mkdir()
        _stage(data_dir, stage, out_dir.resolve())
        partial = archive.with_name(archive.name + ".part")
        with tarfile.open(partial, "w:gz") as tar:
            for item in sorted(stage.iterdir()):
                tar.add(item, arcname=item.name)
        os.chmod(partial, 0o600)  # customers' books: owner-only on the server
        partial.replace(archive)
    for old in sorted(out_dir.glob(f"{PREFIX}*{SUFFIX}"))[:-keep] if keep > 0 else []:
        old.unlink()
    return archive


def restore_backup(archive: Path | str, data_dir: Path | str) -> Path:
    """Unpack ``archive`` into ``data_dir``. Refuses if that folder already holds a database (stop and move it first)."""
    archive, data_dir = Path(archive), Path(data_dir)
    if data_dir.is_dir() and any(_is_sqlite(p) for p in data_dir.iterdir() if p.is_file()):
        raise BackupError(f"{data_dir} already holds databases; move them away first so nothing is overwritten")
    data_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(data_dir, filter="data")  # refuses absolute paths, .. and links out of the folder
    return data_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.backup", description="Back up or restore Solwise's data folder.")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("create", help="write one .tar.gz backup")
    make.add_argument("--data", default=None, help="data folder (default: where Solwise keeps gambit.db)")
    make.add_argument("--out", default=None, help="where archives go (default: <data>/../backups)")
    make.add_argument("--keep", type=int, default=DEFAULT_KEEP, help=f"archives to keep (default {DEFAULT_KEEP})")
    back = commands.add_parser("restore", help="unpack a backup into an empty data folder")
    back.add_argument("archive")
    back.add_argument("--data", default=None, help="data folder (default: where Solwise keeps gambit.db)")
    args = parser.parse_args(argv)
    data_dir = Path(args.data) if args.data else default_data_dir()
    try:
        if args.command == "create":
            out_dir = Path(args.out) if args.out else data_dir.parent / "backups"
            print(create_backup(data_dir, out_dir, keep=args.keep))
        else:
            print(restore_backup(args.archive, data_dir))
    except (BackupError, OSError, sqlite3.Error, tarfile.TarError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

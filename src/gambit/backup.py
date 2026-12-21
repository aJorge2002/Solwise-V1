"""Back up and restore Solwise's data folder (every SQLite database and the saved report folders) as one .tar.gz.

Databases are copied with SQLite's own backup API, so a copy taken while the app runs is consistent and includes
rows still in a -wal file. Used nightly on the server and once to move the PC's data across (2026-10-18).

    python -m gambit.backup create [--data DIR] [--out DIR] [--keep N]
    python -m gambit.backup restore ARCHIVE [--data DIR]
"""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from gambit.db.connection import default_db_path

PREFIX = "solwise-backup-"
SUFFIX = ".tar.gz"
DEFAULT_KEEP = 14
_SQLITE_SIDE_FILES = ("-wal", "-shm", "-journal")
ENCRYPTED_MAGIC = b"SOLWISE-BACKUP-1\n"
# 2026-12-21: public web pages kept for a week to make Leads searches quick; large, and rebuilt by searching
_NOT_BACKED_UP = ("outreach_pages.db",)
_NONCE_BYTES = 12
_TAG_BYTES = 16
_COPY_BYTES = 1024 * 1024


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
        if item.name.removesuffix("-wal").removesuffix("-shm") in _NOT_BACKED_UP:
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


def verify_backup(archive: Path | str) -> int:
    """Restore an archive in isolation and integrity-check every database in it."""
    archive = Path(archive)
    with tempfile.TemporaryDirectory() as tmp:
        restored = restore_backup(archive, Path(tmp) / "data")
        databases = sorted(restored.rglob("*.db"))
        if not databases:
            raise BackupError("the archive contains no databases")
        for path in databases:
            if not _is_sqlite(path):
                raise BackupError("the archive contains an unreadable database")
            try:
                conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
                try:
                    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise BackupError("a database in the archive failed its integrity check")
                finally:
                    conn.close()
            except sqlite3.Error as error:
                raise BackupError("the archive contains an unreadable database") from error
        return len(databases)


def _backup_key(encoded: str) -> bytes:
    try:
        key = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except (UnicodeEncodeError, binascii.Error, ValueError) as error:
        raise BackupError("SOLWISE_BACKUP_KEY is not valid url-safe base64") from error
    if len(key) != 32:
        raise BackupError("SOLWISE_BACKUP_KEY must decode to exactly 32 bytes")
    return key


def encrypt_backup(archive: Path | str, target: Path | str, encoded_key: str) -> Path:
    """Write one authenticated, encrypted archive without loading it all into memory."""
    archive, target = Path(archive), Path(target)
    if not archive.is_file():
        raise BackupError("the backup archive does not exist")
    if target.exists():
        raise BackupError("the encrypted target already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    if partial.exists():
        raise BackupError("an unfinished encrypted target already exists")
    nonce = os.urandom(_NONCE_BYTES)
    encryptor = Cipher(algorithms.AES(_backup_key(encoded_key)), modes.GCM(nonce)).encryptor()
    try:
        with archive.open("rb") as source, partial.open("xb") as output:
            output.write(ENCRYPTED_MAGIC)
            output.write(nonce)
            while chunk := source.read(_COPY_BYTES):
                output.write(encryptor.update(chunk))
            output.write(encryptor.finalize())
            output.write(encryptor.tag)
        os.chmod(partial, 0o600)
        partial.replace(target)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    return target


def decrypt_backup(encrypted: Path | str, target: Path | str, encoded_key: str) -> Path:
    """Decrypt an authenticated archive, refusing wrong keys and existing targets."""
    encrypted, target = Path(encrypted), Path(target)
    if target.exists():
        raise BackupError("the decrypted target already exists")
    minimum = len(ENCRYPTED_MAGIC) + _NONCE_BYTES + _TAG_BYTES
    if not encrypted.is_file() or encrypted.stat().st_size < minimum:
        raise BackupError("the encrypted backup is incomplete")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    if partial.exists():
        raise BackupError("an unfinished decrypted target already exists")
    try:
        with encrypted.open("rb") as source:
            if source.read(len(ENCRYPTED_MAGIC)) != ENCRYPTED_MAGIC:
                raise BackupError("the file is not a Solwise encrypted backup")
            nonce = source.read(_NONCE_BYTES)
            ciphertext_bytes = encrypted.stat().st_size - minimum
            source.seek(-_TAG_BYTES, os.SEEK_END)
            tag = source.read(_TAG_BYTES)
            source.seek(len(ENCRYPTED_MAGIC) + _NONCE_BYTES)
            decryptor = Cipher(algorithms.AES(_backup_key(encoded_key)), modes.GCM(nonce, tag)).decryptor()
            with partial.open("xb") as output:
                left = ciphertext_bytes
                while left:
                    chunk = source.read(min(_COPY_BYTES, left))
                    if not chunk:
                        raise BackupError("the encrypted backup is truncated")
                    left -= len(chunk)
                    output.write(decryptor.update(chunk))
                output.write(decryptor.finalize())
        os.chmod(partial, 0o600)
        partial.replace(target)
    except InvalidTag as error:
        partial.unlink(missing_ok=True)
        raise BackupError("the encrypted backup failed authentication") from error
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    return target


def verify_encrypted_backup(encrypted: Path | str, encoded_key: str) -> int:
    """Authenticate, decrypt and restore-check an encrypted backup in temporary storage."""
    with tempfile.TemporaryDirectory() as tmp:
        archive = decrypt_backup(encrypted, Path(tmp) / "backup.tar.gz", encoded_key)
        return verify_backup(archive)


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
    check = commands.add_parser("verify", help="restore an archive temporarily and integrity-check every database")
    check.add_argument("archive")
    encrypt = commands.add_parser("encrypt", help="encrypt a backup for off-site storage")
    encrypt.add_argument("archive")
    encrypt.add_argument("--out", required=True)
    decrypt = commands.add_parser("decrypt", help="decrypt an off-site backup")
    decrypt.add_argument("archive")
    decrypt.add_argument("--out", required=True)
    encrypted_check = commands.add_parser("verify-encrypted", help="authenticate, decrypt and restore-check a backup")
    encrypted_check.add_argument("archive")
    args = parser.parse_args(argv)
    requested_data = getattr(args, "data", None)
    data_dir = Path(requested_data) if requested_data else default_data_dir()
    try:
        if args.command == "create":
            out_dir = Path(args.out) if args.out else data_dir.parent / "backups"
            print(create_backup(data_dir, out_dir, keep=args.keep))
        elif args.command == "restore":
            print(restore_backup(args.archive, data_dir))
        elif args.command == "verify":
            print(f"ok: {verify_backup(args.archive)} databases")
        elif args.command == "encrypt":
            print(encrypt_backup(args.archive, args.out, os.environ.get("SOLWISE_BACKUP_KEY", "")))
        elif args.command == "decrypt":
            print(decrypt_backup(args.archive, args.out, os.environ.get("SOLWISE_BACKUP_KEY", "")))
        else:
            print(f"ok: {verify_encrypted_backup(args.archive, os.environ.get('SOLWISE_BACKUP_KEY', ''))} databases")
    except (BackupError, OSError, sqlite3.Error, tarfile.TarError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

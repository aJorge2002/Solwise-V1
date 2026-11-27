"""gambit.backup: a consistent copy of every Solwise database and report folder, used nightly on the server and once to move the PC's data (2026-10-18)."""
import sqlite3
import tarfile
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta, timezone

import pytest

from gambit import backup


def make_db(path, rows):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL")  # sources.db runs in WAL mode; its newest rows sit in the -wal file
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.executemany("INSERT INTO t VALUES (?)", [(r,) for r in rows])
    conn.commit()
    return conn  # left open, as the running app would


def rows_in(path):
    conn = sqlite3.connect(path)
    try:
        return [r[0] for r in conn.execute("SELECT v FROM t ORDER BY rowid")]
    finally:
        conn.close()


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "Gambit"
    folder.mkdir()
    open_conns = [make_db(folder / "gambit.db", ["a"]), make_db(folder / "waitlist.db", ["x@example.com", "y@example.com"])]
    (folder / "research" / "owner1").mkdir(parents=True)
    (folder / "research" / "owner1" / "r1.json").write_text('{"ok": true}', encoding="utf-8")
    yield folder
    for conn in open_conns:
        conn.close()


def test_backup_holds_every_database_including_rows_still_in_the_wal_file_and_the_report_folders(data, tmp_path):
    archive = backup.create_backup(data, tmp_path / "out")
    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored)
    assert rows_in(restored / "gambit.db") == ["a"]
    assert rows_in(restored / "waitlist.db") == ["x@example.com", "y@example.com"]
    assert (restored / "research" / "owner1" / "r1.json").read_text(encoding="utf-8") == '{"ok": true}'
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert not any(n.endswith(("-wal", "-shm", "-journal")) for n in names)


def test_a_backup_folder_inside_the_data_folder_is_never_copied_into_itself(data):
    first = backup.create_backup(data, data / "backups")
    second = backup.create_backup(data, data / "backups", now=datetime.now(timezone.utc) + timedelta(seconds=1))
    with tarfile.open(second) as tar:
        assert not any(n.startswith("backups") for n in tar.getnames())
    assert first.exists() and second.exists()


def test_only_the_newest_backups_are_kept(data, tmp_path):
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    made = [backup.create_backup(data, tmp_path / "out", keep=3, now=start + timedelta(days=i)) for i in range(5)]
    left = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert left == sorted(p.name for p in made[-3:])


def test_restore_refuses_to_overwrite_existing_databases(data, tmp_path):
    archive = backup.create_backup(data, tmp_path / "out")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(archive, data)
    assert rows_in(data / "gambit.db") == ["a"]


def test_a_missing_data_folder_is_an_error_not_an_empty_backup(tmp_path):
    with pytest.raises(backup.BackupError):
        backup.create_backup(tmp_path / "nowhere", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_the_command_line_backs_up_and_restores(data, tmp_path, capsys):
    assert backup.main(["create", "--data", str(data), "--out", str(tmp_path / "out")]) == 0
    archive = capsys.readouterr().out.strip().splitlines()[-1]
    assert backup.main(["restore", archive, "--data", str(tmp_path / "new")]) == 0
    assert rows_in(tmp_path / "new" / "waitlist.db") == ["x@example.com", "y@example.com"]


def test_verify_restores_to_a_temporary_folder_and_checks_every_database(data, tmp_path):
    archive = backup.create_backup(data, tmp_path / "out")
    assert backup.verify_backup(archive) == 2
    assert backup.main(["verify", str(archive)]) == 0


def test_verify_refuses_an_archive_with_a_corrupt_database(tmp_path):
    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "broken.db").write_bytes(b"SQLite format 3\x00not a database")
    archive = tmp_path / "broken.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(staged / "broken.db", arcname="broken.db")
    with pytest.raises(backup.BackupError):
        backup.verify_backup(archive)


def test_encrypted_export_round_trips_and_is_verified_before_offsite_copy(data, tmp_path):
    archive = backup.create_backup(data, tmp_path / "out")
    key = urlsafe_b64encode(bytes(range(32))).decode("ascii")
    encrypted = backup.encrypt_backup(archive, tmp_path / "offsite" / "backup.enc", key)

    assert encrypted.read_bytes().startswith(backup.ENCRYPTED_MAGIC)
    assert archive.read_bytes() not in encrypted.read_bytes()
    assert backup.verify_encrypted_backup(encrypted, key) == 2


def test_encrypted_export_refuses_wrong_keys_and_existing_targets(data, tmp_path):
    archive = backup.create_backup(data, tmp_path / "out")
    key = urlsafe_b64encode(bytes(range(32))).decode("ascii")
    other = urlsafe_b64encode(bytes(reversed(range(32)))).decode("ascii")
    encrypted = backup.encrypt_backup(archive, tmp_path / "backup.enc", key)

    with pytest.raises(backup.BackupError):
        backup.verify_encrypted_backup(encrypted, other)
    with pytest.raises(backup.BackupError):
        backup.encrypt_backup(archive, encrypted, key)

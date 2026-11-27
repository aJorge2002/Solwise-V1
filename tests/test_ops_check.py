import os
import sqlite3
from datetime import datetime, timedelta, timezone

from gambit import backup, ops_check


def make_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (v INTEGER)")
    conn.commit()
    conn.close()


def test_readiness_checks_every_database_and_the_latest_restorable_backup(tmp_path):
    data = tmp_path / "Gambit"
    data.mkdir()
    make_db(data / "gambit.db")
    make_db(data / "crm.db")
    archives = tmp_path / "backups"
    archive = backup.create_backup(data, archives)
    now = datetime(2026, 11, 27, 20, tzinfo=timezone.utc)
    stamp = now.timestamp()
    os.utime(archive, (stamp, stamp))

    result = ops_check.inspect(data, archives, now=now)

    assert result.ok is True
    assert result.databases == 2
    assert result.backup_age_hours == 0
    assert result.problems == ()


def test_readiness_reports_stale_backup_and_bad_database_without_exposing_paths(tmp_path):
    data = tmp_path / "Gambit"
    data.mkdir()
    (data / "broken.db").write_bytes(b"not sqlite")
    archives = tmp_path / "backups"
    archives.mkdir()
    old = archives / "solwise-backup-old.tar.gz"
    old.write_bytes(b"not a tar")
    now = datetime(2026, 11, 27, 20, tzinfo=timezone.utc)
    stamp = (now - timedelta(hours=40)).timestamp()
    os.utime(old, (stamp, stamp))

    result = ops_check.inspect(data, archives, now=now, max_backup_age_hours=30)

    assert result.ok is False
    assert set(result.problems) == {"database_unreadable", "backup_stale", "backup_unrestorable"}
    assert str(tmp_path) not in result.to_json()

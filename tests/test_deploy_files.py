"""The server's deploy files agree with the code (2026-10-18, AWS Lightsail; docs/deploy-lightsail.md).

Docker is not run here: these check the files' content so a mismatch is caught before it reaches the server."""
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (ROOT / "deploy" / "compose.yml").read_text(encoding="utf-8")
TUNNEL = (ROOT / "deploy" / "cloudflared" / "config.yml").read_text(encoding="utf-8")
ENV_EXAMPLE = (ROOT / "deploy" / "env.example").read_text(encoding="utf-8")
BACKUP_CRON = (ROOT / "deploy" / "solwise-backup.cron").read_text(encoding="utf-8")


def test_the_image_installs_exactly_the_pinned_dependencies():
    wanted = set(tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"])
    installed = set(re.search(r"pip install --no-cache-dir ([^\n]+)", DOCKERFILE).group(1).split())
    assert installed == wanted
    assert "FROM python:3.13" in DOCKERFILE  # pyproject needs Python >= 3.13


def test_the_image_installs_the_matching_extra_with_cpu_only_torch_and_sets_up_the_model_at_build():
    """2026-12-19 (deployment): the "matching" extra with the same pins, PyTorch from its CPU-only index, and the
    pinned model set up by the explicit script at build time, outside the mounted /data volume, read offline."""
    extra = set(tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
                ["matching"])
    line = re.search(r"pip install --no-cache-dir (rapidfuzz[^\n]+)", DOCKERFILE).group(1).split()
    assert set(line) == extra
    assert re.search(r"pip install --no-cache-dir --index-url https://download\.pytorch\.org/whl/cpu torch==\S+\n",
                     DOCKERFILE)
    assert DOCKERFILE.index("whl/cpu torch") < DOCKERFILE.index("sentence-transformers==")
    assert "python scripts/setup_semantic_model.py --data-dir /opt/solwise && rm -rf /tmp/hf" in DOCKERFILE
    for setting in ("GAMBIT_SEMANTIC_MODEL_ROOT=/opt/solwise", "GAMBIT_SEMANTIC_PRELOAD=1", "HF_HUB_OFFLINE=1",
                    "TRANSFORMERS_OFFLINE=1"):
        assert setting in DOCKERFILE
    assert not re.search(r"^COPY (tests|\.venv|venv|data|\.env)", DOCKERFILE, re.M)   # no venv, cache, data or keys
    assert DOCKERFILE.index("setup_semantic_model.py --data-dir") < DOCKERFILE.index("USER solwise")


def test_the_image_keeps_data_under_the_mounted_volume_and_does_not_run_as_root():
    assert "LOCALAPPDATA=/data" in DOCKERFILE
    assert re.search(r"^USER solwise$", DOCKERFILE, re.M)
    assert "/healthz" in DOCKERFILE
    assert "/srv/solwise/data:/data" in COMPOSE


@pytest.fixture
def server_data_dir(tmp_path, monkeypatch):
    """As in the container: LOCALAPPDATA set, no per-store path variables."""
    for name in ("GAMBIT_DB_PATH", "GAMBIT_AI_DB_PATH", "GAMBIT_BOOKS_DB_PATH", "GAMBIT_SALES_DB_PATH", "GAMBIT_SESSIONS_DB_PATH",
                 "GAMBIT_CHAT_DB_PATH", "GAMBIT_BALANCE_DB_PATH", "GAMBIT_DOCUMENTS_DB_PATH", "GAMBIT_SOURCES_DB_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    (tmp_path / "Gambit").mkdir()  # made by the first database the app opens
    return (tmp_path / "Gambit").resolve()


def test_every_database_lands_in_the_one_data_folder_that_is_backed_up(server_data_dir):
    from gambit.auth.session_db import SQLiteSessionStore
    from gambit.backup import default_data_dir
    from gambit.balance_store import BalanceStore
    from gambit.books_store.sqlite_repository import default_books_db_path
    from gambit.db.connection import resolve_db_path
    from gambit.documents_store import DocumentStore
    from gambit.insights.chat_store import ChatStore
    from gambit.insights.ledger import default_ai_db_path
    from gambit.sales_store.store import SalesStore
    from gambit.sources_store import SourceStore

    paths = [resolve_db_path(), default_books_db_path(), default_ai_db_path()]
    paths += [cls().path for cls in (BalanceStore, DocumentStore, SourceStore, ChatStore, SalesStore, SQLiteSessionStore)]
    assert default_data_dir().resolve() == server_data_dir
    for path in paths:
        assert Path(path).resolve().parent == server_data_dir, path


def test_compose_runs_one_app_behind_the_local_tunnel_in_production():
    assert "network_mode: host" in COMPOSE and "restart: unless-stopped" in COMPOSE
    assert "GAMBIT_ENV: production" in COMPOSE and 'GAMBIT_TRUST_PROXY: "1"' in COMPOSE
    assert "GAMBIT_PUBLIC_URL: https://solwise.org" in COMPOSE
    assert "replicas" not in COMPOSE and "scale" not in COMPOSE  # SQLite and held uploads need a single process
    assert "env_file: .env" in COMPOSE


def test_tunnel_image_is_pinned_and_nightly_backup_is_restored_and_checked():
    assert "cloudflare/cloudflared@sha256:" in COMPOSE
    assert "cloudflare/cloudflared:latest" not in COMPOSE
    assert "python -m gambit.backup create --keep 14" in BACKUP_CRON
    assert "python -m gambit.ops_check --max-backup-age-hours 30" in BACKUP_CRON


def test_offsite_copy_runs_after_the_backup_and_uploads_only_the_encrypted_file():
    cron = (ROOT / "deploy" / "solwise-export.cron").read_text(encoding="utf-8")
    export = (ROOT / "deploy" / "export-offsite.sh").read_text(encoding="utf-8")
    assert re.search(r"^45 3 \* \* \* root /bin/sh /opt/solwise/deploy/export-offsite\.sh ", cron, re.M)
    assert re.search(r"^15 3 \* \* \* ", BACKUP_CRON, re.M)  # the backup it copies runs first
    assert 'sh "$deploy/export-backup.sh"' in export  # verify, encrypt, restore-check before any upload
    assert re.search(r'copyto "\$staging/\$name" ', export)
    assert re.search(r"^name=\$\(basename \"\$latest\"\)\.enc$", export, re.M)  # never the plain archive
    assert "--no-check-dest" in export and "--s3-no-head" in export  # works with an add-only key


def test_offsite_setup_keeps_secrets_off_command_lines_and_out_of_the_repo():
    setup = (ROOT / "deploy" / "set-backup-export.sh").read_text(encoding="utf-8")
    assert 'read -r -s -p "Paste the Secret access key' in setup
    assert "rclone config create" not in setup and "--s3-secret-access-key" not in setup
    assert "umask 077" in setup and 'chmod 600 "$CONF_DIR/rclone.conf"' in setup
    assert "unset AWS_SECRET" in setup and "unset KEY" in setup
    assert "^SOLWISE_BACKUP_KEY=.+" in setup  # an existing key is kept, never replaced
    assert "/etc/solwise" in setup and "rclone.conf" not in COMPOSE


def test_the_tunnel_sends_only_solwise_hostnames_to_the_app_port():
    from gambit.web.app import DEFAULT_PORT
    hosts = re.findall(r"hostname: (\S+)", TUNNEL)
    assert hosts == ["solwise.org", "www.solwise.org", "test.solwise.org"]
    assert TUNNEL.count(f"service: http://127.0.0.1:{DEFAULT_PORT}") == len(hosts)
    assert TUNNEL.rstrip().endswith("service: http_status:404")


def test_the_env_example_holds_no_secret_values():
    for line in ENV_EXAMPLE.splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, value = line.partition("=")
            assert value in ("", "1"), name


def test_server_files_use_unix_line_endings():
    for path in [ROOT / "Dockerfile", *(ROOT / "deploy").rglob("*")]:
        if path.is_file():
            assert b"\r\n" not in path.read_bytes(), path

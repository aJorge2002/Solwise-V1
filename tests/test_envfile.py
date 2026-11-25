"""run.py reads a local .env (2026-11-21): settings already in the environment always win; values are never printed."""

from __future__ import annotations

from gambit.envfile import load_env_file


def test_loads_missing_settings_only(tmp_path):
    path = tmp_path / ".env"
    path.write_text("# comment\n\nOPENAI_API_KEY=sk-test-123\nGAMBIT_OUTREACH_OPENAI_MODEL = \"model-x\"\n"
                    "export GAMBIT_OUTREACH_RUN_MAX_USD='0.25'\nGROQ_API_KEY=from-file\nnot a setting\n=novalue\n",
                    encoding="utf-8")
    env = {"GROQ_API_KEY": "already-set"}
    loaded = load_env_file(path, env)
    assert env == {"GROQ_API_KEY": "already-set", "OPENAI_API_KEY": "sk-test-123", "GAMBIT_OUTREACH_OPENAI_MODEL": "model-x",
                   "GAMBIT_OUTREACH_RUN_MAX_USD": "0.25"}
    assert sorted(loaded) == ["GAMBIT_OUTREACH_OPENAI_MODEL", "GAMBIT_OUTREACH_RUN_MAX_USD", "OPENAI_API_KEY"]


def test_missing_file_is_fine(tmp_path):
    env: dict[str, str] = {}
    assert load_env_file(tmp_path / "none.env", env) == [] and env == {}


def test_byte_order_mark_and_crlf(tmp_path):
    path = tmp_path / ".env"
    path.write_bytes("﻿OPENAI_API_KEY=sk-abc\r\nX=1\r\n".encode("utf-8"))
    env: dict[str, str] = {}
    load_env_file(path, env)
    assert env == {"OPENAI_API_KEY": "sk-abc", "X": "1"}

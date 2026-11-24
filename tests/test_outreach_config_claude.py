"""Outreach AI provider settings (2026-11-23, owner: Outreach on Claude). Claude or OpenAI, each set fully or not at all."""

from __future__ import annotations

import pytest

from gambit.outreach.config import OutreachConfig, OutreachConfigError

CLAUDE = {"ANTHROPIC_API_KEY": "sk-ant-test", "GAMBIT_OUTREACH_CLAUDE_MODEL": "claude-sonnet-5-5",
          "GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "2.00", "GAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK": "10.00"}
OPENAI = {"OPENAI_API_KEY": "k", "GAMBIT_OUTREACH_OPENAI_MODEL": "m",
          "GAMBIT_OUTREACH_PRICE_INPUT_USD_PER_MTOK": "0.75", "GAMBIT_OUTREACH_PRICE_OUTPUT_USD_PER_MTOK": "4.50"}


def test_claude_settings_turn_on_claude():
    cfg = OutreachConfig.from_env(CLAUDE)
    assert cfg.ai.provider == "claude" and cfg.ai.model == "claude-sonnet-5-5" and cfg.ai.api_key == "sk-ant-test"
    assert cfg.ai.search_micro_per_call == 10_000   # 10.00 USD per 1000 searches
    assert cfg.ai.pricing.cost_micro(1_000_000, 0) == 2_000_000
    assert cfg.openai is cfg.ai   # existing callers keep working


def test_search_price_can_be_set():
    cfg = OutreachConfig.from_env({**CLAUDE, "GAMBIT_OUTREACH_SEARCH_USD_PER_1000": "5.00"})
    assert cfg.ai.search_micro_per_call == 5_000


def test_partial_claude_settings_stop_startup():
    with pytest.raises(OutreachConfigError):
        OutreachConfig.from_env({"ANTHROPIC_API_KEY": "sk-ant-test", "GAMBIT_OUTREACH_CLAUDE_MODEL": "claude-sonnet-5-5"})
    with pytest.raises(OutreachConfigError):
        OutreachConfig.from_env({k: v for k, v in CLAUDE.items() if k != "ANTHROPIC_API_KEY"})


def test_both_providers_need_a_choice():
    with pytest.raises(OutreachConfigError):
        OutreachConfig.from_env({**CLAUDE, **OPENAI})
    cfg = OutreachConfig.from_env({**CLAUDE, **OPENAI, "GAMBIT_OUTREACH_AI": "openai"})
    assert cfg.ai.provider == "openai" and cfg.ai.model == "m" and cfg.ai.pricing.cost_micro(1_000_000, 0) == 750_000
    assert OutreachConfig.from_env({**CLAUDE, **OPENAI, "GAMBIT_OUTREACH_AI": "claude"}).ai.provider == "claude"


def test_a_chosen_provider_must_be_set_up():
    with pytest.raises(OutreachConfigError):
        OutreachConfig.from_env({**OPENAI, "GAMBIT_OUTREACH_AI": "claude"})
    with pytest.raises(OutreachConfigError):
        OutreachConfig.from_env({**CLAUDE, "GAMBIT_OUTREACH_AI": "gemini"})


def test_openai_only_unchanged():
    cfg = OutreachConfig.from_env(OPENAI)
    assert cfg.ai.provider == "openai" and cfg.openai is cfg.ai and cfg.ai.effort == "low"


def test_nothing_set_means_no_paid_ai():
    assert OutreachConfig.from_env({}).ai is None

"""A cheaper Claude model for chosen outreach jobs (2026-12-08, owner: cut model cost). A fake SDK records each request;
no network, no key."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from gambit.outreach import runs
from gambit.outreach.claude_client import ClaudeClient, has_fallback
from gambit.outreach.config import OutreachConfig, OutreachConfigError

CLAUDE = {"ANTHROPIC_API_KEY": "sk-ant-test", "GAMBIT_OUTREACH_CLAUDE_MODEL": "claude-sonnet-5-5",
          "GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "2.00", "GAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK": "10.00"}
FAST = {"GAMBIT_OUTREACH_CLAUDE_FAST_MODEL": "claude-haiku-5-5",
        "GAMBIT_OUTREACH_CLAUDE_FAST_PRICE_INPUT_USD_PER_MTOK": "0.10",
        "GAMBIT_OUTREACH_CLAUDE_FAST_PRICE_OUTPUT_USD_PER_MTOK": "0.50",
        "GAMBIT_OUTREACH_CLAUDE_FAST_FOR": "brief, search, fit"}


def reply(text, searches=0):
    usage = {"input_tokens": 1000, "output_tokens": 200}
    if searches:
        usage["server_tool_use"] = {"web_search_requests": searches}
    return {"content": [{"type": "text", "text": text, "citations": []}], "stop_reason": "end_turn", "usage": usage}


class FakeSdk:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.beta = self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0)


def test_without_fast_settings_every_job_uses_the_main_model():
    ai = OutreachConfig.from_env(CLAUDE).ai
    assert ai.routes == () and ai.route("outreach_brief") == (ai.model, ai.pricing)


def test_fast_settings_route_only_the_named_jobs():
    ai = OutreachConfig.from_env({**CLAUDE, **FAST}).ai
    model, pricing = ai.route("outreach_brief")
    assert model == "claude-haiku-5-5" and pricing.cost_micro(1_000_000, 1_000_000) == 600_000
    assert ai.route("outreach_search")[0] == ai.route("outreach_fit")[0] == "claude-haiku-5-5"
    assert ai.route("outreach_draft") == ("claude-sonnet-5-5", ai.pricing)   # drafts stay on the main model
    assert ai.route(None)[0] == "claude-sonnet-5-5"


@pytest.mark.parametrize("change", [
    {"GAMBIT_OUTREACH_CLAUDE_FAST_FOR": ""},                       # part of the set missing
    {"GAMBIT_OUTREACH_CLAUDE_FAST_PRICE_OUTPUT_USD_PER_MTOK": ""},
    {"GAMBIT_OUTREACH_CLAUDE_FAST_FOR": "brief, emails"},          # unknown job
    {"GAMBIT_OUTREACH_CLAUDE_FAST_FOR": " , "},                     # no job at all
])
def test_bad_fast_settings_stop_startup(change):
    with pytest.raises(OutreachConfigError):
        OutreachConfig.from_env({**CLAUDE, **FAST, **change})


def test_only_haiku_models_lose_the_server_side_fallback():
    assert has_fallback("claude-sonnet-5-5") and not has_fallback("claude-haiku-5-5")


def test_haiku_jobs_leave_out_the_fallback():
    sdk = FakeSdk(reply("SUMMARY: x", searches=2), reply(json.dumps({"subject": "s", "body": "b", "facts_used": []})))
    c = ClaudeClient(OutreachConfig.from_env({**CLAUDE, **FAST}).ai, sdk=sdk)
    c.research("Valley Oak", "https://valleyoak.test", "Fresno, CA", "web design", [])
    brief = sdk.calls[0]
    assert brief["model"] == "claude-haiku-5-5" and c.last_model == "claude-haiku-5-5" and c.last_searches == 2
    assert "fallbacks" not in brief and "betas" not in brief
    assert brief["tools"][0]["type"] == "web_search_20250305" and brief["tools"][0]["max_uses"] == 3
    c.write({"organization": "Valley Oak"})
    draft = sdk.calls[1]
    assert draft["model"] == "claude-sonnet-5-5" and draft["fallbacks"] == "default"


def test_every_search_job_uses_the_basic_tool_that_returns_citations():
    sdk = FakeSdk(reply(json.dumps({"candidates": []}), searches=1))
    c = ClaudeClient(OutreachConfig.from_env(CLAUDE).ai, sdk=sdk)
    c.search("plumbers in Fresno, CA")
    assert sdk.calls[0]["tools"][0]["type"] == "web_search_20250305" and sdk.calls[0]["fallbacks"] == "default"


class Ledger:
    def __init__(self):
        self.reserved, self.settled = [], []

    def reserve(self, owner, **kw):
        self.reserved.append(kw)
        return len(self.reserved)

    def settle(self, reservation, **kw):
        self.settled.append(kw)

    def fail(self, reservation, **kw):
        raise AssertionError("not expected")


def test_meter_records_and_charges_the_routed_model():
    cfg = OutreachConfig.from_env({**CLAUDE, **FAST, "GAMBIT_OUTREACH_RUN_MAX_USD": "3.00"})
    ledger = Ledger()
    deps = SimpleNamespace(config=cfg, ledger=ledger, limits=None)
    client = SimpleNamespace(last_searches=2)
    meter = runs._Meter("owner-1", deps)
    meter.call(runs.PURPOSE_BRIEF, 60_000, 5_000, lambda: ("ok", 40_000, 1_000), client=client, max_searches=3)
    assert ledger.reserved[0]["model"] == "claude-haiku-5-5"
    # 40k × $0.10 + 1k × $0.50 per MTok = $0.0045, plus 2 searches × $0.01
    assert ledger.settled[0]["cost_micro"] == 4_500 + 20_000
    meter.call(runs.PURPOSE_WRITE, 2_000, 4_000, lambda: ("ok", 2_000, 500))
    assert ledger.reserved[1]["model"] == "claude-sonnet-5-5" and ledger.settled[1]["cost_micro"] == 4_000 + 5_000

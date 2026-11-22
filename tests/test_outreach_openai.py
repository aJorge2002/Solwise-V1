"""Outreach (2026-11-21): configuration and the OpenAI client. A fake opener stands in for api.openai.com."""

from __future__ import annotations

import json
import urllib.error

import pytest

from gambit.outreach.config import OutreachConfig, OutreachConfigError
from gambit.outreach.openai_client import OpenAIClient, OpenAIError

FULL = {"OPENAI_API_KEY": "sk-test", "GAMBIT_OUTREACH_OPENAI_MODEL": "test-model",
        "GAMBIT_OUTREACH_PRICE_INPUT_USD_PER_MTOK": "1.00", "GAMBIT_OUTREACH_PRICE_OUTPUT_USD_PER_MTOK": "4.00"}


class Reply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return json.dumps(self.data).encode()


class Opener:
    def __init__(self, data=None, status=None):
        self.data, self.status, self.requests = data, status, []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if self.status:
            raise urllib.error.HTTPError(request.full_url, self.status, "x", {}, None)
        return Reply(self.data)


def answer(obj, inp=900, out=200):
    return {"output": [{"type": "web_search_call"},
                       {"type": "message", "content": [{"type": "output_text", "text": json.dumps(obj)}]}],
            "usage": {"input_tokens": inp, "output_tokens": out}}


def client(opener):
    return OpenAIClient(OutreachConfig.from_env(FULL).openai, opener)


def test_not_configured_without_settings():
    cfg = OutreachConfig.from_env({"OPENAI_API_KEY": "sk-only"})
    assert cfg.openai is None and cfg.mode == "live"
    assert OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}).mode == "demo"


def test_partial_config_raises():
    for missing in FULL:
        env = {k: v for k, v in FULL.items() if k != missing}
        if missing == "OPENAI_API_KEY" or len(env) > 1:
            with pytest.raises(OutreachConfigError):
                OutreachConfig.from_env(env)
    with pytest.raises(OutreachConfigError):
        OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "maybe"})


def test_full_config_prices():
    cfg = OutreachConfig.from_env(FULL)
    assert cfg.openai.model == "test-model" and cfg.openai.pricing.cost_micro(1_000_000, 0) == 1_000_000
    assert cfg.run_max_micro == 1_000_000


def test_write_parses_structured_output():
    opener = Opener(answer({"subject": "Hi", "body": "Body?", "facts_used": ["R1", "S1"]}))
    draft, inp, out = client(opener).write({"recipient_facts": []})
    assert draft == {"subject": "Hi", "body": "Body?", "facts_used": ["R1", "S1"]} and (inp, out) == (900, 200)
    req = opener.requests[0]
    sent = json.loads(req.data)
    assert req.full_url == "https://api.openai.com/v1/responses" and req.get_header("Authorization") == "Bearer sk-test"
    assert sent["model"] == "test-model" and sent["text"]["format"]["type"] == "json_schema" and "tools" not in sent


def test_search_drops_emails_and_bad_sites():
    opener = Opener(answer({"candidates": [
        {"name": "Valley Oak Property Group", "website": "https://valleyoak.example/"},
        {"name": "Mail Me", "website": "mailto:boss@x.example"},
        {"name": "jane@x.example", "website": "https://x.example"},
        {"name": "No Site", "website": "ftp://x.example"}]}))
    found, _, _ = client(opener).search("property managers in Fresno")
    assert [(c.name, c.website, c.source) for c in found] == [("Valley Oak Property Group", "https://valleyoak.example/", "openai_search")]
    assert json.loads(opener.requests[0].data)["tools"] == [{"type": "web_search"}]


def test_errors_are_coded():
    with pytest.raises(OpenAIError) as e:
        client(Opener(status=401)).write({})
    assert e.value.code == "auth"
    with pytest.raises(OpenAIError) as e:
        client(Opener({"output": [], "usage": {}})).write({})
    assert e.value.code == "malformed"


# ---- thinking level and output limits (2026-11-21)
def test_low_effort_and_room_for_thinking_by_default():
    opener = Opener(answer({"subject": "Hi", "body": "Body?", "facts_used": ["R1", "S1"]}))
    client(opener).write({})
    sent = json.loads(opener.requests[0].data)
    assert sent["reasoning"]["effort"] == "low" and sent["max_output_tokens"] >= 2000
    opener = Opener(answer({"candidates": []}))
    client(opener).search("x")
    sent = json.loads(opener.requests[0].data)
    assert sent["reasoning"]["effort"] == "low" and sent["max_output_tokens"] >= 4000


def test_effort_setting_and_none_for_models_without_thinking():
    cfg = OutreachConfig.from_env({**FULL, "GAMBIT_OUTREACH_OPENAI_EFFORT": "minimal"})
    opener = Opener(answer({"subject": "Hi", "body": "B?", "facts_used": []}))
    OpenAIClient(cfg.openai, opener).write({})
    assert json.loads(opener.requests[0].data)["reasoning"]["effort"] == "minimal"
    cfg = OutreachConfig.from_env({**FULL, "GAMBIT_OUTREACH_OPENAI_EFFORT": "off"})
    opener = Opener(answer({"subject": "Hi", "body": "B?", "facts_used": []}))
    OpenAIClient(cfg.openai, opener).write({})
    assert "reasoning" not in json.loads(opener.requests[0].data)
    with pytest.raises(OutreachConfigError):
        OutreachConfig.from_env({**FULL, "GAMBIT_OUTREACH_OPENAI_EFFORT": "huge"})


def test_cut_off_reply_is_a_clear_error():
    reply = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [], "usage": {}}
    with pytest.raises(OpenAIError) as e:
        client(Opener(reply)).write({})
    assert e.value.code == "truncated"


# ---- round 2 (2026-11-22): site reading, fit judgement, reasoning summaries for the live feed
def with_summary(obj, summary):
    data = answer(obj)
    data["output"].insert(0, {"type": "reasoning", "summary": [{"type": "summary_text", "text": summary}]})
    return data


def test_reasoning_summary_is_requested_and_kept():
    opener = Opener(with_summary({"subject": "Hi", "body": "B?", "facts_used": []}, "Checking the four buildings."))
    c = client(opener)
    c.write({})
    assert json.loads(opener.requests[0].data)["reasoning"] == {"effort": "low", "summary": "auto"}
    assert c.last_summary == "Checking the four buildings."
    c2 = client(Opener(answer({"subject": "Hi", "body": "B?", "facts_used": []})))
    c2.write({})
    assert c2.last_summary == ""


def test_analyze_site_and_assess_use_their_own_schemas():
    opener = Opener(answer({"business_name": "X", "service": "s", "buyer_kind": "other", "extra_words": [], "next_step": "n",
                            "summary": "", "facts": []}))
    raw, _, _ = client(opener).analyze_site("[https://x.example/]\nWe do things.")
    sent = json.loads(opener.requests[0].data)
    assert raw["business_name"] == "X" and sent["text"]["format"]["name"] == "site_profile" and "tools" not in sent
    opener = Opener(answer({"score": 7, "fits": True, "angle": "a", "location_quote": "", "reasons": []}))
    raw, _, _ = client(opener).assess({"offer": "x", "organization": "Y", "pages": "text"})
    assert raw["score"] == 7 and json.loads(opener.requests[0].data)["text"]["format"]["name"] == "prospect_fit"

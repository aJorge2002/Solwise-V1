"""Outreach's Claude client (2026-11-23, owner: Outreach on Claude). A fake SDK records each request; no network, no key."""

from __future__ import annotations

import json

import anthropic
import pytest

from gambit.outreach.claude_client import CANDIDATE_SEARCH_TOOL, WEB_SEARCH_TOOL, ClaudeClient
from gambit.outreach.config import OutreachConfig
from gambit.outreach.openai_client import OpenAIError

ENV = {"ANTHROPIC_API_KEY": "sk-ant-test", "GAMBIT_OUTREACH_CLAUDE_MODEL": "claude-sonnet-5-5",
       "GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "2.00", "GAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK": "10.00"}


def reply(text, *, stop="end_turn", searches=0, thinking="", citations=None, inp=1200, out=300):
    content = []
    if thinking:
        content.append({"type": "thinking", "thinking": thinking, "signature": "s"})
    if searches:
        content.append({"type": "server_tool_use", "id": "t1", "name": "web_search", "input": {"query": "q"}})
        content.append({"type": "web_search_tool_result", "tool_use_id": "t1", "content": []})
    content.append({"type": "text", "text": text, "citations": citations})
    usage = {"input_tokens": inp, "output_tokens": out}
    if searches:
        usage["server_tool_use"] = {"web_search_requests": searches}
    return {"content": content, "stop_reason": stop, "usage": usage}


class FakeSdk:
    def __init__(self, *replies, error=None):
        self.replies, self.error, self.calls = list(replies), error, []
        self.beta = self
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.replies.pop(0)


def client(*replies, error=None):
    sdk = FakeSdk(*replies, error=error)
    return ClaudeClient(OutreachConfig.from_env(ENV).ai, sdk=sdk), sdk


DRAFT = {"subject": "Hello", "body": "Hi there.", "facts_used": ["S1"]}


def test_write_sends_the_agreed_request():
    c, sdk = client(reply(json.dumps(DRAFT), thinking="Thinking about the opener."))
    draft, inp, out = c.write({"organization": "Valley Oak"})
    assert draft == {"subject": "Hello", "body": "Hi there.", "facts_used": ["S1"]} and (inp, out) == (1200, 300)
    kw = sdk.calls[0]
    assert kw["model"] == "claude-sonnet-5-5" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["fallbacks"] == "default" and kw["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert kw["output_config"]["effort"] == "medium" and kw["output_config"]["format"]["type"] == "json_schema"
    assert "cache_control" not in kw   # review fix: cached tokens are priced differently and the ledger counts plain input only
    assert "temperature" not in kw and "tool_choice" not in kw and "tools" not in kw
    assert c.last_summary == "Thinking about the opener." and c.last_searches == 0


def test_repair_includes_the_problems():
    c, sdk = client(reply(json.dumps(DRAFT)))
    c.write({"organization": "Valley Oak"}, repair_notes=["Too long"], previous={"subject": "x", "body": "y"})
    assert "Too long" in sdk.calls[0]["messages"][0]["content"]


def test_fit_check_uses_low_effort():
    c, sdk = client(reply(json.dumps({"score": 8, "fits": True, "angle": "a", "location_quote": "", "reasons": [],
                                      "background": []})))
    got, _, _ = c.assess({"organization": "Valley Oak", "pages": "text"})
    assert got["score"] == 8 and sdk.calls[0]["output_config"]["effort"] == "low"


def test_search_uses_web_search_and_counts_searches():
    found = {"candidates": [{"name": "Valley Oak", "website": "https://valleyoak.example"},
                            {"name": "Bad", "website": "mailto:a@b.example"}, {"name": "x@y.example", "website": "https://x.example"},
                            {"name": "No scheme", "website": "noscheme.example"}]}
    c, sdk = client(reply("Here you go:\n```json\n" + json.dumps(found) + "\n```", searches=2))
    cands, _, _ = c.search("property managers in Fresno")
    assert [x.name for x in cands] == ["Valley Oak"] and cands[0].source == "claude_search"
    assert sdk.calls[0]["tools"] == [CANDIDATE_SEARCH_TOOL] and "format" not in sdk.calls[0]["output_config"]
    assert CANDIDATE_SEARCH_TOOL["max_uses"] == 6
    assert WEB_SEARCH_TOOL == {"type": "web_search_20250305", "name": "web_search", "max_uses": 3}
    assert c.last_searches == 2


@pytest.mark.parametrize("stop,code", [("refusal", "refused"), ("max_tokens", "truncated"), ("pause_turn", "truncated")])
def test_stop_reasons_map_to_codes(stop, code):
    c, _ = client(reply(json.dumps(DRAFT), stop=stop))
    with pytest.raises(OpenAIError) as caught:
        c.write({"organization": "Valley Oak"})
    assert caught.value.code == code


def _error(cls):
    err = cls.__new__(cls)
    Exception.__init__(err, "provider text that must never be shown")
    return err


@pytest.mark.parametrize("cls,code", [(anthropic.AuthenticationError, "auth"), (anthropic.PermissionDeniedError, "auth"),
                                      (anthropic.RateLimitError, "rate"), (anthropic.APITimeoutError, "timeout"),
                                      (anthropic.APIConnectionError, "network")])
def test_sdk_errors_map_to_codes(cls, code):
    c, _ = client(error=_error(cls))
    with pytest.raises(OpenAIError) as caught:
        c.write({"organization": "Valley Oak"})
    assert caught.value.code == code and "provider text" not in str(caught.value)


def test_bad_json_is_malformed():
    c, _ = client(reply("not json at all"))
    with pytest.raises(OpenAIError) as caught:
        c.write({"organization": "Valley Oak"})
    assert caught.value.code == "malformed"


def test_find_details_returns_text_and_citations():
    cites = [{"type": "web_search_result_location", "url": "https://www.yelp.com/biz/valley-oak", "title": "Valley Oak",
              "cited_text": "Valley Oak Property Group (559) 555-0199", "encrypted_index": "e"}]
    c, sdk = client(reply("PHONE: (559) 555-0199 | LABEL: Main | SOURCE: https://www.yelp.com/biz/valley-oak", searches=1,
                          citations=cites))
    got, _, _ = c.find_details("Valley Oak Property Group", "https://valleyoak.example", "Fresno", ["phone"])
    assert got["text"].startswith("PHONE:")
    assert got["citations"] == [{"url": "https://www.yelp.com/biz/valley-oak", "title": "Valley Oak",
                                 "cited_text": "Valley Oak Property Group (559) 555-0199"}]
    assert sdk.calls[0]["tools"] == [WEB_SEARCH_TOOL] and sdk.calls[0]["output_config"]["effort"] == "low"
    assert "Valley Oak Property Group" in sdk.calls[0]["messages"][0]["content"]


def test_search_keeps_businesses_without_a_website_with_cited_phone_only():
    """2026-11-25 (owner): a business with no website is a lead. Its listing page is required; a phone is kept only when a
    citation names the business and shows that number next to the name."""
    found = {"candidates": [
        {"name": "Blackwell Air Conditioning Repair", "website": "", "listing_url": "https://www.yelp.com/biz/blackwell",
         "phone": "(561) 555-0142", "address": "5380 Donald Ross Rd, Palm Beach Gardens, FL 33418"},
        {"name": "Made Up Plumbing", "website": "", "listing_url": "", "phone": "(561) 555-0100", "address": ""},
        {"name": "Guessed Number Roofing", "website": "", "listing_url": "https://www.yelp.com/biz/gnr",
         "phone": "(561) 555-0199", "address": ""}]}
    cites = [{"type": "web_search_result_location", "url": "https://www.yelp.com/biz/blackwell", "title": "Blackwell",
              "cited_text": "Blackwell Air Conditioning Repair (561) 555-0142 5380 Donald Ross Rd, Palm Beach Gardens, FL 33418"},
             {"type": "web_search_result_location", "url": "https://www.yelp.com/biz/gnr", "title": "GNR",
              "cited_text": "Guessed Number Roofing. Call (561) 555-0111 today."}]
    c, sdk = client(reply(json.dumps(found), searches=3, citations=cites))
    cands, _, _ = c.search("contractors and trades in 33418")
    assert [x.name for x in cands] == ["Blackwell Air Conditioning Repair", "Guessed Number Roofing"]
    first, second = cands
    assert first.website == "" and first.listing_url == "https://www.yelp.com/biz/blackwell"
    assert first.phone == "(561) 555-0142" and first.address.startswith("5380 Donald Ross Rd")
    assert second.phone == ""   # the claimed number is not the one the source shows next to the name
    assert "NO website" in sdk.calls[0]["system"]

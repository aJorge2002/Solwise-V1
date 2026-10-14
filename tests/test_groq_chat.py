"""GroqClient.chat: one tool-capable request, parsed into text and tool calls (Sol, 2026-10-13)."""

from __future__ import annotations

import json

import pytest

from gambit.research.groq import GroqClient, GroqError

KEY = "gsk_FAKEKEYFAKEKEYFAKEKEY1234567890"
TOOLS = [{"type": "function", "function": {"name": "calculate", "description": "x", "parameters": {"type": "object", "properties": {}}}}]


class _Response:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=-1):
        return self._raw


def client_replying(payload):
    seen = []

    def opener(request, timeout):
        seen.append(json.loads(request.data))
        return _Response(payload)

    return GroqClient(KEY, urlopen=opener), seen


def reply(message, finish="stop", usage=None):
    body = {"choices": [{"finish_reason": finish, "message": message}]}
    if usage:
        body["usage"] = usage
    return body


def test_a_plain_text_reply_has_no_tools_and_no_schema_in_the_request():
    client, seen = client_replying(reply({"role": "assistant", "content": "Hello there."}, usage={"prompt_tokens": 10, "completion_tokens": 5}))
    out = client.chat([{"role": "user", "content": "hi"}], max_completion_tokens=200)
    assert out.content == "Hello there." and out.tool_calls == () and out.finish_reason == "stop"
    assert client.usage == {"prompt_tokens": 10, "completion_tokens": 5}
    assert "tools" not in seen[0] and "response_format" not in seen[0] and seen[0]["max_completion_tokens"] == 200


def test_a_tool_call_is_parsed_and_tools_are_sent_one_at_a_time():
    call = {"id": "c1", "type": "function", "function": {"name": "calculate", "arguments": "{\"op\": \"change\"}"}}
    client, seen = client_replying(reply({"role": "assistant", "content": None, "tool_calls": [call]}, finish="tool_calls"))
    out = client.chat([{"role": "user", "content": "hi"}], tools=TOOLS)
    assert [(c.id, c.name, c.arguments) for c in out.tool_calls] == [("c1", "calculate", "{\"op\": \"change\"}")]
    assert seen[0]["tools"] == TOOLS and seen[0]["tool_choice"] == "auto" and seen[0]["parallel_tool_calls"] is False
    assert out.assistant_message() == {"role": "assistant", "content": None, "tool_calls": [call]}


def test_a_cut_off_reply_is_refused():
    client, _ = client_replying(reply({"role": "assistant", "content": "Half an ans"}, finish="length"))
    with pytest.raises(GroqError) as caught:
        client.chat([{"role": "user", "content": "hi"}])
    assert caught.value.code == "truncated"


@pytest.mark.parametrize("payload", [
    [], {}, {"choices": []}, reply({"role": "assistant", "content": ""}), reply("not a dict"),
    reply({"role": "assistant", "content": None, "tool_calls": [{"id": 5}]}, finish="tool_calls"),
])
def test_malformed_replies_are_refused(payload):
    client, _ = client_replying(payload)
    with pytest.raises(GroqError) as caught:
        client.chat([{"role": "user", "content": "hi"}])
    assert caught.value.code == "malformed"

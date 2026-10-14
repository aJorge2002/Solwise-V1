"""A scripted stand-in for GroqClient.chat (Sol): replies from a script, records every call. Never touches a network."""

from __future__ import annotations

import json

from gambit.research.groq import ChatReply, ToolCall


class ScriptedSolModel:
    def __init__(self, *script, usage=None):
        self.script = list(script)
        self.calls: list[dict] = []
        self.usage = None
        self._usage = usage or {"prompt_tokens": 1500, "completion_tokens": 300, "total_tokens": 1800}

    def chat(self, messages, *, tools=None, max_completion_tokens=None):
        self.calls.append({"messages": json.loads(json.dumps(messages)), "tools": tools, "max": max_completion_tokens})
        item = self.script.pop(0)
        self.usage = None
        if isinstance(item, Exception):
            raise item
        self.usage = self._usage
        return item

    def first(self) -> dict:
        """The first user message as data."""
        return json.loads(self.calls[0]["messages"][1]["content"])


def say(text: str) -> ChatReply:
    return ChatReply(text, (), "stop")


def call_tool(name: str, **args) -> ChatReply:
    return ChatReply("", (ToolCall("call-1", name, json.dumps(args)),), "tool_calls")

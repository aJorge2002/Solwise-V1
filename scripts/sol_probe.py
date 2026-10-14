"""THROWAWAY probe for Sol (task 1): does openai/gpt-oss-20b on Groq ask for a tool and then use its result?

Needs GROQ_API_KEY in the environment and the owner's explicit yes. Makes at most 3 requests and prints no key, no prompt
and no answer text, only whether a tool was requested, token counts and whether the final text used the tool's result.
Run from the project root:  python scripts/sol_probe.py --approve"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gambit.research import groq  # noqa: E402

TOOLS = [{"type": "function", "function": {
    "name": "calculate", "description": "Exact arithmetic on figures you were given.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["op", "values"], "properties": {
        "op": {"type": "string", "enum": ["change"]}, "values": {"type": "array", "items": {"type": "string"}}}}}}]


def main() -> int:
    key = groq.api_key_from(os.environ)
    if not key:
        print("No GROQ_API_KEY in the environment.")
        return 2
    if "--approve" not in sys.argv:
        print("Refusing: pass --approve (this makes at most 3 real requests).")
        return 2
    client = groq.GroqClient(key)
    messages = [
        {"role": "system", "content": "You are a careful helper. Never do arithmetic yourself: call the calculate tool."},
        {"role": "user", "content": "Net revenue was $55,640.00 in August and $53,125.00 in September. What was the change?"},
    ]
    reply = None
    for number in (1, 2, 3):
        reply = client.chat(messages, tools=TOOLS if number < 3 else None, max_completion_tokens=800)
        print(f"call {number}: finish={reply.finish_reason} tools={[c.name for c in reply.tool_calls]} "
              f"text_chars={len(reply.content)} usage={client.usage}")
        if not reply.tool_calls:
            break
        messages.append(reply.assistant_message())
        for call in reply.tool_calls[:1]:
            messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps({"result": "-$2,515.00"})})
    print("final text used the tool result:", bool(reply and "2,515" in reply.content))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

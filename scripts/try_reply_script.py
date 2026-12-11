"""Try the email agent's reply script against real Claude (2026-12-11). Reads nothing from and writes nothing to the
Solwise data folder: it builds the same prompt the agent uses for four made up conversations and prints the replies.

Needs ANTHROPIC_API_KEY, GAMBIT_OUTREACH_CLAUDE_MODEL and the two GAMBIT_OUTREACH_CLAUDE_PRICE_* variables in this
terminal (the same values as the server). Four calls, a few cents in all.
Run:  python scripts/try_reply_script.py            (all four)
      python scripts/try_reply_script.py 2          (only the second)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gambit.automations import agents  # noqa: E402

CLIENT = {"name": "Bright Clean Windows"}
KNOWS = ("Window and gutter cleaning for homes in San Jose and Santa Clara. Family run for 12 years. Free before and "
         "after photos with every job. Insured. 4.9 stars on Google from 180 reviews. Prices depend on the house; a "
         "quote is free.")
PROMPT = "Answer their question, then help them book. Friendly and helpful, never pushy."
BOOKING = "https://solwise.org/b/bright-clean/quote"

CASES = [
    ("First reply to an inquiry", 1, [
        ("in", "Hi, do you clean windows on two story houses? How soon could you come out?")]),
    ("A price question", 1, [
        ("in", "Hi, do you clean windows on two story houses?"),
        ("out", "Hi {first_name}, yes, two story homes are most of what we do. Want the booking link to pick a time?"),
        ("in", "Maybe. How much does it usually cost?")]),
    ("Hesitation", 2, [
        ("in", "Do you do gutters too?"),
        ("out", "Yes, {first_name}, gutters and windows, with photos before and after. Want the booking link?"),
        ("in", "Thanks. I need to think about it, we just had a lot of expenses.")]),
    ("A clear no", 2, [
        ("in", "Do you do gutters?"),
        ("out", "Yes, {first_name}, we do. Want the booking link to get a free quote?"),
        ("in", "No thanks, we went with someone else.")]),
]


def main() -> int:
    client = agents.client_from_env(os.environ)
    if client is None:
        print("Set ANTHROPIC_API_KEY, GAMBIT_OUTREACH_CLAUDE_MODEL and both GAMBIT_OUTREACH_CLAUDE_PRICE_* first.")
        return 1
    pick = {int(a) for a in sys.argv[1:] if a.isdigit()}
    total_in = total_out = 0
    for n, (title, turn, history) in enumerate(CASES, 1):
        if pick and n not in pick:
            continue
        items = [{"direction": d, "body": b.replace("{first_name}", "Maria")} for d, b in history]
        content = agents._content(CLIENT, KNOWS, PROMPT, "email", ["What started this: the customer emailed"], items,
                                  ["Maria"], BOOKING, "", turn=turn, replies=3)
        raw, used_in, used_out = client.reply_with_usage(content)
        total_in, total_out = total_in + used_in, total_out + used_out
        print(f"\n=== {n}. {title}  (effort {agents.effort_for(content)}, {used_in} in / {used_out} out tokens)")
        print("Customer:", history[-1][1])
        if not isinstance(raw, dict):
            print("(no answer)", raw)
            continue
        for key in ("skip", "reason", "label", "deal", "hand_over", "no_contact"):
            if raw.get(key):
                print(f"{key}: {raw[key]}")
        print("Subject:", raw.get("subject", ""))
        print(raw.get("message", "").replace("{first_name}", "Maria"))
        try:
            agents._check(raw, "email", [BOOKING])
        except Exception as error:   # the same check the worker runs before anything is sent
            print("!! The worker would hold this message:", error)
    cost = (total_in * client.pricing.input_micro_per_mtok + total_out * client.pricing.output_micro_per_mtok) / 1e12
    print(f"\nTokens: {total_in} in, {total_out} out (about ${cost:.3f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

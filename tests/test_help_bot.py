"""Sol, the help character: a fixed guide (FAQ + word guide) searched in code first, and one optional metered AI question that may use only the guide."""
import json
import re

import pytest

from gambit.insights.help_bot import ask
from gambit.insights.help_content import FAQ, GROUPS, entries, find
from gambit.insights.glossary import GLOSSARY
from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.research.groq import GroqError

PRICING = Pricing(75_000, 300_000)
LIMITS = Limits(user_daily_micro=100_000, user_total_micro=1_000_000, user_credits=20, app_daily_micro=2_000_000, app_monthly_micro=20_000_000)


def test_every_glossary_word_and_every_faq_is_in_the_guide_with_a_plain_friendly_answer():
    ids = [e["id"] for e in entries()]
    assert len(ids) == len(set(ids)) and len(FAQ) >= 12
    assert {g["term"] for group in GROUPS for g in group["words"]} == set(GLOSSARY)       # every word sits in exactly one group
    for e in entries():
        assert e["q"].strip().endswith("?") and e["a"].strip() and len(e["a"]) < 600, e["id"]


def test_a_question_about_a_word_finds_that_word_first():
    assert find("what is net revenue")[0]["id"] == "word-net-revenue"
    assert find("Gross margin?")[0]["id"] == "word-gross-margin"
    assert find("what does cost of goods sold mean")[0]["id"] == "word-cost-of-goods-sold"


def test_plain_how_to_questions_find_the_right_faq():
    assert "upload" in find("how do I upload a file")[0]["q"].lower()
    assert "safe" in find("is my data safe and private")[0]["q"].lower() or "private" in find("is my data safe and private")[0]["q"].lower()
    assert find("what can i upload pdf excel")[0]["id"] == "faq-formats"


def test_nonsense_finds_nothing_rather_than_a_confident_wrong_answer():
    assert find("zxqv blorp wibble") == [] and find("") == [] and find("   ") == []


class Fake:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []
        self.usage = {"prompt_tokens": 500, "completion_tokens": 60}

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append((system, prompt))
        if self.error:
            raise self.error
        return self.reply


@pytest.fixture
def ledger(tmp_path):
    return AiLedger(str(tmp_path / "ai.db"))


def run(ledger, client, question="why is my profit smaller than my sales"):
    return ask(question, owner_id="alice", client=client, ledger=ledger, pricing=PRICING, limits=LIMITS)


def test_the_ai_sees_only_the_guide_and_the_question_and_answers_in_plain_words(ledger):
    fake = Fake(json.dumps({"answer": "Profit is smaller because costs come off your sales. Net revenue minus costs is what is left."}))
    answer = run(ledger, fake)
    assert answer.state == "answered" and "costs" in answer.text and len(fake.calls) == 1
    system, prompt = fake.calls[0]
    assert "only" in system.lower() and "guide" in system.lower()
    assert "guide" in json.loads(prompt) and json.loads(prompt)["question"].startswith("why is my profit")


def test_an_answer_with_a_number_nobody_gave_it_is_replaced_by_a_safe_line(ledger):
    answer = run(ledger, Fake(json.dumps({"answer": "Your profit is 42 percent smaller."})))
    assert answer.state == "answered" and "42" not in answer.text and "guide" in answer.text.lower()


@pytest.mark.parametrize("bad", [None, "not json", json.dumps({"nope": 1}), json.dumps({"answer": ""})])
def test_an_unusable_reply_is_a_friendly_failure(ledger, bad):
    assert run(ledger, Fake(bad)).state == "no_reply"


def test_no_client_no_call_and_a_failed_call_is_not_retried(ledger):
    assert run(ledger, None).state == "unavailable"
    fake = Fake(error=GroqError("rate_limited", "x"))
    assert run(ledger, fake).state in ("rejected", "no_reply") and len(fake.calls) == 1


def test_the_question_is_capped_and_one_credit_is_charged(ledger):
    fake = Fake(json.dumps({"answer": "Ask away."}))
    run(ledger, fake, "a" * 5000)
    assert len(json.loads(fake.calls[0][1])["question"]) <= 300
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(ledger.path)) as conn:
        assert conn.execute("SELECT purpose, credits_charged FROM ai_usage").fetchall() == [("help_bot", 1)]

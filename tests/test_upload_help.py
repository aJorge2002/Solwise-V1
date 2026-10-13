"""G3: AI help on the check pages. A closed list of next steps, a fact sheet with no cell values, metered like every paid call."""
import json
import sqlite3
from contextlib import closing

import pytest

from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.insights.upload_help import FALLBACK, NEXT_STEPS, PURPOSE, ask, clean_explanation, fact_sheet
from gambit.research.groq import GroqError

PRICING = Pricing(75_000, 300_000)
LIMITS = Limits(user_daily_micro=100_000, user_total_micro=1_000_000, user_credits=20, app_daily_micro=2_000_000,
                app_monthly_micro=20_000_000)
SHEET = fact_sheet(file_kind="sales file", steps=[("Match the column with the amount of each sale", False)],
                   headings=["Order #", "Order Date", "Unit Cost"], rows_read=2, rows_left_out=0)
GOOD = json.dumps({"explanation": "No column is matched as the amount yet.", "next_step": "match_columns"})


class Fake:
    def __init__(self, reply=GOOD, error=None, usage=None):
        self.reply, self.error, self.usage, self.calls = reply, error, usage, []

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append((system, prompt))
        if self.error:
            raise self.error
        self.usage = self.usage or {"prompt_tokens": 600, "completion_tokens": 80}
        return self.reply


@pytest.fixture
def ledger(tmp_path):
    return AiLedger(str(tmp_path / "ai.db"))


def rows(ledger):
    with closing(sqlite3.connect(ledger.path)) as conn:
        return conn.execute("SELECT purpose, status, credits_charged FROM ai_usage").fetchall()


def run(ledger, client, question="Why is it stuck?"):
    return ask(SHEET, question, owner_id="alice", client=client, ledger=ledger, pricing=PRICING, limits=LIMITS)


def test_a_good_answer_is_one_metered_request_with_one_credit(ledger):
    fake = Fake()
    answer = run(ledger, fake)
    assert answer.state == "answered" and answer.next_step == "match_columns" and "amount" in answer.explanation
    assert answer.next_step_text == NEXT_STEPS["match_columns"]
    assert len(fake.calls) == 1 and rows(ledger) == [(PURPOSE, "settled", 1)]


def test_the_fact_sheet_has_headings_and_counts_but_no_cell_values():
    sheet = fact_sheet(file_kind="x", steps=[], headings=["Date", "Net"], rows_read=5)
    text = json.dumps(sheet)
    assert "Date" in text and "rows_read" in text and "Jane" not in text
    assert set(sheet) <= {"file_kind_guess", "steps", "column_headings", "rows_read", "rows_left_out", "problem_codes"}


def test_no_client_means_no_call_and_a_plain_reason(ledger):
    answer = run(ledger, None)
    assert answer.state == "unavailable" and "switched off" in answer.message and rows(ledger) == []


def test_a_step_outside_the_closed_list_is_refused_and_the_estimate_is_kept(ledger):
    answer = run(ledger, Fake(reply=json.dumps({"explanation": "x", "next_step": "wire_me_money"})))
    assert answer.state == "no_reply" and answer.next_step == ""
    assert len(rows(ledger)) == 1


@pytest.mark.parametrize("code, state", [("auth", "rejected"), ("timeout", "no_reply"), ("malformed", "no_reply")])
def test_provider_failures_never_retry_and_unknown_cost_is_kept(ledger, code, state):
    fake = Fake(error=GroqError(code, "x"))
    assert run(ledger, fake).state == state and len(fake.calls) == 1
    assert rows(ledger)[0][1] == "failed"


def test_a_number_nobody_gave_the_model_drops_the_explanation(ledger):
    answer = run(ledger, Fake(reply=json.dumps({"explanation": "Your revenue was 48,200 last year.", "next_step": "match_columns"})))
    assert answer.state == "answered" and answer.explanation == FALLBACK
    assert clean_explanation("Rows read: 2.", SHEET, "") == "Rows read: 2."
    assert clean_explanation("x" * 600, SHEET, "") == "" and clean_explanation(None, SHEET, "") == ""


def test_the_allowance_stops_the_call(ledger):
    tight = Limits(user_daily_micro=100_000, user_total_micro=1_000_000, user_credits=0, app_daily_micro=2_000_000,
                   app_monthly_micro=20_000_000)
    fake = Fake()
    answer = ask(SHEET, "help", owner_id="alice", client=fake, ledger=ledger, pricing=PRICING, limits=tight)
    assert answer.state == "limit" and fake.calls == []

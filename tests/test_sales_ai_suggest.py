"""M6 Task 8: one metered request per call, a strict reply, and a safe outcome for every failure (spec section 5)."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.research.groq import GroqError
from gambit.sales_import import Field
from gambit.sales_import.ai_suggest import PRICE_FACTOR, PURPOSE, request_body, suggest
from gambit.sales_import.column_profile import profile
from gambit.sales_import.reader import read_sales_grid

FIX = Path(__file__).parent / "fixtures" / "sales"
PROFILE = profile(read_sales_grid((FIX / "generic_detail.csv").read_bytes()))
PRICING = Pricing(75_000, 300_000)
LIMITS = Limits(user_daily_micro=100_000, user_total_micro=1_000_000, user_credits=20, app_daily_micro=2_000_000,
                app_monthly_micro=20_000_000)
GOOD = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False,
                   "columns": [{"index": 0, "field": "sale_date"}, {"index": 4, "field": "amount"},
                               {"index": 5, "field": "customer_name"}, {"index": 6, "field": "email"},
                               {"index": 99, "field": "item"}]})


class Fake:
    def __init__(self, reply=GOOD, error=None, usage=None):
        self.reply, self.error, self.usage, self.calls = reply, error, usage, []

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        if self.error:
            raise self.error
        self.usage = self.usage or {"prompt_tokens": 1200, "completion_tokens": 200}
        return self.reply


@pytest.fixture
def ledger(tmp_path):
    return AiLedger(str(tmp_path / "ai.db"))


def rows(ledger):
    with closing(sqlite3.connect(ledger.path)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM ai_usage")]


def run(ledger, client, p=PROFILE, owner="alice", limits=LIMITS):
    return suggest(p, owner_id=owner, client=client, ledger=ledger, pricing=PRICING, limits=limits)


def test_a_good_reply_becomes_a_suggestion_without_contact_or_out_of_range_columns(ledger):
    fake = Fake()
    outcome = run(ledger, fake)
    assert outcome.state == "suggested"
    assert dict(outcome.suggestion.columns) == {0: Field.SALE_DATE, 4: Field.AMOUNT, 5: Field.CUSTOMER_NAME}
    assert len(fake.calls) == 1
    [row] = rows(ledger)
    assert row["purpose"] == PURPOSE and row["status"] == "settled"
    assert row["credits_charged"] == 0                     # never uses an investigation credit
    assert row["cost_micro"] == PRICE_FACTOR * PRICING.cost_micro(1200, 200) and row["tokens_reported"] == 1
    assert row["model"] == "openai/gpt-oss-120b"


def test_the_request_is_exactly_the_profile(ledger):
    fake = Fake()
    run(ledger, fake)
    assert fake.calls[0] == request_body(PROFILE)
    assert "Jane Doe" not in fake.calls[0]


def test_no_client_is_unavailable_and_records_nothing(ledger):
    assert run(ledger, None).state == "unavailable" and rows(ledger) == []


def test_no_profile_is_too_large_and_records_nothing(ledger):
    assert run(ledger, Fake(), p=None).state == "too_large" and rows(ledger) == []


def test_a_limit_stops_the_call_and_records_nothing(ledger):
    tiny = Limits(user_daily_micro=1, user_total_micro=1, user_credits=20, app_daily_micro=1, app_monthly_micro=1)
    fake = Fake()
    assert run(ledger, fake, limits=tiny).state == "limit" and fake.calls == [] and rows(ledger) == []


@pytest.mark.parametrize("code, state, charged", [
    ("rejected", "rejected", False), ("timeout", "no_reply", True), ("network", "no_reply", True),
    ("malformed", "no_reply", True),
])
def test_provider_failures(ledger, code, state, charged):
    outcome = run(ledger, Fake(error=GroqError(code, "x")))
    assert outcome.state == state and outcome.suggestion is None
    [row] = rows(ledger)
    assert (row["cost_micro"] > 0) is charged


def test_an_unparseable_reply_keeps_the_reserved_cost(ledger):
    outcome = run(ledger, Fake(reply="not json"))
    assert outcome.state == "no_reply"
    [row] = rows(ledger)
    assert row["status"] == "failed" and row["cost_micro"] == row["reserved_micro"] > 0


def test_a_reply_of_the_wrong_shape_never_leaves_a_reservation_open(ledger):
    reply = json.dumps({"header_row": True, "skip_rows": 5, "date_order": "MDY", "unsure": False, "columns": 7})
    outcome = run(ledger, Fake(reply=reply))
    assert outcome.state == "unsure"
    [row] = rows(ledger)
    assert row["status"] == "settled"


def test_rows_outside_the_file_are_dropped_from_the_suggestion(ledger):
    reply = json.dumps({"header_row": 999, "skip_rows": [0, 3, 999], "date_order": "DMY", "unsure": False,
                        "columns": [{"index": 4, "field": "amount"}, {"index": True, "field": "item"}]})
    outcome = run(ledger, Fake(reply=reply))
    assert outcome.state == "suggested"
    assert outcome.suggestion.header_row is None and outcome.suggestion.skip_rows == frozenset({3})
    assert dict(outcome.suggestion.columns) == {4: Field.AMOUNT} and outcome.suggestion.date_order == "DMY"


def test_unsure_reply(ledger):
    reply = json.dumps({"header_row": None, "skip_rows": [], "date_order": "unknown", "unsure": True, "columns": []})
    assert run(ledger, Fake(reply=reply)).state == "unsure"


def test_a_partly_sure_reply_is_still_offered_and_says_so(ledger):
    """Real Groq run 1 (2026-10-12) came back "unsure": a reply with columns AND unsure=true was thrown away. The owner
    confirms every column and the checks run on the full file, so a partial suggestion is shown, marked as not sure."""
    reply = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": True,
                        "columns": [{"index": 0, "field": "sale_date"}, {"index": 4, "field": "amount"}]})
    outcome = run(ledger, Fake(reply=reply))
    assert outcome.state == "suggested" and "not sure" in outcome.message
    assert dict(outcome.suggestion.columns) == {0: Field.SALE_DATE, 4: Field.AMOUNT}


def test_the_instructions_explain_every_field():
    from gambit.sales_import.ai_suggest import SYSTEM, FIELD_MEANINGS

    assert set(FIELD_MEANINGS) == {f.value for f in Field}
    for name in FIELD_MEANINGS:
        assert name in SYSTEM


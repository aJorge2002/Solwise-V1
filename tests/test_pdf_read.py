"""P2: the AI read is one metered request; the code verifies every row; verified rows flow through the EXISTING readers."""

import json
import re
import sqlite3
from contextlib import closing

import pytest
from pdf_support import BALANCE_LINES, PNL_LINES, make_pdf

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.books_import import ImportOptions, ImportStatus, import_statement
from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.pdf_import import ai_read
from gambit.pdf_import.extract import extract
from gambit.pdf_import.grid import build_balance, build_pl
from gambit.pdf_import.verify import verify_rows
from gambit.research.groq import GroqError

PRICING = Pricing(75_000, 300_000)
LIMITS = Limits(user_daily_micro=100_000, user_total_micro=1_000_000, user_credits=20, app_daily_micro=2_000_000,
                app_monthly_micro=20_000_000)
AMOUNTS = re.compile(r"(-?[\d,]+)(?= |$)")


def model_rows(text, columns):
    """What a careful model would return: every line's label, its amounts under the given columns, and its place."""
    rows = []
    for page, lines in enumerate(text.pages, 1):
        for number, line in enumerate(lines, 1):
            if line.startswith("As at ") or any(c and c in line for c in columns):      # the heading line that names the columns is not a figure
                continue
            tokens = line.split(" ")
            tail = []
            while tokens and re.fullmatch(r"-?[\d,]+", tokens[-1]) and len(tail) < len(columns):
                tail.insert(0, tokens.pop())
            label = " ".join(tokens)
            if tail and len(tail) == len(columns):
                rows += [{"label": label, "period_or_date": c, "amount_text": a, "page": page, "line": number} for c, a in zip(columns, tail)]
            elif label.isupper() or label.endswith("Assets") or label.endswith("Liabilities"):
                rows.append({"label": label, "period_or_date": "", "amount_text": "", "page": page, "line": number})
    return rows


class Fake:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls, self.usage = reply, error, [], {"prompt_tokens": 900, "completion_tokens": 300}

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        if self.error:
            raise self.error
        return self.reply


@pytest.fixture
def ledger(tmp_path):
    return AiLedger(str(tmp_path / "ai.db"))


def run(ledger, client, text):
    return ai_read.read(text, owner_id="alice", client=client, ledger=ledger, pricing=PRICING, limits=LIMITS)


def rows_of(ledger):
    with closing(sqlite3.connect(ledger.path)) as conn:
        return conn.execute("SELECT purpose, status, credits_charged FROM ai_usage").fetchall()


def test_a_pl_pdf_goes_through_the_existing_pl_importer_with_every_figure_sourced(ledger):
    text = extract(make_pdf([PNL_LINES]))
    reply = json.dumps({"document_kind": "profit_and_loss", "rows": model_rows(text, ["FY2023", "FY2024"])})
    outcome = run(ledger, Fake(reply), text)
    assert outcome.state == "read" and outcome.kind == "profit_and_loss" and rows_of(ledger) == [("pdf_read", "settled", 2)]
    kept, dropped = verify_rows(outcome.rows, text)
    csv_bytes, sources = build_pl(kept)
    assert csv_bytes.startswith(b"Account,FY2023,FY2024\nSales,\"100,000\",\"90,000\"") and dropped == []
    assert ("Sales", "FY2024", "90,000", "page 1, line 4") in [(s.label, s.column, s.amount, s.where) for s in sources]
    result = import_statement(csv_bytes, ImportOptions(currency="USD"))
    assert result.status is not ImportStatus.REJECTED          # the existing importer takes it (it may still ask questions)


def test_a_balance_sheet_pdf_reproduces_the_owners_key_through_the_existing_balance_engine(ledger):
    text = extract(make_pdf([BALANCE_LINES]))
    reply = json.dumps({"document_kind": "balance_sheet", "rows": model_rows(text, ["30 Sep 2026"])})
    outcome = run(ledger, Fake(reply), text)
    kept, dropped = verify_rows(outcome.rows, text)
    csv_bytes, _ = build_balance(kept)
    report = to_dict(analyze_balance_sheet(csv_bytes))
    assert report["status"] in ("ready", "needs_clarification")
    if report["status"] == "needs_clarification":                # units/currency were not rows: the reader asks, never guesses
        assert {q["id"] for q in report["questions"]} <= {"units", "currency"}
        from gambit.balance.model import BalanceOptions
        report = to_dict(analyze_balance_sheet(csv_bytes, BalanceOptions(unit_scale=1, currency="USD")))
    metrics = report["dates"][0]["metrics"]
    assert (metrics["total_assets"]["value"], metrics["total_liabilities"]["value"], metrics["equity"]["value"]) == (
        "170000.00", "80000.00", "90000.00")
    assert metrics["working_capital"]["value"] == "75000.00" and report["dates"][0]["balance_check"] == "balanced"


def test_a_model_that_invents_a_figure_gets_it_dropped_not_used(ledger):
    text = extract(make_pdf([PNL_LINES]))
    rows = model_rows(text, ["FY2023", "FY2024"]) + [
        {"label": "Sales", "period_or_date": "FY2024", "amount_text": "95,000", "page": 1, "line": 4},          # not printed
        {"label": "Net profit", "period_or_date": "FY2024", "amount_text": "5,000", "page": 1, "line": 7}]       # computed
    kept, dropped = verify_rows(run(ledger, Fake(json.dumps({"document_kind": "profit_and_loss", "rows": rows})), text).rows, text)
    assert sorted(d.reason for d in dropped) == ["bad_amount", "not_found"]
    assert not any(r.amount == "95,000" or r.label == "Net profit" for r in kept)


def test_a_blank_amount_is_never_turned_into_zero():
    text = extract(make_pdf([["Account FY2024", "Sales 90,000", "Refunds", "Payroll 30,000"]]))
    rows = model_rows(text, ["FY2024"]) + [{"label": "Refunds", "period_or_date": "", "amount_text": "", "page": 1, "line": 3}]
    csv_bytes, _ = build_pl(verify_rows(rows, text)[0])
    assert b"Refunds" not in csv_bytes and csv_bytes.count(b"\n") == 3   # header, Sales, Payroll: no zero row was made up


@pytest.mark.parametrize("reply, state", [
    (json.dumps({"document_kind": "other", "rows": []}), "wrong_kind"),
    (json.dumps({"document_kind": "invoice", "rows": []}), "no_reply"),
    ("not json", "no_reply"), (json.dumps({"document_kind": "balance_sheet", "rows": "x"}), "no_reply"),
])
def test_unusable_replies_are_refused_in_plain_words(ledger, reply, state):
    text = extract(make_pdf([PNL_LINES]))
    outcome = run(ledger, Fake(reply), text)
    assert outcome.state == state and outcome.message and outcome.rows == []


@pytest.mark.parametrize("code, state", [("auth", "rejected"), ("timeout", "no_reply")])
def test_provider_failures_never_retry(ledger, code, state):
    text = extract(make_pdf([PNL_LINES]))
    fake = Fake(error=GroqError(code, "x"))
    assert run(ledger, fake, text).state == state and len(fake.calls) == 1 and rows_of(ledger)[0][1] == "failed"


def test_no_client_no_call_and_the_allowance_stops_the_call(ledger):
    text = extract(make_pdf([PNL_LINES]))
    assert run(ledger, None, text).state == "unavailable" and rows_of(ledger) == []
    tight = Limits(user_daily_micro=100_000, user_total_micro=1_000_000, user_credits=1, app_daily_micro=2_000_000,
                   app_monthly_micro=20_000_000)
    fake = Fake(json.dumps({"document_kind": "profit_and_loss", "rows": []}))
    out = ai_read.read(text, owner_id="alice", client=fake, ledger=ledger, pricing=PRICING, limits=tight)   # needs 2 credits, has 1
    assert out.state == "limit" and fake.calls == []


def test_the_model_sees_the_masked_numbered_text_and_nothing_else(ledger):
    from gambit.pdf_import.mask import mask
    text = mask(extract(make_pdf([["Sales 100,000 FY2024 jane@example.com", "Payroll 20,000 call 555-123-4567"] + PNL_LINES])))
    fake = Fake(json.dumps({"document_kind": "profit_and_loss", "rows": []}))
    run(ledger, fake, text)
    sent = fake.calls[0]
    assert "p1:l1 " in sent and "[email]" in sent and "[phone]" in sent
    assert "jane@example.com" not in sent and "555-123-4567" not in sent


def test_a_line_with_a_figure_for_one_period_only_leaves_the_other_period_blank_never_zero():
    text = extract(make_pdf([["Account FY2023 FY2024", "Sales 100,000 90,000", "Refunds 5,000"]]))
    rows = [{"label": "Sales", "period_or_date": "FY2023", "amount_text": "100,000", "page": 1, "line": 2},
            {"label": "Sales", "period_or_date": "FY2024", "amount_text": "90,000", "page": 1, "line": 2},
            {"label": "Refunds", "period_or_date": "FY2024", "amount_text": "5,000", "page": 1, "line": 3}]
    for build in (build_pl, build_balance):
        csv_bytes, _ = build(verify_rows(rows, text)[0])
        refund_line = next(line for line in csv_bytes.decode().splitlines() if line.startswith("Refunds"))
        assert refund_line == 'Refunds,,"5,000"'

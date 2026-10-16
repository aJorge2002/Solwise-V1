"""R1/R2: the second layer. Facts are masked, cross-checks are independent, the AI can only raise concerns about what it was sent."""
import csv
import dataclasses
import io
import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import pytest

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.books_import import ImportOptions, import_statement
from gambit.books_import.grid import read_grid
from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.research.groq import GroqError
from gambit.review import ai_review
from gambit.review.crosscheck import balance_crosscheck, batch_crosscheck, pl_crosscheck, sales_crosscheck
from gambit.review.facts import balance_facts, pl_facts, sales_facts
from gambit.review.model import Concern, ReviewState, label, open_concerns, save_blocker
from gambit.sales_import import SalesOptions
from gambit.sales_import.reader import import_sales, read_sales_grid

ROOT = Path(__file__).parent
SALES = ROOT / "fixtures" / "sales" / "square_item_sales.csv"
BALANCE = ROOT / "fixtures" / "balance_sheet" / "01_Xero_style_easy.csv"
NIKE = ROOT.parent / "samples" / "nike_pl_fy2024_fy2025.csv"
PRICING = Pricing(75_000, 300_000)
LIMITS = Limits(user_daily_micro=100_000, user_total_micro=1_000_000, user_credits=20, app_daily_micro=2_000_000, app_monthly_micro=20_000_000)


def pl():
    data = NIKE.read_bytes()
    return import_statement(data, ImportOptions(currency="USD")), read_grid(data).rows


def sales():
    data = SALES.read_bytes()
    return import_sales(data, SalesOptions()), read_sales_grid(data).rows


def balance():
    data = BALANCE.read_bytes()
    return to_dict(analyze_balance_sheet(data)), read_grid(data).rows


# ---------------------------------------------------------------- facts: what the AI may see

def test_pl_facts_give_every_figure_an_id_its_source_row_and_masked_cells():
    result, grid = pl()
    facts = pl_facts(result, grid)
    assert facts.figures and all(f["id"].startswith("F") for f in facts.figures)
    assert all(f"r{n}" in facts.valid_refs for f in facts.figures for n in f["rows"])
    assert "all " in facts.sampled


def test_contact_details_in_a_label_or_cell_are_masked_before_anything_is_sent():
    data = (b"period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis\n"
            b"2024-01-01,2024-12-31,Consulting jane.roe@example.co.uk 555-123-4567,Revenue,Sales,1000.00,USD,1,detail,accrual\n")
    prompt = pl_facts(import_statement(data, ImportOptions(currency="USD")), read_grid(data).rows).to_prompt()
    assert "jane.roe@example.co.uk" not in prompt and "555-123-4567" not in prompt and "[email]" in prompt and "[phone]" in prompt


def test_sales_facts_never_contain_a_customer_name_or_an_unmapped_column():
    result, grid = sales()
    rows = list(csv.reader(io.StringIO(SALES.read_text(encoding="utf-8-sig"))))
    header = next(r for r in rows if "Customer Name" in r)
    names = {r[header.index("Customer Name")] for r in rows[rows.index(header) + 1:] if len(r) == len(header) and r[header.index("Customer Name")]}
    prompt = sales_facts(result, grid, "seed").to_prompt()
    assert names and not any(name in prompt for name in names)
    assert "[name]" in prompt


def test_a_large_sales_file_sends_a_deterministic_sample_and_says_so():
    lines = ["Date,Item,Qty,Net Sales"] + [f"2024-01-{(i % 28) + 1:02d},Latte,1,{i}.00" for i in range(1, 501)]
    data = ("\n".join(lines) + "\n").encode()
    result, grid = import_sales(data, SalesOptions()), read_sales_grid(data).rows
    first, second = sales_facts(result, grid, "abc"), sales_facts(result, grid, "abc")
    assert first.to_prompt() == second.to_prompt() and "a sample of" in first.sampled and "Python checks every row" in first.sampled
    assert sales_facts(result, grid, "xyz").to_prompt() != first.to_prompt()
    assert len([f for f in first.figures if f["id"].startswith("S")]) == 120


def test_balance_facts_cite_the_rows_behind_each_figure():
    view, grid = balance()
    facts = balance_facts(view, grid)
    assert any(f["label"] == "total assets" and f["value"] == "170000.00" and f["rows"] for f in facts.figures)


# ---------------------------------------------------------------- layer 1b: independent Python cross-checks

def test_clean_results_have_no_python_disagreement():
    assert pl_crosscheck(pl()[0]) == () and sales_crosscheck(sales()[0]) == () and balance_crosscheck(balance()[0]) == ()


def test_a_tampered_sales_summary_is_a_python_concern():
    result = sales()[0]
    tampered = dataclasses.replace(result, counts=dataclasses.replace(result.counts, net_sales=result.counts.net_sales + Decimal("1.00")))
    concerns = sales_crosscheck(tampered)
    assert concerns and concerns[0].source == "python" and concerns[0].kind == "python_crosscheck"


def test_a_tampered_balance_total_is_a_python_concern():
    view = balance()[0]
    view["dates"][0]["metrics"]["total_assets"]["value"] = "170001.00"
    assert balance_crosscheck(view)


def test_a_tampered_pl_record_is_a_python_concern():
    result = pl()[0]
    first = next(i for i, r in enumerate(result.records) if r.line_role == "detail" and r.amount != "")
    records = list(result.records)
    records[first] = dataclasses.replace(records[first], amount=str(Decimal(records[first].amount) + 5))
    assert pl_crosscheck(dataclasses.replace(result, records=tuple(records)))


def test_the_same_file_twice_in_a_batch_is_flagged_on_the_later_one():
    flagged = batch_crosscheck([("a", "x.csv", "h1"), ("b", "y.csv", "h2"), ("c", "z.csv", "h1")])
    assert list(flagged) == ["c"] and "x.csv" in flagged["c"][0].explanation


# ---------------------------------------------------------------- layer 2: the AI check

class Fake:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []
        self.usage = {"prompt_tokens": 800, "completion_tokens": 100}

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        if self.error:
            raise self.error
        return self.reply


@pytest.fixture
def ledger(tmp_path):
    return AiLedger(str(tmp_path / "ai.db"))


def run(ledger, client, facts=None):
    facts = facts or pl_facts(*pl())
    return ai_review.review(facts, owner_id="alice", client=client, ledger=ledger, pricing=PRICING, limits=LIMITS)


def ledger_rows(ledger):
    with closing(sqlite3.connect(ledger.path)) as conn:
        return conn.execute("SELECT purpose, status, credits_charged FROM ai_usage").fetchall()


def reply(*concerns, verdict=None):
    return json.dumps({"verdict": verdict or ("concerns" if concerns else "agrees"), "concerns": list(concerns)})


def test_agreement_is_one_metered_request_and_no_concerns(ledger):
    fake = Fake(reply())
    outcome = run(ledger, fake)
    assert outcome.state == "done" and outcome.concerns == () and len(fake.calls) == 1
    assert ledger_rows(ledger) == [("ai_second_check", "settled", 1)]


def test_a_concern_about_a_figure_that_was_sent_is_kept_with_pythons_value(ledger):
    facts = pl_facts(*pl())
    first = facts.figures[0]
    outcome = run(ledger, Fake(reply({"ref": first["id"], "kind": "misread_amount", "explanation": "This amount looks too large for its row."})), facts)
    assert [(c.ref, c.kind, c.source, c.value) for c in outcome.concerns] == [(first["id"], "misread_amount", "ai", first["value"])]


@pytest.mark.parametrize("concern", [
    {"ref": "F99999", "kind": "misread_amount", "explanation": "Not a figure that was sent."},
    {"ref": "r99999", "kind": "wrong_column", "explanation": "Not a row that was sent."},
    {"ref": "F1", "kind": "steal_money", "explanation": "Not a known kind."},
    {"ref": "F1", "kind": "other", "explanation": "The total should be 987,654,321 instead."},      # a number nobody gave it
    {"ref": "F1", "kind": "other", "explanation": ""},
    {"ref": "F1", "kind": "other", "explanation": "x" * 500},
    "not a dict", None,
])
def test_a_concern_that_cannot_be_checked_against_what_was_sent_is_dropped(ledger, concern):
    assert run(ledger, Fake(reply(concern))).concerns == ()


@pytest.mark.parametrize("bad", ["not json", json.dumps({"verdict": "maybe", "concerns": []}), json.dumps({"verdict": "agrees", "concerns": "x"}), None])
def test_an_unusable_reply_is_a_failure_not_an_agreement(ledger, bad):
    outcome = run(ledger, Fake(bad))
    assert outcome.state == "failed" and outcome.concerns == ()


def test_no_client_no_call_the_allowance_stops_it_and_failures_are_not_retried(ledger):
    assert run(ledger, None).state == "unavailable" and ledger_rows(ledger) == []
    tight = dataclasses.replace(LIMITS, user_credits=0)
    fake = Fake(reply())
    assert ai_review.review(pl_facts(*pl()), owner_id="alice", client=fake, ledger=ledger, pricing=PRICING, limits=tight).state == "limit" and fake.calls == []
    err = Fake(error=GroqError("timeout", "x"))
    assert run(ledger, err).state == "failed" and len(err.calls) == 1


def test_the_prompt_the_model_receives_has_no_unmasked_contact_details_or_customer_names(ledger):
    result, grid = sales()
    fake = Fake(reply())
    run(ledger, fake, sales_facts(result, grid, "seed"))
    assert "@" not in fake.calls[0].replace("[email]", "")


# ---------------------------------------------------------------- the save gate

def concern(source="ai"):
    return Concern("F1", "other", "Looks odd.", source)


def test_an_open_concern_blocks_and_a_decision_unblocks_it():
    state = ReviewState("done", (concern(),))
    assert "1 concern" in save_blocker(state, (), True)
    assert save_blocker(state.with_decision(concern().id), (), True) is None


def test_a_python_cross_check_concern_blocks_even_before_the_ai_runs():
    assert save_blocker(ReviewState(), (concern("python"),), True)
    assert open_concerns(ReviewState(), (concern("python"),))[0].source == "python"


def test_without_the_ai_check_a_file_with_no_open_concern_saves_as_python_only():
    # 2026-10-16: the AI check is a button, never a gate. The old rule left owners with a "Python is correct" page and
    # no way to save, because nothing offered "save with the Python check only".
    assert save_blocker(ReviewState(), (), True) is None
    assert label(ReviewState(), True).startswith("Python check only")
    assert save_blocker(ReviewState(), (), False) is None                      # server has no AI: Python check only
    assert save_blocker(ReviewState("unavailable"), (), True) is None and save_blocker(ReviewState("failed"), (), True) is None
    assert label(ReviewState("failed"), True).startswith("Python check only")
    assert label(ReviewState("done"), True) == "Checked by Python and by AI; no concerns."
    assert "1 concern, 1 accepted" in label(ReviewState("done", (concern(),), frozenset({concern().id})), True)


# ---------------------------------------------------------------- fitting what Groq's free plan accepts (found by the real run)
def big_sales_facts():
    lines = ["Date,Item,Qty,Net Sales"] + [f"2024-01-{(i % 28) + 1:02d},Latte {i},1,{i}.00" for i in range(1, 501)]
    data = ("\n".join(lines) + "\n").encode()
    return sales_facts(import_sales(data, SalesOptions()), read_sales_grid(data).rows, "abc")


def test_a_big_view_is_trimmed_to_what_the_provider_accepts_and_says_so(ledger):
    facts = big_sales_facts()
    fake = Fake(reply())
    outcome = run(ledger, fake, facts)
    sent = fake.calls[0]
    assert outcome.state == "done" and len(sent) // 3 <= ai_review.MAX_INPUT_TOKENS
    assert "trimmed" in sent and '"id":"T1"' in sent and '"id":"C' in sent  # totals and columns always stay


def test_trimming_keeps_refs_consistent_with_what_was_sent():
    small = big_sales_facts().fitted(4000)
    assert small.valid_refs == frozenset({f["id"] for f in small.figures} | {f"r{n}" for n in small.rows})
    assert len(small.to_prompt()) <= 4000


def test_a_view_that_already_fits_is_not_changed():
    facts = pl_facts(*pl())
    assert facts.fitted(10**9) is facts


def test_the_second_check_switch_works_when_the_server_uses_its_real_environment(monkeypatch):
    """A live server passes no environment dict (None): the switch must read the process environment, not crash (a 500 on every check page)."""
    from gambit.web.review_flow import second_check_required
    monkeypatch.delenv("GAMBIT_SECOND_CHECK", raising=False)
    assert second_check_required(None) is True
    monkeypatch.setenv("GAMBIT_SECOND_CHECK", "off")
    assert second_check_required(None) is False
    assert second_check_required({}) is True and second_check_required({"GAMBIT_SECOND_CHECK": "off"}) is False


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): a rejected concern is never agreement

BAD = {"ref": "F99999", "kind": "misread_amount", "explanation": "Not a figure that was sent."}


def test_a_reply_whose_every_concern_was_rejected_is_incomplete_not_agreement(ledger):
    outcome = run(ledger, Fake(reply(BAD)))
    assert outcome.state == "incomplete" and outcome.concerns == ()
    assert "not agreement" in outcome.message and "1 concern" in outcome.message
    assert ledger_rows(ledger) == [("ai_second_check", "settled", 1)]  # the request was made and is still charged


def test_a_mixed_reply_keeps_its_checkable_concern_and_is_marked_incomplete(ledger):
    facts = pl_facts(*pl())
    good = {"ref": facts.figures[0]["id"], "kind": "misread_amount", "explanation": "This amount looks too large."}
    outcome = run(ledger, Fake(reply(good, BAD)), facts)
    assert outcome.state == "incomplete" and [c.ref for c in outcome.concerns] == [facts.figures[0]["id"]]


def test_concerns_beyond_the_reading_limit_make_the_review_incomplete(ledger):
    facts = pl_facts(*pl())
    good = [{"ref": facts.figures[0]["id"], "kind": "other", "explanation": f"Odd figure {i}."} for i in range(1, 14)]
    outcome = run(ledger, Fake(reply(*good[:ai_review.MAX_CONCERNS + 1])), facts)
    assert outcome.state == "incomplete"


def test_an_incomplete_review_is_never_labelled_as_checked_by_ai_and_its_concerns_still_block():
    incomplete = ReviewState("incomplete", (), message="x")
    assert save_blocker(incomplete, (), True) is None              # may be saved, like a failed AI check (D-A) ...
    assert not label(incomplete, True).startswith("Checked by Python and by AI")  # ... but never as an agreement
    assert "incomplete" in label(incomplete, True)
    assert "1 concern" in save_blocker(ReviewState("incomplete", (concern(),)), (), True)

"""Report chat (D4, design D7): the three starter questions are built in code from the report's own findings.
MOCKED: nothing; no model is involved. Owner fixtures and synthetic statements only."""

from __future__ import annotations

from chat_support import COFFEE, UK, owner_report
from insights_support import LOSS, SINGLE_PERIOD, report_for, statement

from gambit.insights import chat
from gambit.insights.patterns import notable_patterns


def starters(report):
    return chat.starter_questions(report, notable_patterns(report))


def test_the_uk_fixture_gets_the_demo_starters():
    assert starters(owner_report(UK)) == [
        "Why did gross margin fall in August 2026?",
        "Why are some September 2026 figures missing?",
        "What were my biggest costs in September 2026?",
    ]


def test_the_coffee_fixture_gets_the_demo_starters():
    assert starters(owner_report(COFFEE)) == [
        "Why did net revenue fall in September 2025?",
        "What were my biggest costs in December 2025?",
        "How did net profit change from January to December 2025?",
    ]


def test_a_loss_report_starts_with_the_loss_question():
    assert starters(report_for(LOSS))[0] == "Why did I make a loss in 2024?"


def test_a_one_period_report_gets_its_own_questions():
    questions = starters(report_for(SINGLE_PERIOD))
    assert "What does my 2024 profit and loss show?" in questions
    assert "What were my biggest costs in 2024?" in questions
    assert len(questions) <= 3


def test_a_blocked_report_or_one_without_periods_gets_none():
    report = report_for(LOSS)
    assert starters({**report, "result_status": "blocked"}) == []
    no_periods = {**report, "reporting_periods": [{**p, "status": "blocked"} for p in report["reporting_periods"]]}
    assert chat.starter_questions(no_periods, []) == []


def test_never_more_than_three_and_no_duplicates():
    for report in (owner_report(UK), owner_report(COFFEE), report_for(LOSS), report_for(SINGLE_PERIOD)):
        questions = starters(report)
        assert 0 < len(questions) <= 3 and len(set(questions)) == len(questions)


def test_fiscal_year_labels_stay_as_the_engines_label():
    rows = ["period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis"]
    for start, end, revenue, payroll in (("2023-07-01", "2024-06-30", "100000.00", "20000.00"),
                                         ("2024-07-01", "2025-06-30", "80000.00", "30000.00")):
        for account, category, amount in (("Sales", "Revenue", revenue), ("Refunds", "Revenue adjustments", "0.00"),
                                          ("Materials", "Cost of goods sold", "40000.00"),
                                          ("Payroll", "Operating expenses", payroll)):
            rows.append(f"{start},{end},{account},{category},{account},{amount},USD,1,detail,accrual")
    report = report_for(("\n".join(rows) + "\n").encode())
    label = report["reporting_periods"][-1]["label"]
    questions = starters(report)
    assert questions and all("2024-07-01" not in q or label in q for q in questions)
    assert any(label in q for q in questions)


def test_period_words_are_owner_words_where_exact():
    assert chat.period_words({"start_date": "2026-08-01", "end_date": "2026-08-31", "label": "x"}) == "August 2026"
    assert chat.period_words({"start_date": "2025-01-01", "end_date": "2025-12-31", "label": "x"}) == "2025"
    assert chat.period_words({"start_date": "2026-08-01", "end_date": "2026-08-30", "label": "odd"}) == "odd"
    assert chat.period_words({"start_date": "2024-07-01", "end_date": "2025-06-30", "label": "FY"}) == "FY"


def test_the_next_pattern_question_is_of_a_different_kind():
    # revenue falls 20% (revenue_decline) and net margin falls (margin_compression); every figure is available
    report = report_for(statement(
        (2023, "100000.00", "40000.00", {"Payroll": "20000.00"}),
        (2024, "80000.00", "32000.00", {"Payroll": "30000.00"}),
    ))
    rules = [p.rule for p in notable_patterns(report)]
    assert rules[:2] == ["revenue_decline", "margin_compression"]
    assert starters(report) == [
        "Why did net revenue fall in 2024?",
        "What were my biggest costs in 2024?",
        "Why did net margin fall in 2024?",
    ]

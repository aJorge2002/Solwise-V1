"""The AI's answer is untrusted: citations are checked against the retrieved text."""

from __future__ import annotations

import copy
import json

import pytest

from gambit.db.connection import connect, init_db
from gambit.research import validation
from gambit.research.pages import ResearchPage
from gambit.research.validation import ModelOutputError, validate_model_output

SERVICES_TEXT = (
    "Our Services\n"
    "We teach vinyasa, restorative and prenatal yoga in small groups of up to twelve people.\n"
    "Private sessions are arranged by phone with the front desk, and memberships are handled in person.\n"
    "A monthly membership costs $120 for unlimited classes."
)
HOME_TEXT = "Harbor Yoga Studio\nClasses run every morning and evening. New students can book a free first class online."

PAGES = [
    ResearchPage("p1", "https://harboryoga.test/", "homepage", HOME_TEXT, "a" * 64, False),
    ResearchPage("p2", "https://harboryoga.test/services", "services", SERVICES_TEXT, "b" * 64, False),
]
QUOTE = "Private sessions are arranged by phone with the front desk"


def hypothesis(**overrides):
    item = {
        "description": "Private session booking may depend on phone calls.",
        "category": "operational_efficiency",
        "evidence": [{"source_id": "p2", "quote": QUOTE}],
        "why_it_might_matter": "Phone arrangements can take staff time that other tools might save.",
        "what_is_unverified": "Whether online booking exists elsewhere is not known.",
        "next_research_step": "Check whether private sessions can be booked online.",
    }
    item.update(overrides)
    return item


def answer(**overrides):
    data = {
        "observed_signals": [{"source_id": "p2", "quote": QUOTE, "label": "Phone arrangements for private sessions"}],
        "hypotheses": [hypothesis()],
        "verification_questions": ["Is there an online booking option?"],
        "unknowns": ["Class attendance is not stated."],
    }
    data.update(overrides)
    return json.dumps(data)


def run(**overrides):
    return validate_model_output(answer(**overrides), PAGES)


def test_a_fully_supported_answer_is_accepted():
    out = run()
    assert out.status == "completed"
    assert len(out.hypotheses) == 1 and out.rejected == []
    assert out.hypotheses[0]["category_label"] == "Operational Efficiency"
    assert out.hypotheses[0]["evidence"] == [{"page_id": "p2", "quote": QUOTE}]
    assert out.observed_signals[0]["origin"] == "page_quote"
    assert out.suggested_service_categories == [{"id": "operational_efficiency", "label": "Operational Efficiency"}]


def test_the_six_categories_match_the_database_seed(tmp_path):
    conn = connect(tmp_path / "t.db")
    init_db(conn)
    seeded = dict(conn.execute("SELECT id, name FROM service_categories").fetchall())
    conn.close()
    assert seeded == validation.CATEGORIES and len(seeded) == 6


@pytest.mark.parametrize(
    "evidence",
    [
        [{"source_id": "p2", "quote": "We guarantee a refund on every single class we teach."}],  # fabricated
        [{"source_id": "p1", "quote": QUOTE}],  # real quote, wrong page
        [{"source_id": "p9", "quote": QUOTE}],  # page that does not exist
        [{"source_id": "p2", "quote": QUOTE.upper()}],  # case differs
        [{"source_id": "p2", "quote": "phone"}],  # too short to be evidence
        [{"source_id": "p2", "quote": SERVICES_TEXT * 2}],  # too long
        [{"source_id": "p2", "quote": QUOTE}, {"source_id": "p2", "quote": "A made-up second sentence here."}],  # one bad of two
        [{"source_id": "p2", "quote": ""}],
        [{"source_id": "p2"}],
        [{"quote": QUOTE}],
        ["a string, not an object"],
        [],
    ],
    ids=["fabricated", "wrong-page", "no-such-page", "case", "too-short", "too-long", "one-bad-of-two", "empty", "no-quote", "no-source", "not-object", "none"],
)
def test_a_hypothesis_with_any_unsupported_citation_is_dropped_whole(evidence):
    out = run(hypotheses=[hypothesis(evidence=evidence)])
    assert out.hypotheses == []
    assert out.status == "no_supported_hypotheses"
    assert out.rejected and out.rejected[0]["kind"] == "hypothesis"


def test_whitespace_and_line_breaks_in_a_quote_are_tolerated_but_words_are_not_changed():
    spaced = "Private   sessions are arranged\nby phone with the front desk"
    assert run(hypotheses=[hypothesis(evidence=[{"source_id": "p2", "quote": spaced}])]).hypotheses
    reworded = "Private sessions are organised by phone with the front desk"
    assert not run(hypotheses=[hypothesis(evidence=[{"source_id": "p2", "quote": reworded}])]).hypotheses


@pytest.mark.parametrize(
    "field, text",
    [
        ("description", "The studio is losing customers to competitors."),
        ("why_it_might_matter", "High churn probably hurts the business."),
        ("why_it_might_matter", "This could be hurting their profit margins."),
        ("what_is_unverified", "Customers complain about the booking process."),
        ("description", "Their conversion rate is probably low."),
        ("description", "Attendance has declined since last year."),
        ("next_research_step", "Confirm the lost sales this causes."),
        ("description", "Revenue has dropped because of phone booking."),
        ("why_it_might_matter", "Fixing it could lift bookings by 30%."),
        ("description", "Private sessions may cost the studio $5,000 a month."),
    ],
)
def test_invented_problems_and_figures_are_rejected(field, text):
    out = run(hypotheses=[hypothesis(**{field: text})])
    assert out.hypotheses == [] and out.status == "no_supported_hypotheses"
    assert out.rejected


def test_a_figure_is_allowed_only_when_it_is_inside_the_quote():
    quote = "A monthly membership costs $120 for unlimited classes."
    ok = hypothesis(
        description="Membership is priced at $120 per month.",
        category="pricing_optimization",
        evidence=[{"source_id": "p2", "quote": quote}],
    )
    assert run(hypotheses=[ok]).hypotheses
    wrong = copy.deepcopy(ok)
    wrong["description"] = "Membership is priced at $99 per month."
    assert not run(hypotheses=[wrong]).hypotheses


def test_plain_mentions_of_revenue_growth_are_not_claims():
    out = run(hypotheses=[hypothesis(why_it_might_matter="Clearer booking could support revenue growth, if it is a problem at all.")])
    assert out.hypotheses


@pytest.mark.parametrize("category", ["sales", "", None, 5, "Operational Efficiency"])
def test_only_the_six_category_ids_are_accepted(category):
    assert not run(hypotheses=[hypothesis(category=category)]).hypotheses


@pytest.mark.parametrize("name", ["description", "why_it_might_matter", "what_is_unverified", "next_research_step"])
def test_missing_or_overlong_fields_reject_the_hypothesis(name):
    assert not run(hypotheses=[hypothesis(**{name: ""})]).hypotheses
    assert not run(hypotheses=[hypothesis(**{name: "x" * 1000})]).hypotheses
    assert not run(hypotheses=[hypothesis(**{name: 42})]).hypotheses


def test_at_most_three_hypotheses_are_kept():
    items = [hypothesis(description=f"Distinct idea number {i} about booking by phone.") for i in range(5)]
    out = run(hypotheses=items)
    assert len(out.hypotheses) == 3
    assert any("more than three" in r["reason"] for r in out.rejected)


def test_duplicate_hypotheses_are_collapsed():
    assert len(run(hypotheses=[hypothesis(), hypothesis()]).hypotheses) == 1


def test_zero_hypotheses_is_a_valid_result():
    out = run(hypotheses=[], observed_signals=[], verification_questions=[], unknowns=[])
    assert out.status == "completed_no_hypotheses"
    assert out.hypotheses == [] and out.rejected == [] and out.suggested_service_categories == []


def test_observed_signal_quotes_are_checked_too():
    out = run(observed_signals=[
        {"source_id": "p2", "quote": "The studio offers free parking for all members.", "label": "Parking"},
        {"source_id": "p2", "quote": QUOTE, "label": "Phone arrangements"},
    ])
    assert [s["quote"] for s in out.observed_signals] == [QUOTE]
    assert out.rejected[0]["kind"] == "observed_signal"


def test_questions_and_unknowns_are_capped_and_screened():
    out = run(
        verification_questions=[f"Question {i}?" for i in range(10)] + ["Are they losing customers?"],
        unknowns=[f"Unknown {i}" for i in range(10)],
    )
    assert len(out.verification_questions) == validation.MAX_QUESTIONS
    assert len(out.unknowns) == validation.MAX_UNKNOWNS
    assert "Are they losing customers?" not in out.verification_questions


def test_fenced_json_is_accepted():
    assert validate_model_output("```json\n" + answer() + "\n```", PAGES).hypotheses


@pytest.mark.parametrize("raw", ["", "not json", "[]", "42", "null", '{"hypotheses": "oops"}', '{"observed_signals": {}}', '{"unknowns": "x"}'])
def test_unusable_answers_raise(raw):
    with pytest.raises(ModelOutputError):
        validate_model_output(raw, PAGES)


def test_missing_sections_default_to_empty():
    out = validate_model_output("{}", PAGES)
    assert out.status == "completed_no_hypotheses" and out.hypotheses == []

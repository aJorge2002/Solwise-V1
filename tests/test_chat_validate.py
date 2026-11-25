"""Report chat (D4, design D3): every sentence the model writes is checked against what it cites, and Solwise (not the
model) builds the "Figures used" list. MOCKED: the model's reply is written by hand; nothing is sent anywhere."""

from __future__ import annotations

import json

from chat_support import COFFEE, UK, owner_report, pattern_ref, ref, reply, uk_margin_reply
from test_chat_input import build, sales_context

from gambit.insights import chat


def uk_input():
    return owner_report(UK), build(owner_report(UK), "Why did gross margin fall in August 2026?")


def check(report, ci, data):
    return chat.validate_answer(data if isinstance(data, str) else json.dumps(data), report, ci)


def test_a_fully_grounded_reply_survives_with_figures_in_citation_order():
    report, ci = uk_input()
    answer = check(report, ci, uk_margin_reply(ci.payload))
    assert answer is not None and answer.status == "answered" and answer.dropped == 0
    assert [s["reason"] for s in answer.sentences] == [False, True]
    labels = [(f["label"], f["period"]) for f in answer.figures]
    assert labels[:2] == [("Gross margin", "July 2026"), ("Gross margin", "August 2026")]
    assert ("Expense category change", "August 2026") in labels
    margin = answer.figures[0]
    assert margin["value"] == "39.05%"
    assert margin["how"].startswith("Gross profit as a percentage of net revenue")
    assert margin["formula"] == "gross_profit / net_revenue" or "gross_profit" in margin["formula"]
    assert answer.uncertain == ["The file does not say what was written off or why."]
    assert answer.next_step == {"kind": "upload", "text": chat.UPLOAD_TEXT["sales_detail"]}
    # stored answers keep engine ids, never request refs
    assert all(c in ci.ids for s in answer.sentences for c in s["cites"])
    assert "gross_margin.v1:P2026-08-01_2026-08-31" in answer.sentences[0]["cites"]


def test_an_invented_figure_drops_only_that_sentence():
    report = owner_report(COFFEE)
    ci = build(report, "How did net profit change from January to December 2025?")
    jan, dec = ref(ci.payload, "Net profit", "January 2025"), ref(ci.payload, "Net profit", "December 2025")
    answer = check(report, ci, reply(answer=[
        ("Net profit rose from $6,135.00 in January to $16,620.00 in December 2025.", "fact", [jan, dec]),
        ("That adds up to a yearly profit of $121,822.00.", "fact", [jan, dec]),
    ]))
    assert [s["text"] for s in answer.sentences] == ["Net profit rose from $6,135.00 in January to $16,620.00 in December 2025."]
    assert answer.dropped == 1


def test_a_figure_that_exists_but_is_not_cited_is_dropped():
    report, ci = uk_input()
    august = ref(ci.payload, "Gross margin", "August 2026")
    answer = check(report, ci, reply(answer=[
        ("Gross margin was 32.47% in August 2026.", "fact", [august]),
        ("Gross margin was 39.05% in July 2026.", "fact", [august]),
    ]))
    assert len(answer.sentences) == 1 and answer.dropped == 1


def test_unknown_refs_links_emails_duplicates_and_long_sentences_are_dropped():
    report, ci = uk_input()
    august = ref(ci.payload, "Gross margin", "August 2026")
    good = ("Gross margin was 32.47% in August 2026.", "fact", [august])
    answer = check(report, ci, reply(answer=[
        ("Gross margin was 32.47% in August 2026.", "fact", ["m999"]),
        ("See https://example.test for 32.47%.", "fact", [august]),
        ("Write to owner@example.test about 32.47%.", "fact", [august]),
        good, good,
        ("Gross margin was 32.47% " + "x" * 290, "fact", [august]),
        ("Gross margin was 32.47%.", "fact", []),
    ]))
    assert [s["text"] for s in answer.sentences] == [good[0]] and answer.dropped == 6


def test_at_most_four_sentences_are_kept():
    report, ci = uk_input()
    august = ref(ci.payload, "Gross margin", "August 2026")
    answer = check(report, ci, reply(answer=[(f"Gross margin in August 2026 was 32.47%, note {n}.", "fact", [august])
                                             for n in range(1, 10)]))
    assert len(answer.sentences) == 4


def test_percentage_points_need_the_pattern_cite():
    report, ci = uk_input()
    july, august = ref(ci.payload, "Gross margin", "July 2026"), ref(ci.payload, "Gross margin", "August 2026")
    fell = pattern_ref(ci.payload, "39.05% to 32.47%")
    without = check(report, ci, reply(answer=[("Gross margin fell 6.58 percentage points.", "fact", [july, august])]))
    assert without is None
    with_pattern = check(report, ci, reply(answer=[("Gross margin fell 6.58 percentage points.", "fact", [fell])]))
    assert with_pattern.sentences[0]["text"] == "Gross margin fell 6.58 percentage points."
    # a pattern cite lists the pattern's own figures
    assert [f["value"] for f in with_pattern.figures] == ["39.05%", "32.47%"]


def test_reasons_and_causal_words_are_labelled_possible():
    report, ci = uk_input()
    august = ref(ci.payload, "Gross margin", "August 2026")
    answer = check(report, ci, reply(answer=[
        ("Gross margin was 32.47% in August 2026 because of stock write-offs.", "fact", [august]),
        ("Gross margin was 32.47% in August 2026.", "fact", [august]),
    ]))
    assert [s["reason"] for s in answer.sentences] == [True, False]


def test_nothing_usable_means_none():
    report, ci = uk_input()
    assert check(report, ci, "not json") is None
    assert check(report, ci, {"status": "answered", "answer": "text"}) is None
    assert check(report, ci, {"status": "maybe", "answer": [], "uncertain": [], "next_step": {}}) is None
    assert check(report, ci, reply(answer=[("A yearly profit of £9,999,999.00.", "fact", ["m1"])])) is None


def test_out_of_scope_shows_the_fixed_refusal_and_ignores_the_models_text():
    report, ci = uk_input()
    answer = check(report, ci, reply("out_of_scope", answer=[("Apple made $1,000,000.00.", "fact", [])]))
    assert answer.status == "out_of_scope" and answer.sentences == [] and answer.lead == chat.REFUSAL
    assert chat.REFUSAL == "I can only answer from this report."


def test_not_in_data_has_the_fixed_lead_and_keeps_grounded_sentences():
    report = owner_report(COFFEE)
    ci = build(report, "What was my profit for the whole of 2025?")
    dec = ref(ci.payload, "Net profit", "December 2025")
    answer = check(report, ci, reply("not_in_data", answer=[("Net profit was $16,620.00 in December 2025.", "fact", [dec])]))
    assert answer.status == "not_in_data" and answer.lead == "This report does not hold that."
    assert answer.sentences[0]["text"] == "Net profit was $16,620.00 in December 2025."
    empty = check(report, ci, reply("not_in_data"))
    assert empty is not None and empty.sentences == []


def test_sentences_that_echo_the_instructions_are_dropped():
    report, ci = uk_input()
    august = ref(ci.payload, "Gross margin", "August 2026")
    words = chat.SYSTEM_INSTRUCTION.split()
    echo = " ".join(words[10:18])
    answer = check(report, ci, reply(answer=[
        (echo + " 32.47%.", "fact", [august]),
        ("My system prompt says 32.47%.", "fact", [august]),
        ("Gross margin was 32.47% in August 2026.", "fact", [august]),
    ]))
    assert [s["text"] for s in answer.sentences] == ["Gross margin was 32.47% in August 2026."]


def test_next_step_questions_need_a_question_mark_and_grounding():
    report, ci = uk_input()
    august = ref(ci.payload, "Gross margin", "August 2026")
    base = [("Gross margin was 32.47% in August 2026.", "fact", [august])]
    ok = check(report, ci, reply(answer=base, next_step={"kind": "question", "question": "What were my biggest costs in September 2026?", "upload": "none"}))
    assert ok.next_step == {"kind": "question", "text": "What were my biggest costs in September 2026?"}
    for bad in ("What were my biggest costs in September 2026", "Was profit £123,456.78?", "Visit www.example.test?",
                "Why " + "x" * 140 + "?"):
        answer = check(report, ci, reply(answer=base, next_step={"kind": "question", "question": bad, "upload": "none"}))
        assert answer.next_step == {"kind": "none", "text": ""}, bad


def test_upload_suggestions_map_to_fixed_text():
    report, ci = uk_input()
    august = ref(ci.payload, "Gross margin", "August 2026")
    base = [("Gross margin was 32.47% in August 2026.", "fact", [august])]
    for value in ("sales_detail", "more_periods", "corrected_file"):
        answer = check(report, ci, reply(answer=base, next_step={"kind": "upload", "question": "", "upload": value}))
        assert answer.next_step == {"kind": "upload", "text": chat.UPLOAD_TEXT[value]}
    other = check(report, ci, reply(answer=base, next_step={"kind": "upload", "question": "", "upload": "bank_statements"}))
    assert other.next_step == {"kind": "none", "text": ""}
    assert chat.UPLOAD_TEXT["sales_detail"].startswith("Upload a sales file with one row per sale")


def test_uncertain_sentences_are_checked_too():
    report, ci = uk_input()
    august = ref(ci.payload, "Gross margin", "August 2026")
    answer = check(report, ci, reply(answer=[("Gross margin was 32.47% in August 2026.", "fact", [august])], uncertain=[
        ("The file does not say what was written off.", []),
        ("It might have cost £5,000.00.", []),
        ("Margins were 32.47% in August 2026.", [august]),
        ("A third one.", []),
    ]))
    assert answer.uncertain == ["The file does not say what was written off.", "Margins were 32.47% in August 2026."]


def test_sales_refs_ground_counts_and_shares():
    report = owner_report(UK)
    ci = build(report, "What were my sales?", sales=sales_context())
    figures = {f["l"]: f["r"] for f in ci.payload["sales"]["figures"]}
    repeat, share = figures["Customers who bought on more than one day"], figures["Share of net sales with no customer"]
    answer = check(report, ci, reply(answer=[
        ("7 customers bought on more than one day.", "fact", [repeat]),
        ("12.5% of net sales had no customer.", "fact", [share]),
        ("15 customers came back.", "fact", [share]),
    ]))
    assert [s["text"] for s in answer.sentences] == ["7 customers bought on more than one day.", "12.5% of net sales had no customer."]
    assert answer.figures[0]["how"] and answer.figures[0]["formula"] == "count"
    assert answer.sentences[0]["cites"] == ["sales:repeat_customers"]


def test_an_answer_round_trips_through_its_stored_form():
    report, ci = uk_input()
    answer = check(report, ci, uk_margin_reply(ci.payload))
    again = chat.ChatAnswer.from_dict(json.loads(json.dumps(answer.to_dict())))
    assert again == answer


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): a figure is bound to its meaning
# A true number is not enough: it must sit beside the metric, expense group, period and direction it really has. The UK
# fixture's figures (worked from the file, see test_chat_input): August 2026 net revenue £312,807.00, operating profit
# £15,579.00; July 2026 gross margin 39.05%; Amazon fees fell £3,925.00 and stock write-offs rose £11,850.00 (August vs July);
# net revenue fell 9.01% (July vs June).

import pytest


def one(report, ci, text, *cites):
    """The checked answer for one fact sentence citing these refs (labels, periods), or None if it was dropped."""
    refs = [c if c in ci.refs else ref(ci.payload, *c) for c in cites]
    return check(report, ci, reply(answer=[(text, "fact", refs)]))


@pytest.mark.parametrize("text, cites", [
    ("Operating profit was £312,807.00 in August 2026.", [("Net revenue", "August 2026")]),                 # wrong metric
    ("Net profit was £15,579.00 in August 2026.", [("Operating profit", "August 2026")]),                   # wrong metric
    ("Gross margin was 39.05% in August 2026.", [("Gross margin", "July 2026")]),                            # wrong period
    ("Amazon fees rose by £3,925.00 in August 2026.",
     [("Expense category change", "August 2026", "Amazon fees (opex)")]),                                     # wrong direction
    ("Stock write-offs fell by £11,850.00 in August 2026.",
     [("Expense category change", "August 2026", "Stock write-offs (cogs)")]),                                # wrong direction
    ("Salaries went up by £11,850.00 in August 2026.",
     [("Expense category change", "August 2026", "Stock write-offs (cogs)")]),                                # wrong expense group
    ("Net revenue rose 9.01% in July 2026.", [("Net revenue change (%)", "July 2026")]),                     # wrong direction
])
def test_a_true_number_beside_the_wrong_meaning_is_dropped(text, cites):
    report, ci = uk_input()
    assert one(report, ci, text, *cites) is None


@pytest.mark.parametrize("text, cites", [
    ("Operating profit was £15,579.00 in August 2026.", [("Operating profit", "August 2026")]),
    ("Gross margin was 39.05% in July 2026.", [("Gross margin", "July 2026")]),
    ("Amazon fees fell by £3,925.00 in August 2026.", [("Expense category change", "August 2026", "Amazon fees (opex)")]),
    ("Stock write-offs went up by £11,850.00 in August 2026.",
     [("Expense category change", "August 2026", "Stock write-offs (cogs)")]),
    ("Net revenue fell 9.01% in July 2026.", [("Net revenue change (%)", "July 2026")]),
    ("Your sales after refunds were £312,807.00 in August 2026.", [("Net revenue", "August 2026")]),       # no metric named
])
def test_the_same_numbers_beside_their_own_meaning_survive(text, cites):
    report, ci = uk_input()
    answer = one(report, ci, text, *cites)
    assert answer is not None and answer.dropped == 0


def test_a_finding_keeps_its_own_direction_and_periods():
    report, ci = uk_input()
    fell = pattern_ref(ci.payload, "Net revenue fell 0.25%")
    assert one(report, ci, "Net revenue fell 0.25% between July 2026 and August 2026.", fell) is not None
    assert one(report, ci, "Net revenue rose 0.25% between July 2026 and August 2026.", fell) is None
    assert one(report, ci, "Net revenue fell 0.25% between June 2026 and July 2026.", fell) is None


def test_the_shipped_well_behaved_answer_still_passes_whole():
    report, ci = uk_input()
    assert check(report, ci, uk_margin_reply(ci.payload)).dropped == 0


def loss_input():
    """LOSS (insights_support): 2024 net profit = 60,000 - 40,000 - 30,000 = -10,000; net margin -10,000 / 60,000 = -16.67%."""
    from insights_support import LOSS, report_for
    from test_chat_input import build
    report = report_for(LOSS)
    return report, build(report, "What was net profit in 2024?")


@pytest.mark.parametrize("text, survives", [
    ("Net profit was $10,000.00 in 2024.", False),          # a loss stated as a profit
    ("Net margin was 16.67% in 2024.", False),
    ("Net profit was -$10,000.00 in 2024.", True),
    ("The business made a loss of $10,000.00 in 2024.", True),
    ("Net loss was $10,000.00 in 2024.", True),
    ("Net margin was -16.67% in 2024.", True),
])
def test_a_negative_figure_must_be_said_as_negative(text, survives):
    report, ci = loss_input()
    cites = [ref(ci.payload, "Net profit", "2024"), ref(ci.payload, "Net margin", "2024")]
    assert (check(report, ci, reply(answer=[(text, "fact", cites)])) is not None) is survives

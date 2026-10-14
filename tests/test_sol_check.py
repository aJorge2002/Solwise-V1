"""Sol's answer checker: only numbers Sol was given, no links, causes labelled as possible."""

from __future__ import annotations

from decimal import Decimal

from gambit.insights.sol_check import MAX_ANSWER_CHARS, REASON_LABEL, Evidence, check_text, parse_reply

FIGURE = {"label": "Net revenue", "period": "September 2025", "value": "$53,125.00", "subject": "", "how": "", "formula": ""}


def evidence():
    e = Evidence(labels=("Sep 2025",), years={Decimal(2025)}, dates=("2025-09-01",))
    e.add_figure("net_revenue.v1:p2", FIGURE)
    e.add_text("Net revenue fell 4.52% from $55,640.00 to $53,125.00.")
    return e


def test_a_reply_made_of_given_numbers_passes_unchanged():
    assert check_text("Net revenue fell 4.52% from $55,640.00 to $53,125.00.", evidence()) == \
        "Net revenue fell 4.52% from $55,640.00 to $53,125.00."


def test_an_invented_number_is_refused():
    assert check_text("Net revenue was $99,999.00.", evidence()) is None
    assert check_text("It fell 9.1%.", evidence()) is None


def test_sensible_rounding_is_allowed_but_not_a_different_number():
    e = evidence()
    assert check_text("About $53,125, down 4.5%.", e) is not None
    assert check_text("About $53,000.", e) is None


def test_small_counts_and_given_years_are_allowed():
    assert check_text("Over 2 periods in 2025 it fell.", evidence()) is not None


def test_links_and_addresses_are_refused():
    for text in ("See https://evil.test now.", "Go to www.evil.test", "Mail me@evil.test", "Visit evil.com"):
        assert check_text(text, evidence()) is None


def test_causes_are_always_labelled_as_possible_not_proven():
    out = check_text("Revenue fell because of weaker sales.", evidence())
    assert out == f"{REASON_LABEL} Revenue fell because of weaker sales."
    already = "Possible reason, not proven: it fell due to weaker sales."
    assert check_text(already, evidence()) == already


def test_empty_and_overlong_replies_are_refused():
    assert check_text("   ", evidence()) is None
    assert check_text("x" * (MAX_ANSWER_CHARS + 1), evidence()) is None


def test_markup_is_stripped():
    assert check_text("**Net revenue** fell `4.52%`.", evidence()) == "Net revenue fell 4.52%."


def test_a_huge_number_in_a_tool_result_cannot_crash_the_checker():
    e = evidence()
    e.add_text("Acme " + "9" * 40 + " Plumbing, 5 results")
    assert check_text("Net revenue fell 4.52%.", e) is not None


def test_a_huge_money_or_percent_figure_cannot_crash_the_checker():
    e = evidence()
    e.add_text("$" + "9" * 40 + " and " + "8" * 40 + "%")
    assert check_text("Net revenue fell 4.52%.", e) is not None


def test_cents_may_be_rounded_to_the_whole_dollar():
    e = Evidence()
    e.add_text("Rent was $1,234.56.")
    assert check_text("Rent was about $1,235.", e) is not None
    assert check_text("Rent was about $1,234.", e) is None


def test_figures_have_stable_handles_and_unknown_handles_are_ignored():
    e = Evidence()
    first = e.add_figure("a", FIGURE)
    assert first == "f1" and e.add_figure("a", FIGURE) == "f1" and e.add_figure("b", dict(FIGURE, value="$1.00")) == "f2"
    assert [f["value"] for f in e.figures_for(["f2", "f9", "f1", "f2"])] == ["$1.00", "$53,125.00"]


def test_has_number_follows_what_was_shown():
    e = evidence()
    assert e.has_number("money", Decimal("55640")) and e.has_number("percent", Decimal("4.52"))
    assert not e.has_number("money", Decimal("1"))


def test_parse_reply_splits_the_answer_the_uses_line_and_the_next_step():
    parsed = parse_reply("**Hello** there.\nIt fell.\nUSES: f1, f3 and F2\nNEXT: Check your sales by month.")
    assert parsed.text == "Hello there. It fell."
    assert parsed.uses == ("f1", "f3", "f2")
    assert parsed.next_step == "Check your sales by month."


def test_parse_reply_with_no_labelled_lines_is_all_text():
    parsed = parse_reply("Just text.")
    assert (parsed.text, parsed.uses, parsed.next_step) == ("Just text.", (), "")

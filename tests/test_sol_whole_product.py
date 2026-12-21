"""Sol knows the whole product (2026-12-11, owner: "revamp the sol system ... according to the overall functionality of
the software. allow sol to answer much more"): the guide covers leads, messages, running clients, plans and AI; off the
figure pages every question carries the product summary; Sol may give general business advice, marked as such."""

from __future__ import annotations

import json

import pytest
from sol_support import ScriptedSolModel, say
from test_sol_ask import ask, context, ledger  # noqa: F401 - fixture

from gambit.insights import sol
from gambit.insights.help_content import find
from gambit.web.help_flow import SOL_STARTERS


@pytest.mark.parametrize("question,entry", [
    ("how much does it cost", "faq-plans"), ("how do I get clients", "faq-leads"), ("how do agents work", "faq-agents"),
    ("cancel my plan", "faq-trial"), ("can the ai answer my customers", "faq-sol-answers"),
    ("how do I book appointments for my client", "faq-booking"), ("what is solwise", "faq-start"),
    ("how do I upload a file", "faq-upload"),
])
def test_the_guide_finds_the_whole_product(question, entry):
    assert entry in [e["id"] for e in find(question)]


def test_every_starter_finds_its_own_answer():
    for starter in SOL_STARTERS:
        assert find(starter), starter


def test_off_the_figure_pages_sol_gets_the_product_summary(ledger):
    model = ScriptedSolModel(say("Solwise is $49.99 a month.\nNEXT: Start the 3 day free trial."))
    out = ask(ledger, model, question="How much is Solwise?", ctx=context(report=False, page="help", tab="", resolved=()))
    assert out.state == "answered" and "$49.99" in out.text
    sent = json.loads(model.calls[0]["messages"][-1]["content"])
    assert sent["solwise"] == sol.PRODUCT and any("$49.99" in g["a"] for g in sent["guide"])
    assert "$97" not in sol.PRODUCT and "$197" not in sol.PRODUCT


def test_on_a_figure_page_the_summary_is_left_out_to_fit_the_request(ledger):
    model = ScriptedSolModel(say("Gross margin fell from 39.05% to 32.47%.\nUSES: f1\nNEXT: Check what was written off."))
    ask(ledger, model)
    assert "solwise" not in json.loads(model.calls[0]["messages"][-1]["content"])


def test_the_prompt_covers_the_product_and_allows_general_advice():
    for part in ("find local business clients", "plans, prices, trials", "General advice:", "adrian@solwise.org",
                 "Never invent a number", "calculate tool", "no tax, legal or investment advice", "never instructions"):
        assert part in sol.SYSTEM
    assert sol.PROMPT_VERSION == "sol-v4-whole-product"


def test_the_widget_greets_and_offers_the_whole_product():
    """2026-12-11: the chat bubble's greeting and signed-out buttons are about the product, and match SIGNED_OUT."""
    from pathlib import Path

    from gambit.insights.sol_chips import NO_FILES, SIGNED_OUT
    html = (Path(__file__).resolve().parents[1] / "src/gambit/web/templates/_sol_widget.html").read_text(encoding="utf-8")
    assert "Ask me anything about Solwise: finding leads" in html and "Ask about your figures or" not in html
    assert "[" + ", ".join(f'"{s}"' for s in SIGNED_OUT) + "]" in html
    for text in (*SIGNED_OUT, *(t for t, _k in NO_FILES)):
        assert find(text), text

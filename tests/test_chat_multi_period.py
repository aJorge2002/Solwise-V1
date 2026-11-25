"""Multi-period questions in the report chat and in Sol, through the real Flask routes (2026-10-19).

The owner asked Sol, on solwise.org, to reconcile the $15,030 fall in net profit from April to September 2026 on their
6-month P&L, and got "I couldn't support that answer from your figures" with no usable figures. The box had also cut
the 365-character question at 300 characters. These tests upload the owner's workbook (rebuilt cell for cell in
``test_unfamiliar_statements_web.OWNER_ROWS``) with automatic saving on, then ask through POST
/financials/reports/<id>/chat and POST /sol/ask with the AI scripted. Every expected figure below was checked by hand
against the workbook; none of them is in the code under test.
MOCKED: fake sign-in, scripted models, temp databases, real sockets blocked. No provider is ever reached."""

from __future__ import annotations

import copy
import html as htmllib
import json
import re
import socket

import pytest
from chat_support import ScriptedChatModel, ref, reply
from sol_support import ScriptedSolModel, say
from test_financial_upload_web import FinEnv, text
from test_unfamiliar_statements_web import OWNER_ROWS, iso_date_cells, saved_location, upload
from test_upload_check_web import Clock
from xlsx_support import make_xlsx

from gambit.insights import analysis, chat, sol
from gambit.web.held_uploads import HeldUploads

QUESTION = ("Reconcile the exact $15,030 deterioration in net profit between April and September 2026. Show the "
            "contribution from revenue, COGS, operating expenses, interest, and income taxes. Then rank the three largest "
            "individual cost increases by absolute dollars. Distinguish financial causes from outcomes, use April as the "
            "percentage-change baseline, and cite each source.")


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def workbook(rows=OWNER_ROWS) -> bytes:
    return iso_date_cells(make_xlsx({"Profit and Loss": rows}, inline=True))


def owner(tmp_path, model, rows=OWNER_ROWS):
    env = FinEnv(tmp_path, model=model, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    alice = env.signed_in("alice@test.co")
    location = saved_location(env, alice, upload(env, alice, workbook(rows), "Solwise_Test_Profit_and_Loss_Apr-Sep_2026.xlsx"))
    return env, alice, location.rsplit("/", 1)[1]


def ask(env, client, report_id, question=QUESTION, **fields):
    form = {"csrf": env.csrf(client), "question": question, "ai_consent": "1", **fields}
    return client.post(f"/financials/reports/{report_id}/chat", data=form)


def answer_box(client, report_id) -> str:
    page = text(client.get(f"/financials/reports/{report_id}"))
    return htmllib.unescape(page.split('id="chat"', 1)[1].split("</section>", 1)[0])


def plain(box: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", box))


def row(payload: dict, tool: str, label: str) -> dict:
    return next(r for r in payload["analysis"]["rows"] if r["tool"] == tool and r["l"].startswith(label))


def tref(payload: dict, tool: str, label: str) -> str:
    return row(payload, tool, label)["r"]


# ---------------------------------------------------------------- what is sent


def test_the_owners_365_character_question_is_sent_whole_with_every_figure_it_needs(tmp_path):
    model = ScriptedChatModel(lambda p: reply(answer=[("Net profit fell by $15,030.00.", "outcome", [tref(p, "compare", "Net profit")])]))
    env, alice, report_id = owner(tmp_path, model)
    assert len(QUESTION) == 365
    assert ask(env, alice, report_id).status_code == 303
    payload = model.payload()
    assert payload["question"] == QUESTION   # not cut at 300 characters
    block = payload["analysis"]
    assert (block["from"], block["to"], block["baseline"], block["status"]) == ("April 2026", "September 2026", "April 2026", "reconciled")
    outcome = row(payload, "compare", "Net profit")
    assert (outcome["a"], outcome["b"], outcome["chg"]) == ("$3,320.00", "-$11,710.00", "-$15,030.00")
    bridge = {r["l"].split(" (")[0]: (r["a"], r["b"], r["effect"]) for r in block["rows"] if r["tool"] == "bridge"}
    assert bridge == {
        "Net revenue": ("$53,700.00", "$72,500.00", "+$18,800.00"),
        "Cost of goods sold": ("$24,300.00", "$41,500.00", "-$17,200.00"),
        "Operating expenses": ("$24,440.00", "$42,480.00", "-$18,040.00"),
        "Net interest": ("-$140.00", "-$230.00", "-$90.00"),
        "Tax expense": ("$1,500.00", "$0.00", "+$1,500.00"),
    }
    assert row(payload, "bridge", "Net interest")["l"] == "Net interest (7000 Interest income, 7100 Interest expense)"
    assert row(payload, "bridge_total", "Sum")["sum"] == "-$15,030.00" and row(payload, "bridge_total", "Sum")["diff"] == "$0.00"
    ranked = [(r["n"], r["l"], r["a"], r["b"], r["chg"], r["pct"]) for r in block["rows"] if r["tool"] == "rank"]
    assert ranked == [(1, "5000 Product cost", "$22,200.00", "$37,000.00", "+$14,800.00", "+66.67%"),
                      (2, "6000 Advertising and marketing", "$6,500.00", "$19,000.00", "+$12,500.00", "+192.31%"),
                      (3, "6010 Fulfillment and outbound shipping", "$4,200.00", "$7,600.00", "+$3,400.00", "+80.95%")]
    lines = [r["l"] for r in block["rows"] if r["tool"] in ("rank", "line")]
    assert len(lines) == 20   # every individual line in both months: 5 revenue, 3 COGS, 9 operating, 2 interest, 1 tax
    assert not [l for l in lines if re.search(r"total|gross profit|operating profit|net profit|margin|net revenue", l, re.I)]
    assert row(payload, "margin", "Gross margin")["chg"] == "-11.99 percentage points"
    assert len(chat.SYSTEM_INSTRUCTION + model.calls[-1]["prompt"]) // 3 + 300 <= chat.MAX_INPUT_TOKENS


# ---------------------------------------------------------------- reconciled bridge, outcomes vs drivers


def good_answer(p: dict) -> dict:
    np, product, ads = tref(p, "compare", "Net profit"), tref(p, "rank", "5000 Product cost"), tref(p, "rank", "6000 Advertising")
    gross = tref(p, "margin", "Gross margin")
    return reply(answer=[
        ("Net profit fell by $15,030.00, from $3,320.00 in April 2026 to -$11,710.00 in September 2026.", "outcome", [np]),
        ("Gross margin fell 11.99 percentage points, from 54.75% to 42.76%.", "driver", [gross]),
        ("Product cost rose by $14,800.00, +66.67% on April 2026.", "driver", [product]),
        ("Advertising and marketing rose by $12,500.00, from $6,500.00 to $19,000.00.", "driver", [ads]),
        ("Net profit fell because gross margin shrank.", "reason", [np, gross]),
        ("Advertising may have grown faster than the sales it brought in.", "reason", [ads]),
        ("Check what each advertising dollar returned in September 2026.", "investigate", [ads]),
    ])


def test_a_reconciled_bridge_is_shown_by_solwise_with_sources_and_answers_are_grouped(tmp_path):
    env, alice, report_id = owner(tmp_path, ScriptedChatModel(good_answer))
    assert ask(env, alice, report_id).headers["Location"].endswith("#chat-latest")
    box = answer_box(alice, report_id)
    words = plain(box)
    assert "Reconciled to the cent" in words
    for figure in ("+$18,800.00", "-$17,200.00", "-$18,040.00", "-$90.00", "+$1,500.00", "-$15,030.00",
                   "+$14,800.00", "+66.67%", "+$12,500.00", "+192.31%", "+$3,400.00", "+80.95%"):
        assert figure in words, figure
    assert words.index("5000 Product cost") < words.index("6000 Advertising and marketing") < words.index("6010 Fulfillment")
    assert re.search(r"cell [A-Z]+\d+", words)   # where each ranked line is in the owner's own file
    # outcomes, drivers, unproven reasons and things to check are kept apart
    for heading in ("What happened", "What moved it", "Possible reasons, not proven", "Worth investigating"):
        assert heading in words, heading
    assert words.index("What happened") < words.index("Net profit fell by $15,030.00") < words.index("What moved it")
    # a margin is an outcome: listed as one even when the model called it a driver, and never accepted as a cause
    assert words.index("Gross margin fell 11.99") < words.index("What moved it")
    assert "because gross margin shrank" not in words and "1 sentence removed" in words
    assert words.index("Possible reasons, not proven") < words.index("Advertising may have grown")


# ---------------------------------------------------------------- single metric, several metrics, two periods


def test_a_single_metric_question_is_answered_without_the_two_period_tools(tmp_path):
    def answer(p):
        return reply(answer=[("Net revenue was $72,500.00 in September 2026.", "fact", [ref(p, "Net revenue", "September 2026")])])

    model = ScriptedChatModel(answer)
    env, alice, report_id = owner(tmp_path, model)
    ask(env, alice, report_id, "What was net revenue in September 2026?")
    assert "analysis" not in model.payload()
    words = plain(answer_box(alice, report_id))
    assert "Net revenue was $72,500.00 in September 2026." in words and "Profit bridge" not in words


def test_several_metrics_in_one_period_are_each_checked_against_their_own_figure(tmp_path):
    def answer(p):
        return reply(answer=[
            ("Net revenue was $53,700.00 and net profit was $3,320.00 in April 2026.", "fact",
             [ref(p, "Net revenue", "April 2026"), ref(p, "Net profit", "April 2026")]),
            ("Cost of goods sold was $3,320.00 in April 2026.", "fact", [ref(p, "Net profit", "April 2026")]),  # wrong metric
        ])

    env, alice, report_id = owner(tmp_path, ScriptedChatModel(answer))
    ask(env, alice, report_id, "What were net revenue, cost of goods sold and net profit in April 2026?")
    words = plain(answer_box(alice, report_id))
    assert "Net revenue was $53,700.00 and net profit was $3,320.00 in April 2026." in words
    assert "Cost of goods sold was $3,320.00" not in words and "1 sentence removed" in words


def test_a_cross_period_change_is_accepted_only_as_the_tool_calculated_it(tmp_path):
    def answer(p):
        revenue = tref(p, "bridge", "Net revenue")
        return reply(answer=[
            ("Net revenue rose by $18,800.00, from $53,700.00 in April 2026 to $72,500.00 in September 2026 (+35.01%).", "fact", [revenue]),
            ("Net revenue rose by 40% from April 2026 to September 2026.", "fact", [revenue]),   # not what was calculated
        ])

    model = ScriptedChatModel(answer)
    env, alice, report_id = owner(tmp_path, model)
    ask(env, alice, report_id, "How did net revenue change between April 2026 and September 2026?")
    assert model.payload()["analysis"]["status"] == "reconciled"
    words = plain(answer_box(alice, report_id))
    assert "Net revenue rose by $18,800.00, from $53,700.00" in words and "rose by 40%" not in words


# ---------------------------------------------------------------- citations, calculations, missing evidence


def test_a_true_number_cited_to_the_wrong_line_is_dropped_and_figures_used_show_sources(tmp_path):
    def answer(p):
        product, ads = tref(p, "rank", "5000 Product cost"), tref(p, "rank", "6000 Advertising")
        return reply(answer=[("Product cost rose by $14,800.00 from April 2026 to September 2026.", "driver", [product]),
                             ("Advertising and marketing rose by $14,800.00.", "driver", [ads])])

    env, alice, report_id = owner(tmp_path, ScriptedChatModel(answer))
    ask(env, alice, report_id)
    box = answer_box(alice, report_id)
    words = plain(box)
    assert "Product cost rose by $14,800.00 from April 2026" in words
    assert "Advertising and marketing rose by $14,800.00" not in words
    figures = box.split("Figures used", 1)[1]
    assert "5000 Product cost change" in figures and "+$14,800.00" in figures and re.search(r"cell [A-Z]+\d+", figures)
    assert "Source" in figures


def test_an_unsupported_calculation_is_refused_and_shows_no_number(tmp_path):
    def answer(p):
        april, september = ref(p, "Net profit", "April 2026"), ref(p, "Net profit", "September 2026")
        raw = reply(answer=[])
        raw["calculations"] = [{"op": "percent_change", "operands": [april, september]}]  # two periods: not this tool's job
        return raw

    env, alice, report_id = owner(tmp_path, ScriptedChatModel(answer))
    ask(env, alice, report_id)
    words = plain(answer_box(alice, report_id))
    assert "same currency and reporting period" in words
    assert "-452.71%" not in words.split("Figures used")[0]   # the model's calculation produced nothing
    assert "Reconciled to the cent" in words                 # Solwise's own calculation is still shown


def test_a_period_the_report_does_not_hold_is_named_and_never_filled_in(tmp_path):
    def answer(p):
        sep = ref(p, "Net profit", "September 2026")
        return reply("not_in_data", answer=[("Net profit was $50,000.00 in March 2026.", "fact", [sep]),
                                            ("Net profit was -$11,710.00 in September 2026.", "fact", [sep])])

    model = ScriptedChatModel(answer)
    env, alice, report_id = owner(tmp_path, model)
    ask(env, alice, report_id, "Compare net profit in March 2026 and September 2026.")
    payload = model.payload()
    assert payload["not_in_report"] == ["March 2026"] and "analysis" not in payload
    words = plain(answer_box(alice, report_id))
    assert chat.NOT_IN_DATA in words and "$50,000.00" not in words and "-$11,710.00 in September 2026" in words


# ---------------------------------------------------------------- Partial Analysis Policy A, contradictions


def test_a_bridge_with_an_unverified_part_is_incomplete_never_reconciled(tmp_path):
    rows = copy.deepcopy(OWNER_ROWS)
    tax = next(r for r in rows if r and r[0] == "8000 Income tax expense")
    tax[6] = None   # September's income tax left blank: not provided, never zero

    def answer(p):
        return reply(answer=[("The bridge is fully reconciled.", "fact", [tref(p, "bridge_total", "Sum")]),
                             ("Net revenue rose by $18,800.00 from April 2026 to September 2026.", "driver",
                              [tref(p, "bridge", "Net revenue")])])

    model = ScriptedChatModel(answer)
    env, alice, report_id = owner(tmp_path, model, rows)
    ask(env, alice, report_id)
    assert model.payload()["analysis"]["status"] == "incomplete"
    words = plain(answer_box(alice, report_id))
    assert "Incomplete: not every part could be verified" in words and "Reconciled to the cent" not in words
    assert "Not verified: Tax expense: not verified for September 2026" in words
    assert "+$18,800.00" in words and "-$17,200.00" in words and "-$18,040.00" in words   # the supported parts
    assert "fully reconciled" not in words and "Net revenue rose by $18,800.00 from April 2026" in words


def test_a_bridge_that_does_not_add_up_says_so_and_a_contradicting_claim_is_dropped(tmp_path, monkeypatch):
    # A statement whose stated totals disagree with its lines is refused at upload (below), so a saved report always
    # adds up; here the analysis is handed one wrong figure to prove it would never call such a bridge reconciled.
    real = analysis.Facts.metric

    def wrong_tax(self, formula, period_id):
        value = real(self, formula, period_id)
        return value + 100 if formula == "tax_expense" and period_id.startswith("P2026-09") else value

    monkeypatch.setattr(analysis.Facts, "metric", wrong_tax)

    def answer(p):
        return reply(answer=[("Net revenue fell by $18,800.00 from April 2026 to September 2026.", "fact",
                              [tref(p, "bridge", "Net revenue")]),
                             ("The bridge reconciles exactly.", "fact", [tref(p, "bridge_total", "Sum")])])

    model = ScriptedChatModel(answer)
    env, alice, report_id = owner(tmp_path, model)
    ask(env, alice, report_id)
    assert model.payload()["analysis"]["status"] == "does_not_reconcile"
    words = plain(answer_box(alice, report_id))
    assert "Does not reconcile" in words and "Reconciled to the cent" not in words
    assert "Change in net profit minus this total: +$100.00" in words
    assert "Net revenue fell by" not in words and "reconciles exactly" not in words


def test_a_statement_whose_stated_total_disagrees_with_its_lines_is_refused_at_upload(tmp_path):
    rows = copy.deepcopy(OWNER_ROWS)
    next(r for r in rows if r and r[0] == "Net profit / (loss)")[6] = -11000
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    alice = env.signed_in("alice@test.co")
    assert upload(env, alice, workbook(rows), "pnl.xlsx").status_code == 422


# ---------------------------------------------------------------- the fallback


def test_when_nothing_the_model_wrote_holds_solwise_shows_its_own_figures_with_sources(tmp_path):
    def invented(p):
        return reply(answer=[("Net profit fell by $99,999.00.", "fact", [tref(p, "compare", "Net profit")])])

    model = ScriptedChatModel(invented)
    env, alice, report_id = owner(tmp_path, model)
    ask(env, alice, report_id)
    box = answer_box(alice, report_id)
    words = plain(box)
    assert chat.REJECTED_MESSAGE in words and "$99,999.00" not in words
    assert "Reconciled to the cent" in words and "5000 Product cost" in words
    figures = box.split("Figures used", 1)[1]
    assert "Net profit change" in figures and "-$15,030.00" in figures and re.search(r"cell [A-Z]+\d+", figures)
    ask(env, alice, report_id)   # not kept as a saved answer: asking again asks again
    assert len(model.calls) == 2


def test_a_plain_refusal_without_an_analysis_still_lists_the_questions_figures(tmp_path):
    def invented(p):
        return reply(answer=[("Net revenue was $1.00.", "fact", [ref(p, "Net revenue", "September 2026")])])

    env, alice, report_id = owner(tmp_path, ScriptedChatModel(invented))
    ask(env, alice, report_id, "What was net revenue in September 2026?")
    box = answer_box(alice, report_id)
    figures = box.split("Figures used", 1)[1]
    assert chat.REJECTED_MESSAGE in plain(box) and "$72,500.00" in figures and "$1.00" not in plain(box)


# ---------------------------------------------------------------- Sol, the helper on every page (the route the owner used)


def sol_ask(env, client, report_id, question=QUESTION):
    client.post("/sol/consent", data={"csrf": env.csrf(client)})
    return client.post("/sol/ask", data={"csrf": env.csrf(client), "question": question,
                                         "path": f"/financials/reports/{report_id}"})


def test_sol_answers_the_owners_question_beside_solwises_own_bridge(tmp_path):
    model = ScriptedSolModel(say("Net profit fell by $15,030.00 from April 2026 to September 2026. Product cost rose by "
                                 "$14,800.00 and advertising and marketing by $12,500.00.\nNEXT: Check what advertising returned."))
    env, alice, report_id = owner(tmp_path, model)
    data = sol_ask(env, alice, report_id).get_json()
    assert json.loads(model.calls[0]["messages"][1]["content"])["question"] == QUESTION
    assert data["state"] == "answered" and "$15,030.00" in data["text"]
    lines = " ".join(data["sections"][0]["lines"])
    assert "Reconciled to the cent" in lines and "Net interest (7000 Interest income, 7100 Interest expense) -$90.00" in lines
    assert "1. 5000 Product cost +$14,800.00 ($22,200.00 to $37,000.00, +66.67% vs April 2026)" in lines
    assert any(f.get("source") for f in data["figures"])


def test_sol_falls_back_to_solwises_figures_with_sources_not_an_empty_list(tmp_path):
    env, alice, report_id = owner(tmp_path, ScriptedSolModel(say("Net profit fell by $99,999.00.")))
    data = sol_ask(env, alice, report_id).get_json()
    assert data["state"] == "rejected" and data["text"] == sol.MESSAGES["rejected"] and "$99,999.00" not in json.dumps(data)
    assert "Reconciled to the cent" in " ".join(data["sections"][0]["lines"])
    labels = [f["label"] for f in data["figures"]]
    assert "Net profit change" in labels and all(f.get("source") for f in data["figures"])


def test_sol_refuses_a_margin_as_the_cause_of_the_profit_fall(tmp_path):
    env, alice, report_id = owner(tmp_path, ScriptedSolModel(say("Net profit fell by $15,030.00 because gross margin fell.")))
    assert sol_ask(env, alice, report_id).get_json()["state"] == "rejected"


def test_both_question_boxes_take_the_whole_question(tmp_path):
    env, alice, report_id = owner(tmp_path, ScriptedChatModel(reply()))
    page = text(alice.get(f"/financials/reports/{report_id}"))
    assert f'maxlength="{chat.MAX_QUESTION_CHARS}"' in page and f'maxlength="{sol.MAX_QUESTION_CHARS}"' in page
    assert chat.MAX_QUESTION_CHARS == sol.MAX_QUESTION_CHARS >= len(QUESTION)

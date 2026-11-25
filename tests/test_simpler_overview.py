"""2026-10-24 simpler Overview: one short takeaway (a loss said as narrowing or widening), three figures, repeated findings
folded into a trend, the latest period first, a sales file's total kept apart, a follow-up that names the reports it reads,
real periods on the Reports list, and plan cards whose stage agrees with their tasks."""

from __future__ import annotations

import io
import re
import time
from decimal import Decimal as D

import pytest
from test_financial_upload_web import FinEnv, text

from gambit.insights.overview_findings import Evidence, Finding, consolidate
from gambit.insights.owner_overview import profit_change_text, takeaway_text
from gambit.web.home_page import doc_period

HEADER = "period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis"
# six fictional months, every one a loss; June's revenue rose 19.7% and its loss narrowed to $121
MONTHS = [(1, 31, 21000, 8400, 9000, 4000, 1500), (2, 28, 19500, 7800, 9000, 4000, 1200), (3, 31, 20500, 8200, 9000, 4000, 1100),
          (4, 30, 19000, 7600, 9000, 4000, 1000), (5, 31, 20000, 8000, 9000, 4000, 900), (6, 30, 23940, 9576, 9200, 4000, 1285)]


def monthly_losses() -> bytes:
    rows = [HEADER]
    for m, last, revenue, cogs, payroll, rent, marketing in MONTHS:
        start, end = f"2025-{m:02d}-01", f"2025-{m:02d}-{last}"
        for account, category, amount in (("Sales", "Revenue", revenue), ("Refunds", "Revenue adjustments", 0),
                                          ("Other income", "Other income", 0), ("Other expenses", "Other expenses", 0),
                                          ("Income tax", "Tax", 0), ("Materials", "Cost of goods sold", cogs),
                                          ("Payroll", "Operating expenses", payroll), ("Rent", "Operating expenses", rent),
                                          ("Marketing", "Operating expenses", marketing)):
            rows.append(f"{start},{end},{account},{category},{account},{amount}.00,USD,1,detail,accrual")
    return ("\n".join(rows) + "\n").encode()


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def add(env, client, *files, label=""):
    form = {"csrf": env.csrf(client), "return_to": "overview", "business_label": label,
            "file": [(io.BytesIO(data), name) for name, data in files]}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


# ---------------------------------------------------------------- the takeaway

def story(**kw):
    base = {"period": "June 2025", "previous": "May 2025", "revenue": D("23940"), "revenue_change": D("0.197"),
            "profit": D("-121"), "profit_before": D("-1900")}
    return {**base, **kw}


def test_a_narrowing_loss_reads_as_one_short_sentence_without_parentheses():
    text_ = takeaway_text(story())
    assert text_ == "June revenue rose 19.7%, and your loss narrowed to $121."
    assert "(" not in text_


@pytest.mark.parametrize("change, expected", [
    ({"profit": D("-2500")}, "June revenue rose 19.7%, and your loss widened to $2,500."),
    ({"profit": D("300")}, "June revenue rose 19.7%, and you returned to a profit of $300."),
    ({"profit": D("-50"), "profit_before": D("400"), "revenue_change": D("-0.05")}, "June revenue fell 5.0%, and you made a loss of $50."),
    ({"profit": D("3522.33"), "profit_before": D("2955.12")}, "June revenue rose 19.7%, and net profit rose 19.2% to $3,522."),
    ({"previous": None, "revenue_change": None, "profit_before": None, "period": "2024"}, "2024 revenue was $23,940, and you made a loss of $121."),
])
def test_the_takeaway_covers_each_profit_and_loss_case(change, expected):
    assert takeaway_text(story(**change)) == expected


def test_a_change_between_losses_is_a_loss_that_narrowed_or_widened_never_a_percentage():
    assert profit_change_text(D("-121"), D("-1900"), "May 2025") == "loss narrowed by $1,779.00 vs May 2025"
    assert profit_change_text(D("-2500"), D("-1900"), "May 2025") == "loss widened by $600.00 vs May 2025"
    assert profit_change_text(D("-10"), D("500"), "May 2025") == "a loss, after a $500.00 profit in May 2025"
    assert "%" not in profit_change_text(D("-121"), D("-1900"), "May 2025")


# ---------------------------------------------------------------- findings

def finding(n: int, rule: str = "net_loss", title: str = "A loss for the period", latest: bool = False) -> Finding:
    month = ["January", "February", "March", "April", "May", "June"][n]
    return Finding(f"pl-N{n:03d}", title, f"Net profit in {month} 2025 was negative: a loss of ${n + 1},000.00.", "down", "why",
                   "next", "caution", Evidence("Profit and loss", f"{month} 2025", "calc", (), (), "", (), "/r/1"),
                   pattern=f"N{n:03d}", rule=rule, latest=latest, position=n)


def test_six_monthly_losses_become_one_trend_that_leads_with_the_latest():
    folded = consolidate([finding(5, latest=True)] + [finding(n) for n in range(5)], total=6, unit="month")
    assert len(folded) == 1
    trend = folded[0]
    assert trend.title == "A loss in 6 of 6 months" and trend.count == 6 and trend.latest
    assert trend.statement == "Every month in this report ended in a loss. The latest, June 2025, was a loss of $6,000.00."
    assert trend.evidence.period == "January 2025 to June 2025" and trend.pattern == "N005"


def test_distinct_findings_are_never_folded_together():
    margin = finding(2, rule="margin_compression", title="Net margin narrowed")
    gross = finding(3, rule="margin_compression", title="Gross margin narrowed")
    decline = finding(4, rule="revenue_decline", title="Net revenue fell")
    folded = consolidate([finding(5), margin, gross, decline], total=6, unit="month")
    assert [f.title for f in folded] == ["A loss for the period", "Net margin narrowed", "Gross margin narrowed", "Net revenue fell"]


def test_the_overview_leads_with_the_latest_period_and_folds_the_repeats(env, alice):
    add(env, alice, ("harbor.csv", monthly_losses()), label="Harbor Cafe")
    body = main_of(text(alice.get("/workspace")))
    assert "June revenue rose 19.7%, and your loss narrowed to $121." in body
    assert '<span class="ovx-period-main">June 2025</span>' in body and "compared with May 2025" in body
    grid = body.split('class="fx-grid', 1)[1].split("</section>", 1)[0]
    assert grid.count("<article") <= 3 and grid.count("A loss for the period") == 0
    first = re.search(r'<h3 id="fd-[^"]+">([^<]+)</h3>', grid).group(1)
    assert first == "A loss in 6 of 6 months"   # it touches June, so it leads a June summary
    assert "Net loss" in body and "loss narrowed by $1,779.00 vs May 2025" in body and "(in money" not in body
    every = body.split('id="all-findings-title"', 1)[1].split("</section>", 1)[0]
    assert every.count("A loss for the period") == 6   # every month is still there, under More detail


def test_every_finding_keeps_its_evidence_panel(env, alice):
    add(env, alice, ("harbor.csv", monthly_losses()))
    body = main_of(text(alice.get("/workspace")))
    openers = set(re.findall(r'data-dialog-open="(ev-[^"]+)"', body))
    assert openers and all(f'<dialog class="drawer" id="{o}"' in body for o in openers)
    assert len(re.findall(r'<dialog class="drawer" id="(ev-[^"]+)"', body)) == len(set(re.findall(r'<dialog class="drawer" id="(ev-[^"]+)"', body)))


# ---------------------------------------------------------------- a sales file with its own dates

SALES = ("date,item,amount,customer\n2024-01-05,Latte,4.50,Ann\n2024-01-09,Latte,4.50,Bo\n2024-02-03,Mocha,5.00,Ann\n"
         "2024-02-11,Latte,4.50,Cy\n2024-03-02,Mocha,5.00,Bo\n").encode()


def test_a_sales_total_is_never_a_fourth_tile_beside_a_months_revenue(env, alice):
    add(env, alice, ("harbor.csv", monthly_losses()), ("sales.csv", SALES))
    body = main_of(text(alice.get("/workspace")))
    tiles = body.split('class="metrics', 1)[1].split("</section>", 1)[0].split("ovx-note", 1)[0]
    assert tiles.count('class="metric"') == 3
    if "ovx-sales-line" in body:   # the sales file was read: its own line, with its own dates
        line = body.split('ovx-sales-line', 1)[1].split("</p>", 1)[0]
        assert "do not overlap" in line or "shown apart" in line


# ---------------------------------------------------------------- the follow-up

def test_the_follow_up_names_the_reports_it_reads_and_asks_about_the_findings(env, alice):
    add(env, alice, ("harbor.csv", monthly_losses()))
    html = text(alice.get("/workspace"))
    ask = main_of(html).split('id="ask-title"', 1)[1].split("</section>", 1)[0]
    assert "Profit and loss, Jan 2025 to Jun 2025" in ask and "never your files" in ask
    assert "Which costs made up the loss in June 2025?" in ask and 'data-sol-ask=' in ask
    report_id = re.search(r'/financials/reports/([A-Za-z0-9_-]+)', html).group(1)
    assert f'data-report="{report_id}"' in html   # Sol answers about the report this page shows


def test_a_question_from_the_overview_reaches_the_assistant_without_scripts(env, alice):
    page = text(alice.get("/work/chat?ask=Which+costs+made+up+the+loss+in+June+2025%3F"))
    assert "Which costs made up the loss in June 2025?</textarea>" in page


# ---------------------------------------------------------------- reports list

def test_document_periods_come_from_what_the_reader_saved():
    assert doc_period("receivables", {"analysis": {"as_of": "2026-09-30"}}) == "As of 30 Sep 2026"
    assert doc_period("cashflow", {"analysis": {"months": [{"period": "2024"}, {"period": "2025"}]}}) == "2024 to 2025"
    assert doc_period("stock", {"analysis": {"as_of": "2026-10-24"}}) == ""   # a stock count's date is the save date
    assert doc_period("payables", None) == ""


def test_the_reports_list_says_what_the_overview_uses_and_never_invents_a_missing_period(env, alice):
    add(env, alice, ("harbor.csv", monthly_losses()))
    page = main_of(text(alice.get("/financials")))
    assert "1 saved" in page and "1 used in the Overview" in page and "In Overview" in page
    assert "Not stated in the file" not in page
    assert 'aria-label="More actions for' in page and "data-confirm=" in page   # delete is still there, one step away


# ---------------------------------------------------------------- plans and the assistant's scope

def test_a_plan_with_every_task_done_is_never_shown_as_still_weighing_up(env):
    from gambit.web.plans_board import workflow
    plan = {"id": "p1", "status": "draft", "goal": "More repeat customers", "steps": "[]"}
    tasks = [{"id": f"t{i}", "status": "done", "due_date": "", "position": i, "checklist": []} for i in range(5)]
    with env.app.test_request_context():
        flow = workflow(plan, None, tasks)
    assert flow["current"] == "close" and flow["state"] == "Tasks done: outcome to review"
    assert "does not prove the goal was met" in flow["note"] and flow["action"]["label"] == "Mark it done"
    assert not next(s for s in flow["stages"] if s["key"] == "close")["done"]   # closing is the next step, not done


def test_the_assistant_says_how_many_saved_reports_it_reads(env, alice):
    add(env, alice, ("harbor.csv", monthly_losses()))
    time.sleep(1.1)   # saved times are to the second
    add(env, alice, ("harbor2.csv", monthly_losses().replace(b"1285.00", b"1286.00")))   # a later version, not the same file
    page = text(alice.get("/work/chat"))
    assert "1 of 2 reports" in page and "1 other saved report is not included" in page

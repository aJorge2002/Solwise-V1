"""The owner's two statements (2026-10-12) through the real routes: upload -> check (one question at a time, plain
words, technical details folded away) -> analyse -> "Your financial report is ready". Fictional figures."""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text

from gambit.web.check_view import plain_problems

OWNER = Path(__file__).parent / "fixtures" / "books" / "owner"


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def upload(env, client, name):
    r = client.post("/financials/upload", data={"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
                                                "file": (io.BytesIO((OWNER / name).read_bytes()), name)},
                    content_type="multipart/form-data")
    assert r.status_code == 302, text(r)[:300]
    return r.headers["Location"]


def visible(page: str) -> str:
    """The page without any folded-away <details> content."""
    return re.sub(r"<details.*?</details>", "", page, flags=re.S)


def answer(env, client, url, **fields):
    r = client.post(url + "/answers", data={"csrf": env.csrf(client), **fields})
    assert r.status_code == 302, text(r)[-400:]
    return text(client.get(url))


def test_the_clean_statement_asks_two_questions_one_at_a_time_and_reaches_the_report(env):
    alice = env.signed_in("alice@test.co")
    url = upload(env, alice, "clean_pl.csv")
    page = text(alice.get(url))
    assert "2 questions before Solwise saves this report" in page
    shown = visible(page)
    assert 'id="check-units"' in shown and "Are these calendar periods?" not in shown  # one question at a time
    assert "Which category is" not in page  # the 13 questions that caused the false mismatches are gone
    page = answer(env, alice, url, unit_scale="1")
    shown = visible(page)
    assert "Are these calendar periods?" in shown and "Usually:" in shown
    page = answer(env, alice, url, **{"ans:periods:calendar": "yes"})
    assert "Your statement is ready to analyse" in page
    done = alice.post(url + "/analyse", data={"csrf": env.csrf(alice)})
    assert done.status_code == 302 and "/financials/reports/" in done.headers["Location"]
    report = text(alice.get(done.headers["Location"]))
    assert ("Calculated, not audited" in report or "Partial: some figures missing" in report) and "$910,000.00" in report and "$1,060,000.00" in report


def test_the_messy_statement_is_cleaned_and_analysed_with_2025_limits_explained(env):
    alice = env.signed_in("alice@test.co")
    url = upload(env, alice, "messy_pl.csv")
    page = text(alice.get(url))
    assert "2 questions before Solwise saves this report" in page and "Which category is" not in page
    answer(env, alice, url, unit_scale="1")
    page = answer(env, alice, url, **{"ans:periods:fiscal_year_end": "12"})
    assert "Your statement is ready to analyse" in page
    lines = page.split('id="check-lines"', 1)[1]
    assert "add up exactly to the total" in lines and "an exact duplicate of the row above" in lines
    done = alice.post(url + "/analyse", data={"csrf": env.csrf(alice)})
    assert done.status_code == 302
    report = text(alice.get(done.headers["Location"]))
    assert ("Calculated, not audited" in report or "Partial: some figures missing" in report) and "$150,000.00" in report  # 2024 operating profit
    assert "Some figures are not available" in report  # FY25 Software / Apps is blank: never treated as zero


def test_a_genuine_mismatch_is_still_refused_and_explained_in_one_plain_sentence(env):
    alice = env.signed_in("alice@test.co")
    url = upload(env, alice, "clean_pl.csv")
    answer(env, alice, url, unit_scale="1")
    answer(env, alice, url, **{"ans:periods:calendar": "yes"})
    page = text(alice.get(url))
    key = re.search(r'name="cat:([^"]*products[^"]*)"', page).group(1)
    answer(env, alice, url, **{f"cat:{key}": "revenue"})  # the owner files a cost line as revenue
    refused = alice.post(url + "/analyse", data={"csrf": env.csrf(alice)})
    html = text(refused)
    assert refused.status_code == 422 and "We need to fix something first" in html
    status = html.split("check-status-title", 1)[1].split("</section>", 1)[0]
    assert "does not match the lines that make it up" in status and "more like this" in status
    assert not re.search(r"\([A-Z]{1,3}\d+\)", status)  # no cell references in the plain summary
    assert "An exact match is required" in html.split("Technical details", 1)[1]  # still available, folded away


def test_plain_problems_name_each_kind_once_and_strip_cell_references():
    class R:
        issues = ()
    issues = [{"error_code": "RECONCILIATION_MISMATCH",
               "explanation": f"The stated {w} is $1.00 but the detail lines give $2.00 (difference -$1.00). An exact "
                              "match is required."} for w in ("net revenue", "gross profit", "operating profit")]
    issues.append({"error_code": "OTHER", "explanation": "Something to check (B5)"})
    out = plain_problems(R(), issues)
    assert len(out) == 2 and "2 more like this" in out[0] and out[1] == "Something to check"


@pytest.mark.parametrize("path", ["/financials/upload", "/financials/upload?mode=demo"])
def test_the_monthly_coffee_table_reaches_a_report_with_one_tap(env, path):
    """The file that was rejected as UNRECOGNIZED_LAYOUT: signed-in and sample mode share the same importer."""
    alice = env.signed_in("alice@test.co")
    name = "coffee_monthly_pl.csv"
    r = alice.post(path, data={"csrf": env.csrf(alice), "return_to": "dashboard", "business_label": "",
                               "file": (io.BytesIO((OWNER / name).read_bytes()), name)}, content_type="multipart/form-data")
    assert r.status_code == 302 and "/financials/check/" in r.headers["Location"], text(r)[:400]
    url = r.headers["Location"]
    page = text(alice.get(url))
    assert "One question before Solwise saves this report<" in page and "UNRECOGNIZED_LAYOUT" not in page
    page = answer(env, alice, url, unit_scale="1")
    assert "Your statement is ready to analyse" in page
    done = alice.post(url + "/analyse", data={"csrf": env.csrf(alice)})
    assert done.status_code == 302, text(done)[-600:]
    report = text(alice.get(done.headers["Location"]))
    assert ("Calculated, not audited" in report or "Partial: some figures missing" in report) and "12 months, January to December 2025" in report
    assert "$68,750.00" in report and "$16,620.00" in report  # December revenue and net profit, no false mismatch


# ---------------------------------------------------------------- the owner's UK files: pounds, never converted


def upload_named(env, client, name):
    r = client.post("/financials/upload", data={"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
                                                "file": (io.BytesIO((OWNER / name).read_bytes()), name)},
                    content_type="multipart/form-data")
    assert r.status_code == 302, text(r)[:400]
    return r.headers["Location"]


def test_uk_management_accounts_reach_a_report_in_pounds(env):
    alice = env.signed_in("alice@test.co")
    url = upload_named(env, alice, "uk_mgmt_accounts.xlsx")
    page = text(alice.get(url))
    assert '<option value="GBP" selected>' in page  # "£ unless stated": pounds, read from the file
    answer(env, alice, url, unit_scale="1")
    page = answer(env, alice, url, **{"ans:category:amazon fees": "opex", "ans:category:misc": "opex"})
    assert "Your statement is ready to analyse" in page
    done = alice.post(url + "/analyse", data={"csrf": env.csrf(alice)})
    assert done.status_code == 302, text(done)[-600:]
    report = text(alice.get(done.headers["Location"]))
    assert "£" in report and "$" not in report.split('id="fin-kpi-title"', 1)[1].split("</section>", 1)[0]
    assert "£101,572.00" in report  # August gross profit, exactly as in the file


def test_uk_sales_orders_are_recognised_and_shown_in_pounds_once_the_owner_says_so(env):
    alice = env.signed_in("alice@test.co")
    url = upload_named(env, alice, "uk_sales_orders.xlsx")
    page = text(alice.get(url))
    assert "standard sales export" in page and '<option value="USD" selected>' in page  # no sign in the file: asked
    r = alice.post(url + "/answers", data={"csrf": env.csrf(alice), "currency": "GBP", "ans:date_order": "DMY",
                                           "ans:negatives": "yes", "ans:exact_copies": "once",
                                           "ans:two_digit_years": "yes"})  # 7 repeated rows (2026-10-15); 27-Feb-26 dates (2026-10-16)
    assert r.status_code == 302, text(r)[-500:]
    assert '<option value="GBP" selected>' in text(alice.get(url))
    done = alice.post(url + "/analyse", data={"csrf": env.csrf(alice)})
    assert done.status_code == 302 and "/sales/" in done.headers["Location"], text(done)[-500:]
    overview = text(alice.get(done.headers["Location"]))
    assert "Net sales" in overview and "£" in overview and "$" not in overview.split("<main", 1)[1].split("Your data", 1)[0]

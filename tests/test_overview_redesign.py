"""2026-10-20 post-login redesign: one starting point, one Add reports panel (return_to=overview), the "Just added" list, a
question that saves the report when it is answered, findings with an evidence panel, and the newest reports by default."""

from __future__ import annotations

import io
import re
import time
from pathlib import Path

import pytest
from insights_support import DECLINING, STEADY
from test_financial_upload_web import FinEnv, text
from test_upload_check_web import Clock

from gambit.insights.overview_findings import _plain
from gambit.web import upload_summary
from gambit.web.held_uploads import HeldUploads

LARKSPUR = (Path(__file__).parents[1] / "samples" / "live_test" / "01_PnL_Larkspur_FY2024-FY2025.csv").read_bytes()  # asks the fiscal year end


@pytest.fixture
def env(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})   # the live default: Solwise saves a file that checks out
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def add(env, client, *files, label=""):
    form = {"csrf": env.csrf(client), "return_to": "overview", "business_label": label,
            "file": [(io.BytesIO(data), name) for name, data in files]}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def just_added(html: str) -> str:
    return html.split('id="just-added"', 1)[1].split("</section>", 1)[0]


# ---------------------------------------------------------------- first visit

def test_a_first_visit_has_one_starting_point_and_no_empty_figures(env, alice):
    body = main_of(text(alice.get("/workspace")))
    assert "See what your numbers are telling you" in body and "Drop your reports here" in body
    form = body.split('action="/financials/upload"', 1)[1].split("</form>", 1)[0]
    assert 'name="return_to" value="overview"' in form and 'type="file"' in form and "multiple" in form
    assert "CSV, Excel (.xlsx) or a PDF with selectable text" in form   # the formats the readers really take
    assert "metric-value" not in body and "ovx-chart" not in body and "chart-bars" not in body   # no empty figures or charts
    assert "No setup and no questionnaire" not in body   # 2026-11-17: less text; the drop zone is the direction


def test_the_add_reports_dialog_is_on_every_signed_in_page_except_the_first_visit(env, alice):
    assert 'id="add-reports"' in text(alice.get("/workspace"))           # the inline panel, not a dialog
    assert '<dialog class="drawer drawer-upload" id="add-reports"' not in text(alice.get("/workspace"))
    assert '<dialog class="drawer drawer-upload" id="add-reports"' in text(alice.get("/financials"))
    assert 'data-dialog-open="add-reports"' in text(alice.get("/financials"))


def test_the_navigation_is_overview_and_reports_with_one_add_action(env, alice):
    nav = text(alice.get("/financials")).split('class="ui-side ui-frame"', 1)[1].split("</nav>", 1)[0]
    labels = re.findall(r'<a class="ui-side-link"[^>]*>.*?<span>([^<]+)</span>', nav)
    # 2026-11-27 one shell: the agency frame's sidebar and order; every main task still one click away
    assert labels == ["Your results", "Reports", "Explore", "Assistant", "Plans", "Tasks", "Calendar", "Leads",
                      "Business profile", "Résumé", "Help", "Account"]   # 2026-12-19: Business profile and Résumé beside Leads


# ---------------------------------------------------------------- upload, just added, partial failure

def test_a_saved_report_comes_back_to_the_overview_with_its_type_and_period(env, alice):
    response = add(env, alice, ("pl.csv", DECLINING), label="Harbor Cafe")
    assert response.status_code == 302 and response.headers["Location"].endswith("/workspace#just-added")
    body = main_of(text(alice.get("/workspace")))
    rows = just_added(body)
    assert "pl.csv" in rows and "Profit and loss" in rows and "2023 to 2024" in rows and "Ready" in rows
    assert "<h1>Harbor Cafe</h1>" in body and "Last upload" not in body   # 2026-11-17: the upload date is on Reports, not repeated here


def test_one_refused_file_does_not_stop_the_others_and_the_coverage_gap_is_said(env, alice):
    response = add(env, alice, ("pl.csv", DECLINING), ("notes.csv", b"hello\nthis is not a report\n"))
    assert response.headers["Location"].endswith("/workspace#just-added")
    rows = just_added(text(alice.get("/workspace")))
    assert rows.count("Ready") == 1 and "Not accepted" in rows and "notes.csv" in rows
    assert "1 of 2 files are saved and used below" in rows and "Add a different file" in rows


def test_hiding_the_list_keeps_every_report(env, alice):
    add(env, alice, ("pl.csv", DECLINING))
    assert 'id="just-added"' in text(alice.get("/workspace"))
    r = alice.post("/workspace/just-added/dismiss", data={"csrf": env.csrf(alice)})
    assert r.status_code == 302
    assert 'id="just-added"' not in text(alice.get("/workspace")) and "/financials/reports/" in text(alice.get("/financials"))


def test_the_summary_expires_and_belongs_to_one_owner():
    session = {}
    upload_summary.remember(session, "a", saved=[{"name": "x" * 500, "url": "/r/1"}], clock=lambda: 1000)
    assert len(session[upload_summary.KEY]["saved"][0]["name"]) == upload_summary.MAX_NAME
    assert upload_summary.current(session, "b", clock=lambda: 1001) is None
    assert upload_summary.current(session, "a", clock=lambda: 1000 + upload_summary.SUMMARY_SECONDS) is not None
    assert upload_summary.current(session, "a", clock=lambda: 1001 + upload_summary.SUMMARY_SECONDS) is None


# ---------------------------------------------------------------- a question that changes the result

def test_answering_the_question_saves_the_report_and_returns_to_the_overview(env, alice):
    first = add(env, alice, ("larkspur.csv", LARKSPUR))
    check = first.headers["Location"]
    assert "/financials/check/" in check   # one file that needs an answer goes straight to its question
    page = text(alice.get(check))
    assert "One question before Solwise saves this report" in page and "Save and continue" in page
    assert "Step 2 of 3" not in page
    start = main_of(text(alice.get("/workspace")))   # nothing saved yet: the first-visit screen, with the file waiting
    assert "See what your numbers are telling you" in start and "is waiting for you" in start and check in start
    name, value = re.search(r'name="(ans:[^"]+)" value="([^"]+)"', page).groups()
    saved = alice.post(check + "/answers", data={"csrf": env.csrf(alice), name: value})
    assert saved.status_code == 302 and saved.headers["Location"].endswith("/workspace#just-added")
    rows = just_added(text(alice.get("/workspace")))
    assert "Ready" in rows and "2024 to 2025" in rows and "Needs your attention" not in rows


def test_the_older_upload_flow_still_asks_then_analyses(env, alice):
    form = {"csrf": env.csrf(alice), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(LARKSPUR), "l.csv")}
    check = alice.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    page = text(alice.get(check))
    name, value = re.search(r'name="(ans:[^"]+)" value="([^"]+)"', page).groups()
    assert "Save answers" in page
    back = alice.post(check + "/answers", data={"csrf": env.csrf(alice), name: value})
    assert back.headers["Location"].split("?")[0] == check   # unchanged: the answers return to the check page


# ---------------------------------------------------------------- findings and evidence

def test_a_finding_says_what_changed_why_it_matters_and_what_to_check_with_evidence_one_click_away(env, alice):
    add(env, alice, ("pl.csv", DECLINING))
    body = main_of(text(alice.get("/workspace")))
    findings = body.split('id="findings-title"', 1)[1].split('class="ovx-lower', 1)[0]
    assert "Net revenue fell" in findings and "Why it matters" in findings and "Next step" in findings
    assert "Not shown by the numbers" not in findings   # 2026-10-24: the caution lives in the evidence panel
    opener = re.search(r'data-dialog-open="(ev-pl-[^"]+)"', findings).group(1)
    drawer = body.split(f'id="{opener}"', 1)[1].split("</dialog>", 1)[0]
    assert "How it is calculated" in drawer and "Where it is in your file" in drawer and "What this does not tell you" in drawer
    assert re.search(r'class="ev-where">(row \d+|cell [A-Z]+\d+)', drawer)   # the owner's own place, never invented
    assert "Profit is not the same as cash in the bank." in drawer and "erified" not in drawer


def test_the_newest_profit_and_loss_is_the_default(env, alice):
    add(env, alice, ("a.csv", DECLINING), label="First Business")
    time.sleep(1.1)   # saved times are to the second; within one second the store cannot say which is newer
    add(env, alice, ("b.csv", STEADY), label="Second Business")
    assert "<h1>Second Business</h1>" in text(alice.get("/workspace"))


def test_engine_wording_reaches_the_owner_in_plain_words():
    words = {"2025-03-01 to 2025-03-31": "March 2025", "2025": "2025"}
    assert _plain("Wages (opex) rose between 2025-03-01 to 2025-03-31 and now", words) == "Wages rose between March 2025 and now"

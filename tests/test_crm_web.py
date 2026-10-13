"""Pipeline and targets files end to end: upload, check, the second check, save, report, privacy. Neither is ever treated as sales."""
import io
import json
import re
import sqlite3

import pytest
from crm_support import ACCELERATORS, PIPELINE_CSV, TARGETS_CSV, TARGETS_HEADER, TARGETS_ROWS
from test_financial_upload_web import FinEnv, text
from test_review_web import ON, Reviewer
from xlsx_support import make_xlsx


def targets_book():
    rows = [TARGETS_HEADER.split(","), *[r.split(",") for r in TARGETS_ROWS]]
    return make_xlsx({"FY26 Targets": [["SALES TEAM TARGETS FY2026 - CONFIDENTIAL"], [], *rows], "Accelerators": ACCELERATORS})


def start(env, client, data, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "Harbor", "unit_scale": "1", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def post(env, client, path, **fields):
    return client.post(path, data={"csrf": env.csrf(client), **fields})


def make(tmp_path, reviewer=None, **extra):
    return FinEnv(tmp_path, model=reviewer or Reviewer(), extra_env=extra)


def test_a_pipeline_export_is_read_as_a_pipeline_not_refused_and_not_treated_as_sales(tmp_path):
    env = make(tmp_path, GROQ_API_KEY="")
    client = env.signed_in("alice@test.co")
    check = start(env, client, PIPELINE_CSV, "hubspot_deals.csv")
    assert "/financials/check/" in check
    page = text(client.get(check))
    assert "Check your sales pipeline file" in page and "never adds it to them" in page.replace("\n", " ") or "never adds it" in page
    assert "Contact Email" in page and "25k" in page and "P. Nair" in page                  # what was left unread and what was interpreted
    assert "Looks right, save the report" in page


def test_the_saved_pipeline_report_shows_stated_figures_a_funnel_owners_and_data_quality(tmp_path):
    env = make(tmp_path, GROQ_API_KEY="")
    client = env.signed_in("alice@test.co")
    check = start(env, client, PIPELINE_CSV, "deals.csv")
    post(env, client, check + "/answers", **{"ans:date_order": "DMY"})
    saved = post(env, client, check + "/analyse")
    assert saved.status_code == 302 and "/financials/documents/" in saved.headers["Location"]
    page = text(client.get(saved.headers["Location"]))
    for expected in ("Sales pipeline", "Deals in the file", "Open pipeline (stated amounts)", "2 open deals have no amount", "Win rate (by count)", "60%",
                     "an expectation", "Deals by stage", "By owner", "Priya Nair", "Data quality in your export"):
        assert expected in page
    assert "USD 35,000.00" in page                                       # won: 25k + 0 + 10,000
    assert "Sales and profit are not changed" not in page


def test_a_targets_workbook_reads_both_sheets_flags_what_is_off_and_never_stores_notes(tmp_path):
    env = make(tmp_path, GROQ_API_KEY="")
    client = env.signed_in("alice@test.co")
    check = start(env, client, targets_book(), "FY26 Targets.xlsx")
    page = text(client.get(check))
    assert "Check your sales targets and commission file" in page and "Notes and start date" in page
    saved = post(env, client, check + "/analyse")
    report_url = saved.headers["Location"]
    page = text(client.get(report_url))
    for expected in ("Each rep against target", "Alex Reed", "Blair Cox", "Casey Dunn", "The sheet's team total row, checked", "Accelerator table as read",
                     "pending approval, not applied", "Commission stated"):
        assert expected in page
    assert "SECRET-HR-NOTE" not in page and "on PIP" not in page
    db = (tmp_path / "documents.db")
    stored = next((p for p in tmp_path.rglob("documents.db")), db)
    raw = stored.read_bytes() if stored.exists() else b""
    assert b"SECRET-HR-NOTE" not in raw and b"HR to confirm" not in raw and b"10 October 2023" not in raw


def test_the_second_check_sees_rep_numbers_never_names_or_notes_and_never_company_or_owner_names(tmp_path):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer, **ON)
    client = env.signed_in("alice@test.co")
    t_check = start(env, client, targets_book(), "FY26 Targets.xlsx")
    assert "Second check" in client.get(t_check).get_data(as_text=True)
    post(env, client, t_check + "/review", ai_consent="1")
    sent = reviewer.calls[0]
    assert "[Rep 1]" in sent and "Alex" not in sent and "Blair" not in sent and "Casey" not in sent
    assert "SECRET-HR-NOTE" not in sent and "PIP" not in sent and "10 October 2023" not in sent and "HR to confirm" not in sent
    p_check = start(env, client, PIPELINE_CSV, "deals.csv")
    post(env, client, p_check + "/review", ai_consent="1")
    sent = reviewer.calls[1]
    for private in ("Acme", "Borealis", "Cobalt", "buyer@acme.example", "Priya", "Tom Ashby", "Sam Smith"):
        assert private not in sent
    assert "[deal]" in sent and "[company]" in sent and "[owner]" in sent


def test_both_need_the_second_check_before_saving_and_save_with_both_checks_named(tmp_path):
    env = make(tmp_path, Reviewer(), **ON)
    client = env.signed_in("alice@test.co")
    for data, name in ((PIPELINE_CSV, "deals.csv"), (targets_book(), "t.xlsx")):
        check = start(env, client, data, name)
        assert post(env, client, check + "/analyse").status_code == 400
        post(env, client, check + "/review", ai_consent="1")
        done = post(env, client, check + "/analyse")
        assert done.status_code == 302 and "Checked by Python and by AI; no concerns." in text(client.get(done.headers["Location"]))


def test_reports_are_private_deletable_and_listed_on_the_dashboard_and_the_six_areas_page(tmp_path):
    env = make(tmp_path, GROQ_API_KEY="")
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    urls = [post(env, alice, start(env, alice, d, n) + "/analyse").headers["Location"] for d, n in ((PIPELINE_CSV, "deals.csv"), (targets_book(), "t.xlsx"))]
    assert all(bob.get(u).status_code == 404 for u in urls) and post(env, bob, urls[0] + "/delete").status_code == 404
    home = text(alice.get("/workspace"))
    assert all(u in home for u in urls) and "Sales pipeline" in home and "Targets and commission" in home
    areas = text(alice.get("/areas"))
    assert "Your sales team and pipeline" in areas and "never added to them" in areas and "Team attainment" in areas
    assert post(env, alice, urls[0] + "/delete").status_code == 302 and alice.get(urls[0]).status_code == 404


def test_a_batch_can_mix_the_new_types_with_the_old_ones(tmp_path):
    env = make(tmp_path, GROQ_API_KEY="")
    client = env.signed_in("alice@test.co")
    data = {"csrf": env.csrf(client), "return_to": "dashboard", "unit_scale": "1",
            "file": [(io.BytesIO(PIPELINE_CSV), "deals.csv"), (io.BytesIO(targets_book()), "t.xlsx"), (io.BytesIO(b"Date,Item,Qty,Net Sales\n2024-01-05,Latte,2,9.00\n"), "s.csv")]}
    batch = client.post("/financials/upload", data=data, content_type="multipart/form-data").headers["Location"]
    page = text(client.get(batch))
    assert "3 files" in page and "Sales pipeline" in page and "Targets and commission" in page and "Sales" in page


def test_a_pipeline_without_an_amount_column_is_still_refused_with_the_plain_explanation(tmp_path):
    env = make(tmp_path, GROQ_API_KEY="")
    client = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "unit_scale": "1",
            "file": (io.BytesIO(b"Deal Name,Deal Stage,Close Date,Probability\nx,open,2026-01-01,50%\n"), "d.csv")}
    refused = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert refused.status_code in (400, 422) and "What you can do" in text(refused)


def test_group_and_team_totals_are_context_the_ai_cannot_cite_because_it_sees_only_some_rows(tmp_path):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer, **ON)
    client = env.signed_in("alice@test.co")
    post(env, client, start(env, client, PIPELINE_CSV, "deals.csv") + "/review", ai_consent="1")
    post(env, client, start(env, client, targets_book(), "FY26 Targets.xlsx") + "/review", ai_consent="1")
    for prompt in reviewer.calls:
        view = json.loads(prompt)
        assert not [f["id"] for f in view["figures"] if f["id"].startswith(("G_", "T_"))]
    assert json.loads(reviewer.calls[0])["counts"]["group_totals_python_computed_over_all_deals"]
    assert json.loads(reviewer.calls[1])["counts"]["team_totals_python_adds_the_reps"]

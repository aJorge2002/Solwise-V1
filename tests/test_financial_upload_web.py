"""The private financial-analysis workflow in the web app: upload -> validate -> deterministic analysis ->
optional AI explanation -> dashboard -> saved history -> deletion.

MOCKED: fake Supabase, fake Groq, synthetic statements, real sockets blocked. Nothing here sends data to
a provider or spends money."""

from __future__ import annotations

import io
import logging
import re
import socket
import sqlite3
from pathlib import Path

import pytest
from insights_support import DECLINING, NO_COGS, FakeInsightModel, grounded_reply, statement
from test_auth import AUTH_ENV, FakeAuthClient

from gambit.books.demo import SAMPLE_CSV
from gambit.books.report import analyze_csv
from gambit.research.groq import GroqError
from gambit.web import financials
from gambit.web.app import create_app

SAMPLE = SAMPLE_CSV.read_bytes()


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class FinEnv:
    def __init__(self, tmp_path, *, model=None, extra_env=None, accounts=True, site_fetcher=None):
        self.tmp_path = tmp_path
        self.site_fetcher = site_fetcher
        self.model = model or FakeInsightModel(grounded_reply)
        self.extra_env = {"GAMBIT_AUTO_SAVE": "off", **(extra_env or {})}
        self.accounts = accounts
        self.build()

    def build(self):
        holder: dict = {}

        def auth_factory(cfg):
            holder.setdefault("client", FakeAuthClient(cfg))
            return holder["client"]

        self.holder = holder
        self.app = create_app(
            db_path=str(self.tmp_path / "live.db"), demo_db_path=str(self.tmp_path / "demo.db"),
            books_db_path=str(self.tmp_path / "books.db"), ai_db_path=str(self.tmp_path / "ai.db"),
            auth_client_factory=auth_factory, client_factory=lambda key: self.model,
            environ={**(AUTH_ENV if self.accounts else {}), "GROQ_API_KEY": "gsk_FAKE_TEST_KEY", **self.extra_env},
            **({"site_fetcher_factory": self.site_fetcher} if self.site_fetcher else {}),
        )
        self.app.testing = True

    def restart(self):
        self.build()

    def signed_in(self, email):
        client = self.app.test_client()
        client.get("/login")
        with client.session_transaction() as sess:
            csrf = sess["csrf"]
        client.post("/signup", data={"csrf": csrf, "email": email, "password": "longenough"})
        self.holder["client"].confirm(email)
        client.post("/login", data={"csrf": csrf, "email": email, "password": "longenough"})
        return client

    @staticmethod
    def csrf(client):
        client.get("/financials")
        with client.session_transaction() as sess:
            return sess["csrf"]

    def upload(self, client, data=SAMPLE, *, name="pnl.csv", consent=False, label="Fictional Co", csrf=True, units="1", **kwargs):
        # ``units`` is the owner's explicit unit choice (the form has no default); pass None to omit it.
        form = {"csrf": self.csrf(client) if csrf else "", "business_label": label, "file": (io.BytesIO(data), name)}
        if units is not None:
            form["unit_scale"] = units
        response = client.post("/financials/upload", data=form, content_type="multipart/form-data", **kwargs)
        return finish_upload(client, response, form["csrf"], consent=consent)

    def report_id(self, response):
        assert response.status_code == 302, response.get_data(as_text=True)[:300]
        return re.fullmatch(r"/financials/reports/([A-Za-z0-9_-]+)", response.headers["Location"].split("?")[0]).group(1)

    def ledger_rows(self):
        with sqlite3.connect(self.tmp_path / "ai.db") as conn:
            return conn.execute("SELECT owner_id, status, cost_micro, credits_charged FROM ai_usage").fetchall()


def text(response):
    return response.get_data(as_text=True)


_CHECK_PATH = re.compile(r"/financials/check/[A-Za-z0-9_-]{16,32}")


def finish_upload(client, response, csrf, *, consent=False, answers=None):
    """M5.2: an accepted upload is held and checked before anything is saved. Carry it through the check page to
    "Looks right, analyse" (with ``answers`` saved first, and the AI box ticked when ``consent``), so a test reads the
    outcome the old one-step upload gave: a redirect to the report, or the page that explains why not. A refused
    upload (no redirect to a check) is returned unchanged."""
    location = response.headers.get("Location", "").split("?")[0] if response.status_code == 302 else ""
    if not _CHECK_PATH.fullmatch(location):
        return response
    if answers:
        client.post(location + "/answers", data={"csrf": csrf, **answers})
    form = {"csrf": csrf}
    if consent:
        form["ai_consent"] = "1"
    return client.post(location + "/analyse", data=form)


# ---------------------------------------------------------------- access control


@pytest.mark.parametrize("method, path", [
    ("get", "/financials"), ("get", "/financials/template.csv"), ("get", "/financials/reports/rep_x"),
    ("post", "/financials/upload"), ("post", "/financials/reports/rep_x/explain"), ("post", "/financials/reports/rep_x/delete"),
])
def test_signed_out_visitors_are_sent_to_sign_in_and_nothing_runs(tmp_path, method, path):
    env = FinEnv(tmp_path)
    response = getattr(env.app.test_client(), method)(path, data={"file": (io.BytesIO(SAMPLE), "x.csv")})
    assert response.status_code == 302 and "/login" in response.headers["Location"]
    assert env.model.calls == [] and not (tmp_path / "books.db").exists() and not (tmp_path / "ai.db").exists()


def test_without_accounts_the_financial_pages_do_not_exist(tmp_path):
    env = FinEnv(tmp_path, accounts=False)
    client = env.app.test_client()
    assert client.get("/financials").status_code == 404
    assert client.post("/financials/upload", data={"file": (io.BytesIO(SAMPLE), "x.csv")}).status_code == 404
    assert not (tmp_path / "books.db").exists()


def test_the_pages_are_private_never_cached_and_linked_from_the_workspace(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    for path in ("/financials", "/financials/template.csv"):
        response = client.get(path)
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert 'href="/financials"' in text(client.get("/workspace"))


def test_uploads_need_a_valid_csrf_token_and_the_same_origin(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    assert env.upload(client, csrf=False).status_code == 403
    token = env.csrf(client)
    forged = client.post("/financials/upload", data={"csrf": token, "file": (io.BytesIO(SAMPLE), "x.csv")},
                         content_type="multipart/form-data", headers={"Origin": "https://evil.test"})
    assert forged.status_code == 403
    cross_site = client.post("/financials/upload", data={"csrf": token, "file": (io.BytesIO(SAMPLE), "x.csv")},
                             content_type="multipart/form-data", headers={"Sec-Fetch-Site": "cross-site"})
    assert cross_site.status_code == 403
    assert env.ledger_rows() == [] and env.model.calls == []


# ---------------------------------------------------------------- the upload page


def test_the_page_states_supported_files_limits_consent_and_offers_a_template(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    html = text(client.get("/workspace"))  # the upload form is on Home
    for expected in ("Report files (CSV, Excel or PDF)", "a profit and loss up to 5 MB", "a sales export up to 20 MB", "Square",
                     "Profit and loss template (CSV)",   # 2026-10-20: the Add reports panel
                     "held for up to 15 minutes while you check it, then deleted", 'name="csrf"', 'type="file"'):
        assert expected in html, expected
    # M5.2: the AI choice is made at "Looks right, analyse", on the check page
    form = {"csrf": env.csrf(client), "business_label": "", "file": (io.BytesIO(SAMPLE), "pnl.csv")}
    check = client.get(client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"])
    html = text(check)
    assert "Send the calculated results to Groq" in html and "Your uploaded file is never sent to the AI." in html
    consent = re.search(r'<input[^>]*name="ai_consent"[^>]*>', html).group(0)
    assert "checked" not in consent and "required" not in consent  # explicit, opt-in, and the analysis works without it


def test_the_template_is_a_valid_statement_the_engine_calculates_in_full():
    analysis = analyze_csv(financials.TEMPLATE_CSV.encode("utf-8"))
    assert analysis.result_status.value in ("complete", "partial")
    from gambit.books.report import build_report
    from gambit.insights.viewmodel import build_dashboard
    dashboard = build_dashboard(build_report(analysis), [])
    assert dashboard["kpis"] and all(card["available"] for card in dashboard["kpis"])


# ---------------------------------------------------------------- the happy path


def test_a_valid_statement_is_analyzed_saved_and_shown_without_any_ai_unless_requested(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    response = env.upload(client)
    report_id = env.report_id(response)
    html = text(client.get(f"/financials/reports/{report_id}"))
    for expected in ("Fictional Co", "$109,500.00", "$75,500.00", "$34,000.00", "$27,500.00", "25.11%", "+15.26% vs 2023",
                     "Calculated from the file you supplied", "not audited", "Generate AI explanation", "Delete report and analysis"):
        assert expected in html, expected
    assert env.model.calls == [] and env.ledger_rows() == []  # no AI, no cost, without consent
    assert 'name="ai_consent"' in html  # the explanation can be requested later, with consent


def test_the_dashboard_shows_charts_a_table_alternative_findings_evidence_and_formulas(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    html = text(client.get(f"/financials/reports/{env.report_id(env.upload(client, DECLINING))}"))
    assert "<svg" in html and 'role="img"' in html and "Net revenue" in html
    assert "Flagged by a Solwise rule" in html   # 2026-11-17: said once, in the limits, not as a tag too
    assert "Net revenue fell 10.00%" in html
    # evidence rows (V1 2A: named in the owner's terms; this file has no recorded cell, so the row is labelled plainly)
    assert "of the file Solwise made from yours" in html and "csv:row" not in html and "Payroll" in html
    assert "Hypothesis to check" in html  # the engine's own hypothesis is labelled as one
    assert "not an accounting standard" in html  # the rule behind a pattern is disclosed
    assert "Materials" in html and "(cogs)" not in html and "$45,000.00" in html  # the expense chart, in the owner's words
    assert "View the chart as a table" in html


def test_a_consenting_upload_adds_an_ai_explanation_tied_to_the_calculations_and_records_its_cost(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(client, DECLINING, consent=True))
    html = text(client.get(f"/financials/reports/{report_id}"))
    assert len(env.model.calls) == 1
    for expected in ("AI explanation", "AI-generated", "Net revenue went from $100,000.00 to $90,000.00.", "Hypothesis to check",
                     "Based on:", "Net revenue (2023)"):
        assert expected in html, expected
    assert "Generate AI explanation" not in html  # already done
    rows = env.ledger_rows()
    assert len(rows) == 1 and rows[0][0] == "id-alice@test.co" and rows[0][1] == "settled" and rows[0][2] > 0 and rows[0][3] == 1
    assert "1 of 20" in html  # the user's allowance


def test_what_is_sent_to_the_provider_is_the_calculated_results_not_the_file(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    data = statement((2023, "100000.00", "40000.00", {"CANARY-ACCT-7781": "20000.00"}), (2024, "90000.00", "45000.00", {"CANARY-ACCT-7781": "30000.00"}))
    env.upload(client, data, consent=True, label="Secret Business Name")
    prompt = env.model.calls[0]["prompt"]
    assert "Secret Business Name" not in prompt and "csv:row" not in prompt and "pnl.csv" not in prompt
    assert "L0000" not in prompt and "sha256" not in prompt
    assert "CANARY-ACCT-7781" in prompt  # the expense-group name is disclosed on the page's consent text


def test_the_same_file_uploaded_again_shows_the_saved_report_and_is_not_charged_twice(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    first = env.report_id(env.upload(client, DECLINING, consent=True))
    second = env.report_id(env.upload(client, DECLINING, consent=True))
    assert first == second and len(env.model.calls) == 1 and len(env.ledger_rows()) == 1
    history = text(client.get("/financials"))
    assert history.count(f'href="/financials/reports/{first}"') == 1   # listed once (its Delete form posts to .../delete)


def test_an_ai_explanation_can_be_requested_later_with_consent_only(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(client, DECLINING))
    token = env.csrf(client)
    refused = client.post(f"/financials/reports/{report_id}/explain", data={"csrf": token})
    assert refused.status_code == 400 and env.model.calls == []  # no consent, no request
    allowed = client.post(f"/financials/reports/{report_id}/explain", data={"csrf": token, "ai_consent": "1"})
    assert allowed.status_code == 302 and len(env.model.calls) == 1
    assert "AI-generated" in text(client.get(f"/financials/reports/{report_id}"))
    client.post(f"/financials/reports/{report_id}/explain", data={"csrf": token, "ai_consent": "1"})
    assert len(env.model.calls) == 1  # served from the saved explanation


# ---------------------------------------------------------------- incomplete and invalid data


def test_missing_data_is_explained_and_never_shown_as_zero(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    html = text(client.get(f"/financials/reports/{env.report_id(env.upload(client, NO_COGS))}"))
    assert "Missing information" in html and "cost of goods sold" in html.lower()
    assert "Not available" in html
    gross = re.search(r"Gross margin.*?</div>", html, re.S).group(0)
    assert "$0.00" not in gross and "0.00%" not in gross


@pytest.mark.parametrize("name, data, expected", [
    ("book.xlsx", b"PK\x03\x04" + b"\x00" * 50, "This Excel file could not be read"),
    ("renamed.csv", b"PK\x03\x04" + b"\x00" * 50, "This Excel file could not be read"),   # right name, wrong content
    ("old.xls", b"\xd0\xcf\x11\xe0" + b"\x00" * 50, "Older Excel files (.xls) are not supported"),
    ("scan.pdf", b"%PDF-1.7\n", "That PDF could not be read"),
    ("fake.csv", b"%PDF-1.7\n", "That PDF could not be read"),
    ("bin.csv", b"period_start\x00\x01\x02\xff" * 20, "does not look like a text CSV"),
    ("notes.json", b"period_start,period_end\n", "Solwise reads .csv, .tsv and Excel (.xlsx) files"),
    ("empty.csv", b"", "The file is empty"),
])
def test_unsupported_files_are_refused_with_a_clear_reason_and_nothing_is_saved(tmp_path, name, data, expected):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    response = env.upload(client, data, name=name, consent=True)
    assert response.status_code == 400 and expected in text(response)
    assert env.model.calls == [] and env.ledger_rows() == []
    assert 'action="/financials/upload"' in text(response)  # the form is offered again (2026-10-20: "Add reports")


def test_a_statement_the_engine_cannot_use_lists_the_problems_and_saves_nothing(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    # A native-format file with an unambiguous category: the importer passes it through (M3.2A), and the
    # engine is the one that rejects the bad amount. The owner still sees the problems and nothing is saved.
    bad = b"period_start,period_end,account,category,amount,currency,unit_scale\n2024-01-01,2024-12-31,CANARY-ACCT-7781,Revenue,12abc,USD,1\n"
    response = env.upload(client, bad, consent=True)
    html = text(response)
    assert response.status_code == 422 and "This file could not be analyzed" in html and "Nothing was saved" in html
    assert "INVALID_AMOUNT" in html or "amount" in html.lower()
    problems = html.split('id="check-problems-title"', 1)[1].split("</section>", 1)[0]
    assert "CANARY-ACCT-7781" not in problems  # explanations never quote the file (the owner's own preview may show it)
    assert env.model.calls == [] and "<title>Check your data" in html  # M5.2: explained on the check page, file still held
    assert sqlite3.connect(tmp_path / "books.db").execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0


def test_a_file_over_the_limit_is_refused_before_it_is_analyzed(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    token = env.csrf(client)
    header = b"period_start,period_end,account,category,amount,currency,unit_scale\n"
    # just over the 5 MB file limit: the upload check explains it
    slightly = client.post("/financials/upload", data={"csrf": token, "file": (io.BytesIO(header + b"x" * financials.UPLOAD_LIMIT), "big.csv")},
                           content_type="multipart/form-data")
    assert slightly.status_code == 400 and "larger than 5 MB" in text(slightly)
    # far over: the request itself is cut off by MAX_CONTENT_LENGTH before the file is even read
    far = client.post("/financials/upload", data={"csrf": token, "file": (io.BytesIO(b"x" * (financials.REQUEST_LIMIT + 1024)), "huge.csv")},
                      content_type="multipart/form-data")
    assert far.status_code == 413 and "larger than 5 MB" in text(far)
    assert env.model.calls == [] and env.ledger_rows() == []


def test_no_file_chosen_is_a_clear_error(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    response = client.post("/financials/upload", data={"csrf": env.csrf(client)}, content_type="multipart/form-data")
    assert response.status_code == 400 and "Choose a CSV, Excel or PDF file" in text(response)


def test_an_account_cannot_keep_unlimited_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(financials, "MAX_REPORTS_PER_USER", 1)
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    env.report_id(env.upload(client, DECLINING))
    response = env.upload(client, SAMPLE)
    assert response.status_code == 400 and "limit of 1 saved analyses" in text(response)


def test_names_from_the_file_are_escaped_not_interpreted(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    data = statement((2023, "100000.00", "40000.00", {"<script>alert(1)</script>": "20000.00"}),
                     (2024, "90000.00", "45000.00", {"<script>alert(1)</script>": "30000.00"}))
    html = text(client.get(f"/financials/reports/{env.report_id(env.upload(client, data, label='<b>x</b>'))}"))
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<b>x</b>" not in html


# ---------------------------------------------------------------- isolation


def test_another_account_cannot_open_explain_delete_or_see_a_report(tmp_path):
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING, consent=True, label="Alice Private Co"))
    token = env.csrf(bob)
    assert bob.get(f"/financials/reports/{report_id}").status_code == 404
    assert bob.post(f"/financials/reports/{report_id}/explain", data={"csrf": token, "ai_consent": "1"}).status_code == 404
    assert bob.post(f"/financials/reports/{report_id}/delete", data={"csrf": token, "scope": "all"}).status_code == 404
    assert "Alice Private Co" not in text(bob.get("/financials")) and report_id not in text(bob.get("/financials"))
    assert alice.get(f"/financials/reports/{report_id}").status_code == 200  # untouched
    assert len(env.model.calls) == 1  # Bob's attempts triggered nothing


def test_the_same_statement_uploaded_by_two_accounts_stays_separate_and_each_pays_for_its_own(tmp_path):
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    a = env.report_id(env.upload(alice, DECLINING, consent=True))
    b = env.report_id(env.upload(bob, DECLINING, consent=True))
    assert a != b and len(env.model.calls) == 2
    assert sorted(row[0] for row in env.ledger_rows()) == ["id-alice@test.co", "id-bob@test.co"]


# ---------------------------------------------------------------- cost limits and failures


def test_an_exhausted_ai_budget_still_delivers_the_deterministic_analysis(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AI_USER_DAILY_USD": "0.000001"})
    client = env.signed_in("alice@test.co")
    html = text(client.get(f"/financials/reports/{env.report_id(env.upload(client, DECLINING, consent=True))}"))
    assert "limit for AI explanations" in html and "$90,000.00" in html and "Net revenue fell 10.00%" in html
    assert env.model.calls == [] and env.ledger_rows() == []


def test_the_application_wide_budget_stops_ai_for_everyone(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AI_APP_DAILY_USD": "0.000001"})
    client = env.signed_in("alice@test.co")
    html = text(client.get(f"/financials/reports/{env.report_id(env.upload(client, DECLINING, consent=True))}"))
    assert "budget for today is used up" in html and env.model.calls == []


def test_a_provider_failure_keeps_the_analysis_and_is_not_retried(tmp_path):
    env = FinEnv(tmp_path, model=FakeInsightModel(error=GroqError("rate_limited", "Groq's rate limit was reached.")))
    client = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(client, DECLINING, consent=True))
    html = text(client.get(f"/financials/reports/{report_id}"))
    assert "rate limit" in html.lower() and "$90,000.00" in html and "Generate AI explanation" in html
    assert len(env.model.calls) == 1
    owner, status, cost, _ = env.ledger_rows()[0]
    assert status == "failed" and cost == 0  # a rejected request cost nothing
    assert text(client.get(f"/financials/reports/{report_id}")).count("rate limit") == 0  # the notice is shown once


def test_a_reply_that_fails_the_evidence_checks_is_not_shown(tmp_path):
    model = FakeInsightModel({"summary": "", "items": [{"kind": "trend", "certainty": "calculated", "cites": ["m1"],
                                                         "text": "Revenue was $999,999.00."}]})
    env = FinEnv(tmp_path, model=model)
    client = env.signed_in("alice@test.co")
    html = text(client.get(f"/financials/reports/{env.report_id(env.upload(client, DECLINING, consent=True))}"))
    assert "$999,999.00" not in html and "did not pass" in html


def test_a_missing_provider_key_means_no_ai_and_no_cost(tmp_path):
    env = FinEnv(tmp_path)
    env.extra_env = {**env.extra_env, "GROQ_API_KEY": ""}   # keeps FinEnv's GAMBIT_AUTO_SAVE=off
    env.build()
    client = env.signed_in("alice@test.co")
    html = text(client.get(f"/financials/reports/{env.report_id(env.upload(client, DECLINING, consent=True))}"))
    assert "no AI provider is configured" in html and env.model.calls == []


# ---------------------------------------------------------------- deletion and persistence


def test_deleting_a_report_removes_the_analysis_and_explanation_but_keeps_the_cost_record(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(client, DECLINING, consent=True))
    token = env.csrf(client)
    response = client.post(f"/financials/reports/{report_id}/delete", data={"csrf": token, "scope": "all"})
    assert response.status_code == 302 and "Report and analysis deleted" in text(client.get(response.headers["Location"]))
    assert client.get(f"/financials/reports/{report_id}").status_code == 404
    with sqlite3.connect(tmp_path / "ai.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM ai_interpretations").fetchone()[0] == 0
    assert len(env.ledger_rows()) == 1  # what was spent remains on record, with no financial content
    with sqlite3.connect(tmp_path / "books.db") as conn:
        for table in ("reports", "snapshots", "snapshot_lines", "metrics", "findings", "finding_refs"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_original_only_deletion_says_the_original_is_not_kept_and_keeps_the_analysis(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(client, DECLINING))
    response = client.post(f"/financials/reports/{report_id}/delete", data={"csrf": env.csrf(client), "scope": "original"})
    assert "deleted your uploaded file when this analysis was saved" in text(client.get(response.headers["Location"]))
    assert client.get(f"/financials/reports/{report_id}").status_code == 200


def test_deletion_needs_csrf_and_a_known_scope(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(client, DECLINING))
    assert client.post(f"/financials/reports/{report_id}/delete", data={"csrf": "wrong", "scope": "all"}).status_code == 403
    assert client.post(f"/financials/reports/{report_id}/delete", data={"csrf": env.csrf(client), "scope": "everything"}).status_code == 400
    assert client.get(f"/financials/reports/{report_id}").status_code == 200


def test_reports_and_explanations_survive_a_restart_without_new_cost(tmp_path):
    env = FinEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING, consent=True))
    env.restart()  # a new process: sessions are gone, files are not
    again = env.signed_in("alice@test.co")
    html = text(again.get(f"/financials/reports/{report_id}"))
    assert "$90,000.00" in html and "Net revenue went from $100,000.00 to $90,000.00." in html
    assert len(env.model.calls) == 1 and "Fictional Co" in text(again.get("/financials"))


def test_no_file_content_reaches_the_logs_even_when_something_fails(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    env = FinEnv(tmp_path, model=FakeInsightModel(error=RuntimeError("provider said CANARY-ACCT-7781")))
    client = env.signed_in("alice@test.co")
    data = statement((2023, "100000.00", "40000.00", {"CANARY-ACCT-7781": "20000.00"}), (2024, "90000.00", "45000.00", {"CANARY-ACCT-7781": "30000.00"}))
    response = env.upload(client, data, consent=True)
    page = text(client.get(response.headers["Location"]))
    assert "CANARY-ACCT-7781" in page  # the owner sees their own account names
    assert "CANARY-ACCT-7781" not in caplog.text  # but never the log, not even through an error message


@pytest.mark.parametrize("name", ["export.tsv", "EXPORT.TSV"])
def test_a_tab_separated_file_is_accepted_like_a_csv(tmp_path, name):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    tsv = DECLINING.replace(b",", b"	")
    assert financials.check_upload(name, tsv) is None
    response = env.upload(client, tsv, name=name, consent=True)
    assert response.status_code != 400 and "This file was not accepted" not in text(response)


def test_the_refusal_for_other_file_types_names_both_supported_formats_and_the_pdf_one_is_not_pl_only(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    other = text(env.upload(client, b"{}", name="a.json", consent=True))
    assert "CSV" in other and "Excel (.xlsx)" in other
    pdf = text(env.upload(client, b"%PDF-1.7\n", name="a.pdf", consent=True))
    assert "profit-and-loss statement as a CSV" not in pdf and "CSV or Excel" in pdf


def test_saving_the_sales_questions_with_nothing_chosen_says_so_instead_of_reloading_silently(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    sales = b"Order #,Order Date,Customer,SKU,Quantity,Unit Cost\nA1,2024-01-05,Jane,X1,2,4.50\nA2,2024-01-06,Bob,X2,1,3.25\n"
    form = {"csrf": env.csrf(client), "business_label": "x", "unit_scale": "1", "return_to": "dashboard", "file": (io.BytesIO(sales), "orders.csv")}
    check = client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    assert "What kind of sales file is this?" in text(client.get(check))
    empty = client.post(check + "/answers", data={"csrf": env.csrf(client)})
    assert empty.status_code == 400 and "Choose an answer" in text(empty)
    picked = client.post(check + "/answers", data={"csrf": env.csrf(client), "ans:kind": "detail"})
    assert picked.status_code == 302


def test_the_sales_check_page_lists_what_is_left_in_order_and_the_button_names_the_next_step(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    sales = b"Order #,Order Date,Customer,SKU,Quantity,Unit Cost\nA1,2024-01-05,Jane,X1,2,4.50\nA2,2024-01-06,Bob,X2,1,3.25\n"
    form = {"csrf": env.csrf(client), "business_label": "x", "unit_scale": "1", "return_to": "dashboard", "file": (io.BytesIO(sales), "orders.csv")}
    check = client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    html = client.get(check).get_data(as_text=True)
    assert "left before you can analyse, in this order" in html
    assert html.index("before you can analyse") < html.index("Summary")           # at the top, not a footnote
    assert 'href="#check-columns"' in html and 'href="#sales-questions-title"' in html
    assert "Next: Say what kind of sales file this is" in html


@pytest.mark.parametrize("name, data", [("scan.pdf", b"%PDF-1.7\n"), ("old.xls", b"\xd0\xcf\x11\xe0" + b"\x00" * 50),
                                        ("a.json", b"{}")])
def test_every_refused_file_says_what_to_do_next(tmp_path, name, data):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    html = text(env.upload(client, data, name=name, consent=True))
    assert "What you can do" in html and "CSV UTF-8" in html and "template" in html


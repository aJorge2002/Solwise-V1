"""M3.2C security of the financial upload and clarification workflow, held since M5.2.

Focus: untrusted uploads, owner isolation, the held upload (memory only, one account, 15 minutes) that replaced the
signed file-bound token, and the privacy of financial data. Arithmetic is not re-audited here.

All data is synthetic (canary strings stand in for sensitive account names and amounts), databases are
temporary, real sockets are blocked and no AI provider is contacted (the fake model only counts calls)."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path

import pytest
from insights_support import FakeInsightModel, grounded_reply
from test_business_financials_web import BizEnv
from test_financial_clarification_web import (
    AMBIGUOUS_LABELS,
    answer,
    answers_form,
    check_url,
    first_upload,
    held_answers,
    long_variant,
    nothing_saved,
    post,
    question_ids,
    save_answers,
    stored_metrics,
)
from test_financial_import_gate_web import _reports_in_db
from test_financial_upload_web import SAMPLE, FinEnv, text

from gambit.web import financials

CANARY = "CANARY-ACCT-7781"
AMOUNT_CANARY = "7781.77"
GROQ_KEY = "gsk_FAKE_TEST_KEY"
XSS = '"><img src=x onerror=alert(1)><script>alert(2)</script>'


@pytest.fixture
def alice(tmp_path):
    env = FinEnv(tmp_path)
    return env, env.signed_in("alice@test.co"), tmp_path


def wide(labels: list[str], *, amount: str = "10.00") -> bytes:
    """A wide statement whose account labels are not in any recognised section: each unknown label is a question."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows([["", "Jan - Dec 2024"], ["Sales", "40,000.00"], *[[label, amount] for label in labels]])
    return buffer.getvalue().encode("utf-8")


def all_disk_bytes(root: Path, *, skip: tuple[str, ...] = ()) -> list[tuple[Path, bytes]]:
    return [(p, p.read_bytes()) for p in root.rglob("*") if p.is_file() and p.name not in skip]


def analyse(env, client, page: str, *, consent: bool = False):
    form = {"csrf": env.csrf(client)}
    if consent:
        form["ai_consent"] = "1"
    return client.post(check_url(page) + "/analyse", data=form)


# ================================================================ 1. upload hardening


def test_size_limits_refuse_oversized_files_and_requests_without_saving(alice):
    env, client, tmp_path = alice
    over = b"period_start,period_end,account,category,amount,currency,unit_scale\n" + b"x" * financials.UPLOAD_LIMIT
    refused = env.upload(client, over)
    assert refused.status_code == 400 and "larger than 5 MB" in text(refused)
    huge = client.post("/financials/upload", data={"csrf": env.csrf(client), "unit_scale": "1", "file": (io.BytesIO(b"x" * (financials.REQUEST_LIMIT + 4096)), "big.csv")},
                       content_type="multipart/form-data")
    assert huge.status_code == 413
    assert nothing_saved(tmp_path)


@pytest.mark.parametrize("name, data", [
    ("statement.xlsx", b"PK\x03\x04" + b"0" * 200), ("renamed.csv", b"PK\x03\x04" + b"0" * 200), ("old.csv", b"\xd0\xcf\x11\xe0" + b"0" * 200),
    ("doc.csv", b"%PDF-1.7\n" + b"0" * 200), ("zipped.csv", b"\x1f\x8b\x08" + b"0" * 200), ("nul.csv", b"a,b\n\x00\x01\x02\n"),
    ("empty.csv", b""), ("notes.txt", b"a,b\n1,2\n"), ("statement.csv.txt", b"a,b\n1,2\n"), ("statement.csv.exe", b"a,b\n1,2\n"),
    ("noext", b"a,b\n1,2\n"), (".csv.", b"a,b\n1,2\n"),
])
def test_wrong_file_types_are_refused_by_content_and_name(alice, name, data):
    env, client, tmp_path = alice
    form = {"csrf": env.csrf(client), "unit_scale": "1", "file": (io.BytesIO(data), name)}
    response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert response.status_code == 400 and nothing_saved(tmp_path)
    assert len(env.app.extensions["gambit"].held_uploads) == 0  # M5.2: and nothing is held


def test_a_hostile_filename_is_never_echoed_or_stored(alice):
    env, client, tmp_path = alice
    for name in ("../../../etc/passwd.csv", "<script>alert(1)</script>.csv", 'a"b.csv', "C:\\Windows\\system32\\x.csv", "x\r\nSet-Cookie: a=b.csv"):
        form = {"csrf": env.csrf(client), "unit_scale": "1", "file": (io.BytesIO(b"hello\nnot a statement\n"), name)}
        response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
        page = text(response)
        assert response.status_code < 500 and "<script>alert(1)" not in page and "passwd" not in page
        # The injected "Set-Cookie: a=b" from the name must never become a header (the session cookie itself may be sent).
        assert not any(c.startswith("a=") for c in response.headers.get_all("Set-Cookie"))
        assert all("a=b" not in f"{key}: {value}" for key, value in response.headers.items())
    assert not any(p.suffix == ".csv" for p in tmp_path.rglob("*"))  # no file was ever written under any uploaded name


def test_a_held_file_shows_only_its_base_name_escaped(alice):
    env, client, _ = alice
    for name in ("../../../etc/passwd.csv", "<script>alert(1)</script>.csv"):
        form = {"csrf": env.csrf(client), "business_label": "", "file": (io.BytesIO(SAMPLE), name)}
        response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
        page = text(client.get(response.headers["Location"]))
        shown = page.split('<p class="qx-filename">', 1)[1].split("</p>", 1)[0]   # 2026-10-20: the name above the question
        assert "<script>alert(1)" not in page and "../" not in shown


HOSTILE = {
    "invalid utf-8": b',Jan - Dec 2024\nSales,"40,000.00"\n\xff\xfe\xfa\xfb\n',
    "bom and crlf": b'\xef\xbb\xbf,Jan - Dec 2024\r\nSales,"40,000.00"\r\n',
    "cr only": b',Jan - Dec 2024\rSales,"40,000.00"\r',
    "unbalanced quote": b',Jan - Dec 2024\n"Sales,"40,000.00\n',
    "huge single line": b"a," * 600_000,
    "too many rows": b",Jan - Dec 2024\n" + b'Sales,"1.00"\n' * 6000,
    "too many columns": (",".join(f"c{i}" for i in range(70)) + "\n" + ",".join("1" for _ in range(70)) + "\n").encode(),
    "field over 256 chars": b',Jan - Dec 2024\n"' + b"A" * 300 + b'","1.00"\n',
    "500 digit amount": b',Jan - Dec 2024\nSales,"' + b"9" * 500 + b'"\n',
    "late nul byte": b"a,b\n" + b"x," * 5000 + b"\x00\n",
    "formula cells": b',Jan - Dec 2024\n"=HYPERLINK(""http://evil.example"",""x"")","1.00"\n"+cmd|\' /C calc\'!A0","2.00"\n',
    "bidi controls": ",Jan - Dec 2024\nSales\u202e,\"40,000.00\"\n".encode(),
    "sql-ish labels": b",Jan - Dec 2024\n\"x'; DROP TABLE reports;--\",\"1.00\"\n",
    "only commas": b",,,,\n,,,,\n",
    "binary-ish text": bytes(range(1, 32)) * 50 + b"\n",
}


@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_hostile_csv_content_never_crashes_leaks_or_saves_a_broken_report(alice, name):
    env, client, tmp_path = alice
    response = first_upload(env, client, HOSTILE[name])
    page = text(response)
    assert response.status_code < 500, name  # a clear 4xx (or a normal redirect), never a server error
    assert "Traceback" not in page and "File \"" not in page and "sqlite3" not in page.lower()
    assert "onerror" not in page.lower() and "alert(" not in page
    assert 'href="http://evil' not in page and 'src="http://evil' not in page and "<a href=\"=" not in page  # shown as inert escaped text, never a live link
    if response.status_code == 302:  # if it was genuinely importable, the saved report must still be sound
        assert _reports_in_db(tmp_path) == 1
    else:
        assert _reports_in_db(tmp_path) == 0


def test_html_in_account_names_is_escaped_in_questions_errors_and_the_dashboard(alice):
    env, client, tmp_path = alice
    label = f"Sundry {XSS}"
    page = text(first_upload(env, client, wide([label, "Payroll"])))  # an unknown label => a question that quotes it
    assert "<title>Check your data" in page
    form = answers_form(page)
    assert "<img src=x" not in form and "<script>alert(2)" not in form and "&lt;img src=x" in form  # question text and legend are escaped
    for value in re.findall(r'name="([^"]*)"', form):
        assert "<" not in value  # ids with markup cannot break out of the attribute
    qid = next(q for q in question_ids(page) if XSS[:12] in q or "img" in q)
    done = answer(env, client, page, {qid: "opex", "category:payroll": "opex"})
    report = text(client.get(done.headers["Location"])) if done.status_code == 302 else text(done)
    assert "<img src=x" not in report and "<script>alert(2)" not in report
    escaped_cell = XSS.replace(chr(34), chr(34) * 2)
    rejected = text(env.upload(client, f'x,"{escaped_cell}"\n'.encode(), name="s.csv"))  # a rejected file's issues quote nothing raw
    assert "<img src=x" not in rejected and "<script>alert(2)" not in rejected


def test_the_business_label_field_is_escaped_where_it_is_shown_again(alice):
    env, client, _ = alice
    response = post(env, client, long_variant(), {"unit_scale": "1", "business_label": XSS})
    page = text(client.get(response.headers["Location"]))
    assert "<title>Check your data" in page and "<img src=x" not in page and "&lt;img src=x" in page.replace("&#34;", '"')


# ================================================================ 2. request protections


def test_csrf_and_same_origin_are_enforced_on_every_upload_and_answer_submission(alice):
    env, client, tmp_path = alice
    data = long_variant()
    body = {"unit_scale": "1", "file": (io.BytesIO(data), "s.csv")}
    cases = {
        "no token": {**body, "file": (io.BytesIO(data), "s.csv")},
        "wrong token": {**body, "csrf": "nope", "file": (io.BytesIO(data), "s.csv")},
        "empty token": {**body, "csrf": "", "file": (io.BytesIO(data), "s.csv")},
    }
    for label, form in cases.items():
        assert client.post("/financials/upload", data=form, content_type="multipart/form-data").status_code == 403, label
    good = {**body, "csrf": env.csrf(client)}
    cross_site = ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"})
    for headers in cross_site:
        assert client.post("/financials/upload", data={**good, "file": (io.BytesIO(data), "s.csv")}, content_type="multipart/form-data",
                           headers=headers).status_code == 403, headers
    assert client.get("/financials/upload").status_code == 405  # an upload is never started by a GET
    assert len(env.app.extensions["gambit"].held_uploads) == 0
    page = text(first_upload(env, client, data))  # M5.2: the same rules for every action on the check page
    for action in ("/answers", "/analyse", "/cancel"):
        for form in ({}, {"csrf": "nope"}, {"csrf": ""}):
            assert client.post(check_url(page) + action, data={**form, "ans:row_role:6": "detail"}).status_code == 403, (action, form)
        for headers in cross_site:
            assert client.post(check_url(page) + action, data={"csrf": env.csrf(client), "ans:row_role:6": "detail"},
                               headers=headers).status_code == 403, (action, headers)
        assert client.get(check_url(page) + action).status_code == 405
    assert held_answers(env) == [{}] and nothing_saved(tmp_path)


def test_settling_answers_is_bounded_and_the_last_allowed_round_still_counts(alice, monkeypatch):
    env, client, tmp_path = alice
    both = {"periods:fiscal_year_end": "12", "category:payroll": "opex", "category:sundry": "opex"}
    calls = []
    real = financials.import_statement
    monkeypatch.setattr(financials, "import_statement", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    page = text(first_upload(env, client, AMBIGUOUS_LABELS))
    calls.clear()
    assert save_answers(env, client, page, {f"ans:{k}": v for k, v in both.items()}).status_code == 302
    assert 0 < len(calls) <= financials.MAX_ANSWER_ROUNDS + 3  # imports per request are capped
    monkeypatch.setattr(financials, "MAX_ANSWER_ROUNDS", 1)  # regression: one round that settles everything is enough
    env.report_id(analyse(env, client, page))
    page = text(first_upload(env, client, AMBIGUOUS_LABELS))
    monkeypatch.setattr(financials, "MAX_ANSWER_ROUNDS", 0)  # no round allowed: valid answers are kept, but cannot be applied
    assert save_answers(env, client, page, {f"ans:{k}": v for k, v in both.items()}).status_code == 302
    assert analyse(env, client, page).status_code == 400 and _reports_in_db(tmp_path) == 1  # refused, no second report


def test_answer_and_form_flooding_is_refused_not_crashed(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    assert save_answers(env, client, page, {f"ans:q{i}": "x" for i in range(financials.MAX_ANSWERS + 1)}).status_code == 400
    assert save_answers(env, client, page, {f"ans:{'q' * (financials.MAX_QUESTION_ID_CHARS + 1)}": "x"}).status_code == 400
    assert save_answers(env, client, page, {"ans:row_role:6": "x" * (financials.MAX_ANSWER_CHARS + 1)}).status_code == 400
    flood = save_answers(env, client, page, {f"ans:q{i}": "x" for i in range(5000)})
    assert flood.status_code in (400, 413) and flood.status_code < 500
    cats = save_answers(env, client, page, {f"cat:line{i}": "opex" for i in range(financials.MAX_CATEGORY_CHANGES + 1)})
    assert cats.status_code in (400, 413)
    assert held_answers(env) == [{}] and nothing_saved(tmp_path)


# ================================================================ 3. owner isolation


def test_one_account_can_neither_read_nor_change_anothers_reports(tmp_path):
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    page = text(first_upload(env, alice, long_variant()))
    report_id = env.report_id(answer(env, alice, page, {"row_role:6": "detail"}))
    csrf = env.csrf(bob)
    assert bob.get(f"/financials/reports/{report_id}").status_code == 404
    assert bob.post(f"/financials/reports/{report_id}/explain", data={"csrf": csrf, "ai_consent": "1"}).status_code == 404
    assert bob.post(f"/financials/reports/{report_id}/delete", data={"csrf": csrf, "scope": "all"}).status_code == 404
    assert report_id not in text(bob.get("/financials"))
    assert alice.get(f"/financials/reports/{report_id}").status_code == 200  # untouched
    assert env.model.calls == []  # Bob's attempted explain never reached the AI


def test_forged_owner_workspace_and_report_fields_cannot_redirect_a_checked_upload(tmp_path):
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    a_page = text(first_upload(env, alice, long_variant()))
    a_report = env.report_id(answer(env, alice, a_page, {"row_role:6": "detail"}))
    with sqlite3.connect(tmp_path / "books.db") as conn:
        alice_ws = conn.execute("SELECT id FROM workspaces WHERE owner_id = 'id-alice@test.co'").fetchone()[0]
    b_page = text(first_upload(env, bob, long_variant()))
    forged = {"ans:row_role:6": "detail", "owner_id": "id-alice@test.co", "user_id": "id-alice@test.co", "workspace_id": alice_ws,
              "report_id": a_report, "business_id": ""}
    assert save_answers(env, bob, b_page, forged).status_code == 302
    b_report = env.report_id(bob.post(check_url(b_page) + "/analyse", data={"csrf": env.csrf(bob), **forged}))
    with sqlite3.connect(tmp_path / "books.db") as conn:
        rows = {rid: (owner, ws) for rid, owner, ws in conn.execute(
            "SELECT r.id, r.owner_id, s.workspace_id FROM reports r JOIN snapshots s ON s.id = r.snapshot_id")}
        alice_reports = conn.execute("SELECT COUNT(*) FROM reports r JOIN snapshots s ON s.id = r.snapshot_id WHERE s.workspace_id = ?", (alice_ws,)).fetchone()[0]
    assert rows[b_report][0] == "id-bob@test.co" and rows[b_report][1] != alice_ws and alice_reports == 1  # Alice's workspace gained nothing


def test_a_signed_out_visitor_cannot_complete_a_check_even_with_its_address(tmp_path):
    env = FinEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    page = text(first_upload(env, alice, long_variant()))
    visitor = env.app.test_client()
    for action in ("/answers", "/analyse", "/cancel"):
        response = visitor.post(check_url(page) + action, data={"ans:row_role:6": "detail"})
        assert response.status_code == 302 and "/login" in response.headers["Location"], action
    assert visitor.get(check_url(page)).status_code == 302
    assert held_answers(env) == [{}] and nothing_saved(tmp_path)


def test_business_ids_cannot_bypass_checks_and_reports_stay_with_their_business(tmp_path):
    env = BizEnv(tmp_path).seed()
    client = env.signed_in("alice@test.co")
    harbor, daybreak = env.ids["Harbor Yoga Studio"], env.ids["Daybreak Cafe"]
    data = long_variant()
    for biz, label in ((harbor, "Harbor books"), (daybreak, "Daybreak books")):
        page = text(env.upload_for(client, biz, data, label=label))
        env.report_id(answer(env, client, page, {"row_role:6": "detail"}))
    with sqlite3.connect(tmp_path / "books.db") as conn:
        linked = dict(conn.execute("SELECT r.business_label, w.business_ref FROM reports r JOIN snapshots s ON s.id = r.snapshot_id "
                                    "JOIN workspaces w ON w.id = s.workspace_id"))
    assert linked == {"Harbor books": harbor, "Daybreak books": daybreak}  # each report sits in its own business's workspace
    for bad in ("biz_" + "0" * 32, "nope", env.demo_id, "x" * 65, "' OR 1=1 --"):
        assert env.upload_for(client, bad, data).status_code == 404  # refused before anything is held
    assert len(env.workspaces()) == 2 and len(env.app.extensions["gambit"].held_uploads) == 0


# ================================================================ 4. the held upload (replaces the signed token)


def test_check_ids_are_random_and_another_account_cannot_use_one(tmp_path):
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    a_page, b_page = text(first_upload(env, alice, long_variant())), text(first_upload(env, bob, long_variant()))
    a_id, b_id = check_url(a_page).rsplit("/", 1)[1], check_url(b_page).rsplit("/", 1)[1]
    assert a_id != b_id and len(a_id) >= 22 and re.fullmatch(r"[A-Za-z0-9_-]+", a_id)  # 16 random bytes, URL-safe
    assert answer(env, bob, a_page, {"row_role:6": "detail"}).status_code == 404  # another account: not found
    assert _reports_in_db(tmp_path) == 0
    assert env.report_id(answer(env, alice, a_page, {"row_role:6": "detail"}))  # the right owner
    assert stored_metrics(tmp_path, "operating_expenses")["operating_expenses"] == "12000.00"


def test_the_held_record_holds_no_more_than_the_owners_choices(alice):
    env, client, _ = alice
    page = text(first_upload(env, client, long_variant(account=f"Total {CANARY} {AMOUNT_CANARY}")))
    save_answers(env, client, page, {"ans:row_role:6": "detail"})
    with client.session_transaction() as sess:
        blob = json.dumps(dict(sess), default=str)
    assert CANARY not in blob and AMOUNT_CANARY not in blob and "row_role" not in blob  # nothing about the file in the cookie session
    [record] = env.app.extensions["gambit"].held_uploads._records.values()
    assert dict(record.answers) == {"row_role:6": "detail"} and record.unit_scale == 1 and record.owner_id == "id-alice@test.co"


# ================================================================ 5. financial-data privacy


def test_sensitive_responses_are_never_cacheable(alice):
    env, client, tmp_path = alice
    data = long_variant(account=f"Total {CANARY} purchases")
    page_response = first_upload(env, client, data)  # 400: the check page with its open question
    page = text(page_response)
    saved = save_answers(env, client, page, {"ans:row_role:6": "detail"})  # 302 back to the check
    final = analyse(env, client, page)  # 302 to the report
    report_id = env.report_id(final)
    responses = {
        "check 400": page_response, "answers 302": saved, "redirect 302": final, "report 200": client.get(f"/financials/reports/{report_id}"),
        "gone check 404": client.get(check_url(page)), "home 200": client.get("/financials"), "dashboard 200": client.get("/workspace"),
        "template 200": client.get("/financials/template.csv"),
        "missing report 404": client.get("/financials/reports/" + "0" * 32),
        "forged csrf 403": client.post("/financials/upload", data={"csrf": "x", "file": (io.BytesIO(data), "s.csv")}, content_type="multipart/form-data"),
        "huge 413": client.post("/financials/upload", data={"csrf": env.csrf(client), "file": (io.BytesIO(b"x" * (financials.REQUEST_LIMIT + 4096)), "b.csv")},
                                content_type="multipart/form-data"),
        "explain without consent 400": client.post(f"/financials/reports/{report_id}/explain", data={"csrf": env.csrf(client)}),
    }
    for name, response in responses.items():
        assert "no-store" in response.headers.get("Cache-Control", ""), name


def test_no_uploaded_content_reaches_the_logs_or_the_console(alice, caplog, capsys, monkeypatch):
    env, client, tmp_path = alice
    caplog.set_level(logging.DEBUG)
    data = long_variant(account=f"Total {CANARY} {AMOUNT_CANARY} purchases", total_row_amount=AMOUNT_CANARY)
    page = text(first_upload(env, client, data))  # a question that quotes the label
    save_answers(env, client, page, {"ans:row_role:6": "bogus"})  # an invalid answer
    env.upload(client, HOSTILE["invalid utf-8"] + CANARY.encode())  # hostile content (replaces the held file)
    page = text(first_upload(env, client, data))
    env.report_id(answer(env, client, page, {"row_role:6": "detail"}))  # a success
    from gambit.books_store.repository import BooksStoreError

    def boom(self, *args, **kwargs):
        raise BooksStoreError(f"failed on {CANARY} {AMOUNT_CANARY}")  # even an error that carries content must not be logged with it

    monkeypatch.setattr("gambit.books_store.service.BooksService.analyze_and_save", boom)
    assert first_upload(env, client, wide(["Rent"])).status_code in (400, 422, 500)
    out = capsys.readouterr()
    for blob in (caplog.text, out.out, out.err):
        assert CANARY not in blob and AMOUNT_CANARY not in blob and GROQ_KEY not in blob


def test_raw_files_are_not_persisted_anywhere_not_even_as_temp_spool_files(alice):
    env, client, tmp_path = alice
    tmp = Path(tempfile.gettempdir())
    started = time.time() - 1  # any temp file written or rewritten from here on is examined, whatever it is called
    big = long_variant(account=f"Total {CANARY} purchases") + b"# " + b"pad " * 150_000  # above the 500 kB in-memory spool limit
    refused = first_upload(env, client, big)
    assert refused.status_code < 500
    small = long_variant(account=f"Total {CANARY} purchases")
    page = text(first_upload(env, client, small))
    assert CANARY in page  # held in memory and shown to its owner on the check page
    for path in tmp.iterdir():
        try:
            if not path.is_file() or path.stat().st_mtime < started:
                continue
            blob = path.read_bytes()
        except OSError:  # another application's file in the shared temp folder: not ours to read
            continue
        assert CANARY.encode() not in blob, path  # no leftover spool or copy of the upload, under any name
    private_dbs = Path(os.environ["GAMBIT_BOOKS_DB_PATH"]).parent  # tests/conftest.py's folder for the app's default databases
    assert all(CANARY.encode() not in blob for _, blob in all_disk_bytes(tmp_path) + all_disk_bytes(private_dbs))  # nothing yet: no DB row, no copy
    env.report_id(answer(env, client, page, {"row_role:6": "detail"}))
    holders = [p.name for p, blob in all_disk_bytes(tmp_path) if CANARY.encode() in blob]
    assert set(holders) <= {"books.db", "books.db-wal", "books.db-journal"}  # only the owner-scoped analysis store ever holds it
    assert all(small[:120] not in blob for _, blob in all_disk_bytes(tmp_path))  # and never the raw file itself
    assert len(env.app.extensions["gambit"].held_uploads) == 0  # and the held copy is gone once the analysis is saved


def test_financial_data_is_sent_to_ai_only_with_the_explicit_tick_at_analyse(tmp_path):
    env = FinEnv(tmp_path, model=FakeInsightModel(grounded_reply))
    client = env.signed_in("alice@test.co")
    page = text(first_upload(env, client, long_variant(account=f"Total {CANARY} purchases"), extra={"ai_consent": "1"}))
    assert not re.search(r'name="ai_consent"[^>]*checked', page)  # a tick sent with the upload is not carried: asked at analyse
    env.report_id(answer(env, client, page, {"row_role:6": "detail"}))
    assert env.model.calls == [] and env.ledger_rows() == []  # no tick at analyse: nothing was sent
    page2 = text(first_upload(env, client, long_variant(account=f"Total {CANARY} other")))
    env.report_id(answer(env, client, page2, {"row_role:6": "detail"}, consent=True))
    assert len(env.model.calls) == 1  # only because this analyse ticked it
    sent = json.dumps(env.model.calls[0], default=str)
    assert "statement.csv" not in sent and "Start Date" not in sent and "Row 6" not in sent and "row_role" not in sent  # no file, headers or cells
    assert not re.search(r"\bL\d{5}\b", sent) and "source_ref" not in sent and "sha256" not in sent.lower()  # no line ids or hashes


def test_no_secret_or_credential_appears_in_any_financial_page_or_cookie(alice):
    env, client, tmp_path = alice
    data = long_variant()
    pages = [first_upload(env, client, data), client.get("/financials"), env.upload(client, b"nope", name="x.txt"), env.upload(client, SAMPLE)]
    pages.append(client.get(pages[-1].headers["Location"]))
    secret_key = env.app.secret_key
    for response in pages:
        blob = response.get_data(as_text=True) + "".join(f"{k}: {v}" for k, v in response.headers)
        assert GROQ_KEY not in blob and secret_key not in blob and "SUPABASE" not in blob.upper().replace("SUPABASE AUTH", "")


def test_stored_reports_belong_to_their_owner_through_the_owner_scoped_store(tmp_path):
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    labels = ("Alice private statement", "Bob private statement")
    report_ids = [
        env.report_id(env.upload(client, SAMPLE, label=label))
        for client, label in ((alice, labels[0]), (bob, labels[1]))
    ]
    with sqlite3.connect(tmp_path / "books.db") as conn:
        owners = dict(conn.execute("SELECT business_label, owner_id FROM reports"))
        mismatched = conn.execute("SELECT COUNT(*) FROM reports r JOIN snapshots s ON s.id = r.snapshot_id WHERE s.owner_id != r.owner_id").fetchone()[0]
    assert owners == {labels[0]: "id-alice@test.co", labels[1]: "id-bob@test.co"} and mismatched == 0
    for client, own, foreign, own_id, foreign_id in (
        (alice, labels[0], labels[1], report_ids[0], report_ids[1]),
        (bob, labels[1], labels[0], report_ids[1], report_ids[0]),
    ):
        file_rows = "".join(re.findall(r'<(?:li|tr) class="file-row\b.*?</(?:li|tr)>', text(client.get("/financials")), re.S))
        assert own in file_rows and foreign not in file_rows
        assert own_id in file_rows and foreign_id not in file_rows


# ================================================================ 6. limits the importer allows but the page must also handle


def answer_all(env, client, page, choice="opex"):
    choose = {q: choice for q in question_ids(page) if q.startswith("category:")}
    return answer(env, client, page, choose)


def category_ids(page: str) -> list[str]:
    return [q for q in question_ids(page) if q.startswith("category:")]


def test_the_route_limits_follow_the_importers_own_limits():
    """If the importer's limits ever grow, the route must not quietly become the tighter bound again (D1, D2)."""
    from gambit.books_import import ImportLimits

    limits = ImportLimits()
    assert financials.MAX_QUESTION_ID_CHARS >= limits.max_field_chars + len("category:") + len("row_role:99999")
    assert financials.MAX_ANSWERS >= limits.max_clarifications * 2  # carried answers of earlier rounds count too
    assert financials.MAX_ANSWERS <= 1000 and financials.MAX_QUESTION_ID_CHARS <= 1000  # but they stay firmly bounded
    assert financials.MAX_ANSWER_CHARS <= 64  # values are option values or dates, never long text


@pytest.mark.parametrize("length", [200, 250, 256])  # 256 is the importer's own cell limit
def test_a_label_as_long_as_the_importer_allows_can_still_be_answered(alice, length):
    """The importer accepts 256-character cells, so a long unknown label is a legitimate question whose id
    (category:<label>) is longer than the old 200-character id cap (D1)."""
    env, client, tmp_path = alice
    label = ("Sundry " + "x" * length)[:length]
    page = text(first_upload(env, client, wide([label])))
    ids = category_ids(page)
    assert len(ids) == 1 and len(ids[0]) <= financials.MAX_QUESTION_ID_CHARS
    final = answer_all(env, client, page)
    assert final.status_code == 302, text(final)[-400:]
    assert _reports_in_db(tmp_path) == 1


def test_a_label_over_the_importers_limit_is_still_refused_cleanly(alice):
    env, client, tmp_path = alice
    response = first_upload(env, client, wide(["Sundry " + "x" * 400]))
    assert response.status_code == 422 and "Check your data" not in text(response) and nothing_saved(tmp_path)


@pytest.mark.parametrize("count", [70, 100])  # 100 is the importer's per-round maximum
def test_every_question_up_to_the_importers_maximum_can_be_answered_at_once(alice, count):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, wide([f"Misc item {i:03d}" for i in range(count)])))
    ids = category_ids(page)
    assert len(ids) == count
    final = answer_all(env, client, page)
    assert final.status_code == 302, text(final)[-300:]
    assert stored_metrics(tmp_path, "operating_expenses")["operating_expenses"] == f"{count * 10}.00"  # every line counted once


def test_a_statement_with_more_questions_than_one_round_is_finished_across_rounds(alice):
    """250 unknown labels: the importer asks 100 at a time, the held answers grow 100 -> 200 -> 250, and the
    report is correct (the answers of earlier rounds count toward the cap and are never dropped)."""
    env, client, tmp_path = alice
    page = text(first_upload(env, client, wide([f"Misc item {i:03d}" for i in range(250)])))
    seen: list[str] = []
    for round_number in range(1, 4):
        ids = [q for q in category_ids(page) if q not in seen]
        assert 0 < len(ids) <= 100, (round_number, len(ids))
        seen += ids
        response = answer_all(env, client, page)
        if round_number < 3:
            assert response.status_code == 400, (round_number, response.status_code)
            page = text(response)
            assert len(held_answers(env)[0]) == len(seen)  # every earlier answer is kept on the server
        else:
            assert response.status_code == 302, text(response)[-300:]
    assert len(seen) == 250 and stored_metrics(tmp_path, "operating_expenses")["operating_expenses"] == "2500.00"


def test_the_caps_are_still_enforced_exactly_at_their_edges(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    at_id_cap = "q" * financials.MAX_QUESTION_ID_CHARS
    over_id_cap = "q" * (financials.MAX_QUESTION_ID_CHARS + 1)
    # at the cap the id is read (it just matches no question, so it is refused as unknown); one over is refused as malformed
    assert "did not belong" not in text(save_answers(env, client, page, {f"ans:{at_id_cap}": "x"}))
    assert "did not belong" in text(save_answers(env, client, page, {f"ans:{over_id_cap}": "x"}))
    assert save_answers(env, client, page, {f"ans:{at_id_cap}": "x"}).status_code == 400
    many = {f"ans:q{i}": "x" for i in range(financials.MAX_ANSWERS)}
    assert "Too many" not in text(save_answers(env, client, page, many))  # exactly at the cap: read, then refused as unknown
    assert "Too many" in text(save_answers(env, client, page, {**many, "ans:extra": "x"}))  # one more is flooding
    too_long = save_answers(env, client, page, {"ans:row_role:6": "x" * (financials.MAX_ANSWER_CHARS + 1)})
    assert too_long.status_code == 400 and "too long" in text(too_long)  # refused for its length
    exact = save_answers(env, client, page, {"ans:row_role:6": "x" * financials.MAX_ANSWER_CHARS})
    assert "too long" not in text(exact)  # exactly at the cap is read (and then refused for other reasons)
    assert held_answers(env) == [{}] and nothing_saved(tmp_path)


def test_a_forged_oversized_id_is_still_refused_even_with_a_valid_answer_alongside(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    forged = {"ans:row_role:6": "detail", f"ans:{'z' * (financials.MAX_QUESTION_ID_CHARS + 1)}": "detail"}
    assert save_answers(env, client, page, forged).status_code == 400 and held_answers(env) == [{}] and nothing_saved(tmp_path)

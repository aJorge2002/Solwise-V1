"""Zero-input Task 8: the owner's synthetic files land on a saved report with nothing but the upload."""
import csv
import io
import json
import logging
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv

from gambit.assumptions import from_json
from gambit.web import auto_save

FIX = Path(__file__).parent / "fixtures" / "zero_input"
REPORT = ("/financials/reports/", "/sales/", "/financials/balance/", "/financials/documents/")
OWNER = "id-alice@test.co"   # FakeAuthClient ids are "id-" + email
NOTICE = "Saved. Solwise read this file on its own. “How we read your file” on this page shows what it assumed."
KIND_OF = {"/financials/reports/": "pl", "/sales/": "sales", "/financials/balance/": "balance"}


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def upload(env, client, name, data=None):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(data if data is not None else (FIX / name).read_bytes()), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def report_id(location):
    return location.split("?")[0].rstrip("/").rsplit("/", 1)[1]


def store(env):
    return env.app.extensions["gambit"].sources_store()


@pytest.mark.parametrize("name", [
    "fictitious_sales_export.csv", "cash_flow_with_errors.csv", "live_test_pnl.csv", "live_test_sales.csv",
    "sales_transactions_2026.csv", "messy_balance_sheet.csv", "sales_test_report_2026.xlsx",
])
def test_each_owner_file_is_saved_with_no_other_request(env, name):
    c = env.signed_in("alice@test.co")
    r = upload(env, c, name)
    assert r.status_code == 302
    assert r.headers["Location"].startswith(REPORT), r.headers["Location"]
    page = c.get(r.headers["Location"])
    assert page.status_code == 200 and NOTICE in page.get_data(as_text=True)
    assert env.app.extensions["gambit"].held_uploads.pending(OWNER) == []   # nothing left waiting on a check page


def test_the_notice_shows_once(env):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, "messy_balance_sheet.csv").headers["Location"]
    assert NOTICE in c.get(loc).get_data(as_text=True)
    assert NOTICE not in c.get(loc).get_data(as_text=True)


def test_the_workbook_total_matches_the_independent_key(env):
    c = env.signed_in("alice@test.co")
    page = c.get(upload(env, c, "sales_test_report_2026.xlsx").headers["Location"]).get_data(as_text=True)
    assert "81,557.95" in page


def test_with_auto_save_off_the_check_page_still_opens(tmp_path):
    env = FinEnv(tmp_path)   # GAMBIT_AUTO_SAVE off by default in FinEnv
    c = env.signed_in("alice@test.co")
    assert "/financials/check/" in upload(env, c, "fictitious_sales_export.csv").headers["Location"]


def test_auto_on_reads_the_switch():
    assert auto_save.auto_on({}) is True
    assert auto_save.auto_on({"GAMBIT_AUTO_SAVE": " OFF "}) is False
    assert auto_save.auto_on({"GAMBIT_AUTO_SAVE": "on"}) is True
    assert auto_save.auto_on(None) in (True, False)   # a live server passes no dict: the real environment is read, never a crash


def test_the_same_file_twice_never_500s(env):
    c = env.signed_in("alice@test.co")
    first = upload(env, c, "fictitious_sales_export.csv")
    again = upload(env, c, "fictitious_sales_export.csv")   # identical file again: the existing duplicate handling decides
    assert again.status_code == 302
    assert report_id(again.headers["Location"]) == report_id(first.headers["Location"])
    assert "already analysed this exact file" in c.get(again.headers["Location"]).get_data(as_text=True)


def test_a_file_with_an_open_python_concern_is_not_auto_saved(env, monkeypatch):
    from gambit.review.model import Concern
    from gambit.web import review_flow
    real = review_flow.ReviewFlow.python_layer

    def with_concern(self, record):
        facts, concerns = real(self, record)
        return facts, concerns + (Concern("r2", "python_crosscheck", "Two totals disagree.", "python"),)

    monkeypatch.setattr(review_flow.ReviewFlow, "python_layer", with_concern)
    c = env.signed_in("alice@test.co")
    r = upload(env, c, "fictitious_sales_export.csv")
    assert r.status_code == 302 and "/financials/check/" in r.headers["Location"]
    assert c.get(r.headers["Location"]).status_code == 200
    assert env.app.extensions["gambit"].sales_store().list_uploads(OWNER) == []


def test_a_pnl_that_needs_answers_keeps_its_check_page(env):
    data = b"Line,2025\r\nSales,1000\r\nWidgets and gadgets,400\r\n"
    c = env.signed_in("alice@test.co")
    r = upload(env, c, "pnl.csv", data)
    if r.status_code == 302:   # either read as needing answers (check page) or refused outright, never auto-saved
        assert "/financials/check/" in r.headers["Location"]


@pytest.mark.parametrize("name, prefix", [
    ("live_test_pnl.csv", "/financials/reports/"), ("fictitious_sales_export.csv", "/sales/"),
    ("messy_balance_sheet.csv", "/financials/balance/"), ("cash_flow_with_errors.csv", "/financials/documents/"),
])
def test_the_source_is_stored_and_deleted_with_the_report(env, name, prefix):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, name).headers["Location"]
    assert loc.startswith(prefix), loc
    rid = report_id(loc)
    kind = KIND_OF.get(prefix, "cashflow")
    saved = store(env).get(OWNER, kind, rid)
    assert saved is not None and saved.filename == name and saved.data
    assert isinstance(json.loads(saved.options_json), dict)
    assert from_json(saved.assumptions_json) or saved.assumptions_json == "[]"
    form = {"csrf": env.csrf(c)}
    if prefix == "/financials/reports/":
        form["scope"] = "all"
    delete = loc.split("?")[0].rstrip("/") + "/delete"
    assert c.post(delete, data=form).status_code == 302
    assert store(env).get(OWNER, kind, rid) is None


def test_the_pnl_source_keeps_its_units_answers_and_category_changes(env):
    c = env.signed_in("alice@test.co")
    rid = report_id(upload(env, c, "live_test_pnl.csv").headers["Location"])
    options = json.loads(store(env).get(OWNER, "pl", rid).options_json)
    assert options["unit_scale"] == 1 and options["answers"] == {} and options["category_changes"] == {}


def test_the_balance_source_keeps_its_options(env):
    c = env.signed_in("alice@test.co")
    rid = report_id(upload(env, c, "messy_balance_sheet.csv").headers["Location"])
    options = json.loads(store(env).get(OWNER, "balance", rid).options_json)
    assert "unit_scale" in options and "row_sections" in options


def test_the_sales_source_keeps_how_it_was_read(env):
    c = env.signed_in("alice@test.co")
    rid = report_id(upload(env, c, "fictitious_sales_export.csv").headers["Location"])
    saved = store(env).get(OWNER, "sales", rid)
    matching = json.loads(json.loads(saved.options_json)["matching"])
    assert "columns" in matching and "date_order" in matching
    assert any(a.id == "columns" for a in from_json(saved.assumptions_json))


EMAILS = (b"Date,Item,Email,Quantity,Unit Price,Amount\r\n" + b"".join(
    f"2026-01-0{d},Tote,buyer{d}@example.com,2,10.00,20.00\r\n".encode() for d in range(1, 6)))


def test_an_email_column_is_blank_in_the_stored_source(env):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, "emails.csv", EMAILS).headers["Location"]
    assert loc.startswith("/sales/"), loc
    saved = store(env).get(OWNER, "sales", report_id(loc))
    assert b"@example.com" not in saved.data
    rows = list(csv.reader(io.StringIO(saved.data.decode("utf-8"))))
    assert rows[0][2] == "" and all(r[2] == "" for r in rows[1:])
    assert rows[1][1] == "Tote" and rows[1][5] == "20.00"   # every other cell kept


def test_blank_columns_leaves_a_file_with_no_contact_columns_unchanged():
    assert auto_save.blank_columns(b"a,b\r\n1,2\r\n", frozenset()) == b"a,b\r\n1,2\r\n"
    assert auto_save.blank_columns(b"a,b\r\n1,2\r\n", frozenset({0})) == b",b\r\n,2\r\n"


def test_a_failing_save_falls_back_to_the_check_page_and_never_500s(env, monkeypatch, caplog):
    from gambit.web import sales_flow

    def boom(self, record):
        raise RuntimeError("secret cell Alex Johnson")

    monkeypatch.setattr(sales_flow.SalesFlow, "analyse", boom)
    c = env.signed_in("alice@test.co")
    with caplog.at_level(logging.WARNING):
        r = upload(env, c, "fictitious_sales_export.csv")
    assert r.status_code == 302 and "/financials/check/" in r.headers["Location"]
    assert c.get(r.headers["Location"]).status_code == 200
    assert "Alex Johnson" not in caplog.text and "Automatic save failed" in caplog.text


def test_a_failing_source_store_still_opens_the_saved_report(env, monkeypatch, caplog):
    from gambit import sources_store

    def boom(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(sources_store.SourceStore, "save", boom)
    c = env.signed_in("alice@test.co")
    with caplog.at_level(logging.WARNING):
        r = upload(env, c, "messy_balance_sheet.csv")
    assert r.status_code == 302 and r.headers["Location"].startswith("/financials/balance/")
    assert c.get(r.headers["Location"]).status_code == 200
    assert "disk full" not in caplog.text


@pytest.mark.parametrize("name", ["messy_balance_sheet.csv", "cash_flow_with_errors.csv"])
def test_an_auto_saved_report_is_labelled_python_check_only(tmp_path, name):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GAMBIT_SECOND_CHECK": "on"})
    c = env.signed_in("alice@test.co")
    page = c.get(upload(env, c, name).headers["Location"]).get_data(as_text=True)
    assert "Python check only (the AI check was not run)." in page


def test_a_pdf_is_never_auto_saved(env):
    from pdf_support import make_pdf
    lines = ["Fictional Harbor Cafe (synthetic)", "Profit and Loss", "Account 2024 2025", "Sales 100,000 90,000",
             "Cost of goods sold 40,000 45,000", "Payroll 20,000 30,000"]
    c = env.signed_in("alice@test.co")
    r = upload(env, c, "pnl.pdf", make_pdf([lines]))
    assert r.status_code == 302 and "/financials/check/" in r.headers["Location"]


AMBIGUOUS = (b"Date,Item,Qty,Amount,Customer\r\n03/04/2025,Sourdough,1,6.00,Ana Ruiz\r\n05/04/2025,Croissant,2,7.00,Ben Okafor\r\n"
             b"08/04/2025,Cake,1,32.00,Ana Ruiz\r\n")


def test_dates_that_read_both_ways_are_saved_with_a_confirmation_card(env):
    c = env.signed_in("alice@test.co")
    r = upload(env, c, "ambiguous.csv", AMBIGUOUS)
    assert r.status_code == 302 and r.headers["Location"].startswith("/sales/")
    saved = store(env).get(OWNER, "sales", report_id(r.headers["Location"]))
    assert any(a.id == "date_order" and a.confirm and a.value == "MDY" for a in from_json(saved.assumptions_json))
    page = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "1 thing to confirm" in page
    assert len(env.app.extensions["gambit"].sales_store().list_uploads(OWNER)) == 1



@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
@pytest.mark.parametrize("encoding", ["utf-8", "cp1252"])
def test_contact_redaction_uses_the_sales_delimiter_and_encoding(env, delimiter, encoding):
    text = ("Date,Item,Email,Phone,Quantity,Unit Price,Amount\r\n" + "".join(
        f"2026-01-0{d},Café,buyer{d}@example.com,+1 415 555 010{d},2,10.00,20.00\r\n" for d in range(1, 6)))
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, "contact.csv", text.replace(",", delimiter).encode(encoding)).headers["Location"]
    assert loc.startswith("/sales/"), loc
    saved = store(env).get(OWNER, "sales", report_id(loc))
    assert b"@example.com" not in saved.data and b"415 555" not in saved.data
    rows = list(csv.reader(io.StringIO(saved.data.decode("utf-8"))))
    assert all(r[2] == r[3] == "" for r in rows)
    assert rows[1][1] == "Café" and rows[1][6] == "20.00"


def test_contact_redaction_preserves_empty_columns_and_quoted_separators():
    data = 'Date;Item;;Email;Amount\r\n2026-01-01;"Café; large";;a@example.com;20.00\r\n'.encode("cp1252")
    clean = auto_save.blank_columns(data, frozenset({3}))
    rows = list(csv.reader(io.StringIO(clean.decode("utf-8"))))
    assert rows == [["Date", "Item", "", "", "Amount"], ["2026-01-01", "Café; large", "", "", "20.00"]]


def test_auto_balance_persists_engine_assumptions(env):
    c = env.signed_in("alice@test.co")
    rid = report_id(upload(env, c, "messy_balance_sheet.csv").headers["Location"])
    assumptions = from_json(store(env).get(OWNER, "balance", rid).assumptions_json)
    assert any(a.id == "units" and a.choices for a in assumptions)


def test_balance_engine_material_assumption_prevents_an_unconfirmed_auto_save(env, monkeypatch):
    from types import SimpleNamespace
    from gambit.assumptions import Assumption
    from gambit.web.held_uploads import HeldUpload
    question = Assumption("units", "Amounts are in", "1", "Uncertain", (("1", "Whole units"),), confirm=True)
    monkeypatch.setattr(auto_save, "analyze_balance_sheet", lambda *a: SimpleNamespace(assumptions=(question,)))
    record = HeldUpload("held", OWNER, None, "", "balance.csv", b"a,b\n1,2\n", "hash", 0, kind="balance")
    # A missing review service deliberately fails if the engine assumption is ignored and saving proceeds.
    runner = auto_save.AutoSave(environ=lambda: {}, held=lambda: None, sales=None,
                               balance=SimpleNamespace(options=lambda _: None), docs=None, review=None,
                               save_pl=None, pl_ready=lambda _: True, sources=lambda: None, set_notice=lambda *a: None)
    with env.app.test_request_context():
        assert runner.run(record) is None


@pytest.mark.parametrize("name,kind", [("live_test_pnl.csv", "pl"), ("fictitious_sales_export.csv", "sales")])
def test_auto_report_check_label_is_retained_in_source_metadata(tmp_path, name, kind):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GAMBIT_SECOND_CHECK": "on"})
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, name).headers["Location"]
    options = json.loads(store(env).get(OWNER, kind, report_id(loc)).options_json)
    assert options["checks"] == "Python check only (the AI check was not run)."


def test_replacing_an_overlapping_sales_upload_deletes_its_retained_cells(env):
    c = env.signed_in("alice@test.co")
    old = report_id(upload(env, c, "fictitious_sales_export.csv").headers["Location"])
    env.app.extensions["gambit"].environ["GAMBIT_AUTO_SAVE"] = "off"  # exercise the manual replace path
    data = (FIX / "fictitious_sales_export.csv").read_bytes().replace(b"Premium Service", b"New Service")
    check = upload(env, c, "changed.csv", data).headers["Location"]
    assert "/financials/check/" in check
    answered = c.post(check + "/answers", data={"csrf": env.csrf(c), "ans:overlap": "replace"})
    assert answered.status_code == 302
    saved = c.post(check + "/analyse", data={"csrf": env.csrf(c)})
    assert saved.status_code == 302 and saved.headers["Location"].startswith("/sales/")
    assert store(env).get(OWNER, "sales", old) is None


def test_delete_customer_names_redacts_every_linked_source_and_only_the_owner(env):
    c = env.signed_in("alice@test.co")
    data = (FIX / "fictitious_sales_export.csv").read_bytes()
    first = report_id(upload(env, c, "fictitious_sales_export.csv").headers["Location"])
    # Move the second file's dates a full year back to avoid overlap with the first one.
    second_loc = upload(env, c, "earlier.csv", data.replace(b"2026-", b"2025-")).headers["Location"]
    assert second_loc.startswith("/sales/"), second_loc
    second = report_id(second_loc)
    bob = env.signed_in("bob@test.co")
    bob_loc = upload(env, bob, "fictitious_sales_export.csv").headers["Location"]
    assert bob_loc.startswith("/sales/"), bob_loc
    other_id = report_id(bob_loc)
    denied = bob.post(f"/sales/{first}/delete-names", data={"csrf": env.csrf(bob)})
    assert denied.status_code == 404
    assert b"Alex Johnson" in store(env).get(OWNER, "sales", first).data
    done = c.post(f"/sales/{first}/delete-names", data={"csrf": env.csrf(c)})
    assert done.status_code == 302
    for rid in (first, second):
        source = store(env).get(OWNER, "sales", rid)
        assert source is not None
        rows = list(csv.reader(io.StringIO(source.data.decode("utf-8"))))
        assert all(r[1] == "" for r in rows)
        assert b"Alex Johnson" not in source.data and b"150.00" in source.data
    assert b"Alex Johnson" in store(env).get("id-bob@test.co", "sales", other_id).data


def test_sales_source_snapshot_preserves_choices_omitted_from_duplicate_identity(env):
    from dataclasses import replace
    from types import MappingProxyType
    from gambit.sales_import import Field, SalesKind, SalesOptions
    from gambit.web.held_uploads import HeldUpload
    with env.app.test_request_context():
        flow = env.app.extensions["gambit"].sales_flow
        record = HeldUpload("held", OWNER, None, "", "sales.csv", EMAILS, "hash", 0,
                            kind="sales", sales_options=SalesOptions(kind=SalesKind.DETAIL,
                            exact_copies="each", placeholders=frozenset(), picks=MappingProxyType({Field.AMOUNT: 5})))
        # The snapshot does not need to parse this synthetic matching: exercise the metadata boundary directly.
        old = flow.matching_for
        flow.matching_for = lambda _: '{"columns":{"5":"amount"}}'
        try:
            runner = auto_save.AutoSave(environ=lambda: {}, held=lambda: None, sales=flow, balance=None,
                                       docs=None, review=None, save_pl=None, pl_ready=lambda _: True,
                                       sources=lambda: None, set_notice=lambda *a: None)
            matching = json.loads(json.loads(runner.saved_options(record))["matching"])
            assert matching["kind"] == "detail" and matching["exact_copies"] == "each"
            assert matching["picks"] == {"amount": 5} and matching["placeholders"] == []
            assert json.loads(json.loads(runner.saved_options(replace(record, sales_options=SalesOptions())))["matching"])["placeholders"] is None
        finally:
            flow.matching_for = old


# 2026-10-17 (owner): the AI second check runs on its own when a file is saved on its own, within the allowance.
def _reviewed_env(tmp_path, reviewer):
    return FinEnv(tmp_path, model=reviewer, extra_env={"GAMBIT_AUTO_SAVE": "on", "GAMBIT_SECOND_CHECK": "on"})


def test_an_auto_saved_file_is_checked_by_ai_too_and_the_report_says_so(tmp_path):
    from test_review_web import Reviewer
    reviewer = Reviewer()
    env = _reviewed_env(tmp_path, reviewer)
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, "fictitious_sales_export.csv").headers["Location"]
    assert loc.startswith("/sales/") and len(reviewer.calls) == 1
    assert json.loads(store(env).get(OWNER, "sales", report_id(loc)).options_json)["checks"] == "Checked by Python and by AI; no concerns."
    assert "Checked by Python and by AI; no concerns." in c.get(loc).get_data(as_text=True)


def test_an_ai_concern_stops_the_automatic_save_and_is_shown_for_the_owner(tmp_path):
    from test_review_web import Reviewer
    env = _reviewed_env(tmp_path, Reviewer(concern="This amount looks like a total, not a sale."))
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, "fictitious_sales_export.csv").headers["Location"]
    assert "/financials/check/" in loc
    assert "This amount looks like a total, not a sale." in c.get(loc).get_data(as_text=True)


def test_when_the_ai_check_cannot_run_the_file_is_still_saved_as_python_only(tmp_path):
    from test_review_web import Reviewer
    from gambit.research.groq import GroqError
    env = _reviewed_env(tmp_path, Reviewer(error=GroqError("quota", "busy")))
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, "fictitious_sales_export.csv").headers["Location"]
    assert loc.startswith("/sales/")
    assert json.loads(store(env).get(OWNER, "sales", report_id(loc)).options_json)["checks"].startswith("Python check only")

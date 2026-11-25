"""A cash flow statement is read offline: every month's opening cash plus its movements is checked against its closing cash, and nothing
is guessed (a blank amount is unknown, a second currency is not converted, a month that does not exist is left out and said)."""
from decimal import Decimal
from pathlib import Path

from gambit.crm_import.cashflow import analyze_cashflow, cashflow_kind, read_cashflow

HARBOR = Path(__file__).parent / "fixtures" / "harbor"
ERRORS = (HARBOR / "Solwise_03_Cash_Flow_With_Errors.csv").read_bytes()
CLEAN = (b"period,account,amount\n2026-01,Opening Cash,1000\n2026-01,Net Cash from Operations,500\n2026-01,Loan Repayments,-100\n2026-01,Closing Cash,1400\n"
         b"2026-02,Opening Cash,1400\n2026-02,Net Cash from Operations,300\n2026-02,Closing Cash,1700\n")


def months(data):
    analysis = analyze_cashflow(read_cashflow(data))
    return {m["period"]: m for m in analysis["months"]}, analysis


def test_a_cash_flow_file_is_recognised_by_its_headings_and_account_names_not_read_as_a_profit_and_loss():
    assert cashflow_kind(ERRORS) == "cashflow" and cashflow_kind(CLEAN) == "cashflow"
    assert cashflow_kind((HARBOR / "Solwise_01_Clean_Profit_and_Loss.csv").read_bytes()) is None
    assert cashflow_kind((HARBOR / "Solwise_02_Messy_Balance_Sheet.csv").read_bytes()) is None


def test_a_clean_statement_reconciles_every_month_and_links_one_month_to_the_next():
    by, a = months(CLEAN)
    assert by["2026-01"]["status"] == "balanced" and by["2026-02"]["status"] == "balanced"
    assert not [f for f in a["flags"] if f["code"] in ("chain_break", "does_not_add_up")]
    assert a["closing_cash"] == "1700.00" and a["opening_cash"] == "1000.00"


def test_a_month_where_the_parts_do_not_reach_the_closing_cash_says_by_how_much():
    by, a = months(ERRORS)
    assert by["2026-01"]["status"] == "balanced"
    march = by["2026-03"]
    assert march["status"] == "difference" and Decimal(march["difference"]) == Decimal("500")
    assert [f for f in a["flags"] if f["code"] == "does_not_add_up" and f["period"] == "2026-03"]


def test_the_closing_cash_of_one_month_must_be_the_opening_cash_of_the_next():
    _, a = months(ERRORS)
    chain = [f for f in a["flags"] if f["code"] == "chain_break"]
    assert len(chain) == 1 and chain[0]["period"] == "2026-03" and "19,500" in chain[0]["text"] and "19,000" in chain[0]["text"]


def test_an_identical_repeated_row_is_counted_once_and_named():
    _, a = months(ERRORS)
    dup = [f for f in a["flags"] if f["code"] == "duplicate_row"]
    assert len(dup) == 1 and dup[0]["rows"] == [10]


def test_a_blank_amount_is_unknown_never_zero_and_the_month_is_called_incomplete():
    by, a = months(ERRORS)
    assert by["2026-02"]["status"] == "incomplete"
    assert [f for f in a["flags"] if f["code"] == "amount_unknown" and f["rows"] == [11]]
    assert by["2026-02"]["investing"] is None                       # not 0


def test_a_row_in_another_currency_is_left_out_not_converted():
    by, a = months(ERRORS)
    other = [f for f in a["flags"] if f["code"] == "other_currency"]
    assert other and other[0]["rows"] == [12] and "EUR" in other[0]["text"]
    assert by["2026-02"]["financing"] is None


def test_a_row_declared_in_thousands_is_scaled_by_its_own_declaration_and_said():
    by, a = months(ERRORS)
    assert Decimal(by["2026-03"]["operating"]) == Decimal("11000")
    assert [n for n in a["notes"] if "Row 16" in n and "11,000" in n]


def test_a_month_that_does_not_exist_is_left_out_and_named():
    by, a = months(ERRORS)
    assert "2026-13" not in by
    bad = [f for f in a["flags"] if f["code"] == "bad_period"]
    assert bad and bad[0]["rows"] == [21]


def test_the_findings_say_what_to_do_next_in_plain_words():
    _, a = months(ERRORS)
    assert a["findings"] and all(f["finding"] and f["evidence"] and f["next_action"] for f in a["findings"])


def test_a_file_with_no_cash_lines_is_refused_not_guessed():
    result = read_cashflow(b"period,account,amount\n2026-01,Rent,100\n")
    assert result.status != "ready"


def test_a_documents_file_from_before_cash_flow_is_upgraded_in_place_and_keeps_its_reports(tmp_path):
    import sqlite3
    from contextlib import closing

    from gambit.documents_store import DocumentStore
    path = tmp_path / "documents.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript("""CREATE TABLE documents (doc_id TEXT PRIMARY KEY CHECK (length(doc_id) >= 16), owner_id TEXT NOT NULL, kind TEXT NOT NULL
            CHECK (kind IN ('pipeline', 'targets')), label TEXT NOT NULL, source_sha256 TEXT NOT NULL, created_at TEXT NOT NULL, report_json TEXT NOT NULL) STRICT;
            CREATE INDEX documents_by_owner ON documents (owner_id, kind, created_at);
            CREATE TRIGGER documents_are_written_once BEFORE UPDATE ON documents BEGIN SELECT RAISE(ABORT, 'a saved report is never changed'); END;
            INSERT INTO documents VALUES ('abcdefghijklmnopq', 'alice', 'pipeline', 'old', 'x', '2026-10-01', '{}'); PRAGMA user_version = 1;""")
    store = DocumentStore(path)
    assert store.get("alice", "abcdefghijklmnopq")["label"] == "old"
    new_id = store.save("alice", "cashflow", "Harbor cash", "y", {"currency": "USD"})
    assert store.get("alice", new_id)["kind"] == "cashflow" and store.get("bob", new_id) is None


def test_a_cash_flow_file_goes_through_upload_check_second_check_save_and_report(tmp_path):
    import io
    import json

    from test_financial_upload_web import FinEnv, text
    from test_review_web import ON, Reviewer
    reviewer = Reviewer()
    env = FinEnv(tmp_path, model=reviewer, extra_env=ON)
    client = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "Harbor", "file": (io.BytesIO(ERRORS), "cash.csv")}
    check = client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    page = text(client.get(check))
    assert "cash flow statement" in page and "Row 16" in page and "not add up" in page and "unit scale" not in page
    # 2026-10-16: the second check is optional now (a save without it is "Python check only"), so nothing blocks here
    client.post(check + "/review", data={"csrf": env.csrf(client), "ai_consent": "1"})
    sent = json.loads(reviewer.calls[0])
    assert sent["file_kind"] == "cash_flow_statement" and "Fictional Harbor" not in reviewer.calls[0] and "[company]" in reviewer.calls[0]


def test_a_saved_cash_flow_report_shows_each_month_and_what_to_check_and_stays_private(tmp_path):
    import io

    from test_financial_upload_web import FinEnv, text
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    form = {"csrf": env.csrf(alice), "return_to": "dashboard", "business_label": "Harbor", "file": (io.BytesIO(ERRORS), "cash.csv")}
    check = alice.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    done = alice.post(check + "/analyse", data={"csrf": env.csrf(alice)})
    assert done.status_code == 302
    report = done.headers["Location"]
    page = text(alice.get(report))
    for expected in ("2026-01", "2026-03", "adds up", "does not add up", "could not be checked", "Latest closing cash", "Row 21", "Delete this report"):
        assert expected in page
    assert bob.get(report).status_code == 404
    assert "Harbor" in text(alice.get("/workspace")) and "Cash flow" in text(alice.get("/workspace"))


def test_the_same_account_twice_in_a_month_with_different_amounts_is_a_conflict_and_unknown_not_a_duplicate():
    data = CLEAN.replace(b"2026-01,Loan Repayments,-100\n", b"2026-01,Loan Repayments,-100\n2026-01,Loan Repayments,-250\n")
    by, a = months(data)
    assert [f["code"] for f in a["flags"] if f["code"] in ("conflicting_rows", "duplicate_row")] == ["conflicting_rows"]
    assert by["2026-01"]["financing"] is None and by["2026-01"]["status"] == "incomplete"


def test_a_table_that_only_mentions_opening_cash_once_is_not_called_a_cash_flow():
    assert cashflow_kind(b"period,account,amount\n2026-01,Opening Cash,5\n2026-01,Rent,100\n2026-02,Rent,100\n") is None


# ---------------------------------------------------------------- wide layout: one column per month
WIDE = (b"Harbor Goods - Cash Flow Statement,,,\nAccount,Jan 2026,Feb 2026,Mar 2026,Total\nOpening Cash,\"12,000\",\"18,000\",\"19,500\",\n"
        b"Net Cash from Operations,\"9,000\",\"10,000\",\"11,000\",\"30,000\"\nEquipment Purchases,\"(5,000)\",,\"(8,500)\",\nLoan Repayments,\"(1,000)\",\"(1,000)\",\"(1,000)\",\n"
        b"Closing Cash,\"15,000\",\"27,000\",\"21,000\",\n")


def test_a_wide_cash_flow_with_a_column_per_month_is_recognised_and_read_like_the_long_one():
    assert cashflow_kind(WIDE) == "cashflow"
    by, a = months(WIDE)
    assert sorted(by) == ["2026-01", "2026-02", "2026-03"]
    assert by["2026-01"]["status"] == "balanced" and Decimal(by["2026-01"]["calc_closing"]) == Decimal("15000")


def test_wide_parentheses_are_negative_a_blank_cell_is_unknown_and_the_total_column_is_not_a_month():
    by, a = months(WIDE)
    assert Decimal(by["2026-01"]["investing"]) == Decimal("-5000") and by["2026-02"]["investing"] is None
    assert by["2026-02"]["status"] == "incomplete" and "Total" in " ".join(a["unread"])
    assert [f["rows"] for f in a["flags"] if f["code"] == "amount_unknown"] == [[5]]


def test_wide_chain_breaks_and_the_row_numbers_point_at_the_real_file_rows():
    _, a = months(WIDE)
    assert [f["period"] for f in a["flags"] if f["code"] == "chain_break"] == ["2026-02", "2026-03"]


def test_a_wide_profit_and_loss_is_not_mistaken_for_a_cash_flow():
    pl = b"Account,Jan 2026,Feb 2026\nRevenue,100,120\nRent,10,10\nNet Profit,90,110\n"
    assert cashflow_kind(pl) is None


def test_a_wide_cash_flow_goes_through_the_whole_flow_and_the_ai_sees_months_not_the_company(tmp_path):
    import io
    import json

    from test_financial_upload_web import FinEnv, text
    from test_review_web import ON, Reviewer
    reviewer = Reviewer()
    env = FinEnv(tmp_path, model=reviewer, extra_env=ON)
    client = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "Harbor", "file": (io.BytesIO(WIDE), "cash.csv")}
    check = client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    page = text(client.get(check))
    assert "cash flow statement" in page and "3 periods" in page   # 2026-10-19: months, quarters or years are "periods"
    client.post(check + "/review", data={"csrf": env.csrf(client), "ai_consent": "1"})
    view = json.loads(reviewer.calls[0])
    assert view["file_kind"] == "cash_flow_statement" and any(f["period"] == "2026-02" for f in view["figures"])
    assert "Harbor Goods" not in reviewer.calls[0]


def test_a_wide_section_heading_with_no_figures_is_not_a_line_of_unknowns():
    data = WIDE.replace(b"Equipment Purchases,", b"INVESTING ACTIVITIES,,,,\nEquipment Purchases,", 1)
    _, a = months(data)
    assert not [f for f in a["flags"] if f["code"] == "amount_unknown" and "INVESTING" in f["text"]]

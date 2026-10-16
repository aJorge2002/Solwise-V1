"""Bounded regression probes from the integrated Task 8/10/11 review."""
import csv
import io

import pytest

from test_zero_input_auto_save import FIX, OWNER, env, report_id, store, upload


@pytest.mark.parametrize("name,kind,prefix", [
    ("live_test_pnl.csv", "pl", "/financials/reports/"),
    ("messy_balance_sheet.csv", "balance", "/financials/balance/"),
    ("cash_flow_with_errors.csv", "cashflow", "/financials/documents/"),
])
def test_non_sales_retained_cells_remove_explicit_contact_columns(env, name, kind, prefix):
    rows = list(csv.reader(io.StringIO((FIX / name).read_text(encoding="utf-8-sig"))))
    width = max(map(len, rows))
    output = io.StringIO()
    csv.writer(output).writerows([
        row + [""] * (width - len(row)) + (["Email", "Phone"] if i == 0 else ["private@example.test", "+1 415 555 0100"])
        for i, row in enumerate(rows)
    ])
    client = env.signed_in("alice@test.co")
    response = upload(env, client, name, output.getvalue().encode("utf-8"))
    location = response.headers["Location"]
    assert location.startswith(prefix), location
    source = store(env).get(OWNER, kind, report_id(location))
    assert source is not None
    assert b"private@example.test" not in source.data
    assert b"415 555 0100" not in source.data


def test_source_change_failure_preserves_old_report_and_returns_a_usable_page(env, monkeypatch):
    from gambit.sources_store import SourceStore
    client = env.signed_in("alice@test.co")
    old_location = upload(env, client, "messy_balance_sheet.csv").headers["Location"]
    old_id = report_id(old_location)

    def disk_full(*args, **kwargs):
        raise OSError("synthetic source write failure")

    monkeypatch.setattr(SourceStore, "save", disk_full)
    response = client.post(f"/financials/source/balance/{old_id}/change", data={
        "csrf": env.csrf(client), "assumption": "units", "value": "1000",
    })
    assert response.status_code == 302
    assert client.get(response.headers["Location"]).status_code == 200
    assert client.get(old_location).status_code == 200
    assert store(env).get(OWNER, "balance", old_id) is not None


def test_generic_source_redaction_preserves_financial_labels_and_large_amounts():
    from gambit.web.auto_save import redact_source
    original = ("Profit and Loss;;;\r\nAccount;Jan 2025;Email;Notes\r\n"
                "Sales;1000000000;private@example.test;Café sales\r\n"
                "Telephone;100;;office costs\r\n").encode("cp1252")
    rows = list(csv.reader(io.StringIO(redact_source(original).decode("utf-8"))))
    assert rows[2] == ["Sales", "1000000000", "", "Café sales"]
    assert rows[3] == ["Telephone", "100", "", "office costs"]


def test_generic_redaction_drops_contact_cells_from_mixed_notes():
    from gambit.web.auto_save import redact_source
    data = b"Account,Jan 2025,Notes\r\nSales,100,private@example.test\r\nRent,20,ordinary cost\r\nTelephone,5,+1 415 555 0100\r\n"
    rows = list(csv.reader(io.StringIO(redact_source(data).decode("utf-8"))))
    assert rows[1][2] == rows[3][2] == ""
    assert rows[2][2] == "ordinary cost" and rows[3][0] == "Telephone"


def test_generic_redaction_preserves_all_64_statement_columns():
    from gambit.web.auto_save import redact_source
    data = (",".join(["Account"] + [f"c{i}" for i in range(62)] + ["Email"]) + "\r\n" +
            ",".join(["Sales"] + ["1000000000"] * 62 + ["private@example.test"]) + "\r\n").encode()
    rows = list(csv.reader(io.StringIO(redact_source(data).decode("utf-8"))))
    assert len(rows[1]) == 64 and rows[1][-1] == ""
    assert rows[1][1:63] == ["1000000000"] * 62



def test_metadata_address_and_company_words_do_not_blank_financial_columns():
    from gambit.web.auto_save import redact_source
    data = (b"123 Main Street,West Street Sales,Other metadata\r\n"
            b"Account,Jan 2025,Notes\r\nSales,1000,ordinary note\r\nTelephone,100,office costs\r\n")
    rows = list(csv.reader(io.StringIO(redact_source(data).decode("utf-8"))))
    assert rows[1] == ["Account", "Jan 2025", "Notes"]
    assert rows[2] == ["Sales", "1000", "ordinary note"]
    assert rows[3] == ["Telephone", "100", "office costs"]


def test_first_column_phone_expense_heading_is_not_a_generic_contact_column():
    from gambit.web.auto_save import redact_source
    data = b"Telephone,Jan 2025\r\nSales,1000\r\nRent,100\r\n"
    assert list(csv.reader(io.StringIO(redact_source(data).decode("utf-8")))) == [
        ["Telephone", "Jan 2025"], ["Sales", "1000"], ["Rent", "100"]]
    # A sales reader's explicit contact match still takes precedence, including column zero.
    assert all(row[0] == "" for row in csv.reader(io.StringIO(
        redact_source(b"Phone,Amount\r\n4155550100,20\r\n", frozenset({0})).decode("utf-8"))))


@pytest.mark.parametrize("heading", ["Email", "Customer E-mail Address", "Billing Phone Number",
                                     "Shipping Address", "Postal Code", "Credit Card Number", "Last 4"])
def test_exact_prefixed_contact_headers_still_remove_the_whole_column(heading):
    from gambit.web.auto_save import redact_source
    data = f"Account,Jan 2025,{heading}\r\nSales,100,1234567890\r\n".encode()
    rows = list(csv.reader(io.StringIO(redact_source(data).decode("utf-8"))))
    assert rows == [["Account", "Jan 2025", ""], ["Sales", "100", ""]]

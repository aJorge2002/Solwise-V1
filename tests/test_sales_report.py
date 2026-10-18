"""The downloadable report (capability step 3): one self-contained HTML file and a CSV of the product table, private to the owner,
with no customer names in either."""
import csv
import io
import re

import pytest
from test_financial_upload_web import FinEnv, text
from test_sales_web import check_of, overview_id

SALES = (b"Date,Customer,Product,Quantity,Net Sales,Product Cost\n"
         b"2024-01-05,Zebediah Quill,Tote,1,40.00,12.00\n2024-01-20,Zebediah Quill,Tote,1,40.00,12.00\n"
         b"2024-01-28,Ottoline Marsh,Tote,1,40.00,12.00\n2024-02-03,Ottoline Marsh,=HYPERLINK(1),2,60.00,30.00\n"
         b"2024-02-12,Zebediah Quill,Tote,1,40.00,12.00\n2024-02-29,Ottoline Marsh,Tote,1,40.00,12.00\n")


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def add_sales(env, client, data=SALES):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(data), "sales.csv")}
    url = check_of(client.post("/financials/upload", data=form, content_type="multipart/form-data"))
    return overview_id(client.post(url + "/analyse", data={"csrf": env.csrf(client)}))


def test_the_report_has_the_totals_the_product_table_and_the_warnings(env):
    alice = env.signed_in("alice@test.co")
    sales_id = add_sales(env, alice)
    page = text(alice.get(f"/sales/{sales_id}/report"))
    for expected in ("Net sales", "By product", "Tote", "What to do", "Prepared by Solwise", "not an audit", "What changed in February 2024"):
        assert expected in page, expected


def test_the_report_never_contains_a_customer_name_though_the_overview_does(env):
    alice = env.signed_in("alice@test.co")
    sales_id = add_sales(env, alice)
    assert "Zebediah" in text(alice.get(f"/sales/{sales_id}"))           # the owner's own overview shows names
    report = text(alice.get(f"/sales/{sales_id}/report"))
    assert "Zebediah" not in report and "Ottoline" not in report and "Top customers" not in report


def test_the_report_is_one_self_contained_file_and_can_be_downloaded(env):
    alice = env.signed_in("alice@test.co")
    sales_id = add_sales(env, alice)
    response = alice.get(f"/sales/{sales_id}/report?download=1")
    assert response.status_code == 200 and "attachment" in response.headers["Content-Disposition"]
    assert response.headers["Content-Disposition"].endswith('.html"') and response.headers["Cache-Control"] == "no-store"
    html = response.get_data(as_text=True)
    assert "<script" not in html and not re.search(r'(?:src|href)="https?://', html) and "<style" in html


def test_the_csv_has_one_row_per_product_and_a_spreadsheet_formula_is_neutralised(env):
    alice = env.signed_in("alice@test.co")
    sales_id = add_sales(env, alice)
    response = alice.get(f"/sales/{sales_id}/products.csv")
    assert response.status_code == 200 and response.mimetype == "text/csv" and "attachment" in response.headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(response.get_data(as_text=True).lstrip("﻿"))))
    assert rows[0][:2] == ["Product", "Net sales"] and "What to do" in rows[0]
    by_name = {r[0]: r for r in rows[1:]}
    assert by_name["Tote"][1] == "200.00" and "'=HYPERLINK(1)" in by_name          # a leading = would run as a formula in Excel
    assert "Zebediah" not in response.get_data(as_text=True)


def test_another_account_gets_a_404_and_signed_out_gets_no_report(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    sales_id = add_sales(env, alice)
    for suffix in ("report", "products.csv"):
        assert bob.get(f"/sales/{sales_id}/{suffix}").status_code == 404
        assert env.app.test_client().get(f"/sales/{sales_id}/{suffix}").status_code in (302, 401, 403, 404)

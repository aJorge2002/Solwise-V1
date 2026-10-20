"""The public "what you can upload" page lists what the code really accepts and refuses."""
import io

from pdf_support import PNL_LINES, make_pdf
from test_financial_upload_web import FinEnv, text


def test_the_page_is_public_and_lists_documents_formats_and_limits(tmp_path):
    page = text(FinEnv(tmp_path).app.test_client().get("/files"))
    for expected in ("Profit and loss", "Sales export", "Balance sheet", "CSV, TSV, Excel (.xlsx)", "text PDF", "20 MB", "5 MB",
                     "Scanned", ".xls", "Sales pipeline", "Sales targets and commission", "not saved"):
        assert expected in page


def test_the_upload_card_and_a_refusal_link_to_it(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    assert 'href="/files"' in client.get("/workspace").get_data(as_text=True)
    assert "everything Solwise can read" in text(env.upload(client, b"{}", name="a.json", consent=True))


def test_every_format_the_page_promises_is_one_the_upload_really_takes(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")

    def post(name, data):
        form = {"csrf": env.csrf(client), "unit_scale": "1", "return_to": "dashboard", "file": (io.BytesIO(data), name)}
        return client.post("/financials/upload", data=form, content_type="multipart/form-data").status_code

    accepted = (("a.csv", b"Line item,2024,2025\nSales,100,120\nCosts,60,70\n"),
                ("a.tsv", b"Line item\t2024\t2025\nSales\t100\t120\nCosts\t60\t70\n"),
                ("a.pdf", make_pdf([PNL_LINES])))
    for name, data in accepted:
        assert post(name, data) == 302, name                       # held for checking
    refused = (("a.xls", b"\xd0\xcf\x11\xe0" + b"0" * 50), ("a.txt", b"a,b\n1,2\n"), ("a.zip", b"PK\x03\x04" + b"0" * 50))
    for name, data in refused:
        assert post(name, data) == 400, name                       # refused


def test_the_page_lists_all_eight_documents_with_no_stale_claims(tmp_path):
    # 2026-10-19: receivables and payables aging is the eighth document; sales PDFs are read now, so the page no longer says they are not
    page = text(FinEnv(tmp_path).app.test_client().get("/files"))
    assert page.count('class="doc-card"') == 8 and "Cash flow statement" in page and "Stock report" in page and "eight kinds" in page
    assert "Receivables or payables aging" in page and "Sales PDFs are not read" not in page
    assert "seven kinds" not in page and "six kinds" not in page and "cash flow statements are not supported" not in page.lower()
    assert "How each file is checked" in page and "Python reads it" in page and "AI second check" in page
    assert "not an audit" in page  # accuracy milestone: the AI sees some rows, so it is not a full second audit


def test_the_page_always_offers_a_next_step(tmp_path):
    page = text(FinEnv(tmp_path).app.test_client().get("/files"))
    assert page.count("Upload a file") >= 2 and "Download the profit and loss template" in page

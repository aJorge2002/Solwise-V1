"""Deleting a report is easy to find (2026-10-19): a Delete button beside Open on every row of Files & reports, with a confirm step and
a return to the list saying what happened, and a "Delete report" button at the top of every report page. Still owner-only."""
import io
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text

FILES = Path(__file__).parent / "fixtures" / "harborpine_owner"
KINDS = {"01_HarborPine_Profit_Loss.xlsx": "/financials/reports/", "02_HarborPine_Sales_Export.xlsx": "/sales/",
         "03_HarborPine_Stock_Report.xlsx": "/financials/documents/", "04_HarborPine_Balance_Sheets.xlsx": "/financials/balance/"}


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})


def upload(env, client, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO((FILES / name).read_bytes()), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def delete_forms(page):
    """(action, hidden fields) of every Delete form in the files list."""
    out = []
    for form in re.findall(r'<form method="post" action="([^"]+)" data-confirm="[^"]+">(.*?)</form>', page, re.S):
        if ">Delete</button>" in form[1]:
            out.append((form[0], dict(re.findall(r'name="([^"]+)" value="([^"]*)"', form[1]))))
    return out


@pytest.mark.parametrize("name", sorted(KINDS))
def test_every_kind_of_report_can_be_deleted_from_files_and_reports(env, name):
    client = env.signed_in("alice@test.co")
    location = upload(env, client, name)
    assert KINDS[name] in location
    forms = delete_forms(client.get("/financials").get_data(as_text=True))
    assert len(forms) == 1
    action, fields = forms[0]
    assert fields["return_to"] == "files"
    response = client.post(action, data={**fields, "csrf": env.csrf(client)})
    assert response.status_code == 302 and response.headers["Location"].endswith("/financials")
    page = text(client.get("/financials"))
    assert "deleted" in page.lower() and delete_forms(page) == []
    assert client.get(location).status_code == 404


@pytest.mark.parametrize("name", sorted(KINDS))
def test_every_report_page_has_a_delete_button_near_the_top(env, name):
    client = env.signed_in("alice@test.co")
    page = client.get(upload(env, client, name)).get_data(as_text=True)
    top = page.index("Delete report</button>")
    assert top < page.index("</section>", page.index('class="page-head')) + 20   # inside the page header, not at the bottom
    assert "This cannot be undone." in page


def test_a_held_file_can_be_deleted_from_the_list_too(env):
    client = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(b"Aging\nName,Current,1-30,Total\nNorth,100,50,150\n"), "aging.csv")}
    assert "/financials/check/" in client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    action, fields = delete_forms(client.get("/financials").get_data(as_text=True))[0]
    client.post(action, data={**fields, "csrf": env.csrf(client)})
    assert "Your file was deleted" in text(client.get("/financials"))
    assert env.app.extensions["gambit"].held_uploads.pending("id-alice@test.co") == []


def test_another_account_cannot_delete_a_report(env):
    alice = env.signed_in("alice@test.co")
    location = upload(env, alice, "04_HarborPine_Balance_Sheets.xlsx")
    action, fields = delete_forms(alice.get("/financials").get_data(as_text=True))[0]
    bob = env.signed_in("bob@test.co")
    assert bob.post(action, data={**fields, "csrf": env.csrf(bob)}).status_code == 404
    assert alice.get(location).status_code == 200

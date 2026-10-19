"""Delete all my data (V1 "delete-all-data controls"): one confirmed action removes every report, upload, saved source and
conversation of the signed-in owner, and nothing of anyone else's. The account itself (sign-in) stays."""
import io
import os
import sqlite3

import pytest
from test_financial_upload_web import FinEnv, text

from gambit.documents_store import DocumentStore

SALES = (b"Date,Customer,Product,Quantity,Net Sales\n2024-01-05,Ann,Tote,1,40.00\n2024-01-20,Bo,Tote,1,40.00\n"
         b"2024-02-03,Ann,Mug,2,60.00\n")
STOCK = b"SKU,Description,Qty on hand,Unit cost\nT-1,Tote,40,12.00\n"
PL = (b"period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis\n"
      b"2024-01-01,2024-12-31,Sales,Revenue,Sales,1000.00,USD,1,detail,accrual\n"
      b"2024-01-01,2024-12-31,Rent,Operating expenses,Rent,400.00,USD,1,detail,accrual\n")


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})


def upload(env, client, data, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def fill(env, client):
    for data, name in ((SALES, "sales.csv"), (STOCK, "stock.csv"), (PL, "pl.csv")):
        assert upload(env, client, data, name).status_code == 302, name


def counts(env, owner):
    ext = env.app.extensions["gambit"]
    sales = ext.sales_store().list_uploads(f"id-{owner}")
    docs = DocumentStore().list_reports(f"id-{owner}")
    reports = ext.books_service().list_reports(f"id-{owner}") if hasattr(ext, "books_service") else None
    return len(sales), len(docs), reports


def delete_all(env, client, confirm="DELETE", csrf=True):
    return client.post("/account/delete-data", data={"csrf": env.csrf(client) if csrf else "", "confirm": confirm})


def test_the_account_page_offers_the_control_and_says_what_it_removes(env):
    page = text(env.signed_in("alice@test.co").get("/account"))
    assert "Delete all my data" in page and 'action="/account/delete-data"' in page
    assert "cannot be undone" in page and 'name="confirm"' in page


def test_without_the_typed_confirmation_nothing_is_deleted(env):
    alice = env.signed_in("alice@test.co")
    fill(env, alice)
    before = counts(env, "alice@test.co")
    response = delete_all(env, alice, confirm="delete please")
    assert response.status_code == 400 and counts(env, "alice@test.co") == before
    assert before[0] == 1 and before[1] == 1


def test_a_missing_csrf_token_is_refused(env):
    alice = env.signed_in("alice@test.co")
    fill(env, alice)
    assert delete_all(env, alice, csrf=False).status_code in (400, 403)
    assert counts(env, "alice@test.co")[0] == 1


def test_confirmed_deletion_removes_everything_of_this_owner_and_nothing_else(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    fill(env, alice)
    fill(env, bob)
    response = delete_all(env, alice)
    assert response.status_code == 302 and response.headers["Location"].startswith("/workspace")
    assert counts(env, "alice@test.co")[:2] == (0, 0)
    home = text(alice.get("/workspace"))
    assert "Welcome to Solwise" in home and "Your data was deleted" in home
    assert text(alice.get("/financials")).count('class="file-row') == 0
    with sqlite3.connect(os.environ["GAMBIT_SOURCES_DB_PATH"]) as conn:     # the saved cells behind each report went too
        owners = dict(conn.execute("SELECT owner_id, COUNT(*) FROM sources GROUP BY owner_id").fetchall())
    assert "id-alice@test.co" not in owners and owners.get("id-bob@test.co", 0) >= 1
    assert counts(env, "bob@test.co")[:2] == (1, 1)                        # another owner is untouched
    assert text(bob.get("/financials")).count('class="file-row') == 3


def test_signed_out_requests_never_reach_the_delete(env):
    response = env.app.test_client().post("/account/delete-data", data={"confirm": "DELETE"})
    assert response.status_code == 302 and response.headers["Location"] == "/login?next=/account"   # sign-in first, then the account page


def test_the_terms_page_is_public_and_linked_from_every_footer_and_the_signup_form(env):
    guest = env.app.test_client()
    page = text(guest.get("/terms"))
    assert guest.get("/terms").status_code == 200 and "Terms of use" in page and "not an audit" in page
    assert "Delete all my data" in page and 'href="/privacy"' in page
    assert 'href="/terms"' in text(guest.get("/")) and 'href="/terms"' in text(guest.get("/signup"))
    assert 'href="/terms"' in text(env.signed_in("alice@test.co").get("/workspace"))
    assert "Delete all my data" in text(guest.get("/privacy"))

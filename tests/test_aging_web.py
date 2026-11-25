"""Receivables and payables aging end to end (2026-10-19): upload -> classified from content -> saved with no question when the file says
whose money it is -> report with the hand-checked figures; one question when it does not; never saved as sales."""
import io

import pytest
from test_aging import AP_SUMMARY, AR_DETAIL, AR_SUMMARY
from test_financial_upload_web import FinEnv, text

from gambit.documents_store import DocumentStore


def upload(env, client, data, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})


def test_a_receivables_summary_saves_with_no_question_and_shows_the_hand_checked_figures(env):
    client = env.signed_in("alice@test.co")
    response = upload(env, client, AR_SUMMARY, "export.csv")
    assert response.status_code == 302 and "/financials/documents/" in response.headers["Location"], response.headers.get("Location")
    page = text(client.get(response.headers["Location"]))
    for expected in ("Receivables aging", "Customers owe you", "USD 3,150.00", "Past due", "USD 1,550.00", "Over 90 days past due",
                     "USD 1,000.00", "Credits shown apart", "USD -50.00", "Acme Corp", "30 Sep 2026"):
        assert expected in page, expected
    reports = DocumentStore().list_reports("id-alice@test.co")
    assert [r["kind"] for r in reports] == ["receivables"]


def test_an_ar_aging_detail_is_never_saved_as_sales(env):
    client = env.signed_in("alice@test.co")
    response = upload(env, client, AR_DETAIL, "report.csv")
    location = response.headers.get("Location", "")
    assert "/sales/" not in location and "/financials/documents/" in location
    page = text(client.get(location))
    assert "USD 1,200.00" in page and "USD 900.00" in page   # owed, and past due from due dates against the report date


def test_a_payables_report_is_read_as_money_owed_by_the_business(env):
    client = env.signed_in("alice@test.co")
    response = upload(env, client, AP_SUMMARY, "aged payables.csv")
    page = text(client.get(response.headers["Location"]))
    assert "You owe suppliers" in page and "USD 1,600.00" in page and "USD 800.00" in page


def test_an_aging_file_that_does_not_say_whose_money_it_is_asks_one_question_then_saves(env):
    data = b"Aging\nName,Current,1-30,31-60,Total\nNorth,100,50,0,150\nSouth,0,0,75,75\n"
    client = env.signed_in("alice@test.co")
    response = upload(env, client, data, "export.csv")
    assert "/financials/check/" in response.headers["Location"]
    upload_id = response.headers["Location"].rstrip("/").split("/")[-1]
    page = text(client.get(response.headers["Location"]))
    assert "does not say whose money it is" in page and "Money customers owe me" in page
    answered = client.post(f"/financials/check/{upload_id}/answers", data={"csrf": env.csrf(client), "ans:direction": "payables"})
    assert answered.status_code == 302
    page = text(client.get(f"/financials/check/{upload_id}"))
    assert "payables aging" in page and "2 bills" in page
    saved = client.post(f"/financials/check/{upload_id}/analyse", data={"csrf": env.csrf(client)})
    assert "/financials/documents/" in saved.headers["Location"]
    assert "USD 225.00" in text(client.get(saved.headers["Location"]))
    assert [r["kind"] for r in DocumentStore().list_reports("id-alice@test.co")] == ["payables"]


def test_a_forged_direction_answer_changes_nothing(env):
    data = b"Aging\nName,Current,1-30,31-60,Total\nNorth,100,50,0,150\n"
    client = env.signed_in("alice@test.co")
    response = upload(env, client, data, "export.csv")
    upload_id = response.headers["Location"].rstrip("/").split("/")[-1]
    refused = client.post(f"/financials/check/{upload_id}/answers", data={"csrf": env.csrf(client), "ans:direction": "sales"})
    assert refused.status_code == 400
    assert "does not say whose money it is" in text(client.get(f"/financials/check/{upload_id}"))


def test_an_aging_report_is_private_to_its_owner(env):
    alice = env.signed_in("alice@test.co")
    url = upload(env, alice, AR_SUMMARY, "export.csv").headers["Location"]
    bob = env.signed_in("bob@test.co")
    assert bob.get(url).status_code == 404


def test_the_same_aging_file_uploaded_twice_opens_the_saved_report_and_is_not_counted_twice(env):
    client = env.signed_in("alice@test.co")
    first = upload(env, client, AR_SUMMARY, "export.csv").headers["Location"]
    second = upload(env, client, AR_SUMMARY, "export copy.csv").headers["Location"]
    assert second.split("?")[0] == first
    assert "It was not saved twice" in text(client.get(second))
    assert len(DocumentStore().list_reports("id-alice@test.co")) == 1


def test_a_different_aging_report_is_saved_as_its_own_report(env):
    client = env.signed_in("alice@test.co")
    upload(env, client, AR_SUMMARY, "september.csv")
    upload(env, client, AR_SUMMARY.replace(b"September 30", b"October 31"), "october.csv")
    assert len(DocumentStore().list_reports("id-alice@test.co")) == 2   # two dates: two snapshots, never merged or overwritten

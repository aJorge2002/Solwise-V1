"""BS-2: a balance sheet goes upload -> check page -> saved report -> reopen / delete, owner-only, with the owner's own fixtures."""

import io
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text

FIXTURES = Path(__file__).parent / "fixtures" / "balance_sheet"


def upload(env, client, name):
    form = {"csrf": env.csrf(client), "business_label": "Harbor", "return_to": "dashboard",
            "file": (io.BytesIO((FIXTURES / name).read_bytes()), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def post(env, client, path, **fields):
    return client.post(path, data={"csrf": env.csrf(client), **fields})


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def test_the_xero_style_sheet_reaches_a_saved_report_with_the_owners_exact_figures(env):
    client = env.signed_in("alice@test.co")
    response = upload(env, client, "01_Xero_style_easy.csv")
    assert response.status_code == 302
    check = response.headers["Location"]
    page = text(client.get(check))
    assert "Check your balance sheet" in page and "Which category is" not in page
    saved = post(env, client, check + "/analyse")
    assert saved.status_code == 302 and "/financials/balance/" in saved.headers["Location"]
    report = text(client.get(saved.headers["Location"]))
    for expected in ("USD 170,000.00", "USD 80,000.00", "USD 90,000.00", "USD 75,000.00", "Balanced", "3.14", "110000/35000"):
        assert expected in report
    assert "cannot show profit" in report                        # the scope limit is stated
    assert client.get(check).status_code == 404                  # the held file is gone once saved


def test_the_sage_style_sheet_saves_with_the_unknown_september_figures_unavailable_never_solved(env):
    client = env.signed_in("alice@test.co")
    check = upload(env, client, "03_Sage_Excel_style_hard.csv").headers["Location"]
    assert "Check your balance sheet" in text(client.get(check))
    report = text(client.get(post(env, client, check + "/analyse").headers["Location"]))
    assert "EUR 1,409,000.00" in report                       # December is complete, units read from the file (EUR 000)
    assert "Not available" in report and "Cannot be confirmed" in report   # September has an unknown line


def upload_bytes(env, client, data, name="bs.csv"):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def test_a_missing_units_line_is_asked_and_answers_are_validated(env):
    client = env.signed_in("alice@test.co")
    data = re.sub(rb"Currency: USD[^\r\n]*", b"", (FIXTURES / "01_Xero_style_easy.csv").read_bytes())
    check = upload_bytes(env, client, data).headers["Location"]
    page = client.get(check).get_data(as_text=True)
    assert 'id="balance-questions"' in page and "before you can save" in page
    assert post(env, client, check + "/answers").status_code == 400                  # nothing chosen: says so
    assert "Choose an answer first" in text(post(env, client, check + "/answers"))
    assert post(env, client, check + "/answers", **{"ans:units": "7"}).status_code == 400   # not one of the options
    assert post(env, client, check + "/analyse").status_code == 400                  # cannot save before answering
    answers = {"ans:units": "1", "ans:currency": "USD"}
    asked = set(re.findall(r'name="ans:([^"]+)"', page))
    post(env, client, check + "/answers", **{k: v for k, v in answers.items() if k[4:] in asked})
    again = client.get(check).get_data(as_text=True)
    assert "units" not in " ".join(re.findall(r'name="ans:([^"]+)"', again))


def test_another_account_gets_a_404_and_cannot_delete(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    check = upload(env, alice, "01_Xero_style_easy.csv").headers["Location"]
    report = post(env, alice, check + "/analyse").headers["Location"]
    assert bob.get(report).status_code == 404
    assert post(env, bob, report + "/delete").status_code == 404
    assert alice.get(report).status_code == 200
    assert bob.get(check).status_code == 404                      # nor can Bob see Alice's held file


def test_the_owner_can_delete_a_report_and_the_dashboard_lists_it(env):
    client = env.signed_in("alice@test.co")
    check = upload(env, client, "01_Xero_style_easy.csv").headers["Location"]
    report = post(env, client, check + "/analyse").headers["Location"]
    assert report in text(client.get("/workspace")) and "Balance sheet" in text(client.get("/workspace"))
    assert post(env, client, report + "/delete").status_code == 302
    assert client.get(report).status_code == 404 and report not in text(client.get("/workspace"))


def test_a_signed_out_visitor_is_sent_to_sign_in(env):
    assert env.app.test_client().get("/financials/balance/" + "a" * 22).status_code == 302


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): a blocked date draws no conclusions

def test_a_date_that_does_not_balance_shows_no_verdicts_or_ratios_worked_from_it(env):
    """Found by the accuracy benchmark (B-P1): equity 1 short, the report still said "Short-term assets exceed short-term
    bills" and "Current ratio 4.55 Above 1.0". The totals as read stay visible; nothing is concluded from them."""
    data = (FIXTURES / "01_Xero_style_easy.csv").read_text(encoding="utf-8")
    lines = data.splitlines()
    equity = next(i for i, l in enumerate(lines) if l.startswith("Retained Earnings") or l.startswith("Current Year Earnings"))
    label, value = lines[equity].rsplit(",", 1)
    lines[equity] = f"{label},{int(value) - 1}"
    client = env.signed_in("alice@test.co")
    check = upload_bytes(env, client, "\n".join(lines).encode("utf-8")).headers["Location"]
    saved = post(env, client, check + "/analyse")
    report = text(client.get(saved.headers["Location"]))
    assert "Does not balance" in report and "USD 170,000.00" in report        # the alert and the totals as read
    for verdict in ("Short-term assets exceed", "Above 1.0", "Below 1.0", "3.14", "Positive"):
        assert verdict not in report, verdict
    assert "does not balance, so it is not worked out" in report


def test_the_check_page_of_a_sheet_that_does_not_balance_says_so_first_and_does_not_promise_no_ai(env):
    """Found in the browser pass: the check page showed a green tick, "was read (with 1 note)", and said "No AI is used and
    your file is not sent anywhere" beside the AI second check."""
    data = (FIXTURES / "01_Xero_style_easy.csv").read_text(encoding="utf-8")
    lines = data.splitlines()
    equity = next(i for i, l in enumerate(lines) if l.startswith("Retained Earnings") or l.startswith("Current Year Earnings"))
    label, value = lines[equity].rsplit(",", 1)
    lines[equity] = f"{label},{int(value) - 1}"
    client = env.signed_in("alice@test.co")
    check = upload_bytes(env, client, "\n".join(lines).encode("utf-8")).headers["Location"]
    page = text(client.get(check))
    assert "No AI is used" not in page and "not sent anywhere" not in page
    assert "not add up" in page and "was read (with" not in page
    clean = text(client.get(upload_bytes(env, client, data.encode("utf-8")).headers["Location"]))
    assert "Your balance sheet was read" in clean and "not add up" not in clean

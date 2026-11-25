"""Zero-input Task 3: a default is used and recorded, never asked."""
import io
import re
from pathlib import Path
from unittest.mock import patch

from gambit.assumptions import Assumption, from_json, to_json, units_assumption
from gambit.balance.api import analyze_balance_sheet as read_balance
from gambit.balance.model import BalanceOptions
from gambit.web.auto_save import AutoSave
from test_financial_upload_web import FinEnv

BS = (Path(__file__).parent / "fixtures" / "zero_input" / "messy_balance_sheet.csv").read_bytes()
PNL = (Path(__file__).parent / "fixtures" / "books_import" / "accounting_export_single.csv").read_bytes()


def test_assumptions_round_trip_through_json():
    items = (units_assumption(1, "amounts are written with cents"),
             Assumption("date_order", "Dates are read as", "MDY", "every date is valid this way",
                        (("MDY", "month/day"), ("DMY", "day/month"))))
    assert from_json(to_json(items)) == items
    assert from_json(None) == () and from_json("not json") == ()


def test_a_balance_sheet_with_cents_is_read_in_whole_units_without_a_question():
    result = read_balance(BS, BalanceOptions())
    assert "units" not in [q.id for q in result.questions]
    assert result.unit_scale == 1
    assert [a.id for a in result.assumptions] == ["units"]
    assert "cents" in result.assumptions[0].evidence


def test_a_stated_thousands_is_still_read_and_not_an_assumption():
    stated = BS.replace(b"Basis: accrual; amounts in USD", b"Basis: accrual; amounts in USD thousands", 1)
    result = read_balance(stated, BalanceOptions())
    assert result.unit_scale == 1000 and "units" not in [a.id for a in result.assumptions]


def test_the_owners_choice_wins_over_the_default():
    assert read_balance(BS, BalanceOptions(unit_scale=1000)).unit_scale == 1000


def _hold(env, client):
    """Upload without units and stop at the check page, so the held record can be read."""
    form = {"csrf": env.csrf(client), "business_label": "Fictional Co", "file": (io.BytesIO(PNL), "pnl.csv")}
    with patch.object(AutoSave, "run", return_value=None):   # Task 8 would save a READY file straight away
        response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert response.status_code == 302 and "/financials/check/" in response.headers["Location"]


def _held(env):
    return env.app.extensions["gambit"].held_uploads.pending("id-alice@test.co")[0]


def test_a_pnl_that_does_not_state_its_units_is_held_in_whole_units_with_an_assumption(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    client = env.signed_in("alice@test.co")
    _hold(env, client)
    record = _held(env)
    assert record.unit_scale == 1
    assert [a.id for a in record.assumptions] == ["units"]


def test_with_auto_save_off_the_pnl_units_are_still_unset(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    _hold(env, client)
    record = _held(env)
    assert record.unit_scale is None and record.assumptions == ()


def _balance_check(env, client):
    form = {"csrf": env.csrf(client), "business_label": "Fictional Co", "file": (io.BytesIO(BS), "bs.csv")}
    response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    return response.headers["Location"].split("?")[0]


def _page(client, path):
    return " ".join(re.sub(r"<[^>]+>", " ", client.get(path).get_data(as_text=True)).split())


def test_the_balance_check_page_marks_units_assumed_and_the_owner_can_change_them(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    path = _balance_check(env, client)
    page = _page(client, path)
    assert "Whole units (assumed: amounts are written with cents)" in page
    assert 'name="ans:units" value="1" checked' in client.get(path).get_data(as_text=True)
    response = client.post(path + "/answers", data={"csrf": env.csrf(client), "ans:units": "1000"})
    assert response.status_code == 302
    page = _page(client, path)
    assert "assumed" not in page.split("Amounts are in")[1][:80] and "thousands" in page
    record = env.app.extensions["gambit"].held_uploads.pending("id-alice@test.co")[0]
    assert record.sales_options.unit_scale == 1000
    saved = client.post(path + "/analyse", data={"csrf": env.csrf(client)})
    assert saved.status_code == 302
    report = client.get(saved.headers["Location"]).get_data(as_text=True)
    assert "thousands" in report.lower()


def test_units_that_are_not_one_of_the_three_choices_are_refused(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    path = _balance_check(env, client)
    assert client.post(path + "/answers", data={"csrf": env.csrf(client), "ans:units": "7"}).status_code == 400

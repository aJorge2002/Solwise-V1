"""Stored readings remain owner-only and replace reports only after successful saves."""
import io
from pathlib import Path

import pytest

from test_financial_upload_web import FinEnv
from gambit.web.auto_save import AutoSave

FIX = Path(__file__).parent / "fixtures" / "zero_input"
OWNER = "id-alice@test.co"


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def saved(env, c, name="messy_balance_sheet.csv"):
    data = {"csrf": env.csrf(c), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO((FIX / name).read_bytes()), name)}
    return c.post("/financials/upload", data=data, content_type="multipart/form-data").headers["Location"]


def change(env, c, loc, **kwargs):
    report_id = loc.split("?")[0].rstrip("/").rsplit("/", 1)[1]
    form = {"csrf": env.csrf(c), "assumption": "units", "value": "1000", **kwargs}
    return c.post(f"/financials/source/balance/{report_id}/change", data=form)


def test_the_strip_lists_units_and_changing_them_replaces_the_report(env):
    c = env.signed_in("alice@test.co")
    loc = saved(env, c)
    page = c.get(loc).get_data(as_text=True)
    assert "How we read your file" in page and "Amounts are in" in page and "Whole units" in page
    response = change(env, c, loc)
    assert response.status_code == 302 and response.headers["Location"] != loc
    page = c.get(response.headers["Location"]).get_data(as_text=True)
    assert "18,000,000" in page and "Updated" in page
    assert c.get(loc).status_code == 404
    store = env.app.extensions["gambit"].sources_store()
    assert store.get(OWNER, "balance", loc.rsplit("/", 1)[1]) is None


@pytest.mark.parametrize("fields", [{"value": "7"}, {"assumption": "bogus"}, {"csrf": "wrong"}])
def test_invalid_edits_do_not_change_the_report(env, fields):
    c = env.signed_in("alice@test.co")
    loc = saved(env, c)
    assert change(env, c, loc, **fields).status_code == (403 if "csrf" in fields else 400)
    assert c.get(loc).status_code == 200


def test_another_owner_cannot_change_or_reopen_it(env):
    a, b = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    loc = saved(env, a)
    assert change(env, b, loc).status_code == 404
    report_id = loc.rsplit("/", 1)[1]
    assert b.post(f"/financials/source/balance/{report_id}/check", data={"csrf": env.csrf(b)}).status_code == 404


def test_a_change_that_breaks_the_reading_keeps_the_old_report(env, monkeypatch):
    c = env.signed_in("alice@test.co")
    loc = saved(env, c)
    monkeypatch.setattr(AutoSave, "run", lambda self, record: None)
    response = change(env, c, loc)
    assert "/check/" in response.headers["Location"]
    assert c.get(loc).status_code == 200
    assert "nothing was replaced" in c.get(response.headers["Location"]).get_data(as_text=True)


def test_check_page_retains_old_report_until_successful_manual_save(env):
    c = env.signed_in("alice@test.co")
    loc = saved(env, c)
    report_id = loc.rsplit("/", 1)[1]
    response = c.post(f"/financials/source/balance/{report_id}/check", data={"csrf": env.csrf(c)})
    check = response.headers["Location"]
    assert c.get(check).status_code == 200 and c.get(loc).status_code == 200
    response = c.post(check + "/analyse", data={"csrf": env.csrf(c)})
    assert response.status_code == 302 and "/balance/" in response.headers["Location"]
    assert c.get(response.headers["Location"]).status_code == 200
    assert c.get(loc).status_code == 404


def test_cross_origin_change_is_refused(env):
    c = env.signed_in("alice@test.co")
    loc = saved(env, c)
    report_id = loc.rsplit("/", 1)[1]
    response = c.post(f"/financials/source/balance/{report_id}/change", headers={"Origin": "https://other.test"},
                      data={"csrf": env.csrf(c), "assumption": "units", "value": "1000"})
    assert response.status_code in (400, 403)
    assert c.get(loc).status_code == 200


def test_old_reports_have_no_strip(tmp_path):
    env = FinEnv(tmp_path)
    c = env.signed_in("alice@test.co")
    check = saved(env, c)
    loc = c.post(check + "/analyse", data={"csrf": env.csrf(c)}).headers["Location"]
    assert "How we read your file" not in c.get(loc).get_data(as_text=True)

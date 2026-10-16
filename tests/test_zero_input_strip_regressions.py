"""Re-reading keeps choices, proof labels and the prior report on persistence failure."""
import io
import json
from pathlib import Path

import pytest

from test_financial_upload_web import FinEnv
from gambit.assumptions import from_json
from gambit.sources_store import SourceStore

FIX = Path(__file__).parent / "fixtures" / "zero_input"
OWNER = "id-alice@test.co"


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def upload(env, c, data, name="sales.csv"):
    return c.post("/financials/upload", data={"csrf": env.csrf(c), "file": (io.BytesIO(data), name),
                  "return_to": "dashboard", "business_label": ""}, content_type="multipart/form-data").headers["Location"]


def source(env, kind, loc):
    return env.app.extensions["gambit"].sources_store().get(OWNER, kind, loc.split("?")[0].rsplit("/", 1)[1])


def edit(env, c, kind, loc, assumption, value):
    return c.post(f"/financials/source/{kind}/{loc.split('?')[0].rsplit('/', 1)[1]}/change",
                  data={"csrf": env.csrf(c), "assumption": assumption, "value": value})


def repeated_sales():
    data = b"Order Date,Order ID,Product,Quantity,Unit Price,Net Sales\r\n" + b"".join(
        f"2026-01-{d:02d},A{d},Tote,1,10,10\r\n".encode() for d in range(1, 11))
    return data + b"2026-01-01,A1,Tote,1,10,10\r\n"


def test_counting_repeated_rows_each_time_changes_the_saved_sales(env):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, repeated_sales())
    assert loc.startswith("/sales/"), loc
    original = source(env, "sales", loc)
    assert next(a.value for a in from_json(original.assumptions_json) if a.id == "exact_copies") == "once"
    response = edit(env, c, "sales", loc, "exact_copies", "each")
    assert response.status_code == 302 and response.headers["Location"] != loc
    updated = source(env, "sales", response.headers["Location"])
    matching = json.loads(json.loads(updated.options_json)["matching"])
    assert matching["exact_copies"] == "each"
    assert "110.00" in c.get(response.headers["Location"]).get_data(as_text=True)
    assert c.get(loc).status_code == 404


def test_source_save_failure_keeps_the_previous_report_without_a_500(env, monkeypatch):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, (FIX / "messy_balance_sheet.csv").read_bytes(), "balance.csv")
    def failed_save(*args, **kwargs):
        raise OSError("synthetic source-store failure")
    monkeypatch.setattr(SourceStore, "save", failed_save)
    response = edit(env, c, "balance", loc, "units", "1000")
    assert response.status_code == 302 and response.headers["Location"] == loc
    page = c.get(loc)
    assert page.status_code == 200
    assert "nothing was replaced" in page.get_data(as_text=True)
    assert source(env, "balance", loc) is not None


def test_choosing_the_current_value_records_the_owners_choice(env):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, repeated_sales())
    original = source(env, "sales", loc)
    assumption = next(a for a in from_json(original.assumptions_json) if a.id == "exact_copies")
    response = edit(env, c, "sales", loc, assumption.id, assumption.value)
    assert response.status_code == 302
    updated = source(env, "sales", response.headers["Location"])
    chosen = next(a for a in from_json(updated.assumptions_json) if a.id == assumption.id)
    assert chosen.value == assumption.value and chosen.evidence == "your choice" and not chosen.confirm
    assert c.get(response.headers["Location"]).status_code == 200


@pytest.mark.parametrize("filename,kind", [("live_test_pnl.csv", "pl"), ("fictitious_sales_export.csv", "sales")])
def test_python_only_check_label_shows_on_profit_and_loss_and_sales_reports(env, filename, kind):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, (FIX / filename).read_bytes(), filename)
    assert source(env, kind, loc) is not None
    assert "Python check only (the AI check was not run)." in c.get(loc).get_data(as_text=True)

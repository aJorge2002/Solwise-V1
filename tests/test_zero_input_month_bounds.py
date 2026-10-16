"""Invalid calendar years cannot crash sheet scoring or a check page."""
import io
import pytest
from test_financial_upload_web import FinEnv
from xlsx_support import make_xlsx
from gambit.sales_import.values import read_month


@pytest.mark.parametrize("value", ["0000-01", "0000/12", "Jan 0000", "December 0000"])
def test_zero_year_month_is_not_a_calendar_period(value):
    assert read_month(value) is None


def test_zero_year_summary_workbook_is_refused_without_crashing(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    client = env.signed_in("alice@test.co")
    data = make_xlsx({"Monthly": [["Month", "Orders", "Net Sales"],
                                  ["0000-01", 10, 100], ["0000-02", 10, 100], ["0000-03", 10, 100]]})
    response = client.post("/financials/upload", data={"csrf": env.csrf(client), "return_to": "dashboard",
        "business_label": "", "file": (io.BytesIO(data), "monthly.xlsx")}, content_type="multipart/form-data")
    assert response.status_code == 422
    assert env.app.extensions["gambit"].held_uploads.pending("id-alice@test.co") == []

"""2026-10-16 MVP polish: Home leads with the owner's headline figures, one tile per saved report kind."""
import io
import re
from decimal import Decimal
from pathlib import Path

from crm_support import PIPELINE_CSV
from gambit.web.home_glance import bars, month_span, period_text, pl_tiles, sales_tile
from test_financial_upload_web import FinEnv

FIX = Path(__file__).parent / "fixtures" / "zero_input"


def upload(env, client, data, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def text(response):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", response.get_data(as_text=True)))


def test_bars_scale_to_the_largest_month_and_never_go_negative():
    assert bars([Decimal("50"), Decimal("100"), Decimal("-10")]) == [50, 100, 0]
    assert bars([]) == [] and bars([Decimal("0")]) == [0]


def test_the_sales_tile_shows_net_sales_and_the_months_it_covers():
    tile = sales_tile(net=Decimal("81557.95"), months=[("2026-01", Decimal("7094.05")), ("2026-02", Decimal("7983.70"))],
                      currency="USD", url="/sales/x")
    assert tile["value"].endswith("81,557.95") and tile["label"] == "Net sales"
    assert tile["bars"] == [89, 100] and tile["note"] == "Jan – Feb 2026"


def test_periods_read_like_months():
    assert month_span("2026-01", "2026-09") == "Jan – Sep 2026"
    assert month_span("2025-11", "2026-02") == "Nov 2025 – Feb 2026"
    assert period_text("2026-09-01 to 2026-09-30") == "Sep 2026"
    assert period_text("2026-09-03 to 2026-09-30") == "2026-09-03 to 2026-09-30"   # not whole months: as given


def test_the_profit_and_loss_gets_one_tile_with_the_margin_beside_it():
    kpis = [{"label": "Net revenue", "available": True, "display": "$98,750.00", "change": ""},
            {"label": "Gross margin", "available": True, "display": "45.22%"},
            {"label": "Net profit", "available": False, "display": "Not available"}]
    [tile] = pl_tiles(kpis, "2026-09-01 to 2026-09-30", "/r")
    assert tile["value"] == "$98,750.00" and tile["note"] == "Gross margin 45.22% · Sep 2026"


def test_home_shows_a_headline_tile_for_each_saved_kind(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    client = env.signed_in("alice@test.co")
    upload(env, client, (FIX / "sales_test_report_2026.xlsx").read_bytes(), "sales.xlsx")
    upload(env, client, (FIX / "messy_balance_sheet.csv").read_bytes(), "balance.csv")
    upload(env, client, PIPELINE_CSV, "deals.csv")
    page = text(client.get("/workspace"))
    assert "The main takeaway" in page and "What deserves your attention" in page   # 2026-10-20 redesigned Overview
    assert "81,557.95" in page and "Net sales" in page
    assert "Balance sheet" in page and "Sales pipeline" in page      # every saved kind is listed under Go deeper


def test_a_new_account_sees_the_upload_first_and_no_glance(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    page = text(env.signed_in("new@test.co").get("/workspace"))
    assert "The main takeaway" not in page and "metric-value" not in page
    assert "Drop your reports here" in page

"""Restoring a stored reading must preserve the Shopify order-grain parser."""
import io
from datetime import date
from decimal import Decimal

from test_beta_ingestion import order, shopify
from test_financial_upload_web import FinEnv
from gambit.sales_import import SalesOptions, ImportStatus
from gambit.sales_import.reader import import_sales
from gambit.web.sales_flow import matching_json
from gambit.web.source_routes import _sales_options


def repeated_orders():
    rows = []
    for n in range(1, 4):
        common = {"Subtotal": "100", "Shipping": "0", "Taxes": "0", "Total": "100", "Discount Amount": "0"}
        rows.extend([order(f"#{n}", **common, **{"Lineitem name": "First item"}),
                     order(f"#{n}", **common, **{"Lineitem name": "Second item"})])
    return shopify(*rows)


def test_restored_shopify_reading_keeps_order_totals_once():
    data = repeated_orders()
    options = SalesOptions(today=date(2026, 10, 15))
    original = import_sales(data, options)
    assert original.status is ImportStatus.READY and original.counts.net_sales == Decimal("300")
    restored_options = _sales_options({"matching": matching_json(original, options)})
    restored = import_sales(data, restored_options)
    assert restored.layout == "shopify_orders"
    assert restored.status is ImportStatus.READY
    assert restored.counts.net_sales == original.counts.net_sales
    assert restored.counts.orders == original.counts.orders


def test_shopify_report_check_page_keeps_the_same_figures(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    client = env.signed_in("alice@test.co")
    response = client.post("/financials/upload", data={"csrf": env.csrf(client), "return_to": "dashboard",
        "business_label": "", "file": (io.BytesIO(repeated_orders()), "orders.csv")}, content_type="multipart/form-data")
    location = response.headers["Location"]
    assert location.startswith("/sales/"), location
    report_id = location.split("?")[0].rsplit("/", 1)[1]
    response = client.post(f"/financials/source/sales/{report_id}/check", data={"csrf": env.csrf(client)})
    check = response.headers["Location"]
    assert client.get(check).status_code == 200
    response = client.post(check + "/analyse", data={"csrf": env.csrf(client)})
    assert response.status_code == 302 and response.headers["Location"].startswith("/sales/")
    latest_id = response.headers["Location"].split("?")[0].rsplit("/", 1)[1]
    store = env.app.extensions["gambit"].sales_store()
    assert sum((line.amount for line in store.lines("id-alice@test.co", latest_id)), Decimal(0)) == Decimal("300")

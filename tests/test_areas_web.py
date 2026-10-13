"""M8: the /areas page through the real routes. Signed in only, owner's data only, latest P&L and sales by default,
pickers that refuse ids that are not the owner's. Synthetic files, fake sign-in; no network and no AI."""

from __future__ import annotations

import io

import pytest
from test_financial_upload_web import DECLINING, FinEnv, text
from test_sales_web import SQUARE, check_of, overview_id


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def add_sales(env, client):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(SQUARE), "sales.csv")}
    url = check_of(client.post("/financials/upload", data=form, content_type="multipart/form-data"))
    return overview_id(client.post(url + "/analyse", data={"csrf": env.csrf(client)}))


def test_signed_out_goes_to_sign_in(env):
    response = env.app.test_client().get("/areas")
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_with_nothing_uploaded_the_page_says_what_to_upload(env):
    alice = env.signed_in("alice@test.co")
    page = alice.get("/areas")
    assert page.status_code == 200 and page.headers["Cache-Control"].startswith("no-store")
    body = text(page)
    for words in ("Customer Retention", "Revenue", "Marketing", "Operational Efficiency", "Demand Forecasting", "Pricing",
                  "Needs a file", "Start with a profit and loss statement"):
        assert words in body, words


def test_a_pl_and_a_sales_file_fill_the_page(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    sales_id = add_sales(env, alice)
    body = text(alice.get("/areas"))
    assert "Top findings" in body and "Net revenue fell" in body
    assert "Marketing spend as a share of net revenue" in body and "Repeat customers" in body
    assert "How calculated" in body and "Needs a file" not in body
    assert f"/financials/reports/{report_id}" in body and f"/sales/{sales_id}" in body


def test_the_pickers_choose_none_or_another_upload_and_refuse_someone_elses(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    sales_id = add_sales(env, alice)
    env.report_id(env.upload(bob, DECLINING))  # Bob has his own, so a wrong id cannot fall back to "his latest"
    add_sales(env, bob)
    only_sales = text(alice.get("/areas?report=none"))
    assert "Repeat customers" in only_sales and "Marketing spend" not in only_sales
    assert bob.get(f"/areas?report={report_id}").status_code == 404
    assert bob.get(f"/areas?sales={sales_id}").status_code == 404
    assert alice.get("/areas?report=../../x").status_code == 404
    assert report_id not in text(bob.get("/areas")) and sales_id not in text(bob.get("/areas"))


def test_the_report_sales_overview_dashboard_and_sidebar_link_to_the_page(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    sales_id = add_sales(env, alice)
    for path in (f"/financials/reports/{report_id}", f"/sales/{sales_id}", "/workspace"):
        assert 'href="/areas' in text(alice.get(path)), path
    assert "Your six areas" in text(alice.get("/workspace"))


# ---------------------------------------------------------------- M9.1 retention page


def test_the_retention_page_is_private_owner_only_and_linked_from_its_card(env):
    assert env.app.test_client().get("/areas/retention").status_code == 302
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    assert "Retention needs a sales file" in text(alice.get("/areas/retention"))
    sales_id = add_sales(env, alice)
    add_sales(env, bob)
    assert 'href="/areas/retention' in text(alice.get("/areas"))
    page = alice.get("/areas/retention")
    assert page.status_code == 200 and page.headers["Cache-Control"].startswith("no-store")
    body = text(page)
    for words in ("Active, at risk and lapsed", "Who to contact first", "New and returning sales by month",
                  "Do new customers come back?", "fixed windows"):
        assert words in body, words
    assert bob.get(f"/areas/retention?sales={sales_id}").status_code == 404


# ---------------------------------------------------------------- M9.2 pricing page


def test_the_pricing_page_is_private_owner_only_and_linked_from_its_card(env):
    assert env.app.test_client().get("/areas/pricing").status_code == 302
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    assert "Pricing needs a sales file" in text(alice.get("/areas/pricing"))
    sales_id = add_sales(env, alice)
    add_sales(env, bob)
    assert 'href="/areas/pricing' in text(alice.get("/areas"))
    page = alice.get("/areas/pricing")
    assert page.status_code == 200 and page.headers["Cache-Control"].startswith("no-store")
    body = text(page)
    assert "Price history by item" in body and "Latte" in body
    assert bob.get(f"/areas/pricing?sales={sales_id}").status_code == 404

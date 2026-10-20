"""The dashboard (formerly the M8 /areas page) through the real routes. Signed in only, owner's data only, latest P&L and sales by default,
pickers that refuse ids that are not the owner's. Synthetic files, fake sign-in; no network and no AI."""

from __future__ import annotations

import io
import re
from html import unescape

import pytest
from insights_support import statement
from test_financial_upload_web import DECLINING, FinEnv, text
from test_sales_web import SQUARE, check_of, overview_id

SINGLE_PERIOD = statement((2024, "90000.00", "45000.00", {"Payroll": "30000.00", "Marketing": "10000.00"}))  # one reporting period
KEYS = ["overview", "revenue", "marketing", "customers", "efficiency", "busy", "pricing"]
LABELS = {"revenue": "Revenue", "marketing": "Marketing", "customers": "Customers", "efficiency": "Efficiency",
          "busy": "Busy times", "pricing": "Pricing"}


def words(response):
    """The page's HTML with entities decoded (so "You&#39;re" reads as "You're" and "&larr;" as an arrow)."""
    return unescape(text(response))


def url_of(key, **extra):
    query = ([] if key == "overview" else [f"tab={key}"]) + [f"{k}={v}" for k, v in extra.items()]
    return "/dashboard" + ("?" + "&".join(query) if query else "")


def all_tabs(client, **extra):
    return "".join(words(client.get(url_of(key, **extra))) for key in KEYS)


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def add_sales(env, client):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(SQUARE), "sales.csv")}
    url = check_of(client.post("/financials/upload", data=form, content_type="multipart/form-data"))
    return overview_id(client.post(url + "/analyse", data={"csrf": env.csrf(client)}))


def test_signed_out_goes_to_sign_in(env):
    response = env.app.test_client().get("/dashboard")
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_with_nothing_uploaded_the_page_says_what_to_upload(env):
    alice = env.signed_in("alice@test.co")
    for key in KEYS:
        page = alice.get(url_of(key))
        assert page.status_code == 200 and page.headers["Cache-Control"].startswith("no-store"), key
    body = all_tabs(alice)
    for words in ("Customer Retention", "Revenue", "Marketing", "Operational Efficiency", "Demand Forecasting", "Pricing",
                  "Needs a profit and loss", "Needs sales data"):   # 2026-10-18: what each area needs, not a blanket status
        assert words in body, words


def test_a_pl_and_a_sales_file_fill_the_page(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    sales_id = add_sales(env, alice)
    overview = words(alice.get("/dashboard"))
    assert "Available" in overview and "Revenue" in overview   # 2026-10-18: Explore lists each area with an honest status
    body = all_tabs(alice)
    assert "Marketing spend as a share of net revenue" in body and "Repeat customers" in body
    assert "How calculated" in body and "Needs a profit and loss" not in body and "Needs sales data" not in body
    assert f"/financials/reports/{report_id}" in body and f"/sales/{sales_id}" in body


def test_the_pickers_choose_none_or_another_upload_and_refuse_someone_elses(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    sales_id = add_sales(env, alice)
    env.report_id(env.upload(bob, DECLINING))  # Bob has his own, so a wrong id cannot fall back to "his latest"
    add_sales(env, bob)
    only_sales = all_tabs(alice, report="none")
    assert "Repeat customers" in only_sales and "Marketing spend as a share" not in only_sales
    for key in KEYS:
        assert bob.get(url_of(key, report=report_id)).status_code == 404, key
        assert bob.get(url_of(key, sales=sales_id)).status_code == 404, key
    assert alice.get("/dashboard?report=../../x").status_code == 404
    assert report_id not in all_tabs(bob) and sales_id not in all_tabs(bob)


def test_the_report_sales_overview_home_and_sidebar_link_to_the_dashboard(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    sales_id = add_sales(env, alice)
    for path in (f"/financials/reports/{report_id}", f"/sales/{sales_id}", "/workspace"):
        assert 'href="/dashboard' in text(alice.get(path)), path
    assert "The main takeaway" in words(alice.get("/workspace")) and "six areas" not in words(alice.get("/workspace"))


# ---------------------------------------------------------------- M9.1 retention page


def test_the_retention_page_is_private_owner_only_and_linked_from_its_card(env):
    assert env.app.test_client().get("/areas/retention").status_code == 302
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    assert "Retention needs a sales file" in text(alice.get("/areas/retention"))
    sales_id = add_sales(env, alice)
    add_sales(env, bob)
    assert 'href="/areas/retention' in text(alice.get("/dashboard?tab=customers"))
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
    assert 'href="/areas/pricing' in text(alice.get("/dashboard?tab=pricing"))
    page = alice.get("/areas/pricing")
    assert page.status_code == 200 and page.headers["Cache-Control"].startswith("no-store")
    body = text(page)
    assert "Price history by item" in body and "Latte" in body
    assert bob.get(f"/areas/pricing?sales={sales_id}").status_code == 404


# ---------------------------------------------------------------- the tabbed dashboard (plan 2026-10-16, Task 3)

def test_areas_redirects_to_the_dashboard_keeping_the_choices(env):
    alice = env.signed_in("alice@test.co")
    response = alice.get("/areas?report=none&sales=none")
    assert response.status_code == 302 and response.headers["Location"].endswith("/dashboard?report=none&sales=none")
    signed_out = env.app.test_client().get("/areas")  # to sign in, not to the dashboard
    assert signed_out.status_code == 302 and "/login" in signed_out.headers["Location"]


def test_every_tab_renders_with_its_guide_and_arrows(env):
    alice = env.signed_in("alice@test.co")
    env.report_id(env.upload(alice, DECLINING))
    for position, key in enumerate(KEYS):
        page = alice.get(url_of(key))
        body = words(page)
        assert page.status_code == 200 and "You're looking at" in body, key
        if position + 1 < len(KEYS):
            assert "Next: " + LABELS[KEYS[position + 1]] in body, key
        else:
            assert "Next: " not in body, key
        assert ("← Back" in body) == (position > 0), key
        assert text(page).count('aria-current="page"') >= 2, key  # the sidebar entry and the tab


def test_an_unknown_tab_is_a_404_and_never_echoed(env):
    alice = env.signed_in("alice@test.co")
    for bad in ("nope", "../x", "<script>", "a" * 500):
        page = alice.get("/dashboard", query_string={"tab": bad})
        assert page.status_code == 404 and "<script>" not in text(page)


def test_explore_lists_every_area_with_what_the_files_can_show(env):
    alice = env.signed_in("alice@test.co")
    env.report_id(env.upload(alice, DECLINING))
    body = words(alice.get("/dashboard"))
    assert "Revenue" in body and "Available" in body and "Needs sales data" in body   # a P&L alone: no customers yet
    assert "Needs marketing attribution" in body or "Limited data" in body              # spend is not proof that marketing worked
    assert "Ready" not in body.split('id="main"', 1)[1].split("word guide", 1)[0]


def test_a_sales_only_owner_gets_a_full_overview(env):
    alice = env.signed_in("alice@test.co")
    add_sales(env, alice)
    body = words(alice.get("/dashboard"))
    assert "Customer retention" in body and "Needs a profit and loss" in body   # sales alone: no profit, costs or margins


def test_the_revenue_tab_draws_the_chart_with_a_text_alternative(env):
    alice = env.signed_in("alice@test.co")
    env.report_id(env.upload(alice, DECLINING))
    html = text(alice.get("/dashboard?tab=revenue"))
    assert 'class="chart"' in html and 'aria-labelledby="chart-title"' in html and "Show the figures" in html


def test_an_area_with_no_file_invites_the_upload_instead_of_an_empty_chart(env):
    alice = env.signed_in("alice@test.co")
    page = alice.get("/dashboard?tab=customers")
    body = words(page)
    assert "Needs a file" in body and "sales export" in body and "Upload a file" in body and 'class="chart"' not in text(page)


def test_a_single_period_report_degrades_without_zeros(env):
    alice = env.signed_in("alice@test.co")
    env.report_id(env.upload(alice, SINGLE_PERIOD))
    for key in KEYS:
        page = alice.get(url_of(key))
        assert page.status_code == 200, key
        html = text(page).replace(">None</option>", "")  # the pickers' own "None" choice is not a missing value
        assert "NaN" not in html and ">None<" not in html and "Decimal(" not in html, key
    assert 'class="chart"' not in text(alice.get("/dashboard?tab=revenue"))  # one point is not a line


def test_tab_links_keep_the_chosen_files(env):
    alice = env.signed_in("alice@test.co")
    rid = env.report_id(env.upload(alice, DECLINING))
    html = unescape(text(alice.get(f"/dashboard?tab=revenue&report={rid}&sales=none")))
    nxt = next(part for part in html.split('href="')[1:] if "Next: Marketing" in part.split("</a>")[0])
    link = nxt.split('"')[0]
    assert "tab=marketing" in link and f"report={rid}" in link and "sales=none" in link


def test_explore_areas_open_their_tab(env):
    html = text(env.signed_in("alice@test.co").get("/dashboard"))
    assert "/dashboard?tab=customers" in html and "/dashboard?tab=busy" in html


def test_the_old_sidebar_link_now_says_dashboard(env):
    body = words(env.signed_in("alice@test.co").get("/workspace"))
    nav = body.split("Overview", 1)[0]
    assert "Explore" not in nav and "Your six areas" not in body   # 2026-10-20: the areas are reached from the Overview's Go deeper


# ---------------------------------------------------------------- review fixes (2026-10-16, review of 08f557a)

def glossary_terms(response):
    folded = text(response).split('<dl class="fin-glossary">', 1)
    return set() if len(folded) < 2 else set(re.findall(r"<dt>([^<]+)</dt>", folded[1].split("</dl>", 1)[0]))


def test_the_areas_redirect_ignores_url_building_options_in_the_query(env):
    alice = env.signed_in("alice@test.co")
    for query in ("_method=PUT&report=none", "_anchor=x&report=none", "_external=1&_scheme=ftp&report=none"):
        response = alice.get("/areas?" + query)
        assert response.status_code == 302, query
        assert response.headers["Location"] == "/dashboard?report=none", query


def test_each_tab_explains_only_the_words_it_shows(env):
    alice = env.signed_in("alice@test.co")
    env.report_id(env.upload(alice, DECLINING))
    add_sales(env, alice)
    overview, customers = glossary_terms(alice.get("/dashboard")), glossary_terms(alice.get("/dashboard?tab=customers"))
    assert "Repeat customers" in customers and "Repeat customers" not in overview
    assert "Marketing spend" not in customers


def test_the_upload_next_card_has_its_upload_button(env):
    alice = env.signed_in("alice@test.co")
    env.report_id(env.upload(alice, DECLINING))  # a profit and loss but no sales file: the card asks for one
    card = text(alice.get("/workspace")).split('class="ovx-see-more"', 1)[1].split("</ul>", 1)[0]   # 2026-10-20: To see more
    assert "Add a sales export" in card and 'data-dialog-open="add-reports"' in card and "Add reports" in card


def test_the_areas_redirect_drops_an_unknown_tab(env):
    alice = env.signed_in("alice@test.co")
    response = alice.get("/areas?tab=junk")
    assert response.status_code == 302 and "tab=" not in response.headers["Location"]


COSTED = (b"Date,Product,Quantity,Net Sales,Product Cost\n2024-01-05,Tote,1,40.00,12.00\n2024-01-20,Tote,1,40.00,12.00\n"
          b"2024-02-03,Bottle,2,60.00,30.00\n2024-02-18,Tote,1,40.00,12.00\n")


def test_the_revenue_tab_shows_sales_and_profit_by_product(env):
    alice = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(alice), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(COSTED), "sales.csv")}
    url = check_of(alice.post("/financials/upload", data=form, content_type="multipart/form-data"))
    overview_id(alice.post(url + "/analyse", data={"csrf": env.csrf(alice)}))
    body = words(alice.get("/dashboard?tab=revenue"))
    section = body.split("By product")[1]
    assert "Tote" in section and "$120.00" in section and "$36.00" in section and "$84.00" in section   # sales, cost, profit
    assert "Bottle" in section and "$60.00" in section and "70.0%" in section                          # Tote margin
    assert "What to do" in section and "Why" in section and "Limit:" in section   # a label, its reasons and what limits it
    assert "By product" not in words(alice.get("/dashboard?tab=pricing"))


def test_without_a_sales_file_the_revenue_tab_has_no_product_section(env):
    alice = env.signed_in("alice@test.co")
    env.report_id(env.upload(alice, DECLINING))
    assert "By product" not in words(alice.get("/dashboard?tab=revenue"))


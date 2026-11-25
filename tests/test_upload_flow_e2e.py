"""M5.2 T8: messy, realistic statements through the real routes: upload -> check -> answers -> analyse -> report.

Each file reaches the report, or a precise question or problem, and never a server error. The fixtures in
``tests/fixtures/books/messy/`` are synthetic (fictional businesses and numbers)."""

from __future__ import annotations

import html as htmllib
import re
from pathlib import Path

import pytest
from test_financial_import_gate_web import _reports_in_db
from test_financial_upload_web import FinEnv, text

MESSY = Path(__file__).parent / "fixtures" / "books" / "messy"


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def upload(env, client, name: str, *, path: str = "/financials/upload") -> str:
    """Upload a fixture from the dashboard's form and return the check page's address."""
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": ((MESSY / name).open("rb"), name)}
    response = client.post(path, data=form, content_type="multipart/form-data")
    assert response.status_code == 302, text(response)[:400]
    location = response.headers["Location"]
    assert re.fullmatch(r"/financials/check/[A-Za-z0-9_-]{16,32}", location), location
    return location


def open_required(page: str) -> list[tuple[str, str]]:
    """(question id, first option) for each required question still open on the check page."""
    form = page.split('/answers">', 1)[1].split("</form>", 1)[0]
    found = []
    for part in form.split("<fieldset")[1:]:
        head = part.split(">", 1)[0]
        if "is-answered" in head or 'id="check-units"' in head or "(required)" not in part:
            continue
        option = re.search(r'name="ans:([^"]+)" value="([^"]*)"', part)
        assert option, "a required question with no option to choose (free text only)"
        found.append((htmllib.unescape(option.group(1)), htmllib.unescape(option.group(2))))
    return found


def settle(env, client, url: str, *, units: str = "1") -> list[str]:
    """Choose the units, then answer each required question with its first option until none is open. Returns the
    ids answered, in order."""
    assert client.post(url + "/answers", data={"csrf": env.csrf(client), "unit_scale": units}).status_code == 302
    answered: list[str] = []
    for _ in range(5):
        questions = open_required(text(client.get(url)))
        if not questions:
            return answered
        response = client.post(url + "/answers", data={"csrf": env.csrf(client), **{f"ans:{q}": v for q, v in questions}})
        assert response.status_code == 302, text(response)[-400:]
        answered += [q for q, _ in questions]
    raise AssertionError("questions kept appearing")


def analyse(env, client, url: str):
    response = client.post(url + "/analyse", data={"csrf": env.csrf(client)})
    assert response.status_code < 500 and "Traceback" not in text(response)
    return response


def must_fix(html: str) -> str:
    problems = html.split('id="check-problems-title"', 1)[1].split("</section>", 1)[0]
    return problems.split("<h3>Must fix</h3>", 1)[1].split("</ul>", 1)[0] if "<h3>Must fix</h3>" in problems else ""


# ---------------------------------------------------------------- files that go straight through


@pytest.mark.parametrize("name, layout, net_revenue", [
    ("quickbooks_style.csv", "accounts in rows, periods in columns", "$122,000.00"),
    ("periods_in_rows.csv", "periods in rows, categories in columns", "$9,500.00"),
])
def test_a_messy_export_needs_only_the_units_and_reaches_the_report(env, alice, name, layout, net_revenue):
    url = upload(env, alice, name)
    page = text(alice.get(url))
    assert layout in page and must_fix(page) == ""  # notes may explain what was settled, nothing must be fixed
    assert settle(env, alice, url) == []
    done = analyse(env, alice, url)
    assert done.status_code == 302 and "/financials/reports/" in done.headers["Location"]
    assert net_revenue in text(alice.get(done.headers["Location"]))  # the latest period's net revenue


def test_a_xero_style_export_asks_about_calendar_periods_then_reports(env, alice):
    url = upload(env, alice, "xero_style.csv")
    assert settle(env, alice, url) == ["periods:calendar"]  # asked, never assumed
    done = analyse(env, alice, url)
    assert done.status_code == 302
    report = text(alice.get(done.headers["Location"]))
    # The export lists no refunds, other income, other expenses or tax, and its own Net Profit (13,000) equals income
    # minus the costs it lists, so it says there are none (2026-10-12): the report is complete. Without that Net Profit
    # line the same figures would be asked about, never filled in (test_books_import_layouts).
    assert "Partial: some figures could not be calculated" not in report and "Calculated, not audited" in report
    assert "60,000.00" in report and "13,000.00" in report


def test_a_windows_1252_file_is_read_and_says_so(env, alice):
    """E19."""
    url = upload(env, alice, "cp1252.csv")
    page = text(alice.get(url))
    notes = page.split("<h3>Notes</h3>", 1)[1].split("</ul>", 1)[0]
    assert "read as Windows-1252" in notes and "Café supplies" in page
    settle(env, alice, url)
    assert analyse(env, alice, url).status_code == 302


def test_markup_and_formula_cells_are_shown_as_inert_text(env, alice):
    """E20."""
    url = upload(env, alice, "script_cell.csv")
    page = text(alice.get(url))
    for section in ('id="check-preview"', 'id="check-lines"'):
        part = page.split(section, 1)[1].split("</section>", 1)[0]
        assert "<script>alert(1)</script>" not in part and "&lt;script&gt;alert(1)&lt;/script&gt;" in part, section
        assert 'href="http://evil' not in part  # a formula is text, never a live link
    settle(env, alice, url)
    done = analyse(env, alice, url)
    assert done.status_code == 302 and "<script>alert(1)" not in text(alice.get(done.headers["Location"]))


# ---------------------------------------------------------------- files that stop with a precise problem


def test_a_dash_its_total_proves_is_zero_and_a_negative_returns_line_is_read_as_returns_by_its_name(env, alice):
    """Rent 9,000 + Insurance "-" = Total Expenses 9,000, so the dash is zero and not asked (2026-10-20; it used to be the
    first question). A negative "Returns" line under Income used to be refused as an unexplained negative sale; since
    2026-10-12 its name says what it is (returns), so the report follows with no fixing."""
    url = upload(env, alice, "parentheses_and_dashes.csv")
    assert settle(env, alice, url) == []
    lines = text(alice.get(url)).split('id="check-lines"', 1)[1].split("</section>", 1)[0]
    assert "Refunds, returns and discounts" in lines.split("Returns", 1)[1].split("</li>", 1)[0]
    done = analyse(env, alice, url)
    assert done.status_code == 302 and _reports_in_db(env.tmp_path) == 1


def test_a_switched_off_analyse_button_says_why_above_it_and_links_to_the_question(env, alice):
    url = upload(env, alice, "quickbooks_style.csv")
    page = text(alice.get(url))
    assert "Answer the questions above first" in page and "Before you can analyse:" in page
    assert 'href="#check-units"' in page
    settle(env, alice, url)
    done = text(alice.get(url))
    assert "Looks right, analyse</span>" in done and "Before you can analyse:" not in done

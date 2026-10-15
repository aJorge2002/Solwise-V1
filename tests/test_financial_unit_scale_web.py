"""M3.2A unit-scale fix: the owner must explicitly say how amounts are written, and a file may never
silently mean something different.

Before this fix the upload route forced ``unit_scale=1`` for every upload, so a statement written in
thousands that did not use a recognised phrase was analysed as exact dollars (95 -> $95.00 instead of
$95,000.00) and marked "complete". Now the form has a required, unselected choice (exact / thousands /
millions); the server accepts only 1, 1000 or 1000000, passes it to the importer, and rejects any file whose
own declaration disagrees with it (including Gambit's native CSV, whose per-row ``unit_scale`` column the
importer otherwise honours on its own).

All data is synthetic (fictional "Sample Co"), databases are temporary, real sockets are blocked, and no
AI provider is contacted."""

from __future__ import annotations

import json
import re
import sqlite3

import pytest
from test_financial_import_gate_web import ALT_LAYOUT, AMBIGUOUS_TOTAL, JUNK, _reports_in_db
from test_financial_upload_web import SAMPLE, FinEnv, text

EXACT, THOUSANDS, MILLIONS = "1", "1000", "1000000"


def statement(*, title: str = "Sample Co", sales: str = "40,000.00", cogs: str = "15,000.00", rent: str = "6,000.00") -> bytes:
    """A wide accounts-by-period statement (the layout the engine does not read directly). ``title`` is the
    first row, where a unit declaration such as "(in thousands)" would normally be written."""
    return f""""{title}",
,Jan - Dec 2024
Income
Sales,"{sales}"
Refunds,"0.00"
Cost of Goods Sold
Materials,"{cogs}"
Expenses
Rent,"{rent}"
Other Income
Interest,"0.00"
Other Expenses
Bank fees,"0.00"
Taxes
Income tax,"0.00"
""".encode()


def stored_figures(tmp_path) -> dict[str, str]:
    """The latest period's headline figures as stored by the engine (what the dashboard is built from)."""
    with sqlite3.connect(tmp_path / "books.db") as conn:
        report = json.loads(conn.execute("SELECT report_json FROM reports ORDER BY created_at DESC LIMIT 1").fetchone()[0])
    wanted = ("net_revenue", "gross_profit", "operating_profit", "net_profit")
    figures: dict[str, list[str]] = {name: [] for name in wanted}
    for metric in report["metrics"]:
        name = metric["id"].split(".")[0]
        if name in figures and metric.get("value") is not None:
            figures[name].append(metric["value"])
    return {name: values[-1] for name, values in figures.items() if values}


def saved_nothing(env, tmp_path) -> bool:
    workspaces = 0
    if (tmp_path / "books.db").exists():
        with sqlite3.connect(tmp_path / "books.db") as conn:
            workspaces = conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0]
    return _reports_in_db(tmp_path) == 0 and workspaces == 0


@pytest.fixture
def alice(tmp_path):
    env = FinEnv(tmp_path)
    return env, env.signed_in("alice@test.co"), tmp_path


# ---------------------------------------------------------------- the form: required, nothing preselected


def check_page(env, client, data, units=None):
    """M5.2: upload (with or without a unit choice) and return the check page's HTML."""
    form = {"csrf": env.csrf(client), "business_label": "", "file": (__import__("io").BytesIO(data), "pnl.csv")}
    if units is not None:
        form["unit_scale"] = units
    response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert response.status_code == 302, text(response)[:300]
    return text(client.get(response.headers["Location"])), response.headers["Location"]


def test_the_check_page_asks_for_the_units_and_preselects_none(alice):
    """M5.2: the unit choice moved from the upload form to the check page. Still no default."""
    env, client, _ = alice
    html, _ = check_page(env, client, statement())
    form = html.split('id="check-units"', 1)[1].split("</fieldset>", 1)[0]
    radios = re.findall(r'<input[^>]*type="radio"[^>]*name="unit_scale"[^>]*>', form)
    assert [re.search(r'value="(\d+)"', r).group(1) for r in radios] == [EXACT, THOUSANDS, MILLIONS]
    assert not any("checked" in r for r in radios)  # no default: the owner must choose
    assert "<legend" in form and "How are the amounts written?" in form  # one accessible group
    assert "Cell B4 says 40,000.00." in form and "$40,000.00" in form and "$40,000,000.00" in form  # a real cell, under each choice
    assert re.search(r'<button[^>]*disabled[^>]*>\s*<span class="btn-label">Answer the questions above first', html)


def test_the_unit_choice_is_also_on_a_business_upload_form(tmp_path):
    from test_business_financials_web import BizEnv

    env = BizEnv(tmp_path).seed()
    client = env.signed_in("alice@test.co")
    html = text(env.page(client, env.ids["Harbor Yoga Studio"]))
    assert 'name="business_id"' in html and 'name="unit_scale"' not in html  # M5.2: units are chosen on the check page
    missing = env.upload_for(client, env.ids["Harbor Yoga Studio"], statement(), units=None)
    assert missing.status_code == 400 and "Choose how the amounts are written" in text(missing)
    assert "Linked business" in text(missing) and "Harbor Yoga Studio" in text(missing)  # still linked to that business
    assert env.workspaces() == []  # and nothing was created


# ---------------------------------------------------------------- 1, 2: missing or invalid choice blocks the upload


def test_a_missing_unit_choice_blocks_the_upload_and_saves_nothing(alice):
    env, client, tmp_path = alice
    # step 18: a file that declares its own units (SAMPLE does) no longer needs the choice; one that declares none still does
    for data in (statement(),):
        response = env.upload(client, data, units=None)
        html = text(response)
        assert response.status_code == 400 and "Choose how the amounts are written" in html
        assert "Exact amounts" in html and 'name="unit_scale"' in html  # the page is shown again, still on the form
    assert saved_nothing(env, tmp_path) and env.model.calls == []


@pytest.mark.parametrize("bad", ["", " ", "0", "2", "10", "100", "1e3", "1.0", "01", "+1", "-1", "1000.0", "1,000", "thousand",
                                  "thousands", "exact", "None", "null", "1000000000", "١٠٠٠", "1 ", "1000\n", "all", "1;2"])
def test_an_invalid_unit_choice_blocks_the_upload_and_saves_nothing(alice, bad):
    env, client, tmp_path = alice
    response = env.upload(client, statement(), units=bad)
    assert response.status_code == 400 and "Choose how the amounts are written" in text(response)
    assert saved_nothing(env, tmp_path)


def test_a_repeated_unit_field_cannot_smuggle_a_second_value(alice):
    env, client, tmp_path = alice
    from io import BytesIO

    response = client.post("/financials/upload", data={"csrf": env.csrf(client), "unit_scale": ["1", "1000"],
                                                       "file": (BytesIO(statement()), "pnl.csv")}, content_type="multipart/form-data")
    # Flask's form.get() takes the first value; whatever is taken must be one valid choice and applied as such.
    assert response.status_code in (302, 400, 422)
    if response.status_code == 302:
        units = text(client.get(response.headers["Location"])).split('id="check-units"', 1)[1].split("</fieldset>", 1)[0]
        assert re.findall(r'value="(\d+)"[^>]*checked', units) == [EXACT]  # the first value, "1", exact: not a mixture


# ---------------------------------------------------------------- 3, 4, 5: the figures are right for each selection


@pytest.mark.parametrize("units, title, values, expected", [
    (EXACT, "Sample Co", ("40,000.00", "15,000.00", "6,000.00"),
     {"net_revenue": "40000.00", "gross_profit": "25000.00", "operating_profit": "19000.00", "net_profit": "19000.00"}),
    (THOUSANDS, "Sample Co", ("40.00", "15.00", "6.00"),
     {"net_revenue": "40000.00", "gross_profit": "25000.00", "operating_profit": "19000.00", "net_profit": "19000.00"}),
    (MILLIONS, "Sample Co", ("40.00", "15.00", "6.00"),
     {"net_revenue": "40000000.00", "gross_profit": "25000000.00", "operating_profit": "19000000.00", "net_profit": "19000000.00"}),
    (THOUSANDS, "Sample Co (in thousands)", ("40", "15", "6"),  # declared AND chosen: they agree
     {"net_revenue": "40000.00", "gross_profit": "25000.00", "operating_profit": "19000.00", "net_profit": "19000.00"}),
    (MILLIONS, "Sample Co (in millions)", ("40", "15", "6"),
     {"net_revenue": "40000000.00", "gross_profit": "25000000.00", "operating_profit": "19000000.00", "net_profit": "19000000.00"}),
])
def test_each_selected_unit_scales_the_statement_exactly(alice, units, title, values, expected):
    env, client, tmp_path = alice
    sales, cogs, rent = values
    response = env.upload(client, statement(title=title, sales=sales, cogs=cogs, rent=rent), units=units)
    env.report_id(response)  # saved: a 302 to the report
    assert stored_figures(tmp_path) == expected  # expected and actual figures, exactly


def test_the_dashboard_shows_the_scaled_figure(alice):
    env, client, _ = alice
    report = text(client.get(env.upload(client, statement(sales="40.00", cogs="15.00", rent="6.00"), units=THOUSANDS).headers["Location"]))
    assert "$40,000.00" in report and "$19,000.00" in report and "$40.00" not in report


# ---------------------------------------------------------------- 6, 8: a conflict, or an unanswered undeclared file, never passes


@pytest.mark.parametrize("title, declared", [("Sample Co (in thousands)", "thousand"), ("Sample Co (000)", "thousand"),
                                             ("Sample Co (in millions)", "million")])
def test_a_file_declaring_other_units_conflicts_with_an_exact_choice(alice, title, declared):
    env, client, tmp_path = alice
    response = env.upload(client, statement(title=title, sales="40", cogs="15", rent="6"), units=EXACT)
    html = text(response)
    # M5.2: the check page refuses "Looks right, analyse" and says why; nothing is saved
    assert response.status_code == 400 and "<h1>Check your data</h1>" in html and "Fix the problems marked Must fix." in html
    assert saved_nothing(env, tmp_path)


def test_a_file_declaring_thousands_conflicts_with_a_millions_choice(alice):
    env, client, tmp_path = alice
    response = env.upload(client, statement(title="Sample Co (in thousands)", sales="40", cogs="15", rent="6"), units=MILLIONS)
    assert response.status_code == 400 and "Fix the problems marked Must fix." in text(response) and saved_nothing(env, tmp_path)


def test_undeclared_thousands_cannot_be_analysed_without_an_explicit_choice(alice):
    """The original defect: values written in thousands with no declaration. Without a choice nothing is
    analysed (it used to be accepted as exact dollars: net revenue $40.00 shown as "complete")."""
    env, client, tmp_path = alice
    response = env.upload(client, statement(sales="40.00", cogs="15.00", rent="6.00"), units=None)
    assert response.status_code == 400 and saved_nothing(env, tmp_path)
    env.report_id(env.upload(client, statement(sales="40.00", cogs="15.00", rent="6.00"), units=THOUSANDS))
    assert stored_figures(tmp_path)["net_revenue"] == "40000.00"  # with the owner's answer, the right number


# ---------------------------------------------------------------- 7: native CSV and the choice must agree


def native(scale: str) -> bytes:
    lines = SAMPLE.decode().splitlines()
    return ("\n".join([lines[0]] + [l.replace(",USD,1,", f",USD,{scale},") for l in lines[1:]]) + "\n").encode()


def test_a_native_csv_and_the_choice_agree_and_are_saved(alice):
    env, client, tmp_path = alice
    env.report_id(env.upload(client, SAMPLE, units=EXACT))
    assert stored_figures(tmp_path)["net_revenue"] == "109500.00"  # the sample's latest period, exact dollars


def test_a_native_csv_declaring_thousands_and_a_thousands_choice_agree(alice):
    env, client, tmp_path = alice
    env.report_id(env.upload(client, native(THOUSANDS), units=THOUSANDS))
    assert stored_figures(tmp_path)["net_revenue"] == "109500000.00"  # 109,500.00 in thousands


@pytest.mark.parametrize("file_scale, chosen", [(THOUSANDS, EXACT), (EXACT, THOUSANDS), (MILLIONS, EXACT), (EXACT, MILLIONS), (THOUSANDS, MILLIONS)])
def test_a_native_csv_whose_unit_column_disagrees_with_the_choice_is_rejected(alice, file_scale, chosen):
    env, client, tmp_path = alice
    response = env.upload(client, native(file_scale), units=chosen)
    html = text(response)
    assert response.status_code == 400 and "Your file says the amounts are in" in html  # M5.2: refused on the check page
    assert saved_nothing(env, tmp_path)  # it is never silently resolved in either direction


def test_a_native_csv_with_mixed_or_blank_units_is_still_blocked_by_the_engine(alice):
    env, client, tmp_path = alice
    lines = SAMPLE.decode().splitlines()
    mixed = ("\n".join([lines[0]] + [l.replace(",USD,1,", ",USD,1000,") if i % 2 else l for i, l in enumerate(lines[1:])]) + "\n").encode()
    blank = ("\n".join([lines[0]] + [l.replace(",USD,1,", ",USD,,") for l in lines[1:]]) + "\n").encode()
    for data in (mixed, blank):
        for chosen in (EXACT, THOUSANDS):
            assert env.upload(client, data, units=chosen).status_code == 422
    assert _reports_in_db(tmp_path) == 0  # the engine blocks them: no report (a workspace may exist, as for any engine-blocked file)


# ---------------------------------------------------------------- unit phrases the importer does and does not recognise


@pytest.mark.parametrize("title", ["Sample Co, in thousand", "Sample Co ($K)", "Sample Co, USD (K)"])
def test_a_correct_choice_still_works_for_every_way_of_writing_thousands(alice, title):
    env, client, tmp_path = alice
    env.report_id(env.upload(client, statement(title=title, sales="40.00", cogs="15.00", rent="6.00"), units=THOUSANDS))
    assert stored_figures(tmp_path)["net_revenue"] == "40000.00"


THOUSAND_FORMS = ["Sample Co, in thousand", "Sample Co ($K)", "Sample Co, USD (K)"]


@pytest.mark.parametrize("title", THOUSAND_FORMS)
def test_the_singular_dollar_k_and_usd_k_declarations_conflict_with_an_exact_or_millions_choice(alice, title):
    """These three used to be missed by the importer, so an owner choosing exact units was accepted ($40.00)."""
    env, client, tmp_path = alice
    for chosen in (EXACT, MILLIONS):
        response = env.upload(client, statement(title=title, sales="40.00", cogs="15.00", rent="6.00"), units=chosen)
        html = text(response)
        assert response.status_code == 400 and "Fix the problems marked Must fix." in html  # M5.2: refused on the check page
    assert saved_nothing(env, tmp_path)


@pytest.mark.parametrize("title", ["K Studio Kitchen", "Sample Co (Kitchen)", "Park Avenue Cafe, OK", "Sample Co, USD (KB)", "Sample Co $Kitchen"])
def test_an_unrelated_letter_k_in_the_title_does_not_change_the_units(alice, title):
    env, client, tmp_path = alice
    env.report_id(env.upload(client, statement(title=title), units=EXACT))
    assert stored_figures(tmp_path)["net_revenue"] == "40000.00"  # exact units, untouched by the K


# ---------------------------------------------------------------- 9, 10, 11: layouts, ambiguity, and nothing saved on a stop


def test_valid_alternative_layouts_still_work_with_a_choice(alice):
    env, client, tmp_path = alice
    env.report_id(env.upload(client, ALT_LAYOUT, units=EXACT))
    assert stored_figures(tmp_path)["net_revenue"] == "40000.00"


def test_ambiguous_totals_still_require_clarification_whatever_the_units(alice):
    env, client, tmp_path = alice
    for chosen in (EXACT, THOUSANDS, MILLIONS):
        response = env.upload(client, AMBIGUOUS_TOTAL, units=chosen)
        assert response.status_code == 400 and "Answer the questions marked required." in text(response)
    assert saved_nothing(env, tmp_path)


def test_rejected_and_needs_clarification_create_no_workspace_and_no_report(alice):
    env, client, tmp_path = alice
    assert env.upload(client, JUNK, units=EXACT).status_code == 422  # REJECTED
    assert env.upload(client, AMBIGUOUS_TOTAL, units=EXACT).status_code == 400  # NEEDS_CLARIFICATION: refused at analyse
    assert env.upload(client, statement(title="Co (in thousands)", sales="1", cogs="1", rent="1"), units=EXACT).status_code == 400
    assert env.upload(client, statement(), units=None).status_code == 400
    assert saved_nothing(env, tmp_path) and env.model.calls == []


# ---------------------------------------------------------------- 12: ownership is unchanged


def test_ownership_is_unchanged_by_the_unit_choice(tmp_path):
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    report_id = env.report_id(env.upload(alice, statement(sales="40.00", cogs="15.00", rent="6.00"), units=THOUSANDS))
    assert bob.get(f"/financials/reports/{report_id}").status_code == 404
    assert "Sample Co" not in text(bob.get("/financials"))
    forged = env.upload(bob, statement(), units=THOUSANDS, label="Bob books")
    assert env.report_id(forged) != report_id
    with sqlite3.connect(tmp_path / "books.db") as conn:
        owners = {row[0] for row in conn.execute("SELECT owner_id FROM reports")}
    assert owners == {"id-alice@test.co", "id-bob@test.co"}

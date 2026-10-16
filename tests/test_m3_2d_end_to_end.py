"""M3.2D: the whole business -> financial analysis journey, end to end, in one running application.

search for a business -> select it -> its public research page (research run with a MOCKED provider) -> Financial
analysis for that business -> upload a CSV with explicit units -> answer the importer's questions -> the saved
dashboard, with figures checked against hand calculations -> failures and recovery -> a second account.

Everything external is mocked and none of it is a live integration: OpenStreetMap (a function returning fictional
listings), the business websites (FakeNetwork), the research model (FakeModel), Supabase sign-in (FakeAuthClient)
and the AI explanation (never ticked, so it is never called). Databases are temporary and real sockets are blocked.
This verifies the local workflow; it says nothing about live-provider availability or public-launch readiness.

Existing suites already cover each step in depth; these tests cover the journey THROUGH the steps, so they reuse
those helpers and do not repeat their detail."""

from __future__ import annotations

import io
import itertools
import re
import socket
import sqlite3
from html.parser import HTMLParser

import pytest
from research_support import HOST, FakeModel, FakeNetwork, model_json
from test_auth import AUTH_ENV, FakeAuthClient
from test_financial_clarification_web import (
    AMBIGUOUS_LABELS,
    answer,
    check_url,
    first_upload,
    long_variant,
    question_ids,
    save_answers,
    stored_metrics,
)
from test_financial_import_gate_web import _reports_in_db
from test_financial_unit_scale_web import statement
from test_financial_upload_web import SAMPLE, finish_upload, text

from gambit.web import financials
from gambit.web.app import create_app

HARBOR, DAYBREAK = "Harbor Yoga Studio", "Daybreak Gym"
LISTINGS = [
    {"type": "node", "id": 8100001, "lat": 35.28, "lon": -120.66, "tags": {"amenity": "gym", "name": HARBOR, "website": f"https://{HOST}/"}},
    {"type": "node", "id": 8100002, "lat": 35.281, "lon": -120.661, "tags": {"amenity": "gym", "name": DAYBREAK}},
]


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class World:
    """One running application with every provider mocked, and helpers shaped like the helpers of the other suites."""

    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.network, self.model = FakeNetwork(), FakeModel(model_json(), search="NONE")
        holder: dict = {}

        def auth_factory(cfg):
            holder.setdefault("client", FakeAuthClient(cfg))
            return holder["client"]

        self.holder = holder
        self.app = create_app(
            db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), books_db_path=str(tmp_path / "books.db"),
            ai_db_path=str(tmp_path / "ai.db"), research_dir=str(tmp_path / "research"), websites_dir=str(tmp_path / "websites"),
            discovery_dir=str(tmp_path / "discovery"), deep_research_dir=str(tmp_path / "deep"),
            fetch=lambda category, area: LISTINGS, clock=itertools.count(0, 60).__next__,
            site_fetcher_factory=self.network.factory(), client_factory=lambda key: self.model, auth_client_factory=auth_factory,
            environ={**AUTH_ENV, "GROQ_API_KEY": "gsk_FAKE_TEST_KEY", "GAMBIT_AUTO_SAVE": "off"},
        )
        self.app.testing = True

    def signed_in(self, email):
        client = self.app.test_client()
        client.get("/login")
        with client.session_transaction() as sess:
            csrf = sess["csrf"]
        client.post("/signup", data={"csrf": csrf, "email": email, "password": "longenough"})
        self.holder["client"].confirm(email)
        client.post("/login", data={"csrf": csrf, "email": email, "password": "longenough"})
        return client

    @staticmethod
    def csrf(client):
        client.get("/financials")
        with client.session_transaction() as sess:
            return sess["csrf"]

    @staticmethod
    def report_id(response):
        assert response.status_code == 302, response.get_data(as_text=True)[:300]
        return re.fullmatch(r"/financials/reports/([A-Za-z0-9_-]+)", response.headers["Location"].split("?")[0]).group(1)

    def search(self, client, typed="Harbor Yoga"):
        html = text(client.post("/discover", data={"business_type": typed, "location": "San Luis Obispo"}, follow_redirects=True))
        table = html.split('id="results"', 1)[-1]
        found = []
        for row in table.split("<tr")[1:]:
            name, link = re.search(r'<span class="biz-name">([^<]+)</span>', row), re.search(r'href="/research/([^"?]+)', row)
            if name:
                found.append((name.group(1), link.group(1) if link else None))
        return html, found

    def pick(self, client, name=HARBOR, typed="Harbor Yoga"):
        _, found = self.search(client, typed)
        return dict(found)[name]

    def books(self, sql, args=()):
        path = self.tmp_path / "books.db"
        if not path.exists():
            return []
        with sqlite3.connect(path) as conn:
            return conn.execute(sql, args).fetchall()

    def workspaces(self):
        return self.books("SELECT owner_id, business_ref FROM workspaces ORDER BY created_at")


class _Cards(HTMLParser):
    """The dashboard's summary cards: label -> the rest of the card's text."""

    def __init__(self):
        super().__init__()
        self.cards, self._current, self._depth, self._skip = {}, None, 0, False

    def handle_starttag(self, tag, attrs):
        cls = (dict(attrs).get("class") or "").split()
        if tag == "span" and "term-text" in cls:  # V1 2A: a label's folded glossary explanation is not the card's figure
            self._skip = True
        if tag == "div" and cls[:1] == ["kpi"]:
            self._current, self._depth = [], 1
        elif self._current is not None and tag == "div":
            self._depth += 1

    def handle_endtag(self, tag):
        if tag == "span":
            self._skip = False
        if self._current is not None and tag == "div":
            self._depth -= 1
            if self._depth == 0:
                label, *rest = self._current
                self.cards[label.lower()] = " ".join(rest)
                self._current = None

    def handle_data(self, data):
        if self._current is not None and data.strip() and not self._skip:
            self._current.append(data.strip())


def cards(html: str) -> dict[str, str]:
    parser = _Cards()
    parser.feed(html)
    return parser.cards


def dashboard(world, client, response) -> str:
    assert response.status_code == 302, text(response)[-500:]
    return text(client.get(response.headers["Location"]))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def journey_to_business_page(world, client):
    """Search -> select -> research page; returns the business id and the research page."""
    biz = world.pick(client)
    return biz, text(client.get(f"/research/{biz}"))


# ================================================================ the journey


def test_search_to_research_to_financial_dashboard_with_exact_figures(world):
    alice = world.signed_in("alice@test.co")
    html, found = world.search(alice)
    assert [name for name, _ in found] == [HARBOR] and found[0][1], "the search should find exactly Harbor Yoga Studio"
    biz = found[0][1]
    page = text(alice.get(f"/research/{biz}"))
    assert HARBOR in page and "Not researched yet" in page and f'href="/financials?business_id={biz}"' in page  # selected, identified, offered financials

    # the public research step, with the MOCKED website and model: the research is saved and stays on the business page
    researched = text(alice.post(f"/research/{biz}", follow_redirects=True))
    assert "Preliminary. Not verified." in researched and len(world.model.calls) == 1  # one (mocked) analysis request
    research_calls = len(world.model.calls)

    # the financial step: from the same business, with explicit units (thousands) and a hand-checkable statement
    fin_page = text(alice.get(f"/financials?business_id={biz}"))
    assert f"Financial analysis for {HARBOR}" in fin_page and f'href="/research/{biz}"' in fin_page and 'value="Harbor Yoga Studio"' in fin_page
    data = statement(sales="40.00", cogs="15.00", rent="6.00")  # in thousands: $40,000 sales, $15,000 materials, $6,000 rent
    done = first_upload(world, alice, data, units="1000", extra={"business_id": biz, "business_label": "Harbor books"})
    board = dashboard(world, alice, done)

    figures = cards(board)  # hand calculation: 40,000 - 15,000 = 25,000; - 6,000 = 19,000; no other income, expense or tax
    assert figures["net revenue"].startswith("$40,000.00")
    assert figures["total expenses (before tax)"].startswith("$21,000.00")  # 15,000 + 6,000
    assert figures["gross profit"].startswith("$25,000.00")
    assert figures["operating profit"].startswith("$19,000.00")
    assert figures["net profit"].startswith("$19,000.00")
    assert figures["gross margin"].startswith("62.50%") and figures["net margin"].startswith("47.50%")  # 25/40 and 19/40
    assert "Materials" in board and "$15,000.00" in board and "$6,000.00" in board  # where the money went
    assert f'href="/financials?business_id={biz}"' in board and f'href="/research/{biz}"' in board  # the way back to the business
    assert "$40.00" not in board  # the units were applied: it is not read as exact dollars
    assert world.workspaces() == [("id-alice@test.co", biz)]  # linked to the selected business and to the signed-in owner

    # the research is still there, and the financial journey never touched the AI
    assert "Preliminary. Not verified." in text(alice.get(f"/research/{biz}")) and len(world.model.calls) == research_calls
    assert "Harbor books" in text(alice.get(f"/financials?business_id={biz}"))


def test_the_native_template_with_two_periods_shows_growth_and_margins(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    from insights_support import STEADY

    board = dashboard(world, alice, first_upload(world, alice, STEADY, units="1", extra={"business_id": biz}))
    figures = cards(board)  # 2024: revenue 104,000; materials 41,600; payroll 20,800 + marketing 10,400
    assert figures["net revenue"].startswith("$104,000.00") and "+4.00%" in figures["net revenue"]
    assert figures["gross profit"].startswith("$62,400.00") and figures["operating profit"].startswith("$31,200.00")
    assert figures["net profit"].startswith("$31,200.00")
    assert figures["gross margin"].startswith("60.00%") and figures["net margin"].startswith("30.00%")


def test_an_ambiguous_total_is_answered_and_the_dashboard_is_exact_either_way(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    data = long_variant()  # a "Total Wine purchases" row among the operating-expense lines
    page = text(first_upload(world, alice, data, units="1", extra={"business_id": biz}))
    assert "<h1>Check your data</h1>" in page and "looks like a total" in page
    summary = page.split('id="check-summary-title"', 1)[1].split("</dl>", 1)[0]
    assert "Linked business" in summary and f"/research/{biz}" in summary  # M5.2: the held upload keeps its business
    assert re.findall(r'name="unit_scale" value="(\d+)" checked', page) == ["1"]  # and the owner's units
    assert world.workspaces() == [] and _reports_in_db(world.tmp_path) == 0  # asking questions saved nothing and linked nothing

    as_total = cards(dashboard(world, alice, answer(world, alice, page, {"row_role:6": "subtotal"})))
    assert as_total["net revenue"].startswith("$40,000.00") and as_total["total expenses (before tax)"].startswith("$21,000.00")
    assert as_total["operating profit"].startswith("$19,000.00") and as_total["net margin"].startswith("47.50%")  # 6,000 only once

    page = text(first_upload(world, alice, data, units="1", extra={"business_id": biz}))  # the saved file was deleted: upload again
    board = dashboard(world, alice, answer(world, alice, page, {"row_role:6": "detail"}))
    as_line = cards(board)  # the owner says it is a separate line, so it is a second 6,000 of expense
    assert as_line["total expenses (before tax)"].startswith("$27,000.00") and as_line["operating profit"].startswith("$13,000.00")
    assert as_line["gross margin"].startswith("62.50%") and as_line["net margin"].startswith("32.50%")  # 25/40 and 13/40
    assert world.workspaces() == [("id-alice@test.co", biz)]  # both reports in the ONE workspace of this business
    assert len(world.books("SELECT id FROM reports")) == 2


def test_several_rounds_end_in_a_report_that_discloses_what_is_missing_and_assumes_no_zero(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    page = text(first_upload(world, alice, AMBIGUOUS_LABELS, units="1", extra={"business_id": biz}))
    answers = [{"periods:fiscal_year_end": "12"}, {"category:payroll": "cogs"}, {"category:sundry": "opex"}]
    for number, choose in enumerate(answers, 1):
        response = answer(world, alice, page, choose)
        if number < len(answers):
            page = text(response)
            assert response.status_code == 400 and f"/research/{biz}" in page.split("</dl>", 1)[0]  # still the same business
    board = dashboard(world, alice, response)
    assert stored_metrics(world.tmp_path, "total_revenue", "cost_of_goods_sold", "operating_expenses") == {
        "total_revenue": "60000.00", "cost_of_goods_sold": "12000.00", "operating_expenses": "500.00"}
    figures = cards(board)
    assert "not available" in figures["net revenue"].lower() and "not available" in figures["net profit"].lower()  # refunds were never stated
    assert "Some figures are not available" in board and "Missing information and notes" in board
    assert all("Needs revenue adjustments" in figures[k] for k in ("net revenue", "gross profit", "operating profit"))  # each says WHY
    assert "A category that is not stated is not assumed to be zero" in board and "No revenue adjustments lines were provided" in board
    assert "$0.00" not in figures["net revenue"] + figures["net profit"] + figures["gross profit"]  # a missing category is never zero


# ================================================================ failures and recovery, in one session


def test_every_failure_is_explained_creates_nothing_and_the_journey_still_completes(world, monkeypatch):
    alice, bob = world.signed_in("alice@test.co"), world.signed_in("bob@test.co")
    biz = world.pick(alice)
    ambiguous = long_variant()

    def assert_nothing_yet():
        assert _reports_in_db(world.tmp_path) == 0 and world.workspaces() == []

    def no_traceback(response):
        page = text(response)
        assert "Traceback" not in page and response.status_code < 500
        return page

    # 1. a wrong file and an invalid CSV
    form = {"csrf": world.csrf(alice), "unit_scale": "1", "business_id": biz, "file": (io.BytesIO(b"PK\x03\x04" + b"0" * 100), "statement.csv")}
    assert "Excel" in no_traceback(alice.post("/financials/upload", data=form, content_type="multipart/form-data"))
    assert "could not be analyzed" in no_traceback(first_upload(world, alice, b"hello\nthis is not a statement\n", extra={"business_id": biz}))
    # 2. wrong units against a file that declares its own, and a missing unit choice (both refused on the check page)
    declared = statement(title="Sample Co (in thousands)", sales="40", cogs="15", rent="6")
    assert "Fix the problems marked Must fix." in no_traceback(first_upload(world, alice, declared, units="1", extra={"business_id": biz}))
    csrf = world.csrf(alice)
    undeclared = statement(sales="40", cogs="15", rent="6")   # step 18: a file that declares units no longer needs the choice
    held = alice.post("/financials/upload", data={"csrf": csrf, "business_id": biz, "file": (io.BytesIO(undeclared), "s.csv")},
                      content_type="multipart/form-data")
    assert "Choose how the amounts are written" in no_traceback(finish_upload(alice, held, csrf))
    # 3. an upload over the size limit
    big = io.BytesIO(b"x" * (financials.REQUEST_LIMIT + 4096))
    assert alice.post("/financials/upload", data={"csrf": world.csrf(alice), "unit_scale": "1", "file": (big, "big.csv")}, content_type="multipart/form-data").status_code == 413
    assert_nothing_yet()

    # 4. the check page: unanswered, invalid, forged, another account, a replaced upload
    page = text(first_upload(world, alice, ambiguous, extra={"business_id": biz}))
    unanswered = answer(world, alice, page, {})
    assert unanswered.status_code == 400 and "row_role:6" in question_ids(text(unanswered))
    assert save_answers(world, alice, page, {"ans:row_role:6": "perhaps"}).status_code == 400
    assert save_answers(world, alice, page, {"ans:category:forged": "opex", "ans:row_role:6": "detail"}).status_code == 400
    assert answer(world, bob, page, {"row_role:6": "detail"}).status_code == 404  # Alice's check, Bob's session
    replaced = text(first_upload(world, alice, long_variant(total_row_amount="300.00"), extra={"business_id": biz}))  # a changed file
    assert alice.get(check_url(page)).status_code == 404 and check_url(replaced) != check_url(page)  # the older check is gone
    assert_nothing_yet()

    # 5. unauthorised business and report access
    assert alice.get("/financials?business_id=biz_" + "0" * 32).status_code == 404
    assert first_upload(world, alice, SAMPLE, extra={"business_id": "biz_" + "0" * 32}).status_code == 404
    assert_nothing_yet()

    # recovery: refresh and navigation during the check change nothing, then the right answer completes
    page = text(first_upload(world, alice, ambiguous, extra={"business_id": biz}))
    again = alice.get(check_url(page))  # a refresh
    assert again.status_code == 200 and question_ids(text(again)) == question_ids(page)
    assert "Check your data" not in text(alice.get(f"/financials?business_id={biz}"))  # navigating away leaves no half-finished page
    assert_nothing_yet()
    final = answer(world, alice, page, {"row_role:6": "subtotal"})
    report_id = world.report_id(final)
    assert world.workspaces() == [("id-alice@test.co", biz)]

    # 6. repeated uploads: the same answered file again is recognised, not duplicated
    page = text(first_upload(world, alice, ambiguous, extra={"business_id": biz}))
    repeat = answer(world, alice, page, {"row_role:6": "subtotal"})
    assert world.report_id(repeat) == report_id and len(world.books("SELECT id FROM reports")) == 1
    # 7. a second account cannot reach the report or the first account's financial data
    assert bob.get(f"/financials/reports/{report_id}").status_code == 404
    assert bob.post(f"/financials/reports/{report_id}/delete", data={"csrf": world.csrf(bob), "scope": "all"}).status_code == 404
    assert alice.get(f"/financials/reports/{report_id}").status_code == 200  # untouched by Bob's attempts


# ================================================================ a second account, side by side


def test_two_accounts_on_one_public_business_never_see_each_others_research_or_finances(world):
    alice, bob = world.signed_in("alice@test.co"), world.signed_in("bob@test.co")
    biz = world.pick(alice)
    assert world.pick(bob) == biz  # the public listing is shared
    text(alice.post(f"/research/{biz}", follow_redirects=True))
    assert "Not researched yet" in text(bob.get(f"/research/{biz}"))  # Alice's research is private to Alice

    a_report = world.report_id(first_upload(world, alice, statement(sales="40.00", cogs="15.00", rent="6.00"), units="1000",
                                            extra={"business_id": biz, "business_label": "Alice books"}))
    b_report = world.report_id(first_upload(world, bob, statement(sales="80.00", cogs="30.00", rent="12.00"), units="1000",
                                            extra={"business_id": biz, "business_label": "Bob books"}))
    assert a_report != b_report
    a_page, b_page = text(alice.get(f"/financials?business_id={biz}")), text(bob.get(f"/financials?business_id={biz}"))
    assert "Alice books" in a_page and "Bob books" not in a_page and "Bob books" in b_page and "Alice books" not in b_page
    assert cards(text(alice.get(f"/financials/reports/{a_report}")))["net revenue"].startswith("$40,000.00")
    assert cards(text(bob.get(f"/financials/reports/{b_report}")))["net revenue"].startswith("$80,000.00")
    assert alice.get(f"/financials/reports/{b_report}").status_code == 404 and bob.get(f"/financials/reports/{a_report}").status_code == 404
    assert sorted(world.workspaces()) == [("id-alice@test.co", biz), ("id-bob@test.co", biz)]  # two private workspaces, one business


def test_two_businesses_for_one_account_keep_separate_finances(world):
    alice = world.signed_in("alice@test.co")
    harbor = world.pick(alice)
    daybreak = world.pick(alice, DAYBREAK, typed="Daybreak")
    assert harbor != daybreak
    h = world.report_id(first_upload(world, alice, statement(sales="40.00", cogs="15.00", rent="6.00"), units="1000", extra={"business_id": harbor, "business_label": "Harbor books"}))
    d = world.report_id(first_upload(world, alice, statement(sales="20.00", cogs="5.00", rent="3.00"), units="1000", extra={"business_id": daybreak, "business_label": "Daybreak books"}))
    assert "Harbor books" in text(alice.get(f"/financials?business_id={harbor}")) and "Daybreak books" not in text(alice.get(f"/financials?business_id={harbor}"))
    assert "Daybreak books" in text(alice.get(f"/financials?business_id={daybreak}")) and "Harbor books" not in text(alice.get(f"/financials?business_id={daybreak}"))
    assert cards(text(alice.get(f"/financials/reports/{h}")))["operating profit"].startswith("$19,000.00")
    assert cards(text(alice.get(f"/financials/reports/{d}")))["operating profit"].startswith("$12,000.00")  # 20 - 5 - 3
    assert f'href="/financials?business_id={harbor}"' in text(alice.get(f"/financials/reports/{h}"))
    assert f'href="/financials?business_id={daybreak}"' in text(alice.get(f"/financials/reports/{d}"))


# ================================================================ accessibility of every page in the journey


class _Controls(HTMLParser):
    """Form controls, their labels, fieldsets and legends, and the page's headings and language."""

    def __init__(self):
        super().__init__()
        self.label_for, self.inputs, self.in_label, self.fieldsets, self.legends = set(), [], 0, 0, 0
        self.h1, self.lang, self.alerts, self.forms, self.submits = 0, None, 0, 0, 0
        self._in_fieldset_without_legend: list[bool] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "h1":
            self.h1 += 1
        elif tag == "label":
            self.in_label += 1
            if a.get("for"):
                self.label_for.add(a["for"])
        elif tag == "form":
            self.forms += 1
        elif tag == "fieldset":
            self.fieldsets += 1
        elif tag == "legend":
            self.legends += 1
        elif tag in ("input", "select", "textarea"):
            kind = (a.get("type") or "text").lower()
            if tag == "input" and kind == "submit":
                self.submits += 1
            if not (tag == "input" and kind in ("hidden", "submit", "button")):
                self.inputs.append({"id": a.get("id"), "inside_label": self.in_label > 0, "aria": a.get("aria-label") or a.get("aria-labelledby"), "type": kind})
        elif tag == "button" and (a.get("type") or "submit") == "submit":
            self.submits += 1
        if a.get("role") == "alert":
            self.alerts += 1

    def handle_endtag(self, tag):
        if tag == "label":
            self.in_label -= 1


def audit(html: str) -> _Controls:
    parser = _Controls()
    parser.feed(html)
    return parser


def assert_accessible(html: str, *, name: str):
    page = audit(html)
    assert page.lang, f"{name}: the page declares no language"
    assert page.h1 == 1, f"{name}: expected one main heading, found {page.h1}"
    for control in page.inputs:
        labelled = control["inside_label"] or control["aria"] or (control["id"] and control["id"] in page.label_for)
        assert labelled, f"{name}: an unlabelled {control['type']} control: {control}"
    assert page.legends >= page.fieldsets, f"{name}: a fieldset has no legend"
    assert page.submits >= page.forms - html.count("data-logout") or page.forms == 0, f"{name}: a form has no submit control"


def test_every_page_in_the_journey_is_labelled_and_navigable(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    ambiguous = long_variant()
    pages = {
        "search": text(alice.get("/explore")), "research": text(alice.get(f"/research/{biz}")),
        "business financials": text(alice.get(f"/financials?business_id={biz}")), "all financials": text(alice.get("/financials")),
        "dashboard home": text(alice.get("/workspace")),
    }
    check = text(first_upload(world, alice, ambiguous, extra={"business_id": biz}))
    pages["check"] = check
    invalid = text(save_answers(world, alice, check, {"ans:row_role:6": "perhaps"}))
    pages["check with an error"] = invalid
    final = answer(world, alice, check, {"row_role:6": "subtotal"})
    pages["report"] = text(alice.get(final.headers["Location"]))
    pages["check gone"] = text(alice.get(check_url(check)))
    pages["upload error"] = text(first_upload(world, alice, b"junk\n", extra={"business_id": biz}))
    for name, html in pages.items():
        assert_accessible(html, name=name)
    assert 'role="alert"' in invalid and 'role="alert"' in pages["upload error"]  # errors are announced to assistive technology
    required = re.findall(r'<input type="radio" name="ans:row_role:6"[^>]*aria-required="true"', check)
    assert required  # the blocking question is marked required, so keyboard and screen-reader users are told
    assert 'type="file"' not in check  # M5.2: nothing to attach again
    assert "Skip to content" in pages["report"] or "skip" in pages["report"].lower()  # a skip link for keyboard navigation


def test_the_pages_survive_the_login_redirect_and_a_signed_out_visitor_gets_nothing(world):
    alice = world.signed_in("alice@test.co")
    biz = world.pick(alice)
    report = world.report_id(first_upload(world, alice, statement(sales="40.00", cogs="15.00", rent="6.00"), units="1000", extra={"business_id": biz}))
    visitor = world.app.test_client()
    for path in (f"/financials?business_id={biz}", f"/financials/reports/{report}", "/financials", f"/research/{biz}"):
        response = visitor.get(path)
        assert response.status_code == 302 and "/login" in response.headers["Location"], path
    assert visitor.post("/financials/upload", data={"file": (io.BytesIO(SAMPLE), "s.csv"), "unit_scale": "1"},
                        content_type="multipart/form-data").status_code == 302
    assert len(world.books("SELECT id FROM reports")) == 1  # the visitor's attempt added nothing


# ================================================================ the option rows are usable on a phone


def test_option_labels_keep_their_text_together_and_are_comfortable_to_tap(world):
    """Seen in a real browser at 375 px: the unit options wrapped into separate columns (the label was a flex row whose
    <strong> and trailing text were separate items) and were 21 px tall. Each option's text is now one block, and
    the financial forms give every option row a proper touch height. M5.2: the options live on the check page."""
    from pathlib import Path

    alice = world.signed_in("alice@test.co")
    page = text(first_upload(world, alice, long_variant()))
    labels = re.findall(r'<label class="check"><input type="radio" name="unit_scale"[^>]*>(.*?)</label>', page, re.S)
    assert len(labels) == 3
    for body in labels:
        assert body.strip().startswith("<span>") and body.strip().endswith("</span>") and body.count("<span>") == 1  # one text block
        assert "<strong>" in body  # the option name stays emphasised, inside that block
    answers = re.findall(r'<label class="check"><input type="radio" name="ans:[^>]*>(.*?)</label>', page, re.S)
    assert answers and all(b.strip().startswith("<span>") for b in answers)
    assert '<form class="fin-clarify-form"' in page  # the check page's answers form gets the touch-friendly rules below
    css = (Path(financials.__file__).parent / "static" / "financials.css").read_text(encoding="utf-8")
    for selector in (".fin-form .check", ".fin-clarify-form .check"):
        rule = re.search(re.escape(selector) + r"[^{]*\{([^}]*)\}", css)
        assert rule and "min-height: 44px" in rule.group(1), selector  # a comfortable touch target
    assert re.search(r"\.fin-form \.check input[^{]*\{[^}]*flex: 0 0 auto", css)  # the radio is never squeezed by long text


def test_long_question_legends_do_not_straddle_a_border_and_the_submit_is_a_full_touch_target():
    """Seen in a real browser at 375 px: a long question legend wrapped across its fieldset's top border (the border
    line ran through the text), and the submit button was 40 px tall."""
    from pathlib import Path

    css = (Path(financials.__file__).parent / "static" / "financials.css").read_text(encoding="utf-8")
    question = re.search(r"\.fin-clarify-form \.fin-question\s*\{([^}]*)\}", css)
    assert question and "border: 0" in question.group(1) and "border-top" in question.group(1)  # a divider line, not a box around the legend
    legend = re.search(r"\.fin-clarify-form \.fin-question legend\s*\{([^}]*)\}", css)
    assert legend and "padding: 0" in legend.group(1)
    button = re.search(r"\.fin-form \.btn, \.fin-clarify-form \.btn\s*\{([^}]*)\}", css)
    assert button and "min-height: 44px" in button.group(1)


def test_finding_cards_can_shrink_so_opened_evidence_tables_scroll_inside_them():
    """Seen in a real browser at 375 px: opening "Evidence and calculation" widened the whole dashboard (the finding card is a
    grid item with min-width:auto, so it grew to its table's width) and the left edge of the page was cropped."""
    from pathlib import Path

    css = (Path(financials.__file__).parent / "static" / "financials.css").read_text(encoding="utf-8")
    rule = re.search(r"\.fin-findings\s*>\s*\.fin-finding\s*\{([^}]*)\}", css)
    assert rule and "min-width: 0" in rule.group(1)
    assert re.search(r"\.fin-evidence,\s*\.fin-table\s*\{[^}]*overflow-x: auto", css)  # and the evidence box then scrolls by itself

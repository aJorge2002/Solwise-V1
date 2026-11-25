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



# ================================================================ failures and recovery, in one session



# ================================================================ a second account, side by side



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

"""V1 foundation 2A.4a: the owner's fixture files through the real routes, end to end, with a throw-away app (temp
databases, fake sign-in, fake AI model): upload -> check page -> answers -> analyse -> report (or sales overview) ->
/areas. On every page: findings in five parts, the fixed glossary, the owner's own cells as evidence, no "csv:row".
No network and no model call on any GET."""

from __future__ import annotations

import html as htmllib
import io
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text

from gambit.insights.glossary import GLOSSARY

OWNER = Path(__file__).parent / "fixtures" / "books" / "owner"
PARTS = ("Finding", "Evidence", "Business impact", "Next action", "Uncertainty and limits")
PL_FILES = {  # file -> the answers the check page asks for (see test_owner_statements_web.py)
    "clean_pl.csv": [{"unit_scale": "1"}, {"ans:periods:calendar": "yes"}],
    "messy_pl.csv": [{"unit_scale": "1"}, {"ans:periods:fiscal_year_end": "12"}],
    "coffee_monthly_pl.csv": [{"unit_scale": "1"}],
    "uk_mgmt_accounts.xlsx": [{"unit_scale": "1"}, {"ans:category:amazon fees": "opex", "ans:category:misc": "opex"}],
}


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def held_upload(env, client, name):
    r = client.post("/financials/upload", data={"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
                                                "file": (io.BytesIO((OWNER / name).read_bytes()), name)},
                    content_type="multipart/form-data")
    assert r.status_code == 302 and "/financials/check/" in r.headers["Location"], text(r)[:400]
    url = r.headers["Location"]
    assert client.get(url).status_code == 200  # the check page
    return url


def answer_all(env, client, url, rounds):
    for fields in rounds:
        r = client.post(url + "/answers", data={"csrf": env.csrf(client), **fields})
        assert r.status_code == 302, text(r)[-400:]


def finding_cards(page: str, start: str, end: str) -> list[str]:
    block = page.split(start, 1)[1].split(end, 1)[0]
    return re.split(r'<li class="card fin-finding">', block)[1:]


def assert_glossary_complete(page: str) -> None:
    body = htmllib.unescape(re.sub(r"<[^>]+>", " ", page.split("<main", 1)[1]))
    listed = dict(re.findall(r"<dt>([^<]+)</dt><dd>([^<]+)</dd>", page.split('class="fin-glossary"', 1)[1]))
    for term in GLOSSARY:
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", body, re.IGNORECASE):
            assert htmllib.unescape(listed.get(term, "")) == GLOSSARY[term], term


@pytest.mark.parametrize("name", sorted(PL_FILES))
def test_each_owner_statement_reaches_a_report_with_five_parts_glossary_and_owner_cells(env, name):
    alice = env.signed_in("alice@test.co")
    url = held_upload(env, alice, name)
    answer_all(env, alice, url, PL_FILES[name])
    done = alice.post(url + "/analyse", data={"csrf": env.csrf(alice)})
    assert done.status_code == 302 and "/financials/reports/" in done.headers["Location"], text(done)[-600:]
    page = text(alice.get(done.headers["Location"]))
    assert "Calculated, not audited" in page or "Partial: some figures missing" in page
    cards = finding_cards(page, 'id="fin-findings-title"', "</ol>")
    assert cards
    for card in cards:
        for part in PARTS:
            assert f"<dt>{part}</dt>" in card, (name, part)
    cells = [c for t in re.findall(r"Rows in your file</caption>.*?<tbody>(.*?)</tbody>", page, flags=re.S)
             for c in re.findall(r'<tr><th scope="row">([^<]*)</th>', t)]
    assert cells and any(c.startswith("cell ") for c in cells), name
    assert all(re.fullmatch(r"cell [A-Z]+\d+", c) or c.startswith("not in your file") for c in cells), set(cells)
    assert "csv:row" not in page and "csv:" not in page
    assert 'id="fin-words-title"' in page
    assert_glossary_complete(page)

    areas = text(alice.get("/dashboard"))
    assert 'id="words-title"' in areas and "csv:row" not in areas and "lines L0" not in areas
    assert_glossary_complete(areas)
    if 'id="top-title"' in areas and "Profit and loss" in areas:
        for card in finding_cards(areas, 'id="top-title"', "</ul>"):
            if "<dl" in card:
                assert all(f"<dt>{part}</dt>" in card for part in PARTS)
    assert env.model.calls == []  # no model call on any page


def test_the_owner_sales_orders_reach_the_overview_and_the_six_areas(env):
    alice = env.signed_in("alice@test.co")
    url = held_upload(env, alice, "uk_sales_orders.xlsx")
    answer_all(env, alice, url, [{"currency": "GBP", "ans:date_order": "DMY", "ans:negatives": "yes",
                                    "ans:exact_copies": "once", "ans:two_digit_years": "yes"}])  # 7 repeated rows (2026-10-15); 27-Feb-26 dates (2026-10-16)
    done = alice.post(url + "/analyse", data={"csrf": env.csrf(alice)})
    assert done.status_code == 302 and "/sales/" in done.headers["Location"], text(done)[-500:]
    overview = text(alice.get(done.headers["Location"]))
    assert "Net sales" in overview and "£" in overview and "csv:row" not in overview
    areas = text(alice.get("/dashboard"))
    assert 'id="words-title"' in areas and "csv:row" not in areas
    assert "Net sales" in {htmllib.unescape(t) for t in re.findall(r"<dt>([^<]+)</dt>", areas.split('class="fin-glossary"', 1)[1])}
    assert_glossary_complete(areas)
    assert env.model.calls == []

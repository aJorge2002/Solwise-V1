"""The public Apple example: a five-step questionnaire (/demo/apple), its summary and dashboard.

Every step is server-rendered from the address (``?step=&guess=``), so each state is a plain
link: it works without JavaScript and every state is testable here. No sign-in, no network, no
model: ``block_network`` fails the test if anything tries to connect."""

from __future__ import annotations

import re

import pytest
from markupsafe import escape

from gambit.finance import apple_example as apple
from gambit.web import apple_story
from test_financial_upload_web import FinEnv as AuthEnv
from test_web_app import Env, block_network

PDF_2025 = "https://s2.q4cdn.com/470004039/files/doc_earnings/2025/q4/filing/10K-Q4-2025-as-filed.pdf"
SEC_2025 = "https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm"
GUESSES = {1: "growth", 2: "yes", 3: "products", 4: "services", 5: "no"}
WRONG = {2: "no", 3: "services", 4: "iphone", 5: "yes"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


def main_of(html):
    return html.split('<main id="main"', 1)[1].split("</main>", 1)[0]


def page(env, path):
    status, html = env.page(path)
    assert status == 200, path
    return html, main_of(html)


def current_step(body):
    return re.findall(r'<li[^>]*aria-current="step"[^>]*>', body)


def option_links(body):
    return re.findall(r'<a [^>]*class="opt[^"]*"[^>]*href="([^"]+)"', body)


# ---------------------------------------------------------------- the route and the layout


def test_the_apple_example_is_public_and_has_no_sidebar(env):
    html, body = page(env, "/demo/apple")
    assert 'class="ui-side ui-frame"' not in html and 'data-fx-nav' in html   # 2026-12-09: the flagship nav
    assert html.count("<h1") == 1
    assert "Apple Historical Financial Demo" in body


def test_the_example_needs_no_sign_in_even_when_accounts_are_on(tmp_path):
    env = AuthEnv(tmp_path)
    client = env.app.test_client()
    for path in ("/demo/apple", "/demo/apple?step=3&guess=show", "/demo/apple/summary", "/demo/apple/dashboard"):
        response = client.get(path)
        assert response.status_code == 200, path


def test_the_first_step_is_a_question_with_choices_not_an_article(env):
    _, body = page(env, "/demo/apple")
    assert "What would you like to find out about Apple?" in body
    assert option_links(body) == [f"/demo/apple?step=1&amp;guess={k}" for k in ("growth", "mix", "change")]
    assert 'class="answer-block' not in body  # nothing is revealed before a choice


def test_there_are_exactly_five_steps_and_the_progress_matches_the_visible_step(env):
    assert len(apple_story.stages()) == 5
    for n in range(1, 6):
        _, body = page(env, f"/demo/apple?step={n}")
        steps = re.findall(r'<li class="prog-step', body)
        assert len(steps) == 5, n
        current = current_step(body)
        assert len(current) == 1 and f'data-step="{n}"' in current[0], n
        assert f"Step {n} of 5" in body


# ---------------------------------------------------------------- reveal, feedback, navigation


@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_each_question_offers_a_show_me_option(env, n):
    _, body = page(env, f"/demo/apple?step={n}")
    assert f"/demo/apple?step={n}&amp;guess=show" in option_links(body)


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5])
def test_revealing_shows_the_answer_first_then_the_visual_why_and_proof(env, n):
    _, body = page(env, f"/demo/apple?step={n}&guess={GUESSES[n]}")
    answer = body.index('class="answer-headline')
    visual = body.index('class="viz')
    why = body.index('class="answer-why')
    proof = body.index('<details class="proof')
    assert answer < visual < why < proof
    assert str(escape(apple_story.stage(n).headline.split(".")[0])) in body
    assert option_links(body) == []  # the choices give way to the answer


@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_a_wrong_guess_is_never_punished_and_never_blocks_the_next_step(env, n):
    _, right = page(env, f"/demo/apple?step={n}&guess={GUESSES[n]}")
    _, wrong = page(env, f"/demo/apple?step={n}&guess={WRONG[n]}")
    assert "You got it." in right
    assert "Not quite, and that&#39;s fine." in wrong
    for body in (right, wrong):
        nxt = re.search(r'<a [^>]*data-apple-next[^>]*href="([^"]+)"', body).group(1)
        assert nxt == (f"/demo/apple?step={n + 1}" if n < 5 else "/demo/apple/summary")


def test_show_me_reveals_without_any_verdict(env):
    _, body = page(env, "/demo/apple?step=2&guess=show")
    assert "You got it." not in body and "Not quite" not in body
    assert 'class="answer-headline' in body


def test_back_goes_to_the_previous_step_and_step_one_has_no_back(env):
    _, first = page(env, "/demo/apple")
    assert "data-apple-back" not in first
    for n in range(2, 6):
        for path in (f"/demo/apple?step={n}", f"/demo/apple?step={n}&guess=show"):
            _, body = page(env, path)
            back = re.search(r'<a [^>]*data-apple-back[^>]*href="([^"]+)"', body).group(1)
            assert back == f"/demo/apple?step={n - 1}&amp;guess=show", path


def test_restart_and_skip_to_summary_are_always_available(env):
    for path in ("/demo/apple?step=2", "/demo/apple?step=4&guess=show"):
        _, body = page(env, path)
        assert 'href="/demo/apple/summary"' in body and "Skip to summary" in body
        assert re.search(r'<a [^>]*href="/demo/apple"[^>]*>Start over<', body)


def test_the_first_step_acknowledges_the_chosen_focus(env):
    _, body = page(env, "/demo/apple?step=1&guess=mix")
    assert "step 3" in body


@pytest.mark.parametrize("query", ["step=9", "step=0", "step=abc", "step=2&guess=maybe", "step=2&guess=<b>x</b>", "step=" + "9" * 400])
def test_bad_addresses_fall_back_to_an_open_question_without_echoing_input(env, query):
    html, body = page(env, f"/demo/apple?{query}")
    assert 'class="answer-headline' not in body
    assert "<b>x</b>" not in html and "maybe" not in body


# ---------------------------------------------------------------- the evidence


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5])
def test_every_answer_shows_its_official_source_with_a_page(env, n):
    _, body = page(env, f"/demo/apple?step={n}&guess=show")
    proof = body.split('<details class="proof', 1)[1].split("</details>", 1)[0]
    assert re.search(r"Apple 202[45] Form 10-K, page \d+", proof)
    assert PDF_2025 in proof or "10-Q4-2024-As-Filed.pdf" in proof
    assert SEC_2025 in proof or "000032019324000123" in proof


def test_the_growth_answer_shows_the_reported_values_and_the_working(env):
    _, body = page(env, "/demo/apple?step=2&guess=yes")
    assert "$391,035 million" in body and "$416,161 million" in body
    assert "416,161 − 391,035" in body and "6.4%" in body and "$416.2 billion" in body


def test_the_change_answer_separates_apples_explanation_from_the_numbers(env):
    _, body = page(env, "/demo/apple?step=4&guess=show")
    assert "Apple&#39;s explanation" in body
    assert "advertising, the App Store and cloud services" in body
    assert "Worth checking" in body


def test_the_conclusion_says_what_cannot_be_concluded(env):
    _, body = page(env, "/demo/apple?step=5&guess=show")
    assert "Not enough evidence" in body and "Whether Apple will keep growing." in body
    assert "investment advice" in body


def test_every_amount_on_the_apple_pages_comes_from_the_verified_fixture(env):
    data = apple.load()
    known = set()
    for table in data["tables"].values():
        for row in table.get("rows", {}).values():
            for year in ("FY2024", "FY2025"):
                if isinstance(row.get(year), int):
                    known |= {apple.billions(row[year]), apple.millions(row[year])}
        for name in ("total",):
            if isinstance(table.get(name), dict) and isinstance(table[name].get("FY2025"), int):
                known |= {apple.billions(table[name][y]) for y in ("FY2024", "FY2025")}
    for table, key in [("income", k) for k in data["tables"]["income"]["rows"]] + \
                      [("categories", k) for k in data["tables"]["categories"]["rows"]] + \
                      [("segments", k) for k in data["tables"]["segments"]["rows"]]:
        diff = apple.change(table, key).diff
        known |= {apple.billions(diff), apple.millions(diff), apple.billions(abs(diff))}
    for quote in data["quotes"].values():  # amounts inside Apple's own verified sentences
        known |= set(re.findall(r"-?\$[\d,.]+ (?:billion|million)", quote["text"]))
    paths = [f"/demo/apple?step={n}&guess=show" for n in range(1, 6)] + ["/demo/apple/summary", "/demo/apple/dashboard"]
    for path in paths:
        _, body = page(env, path)
        text = re.sub(r"<[^>]+>", " ", body)
        for amount in re.findall(r"-?\$[\d,.]+ (?:billion|million)", text):
            assert amount in known, (path, amount)


# ---------------------------------------------------------------- summary and dashboard


def test_the_summary_leads_with_the_conclusion_and_links_onward(env):
    html, body = page(env, "/demo/apple/summary")
    assert 'class="ui-side ui-frame"' not in html and html.count("<h1") == 1
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S).group(1)
    assert "6.4%" in h1
    assert 'href="/demo/apple/dashboard"' in body and 'href="/demo/apple"' in body
    assert "Not enough evidence" in body


def test_the_dashboard_shows_every_category_and_region_with_its_source(env):
    html, body = page(env, "/demo/apple/dashboard")
    assert 'class="ui-side ui-frame"' not in html and html.count("<h1") == 1
    for row in [*apple.load()["tables"]["categories"]["rows"].values(), *apple.load()["tables"]["segments"]["rows"].values()]:
        assert row["label"].replace("'", "&#39;") in body, row["label"]
    assert "Apple 2025 Form 10-K, page 23" in body and "Apple 2025 Form 10-K, page 22" in body
    assert "<table" in body and "<caption" in body  # the numbers are readable without the charts


def test_the_net_income_figure_carries_its_one_time_tax_caveat(env):
    _, body = page(env, "/demo/apple/dashboard")
    assert "$112.0 billion" in body and "one-time" in body


def test_the_apple_pages_say_the_data_is_historical_and_not_live(env):
    for path in ("/demo/apple", "/demo/apple/dashboard"):
        html, _ = page(env, path)
        assert "not affiliated with Apple" in html
        assert "Historical figures, not a live feed." in html

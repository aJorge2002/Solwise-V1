"""Phase 2B slice 2: the two-question welcome flow (/start) and the owner and analyst pages.

The answers live in the page address, so every step is a plain link: the flow works without
JavaScript, the browser's Back button works, and nothing is stored on the server. Server-side
tests through the real Flask app; no network (``block_network``)."""

from __future__ import annotations

import re

import pytest

from test_deep_research_web import Env as AuthEnv
from test_web_app import Env, block_network


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


def main_of(html):
    return html.split('<main id="main"', 1)[1].split("</main>", 1)[0]


def links(html):
    return re.findall(r'<a [^>]*href="([^"]+)"', html)


def assert_public_layout(html):
    assert 'id="sidebar"' not in html and 'class="sidebar"' not in html
    assert '<main id="main"' in html and html.count("<h1") == 1


# ---------------------------------------------------------------- question 1


def test_the_first_question_asks_what_brings_the_visitor_with_three_large_choices(env):
    status, html = env.page("/start")
    assert status == 200
    assert_public_layout(html)
    body = main_of(html)
    assert "What brings you to Solwise?" in body
    choices = re.findall(r'<a [^>]*class="answer[^"]*"[^>]*href="([^"]+)"', body)
    assert choices == ["/start?role=owner", "/start?role=analyst", "/demo/apple"]
    for label in ("I run a business", "I&#39;m an analyst", "I&#39;m exploring"):
        assert label in body, label
    assert "Question 1 of 2" in body


def test_the_questionnaire_is_calm_one_question_no_forms_no_competing_actions(env):
    _, html = env.page("/start")
    body = main_of(html)
    assert "<form" not in body and "<h2" not in body  # one question, nothing to submit
    assert 'class="pub-links"' not in html and "pub-footer" not in html  # no site nav or footer
    assert len(re.findall(r'class="btn', body)) == 0


def test_skipping_the_first_question_returns_home_and_is_marked_for_the_script(env):
    body = main_of(env.page("/start")[1])
    skip = re.search(r'<a [^>]*data-welcome-skip[^>]*>', body).group(0)
    assert 'href="/"' in skip and "Skip for now" in body


# ---------------------------------------------------------------- question 2


@pytest.mark.parametrize("role, goals", [
    ("owner", ["understand", "opportunities", "example"]),
    ("analyst", ["research", "platform", "example"]),
])
def test_the_second_question_offers_goals_for_the_chosen_role(env, role, goals):
    status, html = env.page(f"/start?role={role}")
    assert status == 200
    assert_public_layout(html)
    body = main_of(html)
    assert "What would you like to understand?" in body and "Question 2 of 2" in body
    hrefs = re.findall(r'<a [^>]*class="answer[^"]*"[^>]*href="([^"]+)"', body)
    assert hrefs == [f"/start?role={role}&amp;goal={goal}" for goal in goals]


def test_the_second_question_acknowledges_the_first_answer_and_can_go_back(env):
    body = main_of(env.page("/start?role=owner")[1])
    assert "I run a business" in body  # the answer just chosen is shown
    back = re.search(r'<a [^>]*data-welcome-back[^>]*>', body).group(0)
    assert 'href="/start"' in back


@pytest.mark.parametrize("role, page", [("owner", "/for/owners"), ("analyst", "/for/analysts")])
def test_skipping_the_second_question_goes_to_the_role_page(env, role, page):
    body = main_of(env.page(f"/start?role={role}")[1])
    skip = re.search(r'<a [^>]*data-welcome-skip[^>]*>', body).group(0)
    assert f'href="{page}"' in skip and f'data-role="{role}"' in skip


# ---------------------------------------------------------------- the recommendation


@pytest.mark.parametrize("query, destination", [
    ("role=owner&goal=understand", "/owner"),
    ("role=owner&goal=opportunities", "/owner"),
    ("role=owner&goal=example", "/demo/apple"),
    ("role=analyst&goal=research", "/workspace"),
    ("role=analyst&goal=platform", "/for/analysts"),
    ("role=analyst&goal=example", "/demo/apple"),
])
def test_finishing_shows_one_recommendation_with_one_prominent_action(env, query, destination):
    status, html = env.page(f"/start?{query}")
    assert status == 200
    assert_public_layout(html)
    body = main_of(html)
    primary = re.findall(r'<a [^>]*class="btn btn-hero[^"]*"[^>]*href="([^"]+)"', body)
    assert primary == [destination]
    assert "/demo/apple" in links(body)  # the Apple example is always one click away
    assert 'href="/start"' in body and "Change my answers" in body


def test_the_recommendation_says_which_answers_it_used(env):
    body = main_of(env.page("/start?role=analyst&goal=platform")[1])
    assert "I&#39;m an analyst" in body and "Understand the platform" in body


def test_a_signed_out_analyst_with_accounts_on_is_offered_sign_in_not_the_workspace(tmp_path):
    env = AuthEnv(tmp_path)
    html = env.app.test_client().get("/start?role=analyst&goal=research").get_data(as_text=True)
    primary = re.findall(r'<a [^>]*class="btn btn-hero[^"]*"[^>]*href="([^"]+)"', main_of(html))
    assert primary == ["/login?next=/workspace"]
    signed_in = env.signed_in("analyst@test.co").get("/start?role=analyst&goal=research").get_data(as_text=True)
    assert re.findall(r'<a [^>]*class="btn btn-hero[^"]*"[^>]*href="([^"]+)"', main_of(signed_in)) == ["/workspace"]


# ---------------------------------------------------------------- bad addresses


@pytest.mark.parametrize("query, expected", [
    ("role=admin", "What brings you to Solwise?"),
    ("role=<script>alert(1)</script>", "What brings you to Solwise?"),
    ("role=owner&goal=research", "What would you like to understand?"),  # a goal from the other role
    ("role=owner&goal=x" + "y" * 300, "What would you like to understand?"),
    ("role=explorer", "What brings you to Solwise?"),  # exploring goes straight to Apple, never to a step here
])
def test_unknown_answers_fall_back_to_the_right_question_without_echoing_them(env, query, expected):
    status, html = env.page(f"/start?{query}")
    assert status == 200 and expected in html
    assert "<script>alert" not in html and "admin" not in main_of(html) and "yyyy" not in html


def test_every_step_has_its_own_title_for_screen_readers_and_history(env):
    titles = {re.search(r"<title>(.*?)</title>", env.page(p)[1]).group(1)
              for p in ("/start", "/start?role=owner", "/start?role=owner&goal=understand")}
    assert len(titles) == 3


# ---------------------------------------------------------------- owner and analyst pages


@pytest.mark.parametrize("path", ["/for/owners", "/for/analysts"])
def test_the_role_pages_are_public_pages_without_the_sidebar(env, path):
    status, html = env.page(path)
    assert status == 200
    assert_public_layout(html)
    assert 'class="pub-nav"' in html


def test_the_owner_page_leads_with_finding_your_business(env):
    body = main_of(env.page("/for/owners")[1])
    first_button = re.search(r'<a [^>]*class="btn btn-hero"[^>]*href="([^"]+)"', body).group(1)
    assert first_button == "/owner"


def test_the_analyst_page_leads_with_the_workspace(env):
    body = main_of(env.page("/for/analysts")[1])
    first_button = re.search(r'<a [^>]*class="btn btn-hero"[^>]*href="([^"]+)"', body).group(1)
    assert first_button == "/workspace"


@pytest.mark.parametrize("path", ["/for/owners", "/for/analysts"])
def test_the_role_pages_label_unbuilt_features_as_planned(env, path):
    body = main_of(env.page(path)[1])
    assert "Planned" in body


def test_a_goal_in_the_address_personalizes_the_page_and_offers_to_change_it(env):
    plain = main_of(env.page("/for/owners")[1])
    chosen = main_of(env.page("/for/owners?goal=opportunities")[1])
    assert "Find opportunities" in chosen and 'href="/start?role=owner"' in chosen
    assert "Find opportunities" not in plain
    bad = main_of(env.page("/for/owners?goal=research")[1])  # an analyst goal is ignored here
    assert bad == plain


def test_the_old_analyst_address_now_goes_to_the_analyst_page(env):
    response = env.client.get("/analyst")
    assert response.status_code == 302 and response.headers["Location"].endswith("/for/analysts")


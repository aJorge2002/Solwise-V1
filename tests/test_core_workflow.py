"""The V1 core workflow, end to end in the web app:

    Saved businesses -> Ask a question -> (log in) -> preselected business -> Deep Research
    -> evidence-backed report -> saved investigations -> reopen or ask again

MOCKED BACKEND INTEGRATION tests: the real Flask routes, templates, session store, agent and report
store run together; Supabase Auth, Groq and the network are fakes (fictional data, no network).
They are not real-browser or real-authentication tests."""

from __future__ import annotations

import logging
import re
import sqlite3
from urllib.parse import parse_qs, urlsplit

from test_deep_research_source_first import QUESTION, NoSearchModel, sf_analysis
from test_deep_research_web import Env, no_real_network  # noqa: F401  (autouse fixture: no real network)


def source_first_env(tmp_path, **kwargs):
    env = Env(tmp_path, expanded=False, **kwargs)
    env.model = NoSearchModel(analyses=[sf_analysis(), sf_analysis()])
    return env


def selected_ids(html):
    return re.findall(r'<option value="([^"]*)" selected>', html)


def next_target(location):
    """The ``next`` destination carried by a login redirect."""
    parts = urlsplit(location)
    assert parts.path == "/login"
    return parse_qs(parts.query)["next"][0]


def demo_business_id(env, tmp_path):
    env.signed_in("demo-setup@test.co").post("/discover", data={"category": "cafe", "area": "san-luis-obispo", "mode": "demo"})
    with sqlite3.connect(tmp_path / "demo.db") as conn:
        return conn.execute("SELECT id FROM businesses ORDER BY id LIMIT 1").fetchone()[0]


def research_calls(env):
    return len(env.model.calls), len(env.model.search_calls), len(env.net.requests)


# ---------------------------------------------------------------- P0-A: business preselection


def test_a_saved_business_id_preselects_that_business_and_runs_nothing(tmp_path):
    env = source_first_env(tmp_path)
    client = env.signed_in("owner@test.co")
    business_id = env.business_id(client)
    before = research_calls(env)
    page = client.get(f"/deep-research?business_id={business_id}")
    assert page.status_code == 200 and page.headers["Cache-Control"] == "no-store"
    assert selected_ids(page.get_data(as_text=True)) == [business_id]
    assert research_calls(env) == before  # a GET never fetches a page or asks the model


def test_without_a_business_id_nothing_is_preselected(tmp_path):
    env = source_first_env(tmp_path)
    client = env.signed_in("owner@test.co")
    assert selected_ids(client.get("/deep-research").get_data(as_text=True)) == []


def test_unknown_or_malformed_ids_are_ignored_without_error(tmp_path):
    env = source_first_env(tmp_path)
    client = env.signed_in("owner@test.co")
    for bad in ("biz_00000000000000000000000000000000", "../../etc/passwd", "<script>x</script>", "x" * 500):
        page = client.get("/deep-research", query_string={"business_id": bad})
        html = page.get_data(as_text=True)
        assert page.status_code == 200 and selected_ids(html) == []
        assert "<script>x</script>" not in html


def test_a_demo_business_id_is_never_preselected(tmp_path):
    env = source_first_env(tmp_path)
    demo_id = demo_business_id(env, tmp_path)
    client = env.signed_in("owner@test.co")
    html = client.get(f"/deep-research?business_id={demo_id}").get_data(as_text=True)
    assert selected_ids(html) == [] and demo_id not in html


# ---------------------------------------------------------------- P0-B: login continuation


def test_a_visitor_is_sent_to_log_in_and_returned_to_the_preselected_business(tmp_path):
    env = source_first_env(tmp_path)
    owner = env.signed_in("owner@test.co")
    business_id = env.business_id(owner)
    visitor = env.app.test_client()
    response = visitor.get(f"/deep-research?business_id={business_id}")
    assert response.status_code == 302
    target = next_target(response.headers["Location"])
    assert target == f"/deep-research?business_id={business_id}"
    login_page = visitor.get(response.headers["Location"]).get_data(as_text=True)
    assert f'name="next" value="/deep-research?business_id={business_id}"' in login_page
    csrf = env.csrf(visitor)
    after = visitor.post("/login", data={"csrf": csrf, "email": "owner@test.co", "password": "longenough", "next": target})
    assert after.status_code == 302 and after.headers["Location"].endswith(target)
    assert selected_ids(visitor.get(after.headers["Location"]).get_data(as_text=True)) == [business_id]
    assert research_calls(env)[:2] == (0, 0)


def test_the_login_redirect_never_carries_an_unsafe_destination(tmp_path):
    env = source_first_env(tmp_path)
    visitor = env.app.test_client()
    for bad in ("//evil.test", "https://evil.test/", "x" * 500, "a b&next=//evil.test"):
        response = visitor.get("/deep-research", query_string={"business_id": bad})
        assert response.status_code == 302 and next_target(response.headers["Location"]) == "/deep-research"


def test_research_still_needs_a_signed_in_user_and_a_valid_csrf_token(tmp_path):
    env = source_first_env(tmp_path)
    owner = env.signed_in("owner@test.co")
    business_id = env.business_id(owner)
    visitor = env.app.test_client()
    anonymous = visitor.post("/deep-research", data={"business_id": business_id, "question": QUESTION})
    assert anonymous.status_code in (302, 403)
    bad_token = owner.post("/deep-research", data={"csrf": "wrong", "business_id": business_id, "question": QUESTION})
    assert bad_token.status_code == 403
    assert research_calls(env)[:2] == (0, 0)


# ---------------------------------------------------------------- P0-C: saved-business entry point


def ask_links(html):
    return re.findall(r'href="/deep-research\?business_id=([^"]+)"[^>]*>Ask a question<', html)


def test_saved_businesses_no_longer_link_to_deep_research(tmp_path):
    env = source_first_env(tmp_path)
    client = env.signed_in("owner@test.co")
    html = client.get("/businesses").get_data(as_text=True)
    assert ask_links(html) == [] and "/deep-research" not in html
    assert client.get("/deep-research").status_code == 200  # still works by address
    visitor = env.app.test_client().get("/businesses")
    assert visitor.status_code == 302 and next_target(visitor.headers["Location"]) == "/businesses"


def test_the_entry_point_is_hidden_when_accounts_are_not_configured(tmp_path):
    env = Env(tmp_path, auth=False, expanded=False)
    html = env.app.test_client().get("/businesses").get_data(as_text=True)
    assert ask_links(html) == [] and "Ask a question" not in html


def test_demo_businesses_never_offer_deep_research(tmp_path):
    env = source_first_env(tmp_path)
    demo_business_id(env, tmp_path)
    client = env.signed_in("owner@test.co")
    html = client.get("/businesses?mode=demo").get_data(as_text=True)
    assert "Ask a question" not in html


# ---------------------------------------------------------------- P1-A: report navigation and the whole loop


def test_the_whole_workflow_from_saved_business_to_reopened_report_and_ask_again(tmp_path):
    env = source_first_env(tmp_path)
    client = env.signed_in("owner@test.co")
    # Rows are newest first by a one-second timestamp, so pick the business by name, not by position.
    business_id = env.business_id(client)  # Harbor Yoga Studio: the fixture business with a website
    form = client.get(f"/deep-research?business_id={business_id}").get_data(as_text=True)
    assert selected_ids(form) == [business_id]
    started = client.post("/deep-research", data={"csrf": env.csrf(client), "business_id": business_id, "question": QUESTION})
    assert started.status_code == 302
    location = started.headers["Location"]
    report_id = location.rsplit("/", 1)[1]
    report = client.get(location).get_data(as_text=True)
    assert "New students can book a free first class online." in report  # an evidence citation survives
    ask_again = re.findall(r'href="/deep-research\?business_id=([^"]+)"[^>]*>Ask another question about this business<', report)
    assert ask_again == [business_id]
    assert 'href="/deep-research"' in report  # the existing "All deep research" link is kept
    history = client.get("/deep-research").get_data(as_text=True)
    assert f"/deep-research/{report_id}" in history
    assert client.get(location).status_code == 200  # reopened from the saved list
    again = client.get(f"/deep-research?business_id={ask_again[0]}").get_data(as_text=True)
    assert selected_ids(again) == [business_id]
    assert len(env.model.calls) == 1 and env.model.search_calls == []


def test_another_user_still_cannot_open_or_list_the_report(tmp_path):
    env = source_first_env(tmp_path)
    owner = env.signed_in("owner@test.co")
    business_id = env.business_id(owner)
    location = owner.post("/deep-research", data={"csrf": env.csrf(owner), "business_id": business_id,
                                                  "question": QUESTION}).headers["Location"]
    report_id = location.rsplit("/", 1)[1]
    other = env.signed_in("other@test.co")
    assert other.get(location).status_code == 404
    assert report_id not in other.get(f"/deep-research?business_id={business_id}").get_data(as_text=True)
    assert env.app.test_client().get(location).status_code == 302  # a visitor is sent to log in


# ---------------------------------------------------------------- P1-B: unexpected errors


class ExplodingModel(NoSearchModel):
    def generate_json(self, *args, **kwargs):
        self.calls.append(args)
        raise RuntimeError("internal failure gsk_SECRETSECRETSECRET at /srv/gambit/agent.py")


def test_an_unexpected_failure_is_logged_shown_generically_and_releases_the_lock(tmp_path, caplog):
    env = source_first_env(tmp_path)
    client = env.signed_in("owner@test.co")
    business_id = env.business_id(client)
    env.model = ExplodingModel()
    with caplog.at_level(logging.ERROR):
        failed = client.post("/deep-research", data={"csrf": env.csrf(client), "business_id": business_id,
                                                      "question": QUESTION})
    html = failed.get_data(as_text=True)
    assert failed.status_code == 503 and failed.headers["Cache-Control"] == "no-store"
    assert "gsk_" not in html and "Traceback" not in html and "RuntimeError" not in html and "/srv/" not in html
    assert "unexpected" in html.lower() and selected_ids(html) == [business_id]
    logged = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert logged and logged[-1].exc_info and logged[-1].exc_info[0] is RuntimeError  # the real error is kept in the log
    assert business_id in logged[-1].getMessage() and QUESTION not in logged[-1].getMessage()
    env.model = NoSearchModel(analyses=[sf_analysis()])
    retry = client.post("/deep-research", data={"csrf": env.csrf(client), "business_id": business_id, "question": QUESTION})
    assert retry.status_code == 302  # the run lock was released after the failure


def test_intentional_error_classifications_are_unchanged(tmp_path):
    env = source_first_env(tmp_path)
    client = env.signed_in("owner@test.co")
    csrf = env.csrf(client)
    short = client.post("/deep-research", data={"csrf": csrf, "business_id": env.business_id(client), "question": "hi"})
    missing = client.post("/deep-research", data={"csrf": csrf, "business_id": "biz_00000000000000000000000000000000",
                                                  "question": QUESTION})
    assert (short.status_code, missing.status_code) == (400, 404)

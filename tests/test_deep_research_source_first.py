"""SOURCE_FIRST Deep Research: known website -> up to 3 pages -> one Groq analysis -> report.

MOCKED tests (fictional site, scripted Groq, network blocked) plus BACKEND INTEGRATION tests through
the real Flask routes with a fake sign-in. No live API is used."""

from __future__ import annotations

import json
import re

import pytest

from research_support import HOME, HOST, SERVICES, ABOUT, PRICING, html_response
from gambit.research import groq
from gambit.research.deep_research import analysis, store as dr_store
from gambit.research.deep_research.contracts import DeepResearchError, Limits, SOURCE_FIRST_LIMITS
from gambit.research.groq import GroqError, SearchReply
from test_deep_research import (
    EXPANDED_ON, KEY, Env, FakeDeepModel, analysis as good_analysis, ev, network,
)
from test_deep_research_web import Env as WebEnv

QUESTION = "What does the studio publicly say about its classes and how new students can book?"
HOME_QUOTE = "New students can book a free first class online."


def sf_analysis(**overrides):
    data = good_analysis(hypotheses=[{
        "statement": "Private sessions may be arranged by phone.",
        "supporting": [ev("s2", "Private sessions are arranged by phone with the front desk")],
        "contradicting": [], "what_would_confirm": "Booking logs for private sessions."}], answered=True)
    data.update(overrides)
    return data


class NoSearchModel(FakeDeepModel):
    def search_websites(self, system_instruction, prompt):
        raise AssertionError("browser search must never be used in source-first mode")


def run(env, **kwargs):
    return env.run(QUESTION, mode="source_first", **kwargs)


def estimated_tokens(call):
    system, prompt, options = call
    return (len(system) + len(prompt) + len(json.dumps(options["schema"]))) // 4 + 1


# ---------------------------------------------------------------- the happy path

def test_source_first_reads_the_known_website_and_makes_one_analysis_and_no_search(tmp_path):
    model = NoSearchModel(analyses=[sf_analysis()])
    env = Env(tmp_path, model=model)
    report = run(env).report
    assert report["mode"] == "source_first" and report["status"] == "completed"
    assert len(model.calls) == 1 and model.search_calls == [] and report["rounds_completed"] == 1
    assert report["usage"]["groq_requests"] == 1 and report["usage"]["search_queries"] == 0
    assert 1 <= len(report["sources"]) <= 3 and all(s["origin"] == "company_website" for s in report["sources"])
    assert {r["host"] for r in env.net.requests} == {HOST}  # no other host was ever contacted
    assert report["observations"][0]["classification"] == "verified_observation"
    assert report["hypotheses"][0]["classification"] == "supported_hypothesis"


def test_the_report_keeps_the_existing_structure_and_states_it_is_company_website_only(tmp_path):
    expanded = Env(tmp_path / "x", model=FakeDeepModel()).run().report
    report = run(Env(tmp_path / "y", model=NoSearchModel(analyses=[sf_analysis()]))).report
    assert set(expanded) - {"mode", "mode_note"} <= set(report)
    assert "company's own website" in report["mode_note"] and "not independent" in report["mode_note"]


def test_the_groq_request_is_bounded_by_the_source_first_limits(tmp_path):
    model = NoSearchModel(analyses=[sf_analysis()])
    run(Env(tmp_path, model=model))
    call = model.calls[0]
    assert call[2]["max_completion_tokens"] == 1024 == SOURCE_FIRST_LIMITS.analysis_output_allowance
    assert estimated_tokens(call) <= 4000 == SOURCE_FIRST_LIMITS.max_prompt_tokens
    assert (SOURCE_FIRST_LIMITS.max_groq_requests, SOURCE_FIRST_LIMITS.max_rounds, SOURCE_FIRST_LIMITS.max_transient_retries,
            SOURCE_FIRST_LIMITS.max_search_queries, SOURCE_FIRST_LIMITS.max_external_sources) == (1, 1, 0, 0, 0)


def test_large_pages_are_trimmed_to_the_token_target_without_breaking_citations(tmp_path):
    filler = "".join(f"<p>Filler paragraph {i} about parking, lockers and the cafe menu for visitors.</p>" for i in range(400))
    big_home = HOME.replace("</body>", filler + "</body>")
    net = network()
    net.routes[f"{HOST}/"] = html_response(big_home)
    for path in ("services", "about-us", "pricing"):
        net.routes[f"{HOST}/{path}"] = html_response(f"<html><body><h1>{path}</h1>{filler}"
                                                    "<p>Private sessions are arranged by phone with the front desk, and memberships are handled in person.</p></body></html>")
    model = NoSearchModel(analyses=[sf_analysis(hypotheses=[])])  # cites only text that survives trimming
    report = run(Env(tmp_path, model=model, net=net)).report
    assert estimated_tokens(model.calls[0]) <= 4000
    assert HOME_QUOTE in model.calls[0][1]  # the relevant line was kept in what the model saw
    assert any(src["truncated"] for src in report["sources"])  # the evidence really was reduced
    assert report["observations"] and report["observations"][0]["evidence"][0]["quote"] == HOME_QUOTE
    assert not any("not found" in r["reason"] for r in report["rejected_items"])


# ---------------------------------------------------------------- insufficient evidence

def test_no_known_website_returns_insufficient_evidence_without_any_request(tmp_path):
    model = NoSearchModel()
    env = Env(tmp_path, model=model)
    report = run(env, business_id=env.id_of("Twin Cafe")).report
    assert report["status"] == "insufficient_evidence" and report["stop_reason"] == "no_website"
    assert model.calls == [] and env.net.requests == [] and report["usage"]["groq_requests"] == 0
    assert any("website" in gap.lower() for gap in report["gaps"])
    assert dr_store.load_for_owner(report["report_id"], "user-a", env.store_dir)


def test_an_inaccessible_website_returns_insufficient_evidence_without_a_groq_request(tmp_path):
    net = network()
    net.routes[f"{HOST}/"] = html_response("down", 500)
    model = NoSearchModel()
    report = run(Env(tmp_path, model=model, net=net)).report
    assert report["status"] == "insufficient_evidence" and report["stop_reason"] == "website_inaccessible"
    assert model.calls == [] and report["skipped_sources"] and report["usage"]["groq_requests"] == 0


def test_a_site_that_blocks_robots_is_not_read_and_nothing_is_asked_of_groq(tmp_path):
    net = network()
    net.routes[f"{HOST}/robots.txt"] = html_response("User-agent: *\nDisallow: /\n")
    model = NoSearchModel()
    report = run(Env(tmp_path, model=model, net=net)).report
    assert report["status"] == "insufficient_evidence" and model.calls == []
    assert [r["target"] for r in net.requests] == ["/robots.txt"]


def test_a_site_with_too_little_text_is_insufficient_without_a_groq_request(tmp_path):
    net = network()
    net.routes[f"{HOST}/"] = html_response("<html><body><p>Hi.</p></body></html>")
    model = NoSearchModel()
    report = run(Env(tmp_path, model=model, net=net)).report
    assert report["status"] == "insufficient_evidence" and report["stop_reason"] == "not_enough_text" and model.calls == []


def test_an_unanswered_question_is_insufficient_evidence_with_gaps(tmp_path):
    data = {"answered": False, "observations": [], "hypotheses": [], "gaps": ["The site does not mention attendance."],
            "follow_up_query": "attendance"}
    report = run(Env(tmp_path, model=NoSearchModel(analyses=[data]))).report
    assert report["status"] == "insufficient_evidence" and "attendance" in " ".join(report["gaps"])


# ---------------------------------------------------------------- verification of claims

def test_invented_citations_and_unsupported_claims_are_rejected(tmp_path):
    data = sf_analysis(observations=[
        {"statement": "Classes sold out every night.", "evidence": [ev("s1", "Every evening class sold out last year.")]},
        {"statement": "Revenue grew 30% after the expansion.", "evidence": [ev("s1", HOME_QUOTE)]},
        {"statement": "Studio staff booking is by phone.", "evidence": [ev("s9", HOME_QUOTE)]},
    ], hypotheses=[{"statement": "Customers are churning.", "supporting": [ev("s1", HOME_QUOTE)], "contradicting": [],
                    "what_would_confirm": "x"}])
    report = run(Env(tmp_path, model=NoSearchModel(analyses=[data]))).report
    assert report["observations"] == [] and report["hypotheses"] == [] and report["status"] == "insufficient_evidence"
    reasons = " ".join(r["reason"] for r in report["rejected_items"])
    assert "not found" in reasons and "figure" in reasons and "not read" in reasons and "loss" in reasons


def test_text_planted_on_the_site_cannot_become_an_instruction_or_a_finding(tmp_path):
    model = NoSearchModel(analyses=[sf_analysis()])
    report = run(Env(tmp_path, model=model)).report
    system, prompt, _ = model.calls[0]
    assert "UNTRUSTED" in system and "<source id=\"s1\"" in prompt
    assert "this business is failing" not in prompt  # hidden text is removed before it reaches the model
    assert all("failing" not in o["statement"] for o in report["observations"])


# ---------------------------------------------------------------- hard limits and failures

@pytest.mark.parametrize("error", [GroqError("timeout", "t", status=None), GroqError("quota", "q", status=429, retry_after=5.0),
                                   GroqError("service_unavailable", "s", status=503)])
def test_source_first_never_retries_even_transient_failures(tmp_path, error):
    model = NoSearchModel(analysis_errors=[error] * 3)
    env = Env(tmp_path, model=model)
    report = run(env).report
    assert len(model.calls) == 1 and env.slept == [] and report["usage"]["groq_requests"] == 1
    assert report["status"] == "failed" and report["stop_reason"] == f"groq_error:{error.code}"
    assert report["observations"] == [] and report["steps"][-1]["http_status"] == error.status


def test_a_truncated_answer_is_a_failure_not_a_finding(tmp_path):
    model = NoSearchModel(analysis_errors=[GroqError("truncated", "cut off")])
    report = run(Env(tmp_path, model=model)).report
    assert report["status"] == "failed" and report["stop_reason"] == "groq_error:truncated"


def test_the_backend_enforces_the_request_limit_even_if_a_custom_limit_is_looser(tmp_path):
    # a caller cannot raise source-first above its fixed ceilings
    model = NoSearchModel(analyses=[sf_analysis(answered=False, gaps=["more"], follow_up_query="more")])
    env = Env(tmp_path, model=model, limits=Limits(max_groq_requests=6, max_rounds=2, max_transient_retries=2))
    report = run(env).report
    assert len(model.calls) == 1 and report["rounds_completed"] == 1 and model.search_calls == []


def test_a_missing_key_is_an_error_before_any_fetch(tmp_path):
    env = Env(tmp_path, environ={})
    with pytest.raises(DeepResearchError) as info:
        run(env)
    assert info.value.code == "missing_key" and env.net.requests == []


# ---------------------------------------------------------------- modes

def test_expanded_mode_is_disabled_unless_explicitly_enabled(tmp_path):
    model = FakeDeepModel()
    env = Env(tmp_path, model=model, environ=KEY)
    with pytest.raises(DeepResearchError) as info:
        env.run(mode="expanded")
    assert info.value.code == "mode_disabled" and model.search_calls == [] and model.calls == [] and env.net.requests == []


def test_expanded_mode_still_works_when_enabled(tmp_path):
    report = Env(tmp_path, environ=EXPANDED_ON).run(mode="expanded").report
    assert report["mode"] == "expanded" and report["usage"]["search_queries"] == 1


def test_an_unknown_mode_is_an_invalid_request(tmp_path):
    with pytest.raises(DeepResearchError) as info:
        Env(tmp_path).run(mode="turbo")
    assert info.value.code == "invalid_request"


def test_reports_from_different_modes_are_never_reused_for_each_other(tmp_path):
    env = Env(tmp_path, model=NoSearchModel(analyses=[sf_analysis()]))
    first = run(env)
    env.model = FakeDeepModel()
    expanded = env.run(QUESTION, mode="expanded")
    assert not expanded.from_cache and expanded.report["mode"] == "expanded"
    assert run(env).from_cache and run(env).report["report_id"] == first.report["report_id"]


def test_source_first_reports_are_owner_scoped_and_not_shared_through_the_cache(tmp_path):
    env = Env(tmp_path, model=NoSearchModel(analyses=[sf_analysis()]))
    mine = run(env, owner="user-a").report
    assert dr_store.load_for_owner(mine["report_id"], "user-b", env.store_dir) is None
    other = run(env, owner="user-b")
    assert not other.from_cache and other.report["owner_id"] == "user-b"


# ---------------------------------------------------------------- web integration

def test_the_web_form_runs_source_first_by_default_and_never_searches(tmp_path):
    env = WebEnv(tmp_path)
    env.model = NoSearchModel(analyses=[sf_analysis()])
    client = env.signed_in("owner@test.co")
    location = env.start(client, question=QUESTION, mode=None).headers["Location"]
    html = client.get(location).get_data(as_text=True)
    assert "company&#39;s own website" in html or "company's own website" in html
    assert len(env.model.calls) == 1 and env.model.search_calls == []


def test_the_web_route_refuses_expanded_mode_unless_enabled(tmp_path):
    env = WebEnv(tmp_path, expanded=False)
    client = env.signed_in("owner@test.co")
    response = env.start(client, question=QUESTION, mode="expanded")
    assert response.status_code == 403 and "disabled" in response.get_data(as_text=True).lower()
    assert env.model.calls == [] and env.model.search_calls == []

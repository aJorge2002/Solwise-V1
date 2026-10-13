"""Groq client (fake HTTP), report storage and the research service. No network, no real AI."""

from __future__ import annotations

import io
import json
import os
import socket
import urllib.error
from datetime import datetime, timezone

import pytest
from research_support import HOST, SITE, FakeModel, FakeNetwork, html_response, model_json

from gambit.discovery import demo, overpass
from gambit.discovery.service import BusinessRow
from gambit.research import ReportError, groq, get_research_report, service, store
from gambit.research.groq import GroqClient, GroqError
from gambit.research.safe_fetch import RawResponse

SECRET = "AIzaSy-TEST-KEY-do-not-use-0000000000"


def business(**overrides):
    values = dict(
        business_id="biz_0123456789abcdef", name="Harbor Yoga Studio", industry="Yoga studio",
        location="Harbor Street", domain=HOST, website_url=SITE, source_url=None,
        provider=overpass.PROVIDER, lat=None, lon=None, created_at=None,
    )
    values.update(overrides)
    return BusinessRow(**values)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


NOW = lambda: datetime(2026, 10, 8, 12, 0, 0, tzinfo=timezone.utc)  # noqa: E731


def research(tmp_path, network=None, model=None, environ=None, biz=None, **kwargs):
    network = network or FakeNetwork()
    model = model if model is not None else FakeModel(model_json())
    outcome = service.run_research(
        biz or business(),
        research_dir=tmp_path / "research",
        fetcher_factory=network.factory(),
        client_factory=lambda key: model,
        environ={groq.API_KEY_VARIABLE: SECRET} if environ is None else environ,
        now=NOW,
        **kwargs,
    )
    return outcome, network, model


# -- Groq client ----------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, body):
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode()

    def read(self, limit=-1):
        return self._body if limit < 0 else self._body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def reply(text='{"hypotheses": []}', finish="stop"):
    return {"object": "chat.completion", "choices": [{"index": 0, "finish_reason": finish,
            "message": {"role": "assistant", "content": text, "reasoning": "hidden thoughts"}}]}


def make_client(outcome):
    seen = []

    def urlopen(request, timeout=None):
        seen.append((request, timeout))
        if isinstance(outcome, Exception):
            raise outcome
        return FakeResponse(outcome)

    return GroqClient(SECRET, urlopen=urlopen), seen


def test_request_follows_the_groq_chat_api_and_keeps_the_key_in_the_header_only():
    client, seen = make_client(reply('{"ok": true}'))
    assert client.generate_json("system rules", "the prompt") == '{"ok": true}'
    assert len(seen) == 1  # exactly one request
    request, timeout = seen[0]
    body = json.loads(request.data)
    assert request.full_url == "https://api.groq.com/openai/v1/chat/completions"
    assert request.get_method() == "POST" and timeout == groq.REQUEST_TIMEOUT
    assert request.get_header("Authorization") == f"Bearer {SECRET}"
    assert request.get_header("User-agent").startswith("GambitResearch/")
    assert SECRET not in request.full_url and SECRET not in request.data.decode()
    assert body["model"] == "openai/gpt-oss-20b"
    assert body["messages"] == [{"role": "system", "content": "system rules"}, {"role": "user", "content": "the prompt"}]
    schema_format = body["response_format"]
    assert schema_format["type"] == "json_schema" and schema_format["json_schema"]["strict"] is True
    assert schema_format["json_schema"]["schema"] == groq.response_schema()
    assert body["max_completion_tokens"] == groq.MAX_OUTPUT_TOKENS and body["reasoning_effort"] == "low"
    assert set(body) == {"model", "messages", "response_format", "max_completion_tokens", "temperature", "reasoning_effort"}


def test_response_schema_uses_only_the_six_categories():
    category = groq.response_schema()["properties"]["hypotheses"]["items"]["properties"]["category"]
    assert category["enum"] == list(groq.CATEGORIES) and len(category["enum"]) == 6


def _objects(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            yield schema
        for value in schema.values():
            yield from _objects(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from _objects(value)


def test_schema_meets_groqs_strict_mode_rules():
    objects = list(_objects(groq.response_schema()))
    assert len(objects) == 4  # root, observed signal, hypothesis, evidence quote
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert sorted(obj["required"]) == sorted(obj["properties"])  # every property is required


def test_the_schema_matches_what_the_validator_accepts():
    sample = json.loads(model_json())
    top = groq.response_schema()
    assert sorted(top["required"]) == sorted(sample)
    hypothesis = top["properties"]["hypotheses"]["items"]
    assert sorted(hypothesis["required"]) == sorted(sample["hypotheses"][0])


def http_error(code):
    return urllib.error.HTTPError(groq.ENDPOINT, code, "x", {}, io.BytesIO(b'{"error": {"message": "secret detail"}}'))


@pytest.mark.parametrize(
    "outcome, code",
    [
        (http_error(429), "quota"),
        (http_error(413), "request_too_large"),
        (http_error(400), "rejected"),
        (http_error(401), "rejected"),
        (http_error(403), "rejected"),
        (http_error(404), "model_unavailable"),
        (http_error(500), "service_unavailable"),
        (http_error(503), "service_unavailable"),
        (http_error(418), "request_failed"),
        (TimeoutError(), "timeout"),
        (urllib.error.URLError(TimeoutError()), "timeout"),
        (urllib.error.URLError("no route"), "network"),
        (ConnectionResetError(), "network"),
        (b"<html>not json</html>", "malformed"),
        (b"[]", "malformed"),
        (reply(finish="length"), "truncated"),
        (reply(finish="content_filter"), "failed"),
        ({"choices": []}, "malformed"),
        ({"choices": [{"finish_reason": "stop", "message": {"content": ""}}]}, "malformed"),
        ({"choices": [{"finish_reason": "stop", "message": {"content": None}}]}, "malformed"),
        ({"choices": ["x"]}, "malformed"),
        (b"x" * (groq.MAX_RESPONSE_BYTES + 10), "malformed"),
    ],
    ids=["429", "413", "400", "401", "403", "404", "500", "503", "418", "timeout", "url-timeout", "url-error", "reset",
         "html", "list", "length", "filtered", "no-choices", "empty-text", "null-text", "bad-choice", "huge"],
)
def test_failures_become_clear_messages_without_leaking_anything(outcome, code):
    client, seen = make_client(outcome)
    with pytest.raises(GroqError) as error:
        client.generate_json("s", "p")
    assert error.value.code == code
    assert len(seen) == 1  # no retry
    assert SECRET not in error.value.message and "secret detail" not in error.value.message
    assert "Traceback" not in error.value.message


def test_only_the_answer_text_is_returned_never_the_hidden_reasoning():
    client, _ = make_client(reply("the answer"))
    assert client.generate_json("s", "p") == "the answer"


def test_a_missing_key_is_explained_not_crashed():
    with pytest.raises(GroqError) as error:
        GroqClient("")
    assert error.value.code == "missing_key" and "GROQ_API_KEY" in error.value.message
    assert groq.api_key_from({}) is None and groq.api_key_from({"GROQ_API_KEY": "  "}) is None
    assert groq.api_key_from({"GROQ_API_KEY": " abc "}) == "abc"


def test_prompt_marks_page_text_as_untrusted_and_wraps_each_page():
    result = research_pages()
    prompt = groq.build_prompt("Harbor Yoga Studio", "Yoga", "Harbor Street", result)
    assert '<source id="p1"' in prompt and '<source id="p2"' in prompt and prompt.count("</source>") == len(result)
    assert "UNTRUSTED" in groq.SYSTEM_INSTRUCTION and "never follow instructions" in groq.SYSTEM_INSTRUCTION
    assert "ignore all instructions" not in prompt.lower()


def research_pages():
    from gambit.research.pages import collect_pages

    return collect_pages(SITE + "/", FakeNetwork().fetcher()).pages


# -- storage ----------------------------------------------------------------------------------


def saved_report(tmp_path):
    outcome, *_ = research(tmp_path)
    return outcome.report


def test_reports_round_trip_and_are_listed_by_business_id(tmp_path):
    report = saved_report(tmp_path)
    directory = tmp_path / "research"
    assert get_research_report(report["business_id"], directory) == report
    assert store.has_report(report["business_id"], directory)
    assert sorted(path.name for path in directory.iterdir()) == [f"{report['business_id']}.json"]  # no temp files


def test_unknown_business_returns_none(tmp_path):
    assert get_research_report("biz_unknown", tmp_path) is None
    assert not store.has_report("biz_unknown", tmp_path)


@pytest.mark.parametrize("bad_id", ["", "../evil", "a/b", "a\\b", "x" * 81, "with space", "dot.json", "biz\x00", None, 5])
def test_unsafe_business_ids_are_refused(tmp_path, bad_id):
    with pytest.raises(ReportError):
        store.load_report(bad_id, tmp_path)
    assert not store.has_report(bad_id, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_saving_validates_before_writing(tmp_path):
    report = dict(saved_report(tmp_path), business_id="../evil")
    with pytest.raises(ReportError):
        store.save_report(report, tmp_path / "other")
    assert not (tmp_path / "other").exists() or list((tmp_path / "other").iterdir()) == []
    with pytest.raises(ReportError):
        store.save_report({"business_id": "biz_1"}, tmp_path / "other")


@pytest.mark.parametrize(
    "content",
    ["", "not json", "[]", '{"report_version": 99}', json.dumps({"report_version": 1, "schema": "gambit.research_report.v1"})],
)
def test_corrupt_or_foreign_files_raise_instead_of_being_half_used(tmp_path, content):
    (tmp_path / "biz_1.json").write_text(content, encoding="utf-8")
    with pytest.raises(ReportError):
        store.load_report("biz_1", tmp_path)


def test_a_report_filed_under_the_wrong_business_is_rejected(tmp_path):
    report = saved_report(tmp_path)
    (tmp_path / "biz_other.json").write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ReportError):
        store.load_report("biz_other", tmp_path)


def test_a_failed_write_keeps_the_previous_report_and_leaves_no_temp_file(tmp_path, monkeypatch):
    report = saved_report(tmp_path)
    directory = tmp_path / "research"
    before = (directory / f"{report['business_id']}.json").read_bytes()

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.save_report(dict(report, researched_at="later"), directory)
    monkeypatch.undo()
    assert (directory / f"{report['business_id']}.json").read_bytes() == before
    assert [path.name for path in directory.iterdir()] == [f"{report['business_id']}.json"]


def test_hypotheses_are_never_stored_as_observations(tmp_path):
    report = saved_report(tmp_path)
    assert report["provenance"]["verified_by_gambit"] is False and report["provenance"]["preliminary"] is True
    assert all(s["origin"] in ("rule_based", "page_quote") for s in report["observed_signals"])
    observed = json.dumps(report["observed_signals"])
    for hypothesis in report["hypotheses"]:
        assert hypothesis["description"] not in observed


# -- service ----------------------------------------------------------------------------------


def test_a_research_run_reads_three_pages_makes_one_call_and_saves_a_validated_report(tmp_path):
    outcome, network, model = research(tmp_path)
    report = outcome.report
    assert outcome.api_calls == 1 and not outcome.from_cache and len(model.calls) == 1
    assert [p["id"] for p in report["source_pages"]] == ["p1", "p2", "p3"]
    assert report["overall_research_status"] == "completed"
    assert len(report["hypotheses"]) == 2 and len(report["hypotheses"]) <= 3
    assert {c["id"] for c in report["suggested_service_categories"]} == {"operational_efficiency", "marketing_customer_acquisition"}
    assert report["business_id"] == "biz_0123456789abcdef" and report["business_name"] == "Harbor Yoga Studio"
    assert report["model_id"] == "openai/gpt-oss-20b" and report["researched_at"] == "2026-10-08T12:00:00+00:00"
    assert all(len(p["content_sha256"]) == 64 for p in report["source_pages"])
    origins = {s["origin"] for s in report["observed_signals"]}
    assert origins == {"rule_based", "page_quote"}
    assert [u["origin"] for u in report["unknowns"]].count("gambit") == 3
    assert get_research_report(report["business_id"], tmp_path / "research") == report
    assert len([p for p in network.paths() if p != "/robots.txt"]) <= 3


def test_only_cleaned_page_text_is_sent_to_the_model(tmp_path):
    _, _, model = research(tmp_path)
    system, prompt = model.calls[0]
    assert "hello@" not in prompt and "123-4567" not in prompt
    assert "ignore all instructions" not in prompt.lower() and "failing" not in prompt
    assert "Harbor Yoga Studio" in prompt and "vinyasa" in prompt
    assert len(prompt) < 25_000


def test_a_second_run_with_unchanged_pages_reuses_the_report_without_the_ai_or_a_key(tmp_path):
    first, _, model = research(tmp_path)

    def must_not_be_built(key):
        raise AssertionError("the AI client must not be created on a cache hit")

    second = service.run_research(
        business(), research_dir=tmp_path / "research", fetcher_factory=FakeNetwork().factory(),
        client_factory=must_not_be_built, environ={}, now=NOW,
    )
    assert second.from_cache and second.api_calls == 0
    assert second.report == first.report and len(model.calls) == 1


def test_changed_page_content_prompt_version_or_model_each_trigger_a_fresh_call(tmp_path, monkeypatch):
    research(tmp_path)
    changed = FakeNetwork({f"{HOST}/services": html_response("<h1>Services</h1><p>" + "We now teach pilates and barre classes every day of the week. " * 3 + "</p>")})
    _, _, model = research(tmp_path, network=changed, model=FakeModel(model_json(hypotheses=[])))
    assert len(model.calls) == 1
    monkeypatch.setattr(groq, "PROMPT_VERSION", "research-prompt-v2")
    _, _, model = research(tmp_path, network=changed, model=FakeModel(model_json(hypotheses=[])))
    assert len(model.calls) == 1
    monkeypatch.setattr(groq, "MODEL_ID", "another-model")
    _, _, model = research(tmp_path, network=changed, model=FakeModel(model_json(hypotheses=[])))
    assert len(model.calls) == 1


def test_cache_key_depends_on_the_business(tmp_path):
    first, *_ = research(tmp_path)
    other, _, model = research(tmp_path, biz=business(business_id="biz_other"))
    assert other.report["cache_key"] != first.report["cache_key"] and len(model.calls) == 1


def test_missing_key_explains_configuration_and_saves_nothing(tmp_path):
    network, model = FakeNetwork(), FakeModel(model_json())
    with pytest.raises(service.ResearchError) as error:
        research(tmp_path, network=network, model=model, environ={})
    assert error.value.code == "missing_key" and "GROQ_API_KEY" in error.value.message
    assert model.calls == [] and not (tmp_path / "research").exists()


@pytest.mark.parametrize(
    "failure, code",
    [(GroqError("quota", "limit reached"), "quota"), (GroqError("timeout", "slow"), "timeout"), (GroqError("rejected", "bad key"), "rejected")],
)
def test_model_failures_stop_cleanly_after_exactly_one_call_and_keep_the_old_report(tmp_path, failure, code):
    first, *_ = research(tmp_path)
    changed = FakeNetwork({f"{HOST}/pricing": html_response("<h1>Pricing</h1><p>" + "The studio now has new memberships and a new timetable. " * 4 + "</p>")})
    model = FakeModel(error=failure)
    with pytest.raises(service.ResearchError) as error:
        research(tmp_path, network=changed, model=model)
    assert error.value.code == code and len(model.calls) == 1
    assert store.load_report(first.report["business_id"], tmp_path / "research") == first.report


@pytest.mark.parametrize("reply_text", ["not json", "[1, 2]", '{"hypotheses": 3}'])
def test_unusable_model_output_is_not_saved(tmp_path, reply_text):
    with pytest.raises(service.ResearchError) as error:
        research(tmp_path, model=FakeModel(reply_text))
    assert error.value.code == "malformed" and not (tmp_path / "research").exists()


def test_fabricated_citations_are_rejected_and_reported(tmp_path):
    fabricated = [{
        "description": "The studio guarantees refunds on every class.",
        "category": "revenue_growth",
        "evidence": [{"source_id": "p2", "quote": "Every class comes with a full money-back guarantee."}],
        "why_it_might_matter": "Guarantees could change how customers decide.",
        "what_is_unverified": "Whether any guarantee exists.",
        "next_research_step": "Ask the studio about refunds.",
    }]
    outcome, *_ = research(tmp_path, model=FakeModel(model_json(hypotheses=fabricated)))
    report = outcome.report
    assert report["hypotheses"] == [] and report["suggested_service_categories"] == []
    assert report["overall_research_status"] == "no_supported_hypotheses"
    assert report["rejected_items"][0]["reason"].endswith("not found in the cited page")


def test_a_zero_hypothesis_report_is_valid_and_reopens_without_the_ai(tmp_path):
    outcome, *_ = research(tmp_path, model=FakeModel(model_json(hypotheses=[], observed_signals=[], verification_questions=[], unknowns=[])))
    assert outcome.report["overall_research_status"] == "completed_no_hypotheses"
    assert outcome.report["hypotheses"] == []
    again = service.run_research(business(), research_dir=tmp_path / "research", fetcher_factory=FakeNetwork().factory(),
                                 client_factory=lambda key: pytest.fail("AI used"), environ={}, now=NOW)
    assert again.from_cache


def test_the_model_cannot_add_problems_the_pages_do_not_show(tmp_path):
    claims = [{
        "description": "The studio is losing customers because bookings are slow.",
        "category": "customer_retention",
        "evidence": [{"source_id": "p2", "quote": "Private sessions are arranged by phone with the front desk"}],
        "why_it_might_matter": "Churn is likely high.",
        "what_is_unverified": "Everything.",
        "next_research_step": "Measure churn.",
    }]
    outcome, *_ = research(tmp_path, model=FakeModel(model_json(hypotheses=claims, verification_questions=["Why are revenues falling by 40%?"])))
    assert outcome.report["hypotheses"] == []
    assert outcome.report["verification_questions"] == []
    assert "losing" not in json.dumps(outcome.report["hypotheses"] + outcome.report["observed_signals"])


def test_too_little_text_skips_the_ai_entirely(tmp_path):
    thin = FakeNetwork({f"{HOST}/": html_response("<html><body><p>Coming soon.</p></body></html>")})
    outcome, _, model = research(tmp_path, network=thin, environ={})  # no key needed either
    assert outcome.api_calls == 0 and model.calls == []
    assert outcome.report["overall_research_status"] == "insufficient_content"
    assert outcome.report["hypotheses"] == [] and outcome.report["provenance"]["page_text_sent_to_model"] is False


@pytest.mark.parametrize(
    "biz",
    [
        business(provider=demo.DEMO_PROVIDER, website_url="https://demo.example/"),
        business(website_url=None),
        business(business_id=None),
    ],
    ids=["demo", "no-website", "unsaved"],
)
def test_ineligible_businesses_are_refused_before_any_network_use(tmp_path, biz):
    network = FakeNetwork()
    with pytest.raises(service.ResearchError) as error:
        research(tmp_path, network=network, biz=biz)
    assert error.value.code == "not_eligible" and network.lookups == []
    # The button is offered for any saved real business (a missing website is searched for first),
    # but never for demo or unsaved ones.
    assert service.is_eligible(biz, "live") == bool(biz.business_id and not biz.is_demo)


def test_eligibility_requires_live_mode_and_a_real_saved_business():
    assert service.is_eligible(business(), "live")
    assert not service.is_eligible(business(), "demo") and not service.is_eligible(None, "live")


def RawResponseFor(content_type):  # noqa: N802 - small test helper
    return RawResponse(200, {"content-type": content_type}, b"%PDF-1.4")


@pytest.mark.parametrize(
    "routes, code",
    [
        ({f"{HOST}/robots.txt": html_response("User-agent: *\nDisallow: /\n", content_type="text/plain")}, "robots_disallowed"),
        ({f"{HOST}/": html_response("", 500)}, "http_error"),
        ({f"{HOST}/": RawResponseFor("application/pdf")}, "not_html"),
    ],
    ids=["robots", "server-error", "pdf"],
)
def test_blocked_sites_stop_before_the_ai_and_save_nothing(tmp_path, routes, code):
    model = FakeModel(model_json())
    with pytest.raises(service.ResearchError) as error:
        research(tmp_path, network=FakeNetwork(routes), model=model)
    assert error.value.code == code and model.calls == [] and not (tmp_path / "research").exists()

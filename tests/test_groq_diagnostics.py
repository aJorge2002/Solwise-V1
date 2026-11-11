"""Groq failure diagnosis: sanitized diagnostics, permanent errors never retried, bounded usage.

MOCKED tests only: a fake opener replaces the network and every key and body here is fictional."""

from __future__ import annotations

import io
import json
import urllib.error
from email.message import Message

import pytest

from gambit.research import groq
from gambit.research.deep_research import analysis
from gambit.research.deep_research.contracts import Limits
from gambit.research.groq import GroqClient, GroqError
from test_deep_research import Env, FakeDeepModel

KEY = "gsk_FAKEKEYFAKEKEYFAKEKEY1234567890"


def http_error(status, body=None, headers=None):
    message = Message()
    for name, value in (headers or {}).items():
        message[name] = value
    raw = json.dumps(body).encode() if isinstance(body, dict) else (body or b"")
    return urllib.error.HTTPError(groq.ENDPOINT, status, "x", message, io.BytesIO(raw))


def client_for(outcome, seen=None):
    def opener(request, timeout):
        if seen is not None:
            seen.append(request)
        raise outcome

    return GroqClient(KEY, urlopen=opener)


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500])
def test_http_failures_keep_status_provider_code_message_request_id_and_retry_after(status):
    body = {"error": {"message": "Invalid schema: 'answered' is not allowed", "type": "invalid_request_error",
                      "code": "invalid_json_schema"}}
    headers = {"x-request-id": "req_01abc", "Retry-After": "12"}
    with pytest.raises(GroqError) as info:
        client_for(http_error(status, body, headers)).generate_json("s", "p")
    error = info.value
    assert error.status == status and error.provider_code == "invalid_json_schema"
    assert error.request_id == "req_01abc" and "Invalid schema" in error.diagnostic
    assert error.retry_after == (12.0 if status == 429 else error.retry_after)
    assert "Invalid schema" not in error.message  # provider text never reaches the user-facing message


def test_the_diagnostic_never_contains_keys_or_authorization_values():
    body = {"error": {"message": f"Bad key {KEY} sent as Authorization: Bearer abc.def-123 and gsk_OTHERKEY0000000000000000",
                      "code": "invalid_api_key"}}
    with pytest.raises(GroqError) as info:
        client_for(http_error(401, body)).generate_json("s", "p")
    text = " ".join(str(v) for v in vars(info.value).values())
    assert KEY not in text and "gsk_OTHERKEY" not in text and "abc.def-123" not in text
    assert len(info.value.diagnostic) <= 300


def test_an_unreadable_error_body_still_keeps_the_status():
    with pytest.raises(GroqError) as info:
        client_for(http_error(400, b"<html>nope</html>")).generate_json("s", "p")
    assert info.value.status == 400 and info.value.diagnostic is None and info.value.provider_code is None


@pytest.mark.parametrize("status", [400, 401, 403])
def test_permanent_http_errors_are_not_retried_and_are_logged_with_their_status(tmp_path, status):
    error = GroqError("rejected", f"Groq rejected the request (HTTP {status}).", status=status,
                      provider_code="bad_request", request_id="req_9", diagnostic="schema problem")
    model = FakeDeepModel(analysis_errors=[error])
    env = Env(tmp_path, model=model)
    report = env.run().report
    assert len(model.calls) == 1 and env.slept == []
    assert report["status"] == "failed" and report["stop_reason"] == "groq_error:rejected"
    step = next(s for s in report["steps"] if s.get("outcome") == "error:rejected")
    assert step["http_status"] == status and step["provider_code"] == "bad_request"
    assert step["request_id"] == "req_9" and step["diagnostic"] == "schema problem" and step["attempt"] == 1
    assert "gsk" not in json.dumps(report)


def test_an_oversized_analysis_fails_before_any_analysis_request(tmp_path):
    model = FakeDeepModel()
    env = Env(tmp_path, model=model, limits=Limits(max_prompt_tokens=50))
    report = env.run().report
    assert model.calls == [] and report["status"] == "failed" and report["stop_reason"] == "request_too_large"
    assert report["observations"] == [] and report["usage"]["analysis_requests"] == 0


def test_the_token_budget_stops_before_a_request_that_would_exceed_it(tmp_path):
    model = FakeDeepModel()
    env = Env(tmp_path, model=model, limits=Limits(max_total_tokens=3_000))
    report = env.run().report  # the search already reported 360 tokens; the analysis needs far more
    assert len(model.search_calls) == 1 and model.calls == []
    assert report["stop_reason"] == "token_budget" and report["status"] == "failed"


def test_normal_runs_stay_inside_the_default_token_budget(tmp_path):
    report = Env(tmp_path).run().report
    assert report["status"] == "completed" and report["usage"]["total_tokens"] < Limits().max_total_tokens


def _capture():
    seen = []

    def opener(request, timeout):
        seen.append(json.loads(request.data))
        raise http_error(400)

    return GroqClient(KEY, urlopen=opener), seen


def test_the_analysis_request_has_the_same_shape_as_the_working_website_request():
    client, seen = _capture()
    for kwargs in ({}, {"schema": analysis.RESPONSE_SCHEMA, "schema_name": analysis.SCHEMA_NAME}):
        with pytest.raises(GroqError):
            client.generate_json("s", "p", **kwargs)
    website, deep = seen
    assert set(website) == set(deep)
    for field in ("model", "max_completion_tokens", "temperature", "reasoning_effort"):
        assert website[field] == deep[field]
    assert website["response_format"]["json_schema"]["strict"] is deep["response_format"]["json_schema"]["strict"] is True
    assert deep["response_format"]["json_schema"]["name"] == "deep_research_analysis"


def _objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from _objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _objects(value)


def test_the_analysis_schema_meets_groqs_strict_mode_rules():
    objects = list(_objects(analysis.RESPONSE_SCHEMA))
    assert objects
    for obj in objects:
        assert obj["additionalProperties"] is False and sorted(obj["required"]) == sorted(obj["properties"])


def test_a_429_without_a_permitted_retry_fails_without_sleeping(tmp_path):
    error = GroqError("quota", "429", retry_after=5.0, status=429)
    model = FakeDeepModel(analysis_errors=[error] * 3)
    env = Env(tmp_path, model=model, limits=Limits(max_transient_retries=0))
    report = env.run().report
    assert len(model.calls) == 1 and env.slept == [] and report["stop_reason"] == "groq_error:quota"


def test_a_schema_rejection_keeps_the_models_reply_for_callers_with_their_own_checks():
    # 2026-11-10: Groq's strict schema refused live briefs that only lacked information_gaps.
    body = {"error": {"code": "json_validate_failed", "message": "Generated JSON does not match the expected schema.",
                      "failed_generation": '{"headline": "x"}'}}
    failure = groq._http_error(http_error(400, body))
    assert failure.provider_code == "json_validate_failed" and failure.failed_generation == '{"headline": "x"}'
    other = groq._http_error(http_error(400, {"error": {"code": "invalid_request_error", "failed_generation": "{}"}}))
    assert other.failed_generation is None          # only a schema rejection carries a reply worth reading

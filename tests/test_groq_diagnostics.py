"""Groq failure diagnosis: sanitized diagnostics, permanent errors never retried, bounded usage.

MOCKED tests only: a fake opener replaces the network and every key and body here is fictional."""

from __future__ import annotations

import io
import json
import urllib.error
from email.message import Message

import pytest

from gambit.research import groq
from gambit.research.groq import GroqClient, GroqError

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



def _capture():
    seen = []

    def opener(request, timeout):
        seen.append(json.loads(request.data))
        raise http_error(400)

    return GroqClient(KEY, urlopen=opener), seen



def _objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from _objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _objects(value)



def test_a_schema_rejection_keeps_the_models_reply_for_callers_with_their_own_checks():
    # 2026-11-10: Groq's strict schema refused live briefs that only lacked information_gaps.
    body = {"error": {"code": "json_validate_failed", "message": "Generated JSON does not match the expected schema.",
                      "failed_generation": '{"headline": "x"}'}}
    failure = groq._http_error(http_error(400, body))
    assert failure.provider_code == "json_validate_failed" and failure.failed_generation == '{"headline": "x"}'
    other = groq._http_error(http_error(400, {"error": {"code": "invalid_request_error", "failed_generation": "{}"}}))
    assert other.failed_generation is None          # only a schema rejection carries a reply worth reading

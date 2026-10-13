"""The real-provider smoke command: guarded so it can never spend without an explicit ceiling and approval.
These tests use a fake model; the real command is run by a person who has approved a spending ceiling."""

from __future__ import annotations

import socket

import pytest
from insights_support import FakeInsightModel

from gambit.insights import smoke

KEY = "gsk_SMOKE_KEY_must_never_be_printed"


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def reply_for_sample(prompt: str) -> dict:
    import json
    metrics = json.loads(prompt)["metrics"]
    net = next(m for m in metrics if m["label"] == "Net revenue" and m["period"].startswith("2024"))
    return {"summary": "", "items": [{"kind": "trend", "certainty": "calculated", "cites": [net["ref"]],
                                      "text": f"Net revenue was {net['display']} in the later period."}]}


def run(argv, *, key=KEY, model=None):
    lines: list[str] = []
    model = model or FakeInsightModel(reply_for_sample)
    code = smoke.main(argv, environ={"GROQ_API_KEY": key} if key else {}, client_factory=lambda k: model, out=lines.append)
    return code, "\n".join(lines), model


def test_it_refuses_to_run_without_a_ceiling_and_explicit_approval():
    for argv in ([], ["--max-usd", "0.01"], ["--approve-spend"]):
        code, output, model = run(argv)
        assert code == 2 and model.calls == []
        assert "--max-usd" in output and "--approve-spend" in output


def test_it_refuses_without_a_provider_key_and_never_prints_one():
    code, output, model = run(["--max-usd", "0.01", "--approve-spend"], key="")
    assert code == 2 and model.calls == [] and "GROQ_API_KEY" in output
    code, output, _ = run(["--max-usd", "0.01", "--approve-spend"])
    assert KEY not in output


@pytest.mark.parametrize("bad", ["abc", "-1", "0", "1e2", "50"])
def test_a_ceiling_must_be_a_small_positive_amount(bad):
    code, output, model = run(["--max-usd", bad, "--approve-spend"])
    assert code == 2 and model.calls == []


def test_one_request_on_synthetic_data_reports_tokens_and_cost_under_the_ceiling():
    code, output, model = run(["--max-usd", "0.01", "--approve-spend"])
    assert code == 0 and len(model.calls) == 1
    for expected in ("synthetic", "status: ok", "tokens: 1500 in, 500 out", "estimated cost: $0.000263", "ceiling: $0.010000"):
        assert expected in output, expected
    assert KEY not in output


def test_a_ceiling_below_the_worst_case_makes_no_call_at_all():
    code, output, model = run(["--max-usd", "0.000001", "--approve-spend"])
    assert code == 1 and model.calls == [] and "status: budget" in output

"""Sol's routes through the real app: private, consent first, CSRF, owner-scoped, capped, saved answers. Fake model, fake sign-in."""

from __future__ import annotations

import json

import pytest
from sol_support import ScriptedSolModel, say
from test_financial_upload_web import DECLINING, FinEnv
from gambit.insights import sol

REPLY = "Your net revenue fell 10.00%, from $100,000.00 to $90,000.00.\nNEXT: Check your sales by month."


def ask(env, client, question="What does my data mean?", **extra):
    return client.post("/sol/ask", data={"csrf": env.csrf(client), "question": question, "path": "/dashboard", **extra})


def consent(env, client):
    return client.post("/sol/consent", data={"csrf": env.csrf(client)})


def ledger_rows(env):
    import sqlite3
    with sqlite3.connect(env.tmp_path / "ai.db") as conn:
        return conn.execute("SELECT purpose, status, credits_charged FROM ai_usage").fetchall()


def owner_with_report(tmp_path, *replies, extra_env=None):
    env = FinEnv(tmp_path, model=ScriptedSolModel(*replies), extra_env=extra_env)
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    return env, alice, report_id


def test_signed_out_requests_never_reach_a_model(tmp_path):
    env = FinEnv(tmp_path, model=ScriptedSolModel(say("never")))
    client = env.app.test_client()
    for method, url in (("post", "/sol/ask"), ("post", "/sol/consent"), ("post", "/sol/clear"), ("get", "/sol/panel")):
        response = getattr(client, method)(url, data={"question": "hi"})
        assert response.status_code == 302 and "/login" in response.headers["Location"], url
    assert env.model.calls == []


def test_the_first_question_needs_consent_and_makes_no_call(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, say(REPLY))
    response = ask(env, alice)
    assert response.status_code == 403 and response.get_json()["state"] == "consent_needed"
    assert env.model.calls == []


def test_a_question_after_consent_is_answered_checked_and_charged_no_credit(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, say(REPLY))
    assert consent(env, alice).get_json() == {"ok": True}
    response = ask(env, alice)
    body = response.get_json()
    assert response.status_code == 200 and response.headers["Cache-Control"].startswith("no-store")
    assert body["state"] == "answered" and body["text"] == "Your net revenue fell 10.00%, from $100,000.00 to $90,000.00."
    assert body["next_step"] == "Check your sales by month."
    assert ledger_rows(env) == [("sol_question", "settled", 0)]
    first = env.model.first()
    assert first["page"] == "dashboard" and first["findings"] and first["figures"]
    assert set(first) <= {"note", "page", "tab", "business", "solwise", "guide", "figures", "findings", "missing", "not_in_report",
                          "not_available", "sales", "still_needed", "previous", "question"}


def test_the_same_question_about_the_same_figures_is_a_saved_answer_with_no_new_call(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, say(REPLY), say("second call must not happen"))
    consent(env, alice)
    first = ask(env, alice).get_json()
    again = ask(env, alice).get_json()
    assert again == first and len(env.model.calls) == 1 and len(ledger_rows(env)) == 1


def test_a_foreign_report_hint_is_a_404_and_makes_no_model_call(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, say(REPLY))
    bob = env.signed_in("bob@test.co")
    bobs_report = env.report_id(env.upload(bob, DECLINING))
    consent(env, alice)
    assert ask(env, alice, report=bobs_report).status_code == 404
    assert ask(env, alice, report="../etc").status_code == 404
    assert env.model.calls == []


def test_empty_and_overlong_questions_make_no_call(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, say(REPLY))
    consent(env, alice)
    assert ask(env, alice, question="   ").get_json()["state"] == "empty"
    long = ask(env, alice, question="x" * (sol.MAX_QUESTION_CHARS + 1))
    assert long.status_code == 400 and long.get_json()["state"] == "too_long"
    assert env.model.calls == []


def test_the_daily_cap_stops_a_third_question_and_says_when(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, say(REPLY), say(REPLY), extra_env={"GAMBIT_SOL_USER_DAILY_QUESTIONS": "2"})
    consent(env, alice)
    assert ask(env, alice, question="one?").get_json()["state"] == "answered"
    assert ask(env, alice, question="two?").get_json()["state"] == "answered"
    third = ask(env, alice, question="three?")
    assert third.status_code == 429 and third.get_json()["state"] == "limit" and int(third.headers["Retry-After"]) > 0
    assert "Nothing was charged" in third.get_json()["text"] and len(env.model.calls) == 2


def test_csrf_and_same_origin_are_required(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, say(REPLY))
    consent(env, alice)
    assert alice.post("/sol/ask", data={"question": "hi"}).status_code == 403
    assert alice.post("/sol/ask", data={"csrf": env.csrf(alice), "question": "hi"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert env.model.calls == []


def test_without_a_key_sol_says_it_is_unavailable(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, extra_env={"GROQ_API_KEY": ""})
    consent(env, alice)
    assert ask(env, alice).get_json()["state"] == "unavailable"


def test_panel_returns_consent_chips_and_the_owners_own_history_and_clear_wipes_it(tmp_path):
    env, alice, _ = owner_with_report(tmp_path, say(REPLY))
    panel = alice.get("/sol/panel?path=/dashboard&tab=revenue").get_json()
    assert panel["consented"] is False and panel["history"] == [] and panel["chips"]
    consent(env, alice)
    ask(env, alice)
    panel = alice.get("/sol/panel?path=/dashboard").get_json()
    assert panel["consented"] is True and [h["role"] for h in panel["history"]] == ["me", "sol"]
    assert panel["history"][1]["text"].startswith("Your net revenue fell")
    bob = env.signed_in("bob@test.co")
    assert bob.get("/sol/panel").get_json()["history"] == []
    assert alice.post("/sol/clear", data={"csrf": env.csrf(alice)}).get_json() == {"ok": True}
    assert alice.get("/sol/panel").get_json()["history"] == []


def test_a_bad_cap_setting_stops_startup(tmp_path):
    from gambit.web.app import AiConfigurationError
    with pytest.raises(AiConfigurationError):
        FinEnv(tmp_path, extra_env={"GAMBIT_SOL_USER_DAILY_QUESTIONS": "lots"})


def test_the_old_help_ask_route_is_gone(tmp_path):
    env = FinEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    assert alice.post("/help/ask", data={"csrf": env.csrf(alice), "question": "hi"}).status_code in (404, 405)

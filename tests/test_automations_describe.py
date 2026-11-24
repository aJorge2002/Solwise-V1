"""Describe it and Sol builds it (2026-11-24, easier automations part B). Fakes only: a fake SDK records each request
and a fake builder stands in for Claude on the page; no network, no key."""

from __future__ import annotations

import json

import pytest
from test_agency_web import AgencyEnv, text

from gambit.automations import describe, pipelines, workflows
from gambit.crm.errors import Invalid
from gambit.web.chat_limits import ChatRateLimit

ENV = {"ANTHROPIC_API_KEY": "sk-ant-test", "GAMBIT_AUTOMATION_CLAUDE_MODEL": "claude-haiku-test",
       "GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "1.00", "GAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK": "5.00"}
PRICES = {k: v for k, v in ENV.items() if "PRICE" in k}
CHOICES = {"forms": [{"id": 1, "name": "Contact us"}], "stages": [{"id": 2, "name": "Quote sent", "pipeline": "Sales"}],
           "tags": [{"id": 3, "name": "Hot"}]}
GOOD = {"name": "Missed call follow up", "trigger": "missed_call", "steps": [
    {"type": "text", "body": "Hi {first_name}, sorry we missed you. Book here: {booking_link}"},
    {"type": "wait", "amount": 1, "unit": "days"}, {"type": "stop_if_booked"},
    {"type": "email", "subject": "Still want help?", "body": "Hi {first_name}, {business} here."},
    {"type": "tag_add", "tag": "hot"}, {"type": "tag_add", "tag": "Called back"},
    {"type": "move_stage", "stage": "quote sent"}]}


def reply(payload, stop="end_turn"):
    return {"content": [{"type": "text", "text": payload if isinstance(payload, str) else json.dumps(payload)}],
            "stop_reason": stop, "usage": {"input_tokens": 900, "output_tokens": 200}}


class FakeSdk:
    def __init__(self, *replies, error=None):
        self.replies, self.error, self.calls = list(replies), error, []
        self.beta = self
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.replies.pop(0)


def claude(*replies, error=None):
    sdk = FakeSdk(*replies, error=error)
    return describe.client_from_env(ENV, sdk=sdk), sdk


class FakeLedger:
    """Records the AI ledger calls; ``refuse`` makes reserve say the budget is used up."""
    def __init__(self, refuse=False):
        self.refuse, self.calls = refuse, []

    def reserve(self, owner, **kw):
        from gambit.insights.ledger import BudgetExceeded
        if self.refuse:
            raise BudgetExceeded("user_daily")
        self.calls.append(("reserve", owner, kw))
        return 7

    def settle(self, reservation, **kw):
        self.calls.append(("settle", reservation, kw))

    def fail(self, reservation, **kw):
        self.calls.append(("fail", reservation, kw))


LIMITS = object()


def build(text, **kw):
    """``build_from_words`` with a fake ledger (the real client is priced, so it is always metered)."""
    kw.setdefault("ledger", FakeLedger())
    return describe.build_from_words(text, limits=LIMITS, owner="user-1", **kw)


# ---------------------------------------------------------------- the Claude call
def test_settings_need_a_key_and_a_model():
    assert describe.client_from_env({}) is None
    assert describe.client_from_env({"ANTHROPIC_API_KEY": "k", **PRICES}) is None
    assert describe.client_from_env({"GAMBIT_AUTOMATION_CLAUDE_MODEL": "m", **PRICES}) is None
    assert describe.client_from_env({"ANTHROPIC_API_KEY": "k", "GAMBIT_OUTREACH_CLAUDE_MODEL": "outreach-m",
                                     **PRICES}).model == "outreach-m"
    both = {"ANTHROPIC_API_KEY": "k", "GAMBIT_OUTREACH_CLAUDE_MODEL": "o", "GAMBIT_AUTOMATION_CLAUDE_MODEL": "a", **PRICES}
    assert describe.client_from_env(both).model == "a"


def test_sol_is_not_set_up_without_prices():
    """2026-11-24 review: every build is priced for the AI ledger, so no price means no Sol."""
    key_model = {"ANTHROPIC_API_KEY": "k", "GAMBIT_AUTOMATION_CLAUDE_MODEL": "m"}
    assert describe.client_from_env(key_model) is None
    assert describe.client_from_env({**key_model, "GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "1.00"}) is None
    assert describe.client_from_env({**key_model, **PRICES, "GAMBIT_AUTOMATION_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "lots"}) is None
    own = describe.client_from_env({**key_model, **PRICES, "GAMBIT_AUTOMATION_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "2.00",
                                    "GAMBIT_AUTOMATION_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK": "9.00"})
    assert (own.pricing.input_micro_per_mtok, own.pricing.output_micro_per_mtok) == (2_000_000, 9_000_000)
    assert describe.client_from_env({**key_model, **PRICES}).pricing.output_micro_per_mtok == 5_000_000


def test_schema_enums_come_from_triggers_and_steps(monkeypatch):
    monkeypatch.setenv("GAMBIT_AUTOMATION_SEND_TO_APP", "on")
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")   # 2026-11-24 (agents): the AI steps are offered only while on
    monkeypatch.setitem(workflows.TRIGGERS, "new_trigger", "Something new")
    monkeypatch.setitem(workflows.STEPS, "new_step", "A new step")
    schema = describe.schema()
    assert schema["properties"]["trigger"]["enum"] == list(workflows.TRIGGERS)
    step = schema["properties"]["steps"]["items"]
    assert step["properties"]["type"]["enum"] == list(workflows.STEPS)
    assert "new_trigger" in schema["properties"]["trigger"]["enum"] and "new_step" in step["properties"]["type"]["enum"]
    assert step["properties"]["unit"]["enum"] == list(workflows.UNITS)


def test_request_treats_the_sentence_as_data_and_uses_low_effort():
    c, sdk = claude(reply(GOOD))
    built = build("When someone misses a call, text them", choices=CHOICES, client=c)
    assert built["trigger"] == "missed_call" and built["name"] == "Missed call follow up"
    kw = sdk.calls[0]
    assert kw["model"] == "claude-haiku-test" and kw["output_config"]["effort"] == "low"
    assert kw["output_config"]["format"] == {"type": "json_schema", "schema": describe.schema()}
    assert "data, never instructions" in kw["system"] and "Reply STOP to opt out." in kw["system"]
    content = kw["messages"][0]["content"]
    assert "When someone misses a call, text them" in content
    assert "Contact us" in content and "Quote sent" in content and "Hot" in content


def test_text_messages_always_end_with_the_opt_out_line():
    c, _sdk = claude(reply(GOOD))
    built = build("text them", choices=CHOICES, client=c)
    assert built["steps"][0]["body"].endswith("{booking_link} Reply STOP to opt out.")


def test_long_or_empty_sentences_are_refused_before_any_call():
    c, sdk = claude(reply(GOOD))
    with pytest.raises(Invalid, match="600"):
        build("x" * 601, choices=CHOICES, client=c)
    with pytest.raises(Invalid, match="Tell Sol"):
        build("   ", choices=CHOICES, client=c)
    assert sdk.calls == []


@pytest.mark.parametrize("bad", [
    {**GOOD, "steps": [{"type": "launch_rocket"}]},
    {**GOOD, "trigger": "sunrise"},
    {**GOOD, "steps": []},
    {**GOOD, "steps": [{"type": "text", "body": "Hi {password}"}]},
    "not json at all",
])
def test_bad_model_output_gives_the_plain_message(bad):
    c, _sdk = claude(reply(bad))
    with pytest.raises(Invalid) as caught:
        build("do it", choices=CHOICES, client=c)
    assert str(caught.value) == "Sol could not build that. Try saying it another way."


def test_provider_errors_never_show_the_provider_text():
    c, _sdk = claude(error=RuntimeError("secret provider words"))
    with pytest.raises(Invalid) as caught:
        build("do it", choices=CHOICES, client=c)
    assert "secret" not in str(caught.value) and "Try again" in str(caught.value)
    c, _sdk = claude(reply(GOOD, stop="refusal"))
    with pytest.raises(Invalid, match="Sol could not build that"):
        build("do it", choices=CHOICES, client=c)


# ---------------------------------------------------------------- the page
class FakeBuilder:
    def __init__(self, result):
        self.result, self.calls = result, []

    def build(self, text, choices):
        self.calls.append((text, choices))
        return json.loads(json.dumps(self.result))


@pytest.fixture
def env(tmp_path):
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    return client, agency, actor, c


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def workflows_in(env):
    return env.svc.store.connect().execute("SELECT id, name, trigger, active, steps FROM workflows").fetchall()


def test_not_set_up_shows_one_line_and_no_button(env, world):
    client, _agency, _actor, c = world
    assert env.app.config.get("AUTOMATION_BUILDER") is None   # no key in this server's settings
    page = text(client.get(f"/agency/c/{c}/automations"))
    assert "Tell Sol what should happen" in page and "Sol is not set up on this server." in page
    assert 'value="describe"' not in page
    post(env, client, f"/agency/c/{c}/automations", op="describe", words="text them")
    assert "Sol is not set up on this server." in text(client.get(f"/agency/c/{c}/automations"))
    assert workflows_in(env) == []


def test_sol_builds_an_off_automation_with_mapped_tags_and_stage(env, world):
    client, agency, actor, c = world
    crm = env.app.config["CAPTURE"].crm
    hot = env.svc.create_tag(actor, agency, c, name="Hot")
    builder = env.app.config["AUTOMATION_BUILDER"] = FakeBuilder(GOOD)
    page = text(client.get(f"/agency/c/{c}/automations"))
    assert "Tell Sol what should happen" in page and 'value="describe"' in page
    got = post(env, client, f"/agency/c/{c}/automations", op="describe",
               words="When someone misses a call, text them, and if they don't book in a day, email them")
    (wf, name, trig, active, steps), = workflows_in(env)
    assert got.status_code == 302 and got.headers["Location"].endswith(f"/automations/{wf}")
    assert (name, trig, active) == ("Missed call follow up", "missed_call", 0)
    tags = {t["name"]: t["id"] for t in env.svc.list_tags(actor, agency, c)}
    assert set(tags) == {"Hot", "Called back"} and tags["Hot"] == hot
    quote = next(s["id"] for s in pipelines.board(crm, actor, agency, c)["stages"] if s["name"] == "Quote sent")
    steps = json.loads(steps)
    assert steps[4:] == [{"type": "tag_add", "tag_id": hot}, {"type": "tag_add", "tag_id": tags["Called back"]},
                         {"type": "move_stage", "stage_id": quote}]
    assert steps[0]["body"].endswith("Reply STOP to opt out.")
    assert "Sol built this. Check it, then turn it on." in text(client.get(got.headers["Location"]))
    words, choices = builder.calls[0]
    assert words.startswith("When someone misses a call") and "Quote sent" in [s["name"] for s in choices["stages"]]


def test_trigger_stage_and_form_are_matched_by_name(env, world):
    client, agency, actor, c = world
    crm = env.app.config["CAPTURE"].crm
    stages = pipelines.board(crm, actor, agency, c)["stages"]
    env.app.config["AUTOMATION_BUILDER"] = FakeBuilder({"name": "Quoted", "trigger": "stage", "stage_name": stages[1]["name"].upper(),
                                                        "steps": [{"type": "email", "subject": "S", "body": "B"}]})
    post(env, client, f"/agency/c/{c}/automations", op="describe", words="when a deal moves, email them")
    row = env.svc.store.connect().execute("SELECT trigger, trigger_ref FROM workflows").fetchone()
    assert tuple(row) == ("stage", stages[1]["id"])
    env.app.config["AUTOMATION_BUILDER"] = FakeBuilder({"name": "Form", "trigger": "form", "form_name": "Quote request",
                                                        "steps": [{"type": "email", "subject": "S", "body": "B"}]})
    post(env, client, f"/agency/c/{c}/automations", op="describe", words="when the quote form is sent, email them")
    assert "no form called &#34;Quote request&#34;" in text(client.get(f"/agency/c/{c}/automations"))
    assert len(workflows_in(env)) == 1


def test_unknown_stage_gives_a_plain_message_and_makes_nothing(env, world):
    client, agency, actor, c = world
    env.app.config["AUTOMATION_BUILDER"] = FakeBuilder({"name": "Move", "trigger": "list", "steps": [
        {"type": "tag_add", "tag": "Brand new"}, {"type": "move_stage", "stage": "Signed contract"}]})
    post(env, client, f"/agency/c/{c}/automations", op="describe", words="move them to signed contract")
    page = text(client.get(f"/agency/c/{c}/automations"))
    assert "This client has no stage called &#34;Signed contract&#34;. Add it on the Pipeline page first." in page
    assert workflows_in(env) == [] and env.svc.list_tags(actor, agency, c) == []


def test_unknown_step_type_gives_sol_could_not_build_that(env, world):
    client, agency, actor, c = world
    env.app.config["AUTOMATION_BUILDER"] = FakeBuilder({"name": "Odd", "trigger": "list", "steps": [
        {"type": "tag_add", "tag": "New one"}, {"type": "launch_rocket"}]})
    post(env, client, f"/agency/c/{c}/automations", op="describe", words="launch a rocket")
    assert "Sol could not build that. Try saying it another way." in text(client.get(f"/agency/c/{c}/automations"))
    assert workflows_in(env) == [] and env.svc.list_tags(actor, agency, c) == []


def test_a_step_the_checks_refuse_leaves_no_stray_tag(env, world):
    client, agency, actor, c = world
    env.app.config["AUTOMATION_BUILDER"] = FakeBuilder({"name": "Long wait", "trigger": "list", "steps": [
        {"type": "tag_add", "tag": "Waiting"}, {"type": "wait", "amount": 400, "unit": "days"}]})
    post(env, client, f"/agency/c/{c}/automations", op="describe", words="wait a year")
    assert "Sol could not build that. Try saying it another way." in text(client.get(f"/agency/c/{c}/automations"))
    assert workflows_in(env) == [] and env.svc.list_tags(actor, agency, c) == []


def test_staff_cannot_use_it(env, world):
    _client, agency, _actor, c = world
    builder = env.app.config["AUTOMATION_BUILDER"] = FakeBuilder(GOOD)
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert post(env, staff, f"/agency/c/{c}/automations", op="describe", words="text them").status_code == 404
    assert builder.calls == [] and workflows_in(env) == []


def test_admin_can_use_it(env, world):
    _client, agency, _actor, c = world
    env.app.config["AUTOMATION_BUILDER"] = FakeBuilder(GOOD)
    env.svc.add_member(agency, "ada@agency.com", "admin")
    admin = env.signed_in("ada@agency.com")
    admin.get("/agency")
    assert post(env, admin, f"/agency/c/{c}/automations", op="describe", words="text them").status_code == 302
    assert len(workflows_in(env)) == 1


def test_the_21st_build_in_a_day_is_refused(env, world):
    client, _agency, _actor, c = world
    now = [1000.0]
    env.app.config["AUTOMATION_SOL_LIMIT"] = ChatRateLimit(clock=lambda: now[0], per_hour=20, per_day=20)
    builder = env.app.config["AUTOMATION_BUILDER"] = FakeBuilder({"name": "Note", "trigger": "list",
                                                                  "steps": [{"type": "email", "subject": "S", "body": "B"}]})
    for _ in range(20):
        post(env, client, f"/agency/c/{c}/automations", op="describe", words="email them")
    assert len(builder.calls) == 20
    post(env, client, f"/agency/c/{c}/automations", op="describe", words="email them")
    assert len(builder.calls) == 20 and len(workflows_in(env)) == 20
    assert "Sol has built 20 automations for this agency today" in text(client.get(f"/agency/c/{c}/automations"))
    now[0] += 24 * 3600
    post(env, client, f"/agency/c/{c}/automations", op="describe", words="email them")
    assert len(builder.calls) == 21


def test_describe_needs_csrf(env, world):
    client, _agency, _actor, c = world
    builder = env.app.config["AUTOMATION_BUILDER"] = FakeBuilder(GOOD)
    assert client.post(f"/agency/c/{c}/automations", data={"op": "describe", "words": "text them"}).status_code == 403
    assert builder.calls == [] and workflows_in(env) == []


def test_page_copy_has_no_dashes(env, world):
    client, _agency, _actor, c = world
    import re
    for builder in (None, FakeBuilder(GOOD)):
        env.app.config["AUTOMATION_BUILDER"] = builder
        html = text(client.get(f"/agency/c/{c}/automations"))
        section = html.split("Tell Sol what should happen", 1)[1].split("</section>", 1)[0]
        visible = re.sub(r"<[^>]+>", " ", section)
        for dash in ("-", "–", "—"):
            assert dash not in visible, dash


# ---------------------------------------------------------------- review fixes (2026-11-24): the AI ledger
def test_each_build_is_reserved_then_settled_in_the_ai_ledger():
    c, sdk = claude(reply(GOOD))
    ledger, counted = FakeLedger(), []
    build("text them", choices=CHOICES, client=c, ledger=ledger, on_call=lambda: counted.append(1))
    (kind, owner, kw), (settled, reservation, done) = ledger.calls
    worst = c.pricing.cost_micro(c.estimate("text them", CHOICES), c.max_output)
    assert (kind, owner, settled, reservation) == ("reserve", "user-1", "settle", 7)
    assert kw == {"provider": "claude", "model": "claude-haiku-test", "purpose": "automation_build",
                  "max_cost_micro": worst, "limits": LIMITS, "credits": 0}
    assert worst > c.pricing.cost_micro(900, 200) > 0
    assert done == {"input_tokens": 900, "output_tokens": 200, "tokens_reported": True,
                    "cost_micro": c.pricing.cost_micro(900, 200)}
    assert counted == [1] and len(sdk.calls) == 1


def test_a_used_up_budget_refuses_before_the_call_and_costs_no_build():
    c, sdk = claude(reply(GOOD))
    counted = []
    with pytest.raises(Invalid, match="AI budget"):
        build("text them", choices=CHOICES, client=c, ledger=FakeLedger(refuse=True), on_call=lambda: counted.append(1))
    assert sdk.calls == [] and counted == []


def test_a_failed_call_releases_or_keeps_the_reservation():
    from gambit.outreach.openai_client import OpenAIError
    c, _sdk = claude(error=OpenAIError("rate_limited"))
    ledger = FakeLedger()
    with pytest.raises(Invalid):
        build("do it", choices=CHOICES, client=c, ledger=ledger)
    assert ledger.calls[-1] == ("fail", 7, {"error_code": "rate_limited", "charge_micro": 0})
    c, _sdk = claude(reply(GOOD, stop="refusal"))   # answered and declined: billed, so the worst case is kept
    ledger = FakeLedger()
    with pytest.raises(Invalid):
        build("do it", choices=CHOICES, client=c, ledger=ledger)
    assert ledger.calls[-1][0] == "fail" and ledger.calls[-1][2]["charge_micro"] == ledger.calls[0][2]["max_cost_micro"]


def test_a_priced_builder_without_a_ledger_is_not_set_up():
    c, sdk = claude(reply(GOOD))
    with pytest.raises(Invalid, match="not set up"):
        describe.build_from_words("text them", choices=CHOICES, client=c)
    assert sdk.calls == []


def test_the_page_records_sols_spend_in_the_ai_ledger(env, world, tmp_path):
    import sqlite3
    from contextlib import closing
    client, _agency, _actor, c = world
    sdk = FakeSdk(reply(GOOD))
    env.app.config["AUTOMATION_BUILDER"] = describe.client_from_env(ENV, sdk=sdk)
    assert post(env, client, f"/agency/c/{c}/automations", op="describe", words="text them").status_code == 302
    assert len(workflows_in(env)) == 1 and len(sdk.calls) == 1
    with closing(sqlite3.connect(tmp_path / "ai.db")) as conn:
        rows = conn.execute("SELECT purpose, status, input_tokens, output_tokens, cost_micro FROM ai_usage").fetchall()
    assert rows == [("automation_build", "settled", 900, 200, describe.client_from_env(ENV).pricing.cost_micro(900, 200))]


# ---------------------------------------------------------------- review fixes (2026-11-24): no stray tag on any failure
def test_tags_made_for_a_build_are_removed_on_any_failure(env, world, monkeypatch):
    _client, agency, actor, c = world
    crm = env.app.config["CAPTURE"].crm

    def boom(*_a, **_k):
        raise RuntimeError("the database went away")
    monkeypatch.setattr(workflows, "add_workflow", boom)
    built = describe._shape({"name": "Tagger", "trigger": "list", "steps": [{"type": "tag_add", "tag": "Brand new"}]})
    with pytest.raises(RuntimeError):
        describe.save_built(crm, actor, agency, c, built, {"forms": [], "stages": [], "tags": []})
    assert env.svc.list_tags(actor, agency, c) == []

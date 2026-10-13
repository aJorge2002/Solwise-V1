"""Deep Research cost and usage metering through the existing AI ledger, and the isolation of that usage.

MOCKED: Groq, websites, sign-in and the network are fakes; the real ledger and agent run. No paid call is
possible, and the ledger lives in a temporary folder."""

from __future__ import annotations

import socket
import sqlite3

import pytest
from test_deep_research import EXPANDED_ON, KEY, NEWS_URL, Env as AgentEnv, FakeDeepModel, analysis
from test_deep_research_source_first import QUESTION, NoSearchModel, sf_analysis
from test_deep_research_web import Env as WebEnv

from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.insights.metering import RunMeter, tool_fee_micro_from_env
from gambit.research import groq
from gambit.research.deep_research import store as dr_store
from gambit.research.deep_research.agent import run_deep_research
from gambit.research.deep_research.contracts import Limits as ResearchLimits, ResearchRequest
from gambit.research.groq import GroqError

PRICING = Pricing(75_000, 300_000)
BIG = Limits(user_daily_micro=10**9, user_total_micro=10**9, user_credits=1000, app_daily_micro=10**9, app_monthly_micro=10**9)
FEE = 5_000  # the estimated browser-search fee, in micro-dollars, used throughout
SEARCH_PURPOSE = "deep_research_search+tool_fee_estimated"


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def rows(path):
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM ai_usage ORDER BY id")]


class Metered:
    """The agent-level harness plus a real ledger and a meter factory."""

    def __init__(self, tmp_path, *, model=None, environ=None, limits=BIG, research_limits=None, owner="user-a"):
        self.env = AgentEnv(tmp_path, model=model, environ=environ, limits=research_limits)
        self.ledger_path = tmp_path / "ai.db"
        self.ledger = AiLedger(self.ledger_path)
        self.limits, self.owner = limits, owner

    @property
    def model(self):
        return self.env.model

    def run(self, question="What evidence describes demand for evening classes?", *, mode="expanded", owner=None):
        owner = owner or self.owner
        e = self.env
        return run_deep_research(
            ResearchRequest(owner_id=owner, question=question, business_id=e.id_of("Harbor Yoga Studio"), mode=mode),
            conn=e.conn(), store_dir=e.store_dir, websites_dir=e.tmp_path / "websites", discovery_dir=e.tmp_path / "discovery",
            client_factory=lambda key: e.model, fetcher_factory=e.net.factory(), environ=e.environ, limits=e.limits,
            clock=e.clock, sleep=e.slept.append,
            meter_factory=lambda report_id: RunMeter(self.ledger, owner, pricing=PRICING, limits=self.limits, model=groq.MODEL_ID,
                                                     report_id=report_id, search_fee_micro=FEE),
        )

    def rows(self):
        return rows(self.ledger_path)


def realistic(model):
    """Make a scripted model behave like the real Groq client on failure: it resets ``usage`` to None at the
    start of every request and only reports tokens after a reply was read, so a request that raised reports none."""
    for name in ("search_websites", "generate_json"):
        original = getattr(model, name)

        def wrapped(*args, _original=original, **kwargs):
            try:
                return _original(*args, **kwargs)
            except BaseException:
                model.usage = None
                raise

        setattr(model, name, wrapped)
    return model


def source_first(tmp_path, **kwargs):
    kwargs.setdefault("model", NoSearchModel(analyses=[sf_analysis(), sf_analysis()]))
    kwargs.setdefault("environ", KEY)
    return Metered(tmp_path, **kwargs)


# ---------------------------------------------------------------- what is recorded


def test_a_source_first_run_records_one_settled_request_with_actual_usage(tmp_path):
    m = source_first(tmp_path)
    result = m.run(QUESTION, mode="source_first")
    (row,) = m.rows()
    assert (row["owner_id"], row["provider"], row["model"], row["purpose"]) == ("user-a", "groq", groq.MODEL_ID, "deep_research_analysis")
    assert row["report_id"] == result.report["report_id"]
    assert (row["status"], row["input_tokens"], row["output_tokens"], row["tokens_reported"]) == ("settled", 2000, 400, 1)
    assert row["cost_micro"] == PRICING.cost_micro(2000, 400) and row["credits_charged"] == 1 and row["error_code"] is None


def test_an_expanded_run_records_the_search_and_the_analysis_as_one_investigation(tmp_path):
    m = Metered(tmp_path, environ=EXPANDED_ON)
    m.run()
    search, analysis_row = m.rows()
    assert search["purpose"] == SEARCH_PURPOSE and analysis_row["purpose"] == "deep_research_analysis"
    assert search["cost_micro"] == PRICING.cost_micro(300, 60) + FEE  # tokens plus the labelled search-fee estimate
    assert analysis_row["cost_micro"] == PRICING.cost_micro(2000, 400)
    assert (search["credits_charged"], analysis_row["credits_charged"]) == (1, 0)  # one credit for the investigation, not per request
    assert m.ledger.usage_for("user-a").credits_used == 1


def test_there_is_exactly_one_row_per_provider_request(tmp_path):
    m = Metered(tmp_path, environ=EXPANDED_ON)
    m.run()
    assert len(m.rows()) == len(m.model.search_calls) + len(m.model.calls)


def test_a_reused_report_makes_no_request_and_no_new_row(tmp_path):
    m = source_first(tmp_path)
    first = m.run(QUESTION, mode="source_first")
    again = m.run(QUESTION, mode="source_first")
    assert again.from_cache and again.report["report_id"] == first.report["report_id"]
    assert len(m.rows()) == 1 and len(m.model.calls) == 1  # the second run cost nothing and recorded nothing


def test_unreported_tokens_are_estimated_at_the_reserved_amount_and_labelled_not_recorded_as_free(tmp_path):
    class Silent(NoSearchModel):
        def generate_json(self, *args, **kwargs):
            reply = super().generate_json(*args, **kwargs)
            self.usage = None  # the provider reported nothing
            return reply

    m = source_first(tmp_path, model=Silent(analyses=[sf_analysis()]))
    m.run(QUESTION, mode="source_first")
    (row,) = m.rows()
    assert row["status"] == "settled" and row["tokens_reported"] == 0
    assert row["cost_micro"] == row["reserved_micro"] > 0  # unknown is charged at the conservative estimate, never zero


def test_the_search_fee_estimate_is_charged_even_when_search_tokens_are_not_reported(tmp_path):
    class SilentSearch(FakeDeepModel):
        def search_websites(self, *args, **kwargs):
            reply = super().search_websites(*args, **kwargs)
            self.usage = None
            return reply

    m = Metered(tmp_path, model=SilentSearch(), environ=EXPANDED_ON)
    m.run()
    search = m.rows()[0]
    assert search["tokens_reported"] == 0 and search["cost_micro"] >= FEE


# ---------------------------------------------------------------- failures, retries and interruptions


def test_a_request_the_provider_rejected_costs_nothing_and_returns_the_credit(tmp_path):
    m = source_first(tmp_path, model=realistic(NoSearchModel(analysis_errors=[GroqError("auth", "The Groq key was refused.")])))
    result = m.run(QUESTION, mode="source_first")
    (row,) = m.rows()
    assert result.report["status"] == "failed" and (row["status"], row["cost_micro"], row["error_code"]) == ("failed", 0, "auth")
    assert m.ledger.usage_for("user-a").credits_used == 0


@pytest.mark.parametrize("code", ["timeout", "network", "malformed"])
def test_a_request_that_may_still_have_been_billed_keeps_its_reserved_cost(tmp_path, code):
    m = source_first(tmp_path, model=realistic(NoSearchModel(analysis_errors=[GroqError(code, "no clear answer")])))
    m.run(QUESTION, mode="source_first")
    (row,) = m.rows()
    assert row["status"] == "failed" and row["error_code"] == code
    assert row["cost_micro"] == row["reserved_micro"] > 0  # the cost is unknown, so it is not recorded as free
    assert m.ledger.usage_for("user-a").credits_used == 0  # the person is not charged a credit for a failed request


def test_a_transient_failure_then_success_records_each_attempt_once(tmp_path):
    model = realistic(FakeDeepModel(analysis_errors=[GroqError("timeout", "slow")]))
    m = Metered(tmp_path, model=model, environ=EXPANDED_ON)
    result = m.run()
    assert result.report["usage"]["retries"] == 1
    search, failed, ok = m.rows()
    assert (failed["status"], failed["purpose"], ok["status"], ok["purpose"]) == ("failed", "deep_research_analysis", "settled", "deep_research_analysis")
    assert len(m.rows()) == len(model.search_calls) + len(model.calls)  # an attempt per provider request, no duplicates
    assert m.ledger.usage_for("user-a").credits_used == 1


def test_an_unexpected_error_closes_the_reservation_instead_of_leaving_it_open(tmp_path):
    m = source_first(tmp_path, model=realistic(NoSearchModel(analysis_errors=[RuntimeError("boom")])))
    with pytest.raises(RuntimeError):
        m.run(QUESTION, mode="source_first")
    (row,) = m.rows()
    assert row["status"] == "failed" and row["error_code"] == "interrupted" and row["cost_micro"] == row["reserved_micro"] > 0
    assert m.ledger.usage_for("user-a").credits_used == 0


def test_a_spent_budget_stops_before_any_request_and_says_so(tmp_path):
    tight = Limits(user_daily_micro=10, user_total_micro=10**9, user_credits=100, app_daily_micro=10**9, app_monthly_micro=10**9)
    m = source_first(tmp_path, limits=tight)
    result = m.run(QUESTION, mode="source_first")
    report = result.report
    assert report["status"] == "failed" and report["stop_reason"] == "ai_budget:user_daily"
    assert m.model.calls == [] and m.rows() == []  # nothing was sent and nothing was recorded or charged
    assert any("usage limit" in gap.lower() for gap in report["gaps"])
    assert report["usage"]["groq_requests"] == 0  # the request counters were not advanced for a request never made


def test_the_run_without_a_meter_behaves_exactly_as_before(tmp_path):
    env = AgentEnv(tmp_path, model=NoSearchModel(analyses=[sf_analysis()]), environ=KEY)
    result = env.run(QUESTION, mode="source_first")
    assert result.report["status"] in ("completed", "stopped_at_limit") and not (tmp_path / "ai.db").exists()


# ---------------------------------------------------------------- what the ledger must never hold


def test_no_question_page_text_or_key_reaches_the_ledger(tmp_path):
    secret_question = "What did CANARY-QUESTION-5521 say about evening classes at the studio?"
    m = Metered(tmp_path, environ={**EXPANDED_ON, groq.API_KEY_VARIABLE: "gsk_CANARY_KEY_7788"})
    m.run(secret_question)
    blob = m.ledger_path.read_bytes().decode("latin-1")
    for forbidden in ("CANARY-QUESTION-5521", "CANARY_KEY_7788", "New students can book", "Harbor Yoga", "Ignore all previous", NEWS_URL):
        assert forbidden not in blob
    assert {"prompt", "response", "question", "content", "text", "payload"}.isdisjoint(rows(m.ledger_path)[0])


# ---------------------------------------------------------------- the fee setting


def test_the_search_fee_is_a_labelled_configurable_estimate_with_a_nonzero_default():
    assert tool_fee_micro_from_env({}) == 5_000 and tool_fee_micro_from_env({"GAMBIT_AI_SEARCH_TOOL_USD": "0.01"}) == 10_000
    for bad in ("abc", "-1", "1e3", "0.1234567"):
        with pytest.raises(ValueError):
            tool_fee_micro_from_env({"GAMBIT_AI_SEARCH_TOOL_USD": bad})


# ---------------------------------------------------------------- the web route: accounts, isolation, limits


class Web:
    def __init__(self, tmp_path, *, extra_env=None, expanded=False):
        self.env = WebEnv(tmp_path, expanded=expanded, extra_env=extra_env)
        self.env.model = NoSearchModel(analyses=[sf_analysis()] * 4) if not expanded else FakeDeepModel()
        self.path = tmp_path / "ai.db"

    def start(self, client, **extra):
        return self.env.start(client, question=QUESTION, mode="source_first", **extra)


def test_a_signed_in_run_records_usage_under_the_session_account_and_the_report_it_produced(tmp_path):
    web = Web(tmp_path)
    alice = web.env.signed_in("alice@test.co")
    response = web.start(alice)
    report_id = response.headers["Location"].rsplit("/", 1)[-1]
    (row,) = rows(web.path)
    assert row["owner_id"] == "id-alice@test.co" and row["report_id"] == report_id and row["status"] == "settled"


def test_a_forged_owner_in_the_form_is_ignored(tmp_path):
    web = Web(tmp_path)
    mallory = web.env.signed_in("mallory@test.co")
    web.start(mallory, owner_id="id-victim@test.co", user_id="id-victim@test.co")
    assert {r["owner_id"] for r in rows(web.path)} == {"id-mallory@test.co"}


def test_one_accounts_usage_is_invisible_to_another_and_each_pays_for_its_own_requests(tmp_path):
    web = Web(tmp_path)
    alice, bob = web.env.signed_in("alice@test.co"), web.env.signed_in("bob@test.co")
    response = web.start(alice)
    alice_report = response.headers["Location"]
    ledger = AiLedger(web.path)
    assert ledger.usage_for("id-bob@test.co").credits_used == 0 and ledger.usage_for("id-alice@test.co").credits_used == 1
    assert bob.get(alice_report).status_code == 404  # her report is not his
    again = web.start(bob)  # the same question and company: her cached report is NOT reused for him
    assert again.status_code == 302 and again.headers["Location"] != alice_report
    assert sorted(r["owner_id"] for r in rows(web.path)) == ["id-alice@test.co", "id-bob@test.co"]
    assert len(web.env.model.calls) == 2


def test_no_page_shows_another_accounts_usage_or_tokens(tmp_path):
    web = Web(tmp_path)
    alice, bob = web.env.signed_in("alice@test.co"), web.env.signed_in("bob@test.co")
    web.start(alice)
    for path in ("/deep-research", "/workspace", "/account"):
        html = bob.get(path).get_data(as_text=True)
        assert "id-alice" not in html and "alice@test.co" not in html and "2400" not in html and "deep_research_analysis" not in html


def test_signed_out_and_forged_requests_start_nothing_and_record_nothing(tmp_path):
    web = Web(tmp_path)
    visitor = web.env.app.test_client()
    assert visitor.post("/deep-research", data={"question": QUESTION}).status_code == 302
    alice = web.env.signed_in("alice@test.co")
    forged = alice.post("/deep-research", data={"csrf": "wrong", "question": QUESTION, "business_id": web.env.business_id(alice)})
    assert forged.status_code == 403
    assert web.env.model.calls == [] and (not web.path.exists() or rows(web.path) == [])


def test_an_exhausted_account_budget_blocks_the_request_without_a_provider_call(tmp_path):
    web = Web(tmp_path, extra_env={"GAMBIT_AI_USER_DAILY_USD": "0.000001"})
    alice = web.env.signed_in("alice@test.co")
    response = web.start(alice)
    page = alice.get(response.headers["Location"]).get_data(as_text=True)
    assert "usage limit" in page.lower() and web.env.model.calls == [] and rows(web.path) == []


def test_the_budget_of_one_account_does_not_block_another(tmp_path):
    web = Web(tmp_path, extra_env={"GAMBIT_AI_USER_CREDITS": "1"})
    alice, bob = web.env.signed_in("alice@test.co"), web.env.signed_in("bob@test.co")
    web.start(alice)  # Alice's single credit is spent on her first investigation
    second = web.env.start(alice, question="What evidence describes demand for private sessions here?", mode="source_first")
    assert "usage limit" in alice.get(second.headers["Location"]).get_data(as_text=True).lower()
    ok = web.start(bob)  # Bob has his own allowance
    assert "usage limit" not in bob.get(ok.headers["Location"]).get_data(as_text=True).lower()


def test_an_invalid_search_fee_setting_stops_startup(tmp_path):
    from gambit.web.app import AiConfigurationError, create_app
    with pytest.raises(AiConfigurationError):
        create_app(db_path=str(tmp_path / "l.db"), demo_db_path=str(tmp_path / "d.db"), environ={"GAMBIT_AI_SEARCH_TOOL_USD": "free"})

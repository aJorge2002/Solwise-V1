"""2026-11-08 onboarding: seven questions, a bounded AI follow-up and brief before sign-up, server-side drafts claimed on
sign-in, and the first paid task. Real Flask routes and SQLite; a fake model; no network."""

from __future__ import annotations

import json
import re

import pytest
from test_billing import STRIPE_ENV, make_paid, FakeGateway  # noqa: F401  (FakeGateway: paid_env style)
from test_financial_upload_web import FinEnv, text

from gambit.brief import ai, fallback
from gambit.brief import questions as q
from gambit.brief.store import DraftStore, StaleDraft
from gambit.web.brief_routes import COOKIE, first_task, suggested_plan


class Form(dict):
    def getlist(self, key):
        value = self.get(key)
        return value if isinstance(value, list) else ([value] if value else [])


GOOD_FOLLOW = {"schema_version": 1, "acknowledgement": "You mentioned steady work but unclear profit.",
               "question": "Which jobs tend to take longer than you expected?",
               "options": [{"id": "option_1", "label": "Small jobs"}, {"id": "option_2", "label": "Larger projects"},
                           {"id": "option_3", "label": "Both"}], "based_on_answer_ids": ["obstacle"]}
GOOD_BRIEF = {"schema_version": 1, "headline": "Start with the jobs that leave you less.",
              "business_summary": "You run a service business and are unsure which jobs leave enough after the work.",
              "reported_facts": [{"text": "Busy, but unsure which jobs are worth it.", "answer_ids": ["obstacle"]}],
              "working_hypothesis": {"title": "Some jobs may cost more than they earn", "answer_ids": ["obstacle"],
                                     "explanation": "Some jobs may take more time than their price reflects. That is a possibility to check."},
              "first_action": {"title": "Compare three recent jobs", "minutes": 10, "answer_ids": ["time_available"],
                               "instruction": "Pick three recent jobs and write the price, direct costs and hours for each."},
              "questions_to_investigate": ["Which jobs need a closer look?", "What would make them comparable?"],
              "information_gaps": ["Hours recorded per job."]}


class FakeModel:
    """Answers the onboarding schemas; every call is recorded."""

    def __init__(self, follow=GOOD_FOLLOW, brief=GOOD_BRIEF, fail=False):
        self.follow, self.brief, self.fail, self.calls = follow, brief, fail, []
        self.usage = None

    def generate_json(self, system, prompt, *, schema=None, schema_name="", max_completion_tokens=None):
        self.calls.append((schema_name, prompt))
        if self.fail:
            raise RuntimeError("provider down")
        return json.dumps(self.follow if schema_name == "onboarding_follow_up" else self.brief)


ANSWERS = [
    (1, {"business_type": "service", "business_description": ""}),
    (2, {"primary_goal": "profit", "goal_text": ""}),
    (3, {"obstacle": "We are busy but I cannot tell which jobs are worth it"}),
    (4, {"follow_up_answer": "option_2"}),
    (5, {"available_records": ["costs", "notes"]}),
    (6, {"review_frequency": "weekly"}),
    (7, {"time_available": "10"}),
]


@pytest.fixture
def env(tmp_path):
    model = FakeModel()
    env = FinEnv(tmp_path, model=model, extra_env={"GAMBIT_PAYWALL": "1", **STRIPE_ENV})
    env.fake = model
    return env


def csrf_of(client):
    client.get("/get-started/q/1")
    with client.session_transaction() as sess:
        return sess["csrf"]


def answer(client, step, data, token=None):
    form = {"csrf": token or csrf_of(client), **data}
    page = client.get(f"/get-started/q/{step}")
    match = re.search(r'name="revision" value="(\d+)"', text(page))
    form.setdefault("revision", match.group(1) if match else "0")
    return client.post(f"/get-started/q/{step}", data=form)


def finish(client, answers=ANSWERS):
    token = csrf_of(client)
    response = None
    for step, data in answers:
        response = answer(client, step, data, token)
    return response


# ============================================================== questions (pure)

def test_question_one_needs_a_description_for_something_else():
    out = q.read_step(1, Form(business_type="other"), {})
    assert out.errors == {"business_description": "Describe your business in a sentence."}
    out = q.read_step(1, Form(business_type="other", business_description="  Mobile   dog grooming "), {})
    assert out.changes == {"business_type": "other", "business_description": "Mobile dog grooming"}
    assert q.read_step(1, Form(business_type="bank"), {}).errors


def test_a_goal_in_own_words_is_kept_without_forcing_a_choice():
    out = q.read_step(2, Form(goal_text="Decide whether to open on Sundays"), {})
    assert out.changes == {"primary_goal": "unsure", "goal_text": "Decide whether to open on Sundays"}
    answers, *_ = q.apply({}, 2, out.changes)
    assert q.goal_phrase(answers) == "Decide whether to open on Sundays"
    assert ("Goal" in [r[1] for r in q.recap(answers)]) and "Your own goal" in [r[2] for r in q.recap(answers)]


def test_i_need_help_getting_started_is_exclusive_and_text_is_capped():
    assert q.read_step(5, Form(available_records=["nothing_yet", "costs"]), {}).errors
    assert q.read_step(5, Form(available_records=["costs", "evil"]), {}).changes == {"available_records": ["costs"]}
    assert len(q.read_step(3, Form(obstacle="z" * 900), {}).changes["obstacle"]) == 500   # field limits keep the total under 2,500


def test_changing_the_goal_clears_the_follow_up_and_the_brief():
    answers = {"_steps": [1, 2, 3, 4], "primary_goal": "profit", "follow_up": {"question": "x"}, "follow_up_answer": "option_1"}
    merged, follow_stale, brief_stale = q.apply(answers, 2, {"primary_goal": "sales", "goal_text": ""})
    assert follow_stale and brief_stale and "follow_up" not in merged and 4 not in merged["_steps"]
    same, follow_stale, brief_stale = q.apply(merged, 6, {"review_frequency": "weekly"})
    assert not follow_stale and brief_stale and same["primary_goal"] == "sales"


@pytest.mark.parametrize("business,goal,expected", [
    ("service", "profit", "Which part is hardest to see clearly?"), ("retail", "sales", "Where would you like more clarity?"),
    ("service", "priorities", "What most often stops the next step?"), ("service", "decision", "What decision are you weighing?"),
    ("service", "unsure", "Which starting point feels most useful?"),
    ("prelaunch", "profit", "What do you need to work out first?"), ("prelaunch", "sales", "What do you need to test first?"),
])
def test_every_branch_has_a_default_follow_up_with_an_uncertain_choice(business, goal, expected):
    answers = {"business_type": business, "primary_goal": goal}
    follow = q.default_follow_up(answers)
    labels = [o["label"] for o in q.follow_up_options(follow)]
    assert follow["question"] == expected and (labels[-1] in (q.NOT_SURE, "Something else"))
    assert len(q.chips(answers)) == 4


def test_prelaunch_relabels_profit_and_sales():
    labels = {o.id: o.label for o in q.goal_options({"business_type": "prelaunch"})}
    assert labels["profit"] == "Understand my likely costs and pricing" and labels["sales"] == "Plan how to find my first customers"


# ============================================================== AI output checks

def full_answers(**extra):
    answers = {"_steps": list(range(1, 8)), "business_type": "service", "primary_goal": "profit",
               "obstacle": "Busy but unsure which jobs pay", "follow_up_answer": "option_1", "available_records": ["costs"],
               "review_frequency": "weekly", "time_available": "10"}
    answers.update(extra)
    return answers


def test_a_good_brief_passes_and_is_marked_as_ai():
    made = ai.check_brief(GOOD_BRIEF, full_answers())
    assert made["source"] == "ai" and made["first_action"]["minutes"] == 10


@pytest.mark.parametrize("change", [
    {"headline": "Your margin is 12% below peers"}, {"business_summary": "You lose $4,000 a month."},
    {"headline": "<script>alert(1)</script>"}, {"headline": "Connect QuickBooks for automatic insight"},
    {"first_action": {**GOOD_BRIEF["first_action"], "minutes": 45}},
    {"reported_facts": [{"text": "Revenue fell sharply.", "answer_ids": ["revenue"]}]},
    {"questions_to_investigate": ["Only one?"]}, {"extra": "field"},
    {"headline": "Visit https://evil.example to upgrade"},
    {"working_hypothesis": {**GOOD_BRIEF["working_hypothesis"], "title": "Profitability varies by job size"}},
    {"working_hypothesis": {**GOOD_BRIEF["working_hypothesis"], "explanation": "Large jobs lose money for you."}},
])
def test_briefs_with_numbers_promises_markup_or_untraceable_facts_are_refused(change):
    assert ai.check_brief({**GOOD_BRIEF, **change}, full_answers()) is None


def test_input_key_aliases_are_accepted_and_unknown_citations_dropped():
    brief = json.loads(json.dumps(GOOD_BRIEF))
    brief["first_action"]["answer_ids"] = ["time_available_minutes", "made_up"]
    brief["questions_to_investigate"] = ["Which jobs need a closer look", "What would make them comparable?"]
    made = ai.check_brief(brief, full_answers())
    assert made["first_action"]["answer_ids"] == ["time_available"] and made["questions_to_investigate"][0].endswith("?")


def test_extra_questions_and_gaps_are_trimmed_not_refused():
    made = ai.check_brief({**GOOD_BRIEF, "questions_to_investigate": ["One?", "Two?", "Three?"],
                           "information_gaps": ["a", "b", "c", "d"]}, full_answers())
    assert made["questions_to_investigate"] == ["One?", "Two?"] and len(made["information_gaps"]) == 3
    assert ai.check_brief({**GOOD_BRIEF, "information_gaps": []}, full_answers())["information_gaps"] == []


def test_the_model_sees_the_same_answer_ids_it_must_cite():
    payload = q.model_input(full_answers(), ai.CAPABILITIES)
    assert "time_available" in payload and "time_available_minutes" not in payload and "follow_up_question" not in payload


def test_a_fact_may_only_cite_answers_the_owner_gave():
    answers = full_answers(obstacle="")
    assert ai.check_brief(GOOD_BRIEF, answers) is None   # cites "obstacle", which was skipped


def test_follow_up_checks():
    answers = full_answers()
    assert ai.check_clarify(GOOD_FOLLOW, answers)["options"][1]["label"] == "Larger projects"
    repeat = {**GOOD_FOLLOW, "question": "What would make the biggest difference right now?"}
    assert ai.check_clarify(repeat, answers) is None
    assert ai.check_clarify({**GOOD_FOLLOW, "options": GOOD_FOLLOW["options"][:1]}, answers) is None
    assert ai.check_clarify({**GOOD_FOLLOW, "based_on_answer_ids": ["review_frequency"]}, answers) is None


@pytest.mark.parametrize("branch", ["profit", "sales", "priorities", "decision", "unsure"])
@pytest.mark.parametrize("records", [["costs"], ["nothing_yet"]])
def test_basic_briefs_hold_no_invented_numbers(branch, records):
    brief = fallback.basic_brief(full_answers(primary_goal=branch, available_records=records))
    prose = json.dumps(brief)
    assert brief["source"] == "basic" and not re.search(r"[$%]|\d{3,}", prose)
    assert len(brief["questions_to_investigate"]) == 2 and brief["first_action"]["minutes"] == 10


def test_meaningfully_different_answers_make_different_basic_briefs():
    heads = {fallback.basic_brief(full_answers(primary_goal=g))["headline"] for g in ("profit", "sales", "priorities", "decision")}
    assert len(heads) == 4
    assert fallback.basic_brief(full_answers(business_type="prelaunch", primary_goal="sales"))["headline"] == "Make your first customer specific."


# ============================================================== drafts

def test_drafts_expire_claims_are_single_owner_and_stale_tabs_cannot_overwrite(tmp_path):
    clock = [1000.0]
    store = DraftStore(tmp_path / "d.db", clock=lambda: clock[0])
    token, draft = store.create()
    assert token not in (tmp_path / "d.db").read_bytes().decode("latin-1")
    first = store.save(draft.token_hash, 0, {"a": 1}, clear_brief=True)
    with pytest.raises(StaleDraft):
        store.save(draft.token_hash, 0, {"a": 2}, clear_brief=True)
    assert store.claim(token, "u1") and not store.claim(token, "u2") and store.for_owner("u1").revision == first.revision
    other, _ = store.create()
    clock[0] += 24 * 3600 + 1
    assert store.get(other) is None and store.get(token) is not None   # claimed drafts do not expire
    assert not store.claim(other, "u3")


def test_ai_calls_are_capped_per_draft_and_per_day(tmp_path):
    store = DraftStore(tmp_path / "d.db")
    _, a = store.create()
    _, b = store.create()
    assert store.reserve_call(a.token_hash, "clarify", 1, 3) and not store.reserve_call(a.token_hash, "clarify", 1, 3)
    assert store.reserve_call(b.token_hash, "brief", 2, 3) and store.reserve_call(b.token_hash, "brief", 2, 3)
    assert not store.reserve_call(a.token_hash, "brief", 2, 3)   # the server's daily cap (3) is reached


# ============================================================== the web journey

def test_the_opening_screen_states_price_and_availability(env):
    page = text(env.app.test_client().get("/"))
    assert "Your business." in page and "A clearer next move." in page and "Find my next move" in page
    assert "Free preview" in page and "No card needed" in page and "Plans from $9.99/month" in page
    assert "/get-started/example" in page and "/pricing" in page


def test_without_stripe_the_opening_says_paid_plans_are_opening_soon(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_PAYWALL": "1"})
    assert "Paid plans opening soon" in text(env.app.test_client().get("/"))


def test_the_example_is_a_labelled_fictional_brief(env):
    page = text(env.app.test_client().get("/get-started/example?case=prelaunch"))
    assert "Example business" in page and "fictional" in page and "Make the next decision small enough to test." in page


def test_the_full_journey_uses_one_follow_up_and_one_brief_call(env):
    client = env.app.test_client()
    response = finish(client)
    assert response.headers["Location"].endswith("/get-started/brief")
    names = [c[0] for c in env.fake.calls]
    assert names == ["onboarding_follow_up", "business_brief"]
    page = text(client.get("/get-started/brief"))
    assert "Start with the jobs that leave you less." in page and "Based on your answers, not financial records." in page
    assert "Save my brief and continue" in page and "AI personalization is temporarily unavailable" not in page
    assert "Which jobs tend to take longer than you expected?" in text(client.get("/get-started/q/4"))
    # unchanged answers reuse the brief; no new call
    client.post("/get-started/brief", data={"csrf": csrf_of(client)})
    assert len(env.fake.calls) == 2


def test_answer_text_never_goes_into_an_address(env):
    client = env.app.test_client()
    token = csrf_of(client)
    for step, data in ANSWERS:
        response = answer(client, step, data, token)
        assert "busy" not in response.headers.get("Location", "").lower()
    assert "worth it" not in text(client.get("/get-started/brief")).split("Save my brief")[1].split("href=")[1][:200]


def test_a_failing_model_gives_the_honest_basic_brief(env):
    env.fake.fail = True
    client = env.app.test_client()
    finish(client)
    page = text(client.get("/get-started/brief"))
    assert "AI personalization is temporarily unavailable" in page and "Line up three recent sales or jobs" in page
    assert "Which part is hardest to see clearly?" in text(client.get("/get-started/q/4"))   # default follow-up


def test_a_template_brief_can_be_retried_with_the_ai_once(env):
    env.fake.fail = True
    client = env.app.test_client()
    finish(client)
    assert "AI personalization is temporarily unavailable" in text(client.get("/get-started/brief"))
    env.fake.fail = False
    client.post("/get-started/brief", data={"csrf": csrf_of(client)})
    page = text(client.get("/get-started/brief"))
    assert "Start with the jobs that leave you less." in page and "temporarily unavailable" not in page
    calls = len(env.fake.calls)
    client.post("/get-started/brief", data={"csrf": csrf_of(client)})   # an AI brief is kept: no new call
    assert len(env.fake.calls) == calls


def test_editing_the_goal_replaces_the_follow_up_and_the_old_brief(env):
    client = env.app.test_client()
    finish(client)
    token = csrf_of(client)
    response = answer(client, 2, {"primary_goal": "sales", "goal_text": ""}, token)
    assert response.headers["Location"].endswith("/get-started/q/4")
    assert client.get("/get-started/brief").status_code == 302   # the old brief is no longer shown as current


def test_a_stale_tab_cannot_overwrite_newer_answers(env):
    client = env.app.test_client()
    token = csrf_of(client)
    answer(client, 1, {"business_type": "service"}, token)
    response = client.post("/get-started/q/1", data={"csrf": token, "revision": "0", "business_type": "retail"})
    assert response.status_code == 409 and "another tab" in text(response)


def test_start_over_deletes_the_draft(env):
    client = env.app.test_client()
    finish(client)
    client.post("/get-started/start-over", data={"csrf": csrf_of(client)})
    assert client.get("/get-started/brief").status_code == 302
    assert client.get("/get-started").headers["Location"].endswith("/get-started/q/1")


def test_signing_in_claims_the_brief_for_that_account_only(env):
    visitor = env.app.test_client()
    finish(visitor)
    cookie = visitor.get_cookie(COOKIE).value
    assert "Keep your brief. Build from here." in text(visitor.get("/signup"))
    visitor.get("/login")
    with visitor.session_transaction() as sess:
        csrf = sess["csrf"]
    visitor.post("/signup", data={"csrf": csrf, "email": "owner@test.co", "password": "longenough"})
    env.holder["client"].confirm("owner@test.co")
    visitor.post("/login", data={"csrf": csrf, "email": "owner@test.co", "password": "longenough"})
    page = text(visitor.get("/pricing"))
    assert "Your goal: understand my profit." in page and "Suggested for weekly reviews" in page
    thief = env.signed_in("thief@test.co")
    thief.set_cookie(COOKIE, cookie)
    assert thief.get("/get-started/brief").status_code == 302     # someone else's brief is never shown
    assert "Your goal" not in text(thief.get("/pricing"))


def test_the_suggestion_follows_the_stated_frequency_only():
    assert suggested_plan({"review_frequency": "monthly"})[0] == "starter"
    assert suggested_plan({"review_frequency": "frequent"})[0] == "operator"
    assert suggested_plan({"review_frequency": "unsure"}) == ("starter", "Start small; choose more capacity when you need it")
    assert suggested_plan({}) == (None, "")


@pytest.mark.parametrize("records,goal,kind", [(["costs"], "profit", "upload"), (["notes"], "sales", "chat"),
                                               (["nothing_yet"], "profit", "start"), (["costs"], "decision", "plan")])
def test_the_first_task_fits_the_answers(records, goal, kind):
    assert first_task({"available_records": records, "primary_goal": goal, "business_type": "service"})["kind"] == kind


def test_the_first_paid_session_names_the_goal_and_what_they_said(env):
    client = env.app.test_client()
    finish(client)
    client.get("/login")
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    client.post("/signup", data={"csrf": csrf, "email": "payer@test.co", "password": "longenough"})
    env.holder["client"].confirm("payer@test.co")
    client.post("/login", data={"csrf": csrf, "email": "payer@test.co", "password": "longenough"})
    assert client.get("/start-here").status_code == 302        # needs a plan
    client.get("/pricing")                                      # claims the brief
    env.app.extensions["gambit"].billing.store.add_grant("id-payer@test.co", "growth", source="admin", days=7)
    page = text(client.get("/start-here"))
    assert "Let's work on your profit." in page and "We are busy but I cannot tell which jobs are worth it" in page
    assert "Add your first report" in page or "Ask your question" in page


def test_anonymous_ai_respects_the_daily_cap(tmp_path):
    model = FakeModel()
    env = FinEnv(tmp_path, model=model, extra_env={"GAMBIT_PAYWALL": "1", "GAMBIT_ONBOARDING_DAILY_AI_CALLS": "1", **STRIPE_ENV})
    finish(env.app.test_client())
    assert [c[0] for c in model.calls] == ["onboarding_follow_up"]   # the brief fell back to the template

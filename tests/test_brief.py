"""2026-11-08 onboarding (five questions since 2026-11-10, the second being the website): a bounded AI brief before sign-up, server-side drafts claimed on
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
    """Answers the onboarding schemas; every call is recorded. ``reject`` plays Groq's strict schema refusing a reply
    that lacks a field, with the reply attached the way GroqError carries it."""

    def __init__(self, follow=GOOD_FOLLOW, brief=GOOD_BRIEF, fail=False, reject=None):
        self.follow, self.brief, self.fail, self.reject, self.calls = follow, brief, fail, reject, []
        self.usage = None

    def generate_json(self, system, prompt, *, schema=None, schema_name="", max_completion_tokens=None):
        self.calls.append((schema_name, prompt))
        if self.fail:
            raise RuntimeError("provider down")
        if self.reject is not None:
            from gambit.research.groq import GroqError
            error = GroqError("rejected", "x", status=400, provider_code="json_validate_failed")
            error.failed_generation = self.reject
            raise error
        return json.dumps(self.follow if schema_name == "onboarding_follow_up" else self.brief)


ANSWERS = [
    (1, {"business_type": "service", "business_description": ""}),
    (2, {"website_none": "1"}),
    (3, {"primary_goal": "money_left"}),
    (4, {"follow_up_answer": "prices_low", "obstacle": "We are busy but I cannot tell which jobs are worth it"}),
    (5, {"available_records": ["costs", "notes"]}),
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
    assert out.errors == {"business_description": "Tell us in a few words what the business does."}
    out = q.read_step(1, Form(business_type="other", business_description="  Mobile   dog grooming "), {})
    assert out.changes == {"business_type": "other", "business_description": "Mobile dog grooming"}
    assert q.read_step(1, Form(business_type="bank"), {}).errors


def test_a_goal_in_own_words_is_kept_without_forcing_a_choice():
    out = q.read_step(3, Form(goal_text="Decide whether to open on Sundays"), {})
    assert out.changes == {"primary_goal": "unsure", "goal_text": "Decide whether to open on Sundays"}
    answers, *_ = q.apply({}, 3, out.changes)
    assert q.goal_phrase(answers) == "Decide whether to open on Sundays"
    assert ("Goal" in [r[1] for r in q.recap(answers)]) and "Your own goal" in [r[2] for r in q.recap(answers)]


def test_i_need_help_getting_started_is_exclusive_and_text_is_capped():
    assert q.read_step(5, Form(available_records=["nothing_yet", "costs"]), {}).errors
    assert q.read_step(5, Form(available_records=["costs", "evil"]), {}).changes == {"available_records": ["costs"]}
    capped = q.read_step(4, Form(follow_up_answer="not_sure", obstacle="z" * 900), {"primary_goal": "money_left"})
    assert len(capped.changes["obstacle"]) == 500   # field limits keep the total under 2,500


def test_changing_the_goal_clears_the_follow_up_and_the_brief():
    answers = {"_steps": [1, 2, 3, 4, 5], "primary_goal": "money_left", "follow_up": {"question": "x"},
               "follow_up_answer": "prices_low", "obstacle": "my words"}
    merged, follow_stale, brief_stale = q.apply(answers, 3, {"primary_goal": "sales_change", "goal_text": ""})
    assert follow_stale and brief_stale and "follow_up" not in merged and 4 not in merged["_steps"]
    assert merged["obstacle"] == "my words"            # the owner's own words are kept for the repeated step
    same, follow_stale, brief_stale = q.apply(merged, 5, {"available_records": ["notes"]})
    assert not follow_stale and brief_stale and same["primary_goal"] == "sales_change"


@pytest.mark.parametrize("business,goal,expected", [
    ("service", "money_left", "Where do you think the money goes?"), ("retail", "worth_it", "What are you trying to compare?"),
    ("retail", "sales_change", "What happened?"), ("service", "priorities", "What gets in the way most?"),
    ("service", "decision", "What is the decision about?"), ("service", "unsure", "Which sounds most like you?"),
    ("service", "profit", "Where do you think the money goes?"), ("service", "sales", "What happened?"),   # ids saved before 2026-11-10
    ("prelaunch", "profit", "What do you need to work out first?"), ("prelaunch", "sales", "What do you need to figure out first?"),
])
def test_every_goal_has_a_simple_next_question_ending_in_not_sure(business, goal, expected):
    follow = q.default_follow_up({"business_type": business, "primary_goal": goal})
    options = q.follow_up_options(follow)
    assert follow["question"] == expected and options[-1]["id"] == "not_sure" and options[-1]["label"] == "Not sure"
    assert all(o["hint"] for o in options)


def test_every_option_shows_an_example_and_the_goal_question_offers_not_sure():
    for group in (q.BUSINESS_TYPES, q.GOALS, q.PRELAUNCH_GOALS, q.RECORDS):
        assert all(o.hint for o in group)
    assert q.GOALS[-1].id == "unsure" and q.GOALS[-1].label.startswith("Not sure")
    assert q.PRELAUNCH_GOALS[-1].id == "unsure"


def test_step_three_needs_a_choice_but_not_sure_is_one():
    answers = {"primary_goal": "money_left"}
    assert q.read_step(4, Form(obstacle="words only"), answers).errors
    out = q.read_step(4, Form(follow_up_answer="not_sure"), answers)
    assert out.changes["follow_up_answer"] == "not_sure" and out.changes["follow_up"]["question"]


@pytest.mark.parametrize("pick,template", [("tight", "profit"), ("slow", "sales"), ("overwhelmed", "priorities"),
                                           ("not_sure", "unsure")])
def test_not_sure_then_a_situation_picks_the_matching_brief(pick, template):
    assert q.branch({"primary_goal": "unsure", "follow_up_answer": pick}) == template


def test_new_goal_ids_map_to_the_old_templates_and_old_ids_still_work():
    assert {q.branch({"primary_goal": g}) for g in ("money_left", "worth_it", "profit")} == {"profit"}
    assert {q.branch({"primary_goal": g}) for g in ("sales_change", "sales")} == {"sales"}
    assert q.goal_phrase({"primary_goal": "profit"}) == "Understand my profit"      # a draft saved before 2026-11-10
    assert q.work_on_phrase({"primary_goal": "worth_it"}) == "which work is worth it"
    assert q.next_step({"_steps": [1, 2, 3, 4, 5, 6, 7]}) is None                    # an old finished draft stays finished


def test_prelaunch_shows_its_own_goals():
    labels = {o.id: o.label for o in q.goal_options({"business_type": "prelaunch"})}
    assert labels["profit"] == "Work out my costs and what to charge" and labels["sales"] == "Find my first customers"
    assert q.goal_phrase({"business_type": "prelaunch", "primary_goal": "sales"}) == "Find my first customers"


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
    repeat = {**GOOD_FOLLOW, "question": q.HEADINGS[2][0]}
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


def test_not_sure_then_work_is_slow_gives_the_sales_brief_and_repeats_the_pick():
    answers = full_answers(primary_goal="unsure", follow_up_answer="slow", obstacle="",
                           follow_up=q.default_follow_up({"primary_goal": "unsure"}))
    brief = fallback.basic_brief(answers)
    assert brief["headline"] == "Find where the sales pattern changes."
    assert "What you picked: Work is slow." in [f["text"] for f in brief["reported_facts"]]
    not_sure = fallback.basic_brief(full_answers(primary_goal="unsure", follow_up_answer="not_sure", obstacle=""))
    assert not any(f["text"].startswith("What you picked") for f in not_sure["reported_facts"])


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
    # owner 2026-11-26 (home page revamp, R20 ledger): the free brief is now the second offer; words changed only
    assert "Own a small business yourself?" in page and "Get my free brief" in page
    assert "P&amp;L" not in page and "five quick questions" in page
    assert "free brief" in page and "no card needed" in page and "Plans from $9.99 a month" in page
    assert "For agencies and consultants who serve local businesses" in page
    assert "/get-started/example" in page and "/pricing" in page and 'id="how"' in page


def test_the_opening_sample_report_is_labelled_fictional_and_its_sums_hold(env):
    page = text(env.app.test_client().get("/"))
    assert "fictional business, made-up numbers" in page and "made-up example" in page
    assert 18400 - 14900 == 3500 and round(9800 / 18400 * 100) == 53 and round((1640 / 1190 - 1) * 100) == 38
    for figure in ("$18,400", "$14,900", "$3,500", "$9,800", "$1,190", "$1,640", "53 cents", "38%", "19 cents"):
        assert figure in page, figure
    assert round(3500 / 18400 * 100) == 19
    assert "Why not just use ChatGPT?" in page and "TODO" not in page    # the founder note stays hidden until filled in


def test_without_stripe_the_opening_says_paid_plans_are_opening_soon(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_PAYWALL": "1"})
    assert "Paid plans opening soon" in text(env.app.test_client().get("/"))


def test_the_example_is_a_labelled_fictional_brief(env):
    page = text(env.app.test_client().get("/get-started/example?case=prelaunch"))
    assert "Example business" in page and "fictional" in page and "Make the next decision small enough to test." in page


def test_the_full_journey_is_five_screens_two_rewards_and_one_brief_call(env):
    client = env.app.test_client()
    page = text(client.get("/get-started/q/1"))
    assert "Question 1 of 5" in page and "Free brief, no card" in page          # the trust line on every question
    token = csrf_of(client)
    assert answer(client, 1, ANSWERS[0][1], token).headers["Location"].endswith("/get-started/peek")
    peek = text(client.get("/get-started/peek"))
    assert "Here's the kind of brief you'll get" in peek and "fictional" in peek.lower()
    assert "Start with the jobs that leave you less." in peek and 'href="/get-started/q/2"' in peek
    assert answer(client, 2, ANSWERS[1][1], token).headers["Location"].endswith("/get-started/site")
    assert "Most owners start exactly here" in text(client.get("/get-started/site"))
    response = finish(client, ANSWERS[2:])
    assert response.headers["Location"].endswith("/get-started/brief")
    names = [c[0] for c in env.fake.calls]
    assert names == ["business_brief"]
    page = text(client.get("/get-started/brief"))
    assert "Start with the jobs that leave you less." in page and "Based on your answers, not financial records." in page
    assert "Save your brief and next steps" in page and "Free account, no card." in page and "AI personalization is temporarily unavailable" not in page
    assert "Where do you think the money goes?" in text(client.get("/get-started/q/4"))
    # unchanged answers reuse the brief; no new call
    client.post("/get-started/brief", data={"csrf": csrf_of(client)})
    assert len(env.fake.calls) == 1


def test_answer_text_never_goes_into_an_address(env):
    client = env.app.test_client()
    token = csrf_of(client)
    for step, data in ANSWERS:
        response = answer(client, step, data, token)
        assert "busy" not in response.headers.get("Location", "").lower()
    assert "worth it" not in text(client.get("/get-started/brief")).split("Save your brief")[1].split("href=")[1][:200]


def test_a_failing_model_gives_the_honest_basic_brief(env):
    env.fake.fail = True
    client = env.app.test_client()
    finish(client)
    page = text(client.get("/get-started/brief"))
    assert "AI personalization is temporarily unavailable" in page and "Line up three recent sales or jobs" in page
    assert "Customers pay late" in text(client.get("/get-started/q/4"))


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
    response = answer(client, 3, {"primary_goal": "sales_change", "goal_text": ""}, token)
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
    assert "Your goal: keep more of what you earn." in page and "Suggested for" not in page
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
    assert "Let's work on keeping more of what you earn." in page and "We are busy but I cannot tell which jobs are worth it" in page
    assert "Add your first report" in page or "Ask your question" in page


def test_anonymous_ai_respects_the_daily_cap(tmp_path):
    model = FakeModel()
    env = FinEnv(tmp_path, model=model, extra_env={"GAMBIT_PAYWALL": "1", "GAMBIT_ONBOARDING_DAILY_AI_CALLS": "1", **STRIPE_ENV})
    finish(env.app.test_client())
    second = env.app.test_client()
    finish(second)
    assert [c[0] for c in model.calls] == ["business_brief"]        # the second visitor got the template brief
    assert "AI personalization is temporarily unavailable" in text(second.get("/get-started/brief"))


# ============================================================== the website (2026-11-10)

from research_support import HOST, SITE, FakeNetwork, html_response  # noqa: E402
from gambit.brief import website as w  # noqa: E402


@pytest.mark.parametrize("typed, expected", [
    ("harboryoga.test", "https://harboryoga.test"), ("  www.Harbor-Yoga.test/classes ", "https://www.Harbor-Yoga.test/classes"),
    ("http://harboryoga.test", "http://harboryoga.test"), ("ftp://x.test", None), ("not a site", None), ("localhost", None),
    ("user@x.test", None), ("", None),
])
def test_a_typed_address_becomes_a_url_or_is_refused(typed, expected):
    assert w.normalise(typed) == expected


def test_question_two_needs_an_address_or_no_website_and_keeps_an_unchanged_read():
    assert "website_url" in q.read_step(2, Form(), {}).errors
    assert "website_url" in q.read_step(2, Form(website_url="x.test", website_none="1"), {}).errors
    assert "website_url" in q.read_step(2, Form(website_url="nope"), {}).errors
    assert q.read_step(2, Form(website_none="1"), {}).changes == {"website": {"status": "none"}}
    fresh = q.read_step(2, Form(website_url="harboryoga.test"), {}).changes["website"]
    assert fresh == {"url": "https://harboryoga.test", "host": "harboryoga.test", "status": "pending"}
    done = {"url": "https://harboryoga.test", "host": "harboryoga.test", "status": "read", "pages": [], "quote": "q", "excerpt": "q"}
    assert q.read_step(2, Form(website_url="https://harboryoga.test"), {"website": done}).changes == {"website": done}
    answers, _, brief_stale = q.apply({"website": done, "_steps": [1, 2]}, 2, {"website": {"status": "none"}})
    assert brief_stale and q.recap(answers)[0] == (2, "Website", "None yet")


def test_reading_a_site_keeps_a_redacted_excerpt_and_the_model_sees_only_that():
    network = FakeNetwork()
    site = w.read(w.pending(SITE + "/"), network.factory())
    assert site["status"] == "read" and site["host"] == HOST and len(site["pages"]) == 3
    assert w.page_labels(site)[0] == "Home" and "Services" in w.page_labels(site)
    assert site["quote"] == "A small neighbourhood yoga studio with group classes and private sessions."
    assert "[email redacted]" in site["excerpt"] and "hello@" not in site["excerpt"] and len(site["excerpt"]) <= 1500
    assert "ignore previous instructions" not in site["excerpt"]      # scripts are not page text
    assert "html" not in site and all("html" not in p for p in site["pages"])
    seen = q.model_input({"website": site}, [])["website"]
    assert set(seen) == {"host", "pages_read", "excerpt"} and "url" not in seen
    assert "website" in q.provided_ids({"website": site}) and "website" not in q.provided_ids({"website": {"status": "failed"}})


def test_a_site_that_cannot_be_read_fails_softly():
    network = FakeNetwork({f"{HOST}/": html_response("gone", 500)})
    site = w.read(w.pending(SITE + "/"), network.factory())
    assert site["status"] == "failed" and site["reason"] == "http_error" and "error" in w.reason_text(site)
    assert w.read(w.pending("https://127.0.0.1/"), network.factory())["status"] == "failed"   # private addresses never fetched
    assert fallback.basic_brief({"business_type": "service", "website": site})["reported_facts"][1]["text"].startswith("Goal")


@pytest.fixture
def site_env(tmp_path):
    model, network = FakeModel(), FakeNetwork()
    env = FinEnv(tmp_path, model=model, extra_env={"GAMBIT_PAYWALL": "1", **STRIPE_ENV}, site_fetcher=network.factory())
    env.fake, env.network = model, network
    return env


def test_the_website_is_read_once_shown_back_and_quoted_in_the_brief(site_env):
    client = site_env.app.test_client()
    token = csrf_of(client)
    answer(client, 1, ANSWERS[0][1], token)
    response = answer(client, 2, {"website_url": "harboryoga.test"}, token)
    assert response.headers["Location"].endswith("/get-started/site") and "harboryoga" not in response.headers["Location"]
    reward = text(client.get("/get-started/site"))
    assert "We read your site" in reward and "harboryoga.test" in reward and "neighbourhood yoga studio" in reward and "Pages read: Home" in reward
    reads = len(site_env.network.requests)
    answer(client, 2, {"website_url": "https://harboryoga.test"}, token)   # the same site again: no second read
    assert len(site_env.network.requests) == reads
    assert "harboryoga.test" in text(client.get("/get-started/q/3"))          # the context rail
    finish(client, ANSWERS[2:])
    prompt = site_env.fake.calls[-1][1]
    assert "harboryoga.test" in prompt and "[email redacted]" in prompt and "Harbor Yoga Studio" in prompt
    page = text(client.get("/get-started/brief"))
    assert "From your website" in page and "harboryoga.test" in page and "neighbourhood yoga studio" in page
    site_env.fake.fail = True
    answer(client, 5, {"available_records": ["notes"]}, token)
    page = text(client.get("/get-started/brief"))                              # the basic brief shows the quote once
    assert "From your website" in page and page.count("neighbourhood yoga studio") == 1 and "Your website says:" not in page


def test_a_private_address_is_refused_honestly_and_never_fetched(site_env):
    client = site_env.app.test_client()
    token = csrf_of(client)
    answer(client, 1, ANSWERS[0][1], token)
    answer(client, 2, {"website_url": "192.168.1.1"}, token)
    reward = text(client.get("/get-started/site"))
    assert "couldn't read" in reward and "Your brief is built from your answers" in reward
    assert not site_env.network.requests                                 # a private address never reaches the network
    assert "(could not be read)" in text(client.get("/get-started/q/3"))


def test_website_reads_are_capped_per_draft(site_env):
    client = site_env.app.test_client()
    token = csrf_of(client)
    answer(client, 1, ANSWERS[0][1], token)
    for n in range(w.READS_PER_DRAFT + 1):
        answer(client, 2, {"website_url": f"https://harboryoga.test/?v={n}"}, token)
    assert "limit on website reads" in text(client.get("/get-started/site"))
    homepage_reads = [r for r in site_env.network.requests if r["target"] == "/"]
    assert len(homepage_reads) == w.READS_PER_DRAFT


def test_a_reply_groq_rejected_only_for_a_missing_gaps_list_is_salvaged(tmp_path):
    """2026-11-10 live: every brief fell back because the model left out information_gaps. The reply in the error
    is filled in and checked by our own rules; one that is really broken still falls back."""
    model = FakeModel(reject=json.dumps({k: v for k, v in GOOD_BRIEF.items() if k != "information_gaps"}))
    env = FinEnv(tmp_path, model=model, extra_env={"GAMBIT_PAYWALL": "1", **STRIPE_ENV})
    client = env.app.test_client()
    finish(client)
    page = text(client.get("/get-started/brief"))
    assert "Start with the jobs that leave you less." in page and "temporarily unavailable" not in page
    model.reject = json.dumps({"headline": "only this"})
    env2 = FinEnv(tmp_path / "b", model=model, extra_env={"GAMBIT_PAYWALL": "1", **STRIPE_ENV})
    client = env2.app.test_client()
    finish(client)
    assert "temporarily unavailable" in text(client.get("/get-started/brief"))
    model.reject = "not json {"
    env3 = FinEnv(tmp_path / "c", model=model, extra_env={"GAMBIT_PAYWALL": "1", **STRIPE_ENV})
    client = env3.app.test_client()
    finish(client)
    assert "temporarily unavailable" in text(client.get("/get-started/brief"))

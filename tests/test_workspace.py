"""Workspace (2026-10-20): chat that persists, an assistant grounded in the owner's own verified figures, ideas, plans, tasks and
an internal calendar, with every save validated, owner-scoped and idempotent."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timezone

import pytest
from insights_support import DECLINING
from test_financial_upload_web import FinEnv, text

from gambit.research.groq import GroqError
from gambit.workspace import actions, dates
from gambit.workspace.markdown import render
from gambit.workspace.store import WorkspaceStore

LA = "America/Los_Angeles"


def proposal(kind="none", **fields):
    base = {"type": kind, "title": "", "description": "", "tags": [], "goal": "", "rationale": "", "steps": [], "target_date": "",
            "tasks": [], "event": {"title": "", "date": "", "start_time": "", "end_time": "", "all_day": False, "notes": ""}}
    base.update(fields)
    return base


def block(kind, text_, uses=(), op="none", figures=()):
    return {"kind": kind, "text": text_, "uses": list(uses), "calc_op": op, "calc_figures": list(figures)}


class Model:
    """Stands in for Groq: one scripted JSON reply per request (or an error), and every prompt it was sent."""
    usage = {"prompt_tokens": 900, "completion_tokens": 300}

    def __init__(self):
        self.prompts: list[str] = []
        self.script: list = []

    def generate_json(self, system, prompt, *, schema=None, schema_name="x", max_completion_tokens=None):
        assert schema_name == "workspace_reply"
        self.prompts.append(prompt)
        step = self.script.pop(0) if self.script else {"blocks": [block("answer", "Happy to help.")], "proposal": proposal(), "executes": False}
        if isinstance(step, Exception):
            raise step
        return json.dumps(step(json.loads(prompt)) if callable(step) else step)


@pytest.fixture
def env(tmp_path):
    model = Model()
    env = FinEnv(tmp_path, model=model)
    env.ws = model
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def send(env, client, message, *, cid="", key=None, consent=True, json_=True, **extra):
    form = {"csrf": env.csrf(client), "text": message, "conversation_id": cid, **extra}
    if consent:
        form["consent"] = "1"
    if key:
        form["client_key"] = key
    return client.post("/work/chat/send", data=form, headers={"Accept": "application/json"} if json_ else {})


def store():
    return WorkspaceStore()


def owner_id(email):
    return f"id-{email}"


# ---------------------------------------------------------------- 1. chat without reports, persisted

def test_an_owner_chats_without_reports_leaves_and_finds_the_conversation_again(env, alice):
    assert send(env, alice, "Help me think through an idea.", consent=False).status_code == 403   # consent first, nothing saved
    assert store().conversations(owner_id("alice@test.co")) == []
    env.ws.script = [{"blocks": [block("question", "Who is it for, and what problem does it solve?"),
                                 block("suggestion", "Start with **one** small test with existing customers.")],
                      "proposal": proposal(), "executes": False}]
    reply = send(env, alice, "Help me think through an idea: a weekend brunch menu.").get_json()
    assert reply["ok"] and reply["state"] == "answered" and "Question for you" in reply["html"] and "<strong>one</strong>" in reply["html"]
    assert '"reports_included":"none' in env.ws.prompts[-1]   # no business figures were sent: there are none
    env.restart()   # a new process: everything comes back from workspace.db
    client = env.signed_in("alice@test.co")
    listing = text(client.get("/work/chat"))
    assert "Help me think through an idea: a weekend brunch menu." in listing
    page = text(client.get(reply["conversation_url"]))
    assert "a weekend brunch menu" in page and "Who is it for" in page


def test_conversations_can_be_renamed_searched_archived_and_deleted(env, alice):
    cid = send(env, alice, "Plan my business priorities this week.").get_json()["conversation_id"]
    send(env, alice, "What about hiring a part-timer?", cid=cid)
    assert alice.post(f"/work/chat/{cid}/rename", data={"csrf": env.csrf(alice), "title": "Weekly priorities"}).status_code == 302
    assert "Weekly priorities" in text(alice.get("/work/chat?q=part-timer"))      # found by a message, not just the title
    assert "Weekly priorities" not in text(alice.get("/work/chat?q=payroll"))
    alice.post(f"/work/chat/{cid}/archive", data={"csrf": env.csrf(alice), "archived": "1"})
    assert "Weekly priorities" not in text(alice.get("/work/chat")) and "Weekly priorities" in text(alice.get("/work/chat?archived=1"))
    alice.post(f"/work/chat/{cid}/delete", data={"csrf": env.csrf(alice)})
    assert alice.get(f"/work/chat/{cid}").status_code == 404 and store().messages(owner_id("alice@test.co"), cid) == []


# ---------------------------------------------------------------- 2. a finding, with its real source

def _figure_id(prompt, what):
    figures = prompt["solwise_figures"]["figures"]
    return next(f["id"] for f in figures if f["what"].startswith(what))


def test_a_question_about_a_finding_cites_the_verified_figures_and_drops_an_invented_one(env, alice):
    report_id = env.report_id(env.upload(alice, DECLINING))

    def answer(prompt):
        now, before = _figure_id(prompt, "Net revenue (2024)"), _figure_id(prompt, "Net revenue (2023)")
        return {"blocks": [block("fact", "Net revenue fell from $100,000.00 in 2023 to $90,000.00 in 2024.", [before, now]),
                           block("fact", "Your marketing spend rose 37% last year."),      # not in the figures: removed
                           block("caution", "A fall in one year is not yet a trend, and the file does not say why.")],
                "proposal": proposal(), "executes": False}
    env.ws.script = [answer]
    html = send(env, alice, "Why did my revenue fall?").get_json()["html"]
    assert "From your figures" in html and "$90,000.00" in html and "$100,000.00" in html
    assert "37%" not in html and "1 statement was left out" in html
    assert f'href="/financials/reports/{report_id}"' in html and "Figures used (2)" in html
    assert "solwise_figures" in json.loads(env.ws.prompts[-1])   # Solwise's calculated figures, never the uploaded file


def test_the_owner_can_leave_reports_out_of_a_conversation(env, alice):
    env.upload(alice, DECLINING)
    send(env, alice, "General question about pricing.", use_reports="0")
    assert "solwise_figures" not in env.ws.prompts[-1] and "$90,000.00" not in env.ws.prompts[-1]


def test_a_cause_is_labelled_a_possibility_and_text_cannot_inject_markup(env, alice):
    env.ws.script = [{"blocks": [block("answer", "Sales dipped because of the weather. <script>alert(1)</script> See http://evil.test")],
                      "proposal": proposal(), "executes": False}]
    html = send(env, alice, "Why were sales slow?").get_json()["html"]
    assert "Possible reason, not proven:" in html and "<script>" not in html and "evil.test" not in html
    assert str(render("**a** <b>x</b>")) == "<p><strong>a</strong> &lt;b&gt;x&lt;/b&gt;</p>"


# ---------------------------------------------------------------- 3. idea -> edit -> plan

def test_an_idea_is_saved_in_one_click_edited_and_developed_into_a_plan(env, alice):
    env.ws.script = [{"blocks": [block("suggestion", "Offer a stamp card: the tenth coffee free.")], "proposal": proposal(), "executes": False}]
    reply = send(env, alice, "How could I improve repeat purchases?").get_json()
    mid = re.search(r'action="/work/messages/([^/]+)/idea"', reply["html"]).group(1)
    first = alice.post(f"/work/messages/{mid}/idea", data={"csrf": env.csrf(alice)}, headers={"Accept": "application/json"}).get_json()
    again = alice.post(f"/work/messages/{mid}/idea", data={"csrf": env.csrf(alice)}, headers={"Accept": "application/json"}).get_json()
    assert first["created"] and not again["created"] and first["url"] == again["url"]
    owner = owner_id("alice@test.co")
    (idea,) = store().ideas(owner)
    assert idea["conversation_id"] == reply["conversation_id"] and idea["message_id"] == mid and "stamp card" in idea["description"]
    alice.post(f"/work/ideas/{idea['id']}/edit", data={"csrf": env.csrf(alice), "title": "Coffee stamp card", "tags": "retention, Loyalty",
                                                       "description": idea["description"], "status": "exploring"})
    edited = store().idea(owner, idea["id"])
    assert edited["title"] == "Coffee stamp card" and edited["tags"] == ["retention", "loyalty"]
    developed = alice.post(f"/work/ideas/{idea['id']}/develop", data={"csrf": env.csrf(alice)})
    assert developed.status_code == 302 and "/work/plans/" in developed.headers["Location"]
    (plan,) = store().plans(owner)
    assert plan["idea_id"] == idea["id"] and plan["status"] == "draft" and store().idea(owner, idea["id"])["status"] == "planned"
    alice.post(f"/work/ideas/{idea['id']}/develop", data={"csrf": env.csrf(alice)})
    assert len(store().plans(owner)) == 1   # developing again opens the same draft


def test_saying_save_this_as_an_idea_does_it_and_links_to_it(env, alice):
    env.ws.script = [{"blocks": [block("answer", "Saved it.")], "proposal": proposal("idea", title="Brunch pop-up", description="Two Sundays."),
                      "executes": True}]
    html = send(env, alice, "Save this as an idea please").get_json()["html"]
    (idea,) = store().ideas(owner_id("alice@test.co"))
    assert idea["title"] == "Brunch pop-up" and f'href="/work/ideas/{idea["id"]}"' in html and "Saved as an idea" in html


def test_a_suggested_action_is_only_a_preview_until_the_owner_saves_it(env, alice):
    env.ws.script = [{"blocks": [block("suggestion", "A short retention plan.")],
                      "proposal": proposal("plan", title="Win back regulars", goal="More repeat visits", steps=["List lapsed regulars", "Send a note"]),
                      "executes": True}]   # the model says "execute", but the owner did not ask: nothing is saved
    html = send(env, alice, "How could I improve repeat purchases?").get_json()["html"]
    assert store().plans(owner_id("alice@test.co")) == [] and "Save plan" in html and "Win back regulars" in html


# ---------------------------------------------------------------- 4. tasks, completion, refresh

def _plan_from_chat(env, client):
    env.ws.script = [{"blocks": [block("suggestion", "Here is a plan.")],
                      "proposal": proposal("plan", title="Retention plan", goal="Repeat visits", steps=["List regulars", "Design a card", "Launch"]),
                      "executes": False}]
    reply = send(env, client, "Draft a retention plan").get_json()
    mid = re.search(r'action="/work/messages/([^/]+)/save"', reply["html"]).group(1)
    form = {"csrf": env.csrf(client), "kind": "plan", "title": "Retention plan", "goal": "Repeat visits",
            "steps": "List regulars\nDesign a card\nLaunch"}
    assert client.post(f"/work/messages/{mid}/save", data=form).status_code == 302
    assert client.post(f"/work/messages/{mid}/save", data=form).status_code == 302   # a second click: still one plan
    return mid


def test_tasks_from_a_plan_one_marked_done_stays_done_after_refresh_and_nothing_doubles(env, alice):
    _plan_from_chat(env, alice)
    owner = owner_id("alice@test.co")
    (plan,) = store().plans(owner)
    for _ in range(2):
        alice.post(f"/work/plans/{plan['id']}/tasks", data={"csrf": env.csrf(alice)})
    tasks = store().tasks(owner, plan_id=plan["id"])
    assert [t["title"] for t in tasks] == ["List regulars", "Design a card", "Launch"]
    alice.post(f"/work/tasks/{tasks[0]['id']}/status", data={"csrf": env.csrf(alice), "status": "done"})
    page = text(alice.get(f"/work/plans/{plan['id']}"))
    assert "1 of 3 done" in page
    completed = text(alice.get("/work/plans?tab=tasks&filter=completed"))
    assert "List regulars" in completed and "Launch" not in completed


def test_task_filters_split_upcoming_overdue_and_completed(env, alice):
    owner = owner_id("alice@test.co")
    today = dates.today_in(dates.DEFAULT_TZ)
    for title, due in (("Old", "2020-01-01"), ("Soon", (date(today.year + 1, 1, 1)).isoformat()), ("Whenever", "")):
        alice.post("/work/tasks/new", data={"csrf": env.csrf(alice), "title": title, "due_date": due,
                                             "request_key": "form-" + title.lower() * 6})
    assert {t["title"] for t in store().tasks(owner)} == {"Old", "Soon", "Whenever"}
    overdue = text(alice.get("/work/plans?tab=tasks&filter=overdue"))
    upcoming = text(alice.get("/work/plans?tab=tasks&filter=upcoming"))
    assert "Old" in overdue and "Soon" not in overdue and "Soon" in upcoming and "Whenever" in upcoming and "Overdue: due 2020-01-01" in overdue


# ---------------------------------------------------------------- 5 and 6. schedule, see it locally, edit and delete

def test_a_task_scheduled_as_a_work_session_shows_at_the_local_date_and_time_and_edits_persist(env, alice):
    owner = owner_id("alice@test.co")
    alice.post("/work/settings", data={"csrf": env.csrf(alice), "timezone": LA})
    alice.post("/work/tasks/new", data={"csrf": env.csrf(alice), "title": "Design a card", "due_date": "2026-11-06",
                                         "request_key": "form-designacardtask01"})
    (task,) = store().tasks(owner)
    form = {"csrf": env.csrf(alice), "date": "2026-11-04", "start_time": "15:30", "end_time": "16:30", "request_key": "form-session0000000001"}
    for _ in range(2):   # a retried click: one session
        alice.post(f"/work/tasks/{task['id']}/schedule", data=form)
    (event,) = store().events(owner, "2026-11-01", "2026-11-30")
    assert event["kind"] == "session" and event["task_id"] == task["id"] and event["timezone"] == LA
    week = text(alice.get("/work/calendar?view=week&date=2026-11-04"))
    assert "Work on: Design a card" in week and "3:30 pm" in week and "Task deadline, not booked" in week   # due date stays a deadline
    alice.post(f"/work/calendar/events/{event['id']}/edit", data={"csrf": env.csrf(alice), "title": "Card design session",
                                                                   "date": "2026-11-05", "start_time": "09:00", "end_time": "",
                                                                   "timezone": LA, "notes": ""})
    edited = store().event(owner, event["id"])
    assert (edited["date"], edited["start_time"], edited["title"]) == ("2026-11-05", "09:00", "Card design session")
    assert "Card design session" in text(alice.get("/work/calendar?view=agenda&date=2026-11-01"))
    alice.post(f"/work/calendar/events/{event['id']}/delete", data={"csrf": env.csrf(alice)})
    assert store().event(owner, event["id"]) is None and "Card design session" not in text(alice.get("/work/calendar?view=week&date=2026-11-05"))


def test_schedule_this_friday_resolves_the_date_in_the_owners_timezone_and_asks_for_the_time(env, alice):
    alice.post("/work/settings", data={"csrf": env.csrf(alice), "timezone": LA})
    env.ws.script = [{"blocks": [block("answer", "Let's book it.")],
                      "proposal": proposal("event", event={"title": "Pricing review", "date": "1999-01-01", "start_time": "09:00",
                                                           "end_time": "10:00", "all_day": False, "notes": ""}), "executes": True}]
    html = send(env, alice, "Schedule a pricing review this Friday").get_json()["html"]
    friday = dates.resolve_day("this Friday", dates.today_in(LA))
    assert dates.long_date(friday) in html and "What time? Solwise does not guess one." in html
    assert 'value="09:00"' not in html and store().events(owner_id("alice@test.co"), "2000-01-01", "2100-01-01") == []   # no invented time, nothing saved


def test_a_stated_time_is_used_and_the_event_is_saved_when_asked_directly(env, alice):
    alice.post("/work/settings", data={"csrf": env.csrf(alice), "timezone": LA})
    env.ws.script = [{"blocks": [block("answer", "Booked.")],
                      "proposal": proposal("event", event={"title": "Supplier call", "date": "", "start_time": "", "end_time": "",
                                                           "all_day": False, "notes": ""}), "executes": True}]
    html = send(env, alice, "Schedule a supplier call tomorrow at 3pm").get_json()["html"]
    (event,) = store().events(owner_id("alice@test.co"), "2000-01-01", "2100-01-01")
    assert event["date"] == dates.resolve_day("tomorrow", dates.today_in(LA)).isoformat()
    assert event["start_time"] == "15:00" and event["timezone"] == LA and "No reminders are sent" in html


def test_dates_and_times_follow_the_owner_not_the_server():
    utc_evening = datetime(2026, 10, 23, 5, 30, tzinfo=timezone.utc)   # Friday 05:30 UTC is still Thursday in Los Angeles
    assert dates.today_in(LA, utc_evening) == date(2026, 10, 22) and dates.today_in("UTC", utc_evening) == date(2026, 10, 23)
    thursday = date(2026, 10, 22)
    assert dates.resolve_day("this Friday", thursday) == date(2026, 10, 23)
    assert dates.resolve_day("Friday", date(2026, 10, 23)) == date(2026, 10, 23)
    assert dates.resolve_day("next Friday", thursday) == date(2026, 10, 30)
    assert dates.resolve_day("tomorrow", thursday) == date(2026, 10, 23) and dates.resolve_day("sometime soon", thursday) is None
    assert dates.stated_times("at 3pm, done by 4:30 pm") == ["15:00", "16:30"] and dates.stated_times("in the morning") == []
    shown = dates.shown_in({"date": "2026-11-04", "start_time": "09:00", "end_time": "", "all_day": False, "timezone": "Europe/London"}, LA)
    assert (shown.date, shown.start, shown.converted) == (date(2026, 11, 4), "01:00", True)


# ---------------------------------------------------------------- 7. retries never duplicate

def test_retrying_a_send_with_the_same_key_returns_the_same_message_and_reply(env, alice):
    first = send(env, alice, "Plan my week", key="c" + "a" * 36).get_json()
    again = send(env, alice, "Plan my week", key="c" + "a" * 36, cid=first["conversation_id"]).get_json()
    lost = send(env, alice, "Plan my week", key="c" + "a" * 36).get_json()   # the page lost the conversation id too
    assert first["conversation_id"] == again["conversation_id"] == lost["conversation_id"]
    assert len(store().messages(owner_id("alice@test.co"), first["conversation_id"])) == 2 and len(env.ws.prompts) == 1


def test_manual_forms_and_proposals_are_idempotent(env, alice):
    owner = owner_id("alice@test.co")
    form = {"csrf": env.csrf(alice), "title": "Team lunch", "date": "2026-12-01", "all_day": "1", "request_key": "form-teamlunch00000000"}
    for _ in range(3):
        alice.post("/work/calendar/events/new", data=form)
    assert len(store().events(owner, "2026-12-01", "2026-12-01")) == 1
    s = store()
    one, made = s.create_task(owner, "k-1", title="A")
    two, made_again = s.create_task(owner, "k-1", title="B")
    assert made and not made_again and one["id"] == two["id"] and len(s.tasks(owner)) == 1


# ---------------------------------------------------------------- 8. other accounts

def test_another_account_cannot_read_or_change_anything(env, alice):
    env.upload(alice, DECLINING)
    reply = send(env, alice, "Why did revenue fall?").get_json()
    _plan_from_chat(env, alice)
    owner = owner_id("alice@test.co")
    (plan,) = store().plans(owner)
    alice.post(f"/work/plans/{plan['id']}/tasks", data={"csrf": env.csrf(alice)})
    task = store().tasks(owner)[0]
    mid = store().messages(owner, reply["conversation_id"])[-1]["id"]
    bob = env.signed_in("bob@test.co")
    assert bob.get(reply["conversation_url"]).status_code == 404
    assert bob.get(f"/work/plans/{plan['id']}").status_code == 404
    for path, data in ((f"/work/messages/{mid}/save", {"kind": "plan", "title": "x"}), (f"/work/messages/{mid}/idea", {}),
                       (f"/work/tasks/{task['id']}/status", {"status": "done"}), (f"/work/plans/{plan['id']}/delete", {}),
                       (f"/work/chat/{reply['conversation_id']}/delete", {}), (f"/work/chat/{reply['conversation_id']}/retry/{mid}", {})):
        assert bob.post(path, data={"csrf": env.csrf(bob), **data}).status_code in (404, 400), path
    assert store().task(owner, task["id"])["status"] == "todo" and store().plan(owner, plan["id"]) is not None
    bob.post("/work/tasks/new", data={"csrf": env.csrf(bob), "title": "Sneaky", "plan_id": plan["id"], "request_key": "form-sneakysneaky0000"})
    assert store().tasks(owner_id("bob@test.co")) == []   # linking to another owner's plan is refused
    send(env, bob, "What are my figures?")
    assert "$90,000.00" not in env.ws.prompts[-1] and '"reports_included":"none' in env.ws.prompts[-1]   # bob's assistant never sees alice's report
    assert "Why did revenue fall?" not in text(bob.get("/work/chat"))


def test_signed_out_visitors_are_sent_to_sign_in(env):
    for path in ("/work/chat", "/work/plans", "/work/calendar"):
        response = env.app.test_client().get(path)
        assert response.status_code == 302 and "/login" in response.headers["Location"]


# ---------------------------------------------------------------- 9. failure keeps the work

def test_an_ai_failure_keeps_the_message_and_try_again_recovers(env, alice):
    env.ws.script = [GroqError("timeout", "slow")]
    first = send(env, alice, "Challenge my growth strategy: open a second shop.").get_json()
    assert first["ok"] and first["state"] == "failed" and "Try again" in first["html"] and "Your message is saved" in first["html"]
    owner = owner_id("alice@test.co")
    asked = store().messages(owner, first["conversation_id"])[0]
    assert asked["body"] == "Challenge my growth strategy: open a second shop."
    env.ws.script = [{"blocks": [block("assumption", "I am assuming the first shop is profitable; correct me if not.")],
                      "proposal": proposal(), "executes": False}]
    retried = alice.post(f"/work/chat/{first['conversation_id']}/retry/{asked['id']}", data={"csrf": env.csrf(alice)},
                         headers={"Accept": "application/json"}).get_json()
    assert retried["state"] == "answered" and "Assumption" in retried["html"]
    assert len(store().messages(owner, first["conversation_id"])) == 2   # the reply was replaced, not added


def test_without_ai_the_chat_says_so_and_manual_tools_still_work(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GROQ_API_KEY": ""})
    client = env.signed_in("carol@test.co")
    page = text(client.get("/work/chat"))
    assert "switched off on this server" in page and send(env, client, "Hello").status_code == 503
    client.post("/work/ideas/new", data={"csrf": env.csrf(client), "title": "Saturday market stall", "request_key": "form-marketstall00000"})
    assert [i["title"] for i in store().ideas(owner_id("carol@test.co"))] == ["Saturday market stall"]


# ---------------------------------------------------------------- validation and privacy

def test_actions_refuse_bad_input_on_the_server():
    with pytest.raises(actions.Invalid):
        actions.event_fields({"title": "x", "date": "2026-13-40", "start_time": "09:00"}, LA)
    with pytest.raises(actions.Invalid):
        actions.event_fields({"title": "x", "date": "2026-11-01", "start_time": "10:00", "end_time": "09:00"}, LA)
    with pytest.raises(actions.Invalid):
        actions.task_fields({"title": "x", "minutes": "99999"})
    with pytest.raises(actions.Invalid):
        actions.plan_fields({"title": "", "status": "active"})
    assert actions.event_fields({"title": "x", "date": "2026-11-01", "all_day": "1", "timezone": "Not/AZone"}, LA)["timezone"] == LA


def test_delete_all_my_data_also_empties_the_workspace(env, alice):
    send(env, alice, "Hello")
    alice.post("/work/ideas/new", data={"csrf": env.csrf(alice), "title": "An idea", "request_key": "form-anidea0000000000"})
    alice.post("/account/delete-data", data={"csrf": env.csrf(alice), "confirm": "DELETE"})
    owner = owner_id("alice@test.co")
    assert store().conversations(owner) == [] and store().ideas(owner) == []
    with sqlite3.connect(store().path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM messages WHERE owner_id = ?", (owner,)).fetchone()[0] == 0


def test_a_finding_on_the_overview_opens_chat_ready_to_plan(env, alice):
    env.upload(alice, DECLINING)
    overview = text(alice.get("/workspace"))
    link = re.search(r'href="(/work/chat\?report=[^"]+)">Make a plan', overview).group(1).replace("&amp;", "&")
    page = text(alice.get(link))
    assert "Help me turn this finding into an action plan: Net revenue fell" in page
    bob = env.signed_in("bob@test.co")
    assert "action plan: Net revenue fell" not in text(bob.get(link))   # another owner's report id finds nothing

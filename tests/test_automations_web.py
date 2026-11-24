"""Pipeline board and automations pages (project 5)."""

from __future__ import annotations

import json
import re

import pytest
from test_agency_web import AgencyEnv, text

from gambit.automations import pipelines, workflows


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
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    return client, agency, actor, c, ann


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def test_pipeline_board_add_and_move(env, world):
    client, _agency, _actor, c, ann = world
    page = text(client.get(f"/agency/c/{c}/pipeline"))
    assert "New lead" in page and "Quote sent" in page
    post(env, client, f"/agency/c/{c}/pipeline", op="add", contact_id=str(ann), title="Water heater", value="1250")
    page = text(client.get(f"/agency/c/{c}/pipeline"))
    assert "Water heater" in page and "$1,250" in page
    deal, stage = env.svc.store.connect().execute(
        "SELECT o.id, s.id FROM opportunities o JOIN pipeline_stages s ON s.pipeline_id = o.pipeline_id AND s.kind = 'won'"
    ).fetchone()
    post(env, client, f"/agency/c/{c}/pipeline", op="move", deal_id=str(deal), stage_id=str(stage))
    assert env.svc.store.connect().execute("SELECT status FROM opportunities").fetchone()[0] == "won"


def test_stages_edit_owner_only(env, world):
    client, agency, _actor, c, _ann = world
    client.get(f"/agency/c/{c}/pipeline")
    pipeline = env.svc.store.connect().execute("SELECT id FROM pipelines").fetchone()[0]
    post(env, client, f"/agency/c/{c}/pipeline", op="stages", pipeline_id=str(pipeline),
         names="New lead\nVisit booked\nQuote sent")
    assert "Visit booked" in text(client.get(f"/agency/c/{c}/pipeline"))
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.get(f"/agency/c/{c}/pipeline").status_code == 200
    assert staff.get(f"/agency/c/{c}/automations").status_code == 404


def test_automations_page_templates_review_and_toggle(env, world):
    client, _agency, _actor, c, _ann = world
    page = text(client.get(f"/agency/c/{c}/automations"))
    assert "Review request after every job" in page
    post(env, client, f"/agency/c/{c}/automations", op="template", key="review_after_job")
    post(env, client, f"/agency/c/{c}/automations", op="review", link="https://g.page/r/valley/review", message="")
    page = text(client.get(f"/agency/c/{c}/automations"))
    assert "g.page/r/valley/review" in page
    wf = env.svc.store.connect().execute("SELECT id FROM workflows").fetchone()[0]
    detail = text(client.get(f"/agency/c/{c}/automations/{wf}"))
    assert "Wait" in detail and "Ask for a review" in detail
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="toggle")
    assert env.svc.store.connect().execute("SELECT active FROM workflows").fetchone()[0] == 0


def test_edit_messages_and_run_for_a_list(env, world):
    client, agency, actor, c, ann = world
    crm = env.app.config["CAPTURE"].crm
    wf = workflows.from_template(crm, actor, agency, c, "review_blast")
    tag = env.svc.create_tag(actor, agency, c, name="Past customers")
    env.svc.set_contact_tags(actor, agency, c, ann, [tag])
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="run", tag_id=str(tag))
    assert env.svc.store.connect().execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0] == 1
    wf2 = workflows.from_template(crm, actor, agency, c, "we_missed_you")
    post(env, client, f"/agency/c/{c}/automations/{wf2}", op="messages", step_0_body="Sorry we missed you {first_name}!")
    steps = workflows.get_workflow(crm, actor, agency, c, wf2)["steps"]
    assert steps[0]["body"] == "Sorry we missed you {first_name}!"


def test_contact_page_shows_deals_and_automations(env, world):
    client, agency, actor, c, ann = world
    post(env, client, f"/agency/c/{c}/pipeline", op="add", contact_id=str(ann), title="Water heater", value="500")
    page = text(client.get(f"/agency/c/{c}/contacts/{ann}"))
    assert "Water heater" in page and "New lead" in page


def test_posts_need_csrf(env, world):
    client, _agency, _actor, c, _ann = world
    for url in (f"/agency/c/{c}/pipeline", f"/agency/c/{c}/automations", f"/agency/c/{c}/automations/1"):
        assert client.post(url, data={"op": "x"}).status_code == 403, url


# ---------------------------------------------------------------- 2026-11-24: the builder
def visible(html):
    body = html.split("<main", 1)[-1].split("</main>", 1)[0]
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))


def steps_of(env, wf):
    return json.loads(env.svc.store.connect().execute("SELECT steps FROM workflows WHERE id = ?", (wf,)).fetchone()[0])


def board_stages(crm, actor, agency, c):
    return pipelines.board(crm, actor, agency, c)["stages"]


def test_build_your_own_starts_off_with_one_email(env, world):
    client, _agency, _actor, c, _ann = world
    page = text(client.get(f"/agency/c/{c}/automations"))
    assert "Build your own" in page and "Home services" in page and "Health and beauty" in page
    assert "Text back a missed call" in page
    for dash in ("–", "—", " - "):
        assert dash not in visible(page), dash
    got = post(env, client, f"/agency/c/{c}/automations", op="build", name="Spring sale", trigger="list")
    wf, active, trig = env.svc.store.connect().execute("SELECT id, active, trigger FROM workflows").fetchone()
    assert got.status_code == 302 and got.headers["Location"].endswith(f"/automations/{wf}")
    assert (active, trig) == (0, "list")
    assert steps_of(env, wf) == [{"type": "email", "subject": "A note from {business}", "body": "Hi {first_name},"}]
    assert env.svc.store.connect().execute("SELECT id FROM pipeline_stages").fetchone() is None
    post(env, client, f"/agency/c/{c}/automations", op="build", name="Quoted", trigger="stage", stage_id="")
    row = env.svc.store.connect().execute("SELECT s.name FROM workflows w JOIN pipeline_stages s ON s.id = w.trigger_ref "
                                          "WHERE w.name = 'Quoted'").fetchone()
    assert row[0] == "Quote sent"   # no pipeline yet: the stage trigger makes the default one
    post(env, client, f"/agency/c/{c}/automations", op="build", name="", trigger="list")
    assert "Name the automation." in text(client.get(f"/agency/c/{c}/automations"))


def test_owner_changes_every_step_and_the_trigger(env, world):
    client, agency, actor, c, _ann = world
    crm = env.app.config["CAPTURE"].crm
    tag1 = env.svc.create_tag(actor, agency, c, name="Hot")
    tag2 = env.svc.create_tag(actor, agency, c, name="Warm")
    stages = [s["id"] for s in board_stages(crm, actor, agency, c)]
    wf = workflows.add_workflow(crm, actor, agency, c, name="All", trigger="list", steps=[
        {"type": "text", "body": "One"}, {"type": "email", "subject": "S", "body": "B"},
        {"type": "wait", "amount": 1, "unit": "days"}, {"type": "before_appointment", "hours": 24},
        {"type": "tag_add", "tag_id": tag1}, {"type": "move_stage", "stage_id": stages[0]},
        {"type": "stop_if_tag", "tag_id": tag1}, {"type": "stop_if_booked"}])
    page = text(client.get(f"/agency/c/{c}/automations/{wf}"))
    assert "Move up" in page and "Remove" in page and "Add a step" in page and "Stop if they booked" in page
    for dash in ("–", "—", " - "):
        assert dash not in visible(page), dash
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="save", do="save", name="All changed", trigger="stage",
         stage_id=str(stages[2]), step_0_body="Two", step_1_subject="S2", step_1_body="B2", step_2_amount="3",
         step_2_unit="hours", step_3_hours="2", step_4_tag=str(tag2), step_5_stage=str(stages[1]), step_6_tag=str(tag2))
    flow = workflows.get_workflow(crm, actor, agency, c, wf)
    assert (flow["name"], flow["trigger"], flow["trigger_ref"]) == ("All changed", "stage", stages[2])
    assert flow["steps"] == [{"type": "text", "body": "Two"}, {"type": "email", "subject": "S2", "body": "B2"},
                             {"type": "wait", "amount": 3, "unit": "hours"}, {"type": "before_appointment", "hours": 2},
                             {"type": "tag_add", "tag_id": tag2}, {"type": "move_stage", "stage_id": stages[1]},
                             {"type": "stop_if_tag", "tag_id": tag2}, {"type": "stop_if_booked"}]
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="save", do="save", step_2_amount="0", step_2_unit="days")
    assert "A wait is from 1 minute to 90 days." in text(client.get(f"/agency/c/{c}/automations/{wf}"))
    assert workflows.get_workflow(crm, actor, agency, c, wf)["steps"][2]["amount"] == 3


def test_move_remove_and_add_steps(env, world):
    client, agency, actor, c, _ann = world
    crm = env.app.config["CAPTURE"].crm
    wf = workflows.add_workflow(crm, actor, agency, c, name="Order", trigger="list", active=False, steps=[
        {"type": "text", "body": "A"}, {"type": "text", "body": "B"}, {"type": "text", "body": "C"}])
    url = f"/agency/c/{c}/automations/{wf}"
    post(env, client, url, op="save", do="up:2", step_0_body="A1")   # edits are kept when a step moves
    assert [s["body"] for s in steps_of(env, wf)] == ["A1", "C", "B"]
    post(env, client, url, op="save", do="down:0")
    assert [s["body"] for s in steps_of(env, wf)] == ["C", "A1", "B"]
    post(env, client, url, op="save", do="up:0")   # the first step cannot go higher: nothing changes
    post(env, client, url, op="save", do="down:2")
    assert [s["body"] for s in steps_of(env, wf)] == ["C", "A1", "B"]
    post(env, client, url, op="save", do="remove:1")
    post(env, client, url, op="save", do="remove:0")
    assert [s["body"] for s in steps_of(env, wf)] == ["B"]
    post(env, client, url, op="save", do="remove:0")
    assert "An automation needs at least one step." in text(client.get(url))
    assert len(steps_of(env, wf)) == 1
    post(env, client, url, op="add_step", step_type="tag_add")
    assert "Make a tag first" in text(client.get(url)) and len(steps_of(env, wf)) == 1
    tag = env.svc.create_tag(actor, agency, c, name="Booked")
    for kind in ("text", "email", "wait", "before_appointment", "tag_add", "stop_unless_tag", "move_stage", "stop_if_booked"):
        post(env, client, url, op="add_step", step_type=kind)
    first_stage = board_stages(crm, actor, agency, c)[0]["id"]
    assert steps_of(env, wf)[1:] == [
        {"type": "text", "body": "Hi {first_name}, this is {business}. Reply STOP to opt out."},
        {"type": "email", "subject": "A note from {business}", "body": "Hi {first_name},"},
        {"type": "wait", "amount": 1, "unit": "days"}, {"type": "before_appointment", "hours": 24},
        {"type": "tag_add", "tag_id": tag}, {"type": "stop_unless_tag", "tag_id": tag},
        {"type": "move_stage", "stage_id": first_stage}, {"type": "stop_if_booked"}]
    assert env.svc.store.connect().execute("SELECT active FROM workflows").fetchone()[0] == 0   # still off


def test_a_deleted_tag_is_never_swapped_for_another_on_save(env, world):
    client, agency, actor, c, _ann = world
    crm = env.app.config["CAPTURE"].crm
    keep = env.svc.create_tag(actor, agency, c, name="Keep")
    gone = env.svc.create_tag(actor, agency, c, name="Gone")
    wf = workflows.add_workflow(crm, actor, agency, c, name="Tags", trigger="list",
                                steps=[{"type": "stop_if_tag", "tag_id": gone}])
    env.svc.delete_tag(actor, agency, c, gone)
    page = text(client.get(f"/agency/c/{c}/automations/{wf}"))
    assert '<option value="" selected>Pick a tag</option>' in page
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="save", do="save", step_0_tag="")
    assert "Pick one of this client&#39;s tags." in text(client.get(f"/agency/c/{c}/automations/{wf}"))
    assert steps_of(env, wf) == [{"type": "stop_if_tag", "tag_id": gone}]
    assert keep


def test_staff_still_only_run_lists(env, world):
    client, agency, actor, c, _ann = world
    crm = env.app.config["CAPTURE"].crm
    wf = workflows.from_template(crm, actor, agency, c, "review_blast")
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    page = text(staff.get(f"/agency/c/{c}/automations/{wf}"))
    assert "Move up" not in page and "Add a step" not in page and "Run it for a list" in page
    for data in ({"op": "save", "do": "remove:0"}, {"op": "add_step", "step_type": "text"}):
        assert post(env, staff, f"/agency/c/{c}/automations/{wf}", **data).status_code == 404
    assert post(env, staff, f"/agency/c/{c}/automations", op="build", name="X", trigger="list").status_code == 404
    assert len(steps_of(env, wf)) == 1


def test_moving_a_step_stops_waiting_contacts_and_says_so(env, world):
    client, agency, actor, c, ann = world
    crm = env.app.config["CAPTURE"].crm
    wf = workflows.add_workflow(crm, actor, agency, c, name="Order", trigger="list", steps=[
        {"type": "wait", "amount": 1, "unit": "days"}, {"type": "text", "body": "A"}, {"type": "text", "body": "B"}])
    workflows.enroll_list(crm, actor, agency, c, wf, contact_ids=[ann])
    url = f"/agency/c/{c}/automations/{wf}"
    post(env, client, url, op="save", do="save", step_1_body="A2")   # a text edit keeps them waiting
    assert "were stopped" not in text(client.get(url))
    post(env, client, url, op="save", do="up:2")
    page = text(client.get(url))
    assert "1 contact waiting in it was stopped because the steps changed." in page
    runs = env.svc.store.connect().execute("SELECT status, note FROM workflow_runs").fetchall()
    assert [tuple(r) for r in runs] == [("stopped", "stopped: the steps changed")]

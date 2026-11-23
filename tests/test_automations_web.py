"""Pipeline board and automations pages (project 5)."""

from __future__ import annotations

import pytest
from test_agency_web import AgencyEnv, text

from gambit.automations import workflows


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

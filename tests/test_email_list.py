"""Email a list (2026-11-24, part F): one email to everyone with a tag, sent as a "list" automation with one email step
so the same consent, unsubscribe, quiet hour and approval rules apply. Past sends show on the same page."""

from __future__ import annotations

import json
import re
from contextlib import closing

import pytest
from flask import url_for
from messaging_support import World
from test_agency_web import AgencyEnv, text

from gambit.automations import campaigns, engine, workflows
from gambit.crm.errors import Forbidden, Invalid


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")   # Friday 10:00 in Los Angeles
    world.ready_email()
    return world


def tagged(w, tag, **fields):
    contact = w.contact(**fields)
    w.crm.set_contact_tags(w.owner, w.a, w.client, contact, [tag])
    return contact


def people(w):
    tag = w.crm.create_tag(w.owner, w.a, w.client, name="Past customers")
    ann = tagged(w, tag, first_name="Ann", email="ann@x.example")
    bob = tagged(w, tag, first_name="Bob", email="bob@x.example")
    w.crm.record_consent(w.owner, w.a, w.client, bob, channel="email", status="opted_out", source="manual")
    cat = tagged(w, tag, first_name="Cat", email="cat@x.example")
    with closing(w.crm.store.connect()) as conn:
        conn.execute("INSERT INTO undeliverable (agency_id, channel, address, reason, at) VALUES (?, 'email', "
                     "'cat@x.example', 'bounced', 'now')", (w.a,))
    tagged(w, tag, first_name="Dan", phone="+15595550101")   # no email
    w.contact(first_name="Eve", email="eve@x.example")       # not tagged
    return tag, ann, bob


def test_counts_tagged_and_who_can_get_email(w):
    tag, _ann, _bob = people(w)
    other = w.crm.create_tag(w.owner, w.a, w.client, name="Empty")
    rows = {r["id"]: r for r in campaigns.audiences(w.crm, w.owner, w.a, w.client)}
    assert (rows[tag]["name"], rows[tag]["tagged"], rows[tag]["can_email"]) == ("Past customers", 4, 1)
    assert (rows[other]["tagged"], rows[other]["can_email"]) == (0, 0)


def test_send_makes_a_list_automation_and_starts_it_for_the_tag(w):
    tag, ann, bob = people(w)
    got = campaigns.send(w.crm, w.owner, w.a, w.client, subject="Spring sale", body="Hi {first_name}, 10% off at {business}.",
                         tag_id=tag)
    flow = workflows.get_workflow(w.crm, w.owner, w.a, w.client, got["workflow_id"])
    assert (flow["name"], flow["trigger"], flow["active"]) == ("Email: Spring sale", "list", 1)
    assert flow["steps"] == [{"type": "email", "subject": "Spring sale", "body": "Hi {first_name}, 10% off at {business}."}]
    assert got["entered"] == 4 and got["can_email"] == 1
    engine.run_due(w.msg)
    mails = w.rows("SELECT m.subject, m.body FROM outbox o JOIN messages m ON m.id = o.message_id WHERE o.channel = 'email'")
    assert mails == [{"subject": "Spring sale", "body": "Hi Ann, 10% off at Valley Plumbing."}]
    notes = {r["contact_id"]: r["note"] for r in w.rows("SELECT contact_id, note FROM workflow_runs")}
    assert notes[ann] == "" and "skipped: opted out" in notes[bob]
    past = campaigns.past_sends(w.crm, w.owner, w.a, w.client)
    assert [(p["subject"], p["entered"], p["done"], p["skipped"]) for p in past] == [("Spring sale", 4, 4, 3)]
    assert past[0]["date"] == "Nov 27, 2026"


def test_send_checks_its_fields_and_makes_nothing_when_no_one_can_get_it(w):
    tag, _ann, _bob = people(w)
    empty = w.crm.create_tag(w.owner, w.a, w.client, name="Empty")
    for subject, body, tag_id, words in (("", "Hi", tag, "subject"), ("Hi", " ", tag, "message"),
                                         ("Hi", "Hi", None, "tag"), ("Hi", "Hi", 99999, "tag"),
                                         ("Hi", "Hi", empty, "No one")):
        with pytest.raises(Invalid) as error:
            campaigns.send(w.crm, w.owner, w.a, w.client, subject=subject, body=body, tag_id=tag_id)
        assert words in str(error.value)
    assert w.rows("SELECT id FROM workflows") == []


def test_only_hand_made_list_emails_show_as_past_sends_and_staff_cannot_send(w):
    tag, _ann, _bob = people(w)
    workflows.from_template(w.crm, w.owner, w.a, w.client, "win_back")
    workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Email: two steps", trigger="list",
                           steps=[{"type": "email", "subject": "A", "body": "B"}, {"type": "wait", "amount": 1, "unit": "days"}])
    assert campaigns.past_sends(w.crm, w.owner, w.a, w.client) == []
    with pytest.raises(Forbidden):
        campaigns.send(w.crm, w.staff(), w.a, w.client, subject="Hi", body="Hi", tag_id=tag)


# ---------------------------------------------------------------- the page
@pytest.fixture
def env(tmp_path):
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def site(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    tag = env.svc.create_tag(actor, agency, c, name="Past customers")
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", email="ann@x.example")
    bob = env.svc.create_contact(actor, agency, c, first_name="Bob", email="bob@x.example")
    env.svc.record_consent(actor, agency, c, bob, channel="email", status="opted_out", source="manual")
    for contact in (ann, bob):
        env.svc.set_contact_tags(actor, agency, c, contact, [tag])
    return client, agency, actor, c, tag


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def visible(html):
    body = html.split("<main", 1)[-1].split("</main>", 1)[0]
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))


def test_page_shows_counts_and_is_linked(env, site):
    client, _agency, _actor, c, tag = site
    page = text(client.get(f"/agency/c/{c}/email-list"))
    assert "Email a list" in page and "Send to everyone tagged" in page
    # R20 (UI revamp 3c, spec 8.12): the tag choice is links now; old words "<option ...>Past customers (2 tagged, 1 can get email)"
    assert f'<a href="/agency/c/{c}/email-list?tag={tag}">Past customers (1)</a>' in page
    assert "{first_name}" in page and "{booking_link}" in page
    automations = text(client.get(f"/agency/c/{c}/automations"))
    assert f'<a href="/agency/c/{c}/email-list">Send one email to everyone with a tag</a>' in automations
    # F10 assertion exception (UI revamp 2.7, owner to see): the old client tabs are gone; the page is linked from Client More
    with env.app.test_request_context():
        href = url_for("agency_email_list", client_id=c)
    more = text(client.get(f"/agency/c/{c}/more"))
    assert f'<a href="{href}">Email a list</a>' in more


def test_send_from_the_page_and_past_sends_listed(env, site):
    client, _agency, _actor, c, tag = site
    got = post(env, client, f"/agency/c/{c}/email-list", subject="Spring sale", body="Hi {first_name}", tag_id=str(tag))
    assert got.status_code == 302 and got.headers["Location"].endswith(f"/agency/c/{c}/email-list")
    wf, name, trig, active, steps = env.svc.store.connect().execute(
        "SELECT id, name, trigger, active, steps FROM workflows").fetchone()
    assert (name, trig, active) == ("Email: Spring sale", "list", 1)
    assert json.loads(steps) == [{"type": "email", "subject": "Spring sale", "body": "Hi {first_name}"}]
    assert env.svc.store.connect().execute("SELECT COUNT(*) FROM workflow_runs WHERE workflow_id = ?", (wf,)).fetchone()[0] == 2
    page = text(client.get(f"/agency/c/{c}/email-list"))
    # R20 (polish batch, phase 3c review M12): old words "Sending to 1 contacts.", new "Sending to 1 contact."
    assert "Sending to 1 contact. Emails go out over the next few minutes." in page
    assert "Spring sale" in page and "Past sends" in page
    assert f"/agency/c/{c}/automations/{wf}" in page
    for dash in ("-", "–", "—"):
        assert dash not in visible(page), dash
    post(env, client, f"/agency/c/{c}/email-list", subject="", body="Hi", tag_id=str(tag))
    assert "Write a subject." in text(client.get(f"/agency/c/{c}/email-list"))


def test_staff_get_404_and_posts_need_csrf(env, site):
    client, agency, _actor, c, tag = site
    assert client.post(f"/agency/c/{c}/email-list", data={"subject": "Hi", "body": "Hi", "tag_id": str(tag)}).status_code == 403
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.get(f"/agency/c/{c}/email-list").status_code == 404
    assert post(env, staff, f"/agency/c/{c}/email-list", subject="Hi", body="Hi", tag_id=str(tag)).status_code == 404
    assert f"/agency/c/{c}/email-list" not in text(staff.get(f"/agency/c/{c}/pipeline"))
    assert env.svc.store.connect().execute("SELECT COUNT(*) FROM workflows").fetchone()[0] == 0


# ---------------------------------------------------------------- review fix (2026-11-24): no double send
def test_the_same_email_to_the_same_tag_within_10_minutes_is_refused(w):
    tag, _ann, _bob = people(w)
    other = w.crm.create_tag(w.owner, w.a, w.client, name="Neighbours")
    tagged(w, other, first_name="Fay", email="fay@x.example")
    campaigns.send(w.crm, w.owner, w.a, w.client, subject="Spring sale", body="Hi {first_name}", tag_id=tag)
    w.clock.now = "2026-11-27T18:09:00+00:00"
    with pytest.raises(Invalid) as refused:
        campaigns.send(w.crm, w.owner, w.a, w.client, subject=" Spring sale ", body="Hi {first_name}", tag_id=tag)
    assert "already sent" in str(refused.value) and "10 minutes" in str(refused.value)
    assert len(w.rows("SELECT id FROM workflows")) == 1
    campaigns.send(w.crm, w.owner, w.a, w.client, subject="Spring sale", body="Hi {first_name}!", tag_id=tag)   # changed
    campaigns.send(w.crm, w.owner, w.a, w.client, subject="Spring sale", body="Hi {first_name}", tag_id=other)   # other tag
    w.clock.now = "2026-11-27T18:11:00+00:00"
    campaigns.send(w.crm, w.owner, w.a, w.client, subject="Spring sale", body="Hi {first_name}", tag_id=tag)   # later
    assert len(w.rows("SELECT id FROM workflows")) == 4

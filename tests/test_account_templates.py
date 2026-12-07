"""Account templates (2026-11-24, spec docs/superpowers/specs/2026-11-24-account-templates-design.md): save one client's
setup (never its business data), apply it to another client in one transaction (adds only what is missing, automations
off), strict checks for saved and uploaded templates, ready packs by trade. Fakes only; nothing touches the network."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest
from messaging_support import World

from gambit.automations import account_templates as at
from gambit.automations import hooks, pipelines, workflows
from gambit.capture import chat, forms
from gambit.capture.booking import Capture
from gambit.crm import store as store_mod
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.store import TABLES, CrmStore


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.cap = Capture(world.crm)
    return world


def count(w, table, client_id):
    return w.rows(f"SELECT COUNT(*) AS n FROM {table} WHERE client_id = ?", client_id)[0]["n"]


SETUP_TABLES = ("tags", "custom_fields", "pipelines", "forms", "booking_types", "workflows", "capture_settings",
                "review_settings")

SECRETS = ("Zed", "zed@customer.example", "5551234", "Secret note text", "Secret message body", "Secret invoice",
           "Pat Secretperson", "pat@secret.example", "secret-review-link", "hooks.secret-app.example", "5550000",
           "valleyplumbing.example", "report@secret.example", "Secret deal", "Secret retainer")


def full_client(w, monkeypatch):
    """Valley Plumbing set up well, with business data of every kind that must never reach a template."""
    monkeypatch.setenv(workflows.SEND_TO_APP_VAR, "on")
    crm, o, a, c = w.crm, w.owner, w.a, w.client
    hot = crm.create_tag(o, a, c, name="Hot", color="red")
    crm.create_tag(o, a, c, name="Warm")
    budget = crm.create_field(o, a, c, key="budget", label="Budget", type="number")
    crm.create_field(o, a, c, key="service", label="Service", type="choice", choices=["Drain", "Heater"])
    pid = pipelines.board(crm, o, a, c)["pipeline"]["id"]
    pipelines.set_stages(crm, o, a, c, pid, ["New lead", "Visit booked", "Quote sent"])
    stages = {s["name"]: s["id"] for s in pipelines.board(crm, o, a, c)["stages"]}
    form = forms.add_form(w.cap, o, a, c, name="Quote request", fields=[
        {"key": "name", "label": "Your name", "required": True}, {"key": "email", "label": "Email", "required": True},
        {"key": f"field:{budget}", "label": "Budget"}], sms_text="Text me about my quote", thank_you="Thanks a lot")
    pat = w.cap.add_person(o, a, c, name="Pat Secretperson", email="pat@secret.example")
    w.cap.add_type(o, a, c, name="Free estimate", minutes=45, notice_minutes=60, buffer_minutes=10, days_ahead=14,
                   confirm_first=True, people=[pat], description="We come to you")
    chat.set_chat(w.cap, o, a, c, on=True, greeting="Hi, how can we help?")
    workflows.set_review(crm, o, a, c, link="https://g.page/r/secret-review-link/review",
                         message="Thanks {first_name}! Review {business} here: {review_link}")
    workflows.add_workflow(crm, o, a, c, name="Quote flow", trigger="form", trigger_ref=form, steps=[
        {"type": "tag_add", "tag_id": hot}, {"type": "move_stage", "stage_id": stages["Visit booked"]},
        {"type": "email", "subject": "Hi {first_name}", "body": "Thanks for asking {business}."}])
    workflows.add_workflow(crm, o, a, c, name="Quoted", trigger="stage", trigger_ref=stages["Quote sent"], steps=[
        {"type": "wait", "amount": 2, "unit": "days"}, {"type": "stop_unless_tag", "tag_id": hot},
        {"type": "text", "body": "Any questions? Reply STOP to opt out."}])
    hook_wf = workflows.add_workflow(crm, o, a, c, name="From the shop", trigger="webhook",
                                     steps=[{"type": "email", "subject": "S", "body": "B"}])
    token = hooks.new_address(crm, o, a, c, hook_wf)
    workflows.add_workflow(crm, o, a, c, name="Tell the shop", trigger="list",
                           steps=[{"type": "send_to_app", "url": "https://hooks.secret-app.example/in"}])
    # business data
    zed = w.contact(first_name="Zed", last_name="Customer", email="zed@customer.example", phone="+15595551234")
    crm.add_note(o, a, c, zed, "Secret note text")
    crm.record_consent(o, a, c, zed, channel="email", status="opted_in", source="form", evidence="ticked")
    pipelines.add_deal(crm, o, a, c, contact_id=zed, title="Secret deal", value="100")
    w.ready_sms()
    w.ready_email()
    with closing(crm.store.connect()) as conn:
        conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, created_at) "
                     "VALUES (?, ?, ?, 'tok', 'now')", (a, c, zed))
        conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, at) "
                     "VALUES (?, ?, 1, 'sms', 'in', 'Secret message body', 'now')", (a, c))
        conn.execute("INSERT INTO invoices (agency_id, client_id, number, title, pay_token, created_at, updated_at) "
                     "VALUES (?, ?, 1001, 'Secret invoice', 'pt1', 'now', 'now')", (a, c))
        conn.execute("INSERT INTO retainers (agency_id, client_id, name, monthly_cents, pay_token, created_at) "
                     "VALUES (?, ?, 'Secret retainer', 100, 'pt2', 'now')", (a, c))
        conn.execute("INSERT INTO client_reporting (client_id, agency_id, summary_email, updated_at) "
                     "VALUES (?, ?, 'report@secret.example', 'now')", (c, a))
    return {"token": token}


# ---------------------------------------------------------------- crm.db v9
def test_new_file_is_v9_with_the_templates_table(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION == 17
        cols = {r[1] for r in conn.execute("PRAGMA table_info(account_templates)")}
    assert "account_templates" in names and "account_templates" in TABLES
    assert {"id", "agency_id", "name", "description", "body", "version", "created_by", "created_at", "updated_at"} <= cols


def test_v8_file_moves_to_v9_and_keeps_its_rows(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:   # make it a version 8 file again
        conn.execute("DROP TABLE agency_onboarding")   # 2026-11-27: and the v14 table (first run)
        conn.execute("DROP TABLE results_drafts")   # 2026-11-27: and the v14 table (first run)
        conn.execute("DROP TABLE agent_jobs")   # 2026-11-24: and the v13 table (agents)
        conn.execute("DROP TABLE ai_reply_quiet")   # 2026-11-24: and the v12 tables (Sol answers texts and chats)
        conn.execute("DROP TABLE ai_reply_jobs")
        conn.execute("DROP TABLE ai_reply_settings")
        conn.execute("DROP TABLE plan_signups")   # 2026-11-24: and the v11 tables (white label part 2)
        conn.execute("DROP TABLE agency_plans")
        conn.execute("DROP TABLE usage_invoices")
        conn.execute("DROP TABLE rebill_client_markups")
        conn.execute("DROP TABLE rebill_settings")
        conn.execute("DROP TABLE agency_slugs")
        conn.execute("DROP TABLE agency_domains")   # 2026-11-24: and the v10 tables
        conn.execute("DROP TABLE agency_brand")
        conn.execute("DROP TABLE account_templates")
        conn.execute("PRAGMA user_version = 8")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('A', 'agency', 'now')")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert "account_templates" in names and {"workflow_hooks", "webhook_deliveries"} <= names
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "A"


# ---------------------------------------------------------------- capture
def test_capture_holds_the_setup_and_no_business_data(w, monkeypatch):
    made = full_client(w, monkeypatch)
    body = at.capture(w.crm, w.owner, w.a, w.client)
    text = json.dumps(body)
    for secret in SECRETS + (made["token"], hooks.token_hash(made["token"])):
        assert secret not in text, secret
    assert at.validate(body) == body   # a capture is always a valid template
    assert [t["name"] for t in body["tags"]] == ["Hot", "Warm"]
    assert {f["key"] for f in body["fields"]} == {"budget", "service"}
    assert [s["name"] for s in body["pipelines"][0]["stages"]] == ["New lead", "Visit booked", "Quote sent", "Won", "Lost"]
    assert body["forms"][0]["fields"][2] == {"key": "field:budget", "label": "Budget", "required": False}
    assert body["booking_types"][0] == {"name": "Free estimate", "description": "We come to you", "minutes": 45,
                                        "notice_minutes": 60, "buffer_minutes": 10, "days_ahead": 14, "confirm_first": True}
    assert body["chat"] == {"on": True, "greeting": "Hi, how can we help?"}
    assert body["review"] == {"message": "Thanks {first_name}! Review {business} here: {review_link}"}
    flows = {f["name"]: f for f in body["automations"]}
    assert set(flows) == {"Quote flow", "Quoted", "From the shop"}   # the one that sends to another app is left out
    assert flows["Quote flow"]["form"] == "Quote request"
    assert flows["Quote flow"]["steps"][:2] == [{"type": "tag_add", "tag": "Hot"},
                                               {"type": "move_stage", "pipeline": "Sales", "stage": "Visit booked"}]
    assert flows["Quoted"]["stage"] == {"pipeline": "Sales", "stage": "Quote sent"}
    assert flows["From the shop"]["trigger"] == "webhook"
    assert "Tell the shop" in at.capture_notes(w.crm, w.owner, w.a, w.client)[0]


# ---------------------------------------------------------------- apply
def test_apply_to_an_empty_client_recreates_the_setup_with_its_own_ids(w, monkeypatch):
    full_client(w, monkeypatch)
    body = at.capture(w.crm, w.owner, w.a, w.client)
    new = w.crm.create_client(w.owner, w.a, name="Blank Co")
    report = at.apply(w.crm, w.owner, w.a, new, body, name="Valley setup")
    assert report["added"]["automations"] == ["Quote flow", "Quoted", "From the shop"]
    assert not any(report["skipped"].values())
    tags = {r["name"]: r["id"] for r in w.rows("SELECT id, name FROM tags WHERE client_id = ?", new)}
    field = w.rows("SELECT id FROM custom_fields WHERE client_id = ? AND key = 'budget'", new)[0]["id"]
    stages = {r["name"]: r["id"] for r in w.rows("SELECT id, name FROM pipeline_stages WHERE client_id = ?", new)}
    form = w.rows("SELECT * FROM forms WHERE client_id = ?", new)[0]
    assert set(tags) == {"Hot", "Warm"} and len(stages) == 5
    assert json.loads(form["fields"])[2]["key"] == f"field:{field}" and form["slug"] == "quote-request"
    flows = {r["name"]: r for r in w.rows("SELECT * FROM workflows WHERE client_id = ?", new)}
    assert all(f["active"] == 0 for f in flows.values())
    assert flows["Quote flow"]["trigger_ref"] == form["id"]
    assert json.loads(flows["Quote flow"]["steps"])[:2] == [{"type": "tag_add", "tag_id": tags["Hot"]},
                                                            {"type": "move_stage", "stage_id": stages["Visit booked"]}]
    assert flows["Quoted"]["trigger_ref"] == stages["Quote sent"]
    assert json.loads(flows["Quoted"]["steps"])[1] == {"type": "stop_unless_tag", "tag_id": tags["Hot"]}
    assert w.rows("SELECT * FROM workflow_hooks WHERE client_id = ?", new) == []
    booking = w.rows("SELECT * FROM booking_types WHERE client_id = ?", new)[0]
    assert (booking["active"], booking["people"], booking["minutes"], booking["confirm_first"]) == (0, "[]", 45, 1)
    assert w.rows("SELECT chat_on, chat_greeting FROM capture_settings WHERE client_id = ?", new) == [
        {"chat_on": 1, "chat_greeting": "Hi, how can we help?"}]
    assert w.rows("SELECT review_link, message FROM review_settings WHERE client_id = ?", new)[0]["review_link"] == ""
    for table in ("contacts", "notes", "consents", "opportunities", "messages", "invoices", "calendar_people",
                  "phone_numbers", "email_domains"):
        assert count(w, table, new) == 0, table
    logged = w.rows("SELECT action, target_type, summary FROM activity WHERE batch_id = ?", report["batch"])
    assert any(r["target_type"] == "account_template" and "Valley setup" in r["summary"] for r in logged)
    assert sum(r["target_type"] == "workflow" for r in logged) == 3


def test_apply_twice_adds_nothing_the_second_time_and_lists_skips(w, monkeypatch):
    full_client(w, monkeypatch)
    body = at.capture(w.crm, w.owner, w.a, w.client)
    new = w.crm.create_client(w.owner, w.a, name="Blank Co")
    at.apply(w.crm, w.owner, w.a, new, body)
    before = {t: count(w, t, new) for t in SETUP_TABLES}
    again = at.apply(w.crm, w.owner, w.a, new, body)
    assert not any(again["added"].values()) and again["workflow_ids"] == []
    assert again["skipped"]["tags"] == ["Hot", "Warm"] and again["skipped"]["automations"] == [
        "Quote flow", "Quoted", "From the shop"]
    assert again["skipped"]["chat"] and again["skipped"]["review"]
    assert {t: count(w, t, new) for t in SETUP_TABLES} == before
    # applying onto itself changes nothing either
    own = at.apply(w.crm, w.owner, w.a, w.client, body)
    assert not any(own["added"].values())


def test_preview_says_what_apply_will_do_and_writes_nothing(w, monkeypatch):
    full_client(w, monkeypatch)
    body = at.capture(w.crm, w.owner, w.a, w.client)
    new = w.crm.create_client(w.owner, w.a, name="Blank Co")
    w.crm.create_tag(w.owner, w.a, new, name="hot")
    shown = at.preview(w.crm, w.owner, w.a, new, body)
    assert shown["skipped"]["tags"] == ["Hot"] and shown["added"]["tags"] == ["Warm"]
    assert count(w, "workflows", new) == 0 and count(w, "tags", new) == 1
    done = at.apply(w.crm, w.owner, w.a, new, body)
    assert done["added"] == shown["added"] and done["skipped"] == shown["skipped"]


def test_a_stage_missing_from_an_existing_pipeline_skips_that_automation(w, monkeypatch):
    full_client(w, monkeypatch)
    body = at.capture(w.crm, w.owner, w.a, w.client)
    new = w.crm.create_client(w.owner, w.a, name="Blank Co")
    pipelines.board(w.crm, w.owner, w.a, new)   # its own Sales pipeline, without "Visit booked"
    report = at.apply(w.crm, w.owner, w.a, new, body)
    assert report["skipped"]["pipelines"] == ["Sales"]
    assert "Quote flow" not in report["added"]["automations"] and "Quoted" in report["added"]["automations"]
    assert any("Quote flow" in n and "Visit booked" in n for n in report["notes"])


def test_booking_types_get_the_first_active_person_when_the_client_has_one(w, monkeypatch):
    full_client(w, monkeypatch)
    body = at.capture(w.crm, w.owner, w.a, w.client)
    new = w.crm.create_client(w.owner, w.a, name="Blank Co")
    gone = w.cap.add_person(w.owner, w.a, new, name="Old")
    w.cap.update_person(w.owner, w.a, new, gone, active=False)
    kim = w.cap.add_person(w.owner, w.a, new, name="Kim")
    w.cap.add_person(w.owner, w.a, new, name="Lou")
    at.apply(w.crm, w.owner, w.a, new, body)
    booking = w.rows("SELECT active, people FROM booking_types WHERE client_id = ?", new)[0]
    assert booking == {"active": 1, "people": json.dumps([kim])}


@pytest.mark.parametrize("broken", ["tag", "stage", "form", "stage_trigger"])
def test_an_automation_pointing_at_something_not_in_the_template_is_refused_whole(w, broken):
    body = at.validate({"format": at.FORMAT, "version": 1, "tags": [{"name": "Hot"}],
                        "pipelines": [{"name": "Sales", "stages": [{"name": "New", "kind": "open"}]}],
                        "forms": [{"name": "Ask", "fields": [{"key": "email"}]}],
                        "automations": [{"name": "Fine", "trigger": "list", "steps": [{"type": "tag_add", "tag": "Hot"}]}]})
    bad = {"tag": {"name": "Bad", "trigger": "list", "steps": [{"type": "tag_add", "tag": "Nope"}]},
           "stage": {"name": "Bad", "trigger": "list", "steps": [{"type": "move_stage", "pipeline": "Sales", "stage": "Nope"}]},
           "form": {"name": "Bad", "trigger": "form", "form": "Nope", "steps": [{"type": "review"}]},
           "stage_trigger": {"name": "Bad", "trigger": "stage", "stage": {"pipeline": "Nope", "stage": "New"},
                             "steps": [{"type": "review"}]}}[broken]
    body["automations"].append(bad)
    new = w.crm.create_client(w.owner, w.a, name="Blank Co")
    with pytest.raises(Invalid):
        at.validate(body)
    with pytest.raises(Invalid):
        at.apply(w.crm, w.owner, w.a, new, body)
    assert all(count(w, t, new) == 0 for t in SETUP_TABLES)


def test_a_failure_halfway_leaves_nothing_behind(w, monkeypatch):
    full_client(w, monkeypatch)
    body = at.capture(w.crm, w.owner, w.a, w.client)
    new = w.crm.create_client(w.owner, w.a, name="Blank Co")
    real = workflows._clean_steps
    seen = []

    def fail_on_the_last(conn, client_id, steps):
        if conn is not None:   # the checks against the client's own ids, inside the transaction
            seen.append(1)
        if len(seen) == 3:
            raise Invalid("boom")
        return real(conn, client_id, steps)
    monkeypatch.setattr(workflows, "_clean_steps", fail_on_the_last)
    with pytest.raises(Invalid):
        at.apply(w.crm, w.owner, w.a, new, body)
    assert all(count(w, t, new) == 0 for t in SETUP_TABLES)
    assert w.rows("SELECT COUNT(*) AS n FROM activity WHERE client_id = ? AND action <> 'client.create'", new)[0]["n"] == 0


def test_turn_them_all_on_turns_on_only_what_that_apply_added(w, monkeypatch):
    full_client(w, monkeypatch)
    body = at.capture(w.crm, w.owner, w.a, w.client)
    new = w.crm.create_client(w.owner, w.a, name="Blank Co")
    mine = workflows.add_workflow(w.crm, w.owner, w.a, new, name="Mine", trigger="list",
                                  steps=[{"type": "review"}], active=False)
    report = at.apply(w.crm, w.owner, w.a, new, body)
    assert [f["name"] for f in at.added_in(w.crm, w.owner, w.a, new, report["batch"])] == [
        "Quote flow", "Quoted", "From the shop"]
    assert at.turn_on_added(w.crm, w.owner, w.a, w.client, report["batch"]) == 0   # another client's batch: nothing
    assert at.turn_on_added(w.crm, w.owner, w.a, new, report["batch"]) == 3
    flows = {r["name"]: r["active"] for r in w.rows("SELECT name, active FROM workflows WHERE client_id = ?", new)}
    assert flows == {"Mine": 0, "Quote flow": 1, "Quoted": 1, "From the shop": 1}
    assert at.turn_on_added(w.crm, w.owner, w.a, new, report["batch"]) == 0
    assert w.rows("SELECT COUNT(*) AS n FROM activity WHERE client_id = ? AND summary LIKE 'Turned on%'", new)[0]["n"] == 3
    with pytest.raises(Invalid):
        at.turn_on_added(w.crm, w.owner, w.a, new, "not a batch")
    assert mine


# ---------------------------------------------------------------- strict checks (uploads and saved bodies)
def good_file():
    return {"format": at.FORMAT, "version": 1, "name": "Mine", "description": "",
            "body": {"format": at.FORMAT, "version": 1, "tags": [{"name": "Hot", "color": ""}],
                     "automations": [{"name": "Ask", "trigger": "completed", "steps": [{"type": "review"}]}]}}


def test_a_good_file_reads_back():
    name, description, body = at.read_file(json.dumps(good_file()).encode())
    assert (name, description) == ("Mine", "") and body["tags"] == [{"name": "Hot", "color": ""}]
    again = at.read_file(at.to_file("Mine", "", body))
    assert again == (name, description, body)


@pytest.mark.parametrize("change", [
    lambda f: f.update(extra=1),
    lambda f: f["body"].update(contacts=[{"email": "a@b.c"}]),
    lambda f: f["body"]["tags"][0].update(id=4),
    lambda f: f["body"]["automations"][0]["steps"].append({"type": "explode"}),
    lambda f: f["body"]["automations"][0]["steps"].append({"type": "wait", "amount": 0, "unit": "days"}),
    lambda f: f["body"]["automations"][0]["steps"].append({"type": "wait", "amount": 1, "unit": "days", "x": 1}),
    lambda f: f["body"]["automations"][0]["steps"].append({"type": "send_to_app", "url": "https://a.example/x"}),
    lambda f: f["body"]["automations"][0].update(trigger="nope"),
    lambda f: f["body"]["tags"].append({"name": "<script>alert(1)</script>"}),
    lambda f: f.update(name="<script>alert(1)</script>"),
    lambda f: f["body"]["automations"][0].update(name="Ask <b>"),
    lambda f: f["body"]["tags"].append({"name": "hot"}),
    lambda f: f["body"].update(version=2),
    lambda f: f["body"].update(format="other"),
    lambda f: f["body"].update(tags="Hot"),
    lambda f: f["body"].update(tags=[{"name": f"T{i}"} for i in range(at.LIMITS["tags"] + 1)]),
    lambda f: f["body"].update(booking_types=[{"name": "Visit", "minutes": 4}]),
    lambda f: f["body"].update(forms=[{"name": "Ask", "fields": [{"key": "name"}]}]),
    lambda f: f["body"].update(forms=[{"name": "Ask", "fields": [{"key": "email"}, {"key": "field:nope"}]}]),
    lambda f: f["body"].update(review={"message": "x", "review_link": "https://g.page/r/x"}),
    lambda f: f["body"].update(chat={"on": "yes", "greeting": ""}),
])
def test_bad_uploads_are_refused(change):
    data = good_file()
    change(data)
    with pytest.raises(Invalid):
        at.read_file(json.dumps(data).encode())


@pytest.mark.parametrize("raw", [b"", b"not json", b"[1, 2]", b"\xff\xfe", b"{" * 10])
def test_files_that_are_not_templates_are_refused(raw):
    with pytest.raises(Invalid):
        at.read_file(raw)


def test_an_oversize_body_is_refused():
    data = good_file()
    data["body"]["automations"][0]["steps"] = [{"type": "email", "subject": "S", "body": "x" * 19000}] * 15
    raw = json.dumps(data).encode()
    assert len(raw) > at.MAX_BYTES
    with pytest.raises(Invalid):
        at.read_file(raw)
    with pytest.raises(Invalid):
        at.validate(data["body"])


# ---------------------------------------------------------------- packs
@pytest.mark.parametrize("key", list(at.PACKS))
def test_every_pack_applies_cleanly_to_a_fresh_client(w, key):
    pack = at.PACKS[key]
    assert at.validate(pack["body"]) == pack["body"]
    new = w.crm.create_client(w.owner, w.a, name=f"Fresh {key}")
    report = at.apply(w.crm, w.owner, w.a, new, pack["body"], name=pack["name"])
    assert not any(report["skipped"].values()) and report["notes"] == []
    assert len(report["added"]["automations"]) == len(pack["body"]["automations"]) >= 3
    assert report["added"]["pipelines"] and report["added"]["forms"] and report["added"]["booking_types"]
    assert report["added"]["review"] and report["added"]["tags"]
    assert all(r["active"] == 0 for r in w.rows("SELECT active FROM workflows WHERE client_id = ?", new))


def test_packs_are_named_by_trade():
    assert [p["name"] for p in at.PACKS.values()] == ["Home services", "Health and beauty", "Restaurants and shops",
                                                      "Any business"]


# ---------------------------------------------------------------- saved templates
def test_save_list_rename_delete_and_the_activity_log(w, monkeypatch):
    full_client(w, monkeypatch)
    tid = at.save_from_client(w.crm, w.owner, w.a, w.client, name="Plumber setup", description="Our best one")
    saved = at.list_saved(w.crm, w.owner, w.a)
    assert [(t["id"], t["name"], t["description"]) for t in saved] == [(tid, "Plumber setup", "Our best one")]
    got = at.get_saved(w.crm, w.owner, w.a, tid)
    assert got["body"] == at.capture(w.crm, w.owner, w.a, w.client) and got["created_by"] == str(w.owner)
    with pytest.raises(Invalid):
        at.save_from_client(w.crm, w.owner, w.a, w.client, name="plumber SETUP")
    at.rename_saved(w.crm, w.owner, w.a, tid, name="Plumbers", description="")
    assert at.get_saved(w.crm, w.owner, w.a, tid)["name"] == "Plumbers"
    assert at.body_for(w.crm, w.owner, w.a, f"saved:{tid}")[0] == "Plumbers"
    assert at.body_for(w.crm, w.owner, w.a, "pack:home_services")[0] == "Home services"
    with pytest.raises(NotFound):
        at.body_for(w.crm, w.owner, w.a, "pack:nope")
    at.delete_saved(w.crm, w.owner, w.a, tid)
    assert at.list_saved(w.crm, w.owner, w.a) == []
    actions = [r["summary"] for r in w.rows("SELECT summary FROM activity WHERE target_type = 'account_template' "
                                            "ORDER BY id")]
    assert actions == ["Saved Plumber setup", "Renamed Plumbers", "Deleted Plumbers"]


def test_at_most_50_per_agency_and_256_kb(w, monkeypatch):
    monkeypatch.setattr(at, "MAX_SAVED", 2)
    body = at.PACKS["any_business"]["body"]
    at.save_upload(w.crm, w.owner, w.a, name="One", description="", body=body)
    at.save_upload(w.crm, w.owner, w.a, name="Two", description="", body=body)
    with pytest.raises(Invalid):
        at.save_upload(w.crm, w.owner, w.a, name="Three", description="", body=body)
    assert at.save_upload(w.crm, w.owner_b, w.b, name="One", description="", body=body)   # per agency
    assert at.MAX_BYTES == 256 * 1024
    with pytest.raises(Invalid):
        at.save_upload(w.crm, w.owner_b, w.b, name="Huge", description="", body={**body, "junk": "x"})


def test_other_agencies_templates_are_not_found(w):
    tid = at.save_upload(w.crm, w.owner, w.a, name="One", description="", body=at.PACKS["any_business"]["body"])
    for call in (lambda: at.get_saved(w.crm, w.owner_b, w.b, tid),
                 lambda: at.rename_saved(w.crm, w.owner_b, w.b, tid, name="Mine", description=""),
                 lambda: at.delete_saved(w.crm, w.owner_b, w.b, tid),
                 lambda: at.body_for(w.crm, w.owner_b, w.b, f"saved:{tid}"),
                 lambda: at.get_saved(w.crm, w.owner, w.b, tid)):
        with pytest.raises(NotFound):
            call()
    assert at.list_saved(w.crm, w.owner_b, w.b) == []
    other = w.crm.create_client(w.owner_b, w.b, name="Theirs")
    with pytest.raises(NotFound):
        at.apply(w.crm, w.owner, w.a, other, at.PACKS["any_business"]["body"])


def test_staff_and_agents_cannot(w):
    staff = w.staff()
    agent = w.agent(["template.apply", "template.create", "tag.create"])
    body = at.PACKS["any_business"]["body"]
    for who in (staff, agent):
        for call in (lambda: at.list_saved(w.crm, who, w.a),
                     lambda: at.capture(w.crm, who, w.a, w.client),
                     lambda: at.preview(w.crm, who, w.a, w.client, body),
                     lambda: at.apply(w.crm, who, w.a, w.client, body),
                     lambda: at.save_upload(w.crm, who, w.a, name="X", description="", body=body),
                     lambda: at.save_from_client(w.crm, who, w.a, w.client, name="X")):
            with pytest.raises((Forbidden, NotFound)):
                call()
    assert count(w, "tags", w.client) == 0


# ---------------------------------------------------------------- review fixes (2026-11-24)
def test_field_keys_that_the_store_would_change_are_refused():
    for key in ("a_", "_a", "_", "a" * 101, "A", "a-b"):
        body = {"format": at.FORMAT, "version": 1, "fields": [{"key": key, "label": "A", "type": "text"}]}
        with pytest.raises(Invalid):
            at.validate(body)
    for key in ("a", "a_b", "a__b", "a" * 100, "9"):
        assert at.validate({"format": at.FORMAT, "version": 1,
                            "fields": [{"key": key, "label": "A", "type": "text"}]})["fields"][0]["key"] == key


def test_apply_with_an_edge_underscore_key_is_refused_not_a_crash(w):
    w.crm.create_field(w.owner, w.a, w.client, key="a", label="A", type="text")
    body = {"format": at.FORMAT, "version": 1, "fields": [{"key": "a_", "label": "A", "type": "text"}],
            "forms": [{"name": "Ask", "fields": [{"key": "email"}, {"key": "field:a_"}]}]}
    with pytest.raises(Invalid):
        at.apply(w.crm, w.owner, w.a, w.client, body)
    with pytest.raises(Invalid):
        at.preview(w.crm, w.owner, w.a, w.client, body)
    assert count(w, "custom_fields", w.client) == 1 and count(w, "forms", w.client) == 0


def test_plan_compares_field_keys_the_way_the_store_saves_them(w):
    w.crm.create_field(w.owner, w.a, w.client, key="a", label="A", type="text")
    body = at.validate({"format": at.FORMAT, "version": 1})
    body["fields"] = [{"key": "a_", "label": "A again", "type": "text", "choices": []}]   # as an older saved body might
    with closing(w.crm.store.connect()) as conn:
        plan = at._plan(conn, w.client, body)
    assert plan["skipped"]["fields"] == ["A again"] and plan["added"]["fields"] == []


@pytest.mark.parametrize("change", [
    lambda f: f["body"]["automations"][0].update(trigger=[]),
    lambda f: f["body"]["automations"][0].update(trigger={}),
    lambda f: f["body"]["automations"][0]["steps"].append({"type": {}}),
    lambda f: f["body"]["automations"][0]["steps"].append({"type": ["review"]}),
    lambda f: f["body"].update(forms=[{"name": "Ask", "fields": [{"key": ["email"]}]}]),
    lambda f: f["body"].update(forms=[{"name": "Ask", "fields": [{"key": {"a": 1}}]}]),
    lambda f: f["body"].update(fields=[{"key": "a", "label": "A", "type": []}]),
    lambda f: f["body"].update(pipelines=[{"name": "P", "stages": [{"name": "S", "kind": {}}]}]),
    lambda f: f["body"]["automations"][0].update(trigger="form", form=["x"]),
])
def test_odd_types_are_refused_not_a_crash(change):
    data = good_file()
    change(data)
    with pytest.raises(Invalid):
        at.read_file(json.dumps(data).encode())
    with pytest.raises(Invalid):
        at.validate(data["body"])


@pytest.mark.parametrize("error", [TypeError, ValueError, KeyError])
def test_any_crash_inside_validate_is_a_plain_refusal(monkeypatch, error):
    def boom(*args, **kwargs):
        raise error("boom")
    monkeypatch.setattr(at, "_steps", boom)
    with pytest.raises(Invalid):
        at.validate(good_file()["body"])


def test_saving_a_client_with_odd_live_data_keeps_the_rest_and_names_what_is_left_out(w):
    crm, o, a, c = w.crm, w.owner, w.a, w.client
    crm.create_tag(o, a, c, name="Leads <50mi")
    crm.create_tag(o, a, c, name="L" * 150)
    good = crm.create_tag(o, a, c, name="Good")
    crm.create_field(o, a, c, key="odd", label="Size > 5", type="text")
    crm.create_field(o, a, c, key="fine", label="Fine", type="text")
    forms.add_form(w.cap, o, a, c, name="Ask", fields=[{"key": "email", "label": "Email", "required": True}])
    workflows.add_workflow(crm, o, a, c, name="Tagger", trigger="list", steps=[{"type": "tag_add", "tag_id": good}])
    extra = workflows.add_workflow(crm, o, a, c, name="Extra keys", trigger="list", steps=[{"type": "review"}])
    with closing(crm.store.connect()) as conn:
        conn.execute("UPDATE workflows SET steps = ? WHERE id = ?",
                     (json.dumps([{"type": "review", "note": "old builder field"}]), extra))
    tid = at.save_from_client(crm, o, a, c, name="Odd one")
    body = at.get_saved(crm, o, a, tid)["body"]
    assert [t["name"] for t in body["tags"]] == ["Good"]
    assert [f["key"] for f in body["fields"]] == ["fine"]
    assert [f["name"] for f in body["forms"]] == ["Ask"]
    assert [f["name"] for f in body["automations"]] == ["Tagger"]
    notes = " ".join(at.capture_notes(crm, o, a, c))
    for left_out in ("Leads <50mi", "L" * 40, "Size > 5", "Extra keys"):
        assert left_out in notes, left_out
    assert "Good" not in notes and "Tagger" not in notes


def test_a_form_asking_for_a_left_out_field_keeps_its_other_fields(w):
    crm, o, a, c = w.crm, w.owner, w.a, w.client
    odd = crm.create_field(o, a, c, key="odd", label="Size > 5", type="text")
    forms.add_form(w.cap, o, a, c, name="Ask", fields=[{"key": "email", "label": "Email", "required": True},
                                                       {"key": f"field:{odd}", "label": "Size"}])
    body = at.capture(crm, o, a, c)
    assert body["fields"] == [] and [x["key"] for x in body["forms"][0]["fields"]] == ["email"]


def near_limit_body():
    """A body just under 256 KB with many small items, so indenting the file would add far more than 8 KB."""
    flows = [{"name": f"Wait {i}", "trigger": "list", "steps": [{"type": "wait", "amount": 1, "unit": "days"}] * 20}
             for i in range(49)]
    body = {"format": at.FORMAT, "version": 1, "tags": [{"name": f"Tag {i}", "color": ""} for i in range(200)],
            "automations": flows + [{"name": "Big", "trigger": "list", "steps": []}]}
    body["automations"][-1]["steps"].append({"type": "email", "subject": "S", "body": "x"})
    while (left := at.MAX_BYTES - len(json.dumps(at.validate(body)).encode()) - 200) > 0:
        body["automations"][-1]["steps"].append({"type": "email", "subject": "S", "body": "x" * min(left, 19000)})
    return at.validate(body)


def test_a_near_limit_template_downloads_and_uploads_again():
    body = near_limit_body()
    assert at.MAX_BYTES - 1000 < len(json.dumps(body).encode()) <= at.MAX_BYTES
    data = at.to_file("N" * 80, "é" * 300, body)
    assert at.read_file(data) == ("N" * 80, "é" * 300, body)

"""Connect other apps (2026-11-24, easier automations part E): an automation another app starts through its secret
address, the "Send to another app" step queued in crm.db and sent by the messaging worker, signed, with 3 tries.
Fakes only: a fake resolver and a fake opener stand in for DNS and HTTPS; nothing here touches the network."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import socket
import sqlite3
from contextlib import closing

import pytest
from messaging_support import World
from test_agency_web import AgencyEnv, text

from gambit.automations import describe, engine, hooks, workflows
from gambit.crm import store as store_mod
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.store import TABLES, CrmStore

SECRET = {"GAMBIT_WEBHOOK_SIGNING_SECRET": "test-signing-secret", "GAMBIT_AUTOMATION_SEND_TO_APP": "on"}
PUBLIC = ["93.184.216.34"]


@pytest.fixture(autouse=True)
def send_to_app_on(monkeypatch):
    """2026-11-24 review fix: "Send to another app" is off unless GAMBIT_AUTOMATION_SEND_TO_APP=on (owner decision
    pending); these tests turn it on, the gate's own tests turn it off."""
    monkeypatch.setenv("GAMBIT_AUTOMATION_SEND_TO_APP", "on")


# ---------------------------------------------------------------- crm.db v8
def test_new_file_is_v8_with_the_hook_tables(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION == 21
    assert {"workflow_hooks", "webhook_deliveries"} <= names <= set(TABLES) | {"sqlite_sequence"}


def test_v7_file_moves_to_v8_and_keeps_its_rows(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:   # make it a version 7 file again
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
        conn.execute("DROP TABLE account_templates")   # 2026-11-24: and the v9 table
        conn.execute("DROP TABLE webhook_deliveries")
        conn.execute("DROP TABLE workflow_hooks")
        conn.execute("PRAGMA user_version = 7")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('A', 'agency', 'now')")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"workflow_hooks", "webhook_deliveries"} <= names
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "A"


# ---------------------------------------------------------------- the "Send to another app" address check
@pytest.mark.parametrize("url", [
    "http://hooks.example.com/x", "https://localhost/x", "https://LOCALHOST./x", "https://10.0.0.5/x",
    "https://127.0.0.1/x", "https://169.254.169.254/latest", "https://[::1]/x", "https://192.168.1.2/x",
    "https://user:pass@hooks.example.com/x", "https://user@hooks.example.com/x", "ftp://hooks.example.com/x",
    "https://", "", "https://hooks.example.com/" + "x" * 500, "https://hooks.example.com/a b",
    "https://foo.localhost/x", "https://hooks.example.com:99999/x",
    "https://hooks.example.com:8443/x", "https://hooks.example.com:80/x", "https://[64:ff9b::a00:1]/x",
    "https://[64:ff9b:1::1]/x",
])
def test_app_addresses_that_are_refused(url):
    with pytest.raises(Invalid):
        hooks.check_app_url(url)


def test_app_address_that_is_fine():
    assert hooks.check_app_url("  https://hooks.example.com/webhook/abc?x=1  ") == "https://hooks.example.com/webhook/abc?x=1"
    assert hooks.check_app_url("https://hooks.example.com:443/x") == "https://hooks.example.com:443/x"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")
    world.ready_email()
    return world


def test_send_to_app_step_is_checked_when_saved(w):
    with pytest.raises(Invalid):
        workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="App", trigger="list",
                               steps=[{"type": "send_to_app", "url": "https://10.1.2.3/hook"}])
    with pytest.raises(Invalid):
        workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="App", trigger="list",
                               steps=[{"type": "send_to_app", "url": ""}])
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="App", trigger="list",
                                steps=[{"type": "send_to_app", "url": "https://hooks.example.com/in", "extra": 1}])
    assert workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["steps"] == [
        {"type": "send_to_app", "url": "https://hooks.example.com/in"}]


def test_starter_step_for_send_to_app_needs_an_address():
    with pytest.raises(Invalid):
        workflows.starter_step("send_to_app")
    assert workflows.starter_step("send_to_app", url="https://hooks.example.com/in") == {
        "type": "send_to_app", "url": "https://hooks.example.com/in"}


# ---------------------------------------------------------------- the engine only queues
def no_network(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("the network was touched")
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def app_flow(w, url="https://hooks.example.com/in"):
    return workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="To my app", trigger="list",
                                  steps=[{"type": "send_to_app", "url": url}])


def test_engine_queues_a_delivery_and_never_calls_the_network(w, monkeypatch):
    no_network(monkeypatch)
    ann = w.contact(first_name="Ann", last_name="Lee", email="ann@x.example", phone="559-555-0101")
    wf = app_flow(w)
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann])
    engine.run_due(w.msg)
    rows = w.rows("SELECT * FROM webhook_deliveries")
    assert len(rows) == 1
    row = rows[0]
    assert (row["status"], row["tries"], row["url"], row["workflow_id"], row["client_id"], row["agency_id"]) == (
        "queued", 0, "https://hooks.example.com/in", wf, w.client, w.a)
    payload = json.loads(row["payload"])
    run = w.rows("SELECT id, status FROM workflow_runs")[0]
    assert run["status"] == "done" and row["run_id"] == run["id"]
    assert payload["event"] == "automation.step" and payload["automation"] == "To my app"
    assert payload["client"] == "Valley Plumbing" and payload["run_id"] == run["id"]
    assert payload["contact"] == {"first_name": "Ann", "last_name": "Lee", "email": "ann@x.example",
                                  "phone": "+15595550101"}


# ---------------------------------------------------------------- sending
class FakeOpener:
    def __init__(self, *statuses):
        self.statuses, self.calls = list(statuses), []

    def __call__(self, url, ip, body, headers, timeout):
        self.calls.append({"url": url, "ip": ip, "body": body, "headers": headers, "timeout": timeout})
        status = self.statuses.pop(0) if self.statuses else 200
        if isinstance(status, Exception):
            raise status
        return status


def resolver(answers):
    seen = []

    def resolve(host, port):
        seen.append((host, port))
        return list(answers)
    resolve.seen = seen
    return resolve


def queued(w, url="https://hooks.example.com/in"):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    wf = app_flow(w, url)
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann])
    engine.run_due(w.msg)
    return wf


def deliveries(w):
    return w.rows("SELECT * FROM webhook_deliveries ORDER BY id")


def test_deliver_due_signs_the_body_and_sends_to_the_checked_address(w, monkeypatch):
    no_network(monkeypatch)
    wf = queued(w)
    opener, resolve = FakeOpener(200), resolver(PUBLIC)
    assert hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=resolve, environ=SECRET) == 1
    call = opener.calls[0]
    assert call["url"] == "https://hooks.example.com/in" and call["ip"] == PUBLIC[0] and call["timeout"] == 10
    assert resolve.seen == [("hooks.example.com", 443)]
    key = hooks.signing_key(wf, SECRET)
    expected = "sha256=" + hmac.new(key.encode(), call["body"], hashlib.sha256).hexdigest()
    assert call["headers"]["X-Solwise-Signature"] == expected
    assert call["headers"]["Content-Type"] == "application/json"
    sent = json.loads(call["body"])
    assert sent["event"] == "automation.step" and sent["contact"]["email"] == "ann@x.example"
    assert sent["delivery_id"] == deliveries(w)[0]["id"] and sent["sent_at"]
    row = deliveries(w)[0]
    assert (row["status"], row["tries"], row["sent_at"] != "") == ("sent", 1, True)
    assert hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=resolve, environ=SECRET) == 0


def test_signing_keys_differ_per_automation_and_fall_back_to_the_integrations_key():
    assert hooks.signing_key(1, SECRET) != hooks.signing_key(2, SECRET)
    fallback = {"GAMBIT_INTEGRATIONS_KEY": "some-fernet-key"}
    assert hooks.signing_key(1, fallback) and hooks.signing_key(1, fallback) != hooks.signing_key(1, SECRET)
    assert hooks.signing_key(1, {}) is None


def test_three_tries_with_waits_then_failed(w):
    queued(w)
    opener, resolve = FakeOpener(500, OSError("boom"), 503), resolver(PUBLIC)
    hooks.deliver_due(w.crm, opener=opener, now="2026-11-27T18:00:00", resolver=resolve, environ=SECRET)
    row = deliveries(w)[0]
    assert (row["status"], row["tries"], row["next_at"]) == ("queued", 1, "2026-11-27T18:01:00")
    assert row["last_error"] and len(row["last_error"]) <= 120
    hooks.deliver_due(w.crm, opener=opener, now="2026-11-27T18:00:30", resolver=resolve, environ=SECRET)
    assert len(opener.calls) == 1   # not due yet
    hooks.deliver_due(w.crm, opener=opener, now="2026-11-27T18:01:00", resolver=resolve, environ=SECRET)
    row = deliveries(w)[0]
    assert (row["status"], row["tries"], row["next_at"]) == ("queued", 2, "2026-11-27T18:11:00")
    hooks.deliver_due(w.crm, opener=opener, now="2026-11-27T18:11:00", resolver=resolve, environ=SECRET)
    row = deliveries(w)[0]
    assert (row["status"], row["tries"]) == ("failed", 3) and len(opener.calls) == 3
    hooks.deliver_due(w.crm, opener=opener, now="2026-11-28T18:00:00", resolver=resolve, environ=SECRET)
    assert len(opener.calls) == 3


@pytest.mark.parametrize("answers", [["10.0.0.5"], ["127.0.0.1"], ["169.254.169.254"], ["93.184.216.34", "192.168.0.9"],
                                     ["::1"], ["::ffff:10.0.0.1"], ["0.0.0.0"], [], ["64:ff9b::7f00:1"],
                                     ["64:ff9b:1::5"], ["2002:a00:1::1"]])
def test_a_host_resolving_to_a_private_address_is_refused(w, answers):
    queued(w)
    opener = FakeOpener()
    hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=resolver(answers), environ=SECRET)
    row = deliveries(w)[0]
    assert opener.calls == [] and row["status"] == "failed" and "address" in row["last_error"]


def test_a_redirect_is_never_followed(w):
    queued(w)
    opener = FakeOpener(302)
    hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=resolver(PUBLIC), environ=SECRET)
    row = deliveries(w)[0]
    assert len(opener.calls) == 1 and row["status"] == "queued" and "redirect" in row["last_error"]


def test_no_signing_secret_or_demo_mode_sends_nothing(w):
    queued(w)
    opener = FakeOpener()
    hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=resolver(PUBLIC),
                      environ={"GAMBIT_AUTOMATION_SEND_TO_APP": "on"})
    assert opener.calls == [] and deliveries(w)[0]["status"] == "failed"
    queued_again = w.contact(first_name="Bo", email="bo@x.example")
    wf = w.rows("SELECT id FROM workflows")[0]["id"]
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[queued_again])
    engine.run_due(w.msg)
    hooks.deliver_due(w.crm, opener=None, now=w.clock(), resolver=resolver(PUBLIC), environ=SECRET)
    row = deliveries(w)[1]
    assert row["status"] == "failed" and "demo" in row["last_error"]


def test_a_suspended_agencys_deliveries_wait(w):
    queued(w)
    w.crm.suspend_agency(w.a)
    opener = FakeOpener()
    hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=resolver(PUBLIC), environ=SECRET)
    assert opener.calls == [] and deliveries(w)[0]["status"] == "queued"


def test_the_messaging_worker_sends_app_deliveries(w, monkeypatch):
    from cryptography.fernet import Fernet

    from gambit.messaging.config import MessagingConfig
    from gambit.messaging.runtime import MessagingRuntime
    no_network(monkeypatch)
    monkeypatch.setenv("GAMBIT_WEBHOOK_SIGNING_SECRET", "s")
    rt = MessagingRuntime(MessagingConfig("demo", "reply.x", None, Fernet.generate_key().decode(), None), w.crm,
                          start_worker=False)
    assert rt.app_opener is None   # demo: nothing leaves this computer
    rt.app_opener, rt.app_resolver = FakeOpener(200), resolver(PUBLIC)
    queued(w)
    rt.worker.tick()
    assert len(rt.app_opener.calls) == 1 and deliveries(w)[0]["status"] == "sent"


# ---------------------------------------------------------------- the secret address (service)
def hook_flow(w, *, active=True):
    tag = w.crm.create_tag(w.owner, w.a, w.client, name="From app")
    return workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="From my app", trigger="webhook", active=active,
                                  steps=[{"type": "tag_add", "tag_id": tag}])


def test_address_is_stored_as_a_hash_and_a_new_one_replaces_the_old(w):
    wf = hook_flow(w)
    token = hooks.new_address(w.crm, w.owner, w.a, w.client, wf)
    assert len(token) >= 40
    rows = w.rows("SELECT * FROM workflow_hooks")
    assert rows[0]["token_hash"] == hashlib.sha256(token.encode()).hexdigest() and rows[0]["workflow_id"] == wf
    with closing(w.crm.store.connect()) as conn:
        dump = "\n".join(conn.iterdump())
    assert token not in dump
    again = hooks.new_address(w.crm, w.owner, w.a, w.client, wf)
    assert again != token and len(w.rows("SELECT * FROM workflow_hooks")) == 1
    with pytest.raises(NotFound):
        hooks.receive(w.crm, token, {"email": "a@x.example"})
    assert hooks.receive(w.crm, again, {"email": "a@x.example"}) is True


def test_staff_cannot_make_an_address_and_only_webhook_automations_have_one(w):
    wf = hook_flow(w)
    with pytest.raises(Forbidden):
        hooks.new_address(w.crm, w.staff(), w.a, w.client, wf)
    with pytest.raises(NotFound):
        hooks.new_address(w.crm, w.owner_b, w.b, w.client, wf)
    other = app_flow(w)
    with pytest.raises(Invalid):
        hooks.new_address(w.crm, w.owner, w.a, w.client, other)


def test_receive_finds_or_makes_the_contact_and_starts_the_run(w):
    wf = hook_flow(w)
    token = hooks.new_address(w.crm, w.owner, w.a, w.client, wf)
    ann = w.contact(first_name="Ann", email="ann@x.example")
    assert hooks.receive(w.crm, token, {"email": "ANN@x.example", "first_name": "Someone"}) is True
    assert hooks.receive(w.crm, token, {"phone": "559-555-0199", "first_name": "Zed", "last_name": "Ray"}) is True
    contacts = w.rows("SELECT id, first_name, last_name, phone, source FROM contacts ORDER BY id")
    assert len(contacts) == 2 and contacts[0]["id"] == ann and contacts[0]["first_name"] == "Ann"
    assert contacts[1]["first_name"] == "Zed" and contacts[1]["last_name"] == "Ray" and contacts[1]["source"] == "webhook"
    assert w.rows("SELECT * FROM consents") == []   # consent stays unknown
    runs = w.rows("SELECT workflow_id, contact_id FROM workflow_runs ORDER BY id")
    assert runs == [{"workflow_id": wf, "contact_id": ann}, {"workflow_id": wf, "contact_id": contacts[1]["id"]}]
    assert w.rows("SELECT last_used_at FROM workflow_hooks")[0]["last_used_at"]
    other = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Other", trigger="webhook",
                                   steps=[{"type": "stop_if_booked"}])
    hooks.receive(w.crm, token, {"email": "new@x.example"})
    assert not w.rows("SELECT 1 FROM workflow_runs WHERE workflow_id = ?", other)   # only this automation starts


def test_receive_refuses_what_it_should(w):
    wf = hook_flow(w)
    token = hooks.new_address(w.crm, w.owner, w.a, w.client, wf)
    with pytest.raises(Invalid):
        hooks.receive(w.crm, token, {"first_name": "Ann"})
    with pytest.raises(Invalid):
        hooks.receive(w.crm, token, {"email": "not an email"})
    with pytest.raises(NotFound):
        hooks.receive(w.crm, "nope", {"email": "a@x.example"})
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, active=False)
    with pytest.raises(NotFound):
        hooks.receive(w.crm, token, {"email": "a@x.example"})
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, active=True, trigger="list")
    with pytest.raises(NotFound):
        hooks.receive(w.crm, token, {"email": "a@x.example"})
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, trigger="webhook")
    w.crm.suspend_agency(w.a)
    with pytest.raises(NotFound):
        hooks.receive(w.crm, token, {"email": "a@x.example"})
    assert w.rows("SELECT * FROM contacts") == []


# ---------------------------------------------------------------- Sol knows the new kinds
def test_sol_schema_and_rules_know_send_to_app_and_the_webhook_trigger():
    step = describe.schema()["properties"]["steps"]["items"]
    assert step["properties"]["url"] == {"type": "string"}
    prompt = describe.system_prompt()
    assert "send_to_app" in prompt and "webhook" in prompt and '"url"' in prompt
    built = describe._shape({"name": "To n8n", "trigger": "webhook", "steps": [
        {"type": "send_to_app", "url": "https://n8n.example.com/webhook/1", "body": "ignored"}]})
    assert built["steps"] == [{"type": "send_to_app", "url": "https://n8n.example.com/webhook/1"}]


# ---------------------------------------------------------------- pages and the public address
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


def visible(html):
    body = html.split("<main", 1)[-1].split("</main>", 1)[0]
    body = re.sub(r"<(script|style|code)[^>]*>.*?</\1>", " ", body, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))


def web_hook_flow(env, world, active=True):
    _client, agency, actor, c = world
    crm = env.app.config["CAPTURE"].crm
    tag = env.svc.create_tag(actor, agency, c, name="From app")
    return workflows.add_workflow(crm, actor, agency, c, name="From my app", trigger="webhook", active=active,
                                  steps=[{"type": "tag_add", "tag_id": tag}])


def test_page_makes_an_address_and_shows_it_once(env, world):
    client, _agency, _actor, c = world
    wf = web_hook_flow(env, world)
    url = f"/agency/c/{c}/automations/{wf}"
    page = text(client.get(url))
    assert "Make a new address" in page and "Another app sends it" in page
    for dash in ("–", "—", " - "):
        assert dash not in visible(page), dash
    got = post(env, client, url, op="hook")
    assert got.status_code == 302
    shown = text(client.get(url))
    found = re.search(r"https?://[^\s<\"]+/hooks/automation/([A-Za-z0-9_\-]+)", shown)
    assert found, "the full address is shown"
    token = found.group(1)
    stored = env.svc.store.connect().execute("SELECT token_hash FROM workflow_hooks").fetchone()[0]
    assert stored == hashlib.sha256(token.encode()).hexdigest()
    assert "first_name" in shown and "email" in shown
    assert token not in text(client.get(url))   # once only


def test_public_address_starts_the_run(env, world):
    client, _agency, _actor, c = world
    wf = web_hook_flow(env, world)
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="hook")
    token = re.search(r"/hooks/automation/([A-Za-z0-9_\-]+)", text(client.get(f"/agency/c/{c}/automations/{wf}"))).group(1)
    app = env.app.test_client()
    got = app.post(f"/hooks/automation/{token}", json={"email": "zed@x.example", "first_name": "Zed"})
    assert got.status_code == 200 and got.get_json() == {"ok": True}
    assert got.headers["Cache-Control"] == "no-store"
    got = app.post(f"/hooks/automation/{token}", data={"phone": "559-555-0101", "last_name": "Ray"})
    assert got.status_code == 200
    conn = env.svc.store.connect()
    assert conn.execute("SELECT COUNT(*) FROM workflow_runs WHERE workflow_id = ?", (wf,)).fetchone()[0] == 2
    assert conn.execute("SELECT source FROM contacts WHERE email = 'zed@x.example'").fetchone()[0] == "webhook"


def test_public_address_refusals(env, world):
    client, agency, _actor, c = world
    wf = web_hook_flow(env, world)
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="hook")
    token = re.search(r"/hooks/automation/([A-Za-z0-9_\-]+)", text(client.get(f"/agency/c/{c}/automations/{wf}"))).group(1)
    app = env.app.test_client()
    assert app.post("/hooks/automation/not-a-real-token", json={"email": "a@x.example"}).status_code == 404
    assert app.post(f"/hooks/automation/{token}", json={"first_name": "Ann"}).status_code == 400
    assert app.post(f"/hooks/automation/{token}", data=b"x" * (21 * 1024),
                    content_type="application/json").status_code == 413
    assert app.get(f"/hooks/automation/{token}").status_code == 405
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="toggle")   # off
    assert app.post(f"/hooks/automation/{token}", json={"email": "a@x.example"}).status_code == 404


def test_public_address_is_rate_limited(env, world):
    client, _agency, _actor, c = world
    wf = web_hook_flow(env, world)
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="hook")
    token = re.search(r"/hooks/automation/([A-Za-z0-9_\-]+)", text(client.get(f"/agency/c/{c}/automations/{wf}"))).group(1)
    app = env.app.test_client()
    codes = [app.post(f"/hooks/automation/{token}", json={"first_name": "x"}).status_code for _ in range(61)]
    assert codes[:60] == [400] * 60 and codes[60] == 429


def test_staff_cannot_make_hook_addresses(env, world):
    _client, agency, _actor, c = world
    wf = web_hook_flow(env, world)
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert post(env, staff, f"/agency/c/{c}/automations/{wf}", op="hook").status_code == 404
    assert env.svc.store.connect().execute("SELECT COUNT(*) FROM workflow_hooks").fetchone()[0] == 0


def test_builder_adds_and_edits_a_send_to_app_step(env, world):
    client, agency, actor, c = world
    crm = env.app.config["CAPTURE"].crm
    wf = workflows.add_workflow(crm, actor, agency, c, name="Out", trigger="list", active=False,
                                steps=[{"type": "text", "body": "A"}])
    url = f"/agency/c/{c}/automations/{wf}"
    page = text(client.get(url))
    assert "Send to another app" in page
    post(env, client, url, op="add_step", step_type="send_to_app", step_url="")
    assert "address" in text(client.get(url)).lower() and len(workflows.get_workflow(crm, actor, agency, c, wf)["steps"]) == 1
    post(env, client, url, op="add_step", step_type="send_to_app", step_url="https://hooks.example.com/a")
    assert workflows.get_workflow(crm, actor, agency, c, wf)["steps"][1] == {"type": "send_to_app",
                                                                            "url": "https://hooks.example.com/a"}
    page = text(client.get(url))
    assert "https://hooks.example.com/a" in page and "X-Solwise-Signature" in page
    for dash in ("–", "—", " - "):
        assert dash not in visible(page), dash
    post(env, client, url, op="save", do="save", step_1_url="https://127.0.0.1/x")
    assert workflows.get_workflow(crm, actor, agency, c, wf)["steps"][1]["url"] == "https://hooks.example.com/a"
    post(env, client, url, op="save", do="save", step_1_url="https://hooks.example.com/b")
    assert workflows.get_workflow(crm, actor, agency, c, wf)["steps"][1]["url"] == "https://hooks.example.com/b"


# ---------------------------------------------------------------- review fixes (2026-11-24): the worker never stalls
class FakeClock:
    """A monotonic clock the fake opener moves forward."""
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_a_tick_stops_sending_when_its_time_budget_is_spent(w):
    wf = app_flow(w)
    for name in ("Ann", "Bo", "Cy"):
        contact = w.contact(first_name=name, email=f"{name.lower()}@x.example")
        workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[contact])
    engine.run_due(w.msg)
    clock, seen = FakeClock(), []

    def slow(url, ip, body, headers, timeout):
        seen.append(timeout)
        clock.t += 8   # each post takes 8 seconds
        return 200
    assert hooks.deliver_due(w.crm, opener=slow, now=w.clock(), resolver=resolver(PUBLIC), environ=SECRET,
                             clock=clock, budget=15) == 2
    assert seen == [10, 7]   # the second post gets only what is left of the 15 seconds
    assert [r["status"] for r in deliveries(w)] == ["sent", "sent", "queued"]
    assert deliveries(w)[2]["tries"] == 0


def test_an_app_that_never_answers_cannot_hold_the_worker(w, monkeypatch):
    import threading
    import time
    queued(w)
    monkeypatch.setattr(hooks, "TIMEOUT", 0.2)
    release = threading.Event()

    def hangs(url, ip, body, headers, timeout):
        release.wait(5)
        return 200
    started = time.monotonic()
    try:
        hooks.deliver_due(w.crm, opener=hangs, now=w.clock(), resolver=resolver(PUBLIC), environ=SECRET)
    finally:
        release.set()
    assert time.monotonic() - started < 2
    row = deliveries(w)[0]
    assert (row["status"], row["tries"]) == ("queued", 1) and "in time" in row["last_error"]


def test_a_lookup_that_never_answers_cannot_hold_the_worker(w, monkeypatch):
    import threading
    import time
    queued(w)
    monkeypatch.setattr(hooks, "RESOLVE_TIMEOUT", 0.2)
    release = threading.Event()

    def stuck(host, port):
        release.wait(5)
        return PUBLIC
    opener = FakeOpener()
    started = time.monotonic()
    try:
        hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=stuck, environ=SECRET)
    finally:
        release.set()
    assert time.monotonic() - started < 2 and opener.calls == []
    row = deliveries(w)[0]
    assert (row["status"], row["tries"]) == ("queued", 1) and "looked up" in row["last_error"]


def test_a_row_is_claimed_before_sending_so_a_second_worker_skips_it(w):
    queued(w)
    inner = FakeOpener(200)
    outer_calls = []

    def outer(url, ip, body, headers, timeout):   # a second worker runs while the first is still posting
        outer_calls.append(url)
        assert hooks.deliver_due(w.crm, opener=inner, now=w.clock(), resolver=resolver(PUBLIC), environ=SECRET) == 0
        return 200
    assert hooks.deliver_due(w.crm, opener=outer, now=w.clock(), resolver=resolver(PUBLIC), environ=SECRET) == 1
    assert len(outer_calls) == 1 and inner.calls == [] and deliveries(w)[0]["status"] == "sent"


def test_a_claim_left_by_a_worker_that_died_frees_after_a_few_minutes(w):
    queued(w)

    def dies(url, ip, body, headers, timeout):
        raise SystemExit("the worker process ended mid send")
    with pytest.raises(SystemExit):
        hooks.deliver_due(w.crm, opener=dies, now="2026-11-27T18:00:00", resolver=resolver(PUBLIC), environ=SECRET)
    opener = FakeOpener(200)
    assert hooks.deliver_due(w.crm, opener=opener, now="2026-11-27T18:04:00", resolver=resolver(PUBLIC),
                             environ=SECRET) == 0
    assert hooks.deliver_due(w.crm, opener=opener, now="2026-11-27T18:05:00", resolver=resolver(PUBLIC),
                             environ=SECRET) == 1
    assert deliveries(w)[0]["status"] == "sent" and len(opener.calls) == 1


class _Sock:
    def __init__(self):
        import threading
        self.closed = threading.Event()

    def shutdown(self, _how):
        self.closed.set()

    def close(self):
        self.closed.set()


class _Reply:
    status = 200

    def __init__(self, chunk=b"x" * 1024):
        self.chunk, self.read_bytes = chunk, 0

    def read(self, n):
        self.read_bytes += min(n, len(self.chunk))
        return self.chunk[:n]


class _Conn:
    """Stands in for the pinned HTTPS connection: no socket is opened."""
    made = []

    def __init__(self, host, port, ip, timeout, *, hang=False, reply=None):
        self.args, self.hang, self.reply = (host, port, ip, timeout), hang, reply or _Reply()
        self.sock = _Sock()
        _Conn.made.append(self)

    def request(self, method, target, body, headers):
        self.sent = (method, target, body, headers)

    def getresponse(self):
        if self.hang:   # a slow drip server: nothing until the socket is cut
            self.sock.closed.wait(5)
            raise OSError("connection cut")
        return self.reply

    def close(self):
        self.sock.closed.set()


def test_https_opener_has_a_hard_deadline_and_reads_a_small_capped_reply(monkeypatch):
    import time
    no_network(monkeypatch)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        hooks.https_opener("https://hooks.example.com/in?x=1", PUBLIC[0], b"{}", {}, 0.2,
                           connection_factory=lambda *a: _Conn(*a, hang=True))
    assert time.monotonic() - started < 2
    reply = _Reply()
    got = hooks.https_opener("https://hooks.example.com/in?x=1", PUBLIC[0], b"{}", {"A": "b"}, 5,
                             connection_factory=lambda *a: _Conn(*a, reply=reply))
    conn = _Conn.made[-1]
    assert got == 200 and conn.args == ("hooks.example.com", 443, PUBLIC[0], 5)
    assert conn.sent == ("POST", "/in?x=1", b"{}", {"A": "b"})
    assert 0 < reply.read_bytes <= hooks.MAX_REPLY


# ---------------------------------------------------------------- "Send to another app" is off unless switched on
def test_send_to_app_off_is_not_offered_and_is_refused(w, monkeypatch):
    monkeypatch.delenv("GAMBIT_AUTOMATION_SEND_TO_APP")
    assert "send_to_app" not in workflows.offered_steps() and "send_to_app" in workflows.STEPS
    with pytest.raises(Invalid) as refused:
        app_flow(w)
    assert "turned off" in str(refused.value)
    step = describe.schema()["properties"]["steps"]["items"]
    assert "send_to_app" not in step["properties"]["type"]["enum"] and "url" not in step["properties"]
    assert "send_to_app" not in describe.system_prompt()
    assert "webhook" in describe.schema()["properties"]["trigger"]["enum"]   # bringing data in stays available
    hook_flow(w)
    monkeypatch.setenv("GAMBIT_AUTOMATION_SEND_TO_APP", "on")
    assert "send_to_app" in workflows.offered_steps()


def test_send_to_app_off_sends_nothing_and_rows_wait_with_a_note(w, monkeypatch):
    queued(w)
    monkeypatch.delenv("GAMBIT_AUTOMATION_SEND_TO_APP")
    opener = FakeOpener()
    off = {"GAMBIT_WEBHOOK_SIGNING_SECRET": "s"}
    assert hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=resolver(PUBLIC), environ=off) == 0
    row = deliveries(w)[0]
    assert opener.calls == [] and (row["status"], row["tries"]) == ("queued", 0) and "turned off" in row["last_error"]
    assert hooks.deliver_due(w.crm, opener=opener, now=w.clock(), resolver=resolver(PUBLIC), environ=SECRET) == 1
    assert deliveries(w)[0]["status"] == "sent"


def test_builder_does_not_offer_send_to_app_when_off(env, world, monkeypatch):
    monkeypatch.delenv("GAMBIT_AUTOMATION_SEND_TO_APP")
    client, agency, actor, c = world
    crm = env.app.config["CAPTURE"].crm
    wf = workflows.add_workflow(crm, actor, agency, c, name="Out", trigger="list", active=False,
                                steps=[{"type": "text", "body": "A"}])
    url = f"/agency/c/{c}/automations/{wf}"
    page = text(client.get(url))
    assert 'value="send_to_app"' not in page and "Address, for Send to another app" not in page
    assert "Another app sends it" in page   # the webhook trigger is still offered
    post(env, client, url, op="add_step", step_type="send_to_app", step_url="https://hooks.example.com/a")
    assert "turned off" in text(client.get(url))
    assert len(workflows.get_workflow(crm, actor, agency, c, wf)["steps"]) == 1


# ---------------------------------------------------------------- the public address: per address limit, bounded memory
def test_public_address_is_limited_per_address_before_the_token_lookup(env, world):
    app = env.app.test_client()
    codes = [app.post(f"/hooks/automation/random-{i}", json={"email": "a@x.example"}).status_code for i in range(121)]
    assert codes[:120] == [404] * 120 and codes[120] == 429


def test_limits_forget_stale_keys():
    from gambit.web.capture_routes import Limits
    clock = FakeClock()
    limits = Limits(2, 60, clock=clock, max_keys=10)
    for i in range(10):
        assert limits.allow(f"k{i}")
    clock.t = 61
    assert limits.allow("fresh")
    assert set(limits._seen) == {"fresh"}   # every key older than the window is gone
    for i in range(50):   # even fresh keys never grow without bound
        limits.allow(f"n{i}")
    assert len(limits._seen) <= 20
    assert limits.allow("again") and limits.allow("again") and not limits.allow("again")   # the limit still holds


# ---------------------------------------------------------------- an old address never revives
def test_changing_the_trigger_away_from_webhook_deletes_the_address(w):
    wf = hook_flow(w)
    token = hooks.new_address(w.crm, w.owner, w.a, w.client, wf)
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, name="Renamed")   # other changes keep it
    assert len(w.rows("SELECT * FROM workflow_hooks")) == 1
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, trigger="webhook")   # still webhook: kept
    assert len(w.rows("SELECT * FROM workflow_hooks")) == 1
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, trigger="list")
    assert w.rows("SELECT * FROM workflow_hooks") == []
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, trigger="webhook")
    with pytest.raises(NotFound):
        hooks.receive(w.crm, token, {"email": "a@x.example"})


# ---------------------------------------------------------------- the address shown uses the public address when set
def test_new_address_uses_the_public_address_when_set(env, world):
    client, _agency, _actor, c = world
    wf = web_hook_flow(env, world)
    env.app.config["PUBLIC_URL_FOR_LINKS"] = "https://solwise.example"
    post(env, client, f"/agency/c/{c}/automations/{wf}", op="hook")
    shown = text(client.get(f"/agency/c/{c}/automations/{wf}"))
    assert re.search(r"https://solwise\.example/hooks/automation/[A-Za-z0-9_\-]+", shown)

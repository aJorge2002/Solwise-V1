"""Phase 2 fixes on the capture, results, automation and money pages (2026-11-23): the Google connect link is not
frameable and says plainly when it is not available, website chat needs a fresh page before it creates a contact and
its polling only reads, a failing form automation never turns a saved form into an error, booking pages name the time
zone, staff run (not edit) list automations and cannot email the report, pay pages are rate limited and reuse one
checkout, and a deleted contact's AI calls are listed for deleting in Retell."""

from __future__ import annotations

import json
import logging
import re

import pytest
from test_agency_web import AgencyEnv, text
from test_results import KEY, NUMBER, RETELL, event, signed

import gambit.web.capture_routes as capture_routes
from gambit.automations import workflows
from gambit.capture import chat, forms
from gambit.messaging import numbers
from gambit.money import billing
from gambit.results import retell

HOURS = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}


@pytest.fixture
def env(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setattr(capture_routes, "MIN_SECONDS", 0)   # tests post straight away
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    cap = env.app.config["CAPTURE"]
    pat = cap.add_person(actor, agency, c, name="Pat Plumber", email="pat@valley.example", hours=HOURS)
    cap.add_type(actor, agency, c, name="Free estimate", minutes=60, notice_minutes=0, people=[pat])
    return client, agency, actor, c, cap, pat


def staff_member(env, agency):
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    return staff


def token_from(page):
    return re.search(r'name="t" value="([^"]+)"', page).group(1)


def count(env, sql):
    return env.svc.store.connect().execute(sql).fetchone()[0]


# ---------------------------------------------------------------- gap 3: a person's Google connect link
class RealLikeGoogle:
    fake = False

    def auth_url(self, redirect_uri, state, challenge):
        return "https://accounts.google.com/o/oauth2/v2/auth?state=" + state

    def exchange(self, code, redirect_uri, verifier):
        return {"access": "a", "refresh": "r", "expires_at": 9_999_999_999}, "pat@gmail.example"


def test_connect_page_cannot_be_framed(env, world):
    _client, agency, actor, c, cap, pat = world
    token = cap.person_token(actor, agency, c, pat)
    response = env.app.test_client().get(f"/connect/{token}")
    assert response.status_code == 200
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_connect_without_google_or_key_says_not_available(env, world):
    _client, agency, actor, c, cap, pat = world
    token = cap.person_token(actor, agency, c, pat)
    visitor = env.app.test_client()
    cap.google, cap.sealer = RealLikeGoogle(), None   # Google set up, but no key to keep its tokens safe
    page = visitor.get(f"/connect/{token}")
    assert page.status_code == 200 and "not available" in text(page)
    pressed = visitor.post(f"/connect/{token}")
    assert pressed.status_code == 200 and "not available" in text(pressed)
    with visitor.session_transaction() as sess:   # a sign in that was already under way when the key went
        sess["cap_connect"] = {"state": "s1", "verifier": "v", "token": token}
    back = visitor.get("/connect/google/callback?state=s1&code=abc")
    assert back.status_code == 200 and "not available" in text(back)
    cap.google = None
    assert "not available" in text(visitor.get(f"/connect/{token}"))
    assert visitor.post(f"/connect/{token}").status_code == 200


# ---------------------------------------------------------------- gap 4: website chat
def test_chat_needs_the_page_time_token_before_a_contact_is_made(env, world):
    _client, agency, actor, c, cap, _pat = world
    chat.set_chat(cap, actor, agency, c, on=True, greeting="Hi!")
    visitor = env.app.test_client()
    page = text(visitor.get("/w/valley-plumbing"))
    stamp = re.search(r'data-t="([^"]+)"', page).group(1)
    before = count(env, "SELECT COUNT(*) FROM contacts")
    refused = visitor.post("/w/valley-plumbing/send", json={"body": "Hello?"})
    assert refused.status_code == 400 and count(env, "SELECT COUNT(*) FROM contacts") == before
    assert visitor.post("/w/valley-plumbing/send", json={"body": "Hello?", "t": "1.forged"}).status_code == 400
    ok = visitor.post("/w/valley-plumbing/send", json={"body": "Hello?", "t": stamp})
    assert ok.status_code == 200 and count(env, "SELECT COUNT(*) FROM contacts") == before + 1
    again = visitor.post("/w/valley-plumbing/send", json={"body": "Anyone there?", "token": ok.get_json()["token"]})
    assert again.status_code == 200 and count(env, "SELECT COUNT(*) FROM contacts") == before + 1


def test_chat_poll_only_reads_and_the_window_still_counts_as_open(env, world, monkeypatch):
    _client, agency, actor, c, cap, _pat = world
    chat.set_chat(cap, actor, agency, c, on=True, greeting="")
    token, _message = chat.visitor_send(cap, "valley-plumbing", None, "Hi", may_start=True)
    conv = count(env, "SELECT id FROM conversations")
    with cap.crm.transaction() as conn:   # the window was last seen long ago
        conn.execute("UPDATE chat_sessions SET last_seen = '2020-01-01T00:00:00'")
    assert not chat.is_open(cap, conv)

    def no_writes():
        raise AssertionError("poll must not take a write lock")
    monkeypatch.setattr(cap.crm, "transaction", no_writes)
    got = chat.poll(cap, "valley-plumbing", token, after=0)
    assert [m["body"] for m in got] == ["Hi"]
    monkeypatch.undo()
    assert chat.is_open(cap, conv)


# ---------------------------------------------------------------- gap 5: a failing form automation
def test_failing_form_automation_still_shows_success_and_logs_no_personal_data(env, world, monkeypatch, caplog):
    _client, agency, actor, c, cap, _pat = world
    forms.add_form(cap, actor, agency, c, name="Quote request", fields=[
        {"key": "name", "label": "Name", "required": True}, {"key": "email", "label": "Email", "required": True}])

    def boom(_cap, _submission):
        raise RuntimeError("ann@x.example broke it")
    monkeypatch.setattr(forms, "SUBMIT_HOOKS", [boom])
    visitor = env.app.test_client()
    page = text(visitor.get("/f/valley-plumbing/quote-request"))
    with caplog.at_level(logging.WARNING):
        sent = visitor.post("/f/valley-plumbing/quote-request", data={"t": token_from(page), "name": "Ann Lee",
                                                                       "email": "ann@x.example"})
    assert sent.status_code == 200 and "got your request" in text(sent)
    assert count(env, "SELECT COUNT(*) FROM form_submissions") == 1
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and "automation" in r.getMessage().lower()]
    assert warnings and all("ann@x.example" not in r.getMessage() and not r.exc_info for r in warnings)


# ---------------------------------------------------------------- gap 6: time zone named on booking pages
def test_booking_and_manage_pages_name_the_time_zone(env, world):
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    assert "Pacific Time" in page
    start = re.search(r'name="start" value="([^"]+)"', page).group(1)
    response = visitor.post("/b/valley-plumbing/free-estimate", data={"t": token_from(page), "start": start,
                                                                      "name": "Ann Lee", "phone": "559-555-0101"})
    manage = text(visitor.get(response.headers["Location"]))
    assert "Pacific Time" in manage
    moving = text(visitor.get(response.headers["Location"].split("?")[0] + "?move=1"))
    assert "Pacific Time" in moving


# ---------------------------------------------------------------- gap 7: staff and the report and list automations
def test_staff_cannot_email_the_report_from_the_page(env, world):
    client, agency, actor, c, _cap, _pat = world
    client.post(f"/agency/c/{c}/report", data={"csrf": env.csrf(client), "op": "settings", "summary_email": "",
                                                "report_email": "owner@valley.example"})
    staff = staff_member(env, agency)
    response = staff.post(f"/agency/c/{c}/report", data={"csrf": env.csrf(staff), "op": "send", "start": "2026-11-01",
                                                          "end": "2026-12-01"})
    assert response.status_code in (403, 404)
    assert count(env, "SELECT COUNT(*) FROM outbox WHERE channel = 'notify_email'") == 0


def test_staff_run_a_list_automation_but_cannot_change_it(env, world):
    client, agency, actor, c, cap, _pat = world
    wf = workflows.from_template(cap.crm, actor, agency, c, "review_blast")
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", email="ann@x.example")
    tag = env.svc.create_tag(actor, agency, c, name="Past customers")
    env.svc.set_contact_tags(actor, agency, c, ann, [tag])
    staff = staff_member(env, agency)
    page = staff.get(f"/agency/c/{c}/automations/{wf}")
    assert page.status_code == 200 and "Run it for a list" in text(page)
    assert 'value="messages"' not in text(page) and 'value="toggle"' not in text(page)
    assert f"/agency/c/{c}/automations/{wf}" in text(staff.get(f"/agency/c/{c}/pipeline"))
    staff.post(f"/agency/c/{c}/automations/{wf}", data={"csrf": env.csrf(staff), "op": "run", "tag_id": str(tag)})
    assert count(env, "SELECT COUNT(*) FROM workflow_runs") == 1
    changed = staff.post(f"/agency/c/{c}/automations/{wf}", data={"csrf": env.csrf(staff), "op": "toggle"})
    assert changed.status_code in (403, 404) and count(env, "SELECT active FROM workflows") == 1
    other = workflows.from_template(cap.crm, actor, agency, c, "we_missed_you")   # not a list automation
    assert staff.get(f"/agency/c/{c}/automations/{other}").status_code == 404
    second = env.svc.create_client(actor, agency, name="Other Co")
    env.svc.limit_member(agency, "sam@agency.com", [second])   # now only Other Co
    assert staff.get(f"/agency/c/{c}/automations/{wf}").status_code == 404


# ---------------------------------------------------------------- gap 8: pay pages
@pytest.fixture
def money(env, world):
    _client, agency, actor, c, _cap, _pat = world
    found = env.app.config["MONEY"]
    billing.set_stripe(found["crm"], found["sealer"], agency, key="sk_test_x", webhook_secret="whsec_x")
    return found


def sent_invoice(env, world, money):
    _client, agency, actor, c, _cap, _pat = world
    inv = billing.create_invoice(money["crm"], actor, agency, c, title="Setup", to_email="owner@valley.example",
                                 due_date="", lines=[{"description": "Setup", "quantity": 1, "unit": "100"}])
    billing.send_invoice(money["crm"], actor, agency, c, inv, url=lambda p: p)
    return count(env, f"SELECT pay_token FROM invoices WHERE id = {inv}")


def test_pay_page_reuses_one_checkout_and_is_rate_limited(env, world, money):
    token = sent_invoice(env, world, money)
    a, b, z = (env.app.test_client() for _ in range(3))
    first = a.post(f"/pay/{token}")
    assert first.status_code == 303
    for _ in range(9):
        assert a.post(f"/pay/{token}").headers["Location"] == first.headers["Location"]
    assert len(money["stripe"].sessions) == 1   # pressing again opens the same checkout
    assert a.post(f"/pay/{token}").status_code == 429   # per visitor
    for _ in range(10):
        assert b.post(f"/pay/{token}", environ_overrides={"REMOTE_ADDR": "10.0.0.2"}).status_code == 303
    assert z.post(f"/pay/{token}", environ_overrides={"REMOTE_ADDR": "10.0.0.3"}).status_code == 429   # per invoice


def test_one_retainer_never_makes_two_subscriptions(env, world, money):
    _client, agency, actor, c, _cap, _pat = world
    ret = billing.create_retainer(money["crm"], actor, agency, c, name="Monthly care", monthly="497")
    token = count(env, f"SELECT pay_token FROM retainers WHERE id = {ret}")
    visitor = env.app.test_client()
    one = visitor.post(f"/pay/r/{token}").headers["Location"]
    two = visitor.post(f"/pay/r/{token}").headers["Location"]
    assert one == two and len(money["stripe"].sessions) == 1

    def completed(sub):
        return json.dumps({"type": "checkout.session.completed", "data": {"object": {
            "id": "cs_x", "mode": "subscription", "subscription": sub, "metadata": {"retainer": token}}}})
    hook = env.app.test_client()
    assert hook.post(f"/hooks/stripe/{agency}", data=completed("sub_1"), headers={"Stripe-Signature": "ok"}).status_code == 200
    assert hook.post(f"/hooks/stripe/{agency}", data=completed("sub_2"), headers={"Stripe-Signature": "ok"}).status_code == 200
    assert count(env, f"SELECT stripe_subscription_id FROM retainers WHERE id = {ret}") == "sub_1"
    assert money["stripe"].cancelled == ["sub_2"]   # the second one is cancelled at Stripe at once
    assert visitor.post(f"/pay/r/{token}").status_code == 404   # an active retainer opens no new checkout


def _duplicate_retainer(env, world, money):
    _client, agency, actor, c, _cap, _pat = world
    ret = billing.create_retainer(money["crm"], actor, agency, c, name="Monthly care", monthly="497")
    token = count(env, f"SELECT pay_token FROM retainers WHERE id = {ret}")
    hook = env.app.test_client()

    def completed(sub, invoice):
        return hook.post(f"/hooks/stripe/{agency}", headers={"Stripe-Signature": "ok"}, data=json.dumps({
            "type": "checkout.session.completed", "data": {"object": {
                "id": f"cs_{sub}", "mode": "subscription", "subscription": sub, "invoice": invoice,
                "metadata": {"retainer": token}}}}))
    assert completed("sub_1", "in_1").status_code == 200
    assert completed("sub_2", "in_2").status_code == 200
    return ret


def test_review_r7_a_cancelled_second_subscription_has_its_first_charge_refunded(env, world, money):
    ret = _duplicate_retainer(env, world, money)
    assert money["stripe"].cancelled == ["sub_2"]
    assert money["stripe"].refunded == ["in_2"]   # only the second subscription's first invoice, never the real one
    notes = [r[0] for r in env.svc.store.connect().execute(
        f"SELECT summary FROM activity WHERE target_type = 'retainer' AND target_id = {ret} ORDER BY id")]
    assert any("refunded" in n for n in notes)


def test_review_r7_a_refund_that_fails_is_flagged_for_the_member(env, world, money, caplog):
    money["stripe"].refund_error = RuntimeError("stripe down")
    with caplog.at_level(logging.WARNING):
        ret = _duplicate_retainer(env, world, money)
    assert money["stripe"].cancelled == ["sub_2"] and money["stripe"].refunded == []
    notes = [r[0] for r in env.svc.store.connect().execute(
        f"SELECT summary FROM activity WHERE target_type = 'retainer' AND target_id = {ret} ORDER BY id")]
    assert any("Refund" in n and "in Stripe" in n for n in notes)   # the member is told to refund it by hand
    assert "could not be refunded" in caplog.text


def test_review_r7_a_subscription_sent_as_an_object_is_stored_as_its_id(env, world, money):
    _client, agency, actor, c, _cap, _pat = world
    ret = billing.create_retainer(money["crm"], actor, agency, c, name="Monthly care", monthly="497")
    token = count(env, f"SELECT pay_token FROM retainers WHERE id = {ret}")
    body = json.dumps({"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_1", "mode": "subscription", "subscription": {"id": "sub_1", "object": "subscription"},
        "invoice": "in_1", "metadata": {"retainer": token}}}})
    hook = env.app.test_client()
    for _ in range(2):   # Stripe redelivers: the real subscription is never taken for a second one
        assert hook.post(f"/hooks/stripe/{agency}", data=body, headers={"Stripe-Signature": "ok"}).status_code == 200
    assert count(env, f"SELECT stripe_subscription_id FROM retainers WHERE id = {ret}") == "sub_1"
    assert money["stripe"].cancelled == [] and money["stripe"].refunded == []


def test_review_r7_a_redelivered_duplicate_is_handled_once(env, world, money):
    _client, agency, _actor, _c, _cap, _pat = world
    ret = _duplicate_retainer(env, world, money)
    token = count(env, f"SELECT pay_token FROM retainers WHERE id = {ret}")
    again = json.dumps({"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_sub_2", "mode": "subscription", "subscription": "sub_2", "invoice": "in_2",
        "metadata": {"retainer": token}}}})
    rows = count(env, f"SELECT COUNT(*) FROM activity WHERE target_type = 'retainer' AND target_id = {ret}")
    assert env.app.test_client().post(f"/hooks/stripe/{agency}", data=again,
                                      headers={"Stripe-Signature": "ok"}).status_code == 200
    assert money["stripe"].cancelled == ["sub_2"] and money["stripe"].refunded == ["in_2"]
    assert count(env, f"SELECT COUNT(*) FROM activity WHERE target_type = 'retainer' AND target_id = {ret}") == rows


def test_review_r7_a_partly_failed_refund_says_what_went_back(env, world, money):
    money["stripe"].refund_result = {"refunded": 49700, "failed": ["pi_b"]}
    ret = _duplicate_retainer(env, world, money)
    notes = " ".join(r[0] for r in env.svc.store.connect().execute(
        f"SELECT summary FROM activity WHERE target_type = 'retainer' AND target_id = {ret}"))
    assert "$497.00 was refunded" in notes and "pi_b" in notes and "in Stripe" in notes


def test_a_retainers_first_payment_counts_when_stripe_sends_it_before_the_checkout(env, world, money):
    """Stripe does not promise event order: invoice.paid for a retainer's first subscription can come before
    checkout.session.completed. The subscription's metadata (set by Solwise at checkout) names the retainer."""
    _client, agency, actor, c, _cap, _pat = world
    ret = billing.create_retainer(money["crm"], actor, agency, c, name="Monthly care", monthly="497")
    token = count(env, f"SELECT pay_token FROM retainers WHERE id = {ret}")
    hook = env.app.test_client()

    def send(event):
        return hook.post(f"/hooks/stripe/{agency}", data=json.dumps(event), headers={"Stripe-Signature": "ok"})
    paid = {"type": "invoice.paid", "data": {"object": {"id": "in_1", "amount_paid": 49700, "parent": {
        "subscription_details": {"subscription": "sub_1", "metadata": {"retainer": token}}}}}}
    assert send(paid).status_code == 200
    assert count(env, f"SELECT status FROM retainers WHERE id = {ret}") == "active"
    assert count(env, f"SELECT stripe_subscription_id FROM retainers WHERE id = {ret}") == "sub_1"
    assert count(env, f"SELECT SUM(amount_cents) FROM payments WHERE retainer_id = {ret}") == 49700
    done = {"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_1", "mode": "subscription", "subscription": "sub_1", "invoice": "in_1", "metadata": {"retainer": token}}}}
    assert send(done).status_code == 200 and send(paid).status_code == 200   # then the checkout, then a redelivery
    assert money["stripe"].cancelled == [] and money["stripe"].refunded == []
    assert count(env, f"SELECT SUM(amount_cents) FROM payments WHERE retainer_id = {ret}") == 49700   # counted once
    other = {"type": "invoice.paid", "data": {"object": {"id": "in_9", "amount_paid": 49700, "parent": {
        "subscription_details": {"subscription": "sub_9", "metadata": {"retainer": token}}}}}}
    assert send(other).status_code == 200   # a second subscription's payment is never counted as the retainer's
    assert count(env, f"SELECT SUM(amount_cents) FROM payments WHERE retainer_id = {ret}") == 49700
    assert count(env, f"SELECT stripe_subscription_id FROM retainers WHERE id = {ret}") == "sub_1"


def test_review_r7_the_real_client_refunds_each_paid_invoice_payment(monkeypatch):
    import stripe as stripe_lib

    from gambit.money.stripe import AgencyStripe
    seen, refunds = {}, []

    class Page:
        def auto_paging_iter(self):
            return iter([{"amount_paid": 49700, "payment": {"type": "payment_intent", "payment_intent": "pi_9"}},
                         {"amount_paid": 100, "payment": {"type": "charge", "charge": "ch_old"}}])

    def listing(**kw):
        seen.update(kw)
        return Page()
    monkeypatch.setattr(stripe_lib.InvoicePayment, "list", staticmethod(listing))
    def refund(**kw):
        if kw.get("charge"):
            raise RuntimeError("already refunded")
        refunds.append(kw)
    monkeypatch.setattr(stripe_lib.Refund, "create", staticmethod(refund))
    assert AgencyStripe().refund_invoice("sk_test_x", "in_2") == {"refunded": 49700, "failed": ["ch_old"]}
    assert seen == {"invoice": "in_2", "status": "paid", "api_key": "sk_test_x"}
    assert refunds == [{"payment_intent": "pi_9", "api_key": "sk_test_x", "idempotency_key": "duplicate-refund-pi_9"}]


# ---------------------------------------------------------------- gap 10: Retell copies after a contact delete
def test_report_page_lists_calls_to_delete_in_retell(env, world):
    client, agency, actor, c, _cap, _pat = world
    rt = env.app.config["MESSAGING_RUNTIME"]
    numbers.buy(rt, actor, agency, c, NUMBER)
    with rt.crm.transaction() as conn:
        conn.execute("UPDATE phone_numbers SET retell_number = ?", (RETELL,))
    retell.set_key(rt.crm, rt.sealer, agency, KEY)
    body = json.dumps(event(call_id="call_abc"))
    retell.handle(rt.crm, rt.sealer, body, signed(body))
    contact = count(env, "SELECT contact_id FROM ai_calls")
    env.svc.delete_contact(actor, agency, c, contact)
    page = text(client.get(f"/agency/c/{c}/report"))
    assert "call_abc" in page and "Retell" in page
    staff = staff_member(env, agency)
    assert "call_abc" not in text(staff.get(f"/agency/c/{c}/report"))
    client.post(f"/agency/c/{c}/report", data={"csrf": env.csrf(client), "op": "retell_done"})
    assert "call_abc" not in text(client.get(f"/agency/c/{c}/report"))


# ---------------------------------------------------------------- 2026-12-08 security review M4: no cross-site connect
def test_connect_needs_the_pages_own_token(env, world):
    import re as _re
    _client, agency, actor, c, cap, pat = world
    token = cap.person_token(actor, agency, c, pat)

    class FakeGoogle:
        fake = True

        def auth_url(self, callback, state, challenge):
            return "https://accounts.google.com/o/oauth2/auth?state=" + state
    cap.google = FakeGoogle()
    attacker = env.app.test_client()
    assert attacker.post(f"/connect/{token}").status_code == 400            # a form posted from another site
    visitor = env.app.test_client()
    page = text(visitor.get(f"/connect/{token}"))
    form_token = _re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    pressed = visitor.post(f"/connect/{token}", data={"csrf": form_token})
    assert pressed.status_code == 302 and pressed.headers["Location"].startswith("https://accounts.google.com/")
    assert visitor.post(f"/connect/{token}", data={"csrf": "wrong"}).status_code == 400

"""White label part 2, earn on it (2026-11-24, spec docs/superpowers/specs/2026-11-24-white-label-design.md): crm.db v11,
rebilling usage at cost plus a markup per kind (one draft per client per month, auto send on the 2nd when switched on),
agency plans with a public sign up page that creates the client only once the agency's Stripe says paid, sign ups that
expire after 48 hours, and the owner and admin pages for both. Everything runs on fakes (fake Stripe, no network)."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing

import pytest
from cryptography.fernet import Fernet
from messaging_support import World
from test_agency_web import AgencyEnv, text

import gambit.crm.store as store_mod
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.store import TABLES, CrmStore
from gambit.messaging.numbers import add_usage
from gambit.messaging.secrets import Sealer
from gambit.money import billing, resale
from gambit.money.stripe import FakeAgencyStripe

V11 = {"agency_slugs", "rebill_settings", "rebill_client_markups", "usage_invoices", "agency_plans", "plan_signups"}
LINK = "https://solwise.example"
FORM = {"business_name": "Sunny Dental", "owner_name": "Dana Lee", "email": "Dana@SunnyDental.example",
        "phone": "(559) 555 0101", "consent": "1"}


# ---------------------------------------------------------------- crm.db v11
def test_new_file_is_v11_with_the_earn_tables(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION == 17
        signup_cols = {r[1] for r in conn.execute("PRAGMA table_info(plan_signups)")}
        plan_cols = {r[1] for r in conn.execute("PRAGMA table_info(agency_plans)")}
    assert V11 <= names and V11 <= set(TABLES)
    assert {"agency_id", "name", "slug", "monthly_cents", "description", "template_ref", "active"} <= plan_cols
    assert {"token", "business_name", "owner_name", "email", "phone", "consent", "status", "stripe_subscription_id",
            "client_id", "retainer_id", "expires_at"} <= signup_cols


def test_v10_file_moves_to_v11_keeps_rows_and_gives_each_agency_a_slug(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:   # make it a version 10 file again
        for table in ("results_drafts", "agency_onboarding", "agent_jobs", "ai_reply_quiet", "ai_reply_jobs", "ai_reply_settings",   # 2026-11-24: and the v12 tables
                      "plan_signups", "agency_plans", "usage_invoices", "rebill_client_markups", "rebill_settings",
                      "agency_slugs"):
            conn.execute(f"DROP TABLE {table}")
        conn.execute("PRAGMA user_version = 10")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('Bright Web Co', 'agency', 'now')")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('Bright Web Co', 'agency', 'now')")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert V11 <= names and {"agency_brand", "agency_domains"} <= names
        assert [r[0] for r in conn.execute("SELECT slug FROM agency_slugs ORDER BY agency_id")] == ["bright-web-co",
                                                                                                    "bright-web-co-2"]
    CrmStore(path)   # opening again changes nothing


# ---------------------------------------------------------------- service world (fake Stripe)
@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-12-05T18:00:00+00:00")
    world.sealer = Sealer(Fernet.generate_key().decode())
    world.stripe = FakeAgencyStripe()
    billing.set_stripe(world.crm, world.sealer, world.a, key="sk_test_agency", webhook_secret="whsec_agency", markup=0)
    world.crm.set_agency_messaging(world.a, world.sealer, sender_email="hello@agency.example")
    return world


def hook(w, event, agency=None):
    return billing.handle_webhook(w.crm, w.sealer, w.stripe, agency or w.a, json.dumps(event).encode(), "ok",
                                  link=lambda agency_id: LINK)


# ---------------------------------------------------------------- agency slug
def test_agencies_get_a_unique_slug_and_owners_can_change_it(w):
    assert resale.agency_slug(w.crm, w.a) == "agency-a"
    again = w.crm.create_agency("Agency A", "other@a.com")
    assert resale.agency_slug(w.crm, again) == "agency-a-2"
    resale.set_agency_slug(w.crm, w.owner, w.a, "Valley Growth")
    assert resale.agency_slug(w.crm, w.a) == "valley-growth"
    for bad in ("ab", "agency-a-2", "", "x" * 41):
        with pytest.raises(Invalid):
            resale.set_agency_slug(w.crm, w.owner, w.a, bad)
    with pytest.raises(Forbidden):
        resale.set_agency_slug(w.crm, w.staff(), w.a, "staff-pick")
    assert w.rows("SELECT summary FROM activity WHERE action = 'brand.manage' AND target_type = 'agency_slug'")


# ---------------------------------------------------------------- rebilling: markup math
@pytest.mark.parametrize("micro,percent,cents", [(24_600, 20, 3), (5_000, 0, 1), (4_999, 0, 0), (15_000, 0, 2),
                                                 (25_000, 0, 3), (1_000_000, 300, 400), (1_000_000, 0, 100),
                                                 (333_333, 50, 50), (0, 300, 0)])
def test_markup_math_rounds_half_up_to_cents(micro, percent, cents):
    assert resale.marked_up_cents(micro, percent) == cents


def test_usage_kinds_fall_in_four_groups():
    assert [resale.group_of(k) for k in ("sms_out", "sms_in", "number", "a2p", "a2p_monthly")] == ["texts"] * 5
    assert resale.group_of("call") == "calls" and resale.group_of("email_out") == "email"
    assert resale.group_of("ai_minutes") == "ai"


def test_markups_are_whole_numbers_from_0_to_300(w):
    resale.save_markups(w.crm, w.owner, w.a, texts="0", calls="300", ai="15", email="20", auto_send=False)
    got = resale.rebilling(w.crm, w.owner, w.a)
    assert got["markups"] == {"texts": 0, "calls": 300, "ai": 15, "email": 20} and got["auto_send"] is False
    for bad in ("301", "-1", "12.5", "abc"):
        with pytest.raises(Invalid):
            resale.save_markups(w.crm, w.owner, w.a, texts=bad, calls="0", ai="0", email="0", auto_send=False)
    assert resale.rebilling(w.crm, w.owner, w.a)["markups"]["texts"] == 0


def test_unsaved_markups_start_at_the_agencys_old_single_markup(w):
    billing.set_stripe(w.crm, w.sealer, w.a, key="", webhook_secret="", markup=450)
    assert resale.rebilling(w.crm, w.owner, w.a)["markups"] == {"texts": 300, "calls": 300, "ai": 300, "email": 300}


def usage_world(w):
    second = w.crm.create_client(w.owner, w.a, name="Quiet Bakery")   # no usage at all
    zero = w.crm.create_client(w.owner, w.a, name="Zero Cafe")         # usage rows that cost nothing
    with w.crm.transaction() as conn:
        add_usage(conn, w.a, w.client, "2026-11", "sms_out", 24_600, quantity=2)
        add_usage(conn, w.a, w.client, "2026-11", "call", 1_000_000, quantity=10)
        add_usage(conn, w.a, w.client, "2026-11", "email_out", 5_000)
        add_usage(conn, w.a, w.client, "2026-12", "sms_out", 999_000)   # this month: not billed yet
        add_usage(conn, w.a, zero, "2026-11", "sms_in", 0)
        add_usage(conn, w.b, w.crm.create_client(w.owner_b, w.b, name="B Client"), "2026-11", "sms_out", 50_000)
    return second, zero


def test_one_draft_per_client_with_usage_at_cost_plus_markup(w):
    usage_world(w)
    resale.save_markups(w.crm, w.owner, w.a, texts="20", calls="50", ai="0", email="0", auto_send=False)
    resale.save_client_markups(w.crm, w.owner, w.a, w.client, texts="", calls="100", ai="", email="")
    made = resale.draft_usage_invoices(w.crm, w.owner, w.a)
    assert len(made) == 1
    inv = billing.get_invoice(w.crm, w.owner, w.a, w.client, made[0])
    assert inv["status"] == "draft" and inv["client_id"] == w.client
    lines = {l["description"]: l["quantity"] * l["unit_cents"] for l in inv["lines"]}
    assert lines == {"Call minutes (2026-11)": 200, "Emails sent (2026-11)": 1, "Texts sent (2026-11)": 3}
    assert inv["total_cents"] == 204
    assert resale.draft_usage_invoices(w.crm, w.owner, w.a) == []   # never twice for the same client and month
    billing.void_invoice(w.crm, w.owner, w.a, w.client, made[0])
    assert resale.draft_usage_invoices(w.crm, w.owner, w.a) == []   # not even after a void
    assert len(w.rows("SELECT id FROM invoices WHERE agency_id = ?", w.a)) == 1
    assert w.rows("SELECT id FROM invoices WHERE agency_id = ?", w.b) == []   # the other agency is untouched
    assert w.rows("SELECT summary FROM activity WHERE action = 'billing.manage' AND summary LIKE 'Usage invoice%'")
    view = resale.rebilling(w.crm, w.owner, w.a)
    assert view["month"] == "2026-11" and [d["invoice_id"] for d in view["drafts"]] == made


def test_a_draft_goes_to_the_clients_login_email(w):
    usage_world(w)
    w.crm.invite_client_user(w.owner, w.a, w.client, "Owner@Valley.example")
    made = resale.draft_usage_invoices(w.crm, w.owner, w.a)
    assert billing.get_invoice(w.crm, w.owner, w.a, w.client, made[0])["to_email"] == "owner@valley.example"


def test_staff_agents_and_client_logins_cannot_rebill(w):
    usage_world(w)
    staff, bot = w.staff(), w.agent(["client.update"])   # an agent can never be given billing.manage
    for call in (lambda a: resale.rebilling(w.crm, a, w.a), lambda a: resale.draft_usage_invoices(w.crm, a, w.a),
                 lambda a: resale.save_markups(w.crm, a, w.a, texts="1", calls="1", ai="1", email="1", auto_send=True),
                 lambda a: resale.save_client_markups(w.crm, a, w.a, w.client, texts="1", calls="", ai="", email="")):
        with pytest.raises((Forbidden, NotFound)):
            call(staff)
        with pytest.raises((Forbidden, NotFound)):
            call(bot)
    with pytest.raises(NotFound):   # another agency's client
        resale.save_client_markups(w.crm, w.owner_b, w.b, w.client, texts="1", calls="", ai="", email="")
    assert w.rows("SELECT id FROM invoices") == []


def test_auto_send_on_the_2nd_only_when_switched_on_and_only_once(w):
    second, _zero = usage_world(w)
    with w.crm.transaction() as conn:
        add_usage(conn, w.a, second, "2026-11", "sms_out", 10_000)   # usage but no email to send it to
    w.crm.invite_client_user(w.owner, w.a, w.client, "owner@valley.example")
    w.clock.now = "2026-12-02T15:00:00+00:00"
    assert resale.auto_send(w.crm, link=lambda a: LINK) == 0   # switched off: nothing made, nothing sent
    assert w.rows("SELECT id FROM invoices") == []
    resale.save_markups(w.crm, w.owner, w.a, texts="0", calls="0", ai="0", email="0", auto_send=True)
    w.clock.now = "2026-12-01T23:00:00+00:00"
    assert resale.auto_send(w.crm, link=lambda a: LINK) == 0   # not the 2nd yet
    w.clock.now = "2026-12-02T08:00:00+00:00"
    assert resale.auto_send(w.crm, link=lambda a: LINK) == 1
    sent = w.rows("SELECT id, status, client_id, pay_token FROM invoices ORDER BY client_id")
    assert [(r["client_id"], r["status"]) for r in sent] == [(w.client, "sent"), (second, "draft")]
    notices = w.rows("SELECT payload FROM outbox WHERE channel = 'notify_email'")
    assert len(notices) == 1 and f"{LINK}/pay/{sent[0]['pay_token']}" in json.loads(notices[0]["payload"])["body"]
    assert resale.auto_send(w.crm, link=lambda a: LINK) == 0   # again the same day: once a month
    w.clock.now = "2026-12-02T20:00:00+00:00"
    assert resale.auto_send(w.crm, link=lambda a: LINK) == 0
    w.clock.now = "2026-12-03T08:00:00+00:00"
    assert resale.auto_send(w.crm, link=lambda a: LINK) == 0
    assert len(w.rows("SELECT id FROM invoices")) == 2 and len(w.rows("SELECT id FROM outbox")) == 1


def test_auto_send_skips_a_suspended_agency(w):
    usage_world(w)
    w.crm.invite_client_user(w.owner, w.a, w.client, "owner@valley.example")
    resale.save_markups(w.crm, w.owner, w.a, texts="0", calls="0", ai="0", email="0", auto_send=True)
    w.crm.suspend_agency(w.a, "test")
    w.clock.now = "2026-12-02T08:00:00+00:00"
    assert resale.auto_send(w.crm, link=lambda a: LINK) == 0
    assert w.rows("SELECT id FROM outbox") == []


# ---------------------------------------------------------------- plans
def make_plan(w, **extra):
    values = {"name": "Starter", "monthly": "49", "description": "Booking, texts and reviews.",
              "template_ref": "pack:home_services"} | extra
    return resale.create_plan(w.crm, w.owner, w.a, **values)


def test_plans_have_unique_slugs_prices_and_templates(w):
    first = make_plan(w)
    second = make_plan(w, template_ref="")
    plans = resale.list_plans(w.crm, w.owner, w.a)
    assert [(p["slug"], p["monthly_cents"], p["active"]) for p in plans] == [("starter", 4900, 1), ("starter-2", 4900, 1)]
    saved = w.crm.create_client(w.owner, w.a, name="Template Source")
    from gambit.automations import account_templates
    tid = account_templates.save_from_client(w.crm, w.owner, w.a, saved, name="Our setup", description="")
    resale.update_plan(w.crm, w.owner, w.a, second, name="Pro", monthly="99.50", description="", template_ref=f"saved:{tid}",
                       active=False)
    got = {p["id"]: p for p in resale.list_plans(w.crm, w.owner, w.a)}
    assert got[second]["name"] == "Pro" and got[second]["slug"] == "starter-2" and got[second]["monthly_cents"] == 9950
    assert got[second]["active"] == 0 and got[first]["active"] == 1
    for bad in ({"name": ""}, {"monthly": "0"}, {"monthly": "abc"}, {"template_ref": "pack:nope"},
                {"template_ref": "saved:999"}, {"name": "x" * 81}):
        with pytest.raises((Invalid, NotFound)):
            make_plan(w, **bad)
    with pytest.raises(Forbidden):
        resale.list_plans(w.crm, w.staff(), w.a)
    with pytest.raises(NotFound):   # another agency's plan
        resale.update_plan(w.crm, w.owner_b, w.b, first, name="Mine", monthly="1", description="", template_ref="",
                           active=True)
    assert w.rows("SELECT summary FROM activity WHERE target_type = 'plan'")


def test_join_is_refused_without_stripe_when_suspended_or_inactive(w):
    plan = make_plan(w)
    assert resale.join_view(w.crm, "agency-a", "starter")["plan"]["name"] == "Starter"
    with pytest.raises(NotFound):
        resale.join_view(w.crm, "agency-a", "nope")
    with pytest.raises(NotFound):
        resale.join_view(w.crm, "nobody", "starter")
    resale.update_plan(w.crm, w.owner, w.a, plan, name="Starter", monthly="49", description="", template_ref="",
                       active=False)
    with pytest.raises(resale.Closed):
        resale.join_view(w.crm, "agency-a", "starter")
    resale.update_plan(w.crm, w.owner, w.a, plan, name="Starter", monthly="49", description="", template_ref="",
                       active=True)
    w.crm.suspend_agency(w.a, "test")
    with pytest.raises(resale.Closed):
        resale.join_view(w.crm, "agency-a", "starter")
    with pytest.raises(resale.Closed):
        resale.start_signup(w.crm, w.sealer, w.stripe, "agency-a", "starter", form=FORM, base=LINK)
    w.crm.unsuspend_agency(w.a)
    b_plan = resale.create_plan(w.crm, w.owner_b, w.b, name="Basic", monthly="20", description="", template_ref="")
    with pytest.raises(resale.Closed):   # agency B has no Stripe
        resale.join_view(w.crm, "agency-b", "basic")
    with pytest.raises(resale.Closed):
        resale.start_signup(w.crm, w.sealer, w.stripe, "agency-b", "basic", form=FORM, base=LINK)
    assert w.stripe.sessions == [] and w.rows("SELECT id FROM plan_signups") == [] and b_plan


def test_join_creates_no_client_before_payment(w):
    make_plan(w)
    clients = len(w.rows("SELECT id FROM client_accounts"))
    url = resale.start_signup(w.crm, w.sealer, w.stripe, "agency-a", "starter", form=FORM, base=LINK)
    call = w.stripe.sessions[-1]
    assert url.startswith("https://checkout.stripe.example/") and call["mode"] == "subscription"
    assert call["amount_cents"] == 4900 and call["key"] == "sk_test_agency" and call["metadata"]["agency"] == str(w.a)
    row = w.rows("SELECT * FROM plan_signups")[0]
    assert row["status"] == "pending" and call["metadata"]["signup"] == row["token"] and row["client_id"] is None
    assert row["email"] == "dana@sunnydental.example" and row["phone"] == "+15595550101" and "STOP" in row["consent"]
    assert call["success_url"].startswith(f"{LINK}/join/agency-a/starter")
    assert len(w.rows("SELECT id FROM client_accounts")) == clients and w.rows("SELECT id FROM retainers") == []
    assert w.rows("SELECT id FROM members WHERE role = 'client'") == []


@pytest.mark.parametrize("change", [{"business_name": ""}, {"owner_name": " "}, {"email": "not-an-email"},
                                    {"phone": "12"}, {"consent": ""}, {"business_name": "x" * 121}])
def test_join_form_is_checked(w, change):
    make_plan(w)
    with pytest.raises(Invalid):
        resale.start_signup(w.crm, w.sealer, w.stripe, "agency-a", "starter", form=FORM | change, base=LINK)
    assert w.rows("SELECT id FROM plan_signups") == [] and w.stripe.sessions == []


def test_join_refused_when_the_agency_has_no_room_for_clients(w):
    make_plan(w)
    w.crm.set_agency_limits(w.a, clients=1)   # Valley Plumbing already fills it
    with pytest.raises(resale.Closed):
        resale.start_signup(w.crm, w.sealer, w.stripe, "agency-a", "starter", form=FORM, base=LINK)


def started(w):
    make_plan(w)
    resale.start_signup(w.crm, w.sealer, w.stripe, "agency-a", "starter", form=FORM, base=LINK)
    call = w.stripe.sessions[-1]
    done = {"type": "checkout.session.completed", "data": {"object": {
        "id": call["id"], "mode": "subscription", "payment_status": "paid", "subscription": "sub_9", "invoice": "in_9",
        "amount_total": 4900, "metadata": call["metadata"]}}}
    paid = {"type": "invoice.paid", "data": {"object": {
        "id": "in_9", "amount_paid": 4900, "parent": {"subscription_details": {"subscription": "sub_9",
                                                                               "metadata": call["metadata"]}}}}}
    return done, paid


def check_one_client(w):
    made = w.rows("SELECT * FROM client_accounts WHERE name = 'Sunny Dental'")
    assert len(made) == 1
    cid = made[0]["id"]
    assert made[0]["phone"] == "+15595550101" and made[0]["agency_id"] == w.a
    assert [r["name"] for r in w.rows("SELECT name FROM pipelines WHERE client_id = ?", cid)] == ["Sales"]
    flows = w.rows("SELECT active FROM workflows WHERE client_id = ?", cid)
    assert flows and all(f["active"] == 0 for f in flows)   # automations come in off
    ret = w.rows("SELECT * FROM retainers WHERE client_id = ?", cid)
    assert len(ret) == 1 and ret[0]["status"] == "active" and ret[0]["stripe_subscription_id"] == "sub_9"
    assert ret[0]["monthly_cents"] == 4900 and ret[0]["name"] == "Starter"
    login = w.rows("SELECT m.role, m.email, mc.client_id FROM members m JOIN member_clients mc ON mc.member_id = m.id "
                   "WHERE m.agency_id = ? AND m.role = 'client'", w.a)
    assert login == [{"role": "client", "email": "dana@sunnydental.example", "client_id": cid}]
    mails = [json.loads(r["payload"]) for r in w.rows("SELECT payload FROM outbox WHERE channel = 'notify_email'")]
    assert len(mails) == 1 and mails[0]["to"] == "dana@sunnydental.example" and f"{LINK}/login" in mails[0]["body"]
    signup = w.rows("SELECT status, client_id, retainer_id FROM plan_signups")[0]
    assert signup == {"status": "done", "client_id": cid, "retainer_id": ret[0]["id"]}
    assert w.rows("SELECT id FROM activity WHERE client_id = ? AND action = 'template.apply'", cid)
    return cid


def test_paid_sign_up_makes_one_client_checkout_first(w):
    done, paid = started(w)
    assert hook(w, done) == "joined"
    cid = check_one_client(w)
    assert hook(w, paid) == "recorded"
    assert hook(w, done) == "ignored" and hook(w, paid) == "recorded"   # Stripe sends them again
    assert check_one_client(w) == cid
    assert [p["amount_cents"] for p in w.rows("SELECT amount_cents FROM payments")] == [4900]


def test_paid_sign_up_makes_one_client_invoice_first(w):
    done, paid = started(w)
    assert hook(w, paid) == "joined"
    cid = check_one_client(w)
    assert hook(w, done) == "ignored"
    assert hook(w, paid) == "recorded" and hook(w, done) == "ignored"
    assert check_one_client(w) == cid
    assert len(w.rows("SELECT id FROM payments")) == 1


def test_checkout_not_yet_paid_waits_for_the_invoice(w):
    done, paid = started(w)
    done["data"]["object"]["payment_status"] = "unpaid"
    assert hook(w, done) == "waiting"
    assert w.rows("SELECT id FROM client_accounts WHERE name = 'Sunny Dental'") == []
    assert hook(w, paid) == "joined"
    check_one_client(w)


def test_later_monthly_invoices_are_recorded_on_the_retainer(w):
    done, paid = started(w)
    hook(w, done)
    paid["data"]["object"]["id"] = "in_10"
    assert hook(w, paid) == "recorded"
    gone = {"type": "customer.subscription.deleted", "data": {"object": {"id": "sub_9", "metadata": {}}}}
    assert hook(w, gone) == "cancelled"
    assert w.rows("SELECT status FROM retainers WHERE stripe_subscription_id = 'sub_9'")[0]["status"] == "cancelled"


def test_a_second_subscription_for_one_sign_up_is_cancelled_and_refunded(w):
    done, _paid = started(w)
    hook(w, done)
    second = json.loads(json.dumps(done))
    second["data"]["object"].update(subscription="sub_two", invoice="in_two", id="cs_other")
    assert hook(w, second) == "duplicate"
    assert w.stripe.cancelled == ["sub_two"] and w.stripe.refunded == ["in_two"]
    check_one_client(w)


def test_another_agencys_webhook_cannot_complete_a_sign_up(w):
    done, paid = started(w)
    billing.set_stripe(w.crm, w.sealer, w.b, key="sk_test_b", webhook_secret="whsec_b", markup=0)
    assert hook(w, done, agency=w.b) == "ignored" and hook(w, paid, agency=w.b) == "ignored"
    assert w.rows("SELECT id FROM client_accounts WHERE name = 'Sunny Dental'") == []


def test_abandoned_sign_ups_expire_after_48_hours(w):
    done, _paid = started(w)
    w.clock.now = "2026-12-07T17:59:00+00:00"
    assert resale.expire_signups(w.crm) == 0
    w.clock.now = "2026-12-07T18:01:00+00:00"
    assert resale.expire_signups(w.crm) == 1
    row = w.rows("SELECT * FROM plan_signups")[0]
    assert row["status"] == "expired" and row["email"] == "" and row["phone"] == "" and row["owner_name"] == ""
    assert hook(w, done) == "refunded"   # paid after it expired: nothing is created, Stripe is undone
    assert w.stripe.cancelled == ["sub_9"] and w.stripe.refunded == ["in_9"]
    assert w.rows("SELECT id FROM client_accounts WHERE name = 'Sunny Dental'") == []
    assert w.rows("SELECT status FROM plan_signups")[0]["status"] == "refunded"
    assert hook(w, done) == "ignored" and w.stripe.cancelled == ["sub_9"]


def test_a_paid_sign_up_past_the_client_limit_is_refunded(w):
    done, _paid = started(w)
    w.crm.set_agency_limits(w.a, clients=1)
    assert hook(w, done) == "refunded"
    assert w.rows("SELECT id FROM client_accounts WHERE name = 'Sunny Dental'") == []
    assert w.stripe.cancelled == ["sub_9"]
    assert w.rows("SELECT summary FROM activity WHERE target_type = 'signup' AND summary LIKE '%refunded%'")


# ---------------------------------------------------------------- pages
@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def site(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    money = env.app.config["MONEY"]
    billing.set_stripe(money["crm"], money["sealer"], agency, key="sk_test_x", webhook_secret="whsec_x", markup=0)
    return client, agency, actor, c, money


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def visible(html):
    body = html.split("<main", 1)[-1].split("</main>", 1)[0] if "<main" in html else html
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))


def no_dashes(page):
    shown = visible(page)
    for dash in ("–", "—", " - ", "- ", " -"):
        assert dash not in shown, (dash, shown)


def rows(env, sql, *args):
    with closing(env.svc.store.connect()) as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def test_plans_page_makes_plans_and_shows_a_copy_field(env, site):
    client, _agency, _actor, _c, _money = site
    page = text(client.get("/agency/plans"))
    assert "Plans" in page and "Home services" in page
    no_dashes(page)
    response = post(env, client, "/agency/plans", op="create", name="Starter", monthly="49", description="Texts and reviews",
                    template_ref="pack:home_services")
    assert response.status_code == 302
    page = text(client.get("/agency/plans"))
    assert 'value="http://localhost/join/solwise-agency/starter"' in page and "readonly" in page and "$49 a month" in page
    no_dashes(page)
    plan = rows(env, "SELECT id FROM agency_plans")[0]["id"]
    post(env, client, "/agency/plans", op="save", plan_id=str(plan), name="Starter", monthly="59", description="",
         template_ref="", active="")
    assert rows(env, "SELECT monthly_cents, active FROM agency_plans")[0] == {"monthly_cents": 5900, "active": 0}
    # R20 (UI revamp 2.7): the old menu is gone; the links live on Agency More
    assert "/agency/plans" in text(client.get("/agency/more")) and "/agency/rebilling" in text(client.get("/agency/more"))


def test_rebilling_page_saves_markups_and_drafts(env, site):
    client, agency, actor, c, _money = site
    no_dashes(text(client.get("/agency/rebilling")))
    post(env, client, "/agency/rebilling", op="markups", texts="25", calls="10", ai="0", email="5", auto_send="1")
    got = rows(env, "SELECT texts, calls, ai, email, auto_send FROM rebill_settings")[0]
    assert got == {"texts": 25, "calls": 10, "ai": 0, "email": 5, "auto_send": 1}
    post(env, client, "/agency/rebilling", op="client", client_id=str(c), texts="", calls="40", ai="", email="")
    assert rows(env, "SELECT texts, calls FROM rebill_client_markups")[0] == {"texts": None, "calls": 40}
    with env.svc.transaction() as conn:
        last = resale.last_month(env.svc._now())
        add_usage(conn, agency, c, last, "sms_out", 100_000)
    assert post(env, client, "/agency/rebilling", op="draft").status_code == 302
    page = text(client.get("/agency/rebilling"))
    assert "Valley Plumbing" in page and "$0.13" in page
    no_dashes(page)
    assert len(rows(env, "SELECT id FROM invoices")) == 1
    post(env, client, "/agency/rebilling", op="draft")
    assert len(rows(env, "SELECT id FROM invoices")) == 1


def test_staff_and_client_logins_get_404_and_posts_need_csrf(env, site):
    client, agency, actor, c, _money = site
    env.svc.add_member(agency, "sam@agency.com", "staff")
    sam = env.signed_in("sam@agency.com")
    sam.get("/agency")
    for url in ("/agency/plans", "/agency/rebilling"):
        assert sam.get(url).status_code == 404
        assert post(env, sam, url, op="create", name="Mine", monthly="1").status_code == 404
        assert post(env, sam, url, op="draft").status_code == 404
        assert client.post(url, data={"op": "draft"}).status_code == 403   # no CSRF
    assert "/agency/plans" not in text(sam.get("/agency")) and "/agency/rebilling" not in text(sam.get("/agency"))
    env.svc.invite_client_user(actor, agency, c, "boss@valley.example")
    boss = env.signed_in("boss@valley.example")
    assert boss.get("/agency/plans").status_code in (302, 404) and boss.get("/agency/rebilling").status_code in (302, 404)
    assert rows(env, "SELECT id FROM agency_plans") == [] and rows(env, "SELECT id FROM invoices") == []


def test_another_agencys_plan_is_404(env, site):
    client, _agency, _actor, _c, money = site
    other = env.svc.create_agency("Other Agency", "o@other.example")
    from gambit.crm.access import Actor
    env.svc.memberships_for("u-other", "o@other.example", True)
    theirs = resale.create_plan(money["crm"], Actor.user("u-other"), other, name="Theirs", monthly="10", description="",
                                template_ref="")
    response = post(env, client, "/agency/plans", op="save", plan_id=str(theirs), name="Mine", monthly="1",
                    description="", template_ref="", active="1")
    assert response.status_code == 404
    assert rows(env, "SELECT name FROM agency_plans WHERE id = ?", theirs)[0]["name"] == "Theirs"


def join_post(env, visitor, url, ip="10.0.0.1", **data):
    visitor.get(url, environ_base={"REMOTE_ADDR": ip})
    return visitor.post(url, data={"csrf": env.csrf(visitor), **FORM, **data}, environ_base={"REMOTE_ADDR": ip})


def test_join_page_wears_the_brand_and_goes_to_stripe(env, site):
    client, agency, actor, _c, money = site
    from gambit.crm import brand
    brand.save(money["crm"], actor, agency, display_name="Bright Growth", accent="", support_email="", show_powered=False)
    resale.create_plan(money["crm"], actor, agency, name="Starter", monthly="49", description="Booking and reviews",
                       template_ref="pack:any_business")
    visitor = env.app.test_client()
    page = text(visitor.get("/join/solwise-agency/starter"))
    # R20 (UI revamp 5, review M2): old words "$49.00 a month", new "$49 a month" (one price format with the Join button)
    assert "Bright Growth" in page and "Starter" in page and "$49 a month" in page and "Report abuse" in page
    assert "Reply STOP" in page and 'name="consent"' in page
    no_dashes(page)
    before = len(rows(env, "SELECT id FROM client_accounts"))
    response = join_post(env, visitor, "/join/solwise-agency/starter")
    assert response.status_code == 303 and response.headers["Location"].startswith("https://checkout.stripe.example/")
    assert len(rows(env, "SELECT id FROM client_accounts")) == before
    assert rows(env, "SELECT status FROM plan_signups") == [{"status": "pending"}]
    bad = join_post(env, visitor, "/join/solwise-agency/starter", email="nope")
    assert bad.status_code == 400 and "email" in text(bad).lower()
    assert visitor.post("/join/solwise-agency/starter", data=FORM).status_code == 403   # no CSRF
    thanks = text(visitor.get("/join/solwise-agency/starter?paid=1"))
    assert "Check your email" in thanks
    no_dashes(thanks)


def test_join_page_refused_without_stripe_suspended_or_inactive(env, site):
    _client, agency, actor, _c, money = site
    plan = resale.create_plan(money["crm"], actor, agency, name="Starter", monthly="49", description="", template_ref="")
    visitor = env.app.test_client()
    assert visitor.get("/join/solwise-agency/nope").status_code == 404
    assert visitor.get("/join/nobody/starter").status_code == 404
    resale.update_plan(money["crm"], actor, agency, plan, name="Starter", monthly="49", description="", template_ref="",
                       active=False)
    closed = visitor.get("/join/solwise-agency/starter")
    assert closed.status_code == 404 and "not open" in text(closed)
    resale.update_plan(money["crm"], actor, agency, plan, name="Starter", monthly="49", description="", template_ref="",
                       active=True)
    env.svc.suspend_agency(agency, "test")
    paused = visitor.get("/join/solwise-agency/starter")
    assert paused.status_code == 404 and "not available" in text(paused)
    env.svc.unsuspend_agency(agency)
    billing.set_stripe(money["crm"], money["sealer"], agency, key="", webhook_secret="", markup=0)
    with env.svc.transaction() as conn:
        conn.execute("UPDATE agency_payments SET stripe_key = '', webhook_secret = '' WHERE agency_id = ?", (agency,))
    no_stripe = visitor.get("/join/solwise-agency/starter")
    assert no_stripe.status_code == 404 and "not open" in text(no_stripe)
    assert join_post(env, visitor, "/join/solwise-agency/starter").status_code == 404
    assert rows(env, "SELECT id FROM plan_signups") == []


def test_join_rate_limits_per_visitor_and_per_agency(env, site):
    _client, agency, actor, _c, money = site
    resale.create_plan(money["crm"], actor, agency, name="Starter", monthly="49", description="", template_ref="")
    visitor = env.app.test_client()
    codes = [join_post(env, visitor, "/join/solwise-agency/starter", ip="10.0.0.1").status_code for _ in range(6)]
    assert codes[:5] == [303] * 5 and codes[5] == 429
    codes = [join_post(env, env.app.test_client(), "/join/solwise-agency/starter", ip=f"10.0.1.{i}").status_code
             for i in range(30)]
    assert codes[:25] == [303] * 25 and codes[25:] == [429] * 5   # 30 an hour per agency (5 used above)


def test_webhook_route_completes_a_sign_up_once(env, site):
    _client, agency, actor, _c, money = site
    resale.create_plan(money["crm"], actor, agency, name="Starter", monthly="49", description="",
                       template_ref="pack:any_business")
    visitor = env.app.test_client()
    join_post(env, visitor, "/join/solwise-agency/starter")
    call = money["stripe"].sessions[-1]
    done = {"type": "checkout.session.completed", "data": {"object": {
        "id": call["id"], "mode": "subscription", "payment_status": "paid", "subscription": "sub_w", "invoice": "in_w",
        "metadata": call["metadata"]}}}
    for _ in range(2):
        response = visitor.post(f"/hooks/stripe/{agency}", data=json.dumps(done), headers={"Stripe-Signature": "ok"})
        assert response.status_code == 200
    assert len(rows(env, "SELECT id FROM client_accounts WHERE name = 'Sunny Dental'")) == 1
    mail = json.loads(rows(env, "SELECT payload FROM outbox WHERE channel = 'notify_email'")[0]["payload"])
    assert "http://localhost/login" in mail["body"] and "Solwise Agency" in mail["subject"]


def test_brand_page_edits_the_sign_up_link_name(env, site):
    client, agency, _actor, _c, _money = site
    page = text(client.get("/agency/brand"))
    assert 'value="solwise-agency"' in page
    no_dashes(page)
    post(env, client, "/agency/brand", op="slug", slug="bright-growth")
    assert rows(env, "SELECT slug FROM agency_slugs WHERE agency_id = ?", agency)[0]["slug"] == "bright-growth"
    assert client.post("/agency/brand", data={"op": "slug", "slug": "x-y-z"}).status_code == 403


# ---------------------------------------------------------------- 2026-11-24 independent review fixes
def test_retainer_records_what_stripe_charges_not_a_later_plan_price(w):
    done, paid = started(w)
    plan = w.rows("SELECT id FROM agency_plans")[0]["id"]
    resale.update_plan(w.crm, w.owner, w.a, plan, name="Starter", monthly="150", description="", template_ref="",
                       active=True)
    assert hook(w, done) == "joined"
    assert w.rows("SELECT monthly_cents FROM retainers")[0]["monthly_cents"] == 4900


def test_retainer_from_invoice_first_records_the_invoice_amount(w):
    done, paid = started(w)
    plan = w.rows("SELECT id FROM agency_plans")[0]["id"]
    resale.update_plan(w.crm, w.owner, w.a, plan, name="Starter", monthly="150", description="", template_ref="",
                       active=True)
    assert hook(w, paid) == "joined"
    assert w.rows("SELECT monthly_cents FROM retainers")[0]["monthly_cents"] == 4900


def test_add_usage_by_hand_counts_as_that_months_usage_invoice(w):
    usage_world(w)
    inv = billing.create_invoice(w.crm, w.owner, w.a, w.client, title="November", to_email="owner@valley.example",
                                 due_date="", lines=[{"description": "Setup", "quantity": 1, "unit_cents": 100}])
    assert billing.add_usage_lines(w.crm, w.owner, w.a, w.client, inv, month="2026-11") > 0
    made = resale.draft_usage_invoices(w.crm, w.owner, w.a, month="2026-11")
    assert all(w.rows("SELECT client_id FROM invoices WHERE id = ?", i)[0]["client_id"] != w.client for i in made)
    with pytest.raises(Invalid):   # and not twice by hand either
        other = billing.create_invoice(w.crm, w.owner, w.a, w.client, title="Again", to_email="owner@valley.example",
                                       due_date="", lines=[{"description": "X", "quantity": 1, "unit_cents": 100}])
        billing.add_usage_lines(w.crm, w.owner, w.a, w.client, other, month="2026-11")


def test_add_usage_by_hand_is_allowed_after_the_usage_draft_was_voided(w):
    usage_world(w)
    made = resale.draft_usage_invoices(w.crm, w.owner, w.a, month="2026-11")
    mine = [i for i in made if w.rows("SELECT client_id FROM invoices WHERE id = ?", i)[0]["client_id"] == w.client][0]
    billing.void_invoice(w.crm, w.owner, w.a, w.client, mine)
    inv = billing.create_invoice(w.crm, w.owner, w.a, w.client, title="November", to_email="owner@valley.example",
                                 due_date="", lines=[{"description": "Setup", "quantity": 1, "unit_cents": 100}])
    assert billing.add_usage_lines(w.crm, w.owner, w.a, w.client, inv, month="2026-11") > 0


def test_the_same_person_joining_twice_reuses_one_sign_up(w):
    make_plan(w)
    first = resale.start_signup(w.crm, w.sealer, w.stripe, "agency-a", "starter", form=FORM, base=LINK)
    second = resale.start_signup(w.crm, w.sealer, w.stripe, "agency-a", "starter", form=FORM, base=LINK)
    assert len(w.rows("SELECT id FROM plan_signups")) == 1
    assert w.stripe.sessions[0]["metadata"] == w.stripe.sessions[-1]["metadata"] and first and second


def test_someone_who_already_joined_is_told_to_sign_in(w):
    done, _paid = started(w)
    assert hook(w, done) == "joined"
    with pytest.raises(Invalid):
        resale.start_signup(w.crm, w.sealer, w.stripe, "agency-a", "starter", form=FORM, base=LINK)


def test_join_page_is_closed_when_the_agency_has_no_room(w):
    make_plan(w)
    w.crm.set_agency_limits(w.a, clients=1)
    with pytest.raises(resale.Closed):
        resale.join_view(w.crm, "agency-a", "starter")

"""Plan Builder (2026-10-20): plans snapped together from blocks, with a payback, ROI and cash need an owner can trust, and the
whole Workspace flow (kits, builder, tasks, calendar check-ins, baseline and actuals, wrap-up, compare). The engine is checked
by hand-worked cases; the browser's copy (static/plan_builder.js) is checked against it on every kit and scenario."""

from __future__ import annotations

import json
import random
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from insights_support import DECLINING
from test_financial_upload_web import FinEnv, text
from test_workspace import Model, send

from gambit.workspace import plan_kits, plan_model as pm
from gambit.workspace.store import WorkspaceStore

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
OWNER = "id-alice@test.co"


def model_with(*blocks, horizon=12, rate=10):
    model = pm.new_model(horizon=horizon)
    model["rate"] = rate
    for kind, values in blocks:
        pm.add_block(model, kind, values)
    return model


# ---------------------------------------------------------------- 1. the engine, by hand

def test_a_one_time_cost_paid_back_by_a_monthly_saving():
    # month 1: -1,200 + 200 = -1,000; +200 a month after, so the running total reaches 0 in month 6
    r = pm.compute(model_with(("one_time", {"amount": 1200, "month": 1}), ("saving", {"amount": 200, "start": 1})))
    assert [m["cum"] for m in r["months"][:6]] == [-1000, -800, -600, -400, -200, 0]
    assert r["payback"] == 6 and r["net"] == 1200 and r["roi"] == 1.0
    assert r["cash_needed"] == 1000 and r["cash_low_month"] == 1 and r["works_at"] == 0.5
    assert r["verdict"]["key"] == "strong"   # within a year and ROI >= 100 %


def test_price_change_profit_and_the_order_loss_it_can_survive():
    r = pm.compute(model_with(("price", {"revenue": 10000, "change": 5, "orders": -3.5, "margin": 60})))
    # 10,000 x (1.05 x 0.965 - 1) more sales, minus 10,000 x 40 % x -3.5 % cost of goods no longer bought = 132.50 + 140
    assert r["months"][0]["gain"] == 272.5
    price = r["beliefs"][0]
    assert price["price"] and price["needed"] == -7.69   # 5 / (60 + 5): lose up to 7.69 % of orders


def test_a_price_cut_that_loses_money_is_a_cost_not_a_negative_gain():
    r = pm.compute(model_with(("price", {"revenue": 10000, "change": -10, "orders": 2, "margin": 50})))
    assert r["total_gain"] == 0 and r["total_cost"] > 0 and r["verdict"]["key"] == "empty"


def test_a_hire_costs_wages_plus_payroll_extras():
    r = pm.compute(model_with(("hire", {"hours": 20, "pay": 20, "extras": 35, "start": 2})))
    assert r["months"][0]["cost"] == 0 and r["months"][1]["cost"] == 2340.0   # 20 x 52/12 x 20 x 1.35


def test_new_customers_stay_for_their_months_then_leave():
    r = pm.compute(model_with(("customers", {"new": 2, "sale": 60, "visits": 12, "margin": 50, "stays": 3, "win": 2})))
    # active customers: 2, 4, 4, 2, 0 ... each worth 12/12 x 60 x 50 % = 30 a month
    assert [m["gain"] for m in r["months"][:6]] == [60, 120, 120, 60, 0, 0]


def test_a_loan_moves_cash_and_only_its_interest_is_a_cost():
    model = model_with(("loan", {"amount": 12000, "rate": 0, "years": 1}), ("saving", {"amount": 100, "start": 1}))
    r = pm.compute(model)
    assert r["total_cost"] == 0 and r["months"][0]["cash"] == 12000 - 1000 + 100
    assert r["months"][-1]["cash"] == r["months"][-1]["cum"] == 1200   # repaid in full by month 12
    interest = pm.compute(model_with(("loan", {"amount": 10000, "rate": 12, "years": 1})))
    assert 540 < interest["total_cost"] < 670   # about 1 % a month on a falling balance


def test_scenarios_scale_gains_costs_and_start_speed():
    model = model_with(("sales", {"orders": 10, "sale": 100, "margin": 50, "ramp": 0}), ("monthly", {"amount": 100}))
    likely, cautious, hopeful = (pm.compute(model, s) for s in ("likely", "cautious", "hopeful"))
    assert likely["months"][0]["gain"] == 500 and cautious["months"][0]["gain"] == 350 and hopeful["months"][0]["gain"] == 600
    assert cautious["months"][0]["cost"] == 115
    assert likely["payback"] == 0   # never below zero: pays from the first month


def test_a_plan_that_never_recovers_has_no_payback():
    r = pm.compute(model_with(("one_time", {"amount": 10000}), ("saving", {"amount": 100})))
    assert r["payback"] is None and r["verdict"]["key"] == "no" and r["works_at"] > 1


def test_what_has_to_be_true_and_what_matters_most():
    model = model_with(("sales", {"orders": 20, "sale": 50, "margin": 50, "ramp": 0}), ("monthly", {"amount": 250}))
    r = pm.compute(model)
    belief = r["beliefs"][0]
    assert belief["field"] == "orders" and belief["needed"] == 10   # costs are half the gains: half the orders
    assert {l["field"] for l in r["levers"]} == {"orders", "sale", "margin"}
    assert r["levers"][0]["swing"] == pytest.approx(0.2 * 20 * 50 * 0.5 * 12)


def test_the_finance_view_discounts_later_months():
    model = model_with(("one_time", {"amount": 1000}), ("saving", {"amount": 100}), horizon=24, rate=0)
    assert pm.compute(model)["npv"] == pm.compute(model)["net"] == 1400
    model["rate"] = 10
    discounted = pm.compute(model)
    assert discounted["npv"] < 1400 and discounted["droi"] < discounted["roi"] and discounted["dpayback"] >= discounted["payback"]


def test_typed_numbers_are_cleaned_and_kept_in_range():
    block = pm.clean_block({"type": "sales", "v": {"orders": "1,200", "sale": "$49.50", "margin": "140%", "ramp": "2.7"}}, "b1")
    assert block["v"] == {"orders": 1200, "sale": 49.5, "margin": 100, "ramp": 2}
    with pytest.raises(pm.Invalid):
        pm.clean_block({"type": "rocket"}, "b2")


def test_an_edited_value_becomes_the_owners_estimate_and_is_logged_once_a_day_after_the_start():
    model, _ = plan_kits.build_kit("price", plan_kits.Figures())
    price = model["blocks"][0]
    assert price["src"]["orders"] == "typical"
    model["started"] = {"month": "2026-10"}
    for value in (-4, -5, -6):
        raw = [dict(b, v=dict(b["v"], orders=value) if b["id"] == price["id"] else b["v"]) for b in model["blocks"]]
        pm.log_changes(model, pm.merge_blocks(model, raw), "2026-10-20")
    assert model["blocks"][0]["src"]["orders"] == "estimate" and "orders" not in model["blocks"][0]["notes"]
    assert [(c["from"], c["to"]) for c in model["changes"]] == [(-3.5, -6)]


def test_every_kit_builds_and_computes_in_every_case():
    for kit in plan_kits.KITS:
        model, fields = plan_kits.build_kit(kit.id, plan_kits.Figures())
        for scenario in pm.SCENARIOS:
            result = pm.compute(model, scenario)
            assert len(result["months"]) == kit.horizon
        assert fields["title"]


def test_owner_figures_come_from_the_latest_period_and_the_sales_file():
    report = {"reporting_periods": [
        {"period_id": "p1", "status": "analyzed", "start_date": "2023-01-01", "end_date": "2023-12-31", "label": "FY2023"},
        {"period_id": "p2", "status": "analyzed", "start_date": "2024-01-01", "end_date": "2024-12-31", "label": "FY2024"}],
        "metrics": [{"id": "net_revenue.v1:p2", "status": "ok", "value": "90000"}, {"id": "gross_margin.v1:p2", "status": "ok", "value": "0.5"},
                    {"id": "net_revenue.v1:p1", "status": "ok", "value": "100000"}]}
    fig = plan_kits.figures_from(report)
    assert fig.revenue == 7500 and fig.margin == 50.0 and fig.pl_label == "Profit and loss, 2024"
    model, _ = plan_kits.build_kit("price", fig)
    price = model["blocks"][0]
    assert price["v"]["revenue"] == 7500 and price["src"]["revenue"] == "figures" and "2024" in price["notes"]["revenue"]


def test_weighted_score_prefers_the_faster_safer_plan():
    quick = model_with(("one_time", {"amount": 500}), ("saving", {"amount": 400}))
    slow = model_with(("one_time", {"amount": 5000}), ("saving", {"amount": 450}))
    assert sum(w for _, w in pm.WEIGHTS) == pytest.approx(1.0)
    assert pm.score(quick)["total"] > pm.score(slow)["total"]


def test_tracking_compares_check_ins_with_the_frozen_baseline():
    model = model_with(("one_time", {"amount": 1200}), ("saving", {"amount": 200}))
    model["started"] = {"month": "2026-09", "months": [{"t": m["t"], "cum": m["cum"]} for m in pm.compute(model)["months"]],
                        "summary": pm.headline(model)}
    model["checkins"] = [{"month": "2026-09", "gain": 150, "cost": 1300, "note": ""}, {"month": "2026-10", "gain": 260, "cost": 0, "note": ""}]
    t = pm.tracking(model)
    assert [r["t"] for r in t["rows"]] == [1, 2] and t["rows"][1]["plan_cum"] == -800
    assert t["actual_net"] == -890 and t["gap"] == -90 and t["status"] == "behind"


# ---------------------------------------------------------------- 2. the store: version 2, owner-scoped, deleted with the plan

OLD_V1 = """
CREATE TABLE settings (owner_id TEXT PRIMARY KEY, timezone TEXT NOT NULL DEFAULT '', consent_version INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
CREATE TABLE conversations (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, title TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
  use_reports INTEGER NOT NULL DEFAULT 1, use_items INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE messages (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, conversation_id TEXT, role TEXT, reply_to TEXT, body TEXT, state TEXT,
  request_key TEXT, seq INTEGER, created_at TEXT, updated_at TEXT);
CREATE TABLE ideas (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, title TEXT, description TEXT, tags TEXT, status TEXT, conversation_id TEXT,
  message_id TEXT, request_key TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE plans (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, title TEXT NOT NULL, goal TEXT NOT NULL DEFAULT '', rationale TEXT NOT NULL DEFAULT '',
  steps TEXT NOT NULL DEFAULT '[]', target_date TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'draft', idea_id TEXT, conversation_id TEXT,
  source_kind TEXT NOT NULL DEFAULT '', source_id TEXT NOT NULL DEFAULT '', source_label TEXT NOT NULL DEFAULT '', request_key TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (owner_id, request_key));
CREATE TABLE tasks (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, plan_id TEXT, title TEXT, description TEXT, status TEXT, due_date TEXT,
  minutes INTEGER, position INTEGER, request_key TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE events (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, title TEXT, kind TEXT, date TEXT, start_time TEXT, end_time TEXT, all_day INTEGER,
  timezone TEXT, notes TEXT, plan_id TEXT, task_id TEXT, conversation_id TEXT, request_key TEXT, created_at TEXT, updated_at TEXT);
PRAGMA user_version = 1;
"""


@pytest.mark.parametrize("version", [1, 2])
def test_an_older_workspace_file_gains_the_plan_models_table_and_checklists_and_keeps_its_rows(tmp_path, version):
    path = tmp_path / "workspace.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(OLD_V1.replace("user_version = 1", f"user_version = {version}"))
        conn.execute("INSERT INTO plans (id, owner_id, title, created_at, updated_at) VALUES ('plan-000001', 'o1', 'Kept', 't', 't')")
    store = WorkspaceStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        assert "plan_models" in {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert "checklist" in {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
    assert store.plan("o1", "plan-000001")["title"] == "Kept"
    assert store.save_plan_model("o1", "plan-000001", {"blocks": []}) and store.plan_model("o1", "plan-000001") == {"blocks": []}
    WorkspaceStore(path)   # opening again changes nothing


def test_a_model_is_saved_only_for_its_owner_and_goes_with_its_plan(tmp_path):
    store = WorkspaceStore(tmp_path / "w.db")
    plan, _ = store.create_plan("o1", title="Mine")
    assert not store.save_plan_model("o2", plan["id"], {"x": 1}) and store.plan_model("o1", plan["id"]) is None
    store.save_plan_model("o1", plan["id"], {"x": 1})
    assert store.plan_model("o2", plan["id"]) is None and store.plan_models("o2") == {}
    store.delete_plan("o1", plan["id"])
    assert store.plan_model("o1", plan["id"]) is None
    other, _ = store.create_plan("o1", title="Again")
    store.save_plan_model("o1", other["id"], {"x": 2})
    store.delete_owner("o1")
    assert store.plan_models("o1") == {}


# ---------------------------------------------------------------- 3. the routes, end to end

@pytest.fixture
def env(tmp_path):
    model = Model()
    env = FinEnv(tmp_path, model=model)
    env.ws = model
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def key(n=0):
    return "form-" + f"{n:02d}" + "k" * 22


def create(env, client, kit="price", n=0):
    response = client.post("/work/plans/build", data={"csrf": env.csrf(client), "kit": kit, "request_key": key(n)})
    assert response.status_code == 302, text(response)[:300]
    return response.headers["Location"].split("/")[3]


def ws():
    return WorkspaceStore()


def save_json(env, client, pid, payload):
    return client.post(f"/work/plans/{pid}/build", data={"csrf": env.csrf(client), "payload": json.dumps(payload)},
                       headers={"Accept": "application/json"})


def test_the_kits_start_from_the_owners_figures_once_reports_are_saved(env, alice):
    page = text(alice.get("/work/plans/build"))
    assert page.count('name="kit"') == len(plan_kits.KITS) and "No reports saved yet" in page
    env.upload(alice, DECLINING)
    assert "Starting from your figures: Profit and loss" in text(alice.get("/work/plans/build"))
    pid = create(env, alice, "price")
    model = ws().plan_model(OWNER, pid)
    price = model["blocks"][0]
    assert price["v"]["revenue"] == 7500 and price["v"]["margin"] == 50.0 and price["src"]["margin"] == "figures"


def test_a_kit_makes_one_plan_even_when_pressed_twice_and_the_builder_shows_the_engines_numbers(env, alice):
    pid = create(env, alice, "equipment")
    assert create(env, alice, "equipment") == pid and len(ws().plans(OWNER)) == 1
    plan = ws().plan(OWNER, pid)
    assert plan["title"] == "Buy equipment" and plan["steps"][0] == "Get three quotes" and plan["rationale"] == "Will this machine pay for itself?"
    page = text(alice.get(f"/work/plans/{pid}/build"))
    result = pm.compute(pm.clean_model(ws().plan_model(OWNER, pid)))
    assert f"Month {result['payback']}" in page and result["verdict"]["word"] in page and "What has to be true" in page
    assert page.count("data-block-template=") == len(pm.BLOCKS)


def test_autosave_updates_blocks_settings_and_the_plan_itself(env, alice):
    pid = create(env, alice, "cut")
    model = ws().plan_model(OWNER, pid)
    blocks = model["blocks"]
    blocks[0]["v"]["amount"] = 500
    blocks.append({"id": "new1", "type": "time", "v": {"hours": 2, "value": 40}, "name": "Less admin"})
    response = save_json(env, alice, pid, {"blocks": blocks, "settings": {"scenario": "cautious", "horizon": 36, "rate": 8},
                                           "plan": {"title": "Switch suppliers", "goal": "Pay less for the same flour."}})
    data = response.get_json()
    assert response.status_code == 200 and data["ok"]
    saved = data["model"]
    assert saved["horizon"] == 36 and saved["scenario"] == "cautious" and saved["rate"] == 8
    assert saved["blocks"][0]["src"]["amount"] == "estimate" and re.fullmatch(r"b\d+", saved["blocks"][-1]["id"])
    assert data["result"] == pm.compute(pm.clean_model(saved))
    plan = ws().plan(OWNER, pid)
    assert plan["title"] == "Switch suppliers" and plan["goal"] == "Pay less for the same flour."
    bad = alice.post(f"/work/plans/{pid}/build", data={"csrf": env.csrf(alice), "payload": "{not json"}, headers={"Accept": "application/json"})
    assert bad.status_code == 400 and ws().plan_model(OWNER, pid)["blocks"][0]["v"]["amount"] == 500


def test_without_javascript_the_form_adds_moves_and_removes_blocks(env, alice):
    pid = create(env, alice, "blank")
    csrf = env.csrf(alice)
    alice.post(f"/work/plans/{pid}/build", data={"csrf": csrf, "add": "sales", "title": "Weekend brunch"})
    alice.post(f"/work/plans/{pid}/build", data={"csrf": csrf, "order": ["b1"], "b.b1.type": "sales", "b.b1.orders": "30", "add": "one_time"})
    model = ws().plan_model(OWNER, pid)
    assert [b["type"] for b in model["blocks"]] == ["sales", "one_time"] and model["blocks"][0]["v"]["orders"] == 30
    assert model["blocks"][0]["v"]["sale"] == 50   # not sent, so kept
    alice.post(f"/work/plans/{pid}/build", data={"csrf": csrf, "order": ["b1", "b2"], "b.b1.type": "sales", "b.b2.type": "one_time", "up": "b2"})
    assert [b["id"] for b in ws().plan_model(OWNER, pid)["blocks"]] == ["b2", "b1"]
    alice.post(f"/work/plans/{pid}/build", data={"csrf": csrf, "order": ["b2", "b1"], "b.b1.type": "sales", "b.b2.type": "one_time", "remove": "b2"})
    assert [b["id"] for b in ws().plan_model(OWNER, pid)["blocks"]] == ["b1"]
    assert ws().plan(OWNER, pid)["title"] == "Weekend brunch"


def test_another_owner_cannot_see_or_change_a_plan_and_posts_need_csrf(env, alice):
    pid = create(env, alice, "hire")
    bob = env.signed_in("bob@test.co")
    for path in (f"/work/plans/{pid}/build",):
        assert bob.get(path).status_code == 404
    for action in ("", "/tasks", "/reviews", "/start", "/checkin", "/close", "/duplicate"):
        assert bob.post(f"/work/plans/{pid}/build{action}", data={"csrf": env.csrf(bob), "payload": "{}", "met": "yes"}).status_code == 404
    assert alice.post(f"/work/plans/{pid}/build", data={"payload": "{}"}).status_code in (400, 403)
    assert "Variant" not in json.dumps(ws().plans(OWNER)) and ws().plans("id-bob@test.co") == []


def test_milestones_become_tasks_and_check_ins_go_on_the_calendar_once(env, alice):
    pid = create(env, alice, "price")
    csrf = env.csrf(alice)
    for _ in range(2):
        alice.post(f"/work/plans/{pid}/build/tasks", data={"csrf": csrf})
        alice.post(f"/work/plans/{pid}/build/reviews", data={"csrf": csrf})
    tasks = ws().tasks(OWNER, plan_id=pid)
    assert [t["title"] for t in tasks][:1] == ["Choose which prices change"] and len(tasks) == 4
    assert all(re.fullmatch(r"\d{4}-\d{2}-(28|29|30|31)", t["due_date"]) for t in tasks)
    events = [e for e in ws().events(OWNER, "2000-01-01", "2100-01-01") if e["plan_id"] == pid]
    assert len(events) == 12 and all(e["date"].endswith("-01") and e["kind"] == "session" for e in events)


def test_starting_freezes_a_baseline_then_check_ins_show_ahead_or_behind_and_edits_are_logged(env, alice):
    pid = create(env, alice, "cut")
    csrf = env.csrf(alice)
    page = text(alice.get(f"/work/plans/{pid}/build"))
    month = re.search(r'<option value="(\d{4}-\d{2})" selected>', page).group(1)
    assert alice.post(f"/work/plans/{pid}/build/checkin", data={"csrf": csrf, "month": month, "gain": "1", "cost": "1"}).status_code == 302
    assert ws().plan_model(OWNER, pid)["checkins"] == []   # no baseline yet: refused
    alice.post(f"/work/plans/{pid}/build/start", data={"csrf": csrf, "month": month})
    model = ws().plan_model(OWNER, pid)
    assert model["started"]["month"] == month and ws().plan(OWNER, pid)["status"] == "active"
    alice.post(f"/work/plans/{pid}/build/checkin", data={"csrf": csrf, "month": month, "gain": "$50", "cost": "400", "note": "Switched"})
    alice.post(f"/work/plans/{pid}/build/checkin", data={"csrf": csrf, "month": "2099-01", "gain": "1", "cost": "1"})   # the future: refused
    model = ws().plan_model(OWNER, pid)
    assert model["checkins"] == [{"month": month, "gain": 50, "cost": 400, "note": "Switched"}]
    page = text(alice.get(f"/work/plans/{pid}/build"))
    assert "Actual so far" in page and "$50 ahead" in page   # the plan said -400 by month 1; the owner is at -350
    blocks = model["blocks"]
    blocks[0]["v"]["amount"] = 350
    save_json(env, alice, pid, {"blocks": blocks})
    assert ws().plan_model(OWNER, pid)["changes"][-1]["to"] == 350
    assert ws().plan_model(OWNER, pid)["started"]["months"] == model["started"]["months"]   # the baseline never moves


def test_wrap_up_records_the_real_roi_and_locks_the_blocks_until_reopened(env, alice):
    pid = create(env, alice, "cut")
    csrf = env.csrf(alice)
    month = re.search(r'<option value="(\d{4}-\d{2})" selected>', text(alice.get(f"/work/plans/{pid}/build"))).group(1)
    alice.post(f"/work/plans/{pid}/build/start", data={"csrf": csrf, "month": month})
    alice.post(f"/work/plans/{pid}/build/checkin", data={"csrf": csrf, "month": month, "gain": "900", "cost": "400"})
    alice.post(f"/work/plans/{pid}/build/close", data={"csrf": csrf, "met": "yes", "went_well": "Same quality", "improve": "Ask sooner"})
    closing = ws().plan_model(OWNER, pid)["closing"]
    assert closing["actual_net"] == 500 and closing["actual_roi"] == 1.25 and ws().plan(OWNER, pid)["status"] == "completed"
    assert save_json(env, alice, pid, {"blocks": []}).status_code == 400   # read-only once wrapped up
    alice.post(f"/work/plans/{pid}/build/close", data={"csrf": csrf, "reopen": "1"})
    assert ws().plan_model(OWNER, pid)["closing"] is None and ws().plan(OWNER, pid)["status"] == "active"


def test_duplicate_compare_plans_list_plan_page_and_the_assistant_all_see_the_numbers(env, alice):
    first = create(env, alice, "equipment", 1)
    second = create(env, alice, "marketing", 2)
    copy = alice.post(f"/work/plans/{first}/build/duplicate", data={"csrf": env.csrf(alice), "request_key": key(3)})
    third = copy.headers["Location"].split("/")[3]
    assert third not in (first, second) and ws().plan(OWNER, third)["title"] == "Variant of Buy equipment"
    assert ws().plan_model(OWNER, third)["blocks"] == ws().plan_model(OWNER, first)["blocks"]
    page = text(alice.get("/work/plans/compare"))
    assert page.index("Buy equipment") < page.index("Marketing push") and "Do this first" in page
    listing = text(alice.get("/work/plans"))
    assert "Pays back" in listing and "Compare plans" in listing and "Build a plan" in listing
    assert "Open the builder" in text(alice.get(f"/work/plans/{first}"))
    send(env, alice, "Which plan should I start with?")
    assert "Plan Builder estimate over 36 months" in env.ws.prompts[-1]
    assert "Pressure-test my plan" in text(alice.get(f"/work/chat?plan={first}"))


def test_what_the_owner_types_cannot_break_out_of_the_page_data(env, alice):
    pid = create(env, alice, "blank")
    save_json(env, alice, pid, {"blocks": [{"id": "x", "type": "sales", "name": "</script><script>alert(1)</script>", "v": {}}]})
    page = text(alice.get(f"/work/plans/{pid}/build"))
    data = re.search(r'id="pb-data"[^>]*>(.*?)</script>', page, re.S).group(1)
    assert "<script>alert" not in data and "\\u003c/script\\u003e" in data


def test_deleting_a_plan_deletes_its_model(env, alice):
    pid = create(env, alice, "hire")
    alice.post(f"/work/plans/{pid}/delete", data={"csrf": env.csrf(alice)})
    assert ws().plan_model(OWNER, pid) is None and alice.get(f"/work/plans/{pid}/build").status_code == 404


# ---------------------------------------------------------------- 4. the browser's engine gives the same numbers

def _cases():
    rng = random.Random(20261020)
    cases = []
    for kit in plan_kits.KITS:
        model, _ = plan_kits.build_kit(kit.id, plan_kits.Figures(margin=55.5, sale=42.25, revenue=8123.4))
        for scenario in pm.SCENARIOS:
            cases.append((model, scenario))
    for _ in range(25):   # random plans: every money block type, odd values
        model = pm.new_model(horizon=rng.choice(pm.HORIZONS))
        model["rate"] = rng.choice([0, 5, 12.5])
        for kind in rng.sample(list(pm.MONEY_TYPES), 5):
            values = {}
            for name, field_kind, default, _ in pm.BLOCKS[kind]["fields"]:
                low, high = pm._K[field_kind]
                values[name] = round(rng.uniform(max(low, -50), min(high, (default or 10) * 3 + 1)), rng.choice([0, 2]))
            pm.add_block(model, kind, values)
        cases.append((model, rng.choice(list(pm.SCENARIOS))))
    return cases


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed; the browser engine was not compared")
def test_the_browser_engine_matches_the_python_engine(tmp_path):
    cases = _cases()
    specs = {k: {"lane": v["lane"], "title": v["title"], "key": v["key"], "fields": [list(f) for f in v["fields"]]} for k, v in pm.BLOCKS.items()}
    (tmp_path / "cases.json").write_text(json.dumps({"specs": specs, "cases": [[m, s] for m, s in cases]}), encoding="utf-8")
    script = ("const pb = require(process.argv[1]); const fs = require('fs'); const d = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));"
              "process.stdout.write(JSON.stringify(d.cases.map(([m, s]) => pb.compute(m, d.specs, s))));")
    out = subprocess.run([NODE, "-e", script, str(ROOT / "src/gambit/web/static/plan_builder.js"), str(tmp_path / "cases.json")],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    browser = json.loads(out.stdout)
    for (model, scenario), js in zip(cases, browser):
        py = pm.compute(model, scenario)
        for k in ("payback", "dpayback", "cash_low_month", "verdict", "risk", "triple"):
            assert js[k] == py[k] or (k == "risk" and js[k]["level"] == py[k]["level"]), (k, js[k], py[k])
        for k in ("total_gain", "total_cost", "net", "net_12", "cash_needed", "npv"):
            assert js[k] == pytest.approx(py[k], abs=0.011), k
        for k in ("roi", "roi_12", "works_at", "droi"):
            assert (js[k] is None) == (py[k] is None) and (js[k] is None or js[k] == pytest.approx(py[k], abs=0.0002)), k
        assert [m["cum"] for m in js["months"]] == pytest.approx([m["cum"] for m in py["months"]], abs=0.011)
        assert [(b["id"], b["field"]) for b in js["beliefs"]] == [(b["id"], b["field"]) for b in py["beliefs"]]
        assert [(l["id"], l["field"]) for l in js["levers"]] == [(l["id"], l["field"]) for l in py["levers"]]
        assert {k: v["amount"] for k, v in js["effects"].items()} == pytest.approx({k: v["amount"] for k, v in py["effects"].items()}, abs=0.011)


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed; the browser's words were not compared")
def test_the_browser_words_match_the_server_words():
    from gambit.web.plan_builder import money, payback_text, roi_text, works_text
    values = [0, 7, 12.5, -3.25, 99.99, 100, 1234.5, -98765.4, 2500000]
    script = ("const pb = require(process.argv[1]); const v = JSON.parse(process.argv[2]);"
              "process.stdout.write(JSON.stringify({m: v.map(x => pb.money(x, 'USD', true)), e: v.map(x => pb.money(x, 'EUR')),"
              "r: [null, 0.5, 1.234, 12, -0.2861, -0.004].map(pb.roiText), p: [null, 0, 7].map(x => pb.paybackText(x, 24)), w: [null, 0.25, 1.5].map(pb.worksText)}));")
    out = subprocess.run([NODE, "-e", script, str(ROOT / "src/gambit/web/static/plan_builder.js"), json.dumps(values)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    js = json.loads(out.stdout)
    assert js["m"] == [money(x, "USD", sign=True) for x in values] and js["e"] == [money(x, "EUR") for x in values]
    assert js["r"] == [roi_text(x) for x in (None, 0.5, 1.234, 12, -0.2861, -0.004)] and js["r"][4] == "−29%"
    assert js["p"] == [payback_text(x, 24) for x in (None, 0, 7)] and js["w"] == [works_text(x) for x in (None, 0.25, 1.5)]


# ---------------------------------------------------------------- 5. smaller steps on tasks, the map, the chat layout

def test_a_task_breaks_into_smaller_steps_that_can_be_ticked_renamed_moved_and_removed(env, alice):
    csrf = env.csrf(alice)
    alice.post("/work/tasks/new", data={"csrf": csrf, "title": "Get three quotes", "request_key": key(7)})
    task = ws().tasks(OWNER)[0]
    url = f"/work/tasks/{task['id']}/steps"
    post = lambda **form: alice.post(url, data={"csrf": csrf, **form}, headers={"Accept": "application/json"})
    data = post(op="add", text="Write down what it must do\nAsk three suppliers").get_json()
    assert data["total"] == 2 and data["done"] == 0
    assert post(op="toggle", index="1").get_json()["done"] == 1
    post(op="rename", index="0", text="List what it must do")
    post(op="up", index="1")
    assert [(i["text"], i["done"]) for i in ws().task(OWNER, task["id"])["checklist"]] == [("Ask three suppliers", True), ("List what it must do", False)]
    assert post(op="toggle", index="9").status_code == 400 and post(op="add", text="  ").status_code == 400
    post(op="remove", index="0")
    assert ws().task(OWNER, task["id"])["checklist"] == [{"text": "List what it must do", "done": False}]
    page = text(alice.get("/work/plans?tab=tasks"))
    assert "0 of 1 step" in page and "Ask the assistant for ideas" in page
    plain = alice.post(url, data={"csrf": csrf, "op": "add", "text": "Compare totals", "next": "/work/plans"})   # without JavaScript
    assert plain.status_code == 302 and plain.headers["Location"].endswith(f"?steps={task['id']}#task-{task['id']}")
    edited = alice.post(f"/work/tasks/{task['id']}/edit", data={"csrf": csrf, "title": "Get quotes"})   # editing keeps the steps
    assert edited.status_code == 302 and len(ws().task(OWNER, task["id"])["checklist"]) == 2
    bob = env.signed_in("bob@test.co")
    assert bob.post(url, data={"csrf": env.csrf(bob), "op": "add", "text": "x"}).status_code == 404
    assert "Break this task into small, concrete steps" in text(alice.get(f"/work/chat?task={task['id']}"))


def test_kit_milestones_come_broken_down_and_their_tasks_carry_the_steps(env, alice):
    pid = create(env, alice, "hire")
    model = ws().plan_model(OWNER, pid)
    first = next(b for b in model["blocks"] if b["type"] == "milestone")
    assert first["v"]["steps"].splitlines() == list(plan_kits.SUBSTEPS["Write the job post"])
    csrf = env.csrf(alice)
    alice.post(f"/work/plans/{pid}/build/tasks", data={"csrf": csrf})
    task = next(t for t in ws().tasks(OWNER, plan_id=pid) if t["title"] == "Write the job post")
    assert [i["text"] for i in task["checklist"]] == list(plan_kits.SUBSTEPS["Write the job post"])
    blocks = model["blocks"]   # a step added to the milestone later is added to its task, once
    next(b for b in blocks if b["id"] == first["id"])["v"]["steps"] += "\nShare it with staff"
    save_json(env, alice, pid, {"blocks": blocks})
    for _ in range(2):
        alice.post(f"/work/plans/{pid}/build/tasks", data={"csrf": csrf})
    task = ws().task(OWNER, task["id"])
    assert [i["text"] for i in task["checklist"]][-1] == "Share it with staff" and len(task["checklist"]) == 4
    assert len(ws().tasks(OWNER, plan_id=pid)) == 4


def test_the_workspace_opens_on_a_map_of_the_business(env, alice):
    empty = text(alice.get("/work"))
    assert 'aria-current="page">Map of your business<' in empty and "Add your reports" in empty and "Add your profit and loss" in empty
    env.upload(alice, DECLINING, label="Harbor Bakery")
    pid = create(env, alice, "cut")
    alice.post(f"/work/plans/{pid}/build/tasks", data={"csrf": env.csrf(alice)})
    page = text(alice.get("/work"))
    assert "Harbor Bakery" in page and "$90,000.00" in page and "Of each $1 of sales" in page
    for branch in ("Money", "Sales and customers", "What stands out", "Plans", "To do", "Coming up", "Ideas"):
        assert f">{branch}<" in page, branch
    assert "Cut a cost" in page and "Pays back in month" in page and "smaller steps done" in page
    assert "What to do next" in page and "Make a plan" in page
    bob = env.signed_in("bob@test.co")
    assert "Harbor Bakery" not in text(bob.get("/work")) and "Cut a cost" not in text(bob.get("/work"))


def test_the_chat_asks_for_agreement_on_the_welcome_screen_and_keeps_the_composer_slim(env, alice):
    page = text(alice.get("/work/chat"))
    start = page[page.index('class="wk-start"'):page.index('class="wk-composer"')]
    assert 'name="consent"' in start and 'form="wk-composer"' in start and "Groq" in start
    composer = page[page.index('class="wk-composer"'):]
    assert 'name="consent"' not in composer.split("</form>")[0] and 'class="wk-ctx-chip"' in composer
    assert send(env, alice, "Plan my business priorities this week.").get_json()["ok"]   # agreeing from the welcome works
    again = text(alice.get("/work/chat"))
    assert 'name="consent"' not in again   # asked once


def test_the_plans_board_shows_columns_next_steps_and_moves_plans(env, alice):
    env.upload(alice, DECLINING, label="Harbor Bakery")
    first = create(env, alice, "equipment", 1)
    second = create(env, alice, "cut", 2)
    csrf = env.csrf(alice)
    alice.post(f"/work/plans/{first}/build/tasks", data={"csrf": csrf})
    page = text(alice.get("/work/plans"))
    for column in ("Weighing up", "Doing", "Done", "Next steps", "Could become plans"):
        assert column in page, column
    assert page.count('data-card="') == 2 and "Get three quotes" in page and "Write down what the machine must do" in page
    assert "/work/plans?tab=ideas" in page and "0/4 tasks" in page   # 2026-11-17: Ideas is a button here; the map is the Assistant's tab
    # tick the next step from the strip: the task's first smaller step
    task = next(t for t in ws().tasks(OWNER, plan_id=first) if t["title"] == "Get three quotes")
    url = f"/work/tasks/{task['id']}/steps"
    assert alice.post(url, data={"csrf": csrf, "op": "toggle", "index": "0", "done": "1"}, headers={"Accept": "application/json"}).get_json()["done"] == 1
    alice.post(url, data={"csrf": csrf, "op": "toggle", "index": "0", "done": "1"}, headers={"Accept": "application/json"})   # a second tick stays ticked
    assert ws().task(OWNER, task["id"])["checklist"][0]["done"] is True
    assert "Ask three suppliers for a price" in text(alice.get("/work/plans"))   # the strip moves on to the next step
    # move a card to Doing (as the board's drag does)
    moved = alice.post(f"/work/plans/{second}/edit", data={"csrf": csrf, "status": "active"}, headers={"Accept": "application/json"})
    assert moved.get_json() == {"ok": True, "status": "active"} and ws().plan(OWNER, second)["status"] == "active"
    bob = env.signed_in("bob@test.co")
    assert bob.post(f"/work/plans/{second}/edit", data={"csrf": env.csrf(bob), "status": "draft"}).status_code == 404
    assert "Get three quotes" not in text(bob.get("/work/plans"))


def test_the_map_links_to_the_board_and_each_plan_page_has_its_own_map(env, alice):
    pid = create(env, alice, "hire")
    alice.post(f"/work/plans/{pid}/build/tasks", data={"csrf": env.csrf(alice)})
    home = text(alice.get("/work"))
    assert "Open the Plans board" in home and "0% of tasks done" in home
    plan_page = text(alice.get(f"/work/plans/{pid}"))
    assert "Plan map" in plan_page and plan_page.count('class="wm-branch wm-task') == 4 and "0 of 4 tasks done" in plan_page
    assert "List the must-have skills" in plan_page


def test_each_plan_has_a_workflow_with_one_next_action_and_a_finished_plan_is_offered_to_wrap_up(env, alice):
    csrf = env.csrf(alice)
    # a quick plan (no builder) whose five tasks are all done: the screenshot's case
    made = alice.post("/work/plans/new", data={"csrf": csrf, "title": "May Profit Turnaround Plan", "goal": "Break even in May",
                                               "steps": "Analyse costs\nNegotiate rates\nCheaper shipping\nPromotion\nWatch cash", "request_key": key(9)})
    pid = made.headers["Location"].rsplit("/", 1)[-1]
    board = text(alice.get("/work/plans"))
    assert "Make tasks from its steps" in board and 'class="pl-flow"' in board
    alice.post(f"/work/plans/{pid}/tasks", data={"csrf": csrf})
    assert "Start: move to Doing" in text(alice.get("/work/plans"))
    for t in ws().tasks(OWNER, plan_id=pid):
        alice.post(f"/work/tasks/{t['id']}/status", data={"csrf": csrf, "status": "done"})
    board = text(alice.get("/work/plans"))
    assert "Every task in &ldquo;May Profit Turnaround Plan&rdquo; is done" in board and "Mark it done" in board
    alice.post(f"/work/plans/{pid}/edit", data={"csrf": csrf, "status": "completed", "next": "/work/plans"})
    assert ws().plan(OWNER, pid)["status"] == "completed" and "is done" not in text(alice.get("/work/plans")).split("pl-board")[0]
    # a builder plan walks Plan -> Do -> Track
    bid = create(env, alice, "cut", 10)
    assert "Make tasks from its milestones" in text(alice.get("/work/plans"))
    alice.post(f"/work/plans/{bid}/build/tasks", data={"csrf": csrf, "next": "/work/plans"})
    page = text(alice.get(f"/work/plans/{bid}"))
    assert "Now: Track" in page and "Start the plan" in page
    blank = create(env, alice, "blank", 11)
    assert "Work out the payback" in text(alice.get(f"/work/plans/{blank}"))


def test_opening_the_builder_on_a_quick_plan_keeps_its_steps_and_never_duplicates_its_tasks(env, alice):
    csrf = env.csrf(alice)
    made = alice.post("/work/plans/new", data={"csrf": csrf, "title": "Quick one", "steps": "Call suppliers\nGet quotes\nPick one",
                                               "request_key": key(12)})
    pid = made.headers["Location"].rsplit("/", 1)[-1]
    alice.post(f"/work/plans/{pid}/tasks", data={"csrf": csrf})
    page = text(alice.get(f"/work/plans/{pid}/build"))
    assert page.count('data-type="milestone"') >= 3 and 'value="Get quotes"' in page   # its steps arrive as milestones
    model = pm.new_model()
    for step in ("Call suppliers", "Get quotes", "Pick one"):
        pm.add_block(model, "milestone", {"title": step})
    pm.add_block(model, "saving", {"amount": 100})
    save_json(env, alice, pid, {"blocks": model["blocks"]})   # the first autosave
    assert ws().plan(OWNER, pid)["steps"] == ["Call suppliers", "Get quotes", "Pick one"]
    save_json(env, alice, pid, {"blocks": [b for b in ws().plan_model(OWNER, pid)["blocks"] if b["type"] != "milestone"]})
    assert ws().plan(OWNER, pid)["steps"] == ["Call suppliers", "Get quotes", "Pick one"]   # no milestones: steps kept
    save_json(env, alice, pid, {"blocks": model["blocks"]})
    alice.post(f"/work/plans/{pid}/build/tasks", data={"csrf": csrf})
    assert len(ws().tasks(OWNER, plan_id=pid)) == 3   # the builder made no second copy


def test_a_finished_plan_is_offered_to_wrap_up_even_without_a_goal_or_numbers(env, alice):
    csrf = env.csrf(alice)
    made = alice.post("/work/plans/new", data={"csrf": csrf, "title": "Title only", "request_key": key(13)})
    pid = made.headers["Location"].rsplit("/", 1)[-1]
    alice.post("/work/tasks/new", data={"csrf": csrf, "title": "Only task", "plan_id": pid, "request_key": key(14)})
    task = ws().tasks(OWNER, plan_id=pid)[0]
    alice.post(f"/work/tasks/{task['id']}/status", data={"csrf": csrf, "status": "done"})
    board = text(alice.get("/work/plans"))
    ready = board[board.index("Every task in &ldquo;Title only&rdquo;"):][:900]
    assert "Mark it done" in ready and "Work out the payback" not in ready


# ---------------------------------------------------------------- 6. review fixes (2026-10-20)

def test_time_freed_up_is_not_cash_and_a_cost_after_the_plan_ends_is_flagged():
    model = model_with(("one_time", {"amount": 3000}), ("time", {"hours": 10, "value": 30}))
    r = pm.compute(model)
    assert r["cash_needed"] == 3000 and r["months"][-1]["cash"] == -3000   # the hours saved never reach the bank
    assert r["roi"] is not None and r["net"] > 0                          # but they still count in the return
    later = pm.compute(model_with(("one_time", {"amount": 500, "month": 20}), ("saving", {"amount": 100})))
    assert later["effects"]["b1"] == {"kind": "later", "amount": 0.0, "month": 20} and later["total_cost"] == 0


def test_the_price_break_even_counts_the_plans_other_costs():
    alone = pm.compute(model_with(("price", {"revenue": 10000, "change": 5, "orders": -3.5, "margin": 60})))
    costly = pm.compute(model_with(("price", {"revenue": 10000, "change": 5, "orders": -3.5, "margin": 60}),
                                   ("one_time", {"amount": 3000})))
    price = lambda r: next(b for b in r["beliefs"] if b.get("price"))
    # 12 months: (3,000 / (12 x 10,000) - 5%) / 65% = -3.85%: less room once the menu boards are paid for
    assert price(alone)["needed"] == -7.69 and price(costly)["needed"] == -3.85


def test_an_emptied_box_counts_as_nothing_and_marketing_for_0_months_spends_nothing():
    block = pm.clean_block({"type": "one_time", "v": {"amount": "", "month": ""}}, "b1")
    assert block["v"] == {"amount": 0, "month": 1}
    r = pm.compute(model_with(("marketing", {"amount": 500, "months": 0})))
    assert r["total_cost"] == 0


def test_a_check_in_month_must_be_a_real_month(env, alice):
    pid = create(env, alice, "cut")
    csrf = env.csrf(alice)
    month = re.search(r'<option value="(\d{4}-\d{2})" selected>', text(alice.get(f"/work/plans/{pid}/build"))).group(1)
    alice.post(f"/work/plans/{pid}/build/start", data={"csrf": csrf, "month": month})
    alice.post(f"/work/plans/{pid}/build/checkin", data={"csrf": csrf, "month": month[:4] + "-21", "gain": "1", "cost": "1"})
    assert ws().plan_model(OWNER, pid)["checkins"] == [] and alice.get(f"/work/plans/{pid}/build").status_code == 200


def test_a_stale_step_click_is_refused_instead_of_changing_another_step(env, alice):
    csrf = env.csrf(alice)
    alice.post("/work/tasks/new", data={"csrf": csrf, "title": "Quotes", "request_key": key(15)})
    task = ws().tasks(OWNER)[0]
    url = f"/work/tasks/{task['id']}/steps"
    post = lambda **form: alice.post(url, data={"csrf": csrf, **form}, headers={"Accept": "application/json"})
    post(op="add", text="A\nB\nC")
    assert post(op="remove", index="1", expect="B").get_json()["total"] == 2
    stale = post(op="remove", index="1", expect="B")   # the double click: index 1 is now C
    assert stale.status_code == 400 and [i["text"] for i in ws().task(OWNER, task["id"])["checklist"]] == ["A", "C"]
    assert post(op="toggle", index="0", expect="A", done="1").get_json()["done"] == 1
    assert post(op="toggle", index="0", expect="A", done="1").get_json()["done"] == 1   # explicit: a repeat stays done


def test_the_workflow_follows_the_builder_and_compare_only_recommends_a_plan_still_to_do(env, alice):
    csrf = env.csrf(alice)
    pid = create(env, alice, "cut", 16)
    alice.post(f"/work/plans/{pid}/build/tasks", data={"csrf": csrf})
    alice.post(f"/work/plans/{pid}/edit", data={"csrf": csrf, "status": "active"})   # dragged to Doing, never started
    assert "Start the plan" in text(alice.get("/work/plans"))
    alice.post(f"/work/plans/{pid}/edit", data={"csrf": csrf, "status": "completed"})   # dropped in Done, never wrapped up
    page = text(alice.get(f"/work/plans/{pid}"))
    assert "Wrap up and record the real ROI" in page
    create(env, alice, "blank", 17)
    compare = text(alice.get("/work/plans/compare"))
    assert "Do this first" not in compare   # neither the unwrapped Done plan nor an empty one is recommended


def test_summary_sales_files_give_no_average_sale():
    from types import SimpleNamespace
    from datetime import date
    from decimal import Decimal
    upload = SimpleNamespace(kind="summary", date_from=date(2025, 1, 1), date_to=date(2025, 12, 31))
    lines = [SimpleNamespace(refund=False, amount=Decimal("40000"), order_id=None) for _ in range(12)]
    fig = plan_kits.figures_from(None, upload, lines)
    assert fig.sale is None and fig.orders is None
    detail = SimpleNamespace(kind="detail", date_from=date(2025, 1, 1), date_to=date(2025, 1, 31))
    mixed = [SimpleNamespace(refund=False, amount=Decimal("10"), order_id="A"), SimpleNamespace(refund=False, amount=Decimal("30"), order_id=None)]
    assert plan_kits.figures_from(None, detail, mixed).sale == 20   # not every line has an order id: each line is a sale

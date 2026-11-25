"""Plan Builder routes (2026-10-20): plans built from blocks with a live ROI, under ``/work/plans``.

Registered by ``register_workspace_routes`` with its helpers, so every route has the Workspace's rules: private (sign-in
first), owner-scoped through the store, CSRF and same origin on every POST, ``no-store`` responses. The model is checked by
``plan_model`` on every save and every read; the numbers shown without JavaScript come from ``plan_model.compute`` and the
page script only recalculates the same thing in the browser. Nothing here calls the network or an AI model.

Stages (the course's process groups): Start (``/work/plans/build``, a kit), Plan (the builder), Do (tasks from milestones,
check-ins on the calendar), Track (start = a frozen baseline; monthly actuals), Close (wrap-up with the real ROI)."""

from __future__ import annotations

import calendar
import json
import logging
import math
import re
import secrets
from collections.abc import Mapping
from datetime import date
from types import SimpleNamespace
from typing import Any

from flask import abort, g, jsonify, make_response, redirect, request, url_for
from werkzeug.exceptions import NotFound

from gambit.insights.patterns import report_currency
from gambit.web.areas_page import load_owner_data
from gambit.web.sales_flow import upload_currency
from gambit.workspace import actions, plan_kits, plan_model as pm
from gambit.workspace.store import LimitReached, cap_message

log = logging.getLogger(__name__)

ENDPOINTS = ("work_build_kits", "work_build_create", "work_build", "work_build_save", "work_build_start", "work_build_checkin",
             "work_build_tasks", "work_build_reviews", "work_build_close", "work_build_duplicate", "work_compare")
SYMBOLS = {"USD": "$", "CAD": "CA$", "AUD": "A$", "NZD": "NZ$", "EUR": "€", "GBP": "£", "JPY": "¥", "INR": "₹", "MXN": "MX$"}
MAX_REVIEWS = 12


# ---------------------------------------------------------------- plain words for numbers (also used by the page script)

def money(value: float | None, currency: str = "USD", *, sign: bool = False) -> str:
    if value is None:
        return "Not available"
    symbol = SYMBOLS.get(currency, currency + " ")
    whole = abs(value) >= 100 or float(value).is_integer()
    places = 0 if whole else 2
    shown = math.floor(abs(value) * 10 ** places + 0.5) / 10 ** places   # half up, as the page script rounds
    text = f"{symbol}{shown:,.{places}f}"
    if value < 0:
        return "−" + text
    return ("+" + text) if sign and value > 0 else text


def roi_text(value: float | None) -> str:
    if value is None:
        return "No cost yet"
    if value >= 10:
        return "Over 10x"
    shown = math.floor(abs(value) * 100 + 0.5)
    return ("−" if value < 0 and shown else "") + f"{shown:,.0f}%"


def payback_text(month: int | None, horizon: int) -> str:
    if month is None:
        return f"Not within {horizon} months"
    if month == 0:
        return "From the first month"
    return f"Month {month}"


def payback_phrase(month: int | None, horizon: int) -> str:
    """For a sentence: "pays back in month 7", "pays back from the first month", "doesn't pay back within 24 months"."""
    if month is None:
        return f"doesn't pay back within {horizon} months"
    return "pays back from the first month" if month == 0 else f"pays back in month {month}"


def month_words(ym: str) -> str:
    y, m = (int(x) for x in ym.split("-"))
    return f"{calendar.month_name[m]} {y}"


def add_months(ym: str, count: int) -> str:
    y, m = (int(x) for x in ym.split("-"))
    total = y * 12 + (m - 1) + count
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def amount_text(value: float, kind: str, currency: str) -> str:
    """A field's value in words: money with its symbol, a percent, or a plain number (at most one decimal)."""
    if kind == "money":
        return money(value, currency)
    text = f"{value:,.1f}".removesuffix(".0")
    return text + ("%" if kind in ("pct", "spct", "rate") else "")


def field_kind(block_type: str, name: str) -> str:
    return next(k for n, k, _, _ in pm.BLOCKS[block_type]["fields"] if n == name)


def effect_text(effect: Mapping[str, Any] | None, currency: str) -> str:
    if not effect:
        return ""
    if effect["kind"] == "once":
        return f"{money(effect['amount'], currency)} once"
    if effect["kind"] == "later":
        return f"Month {effect['month']}: after the plan ends"
    if effect["kind"] == "loan":
        return f"{money(effect['amount'], currency)} in, {money(effect['interest'], currency)} interest"
    return f"{money(effect['amount'], currency, sign=True)} a month"


def works_text(works_at: float | None) -> str:
    if works_at is None:
        return "Add a gain and a cost"
    share = f"{math.floor(works_at * 100 + 0.5):,.0f}%"
    return f"Works at {share} of your gains" if works_at <= 1 else f"Needs {share} of your gains"


def belief_text(belief: Mapping[str, Any], blocks: Mapping[str, Mapping[str, Any]], currency: str) -> str:
    block = blocks[belief["id"]]
    title = pm.block_title(block)
    if belief.get("price"):
        text = (f"{title}: the whole plan still pays if orders fall by no more than {abs(belief['needed']):,.1f}% "
                f"(you expect {belief['value']:,.1f}%).") if belief["needed"] < 0 else (
                f"{title}: orders must grow by at least {belief['needed']:,.1f}% for the whole plan to pay "
                f"(you expect {belief['value']:,.1f}%).")
        return text.replace(".0%", "%")
    label = pm.field_label(block["type"], belief["field"])
    kind = field_kind(block["type"], belief["field"])
    if belief["covered"]:
        return f"{title}: your other gains already cover the costs, even without this."
    return (f"{title}: at least {amount_text(belief['needed'], kind, currency)} {label} "
            f"(you expect {amount_text(belief['value'], kind, currency)}).")


def lever_text(lever: Mapping[str, Any], blocks: Mapping[str, Mapping[str, Any]], currency: str) -> str:
    block = blocks[lever["id"]]
    return (f"{pm.block_title(block)}, {pm.field_label(block['type'], lever['field'])}: 20% either way moves the net gain by "
            f"{money(abs(lever['swing']), currency)}")


def sentence_parts(block_type: str) -> list[tuple[str, str]]:
    """A block's sentence split into text and inputs: [("text", "Win "), ("field", "orders"), ...]."""
    parts: list[tuple[str, str]] = []
    rest = pm.BLOCKS[block_type]["sentence"]
    while rest:
        start = rest.find("{")
        if start < 0:
            parts.append(("text", rest))
            break
        end = rest.index("}", start)
        if start:
            parts.append(("text", rest[:start]))
        parts.append(("field", rest[start + 1:end]))
        rest = rest[end + 1:]
    return parts


def chart(result: Mapping[str, Any], planned: list[Mapping[str, Any]] | None = None,
          actual: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """An SVG path for the running total (and the cash line), scaled to one box, with the zero line and the payback month."""
    width, height, pad = 640, 220, 14
    series = [m["cum"] for m in result["months"]]
    cash = [m["cash"] for m in result["months"]]
    every = series + cash + [m["cum"] for m in planned or []] + [a["cum"] for a in actual or []] + [0.0]
    top, bottom = max(every), min(every)
    span = (top - bottom) or 1.0
    count = max(1, len(series))

    def x(t: float) -> float:
        return round(pad + (width - 2 * pad) * (t - 0.5) / count, 1)

    def y(v: float) -> float:
        return round(pad + (height - 2 * pad) * (top - v) / span, 1)

    def path(points: list[tuple[float, float]]) -> str:
        return " ".join(("M" if i == 0 else "L") + f"{px},{py}" for i, (px, py) in enumerate(points))

    line = path([(x(i + 1), y(v)) for i, v in enumerate(series)])
    area = line + f" L{x(count)},{y(0)} L{x(1)},{y(0)} Z" if series else ""
    payback = result.get("payback")
    return {"width": width, "height": height, "zero": y(0.0), "line": line, "area": area,
            "cash": path([(x(i + 1), y(v)) for i, v in enumerate(cash)]) if any(c != s for c, s in zip(cash, series)) else "",
            "planned": path([(x(m["t"]), y(m["cum"])) for m in planned or []]),
            "actual": path([(x(a["t"]), y(a["cum"])) for a in actual or []]),
            "actual_dots": [{"x": x(a["t"]), "y": y(a["cum"])} for a in actual or []],
            "payback_x": x(payback) if payback else None,
            "ticks": [{"x": x(t), "label": f"{t}"} for t in range(1, count + 1) if t == 1 or t % 6 == 0],
            "top": money(top), "bottom": money(bottom) if bottom < 0 else ""}


def register_plan_builder_routes(app: Any, h: SimpleNamespace) -> None:
    """``h``: the Workspace's helpers (auth_on, disabled_page, page, post_guard, store, check_id, form_key, owner_tz, flash,
    error_or_back, wants_json, no_store, notice, books, sales_store, today)."""

    def owner_figures(owner: str) -> plan_kits.Figures:
        try:
            data = load_owner_data(owner, "", "", books=h.books, sales_store=h.sales_store)
        except NotFound:
            return plan_kits.Figures()
        currency = report_currency(data.report) if data.report is not None else (
            upload_currency(data.upload) if data.upload is not None else "USD")
        try:
            return plan_kits.figures_from(data.report, data.upload, data.lines, currency)
        except Exception as exc:   # a report Solwise cannot read for this is skipped, never a failed page
            log.warning("Plan Builder: figures were not read (%s)", type(exc).__name__)
            return plan_kits.Figures(currency=currency)

    def load(owner: str, pid: str) -> tuple[dict[str, Any], dict[str, Any], bool]:
        plan = h.store().plan(owner, h.check_id(pid))
        if plan is None:
            abort(404)
        raw = h.store().plan_model(owner, pid)
        if raw is None:   # a plan made without the builder: its own steps become milestones, so nothing it had is lost
            model = pm.new_model(currency=owner_figures(owner).currency)
            for step in plan["steps"][:pm.MAX_BLOCKS]:
                pm.add_block(model, "milestone", {"title": step[:200], "month": 1})
            return plan, model, False
        return plan, pm.clean_model(raw), True

    def this_month() -> str:
        return h.today().strftime("%Y-%m")

    def sync_plan(owner: str, plan: Mapping[str, Any], model: Mapping[str, Any], fields: Mapping[str, Any] | None = None) -> None:
        """The Workspace plan mirrors the model: its steps are the milestones in month order."""
        milestones = sorted((b for b in model["blocks"] if b["type"] == "milestone" and b["v"]["title"]), key=lambda b: b["v"]["month"])
        merged = {**plan, **(fields or {})}
        if milestones:   # with no milestones the plan keeps the steps it has: a save never blanks them
            merged["steps"] = "\n".join(b["v"]["title"] for b in milestones)
        h.store().update_plan(owner, plan["id"], **actions.plan_fields(merged))

    def view(owner: str, plan: Mapping[str, Any], model: dict[str, Any]) -> dict[str, Any]:
        result = pm.compute(model)
        scenarios = {key: pm.compute(model, key) for key in pm.SCENARIOS}
        track = pm.tracking(model)
        tasks = h.store().tasks(owner, plan_id=plan["id"])
        return {"result": result, "scenarios": scenarios, "track": track,
                "chart": chart(result, (track or {}).get("planned"), (track or {}).get("rows")),
                "tasks_made": sum(1 for t in tasks), "tasks_done": sum(1 for t in tasks if t["status"] == "done")}

    def fmt() -> dict[str, Any]:
        return {"money": money, "roi_text": roi_text, "payback_text": payback_text, "payback_phrase": payback_phrase, "month_words": month_words,
                "effect_text": effect_text, "works_text": works_text, "belief_text": belief_text, "lever_text": lever_text,
                "sentence_parts": sentence_parts, "field_kind": field_kind, "amount_text": amount_text}

    # ---------------------------------------------------------------- start: kits

    @app.get("/work/plans/build", endpoint="work_build_kits")
    def work_build_kits() -> Any:
        if not h.auth_on():
            return h.disabled_page()
        owner = g.user.id
        figures = owner_figures(owner)
        idea = h.store().idea(owner, request.args.get("idea", "")) if request.args.get("idea") else None
        return h.page("work_build_kits.html", kits=plan_kits.KITS, figures=figures, idea=idea, notice=h.notice(), **fmt())

    @app.post("/work/plans/build", endpoint="work_build_create")
    def work_build_create() -> Any:
        if not h.auth_on():
            return h.disabled_page()
        h.post_guard()
        owner = g.user.id
        kit = str(request.form.get("kit", ""))
        if kit not in plan_kits.KIT_IDS:
            return h.error_or_back({"kit": "Choose one of the starting points."}, url_for("work_build_kits"))
        key = h.form_key(request.form.get("request_key")) or "form-" + secrets.token_urlsafe(18)
        existing = h.store().by_request_key("plans", owner, key)
        if existing is not None:   # a double click or a retried request opens the plan it already made
            return redirect(url_for("work_build", pid=existing["id"]))
        figures = owner_figures(owner)
        model, fields = plan_kits.build_kit(kit, figures)
        idea = h.store().idea(owner, str(request.form.get("idea_id") or "")) if request.form.get("idea_id") else None
        if idea is not None:
            fields = {"title": idea["title"][:160], "goal": fields["goal"] or idea["description"][:400]}
        try:
            saved = actions.execute(h.store(), owner, "plan", {**fields, "rationale": plan_kits.KIT_IDS[kit].question},
                                    request_key=key, default_tz=h.owner_tz(), links={"idea_id": idea["id"] if idea else None})
        except (actions.Invalid, LimitReached, KeyError) as error:
            return h.error_or_back({"plan": cap_message(error, "That plan could not be made.")}, url_for("work_build_kits"))
        plan = saved.items[0]
        h.store().save_plan_model(owner, plan["id"], model)
        sync_plan(owner, plan, model)
        return redirect(url_for("work_build", pid=plan["id"]))

    # ---------------------------------------------------------------- plan: the builder

    @app.get("/work/plans/<pid>/build", endpoint="work_build")
    def work_build(pid: str) -> Any:
        if not h.auth_on():
            return h.disabled_page()
        owner = g.user.id
        plan, model, saved = load(owner, pid)
        figures = owner_figures(owner)
        symbol = SYMBOLS.get(model["currency"], model["currency"] + " ")
        specs = {k: {"lane": v["lane"], "title": v["title"], "key": v["key"], "sentence": v["sentence"],
                     "fields": [list(f) for f in v["fields"]]} for k, v in pm.BLOCKS.items()}
        parts = view(owner, plan, model)
        track = parts["track"] or {}
        payload = json.dumps({"model": model, "specs": specs, "currency": model["currency"], "symbol": symbol,
                              "planned": track.get("planned") or [], "actual": track.get("rows") or [],
                              "closed": bool(model.get("closing"))}, ensure_ascii=False)
        # the JSON sits inside a <script> element: no "<" may close it, whatever the owner typed
        payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
        return h.page("work_build.html", plan=plan, model=model, saved=saved, figures=figures, specs=pm.BLOCKS, symbol=symbol,
                      defaults={k: pm.default_values(k) for k in pm.BLOCKS}, blockmap={b["id"]: b for b in model["blocks"]},
                      lanes=(("why", "Why", "The goal and what's in and out."), ("in", "Money in", "What you expect to gain."),
                             ("out", "Money out", "What it will cost."), ("how", "How", "Milestones and risks.")),
                      scenario_words=pm.SCENARIO_WORDS, horizons=pm.HORIZONS, this_month=this_month(),
                      month_options=[add_months(this_month(), i) for i in range(-2, 3)], add_months=add_months,
                      payload=payload, notice=h.notice(), **parts, **fmt())

    def form_blocks(form: Mapping[str, Any], model: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The no-JavaScript form: ``order`` lists block ids, ``b.<id>.<field>`` their values."""
        out = []
        for block_id in request.form.getlist("order"):
            kind = str(form.get(f"b.{block_id}.type", ""))
            if kind not in pm.BLOCKS:
                continue
            old = next((b for b in model["blocks"] if b["id"] == block_id and b["type"] == kind), None)
            given = {name: form.get(f"b.{block_id}.{name}") for name, *_ in pm.BLOCKS[kind]["fields"] if f"b.{block_id}.{name}" in form}
            values = {**(old["v"] if old else {}), **given}   # a field the form did not send keeps its saved value
            out.append({"id": block_id, "type": kind, "name": form.get(f"b.{block_id}.name", ""), "v": values,
                        "src": dict(old["src"]) if old else {}, "notes": dict(old["notes"]) if old else {}})
        return out

    @app.post("/work/plans/<pid>/build", endpoint="work_build_save")
    def work_build_save(pid: str) -> Any:
        if not h.auth_on():
            return h.disabled_page()
        h.post_guard()
        owner = g.user.id
        plan, model, _ = load(owner, pid)
        if model.get("closing"):
            return h.error_or_back({"plan": "This plan is wrapped up; duplicate it to try a variant."}, url_for("work_build", pid=pid))
        try:
            if request.form.get("payload"):
                try:
                    data = json.loads(request.form["payload"])
                except ValueError:
                    raise pm.Invalid({"payload": "The plan could not be read."}) from None
                if not isinstance(data, Mapping):
                    raise pm.Invalid({"payload": "The plan could not be read."})
                raw_blocks = data.get("blocks")
                settings = data.get("settings") if isinstance(data.get("settings"), Mapping) else {}
                plan_fields = data.get("plan") if isinstance(data.get("plan"), Mapping) else None
            else:
                raw_blocks = form_blocks(request.form, model)
                settings = request.form
                plan_fields = {k: request.form[k] for k in ("title", "goal", "target_date") if k in request.form} or None
            changes = pm.merge_blocks(model, raw_blocks)
            pm.clean_settings(model, settings)
            if not request.form.get("payload"):   # the form's own buttons: add, remove, move
                add, remove = request.form.get("add", ""), request.form.get("remove", "")
                if add in pm.BLOCKS:
                    block = pm.add_block(model, add)
                    changes.append({"key": f"{block['id']}:added", "what": f"Added {pm.block_title(block)}", "from": None, "to": None})
                if remove:
                    gone = next((b for b in model["blocks"] if b["id"] == remove), None)
                    model["blocks"] = [b for b in model["blocks"] if b["id"] != remove]
                    if gone is not None and pm.BLOCKS[gone["type"]]["lane"] in ("in", "out"):
                        changes.append({"key": f"{remove}:removed", "what": f"Removed {pm.block_title(gone)}", "from": None, "to": None})
                for direction in ("up", "down"):
                    moving = request.form.get(direction, "")
                    index = next((i for i, b in enumerate(model["blocks"]) if b["id"] == moving), None)
                    if index is not None:
                        other = index - 1 if direction == "up" else index + 1
                        if 0 <= other < len(model["blocks"]):
                            model["blocks"][index], model["blocks"][other] = model["blocks"][other], model["blocks"][index]
            pm.log_changes(model, changes, h.today().isoformat())
            fields = None
            if plan_fields is not None:
                fields = actions.plan_fields({**plan, **{k: v for k, v in plan_fields.items() if k in ("title", "goal", "target_date")}})
        except (pm.Invalid, actions.Invalid) as error:
            return h.error_or_back(error.errors, url_for("work_build", pid=pid))
        h.store().save_plan_model(owner, pid, model)
        sync_plan(owner, plan, model, fields)
        if h.wants_json():
            result = pm.compute(model)
            return h.no_store(jsonify({"ok": True, "model": model, "result": result}))
        return redirect(url_for("work_build", pid=pid) + "#blocks")

    # ---------------------------------------------------------------- do: tasks and check-ins on the calendar

    def due_for(model: Mapping[str, Any], month: int) -> str:
        start = (model.get("started") or {}).get("month") or this_month()
        ym = add_months(start, int(month) - 1)
        y, m = (int(x) for x in ym.split("-"))
        return date(y, m, calendar.monthrange(y, m)[1]).isoformat()

    @app.post("/work/plans/<pid>/build/tasks", endpoint="work_build_tasks")
    def work_build_tasks(pid: str) -> Any:
        """One task per milestone, due at the end of its month. Repeating it adds nothing twice (one key per milestone)."""
        if not h.auth_on():
            return h.disabled_page()
        h.post_guard()
        owner = g.user.id
        plan, model, _ = load(owner, pid)
        milestones = [b for b in model["blocks"] if b["type"] == "milestone" and b["v"]["title"]]
        if not milestones:
            return h.error_or_back({"milestones": "Add a milestone first."}, url_for("work_build", pid=pid))
        made = added = 0
        titles = {t["title"].casefold() for t in h.store().tasks(owner, plan_id=pid)}
        for position, block in enumerate(sorted(milestones, key=lambda b: b["v"]["month"])):
            steps = actions.checklist_items(block["v"].get("steps", ""))
            key = f"build:{pid}:{block['id']}"
            existing = h.store().by_request_key("tasks", owner, key)
            if existing is not None:   # already a task: only the smaller steps it does not have yet are added
                have = {i["text"] for i in existing.get("checklist") or []}
                new = [i for i in steps if i["text"] not in have]
                if new:
                    h.store().update_task(owner, existing["id"], checklist=actions.checklist_items((existing.get("checklist") or []) + new))
                    added += len(new)
                continue
            if block["v"]["title"].casefold() in titles:   # a task of that name already exists (e.g. made from the plan's steps)
                continue
            try:   # one key per milestone block, so a repeat (or a reordered plan) never makes a second task
                fields = actions.task_fields({"title": block["v"]["title"], "due_date": due_for(model, block["v"]["month"]),
                                              "checklist": steps})
                _, created = h.store().create_task(owner, key, **fields, plan_id=pid, position=position)
            except (actions.Invalid, LimitReached):
                continue
            made += created
        h.flash(f"{made} task{'s' if made != 1 else ''} made from your milestones, with their smaller steps." if made
                else f"Every milestone already has a task; {added} new smaller step{'s' if added != 1 else ''} added." if added
                else "Every milestone already has a task. Nothing was added twice.")
        if request.form.get("next") == "/work/plans":   # pressed on the Plans board: stay there
            return redirect(url_for("work_plans"))
        return redirect(url_for("work_build", pid=pid) + "#do")

    @app.post("/work/plans/<pid>/build/reviews", endpoint="work_build_reviews")
    def work_build_reviews(pid: str) -> Any:
        """A 30-minute check-in on the first of each month (up to a year), to enter last month's actuals."""
        if not h.auth_on():
            return h.disabled_page()
        h.post_guard()
        owner = g.user.id
        plan, model, _ = load(owner, pid)
        start = (model.get("started") or {}).get("month") or this_month()
        count = min(MAX_REVIEWS, int(model["horizon"]))
        made = 0
        for i in range(1, count + 1):
            ym = add_months(start, i)
            data = {"title": f"Plan check-in: {plan['title']}"[:160], "date": f"{ym}-01", "start_time": "09:00", "end_time": "09:30",
                    "kind": "session", "notes": f"Enter {month_words(add_months(ym, -1))}'s actual gain and cost in the Plan Builder."}
            try:
                saved = actions.execute(h.store(), owner, "event", data, request_key=f"build:{pid}:review:{ym}", default_tz=h.owner_tz(),
                                        links={"plan_id": pid})
            except (actions.Invalid, LimitReached):
                continue
            made += saved.created
        h.flash(f"{made} monthly check-in{'s' if made != 1 else ''} added to your Solwise calendar." if made
                else "Your check-ins are already on the calendar. Nothing was added twice.")
        return redirect(url_for("work_build", pid=pid) + "#do")

    # ---------------------------------------------------------------- track: baseline and actuals

    @app.post("/work/plans/<pid>/build/start", endpoint="work_build_start")
    def work_build_start(pid: str) -> Any:
        if not h.auth_on():
            return h.disabled_page()
        h.post_guard()
        owner = g.user.id
        plan, model, _ = load(owner, pid)
        if model.get("started"):
            h.flash("This plan has already started.")
            return redirect(url_for("work_build", pid=pid) + "#track")
        month = str(request.form.get("month") or this_month())
        allowed = [add_months(this_month(), i) for i in range(-2, 3)]
        if month not in allowed:
            return h.error_or_back({"month": "Choose a start month from two months ago to two months ahead."}, url_for("work_build", pid=pid))
        result = pm.compute(model, "likely")
        model["started"] = {"month": month, "at": h.today().isoformat(), "months": [{"t": m["t"], "cum": m["cum"]} for m in result["months"]],
                            "summary": pm.headline(model)}
        h.store().save_plan_model(owner, pid, model)
        h.store().update_plan(owner, pid, status="active")
        h.flash(f"Plan started in {month_words(month)}. Today's numbers are saved as the baseline to compare against.")
        return redirect(url_for("work_build", pid=pid) + "#track")

    @app.post("/work/plans/<pid>/build/checkin", endpoint="work_build_checkin")
    def work_build_checkin(pid: str) -> Any:
        if not h.auth_on():
            return h.disabled_page()
        h.post_guard()
        owner = g.user.id
        plan, model, _ = load(owner, pid)
        started = model.get("started")
        if not started:
            return h.error_or_back({"start": "Start the plan first, so there is a baseline to compare with."}, url_for("work_build", pid=pid))
        month = str(request.form.get("month") or "")
        try:   # a real month (01-12) only
            index = pm.month_index(started["month"], month) if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month) else 0
        except ValueError:
            index = 0
        if index < 1 or index > 60 or month > this_month():
            return h.error_or_back({"month": "Choose a month from the plan's start to this month."}, url_for("work_build", pid=pid) + "#track")
        if request.form.get("delete") == "1":
            model["checkins"] = [c for c in model["checkins"] if c["month"] != month]
        else:
            gain = pm.number(request.form.get("gain"), "money", 0)
            cost = pm.number(request.form.get("cost"), "money", 0)
            note = " ".join(str(request.form.get("note") or "").split())[:200]
            model["checkins"] = [c for c in model["checkins"] if c["month"] != month] + [{"month": month, "gain": gain, "cost": cost, "note": note}]
            model["checkins"].sort(key=lambda c: c["month"])
            del model["checkins"][pm.MAX_CHECKINS:]
        h.store().save_plan_model(owner, pid, model)
        h.flash(f"{month_words(month)} saved." if request.form.get("delete") != "1" else f"{month_words(month)} removed.")
        return redirect(url_for("work_build", pid=pid) + "#track")

    # ---------------------------------------------------------------- close

    @app.post("/work/plans/<pid>/build/close", endpoint="work_build_close")
    def work_build_close(pid: str) -> Any:
        if not h.auth_on():
            return h.disabled_page()
        h.post_guard()
        owner = g.user.id
        plan, model, _ = load(owner, pid)
        if request.form.get("reopen") == "1":
            model["closing"] = None
            h.store().save_plan_model(owner, pid, model)
            h.store().update_plan(owner, pid, status="active" if model.get("started") else "draft")
            h.flash("Plan reopened.")
            return redirect(url_for("work_build", pid=pid) + "#close")
        met = request.form.get("met", "")
        if met not in ("yes", "partly", "no"):
            return h.error_or_back({"met": "Say whether the goal was met."}, url_for("work_build", pid=pid) + "#close")
        track = pm.tracking(model)
        model["closing"] = {"met": met, "at": h.today().isoformat(),
                            "went_well": " ".join(str(request.form.get("went_well") or "").split())[:600],
                            "improve": " ".join(str(request.form.get("improve") or "").split())[:600],
                            "actual_net": track["actual_net"] if track else None, "actual_roi": track["roi"] if track else None,
                            "months": len(track["rows"]) if track else 0}
        h.store().save_plan_model(owner, pid, model)
        h.store().update_plan(owner, pid, status="completed")
        h.flash("Plan wrapped up. Its result and lessons are saved with it.")
        return redirect(url_for("work_build", pid=pid) + "#close")

    @app.post("/work/plans/<pid>/build/duplicate", endpoint="work_build_duplicate")
    def work_build_duplicate(pid: str) -> Any:
        """A copy to try a variant: the same blocks and settings, not started, no actuals."""
        if not h.auth_on():
            return h.disabled_page()
        h.post_guard()
        owner = g.user.id
        plan, model, _ = load(owner, pid)
        key = h.form_key(request.form.get("request_key")) or "form-" + secrets.token_urlsafe(18)
        existing = h.store().by_request_key("plans", owner, key)
        if existing is not None:
            return redirect(url_for("work_build", pid=existing["id"]))
        try:
            saved = actions.execute(h.store(), owner, "plan", {"title": ("Variant of " + plan["title"])[:160], "goal": plan["goal"],
                                                                "rationale": plan["rationale"], "target_date": plan["target_date"]},
                                    request_key=key, default_tz=h.owner_tz(), links={"idea_id": plan["idea_id"]})
        except (actions.Invalid, LimitReached, KeyError) as error:
            return h.error_or_back({"plan": cap_message(error, "That copy could not be made.")}, url_for("work_build", pid=pid))
        copy = {**model, "started": None, "checkins": [], "changes": [], "closing": None}
        new_plan = saved.items[0]
        h.store().save_plan_model(owner, new_plan["id"], copy)
        sync_plan(owner, new_plan, copy)
        h.flash("Copied. Change anything here; the original is untouched.")
        return redirect(url_for("work_build", pid=new_plan["id"]))

    # ---------------------------------------------------------------- compare (the course's weighted scoring)

    @app.get("/work/plans/compare", endpoint="work_compare")
    def work_compare() -> Any:
        if not h.auth_on():
            return h.disabled_page()
        owner = g.user.id
        models = h.store().plan_models(owner)
        rows = []
        for plan in h.store().plans(owner, statuses=("draft", "active", "completed")):
            if plan["id"] not in models:
                continue
            model = pm.clean_model(models[plan["id"]])
            head = pm.headline(model)
            rows.append({"plan": plan, "head": head, "score": pm.score(model, head), "currency": model["currency"]})
        rows.sort(key=lambda r: (-r["score"]["total"], r["plan"]["title"]))
        # "Do this first" only for a plan still to do that brings something in and pays back
        first = next((r["plan"]["id"] for r in rows if r["plan"]["status"] != "completed"
                      and r["head"]["verdict"]["key"] not in ("empty", "no")), None)
        return h.page("work_compare.html", rows=rows, first_id=first if len(rows) > 1 else None, weights=pm.WEIGHTS, notice=h.notice(), **fmt())


def headlines(store: Any, owner: str) -> dict[str, dict[str, Any]]:
    """Each modelled plan's headline numbers (for the Plans list, the plan page and the assistant's context)."""
    out = {}
    for plan_id, raw in store.plan_models(owner).items():
        try:
            model = pm.clean_model(raw)
            out[plan_id] = {**pm.headline(model), "currency": model["currency"], "started": bool(model.get("started")),
                            "blocks": len(model["blocks"]), "closed": bool(model.get("closing")),
                            "actual_net": (model.get("closing") or {}).get("actual_net"), "actual_roi": (model.get("closing") or {}).get("actual_roi"),
                            "met": (model.get("closing") or {}).get("met", ""),
                            "milestones": sum(1 for b in model["blocks"] if b["type"] == "milestone" and b["v"]["title"])}
        except Exception as exc:
            log.warning("Plan Builder: a model could not be read (%s)", type(exc).__name__)
    return out

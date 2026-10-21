"""The Plan Builder's model and calculation (2026-10-20). Pure: no I/O, no clock, no network.

A plan model is a list of blocks the owner snaps together. Money blocks give a monthly gain (extra gross profit) or a monthly
cost; plan blocks (scope, milestone, risk) give structure. ``compute`` turns a model into a month-by-month projection and the
numbers an owner judges a decision by: payback month, net gain, ROI, cash needed up front, the share of the expected gains the
plan still works at, the inputs that matter most, and the course's finance view (NPV, discounted ROI and payback).

``static/plan_builder.js`` is a line-by-line port of ``compute`` for live recalculation in the browser; the Python result is the
one saved and shown without JavaScript, and ``tests/test_plan_builder.py`` checks the two agree. Both use floats in the same
order of operations and ``r2`` (round half up, like JavaScript's ``Math.round``), so they give the same cents."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

MODEL_VERSION = 1
HORIZONS = (12, 24, 36)
SCENARIOS = {"likely": (1.0, 1.0, 1.0), "cautious": (0.7, 1.15, 1.5), "hopeful": (1.2, 1.0, 0.75)}   # gains x, costs x, ramps x
SCENARIO_WORDS = {"cautious": "Cautious", "likely": "Likely", "hopeful": "Hopeful"}
LEVELS = ("low", "medium", "high")
MAX_BLOCKS = 40
MAX_CHECKINS = 60
MAX_CHANGES = 60
LEVER_STEP = 0.2
WEEKS_PER_MONTH = 52 / 12

# field kinds: money, num (a count or rate), pct, month (1..36, a month of the plan), span (0..120 months, 0 = ongoing),
# text (one line), lines (several lines), level (low / medium / high)
_K = {"money": (0, 10_000_000), "num": (0, 1_000_000), "pct": (0, 100), "spct": (-100, 500), "month": (1, 36), "span": (0, 120),
      "ramp": (0, 36), "rate": (0, 60), "years": (1, 30), "hours": (0, 168)}

# type -> lane, title, fields [(name, kind, default, label)], the sentence it reads as, and its key input for "what has to be true"
BLOCKS: dict[str, dict[str, Any]] = {
    "sales": {"lane": "in", "title": "Extra sales", "key": "orders", "fields": [
        ("orders", "num", 10, "orders a month"), ("sale", "money", 50, "average sale"), ("margin", "pct", 60, "gross margin %"),
        ("ramp", "ramp", 3, "months to full speed")],
        "sentence": "Win {orders} more orders a month at {sale} each, keeping {margin}% as gross profit, at full speed by month {ramp}."},
    "customers": {"lane": "in", "title": "New customers", "key": "new", "fields": [
        ("new", "num", 4, "new customers a month"), ("sale", "money", 50, "average sale"), ("visits", "num", 4, "visits a year"),
        ("margin", "pct", 60, "gross margin %"), ("stays", "span", 12, "months a customer stays"),
        ("win", "span", 0, "months you win them (0 = whole plan)")],
        "sentence": "Win {new} new customers a month who spend {sale} a visit, {visits} times a year, for {stays} months, at {margin}% gross margin."},
    "price": {"lane": "in", "title": "Price change", "key": "", "fields": [
        ("revenue", "money", 10000, "monthly sales affected"), ("change", "spct", 5, "price change %"),
        ("orders", "spct", -3.5, "change in orders %"), ("margin", "pct", 60, "gross margin %")],
        "sentence": "Change prices by {change}% on {revenue} of monthly sales, expecting orders to change by {orders}%, at {margin}% gross margin."},
    "product": {"lane": "in", "title": "New product or service", "key": "units", "fields": [
        ("units", "num", 20, "sold a month"), ("price", "money", 40, "price"), ("unit_cost", "money", 15, "cost to make or buy each"),
        ("ramp", "ramp", 3, "months to full speed")],
        "sentence": "Sell {units} a month at {price}, costing {unit_cost} each, at full speed by month {ramp}."},
    "saving": {"lane": "in", "title": "Cost saving", "key": "amount", "fields": [
        ("amount", "money", 200, "saved a month"), ("start", "month", 1, "from month")],
        "sentence": "Save {amount} a month from month {start}."},
    "time": {"lane": "in", "title": "Time freed up", "key": "hours", "fields": [
        ("hours", "hours", 5, "hours a week"), ("value", "money", 30, "what an hour is worth")],
        "sentence": "Free up {hours} hours a week, each worth {value} to the business."},
    "one_time": {"lane": "out", "title": "One-time cost", "key": "", "fields": [
        ("amount", "money", 5000, "amount"), ("month", "month", 1, "paid in month")],
        "sentence": "Pay {amount} once, in month {month}."},
    "monthly": {"lane": "out", "title": "Monthly cost", "key": "", "fields": [
        ("amount", "money", 300, "a month"), ("start", "month", 1, "from month"), ("months", "span", 0, "for months (0 = ongoing)")],
        "sentence": "Pay {amount} a month from month {start}, for {months} months (0 = ongoing)."},
    "hire": {"lane": "out", "title": "New hire", "key": "", "fields": [
        ("hours", "hours", 20, "hours a week"), ("pay", "money", 20, "hourly pay"), ("extras", "pct", 35, "payroll extras %"),
        ("start", "month", 1, "from month")],
        "sentence": "Hire someone for {hours} hours a week at {pay} an hour, plus {extras}% payroll extras, from month {start}."},
    "marketing": {"lane": "out", "title": "Marketing spend", "key": "", "fields": [
        ("amount", "money", 500, "a month"), ("start", "month", 1, "from month"), ("months", "span", 6, "for months")],
        "sentence": "Spend {amount} a month on marketing from month {start}, for {months} months."},
    "loan": {"lane": "out", "title": "Loan", "key": "", "fields": [
        ("amount", "money", 10000, "borrowed"), ("rate", "rate", 9, "yearly interest %"), ("years", "years", 3, "years to repay")],
        "sentence": "Borrow {amount} at {rate}% a year, repaid over {years} years."},
    "scope": {"lane": "why", "title": "Scope", "key": "", "fields": [
        ("included", "lines", "", "What's included (one per line)"), ("excluded", "lines", "", "What's not included (one per line)")],
        "sentence": ""},
    "milestone": {"lane": "how", "title": "Milestone", "key": "", "fields": [
        ("title", "text", "", "milestone"), ("month", "month", 1, "in month"),
        ("steps", "lines", "", "smaller steps, one per line")], "sentence": "{title}, in month {month}."},
    "risk": {"lane": "how", "title": "Risk", "key": "", "fields": [
        ("title", "text", "", "what could go wrong"), ("likelihood", "level", "medium", "how likely"), ("impact", "level", "medium", "how bad"),
        ("response", "text", "", "what you'll do about it")], "sentence": ""},
}
MONEY_TYPES = tuple(t for t, spec in BLOCKS.items() if spec["lane"] in ("in", "out"))
_TIMING = {"ramp", "start", "month", "months", "stays", "win", "years"}   # inputs that move when, not how much: not levers


class Invalid(Exception):
    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(errors.values()))
        self.errors = errors


def r2(x: float) -> float:
    """Round half up to cents, as JavaScript's Math.round(x * 100) / 100 does."""
    return math.floor(x * 100 + 0.5) / 100


def add_up(values: list[float]) -> float:
    """Left to right, like a JavaScript loop (Python's sum() compensates since 3.12, which would break parity)."""
    total = 0.0
    for value in values:
        total += value
    return total


def r4(x: float) -> float:
    return math.floor(x * 10000 + 0.5) / 10000


# ---------------------------------------------------------------- cleaning what the owner (or the page) sent

_NUMBER = re.compile(r"[^0-9.\-]")


def _number(raw: object, kind: str, default: float) -> float:
    if isinstance(raw, bool):
        raw = int(raw)
    if isinstance(raw, (int, float)) and math.isfinite(raw):
        value = float(raw)
    else:
        text = _NUMBER.sub("", str(raw if raw is not None else ""))
        try:
            value = float(text) if text not in ("", "-", ".", "-.") else float(default)
        except ValueError:
            value = float(default)
        if not math.isfinite(value):
            value = float(default)
    low, high = _K[kind]
    value = min(max(value, low), high)
    if kind in ("month", "span", "ramp", "years"):
        value = float(int(value))
    return int(value) if value == int(value) and abs(value) < 1e15 else value


def number(raw: object, kind: str, default: float) -> float:
    """A number from the owner's typing ("$1,200", "5%"), kept inside the kind's range."""
    return _number(raw, kind, default)


def default_values(block_type: str) -> dict[str, Any]:
    return {name: default for name, _, default, _ in BLOCKS[block_type]["fields"]}


def clean_block(raw: Mapping[str, Any], block_id: str) -> dict[str, Any]:
    kind = str(raw.get("type", ""))
    if kind not in BLOCKS:
        raise Invalid({"type": "That block type is not one Solwise knows."})
    given = raw.get("v") if isinstance(raw.get("v"), Mapping) else {}
    values: dict[str, Any] = {}
    for name, field_kind, default, _ in BLOCKS[kind]["fields"]:
        value = given.get(name, default)
        if field_kind == "text":
            values[name] = " ".join(str(value or "").split())[:200]
        elif field_kind == "lines":
            lines = [" ".join(line.split())[:160] for line in str(value or "").splitlines()]
            values[name] = "\n".join(line for line in lines if line)[:1200]
        elif field_kind == "level":
            values[name] = value if value in LEVELS else default
        elif isinstance(value, str) and not value.strip():   # an emptied box means nothing, not the block's example value
            values[name] = _number(_K[field_kind][0], field_kind, default)
        else:
            values[name] = _number(value, field_kind, default)
    sources = raw.get("src") if isinstance(raw.get("src"), Mapping) else {}
    src = {k: v for k, v in sources.items() if k in values and v in ("figures", "typical", "estimate")}
    out = {"id": block_id, "type": kind, "name": " ".join(str(raw.get("name") or "").split())[:80], "v": values, "src": src}
    notes = raw.get("notes") if isinstance(raw.get("notes"), Mapping) else {}
    out["notes"] = {k: str(v)[:240] for k, v in notes.items() if k in values and isinstance(v, str) and v}
    return out


def new_model(*, currency: str = "USD", kit: str = "blank", horizon: int = 24) -> dict[str, Any]:
    return {"version": MODEL_VERSION, "kit": kit, "horizon": horizon, "scenario": "likely", "rate": 10, "confidence": 3,
            "currency": currency, "blocks": [], "next_id": 1, "figures": "", "started": None, "checkins": [], "changes": [],
            "closing": None}


def add_block(model: dict[str, Any], block_type: str, values: Mapping[str, Any] | None = None, *, name: str = "",
              src: Mapping[str, str] | None = None, notes: Mapping[str, str] | None = None) -> dict[str, Any]:
    if len(model["blocks"]) >= MAX_BLOCKS:
        raise Invalid({"blocks": f"A plan holds up to {MAX_BLOCKS} blocks."})
    block = clean_block({"type": block_type, "v": {**default_values(block_type), **(values or {})}, "name": name,
                         "src": dict(src or {}), "notes": dict(notes or {})}, f"b{model['next_id']}")
    model["next_id"] += 1
    model["blocks"].append(block)
    return block


def clean_settings(model: dict[str, Any], raw: Mapping[str, Any]) -> None:
    """Horizon, scenario, discount rate and confidence, from the page; anything else is ignored."""
    if "horizon" in raw:
        horizon = int(_number(raw.get("horizon"), "span", 24))
        model["horizon"] = horizon if horizon in HORIZONS else model.get("horizon", 24)
    if raw.get("scenario") in SCENARIOS:
        model["scenario"] = raw["scenario"]
    if "rate" in raw:
        model["rate"] = _number(raw.get("rate"), "rate", 10)
    if "confidence" in raw:
        model["confidence"] = min(5, max(1, int(_number(raw.get("confidence"), "span", 3) or 1)))


def merge_blocks(model: dict[str, Any], raw_blocks: object) -> list[dict[str, Any]]:
    """Replace the model's blocks with the page's list (in its order). A known id keeps its id; a value the owner changed
    becomes "Your estimate". Returns each money change ({key, what, from, to}) for the change log once the plan has started."""
    if not isinstance(raw_blocks, list):
        raise Invalid({"blocks": "The plan's blocks were not readable."})
    if len(raw_blocks) > MAX_BLOCKS:
        raise Invalid({"blocks": f"A plan holds up to {MAX_BLOCKS} blocks."})
    before = {b["id"]: b for b in model["blocks"]}
    out: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_blocks:
        if not isinstance(raw, Mapping):
            continue
        given = str(raw.get("id") or "")
        if given in before and given not in seen:
            block_id = given
        else:
            block_id = f"b{model['next_id']}"
            model["next_id"] += 1
        seen.add(block_id)
        block = clean_block(raw, block_id)
        old = before.get(block_id)
        money = BLOCKS[block["type"]]["lane"] in ("in", "out")
        if old is not None and old["type"] == block["type"]:
            for name, value in block["v"].items():
                if old["v"].get(name) != value:
                    block["src"][name] = "estimate"
                    block["notes"].pop(name, None)
                    if money:
                        changes.append({"key": f"{block_id}:{name}", "what": f"{block_title(block)}: {field_label(block['type'], name)}",
                                        "from": old["v"].get(name), "to": value})
        elif money:
            changes.append({"key": f"{block_id}:added", "what": f"Added {block_title(block)}", "from": None, "to": None})
        out.append(block)
    for block_id, old in before.items():
        if block_id not in seen and BLOCKS[old["type"]]["lane"] in ("in", "out"):
            changes.append({"key": f"{block_id}:removed", "what": f"Removed {block_title(old)}", "from": None, "to": None})
    model["blocks"] = out
    return changes


def log_changes(model: dict[str, Any], changes: list[dict[str, Any]], day: str) -> None:
    """After the start, keep a change log (course: integrated change control). Edits to the same input on the same day
    become one entry from the first value to the last, so typing does not flood it."""
    if not model.get("started") or not changes:
        return
    log = model.setdefault("changes", [])
    for change in changes:
        same = next((c for c in reversed(log) if c.get("key") == change["key"] and c.get("at") == day), None)
        if same is not None and change["from"] is not None:
            same["to"] = change["to"]
        else:
            log.append({**change, "at": day})
    del log[:-MAX_CHANGES]


def clean_model(raw: Mapping[str, Any]) -> dict[str, Any]:
    """A stored model, re-checked on every read (an older or damaged one is repaired, never trusted)."""
    model = new_model(currency=str(raw.get("currency") or "USD")[:3].upper() or "USD", kit=str(raw.get("kit") or "blank")[:20])
    model["next_id"] = max(1, int(raw.get("next_id") or 1)) if isinstance(raw.get("next_id"), int) else 1
    clean_settings(model, raw)
    model["figures"] = str(raw.get("figures") or "")[:200]
    blocks = []
    for item in raw.get("blocks") or []:
        if isinstance(item, Mapping) and str(item.get("type")) in BLOCKS:
            block_id = str(item.get("id") or "")
            if not re.fullmatch(r"b\d{1,6}", block_id) or any(b["id"] == block_id for b in blocks):
                block_id = f"b{model['next_id']}"
                model["next_id"] += 1
            blocks.append(clean_block(item, block_id))
            model["next_id"] = max(model["next_id"], int(block_id[1:]) + 1)
    model["blocks"] = blocks[:MAX_BLOCKS]
    started = raw.get("started")
    if isinstance(started, Mapping) and re.fullmatch(r"\d{4}-\d{2}", str(started.get("month", ""))):
        model["started"] = dict(started)
    model["checkins"] = [dict(c) for c in raw.get("checkins") or [] if isinstance(c, Mapping)
                         and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(c.get("month", "")))][:MAX_CHECKINS]
    model["changes"] = [dict(c) for c in raw.get("changes") or [] if isinstance(c, Mapping)][-MAX_CHANGES:]
    model["closing"] = dict(raw["closing"]) if isinstance(raw.get("closing"), Mapping) else None
    return model


def block_title(block: Mapping[str, Any]) -> str:
    return block.get("name") or BLOCKS[block["type"]]["title"]


def field_label(block_type: str, name: str) -> str:
    return next(label for n, _, _, label in BLOCKS[block_type]["fields"] if n == name)


# ---------------------------------------------------------------- the projection

def _ramp(t: int, months: float, stretch: float) -> float:
    span = months * stretch
    return 1.0 if span <= 0 else min(1.0, t / span)


def block_series(block: Mapping[str, Any], horizon: int, scenario: str = "likely") -> tuple[list[float], list[float], list[float]]:
    """(gain, cost, extra cash) for months 1..horizon. Extra cash is a loan's money in and its principal repaid: it moves cash,
    not profit."""
    g, c, stretch = SCENARIOS[scenario]
    v = block["v"]
    kind = block["type"]
    gain = [0.0] * horizon
    cost = [0.0] * horizon
    cash = [0.0] * horizon
    for i in range(horizon):
        t = i + 1
        if kind == "sales":
            gain[i] = v["orders"] * v["sale"] * v["margin"] / 100 * _ramp(t, v["ramp"], stretch) * g
        elif kind == "customers":
            win = v["win"] if v["win"] > 0 else horizon
            first = max(1, t - v["stays"] + 1)
            last = min(t, win)
            active = v["new"] * max(0, last - first + 1)
            gain[i] = active * v["visits"] / 12 * v["sale"] * v["margin"] / 100 * g
        elif kind == "price":
            p = v["change"] / 100
            q = v["orders"] / 100
            delta = v["revenue"] * ((1 + p) * (1 + q) - 1) - v["revenue"] * (1 - v["margin"] / 100) * q
            if delta >= 0:
                gain[i] = delta * g
            else:
                cost[i] = -delta * c
        elif kind == "product":
            each = v["price"] - v["unit_cost"]
            amount = v["units"] * each * _ramp(t, v["ramp"], stretch)
            if amount >= 0:
                gain[i] = amount * g
            else:
                cost[i] = -amount * c
        elif kind == "saving":
            gain[i] = v["amount"] * g if t >= v["start"] else 0.0
        elif kind == "time":
            gain[i] = v["hours"] * WEEKS_PER_MONTH * v["value"] * g
        elif kind == "one_time":
            cost[i] = v["amount"] * c if t == v["month"] else 0.0
        elif kind in ("monthly", "marketing"):
            if v["months"] <= 0:   # a monthly cost with 0 months runs to the end; marketing for 0 months is no spend
                end = horizon if kind == "monthly" else v["start"] - 1
            else:
                end = v["start"] + v["months"] - 1
            cost[i] = v["amount"] * c if v["start"] <= t <= end else 0.0
        elif kind == "hire":
            cost[i] = v["hours"] * WEEKS_PER_MONTH * v["pay"] * (1 + v["extras"] / 100) * c if t >= v["start"] else 0.0
    if kind == "loan":
        rate = v["rate"] / 1200
        count = int(v["years"]) * 12
        payment = v["amount"] / count if rate == 0 else v["amount"] * rate / (1 - (1 + rate) ** -count)
        balance = float(v["amount"])
        for i in range(min(horizon, count)):
            interest = balance * rate
            principal = payment - interest
            balance -= principal
            cost[i] = interest
            cash[i] = -principal
        if horizon:
            cash[0] += v["amount"]
    return gain, cost, cash


def _project(blocks: list[Mapping[str, Any]], horizon: int, scenario: str) -> dict[str, Any]:
    gain = [0.0] * horizon
    cost = [0.0] * horizon
    cash = [0.0] * horizon
    noncash = [0.0] * horizon   # gains that are not money in the bank (time freed up): counted in ROI, not in cash
    per_block: dict[str, tuple[float, float]] = {}
    for block in blocks:
        if block["type"] not in MONEY_TYPES:
            continue
        bg, bc, bk = block_series(block, horizon, scenario)
        for i in range(horizon):
            gain[i] += bg[i]
            cost[i] += bc[i]
            cash[i] += bk[i]
            if block["type"] == "time":
                noncash[i] += bg[i]
        per_block[block["id"]] = (add_up(bg), add_up(bc))
    return {"gain": gain, "cost": cost, "cash": cash, "noncash": noncash, "per_block": per_block}


def _payback(cumulative: list[float], any_gain: bool) -> int | None:
    """The month after the last month the running total is below zero; 0 if it never is (and something is gained)."""
    last_negative = max((i + 1 for i, value in enumerate(cumulative) if value < -0.005), default=0)
    if last_negative == 0:
        return 0 if any_gain else None
    return last_negative + 1 if last_negative < len(cumulative) else None


def _totals(p: dict[str, Any], horizon: int, rate: float) -> dict[str, Any]:
    months, cum, cum_cash = [], 0.0, 0.0
    cums, cash_cums = [], []
    for i in range(horizon):
        net = p["gain"][i] - p["cost"][i]
        cum += net
        cum_cash += net + p["cash"][i] - p["noncash"][i]
        cums.append(cum)
        cash_cums.append(cum_cash)
        months.append({"t": i + 1, "gain": r2(p["gain"][i]), "cost": r2(p["cost"][i]), "net": r2(net), "cum": r2(cum),
                       "cash": r2(cum_cash)})
    total_gain = add_up(p["gain"])
    total_cost = add_up(p["cost"])
    net = total_gain - total_cost
    first = min(12, horizon)
    gain_12 = add_up(p["gain"][:first])
    cost_12 = add_up(p["cost"][:first])
    low = min(cash_cums) if cash_cums else 0.0
    yearly = rate / 100
    d_gain = d_cost = 0.0
    d_cums, d_cum = [], 0.0
    for i in range(horizon):
        factor = (1 + yearly) ** (-(i + 1) / 12)
        d_gain += p["gain"][i] * factor
        d_cost += p["cost"][i] * factor
        d_cum += (p["gain"][i] - p["cost"][i]) * factor
        d_cums.append(d_cum)
    return {
        "months": months, "total_gain": r2(total_gain), "total_cost": r2(total_cost), "net": r2(net),
        "roi": r4(net / total_cost) if total_cost > 0.005 else None,
        "net_12": r2(gain_12 - cost_12), "roi_12": r4((gain_12 - cost_12) / cost_12) if cost_12 > 0.005 else None,
        "payback": _payback(cums, total_gain > 0.005),
        "cash_needed": r2(-low) if low < -0.005 else 0.0,
        "cash_low_month": (cash_cums.index(low) + 1) if low < -0.005 else None,
        "works_at": r4(total_cost / total_gain) if total_gain > 0.005 and total_cost > 0.005 else None,
        "npv": r2(d_gain - d_cost), "droi": r4((d_gain - d_cost) / d_cost) if d_cost > 0.005 else None,
        "dpayback": _payback(d_cums, d_gain > 0.005),
    }


def _verdict(t: dict[str, Any], horizon: int, has_gain: bool, has_cost: bool) -> dict[str, str]:
    if not has_gain:
        return {"key": "empty", "word": "Add a gain", "line": "Add what you expect to gain (Money in) to see whether it pays."}
    if not has_cost:
        return {"key": "strong", "word": "Strong", "line": "No costs added yet: add what this will cost to see a real payback."}
    if t["payback"] is None:
        return {"key": "no", "word": "Doesn't pay back", "line": f"It doesn't pay for itself within {horizon} months."}
    if t["payback"] <= 12 and t["roi"] is not None and t["roi"] >= 1:
        return {"key": "strong", "word": "Strong", "line": "Pays back within a year and more than doubles what it costs."}
    if t["payback"] > horizon * 2 / 3 or (t["cash_needed"] > 0 and t["net"] > 0 and t["cash_needed"] > t["net"] * 2):
        return {"key": "stretch", "word": "Stretch", "line": "It pays, but late or with a deep cash dip: check the Cautious view."}
    return {"key": "pays", "word": "Pays off", "line": "Pays for itself within the plan and leaves a gain."}


def _beliefs(blocks: list[Mapping[str, Any]], per_block: Mapping[str, tuple[float, float]], total_gain: float,
             total_cost: float, horizon: int = 24, scenario: str = "likely") -> list[dict[str, Any]]:
    """For each block whose gain grows in step with one input: the least that input can be, with every other block as
    expected, for the plan to break even over the horizon."""
    out = []
    for block in blocks:
        key = BLOCKS[block["type"]]["key"]
        if not key or block["id"] not in per_block:
            continue
        own = per_block[block["id"]][0]
        if own <= 0.005:
            continue
        need = total_cost - (total_gain - own)
        factor = max(0.0, need / own)
        out.append({"id": block["id"], "field": key, "value": block["v"][key], "needed": r2(block["v"][key] * factor),
                    "covered": need <= 0, "gain": r2(own)})
    g, c, _ = SCENARIOS[scenario]
    for block in blocks:
        # a price rise: the change in orders at which the WHOLE plan breaks even, every other block as expected. The block's
        # monthly profit change is revenue x (p + q(p + m)), linear in the order change q, so it solves directly.
        if block["type"] == "price" and block["v"]["change"] > 0 and block["v"]["revenue"] > 0 and horizon > 0:
            p = block["v"]["change"] / 100
            m = block["v"]["margin"] / 100
            own_gain, own_cost = per_block.get(block["id"], (0.0, 0.0))
            need = (total_cost - own_cost) - (total_gain - own_gain)
            k = g if need >= 0 else c
            q = (need / (horizon * k * block["v"]["revenue"]) - p) / (p + m)
            out.append({"id": block["id"], "field": "orders", "value": block["v"]["orders"], "needed": r2(max(-100.0, 100 * q)),
                        "covered": False, "gain": r2(own_gain), "price": True})
    out.sort(key=lambda item: -item["gain"])
    return out[:3]


def _levers(blocks: list[Mapping[str, Any]], horizon: int, scenario: str, base_net: float) -> list[dict[str, Any]]:
    out = []
    for index, block in enumerate(blocks):
        if block["type"] not in MONEY_TYPES:
            continue
        for name, kind, _, _ in BLOCKS[block["type"]]["fields"]:
            if name in _TIMING or not block["v"][name]:
                continue
            nets = []
            for step in (1 + LEVER_STEP, 1 - LEVER_STEP):
                moved = [dict(b, v=dict(b["v"], **{name: b["v"][name] * step})) if i == index else b for i, b in enumerate(blocks)]
                p = _project(moved, horizon, scenario)
                nets.append(add_up(p["gain"]) - add_up(p["cost"]))
            swing = (nets[0] - nets[1]) / 2
            if abs(swing) > 0.5:
                out.append({"id": block["id"], "field": name, "swing": r2(swing), "up": r2(nets[0] - base_net),
                            "down": r2(nets[1] - base_net)})
    out.sort(key=lambda item: -abs(item["swing"]))
    return out[:3]


def _risk(blocks: list[Mapping[str, Any]]) -> dict[str, Any]:
    risks = []
    for block in blocks:
        if block["type"] == "risk":
            score = (LEVELS.index(block["v"]["likelihood"]) + 1) * (LEVELS.index(block["v"]["impact"]) + 1)
            risks.append({"id": block["id"], "score": score})
    top = max((r["score"] for r in risks), default=0)
    level = "none" if not risks else "high" if top >= 6 else "medium" if top >= 3 else "low"
    return {"level": level, "count": len(risks), "ranked": [r["id"] for r in sorted(risks, key=lambda r: -r["score"])]}


def block_effects(blocks: list[Mapping[str, Any]], horizon: int, scenario: str = "likely") -> dict[str, dict[str, float]]:
    """What each money block adds or costs at full effect, for its chip ("+$1,240 a month", "$5,000 once")."""
    out = {}
    for block in blocks:
        if block["type"] not in MONEY_TYPES:
            continue
        gain, cost, cash = block_series(block, horizon, scenario)
        when = block["v"].get("month") if block["type"] == "one_time" else block["v"].get("start")
        if when is not None and when > horizon:   # dated after the plan ends: not counted, and the chip says so
            out[block["id"]] = {"kind": "later", "amount": 0.0, "month": when}
        elif block["type"] == "one_time":
            out[block["id"]] = {"kind": "once", "amount": r2(add_up(cost))}
        elif block["type"] == "loan":
            out[block["id"]] = {"kind": "loan", "amount": r2(block["v"]["amount"]), "interest": r2(add_up(cost))}
        else:
            peak_gain = max(gain) if gain else 0.0
            peak_cost = max(cost) if cost else 0.0
            out[block["id"]] = {"kind": "month", "amount": r2(peak_gain - peak_cost)}
    return out


def compute(model: Mapping[str, Any], scenario: str | None = None) -> dict[str, Any]:
    horizon = int(model.get("horizon") or 24)
    chosen = scenario or str(model.get("scenario") or "likely")
    chosen = chosen if chosen in SCENARIOS else "likely"
    blocks = list(model.get("blocks") or [])
    p = _project(blocks, horizon, chosen)
    totals = _totals(p, horizon, float(model.get("rate") or 0))
    has_gain = any(BLOCKS[b["type"]]["lane"] == "in" for b in blocks) and add_up(p["gain"]) > 0.005
    has_cost = add_up(p["cost"]) > 0.005 or any(b["type"] == "loan" for b in blocks)
    milestones = [b for b in blocks if b["type"] == "milestone"]
    scope = next((b for b in blocks if b["type"] == "scope"), None)
    return {
        "scenario": chosen, "horizon": horizon, **totals,
        "verdict": _verdict(totals, horizon, has_gain, has_cost),
        "beliefs": _beliefs(blocks, p["per_block"], add_up(p["gain"]), add_up(p["cost"]), horizon, chosen),
        "levers": _levers(blocks, horizon, chosen, add_up(p["gain"]) - add_up(p["cost"])),
        "effects": block_effects(blocks, horizon, chosen),
        "risk": _risk(blocks),
        "triple": {"scope": len([l for l in (scope["v"]["included"].splitlines() if scope else []) if l]),
                   "time": max((b["v"]["month"] for b in milestones), default=0), "cost": totals["total_cost"]},
    }


def headline(model: Mapping[str, Any]) -> dict[str, Any]:
    """The few numbers a list, the comparison and the assistant need (Likely view)."""
    result = compute(model, "likely")
    return {key: result[key] for key in ("payback", "net", "roi", "cash_needed", "total_cost", "horizon", "npv")} | {
        "verdict": result["verdict"], "risk": result["risk"]["level"]}


# ---------------------------------------------------------------- comparing plans (the course's weighted scoring)

WEIGHTS = (("Return", 0.30), ("Payback speed", 0.25), ("Cash needed", 0.20), ("Risk", 0.15), ("Confidence", 0.10))


def _scale(value: float | None, points: tuple[tuple[float, int], ...], missing: int = 0) -> int:
    if value is None:
        return missing
    for limit, score in points:
        if value >= limit:
            return score
    return 0


def score(model: Mapping[str, Any], head: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """0-100: Return 30 %, Payback speed 25 %, Cash needed 20 %, Risk 15 %, Confidence 10 %, each scored 0-5 on a fixed scale."""
    h = head or headline(model)
    ret = _scale(h["roi"], ((2.0, 5), (1.0, 4), (0.5, 3), (0.2, 2), (0.0, 1)), missing=3 if h["net"] > 0 else 0)
    pay = 0 if h["payback"] is None else _scale(-h["payback"], ((-3, 5), (-6, 4), (-12, 3), (-18, 2), (-36, 1)))
    gain = max(h["net"], 1.0)
    cash = 5 if h["cash_needed"] <= 0 else _scale(-h["cash_needed"] / gain, ((-0.1, 4), (-0.25, 3), (-0.5, 2), (-1.0, 1)))
    risk = {"none": 3, "low": 5, "medium": 3, "high": 1}[h["risk"]]
    sure = int(model.get("confidence") or 3)
    parts = [ret, pay, cash, risk, sure]
    total = add_up(points * weight for points, (_, weight) in zip(parts, WEIGHTS)) / 5 * 100
    return {"total": round(total), "parts": [{"name": name, "weight": weight, "points": points}
                                             for points, (name, weight) in zip(parts, WEIGHTS)]}


# ---------------------------------------------------------------- tracking against the baseline

def month_index(start: str, month: str) -> int:
    """1 for the start month, 2 for the next, ...; 0 or less before the start."""
    sy, sm = (int(x) for x in start.split("-"))
    y, m = (int(x) for x in month.split("-"))
    return (y - sy) * 12 + (m - sm) + 1


def tracking(model: Mapping[str, Any]) -> dict[str, Any] | None:
    """Planned (the baseline frozen at the start) against the owner's monthly check-ins."""
    started = model.get("started")
    if not started:
        return None
    planned = started.get("months") or []
    rows, actual_cum, actual_gain, actual_cost = [], 0.0, 0.0, 0.0
    for check in sorted(model.get("checkins") or [], key=lambda c: c["month"]):
        t = month_index(started["month"], check["month"])
        if t < 1:
            continue
        actual_gain += float(check.get("gain") or 0)
        actual_cost += float(check.get("cost") or 0)
        actual_cum = actual_gain - actual_cost
        plan_cum = planned[min(t, len(planned)) - 1]["cum"] if planned else 0.0
        rows.append({"month": check["month"], "t": t, "gain": r2(float(check.get("gain") or 0)), "cost": r2(float(check.get("cost") or 0)),
                     "note": check.get("note", ""), "cum": r2(actual_cum), "plan_cum": r2(plan_cum), "gap": r2(actual_cum - plan_cum)})
    last = rows[-1] if rows else None
    return {"start": started["month"], "rows": rows, "planned": planned, "actual_gain": r2(actual_gain), "actual_cost": r2(actual_cost),
            "actual_net": r2(actual_gain - actual_cost), "roi": r4((actual_gain - actual_cost) / actual_cost) if actual_cost > 0.005 else None,
            "gap": last["gap"] if last else 0.0, "status": None if last is None else ("ahead" if last["gap"] >= 0 else "behind"),
            "baseline": started.get("summary") or {}}

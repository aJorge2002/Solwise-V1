"""The Workspace map (2026-10-20): one picture of the owner's business, the first thing the Workspace shows (``/work``).

The business sits in the middle; around it, branches for Money, Sales and customers, What stands out, Plans, To do, Coming
up and Ideas. Every figure is one Solwise already calculated from the owner's own saved reports (the same helpers the
Overview and the dashboard use), labelled with what it means in plain words and linked to where it comes from; a branch
with nothing to show says what would fill it. "What to do next" puts the few most useful actions first. Reading only:
nothing here writes, fetches or calls an AI model."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import date, timedelta
from typing import Any

from flask import url_for
from werkzeug.exceptions import NotFound

from gambit.insights import chat
from gambit.insights.overview_findings import latest_first
from gambit.insights.owner_overview import pl_period_text
from gambit.insights.patterns import money_text, notable_patterns, report_currency
from gambit.insights.sales_overview import build_overview
from gambit.insights.viewmodel import build_dashboard
from gambit.web.areas_page import load_owner_data
from gambit.web.plan_builder import money, payback_phrase
from gambit.web.sales_flow import upload_currency
from gambit.workspace import plan_kits

log = logging.getLogger(__name__)

MEANING = {
    "Net revenue": "Everything customers paid you, after discounts and refunds.",
    "Gross profit": "Sales minus what the things you sold cost you.",
    "Gross margin": "Of each $1 of sales, what is left after paying for what you sold.",
    "Total expenses (before tax)": "Every cost of running the business, before tax.",
    "Operating profit": "What the business itself earned, before interest and tax.",
    "Net profit": "What is left after every cost: the business's bottom line.",
    "Net margin": "Of each $1 of sales, what you keep in the end.",
}
MONEY_KPIS = ("Net revenue", "Gross margin", "Net profit", "Total expenses (before tax)")


def _node(label: str, value: str = "", meaning: str = "", url: str = "", tone: str = "", pill: str = "", progress: int | None = None) -> dict[str, Any]:
    return {"label": label, "value": value, "meaning": meaning, "url": url, "tone": tone, "pill": pill, "progress": progress}


def build_map(owner: str, *, store: Any, books: Callable[[], Any], sales_store: Callable[[], Any], today: date,
              heads: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    try:
        data = load_owner_data(owner, "", "", books=books, sales_store=sales_store)
    except NotFound:
        data = None
    report = data.report if data is not None else None
    upload = data.upload if data is not None else None
    branches: list[dict[str, Any]] = []
    center = {"title": "Your business", "line": "Add your reports to see your numbers here.", "url": url_for("workspace"), "has_data": False}
    patterns = []

    # ---------------------------------------------------------------- Money (the latest profit and loss)
    money_nodes: list[dict[str, Any]] = []
    money_url = ""
    money_summary = "From your profit and loss"
    if report is not None and data.summary is not None:
        money_url = url_for("financial_report", report_id=data.summary.report_id)
        try:
            patterns = latest_first(report, notable_patterns(report))   # the Overview's order
            dash = build_dashboard(report, patterns)
            cards = {c["label"]: c for c in dash.get("kpis", [])}
            latest = dash.get("latest_period") or ""
            several = pl_period_text(report) != latest
            money_summary = f"From your profit and loss: {latest}" + (" (the latest period)" if several and latest else "")
            for label in MONEY_KPIS:
                card = cards.get(label)
                if card and card["available"]:
                    tone = "down" if card["change"].startswith("-") or card["display"].startswith("-") else ""
                    money_nodes.append(_node(label.replace(" (before tax)", ""), card["display"], MEANING[label], money_url, tone,
                                             pill=card["change"]))
            label = (data.summary.business_label or "").strip()
            revenue = cards.get("Net revenue")
            center = {"title": label if label and label.casefold() != "unnamed business" else "Your business",
                      "line": (f"{revenue['display']} in sales, {dash.get('latest_period') or ''}".strip(", ")
                               + (f" ({revenue['change']})" if revenue and revenue["change"] else "")) if revenue and revenue["available"]
                      else f"Profit and loss, {pl_period_text(report)}", "url": money_url, "has_data": True}
        except Exception as exc:   # a report this page cannot read is left out, never a broken page
            log.warning("Workspace map: the profit and loss was not read (%s)", type(exc).__name__)
    branches.append({"id": "money", "title": "Money", "icon": "i-calc", "url": money_url,
                     "summary": money_summary,
                     "nodes": money_nodes, "empty": ("Add your profit and loss to see sales, margin and profit.", url_for("workspace"))})

    # ---------------------------------------------------------------- Sales and customers
    sales_nodes: list[dict[str, Any]] = []
    sales_url = ""
    if upload is not None:
        sales_url = url_for("sales_overview", sales_id=upload.upload_id)
        currency = upload_currency(upload)
        try:
            figures = plan_kits.figures_from(None, upload, data.lines, currency)
            if figures.sale is not None:
                sales_nodes.append(_node("Average sale", money(figures.sale, currency), "What one sale brings in, on average.", sales_url))
            if figures.orders is not None:
                sales_nodes.append(_node("Sales a month", f"{figures.orders:,.0f}", "How many sales you make in a typical month.", sales_url))
            overview = build_overview(upload, data.lines)
            for item in overview.top_items[:2]:
                sales_nodes.append(_node(f"Top seller: {item.label}", money_text(item.amount, currency), "One of the items that brings in the most.", sales_url))
            if overview.repeat_customers is not None and overview.repeat_customers.value is not None:
                sales_nodes.append(_node("Repeat customers", f"{overview.repeat_customers.value:,}", "Customers who bought on more than one day.", sales_url))
            if not center["has_data"]:
                center = {"title": "Your business", "line": f"Sales {upload.date_from.strftime('%b %Y')} to {upload.date_to.strftime('%b %Y')}",
                          "url": sales_url, "has_data": True}
        except Exception as exc:
            log.warning("Workspace map: the sales file was not read (%s)", type(exc).__name__)
    branches.append({"id": "sales", "title": "Sales and customers", "icon": "i-store", "url": sales_url,
                     "summary": f"From your sales, {upload.date_from.strftime('%b %Y')} to {upload.date_to.strftime('%b %Y')}" if upload else "From your sales file",
                     "nodes": sales_nodes, "empty": ("Add a sales or orders file to see your average sale and best sellers.", url_for("workspace"))})

    # ---------------------------------------------------------------- What stands out (checked findings)
    signal_nodes = []
    if report is not None and data.summary is not None:
        for pattern in patterns[:3]:
            text = chat.owner_words(report, pattern.text)
            signal_nodes.append(_node(text, "", "", url_for("work_chat", report=data.summary.report_id, finding=pattern.id),
                                      "down" if pattern.severity == "high" else "", pill="Make a plan"))
    branches.append({"id": "signals", "title": "What stands out", "icon": "i-spark", "url": money_url,
                     "summary": "Changes Solwise found in your figures", "nodes": signal_nodes,
                     "empty": ("Nothing stands out yet. Findings appear once a profit and loss with two periods is saved.", "")})

    # ---------------------------------------------------------------- Plans
    plans = [p for p in store.plans(owner, statuses=("active", "draft"))]
    all_tasks = store.tasks(owner)
    plan_nodes = []
    for p in plans[:4]:
        head = heads.get(p["id"])
        mine = [t for t in all_tasks if t["plan_id"] == p["id"]]
        progress = round(sum(1 for t in mine if t["status"] == "done") * 100 / len(mine)) if mine else None
        doing = ("Tasks done: outcome to review" if progress == 100 else   # 2026-10-24: never "Weighing up" at 100%
                 "Doing" if p["status"] == "active" else "Weighing up")
        if head and head["verdict"]["key"] == "empty":
            plan_nodes.append(_node(p["title"], "Not priced yet", f"{doing} · add what it brings in to see the payback",
                                    url_for("work_build", pid=p["id"]), progress=progress))
        elif head:
            plan_nodes.append(_node(p["title"], payback_phrase(head['payback'], head['horizon']).capitalize(),
                                    f"{doing} · net {money(head['net'], head['currency'], sign=True)} over {head['horizon']} months"
                                    + (f" · {progress}% of tasks done" if progress is not None else ""),
                                    url_for("work_build", pid=p["id"]), "down" if head["verdict"]["key"] == "no" else "",
                                    pill=head["verdict"]["word"], progress=progress))
        else:
            plan_nodes.append(_node(p["title"], doing, p["goal"][:90], url_for("work_plan", pid=p["id"]), progress=progress))
    branches.append({"id": "plans", "title": "Plans", "icon": "i-compass", "url": url_for("work_plans"),
                     "summary": f"{len(plans)} in progress" if plans else "Decisions you are weighing", "nodes": plan_nodes,
                     "empty": ("Weighing a decision? Build a plan and see its payback.", url_for("work_build_kits"))})

    # ---------------------------------------------------------------- To do
    iso = today.isoformat()
    week = (today + timedelta(days=7)).isoformat()
    tasks = [t for t in store.tasks(owner) if t["status"] != "done"]
    overdue = [t for t in tasks if t["due_date"] and t["due_date"] < iso]
    this_week = [t for t in tasks if t["due_date"] and iso <= t["due_date"] <= week]
    task_nodes = []
    for t in (overdue + this_week + [t for t in tasks if t not in overdue and t not in this_week])[:4]:
        steps = t.get("checklist") or []
        done = sum(1 for i in steps if i["done"])
        when = ("Overdue" if t in overdue else f"Due {t['due_date']}") if t["due_date"] else "No date"
        task_nodes.append(_node(t["title"], when, f"{done} of {len(steps)} smaller steps done" if steps else "",
                                url_for("work_plans", tab="tasks", filter="overdue" if t in overdue else "all") + f"#task-{t['id']}",
                                "down" if t in overdue else "",
                                progress=round(done * 100 / len(steps)) if steps else None))
    branches.append({"id": "tasks", "title": "To do", "icon": "i-check", "url": url_for("work_plans", tab="tasks"),
                     "summary": (f"{len(tasks)} open" + (f", {len(overdue)} overdue" if overdue else "") + (f", {len(this_week)} this week" if this_week else ""))
                     if tasks else "Nothing open", "nodes": task_nodes,
                     "empty": ("No open tasks. Make tasks from a plan's milestones.", url_for("work_plans"))})

    # ---------------------------------------------------------------- Coming up
    events = store.events(owner, iso, (today + timedelta(days=21)).isoformat())
    event_nodes = [_node(e["title"], e["date"] + (f" {e['start_time']}" if e["start_time"] else ""), "",
                         url_for("work_event", eid=e["id"])) for e in events[:4]]
    branches.append({"id": "calendar", "title": "Coming up", "icon": "i-wait", "url": url_for("work_calendar"),
                     "summary": "The next three weeks", "nodes": event_nodes,
                     "empty": ("Nothing on your Solwise calendar for three weeks.", url_for("work_calendar"))})

    # ---------------------------------------------------------------- Ideas
    ideas = store.ideas(owner, status="exploring")
    idea_nodes = [_node(i["title"], "", i["description"][:90], url_for("work_idea", iid=i["id"])) for i in ideas[:3]]
    branches.append({"id": "ideas", "title": "Ideas", "icon": "i-bulb", "url": url_for("work_plans", tab="ideas"),
                     "summary": f"{len(ideas)} to explore" if ideas else "Thoughts worth keeping", "nodes": idea_nodes,
                     "empty": ("Jot down an idea, or save one from a chat.", url_for("work_plans", tab="ideas"))})

    # ---------------------------------------------------------------- what to do next
    nexts: list[dict[str, str]] = []
    if report is None and upload is None:
        nexts.append({"title": "Add your reports", "why": "Your profit and loss or sales file fills in this map with your own numbers.",
                      "url": url_for("workspace"), "tone": "money"})
    if overdue:
        nexts.append({"title": f"{len(overdue)} task{'s are' if len(overdue) != 1 else ' is'} overdue",
                      "why": f"Start with “{overdue[0]['title']}”.", "url": url_for("work_plans", tab="tasks", filter="overdue"), "tone": "tasks"})
    for p in plans:
        head = heads.get(p["id"])
        if head and not head["started"] and head["verdict"]["key"] in ("strong", "pays") and head["total_cost"] > 0:
            nexts.append({"title": f"Start “{p['title']}”", "why": f"It {payback_phrase(head['payback'], head['horizon'])}. "
                          "Starting saves the baseline to track against.", "url": url_for("work_build", pid=p["id"]) + "#track", "tone": "plans"})
            break
    if signal_nodes:
        nexts.append({"title": "Turn a finding into a plan", "why": signal_nodes[0]["label"], "url": signal_nodes[0]["url"], "tone": "signals"})
    if this_week and len(nexts) < 4:
        nexts.append({"title": f"{len(this_week)} task{'s' if len(this_week) != 1 else ''} due this week",
                      "why": f"Next: “{this_week[0]['title']}”.", "url": url_for("work_plans", tab="tasks"), "tone": "tasks"})
    if not plans:
        nexts.append({"title": "Weighing a decision?", "why": "Hire, raise prices, buy equipment: build it from blocks and see the payback first.",
                      "url": url_for("work_build_kits"), "tone": "plans"})
    return {"center": center, "branches": branches, "next": nexts[:4],
            "currency": report_currency(report) if report is not None else (upload_currency(upload) if upload is not None else "USD")}

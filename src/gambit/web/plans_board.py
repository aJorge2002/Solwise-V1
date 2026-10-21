"""The Plans board (2026-10-20): the Workspace's Plans tab, built for getting things done.

Three columns, the way a plan moves: Weighing up (draft), Doing (active), Done (completed). Each plan is a card in the map's
style: its verdict and payback from the Plan Builder, how far its tasks and smaller steps have got, and the very next thing to
do. Above the board, "Next steps" gathers the next unticked step of each plan (overdue first) so the owner can tick them off
without opening anything; below it, "From your map" offers the findings and ideas that could become plans. Reading only."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from flask import url_for

from gambit.web.plan_builder import money, payback_phrase, roi_text

COLUMNS = (("draft", "Weighing up", "Plans you are still deciding on. Check the payback, then move one to Doing."),
           ("active", "Doing", "Plans under way. Tick steps as you go; enter monthly results in the builder."),
           ("completed", "Done", "Finished plans and what they really returned."))
MAX_NEXT = 6


def _progress(tasks: list[dict[str, Any]]) -> dict[str, int]:
    """Tasks done and smaller steps done; the bar counts each task as one unit, split across its steps when it has them."""
    done_tasks = sum(1 for t in tasks if t["status"] == "done")
    steps = [i for t in tasks for i in (t.get("checklist") or [])]
    units = 0.0
    for t in tasks:
        checklist = t.get("checklist") or []
        if t["status"] == "done":
            units += 1
        elif checklist:
            units += sum(1 for i in checklist if i["done"]) / len(checklist)
    return {"tasks": len(tasks), "tasks_done": done_tasks, "steps": len(steps), "steps_done": sum(1 for i in steps if i["done"]),
            "pct": round(units * 100 / len(tasks)) if tasks else 0}


def _next_for(tasks: list[dict[str, Any]], iso: str) -> dict[str, Any] | None:
    """The first open task by due date (no date last), and its first unticked smaller step if it has one."""
    open_tasks = sorted((t for t in tasks if t["status"] != "done"), key=lambda t: (t["due_date"] == "", t["due_date"], t["position"]))
    if not open_tasks:
        return None
    t = open_tasks[0]
    checklist = t.get("checklist") or []
    index = next((i for i, item in enumerate(checklist) if not item["done"]), None)
    return {"task_id": t["id"], "task": t["title"], "due": t["due_date"], "overdue": bool(t["due_date"] and t["due_date"] < iso),
            "step": checklist[index]["text"] if index is not None else "", "index": index,
            "left": sum(1 for i in checklist if not i["done"])}


def build_board(store: Any, owner: str, heads: Mapping[str, Mapping[str, Any]], today: date,
                sparks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    iso = today.isoformat()
    tasks = store.tasks(owner)
    by_plan: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        if t["plan_id"]:
            by_plan.setdefault(t["plan_id"], []).append(t)
    cards: dict[str, list[dict[str, Any]]] = {key: [] for key, _, _ in COLUMNS}
    next_steps: list[dict[str, Any]] = []
    for plan in store.plans(owner, statuses=("draft", "active", "completed")):
        mine = by_plan.get(plan["id"], [])
        head = heads.get(plan["id"])
        nxt = _next_for(mine, iso)
        card = {
            "id": plan["id"], "title": plan["title"], "goal": plan["goal"], "status": plan["status"], "target": plan["target_date"],
            "head": head, "progress": _progress(mine), "next": nxt,
            "verdict": head["verdict"] if head else None,
            "numbers": [("Pays back", payback_phrase(head["payback"], head["horizon"]).replace("pays back ", "").replace("doesn't pay back ", "not ")),
                        ("Net", money(head["net"], head["currency"], sign=True)), ("ROI", roi_text(head["roi"]))] if head else [],
            "milestones": [{"id": t["id"], "title": t["title"], "done": t["status"] == "done",
                            "steps": len(t.get("checklist") or []), "steps_done": sum(1 for i in (t.get("checklist") or []) if i["done"])}
                           for t in sorted(mine, key=lambda t: (t["due_date"] == "", t["due_date"], t["position"]))][:5],
            "more": max(0, len(mine) - 5),
            "builder_url": url_for("work_build", pid=plan["id"]), "plan_url": url_for("work_plan", pid=plan["id"]),
            "edit_url": url_for("work_plan_edit", pid=plan["id"]),
        }
        cards[plan["status"]].append(card)
        if plan["status"] in ("active", "draft") and nxt is not None:
            next_steps.append({**nxt, "plan": plan["title"], "plan_id": plan["id"], "active": plan["status"] == "active",
                               "steps_url": url_for("work_task_steps", tid=nxt["task_id"]),
                               "status_url": url_for("work_task_status", tid=nxt["task_id"])})
    next_steps.sort(key=lambda n: (not n["overdue"], not n["active"], n["due"] == "", n["due"]))
    return {"columns": [{"key": key, "title": title, "hint": hint, "cards": cards[key]} for key, title, hint in COLUMNS],
            "next": next_steps[:MAX_NEXT], "sparks": (sparks or [])[:4],
            "counts": {key: len(cards[key]) for key, _, _ in COLUMNS}}

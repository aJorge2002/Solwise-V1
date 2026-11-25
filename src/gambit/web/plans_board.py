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

COLUMNS = (("draft", "Weighing up", "Plans you are still deciding on. Check the payback, then move one to Doing when work starts."),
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


STAGES = (("start", "Start"), ("plan", "Plan"), ("do", "Do"), ("track", "Track"), ("close", "Close"))


def workflow(plan: Mapping[str, Any], head: Mapping[str, Any] | None, tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Where a plan is in the course's five stages, and the one action that moves it on.

    Start is done once the plan exists. Plan: the builder's numbers give a verdict (a plan without the builder counts once it
    has a goal or steps). Do: it has tasks. Track: the builder plan has started (a baseline), or a plain plan is in Doing.
    Close: it is in Done. The action is a link or a small form (``post``: its fields), never both."""
    has_model = head is not None
    priced = has_model and head["verdict"]["key"] != "empty"
    all_done = bool(tasks) and all(t["status"] == "done" for t in tasks)
    # a builder plan's Track and Close follow the builder (a baseline saved, a wrap-up recorded), not the column it sits in
    started = head["started"] if has_model else plan["status"] in ("active", "completed")
    closed = (head.get("closed", False) and plan["status"] == "completed") if has_model else plan["status"] == "completed"
    wrapped_not_moved = has_model and head.get("closed", False) and plan["status"] != "completed"
    moved_not_wrapped = has_model and not head.get("closed", False) and plan["status"] == "completed"
    done = {"start": True, "plan": priced or (not has_model and bool(plan["goal"] or plan["steps"] or tasks)), "do": bool(tasks),
            "track": started, "close": closed}
    current = None if closed else next((key for key, _ in STAGES if not done[key]), None)
    if all_done and not closed:   # 2026-10-24: every task done means the outcome is next, never "Track" while still in Weighing up
        current = "close"
    builder = url_for("work_build", pid=plan["id"])
    edit = url_for("work_plan_edit", pid=plan["id"])
    action: dict[str, Any] | None = None
    note = ""
    if closed:
        note = "Finished."
    elif wrapped_not_moved:
        action = {"label": "Move to Done", "post": edit, "fields": {"status": "completed", "next": "/work/plans"}}
        note = "Wrapped up in the builder."
    elif moved_not_wrapped:
        action = {"label": "Wrap up and record the real ROI", "url": builder + "#close"}
        note = "In Done, but its real result is not recorded yet."
    elif all_done:   # finishing comes first: a done plan is never sent back to pricing
        if has_model:
            action = {"label": "Review the outcome", "url": builder + "#close"}
            note = (f"All {len(tasks)} tasks are done. That does not show the goal was met: record what it really "
                    "returned, then it moves to Done.")
        else:
            action = {"label": "Mark it done", "post": edit, "fields": {"status": "completed", "next": "/work/plans"}}
            note = (f"All {len(tasks)} tasks are done. Finishing tasks does not prove the goal was met: check the result "
                    "first, then mark it done.")
    elif not done["plan"]:
        action = {"label": "Work out the payback", "url": builder}
        note = "Add what it will cost and what it should bring in."
    elif not tasks:
        if has_model and head.get("milestones"):
            action = {"label": "Make tasks from its milestones", "post": url_for("work_build_tasks", pid=plan["id"]), "fields": {"next": "/work/plans"}}
            note = "Each task comes broken into smaller steps."
        elif plan["steps"] and not has_model:
            action = {"label": "Make tasks from its steps", "post": url_for("work_plan_tasks", pid=plan["id"]), "fields": {}}
            note = "One task for each step of the plan."
        else:
            action = {"label": "Add milestones" if has_model else "Add tasks", "url": builder + "#blocks" if has_model else url_for("work_plan", pid=plan["id"])}
            note = "Break the plan into a few milestones you can finish."
    elif not started:
        if has_model:
            action = {"label": "Start the plan", "url": builder + "#track"}
            note = "Starting saves today's numbers as the baseline to track against."
        else:
            action = {"label": "Start: move to Doing", "post": edit, "fields": {"status": "active", "next": "/work/plans"}}
            note = "Move it to Doing when work begins."
    elif has_model:
        action = {"label": "Enter this month's results", "url": builder + "#track"}
        note = "Tick steps as you go; once a month, enter what it really gained and cost."
    else:
        note = "Tick steps as you go."
    # one plain status for the card, so the column, the stage and the task count never disagree
    state = ("Done" if closed else "Tasks done: outcome to review" if all_done
             else {"draft": "Weighing up", "active": "Doing", "completed": "Done: result to record"}.get(plan["status"], ""))
    stages = [{"key": key, "label": label, "done": done[key] and not (key == "close" and not closed), "current": key == current}
              for key, label in STAGES]
    return {"stages": stages, "current": current, "current_label": dict(STAGES).get(current or "", "Close"),
            "position": next((i + 1 for i, (key, _) in enumerate(STAGES) if key == current), len(STAGES)),
            "action": action, "note": note, "all_done": all_done, "state": state}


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
        flow = workflow(plan, head, mine)
        card = {
            "flow": flow, "next_url": url_for("work_task_steps", tid=nxt["task_id"]) if nxt else "",
            "next_status_url": url_for("work_task_status", tid=nxt["task_id"]) if nxt else "",
            "id": plan["id"], "title": plan["title"], "goal": plan["goal"], "status": plan["status"], "target": plan["target_date"],
            "head": head, "progress": _progress(mine), "next": nxt,
            "verdict": head["verdict"] if head else None,
            "real": bool(head and head.get("closed") and head.get("actual_net") is not None),
            "numbers": [("Net", money(head["actual_net"], head["currency"], sign=True)), ("ROI", roi_text(head["actual_roi"])),
                        ("Goal", {"yes": "Met", "partly": "Partly", "no": "Not met"}.get(head.get("met", ""), "–"))]
                       if head and head.get("closed") and head.get("actual_net") is not None else
                       [("Pays back", payback_phrase(head["payback"], head["horizon"]).replace("pays back ", "").replace("doesn't pay back ", "not ")),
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
    ready = [c for key in ("draft", "active") for c in cards[key] if c["flow"]["all_done"]]   # every task done, not closed yet
    return {"columns": [{"key": key, "title": title, "hint": hint, "cards": cards[key]} for key, title, hint in COLUMNS],
            "next": next_steps[:MAX_NEXT], "sparks": (sparks or [])[:4], "ready": ready,
            "counts": {key: len(cards[key]) for key, _, _ in COLUMNS}}

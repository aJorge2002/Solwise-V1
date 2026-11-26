"""Agents as their own section (2026-11-26, design docs/superpowers/specs/2026-11-26-agents-hub-design.md).

Reads every agent (an automation with an AI step) across the clients a member may see, with what each did in the last 7
days, the drafts waiting across clients and this month's recorded AI agent cost per business. Every action goes through
the existing per client functions in ``agents`` and ``workflows``: no new sending path and no new permission."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from gambit.automations import agents, workflows
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import CrmService, Principal

WEEK = timedelta(days=7)
MAX_DRAFTS = 10


def _since(crm: CrmService, delta: timedelta) -> str:
    now = datetime.fromisoformat(crm._now().replace("Z", "+00:00"))
    return (now - delta).isoformat()[:19]


def _week_counts(crm: CrmService, actor: Actor, agency_id: int, client_id: int, workflow_ids: list[int]) -> dict[int, dict[str, int]]:
    since = _since(crm, WEEK)

    def go(conn: sqlite3.Connection, p: Principal) -> dict[int, dict[str, int]]:
        out: dict[int, dict[str, int]] = {}
        for wf in workflow_ids:
            row = {s: 0 for s in ("draft", "sent", "skipped")}
            for status, n in conn.execute("SELECT status, COUNT(*) FROM agent_jobs WHERE workflow_id = ? AND client_id = ? AND "
                                          "updated_at >= ? GROUP BY status", (wf, client_id, since)):
                if status in row:
                    row[status] = int(n)
            out[wf] = row
        return out
    return crm._read(actor, agency_id, go, client_id=client_id)


def month_cost_micro(crm: CrmService, actor: Actor, agency_id: int, client_id: int) -> int:
    """This month's recorded AI agent cost for one business (usage rows, kind ``ai_agent``)."""
    month = crm._now()[:7]

    def go(conn: sqlite3.Connection, p: Principal) -> int:
        row = conn.execute("SELECT COALESCE(SUM(cost_micro), 0) FROM usage WHERE client_id = ? AND month = ? AND kind = ?",
                           (client_id, month, agents.PURPOSE)).fetchone()
        return int(row[0] or 0)
    return crm._read(actor, agency_id, go, client_id=client_id)


def overview(crm: CrmService, actor: Actor, agency_id: int) -> dict[str, Any]:
    """{agents: [...], drafts: [...] (newest first, at most MAX_DRAFTS), more_drafts, costs: [{client, cost_micro}]}."""
    rows: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []
    costs: list[dict[str, Any]] = []
    for client in crm.visible_clients(actor, agency_id):
        cid = int(client["id"])
        try:
            made = agents.agents(crm, actor, agency_id, cid)
        except (Forbidden, NotFound):
            continue
        if not made:
            continue
        counts = _week_counts(crm, actor, agency_id, cid, [a["id"] for a in made])
        for a in made:
            rows.append({**a, "client_id": cid, "client_name": client["name"], "week": counts.get(a["id"], {})})
        try:
            waiting += [{**d, "client_id": cid, "client_name": client["name"]} for d in agents.drafts(crm, actor, agency_id, cid)]
        except Forbidden:
            pass
        try:
            costs.append({"client_id": cid, "client_name": client["name"],
                          "cost_micro": month_cost_micro(crm, actor, agency_id, cid)})
        except Forbidden:
            pass
    waiting.sort(key=lambda d: (d["created_at"], d["id"]), reverse=True)
    return {"agents": rows, "drafts": waiting[:MAX_DRAFTS], "more_drafts": max(0, len(waiting) - MAX_DRAFTS),
            "costs": costs}


def make_for_clients(crm: CrmService, actor: Actor, agency_id: int, client_ids: list[int], card: str, name: str,
                     prompt: str, channel: str, approve: bool) -> list[int]:
    """Make an agent once and give it to each ticked business (``agents.make_agent`` per business, its own checks)."""
    chosen = sorted({int(c) for c in client_ids})
    if not chosen:
        raise Invalid("Tick at least one business.")
    visible = {int(c["id"]) for c in crm.visible_clients(actor, agency_id)}
    if not set(chosen) <= visible:
        raise NotFound()
    made = []
    with crm.transaction():
        for cid in chosen:
            made.append(agents.make_agent(crm, actor, agency_id, cid, card, name, prompt, channel, approve))
    return made


def agent_detail(crm: CrmService, actor: Actor, agency_id: int, client_id: int, workflow_id: int) -> dict[str, Any]:
    """One agent: its row from ``agents.agents``, its AI step (prompt, channel, approve), trigger, last 20 runs, drafts."""
    found = next((a for a in agents.agents(crm, actor, agency_id, client_id) if a["id"] == workflow_id), None)
    if found is None:
        raise NotFound()

    def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
        wf = conn.execute("SELECT steps FROM workflows WHERE id = ? AND client_id = ?", (workflow_id, client_id)).fetchone()
        steps = json.loads(wf["steps"]) if wf is not None else []
        jobs = [dict(r) for r in conn.execute(
            "SELECT j.id, j.status, j.channel, j.reason, j.updated_at, k.first_name, k.last_name FROM agent_jobs j JOIN contacts k "
            "ON k.id = j.contact_id WHERE j.workflow_id = ? AND j.client_id = ? ORDER BY j.id DESC LIMIT 20",
            (workflow_id, client_id))]
        return {"steps": steps, "jobs": jobs}
    more = crm._read(actor, agency_id, go, client_id=client_id)
    try:
        waiting = agents.drafts(crm, actor, agency_id, client_id)
        waiting = [d for d in waiting if d["workflow_id"] == workflow_id]
    except Forbidden:
        waiting = []
    step = next((s for s in more["steps"] if s.get("type") in workflows.AI_STEPS), {})
    return {**found, "step": step, "steps": more["steps"], "jobs": more["jobs"], "drafts": waiting,
            "week": _week_counts(crm, actor, agency_id, client_id, [workflow_id]).get(workflow_id, {}),
            "cost_micro": month_cost_micro(crm, actor, agency_id, client_id)}

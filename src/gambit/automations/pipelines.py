"""Pipelines and deals (project 5). Each client gets a "Sales" pipeline on first use; a deal sits in one stage; moving
it to a won or lost stage closes it. Moving a deal can start automations (stage changed, deal won)."""

from __future__ import annotations

import sqlite3
from decimal import Decimal, InvalidOperation
from typing import Any

from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import CrmService, Principal

DEFAULT_STAGES = (("New lead", "open"), ("Contacted", "open"), ("Quote sent", "open"), ("Won", "won"), ("Lost", "lost"))
MOVE_HOOKS: list[Any] = []   # hook(crm, client_id, deal_id, contact_id, stage_id, kind): the automations' triggers


def ensure_pipeline(conn: sqlite3.Connection, agency_id: int, client_id: int, now: str) -> int:
    row = conn.execute("SELECT id FROM pipelines WHERE client_id = ? ORDER BY id LIMIT 1", (client_id,)).fetchone()
    if row:
        return int(row[0])
    pipeline = int(conn.execute("INSERT INTO pipelines (agency_id, client_id, name, created_at) VALUES (?, ?, 'Sales', ?)",
                                (agency_id, client_id, now)).lastrowid)
    for position, (name, kind) in enumerate(DEFAULT_STAGES):
        conn.execute("INSERT INTO pipeline_stages (pipeline_id, client_id, name, position, kind) VALUES (?, ?, ?, ?, ?)",
                     (pipeline, client_id, name, position, kind))
    return pipeline


def dollars_to_cents(value: Any) -> int:
    text = str(value or "0").replace(",", "").replace("$", "").strip() or "0"
    try:
        cents = int((Decimal(text) * 100).quantize(Decimal("1")))
    except InvalidOperation:
        raise Invalid("Type the value in dollars, like 1,250.") from None
    if cents < 0 or cents > 100_000_000_00:
        raise Invalid("Type the value in dollars, like 1,250.")
    return cents


def board(crm: CrmService, actor: Actor, agency_id: int, client_id: int, pipeline_id: int | None = None) -> dict[str, Any]:
    with crm.transaction():   # the first look makes the default pipeline
        def go(conn: sqlite3.Connection, p: Principal) -> dict[str, Any]:
            default = ensure_pipeline(conn, agency_id, client_id, crm._now())
            pipelines = [dict(r) for r in conn.execute("SELECT * FROM pipelines WHERE client_id = ? ORDER BY id", (client_id,))]
            chosen = next((x for x in pipelines if x["id"] == pipeline_id), None) or next(x for x in pipelines
                                                                                       if x["id"] == default)
            stages = [dict(r) | {"deals": [], "total_cents": 0} for r in conn.execute(
                "SELECT * FROM pipeline_stages WHERE pipeline_id = ? ORDER BY position, id", (chosen["id"],))]
            by_id = {s["id"]: s for s in stages}
            for d in conn.execute("SELECT o.*, k.first_name, k.last_name, k.company, k.email, k.phone FROM opportunities o "
                                  "JOIN contacts k ON k.id = o.contact_id WHERE o.pipeline_id = ? ORDER BY o.updated_at DESC",
                                  (chosen["id"],)):
                stage = by_id.get(d["stage_id"])
                if stage is not None:
                    stage["deals"].append(dict(d))
                    stage["total_cents"] += d["value_cents"]
            return {"pipelines": pipelines, "pipeline": chosen, "stages": stages}
        return crm._read(actor, agency_id, go, client_id=client_id)


def add_deal(crm: CrmService, actor: Actor, agency_id: int, client_id: int, *, contact_id: int, title: str, value: Any = 0,
             stage_id: int | None = None) -> int:
    title = (title or "").strip()[:120]
    if not title:
        raise Invalid("Name the deal, like Water heater install.")
    cents = dollars_to_cents(value)

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> int:
        crm._contact(conn, client_id, contact_id)
        pipeline = ensure_pipeline(conn, agency_id, client_id, crm._now())
        stage = conn.execute("SELECT * FROM pipeline_stages WHERE id = ? AND client_id = ?", (stage_id, client_id)).fetchone() \
            if stage_id else conn.execute("SELECT * FROM pipeline_stages WHERE pipeline_id = ? ORDER BY position LIMIT 1",
                                          (pipeline,)).fetchone()
        if stage is None:
            raise NotFound()
        now = crm._now()
        deal = int(conn.execute("INSERT INTO opportunities (agency_id, client_id, pipeline_id, stage_id, contact_id, title, "
                                "value_cents, status, owner, created_at, updated_at, closed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                                "?, ?, ?, ?)", (agency_id, client_id, stage["pipeline_id"], stage["id"], contact_id, title,
                                                cents, stage["kind"], str(actor), now, now,
                                                now if stage["kind"] != "open" else "")).lastrowid)
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="pipeline.update",
                 target_type="contact", target_id=contact_id, summary=f"Deal {title} in {stage['name']}")
        return deal
    return crm._run(actor, agency_id, "pipeline.update", client_id=client_id, apply=go)


def move_deal(crm: CrmService, actor: Actor, agency_id: int, client_id: int, deal_id: int, stage_id: int) -> None:
    moved: dict[str, Any] = {}

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        deal = conn.execute("SELECT * FROM opportunities WHERE id = ? AND client_id = ?", (deal_id, client_id)).fetchone()
        stage = conn.execute("SELECT * FROM pipeline_stages WHERE id = ? AND client_id = ?", (stage_id, client_id)).fetchone()
        if deal is None or stage is None or stage["pipeline_id"] != deal["pipeline_id"]:
            raise NotFound()
        if deal["stage_id"] == stage_id:
            return
        now = crm._now()
        conn.execute("UPDATE opportunities SET stage_id = ?, status = ?, updated_at = ?, closed_at = ? WHERE id = ?",
                     (stage_id, stage["kind"], now, now if stage["kind"] != "open" else "", deal_id))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="pipeline.update",
                 target_type="contact", target_id=deal["contact_id"], summary=f"{deal['title']} moved to {stage['name']}")
        moved.update(contact=deal["contact_id"], kind=stage["kind"])
    crm._run(actor, agency_id, "pipeline.update", client_id=client_id, apply=go)
    if moved:
        for hook in MOVE_HOOKS:
            hook(crm, client_id, deal_id, moved["contact"], stage_id, moved["kind"])


def set_stages(crm: CrmService, actor: Actor, agency_id: int, client_id: int, pipeline_id: int, names: list[str]) -> None:
    """The open stages, in order (Won and Lost stay last). A stage that still holds deals cannot be removed."""
    clean = [n.strip()[:60] for n in names if n and n.strip()]
    if not clean or len(clean) > 12 or len(set(n.lower() for n in clean)) != len(clean):
        raise Invalid("List 1 to 12 stage names, each once.")

    def go(conn: sqlite3.Connection, batch: str, p: Principal) -> None:
        if p.is_agent or "workflow.manage" not in p.allowed:
            raise Forbidden("workflow.manage")
        if conn.execute("SELECT 1 FROM pipelines WHERE id = ? AND client_id = ?", (pipeline_id, client_id)).fetchone() is None:
            raise NotFound()
        current = {r["name"].lower(): dict(r) for r in conn.execute(
            "SELECT * FROM pipeline_stages WHERE pipeline_id = ? AND kind = 'open'", (pipeline_id,))}
        keep = {n.lower() for n in clean}
        for name, stage in current.items():
            if name not in keep and conn.execute("SELECT 1 FROM opportunities WHERE stage_id = ?", (stage["id"],)).fetchone():
                raise Invalid(f"Move the deals out of {stage['name']} first.")
        for name, stage in current.items():
            if name not in keep:
                conn.execute("DELETE FROM pipeline_stages WHERE id = ?", (stage["id"],))
        for position, name in enumerate(clean):
            if name.lower() in current:
                conn.execute("UPDATE pipeline_stages SET name = ?, position = ? WHERE id = ?",
                             (name, position, current[name.lower()]["id"]))
            else:
                conn.execute("INSERT INTO pipeline_stages (pipeline_id, client_id, name, position, kind) VALUES (?, ?, ?, ?, "
                             "'open')", (pipeline_id, client_id, name, position))
        for offset, kind in enumerate(("won", "lost")):
            conn.execute("UPDATE pipeline_stages SET position = ? WHERE pipeline_id = ? AND kind = ?",
                         (len(clean) + offset, pipeline_id, kind))
        crm._log(conn, agency_id=agency_id, client_id=client_id, batch_id=batch, actor=str(actor), action="pipeline.update",
                 target_type="pipeline", target_id=pipeline_id, summary="Stages changed")
    crm._run(actor, agency_id, "pipeline.update", client_id=client_id, apply=go)


def deals_for_contact(crm: CrmService, actor: Actor, agency_id: int, client_id: int, contact_id: int) -> list[dict[str, Any]]:
    def go(conn: sqlite3.Connection, p: Principal) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute("SELECT o.*, s.name AS stage_name FROM opportunities o JOIN pipeline_stages s ON "
                                              "s.id = o.stage_id WHERE o.contact_id = ? AND o.client_id = ? ORDER BY o.id DESC",
                                              (contact_id, client_id))]
    return crm._read(actor, agency_id, go, client_id=client_id)

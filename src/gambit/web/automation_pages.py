"""Pipeline board and automations pages in the Agency area (2026-11-23, project 5). Same rules as the other Agency
pages: private, no-store, POSTs need the same origin and CSRF, 404 outside the member's agency or visible clients.
Members (staff too) see and move deals; automations and stages are owner and admin only."""

from __future__ import annotations

from typing import Any

from flask import redirect, request, url_for

from gambit.automations import pipelines, workflows
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.web.agency_routes import AgencyPages

ENDPOINTS = ("agency_pipeline", "agency_automations", "agency_automation")


def money_cents(cents: int | None) -> str:
    value = (cents or 0) / 100
    return f"${value:,.0f}" if float(value).is_integer() else f"${value:,.2f}"


def register_automation_pages(app: Any, *, pages: AgencyPages, service: Any) -> None:
    app.jinja_env.filters["money_cents"] = money_cents
    def can_manage(actor: Actor, agency_id: int, client_id: int) -> bool:
        def go(conn: Any, p: Any) -> bool:
            return not p.is_agent and "workflow.manage" in p.allowed
        return bool(service()._read(actor, agency_id, go, client_id=client_id))

    def require_manage(actor: Actor, agency_id: int, client_id: int) -> None:
        if not can_manage(actor, agency_id, client_id):
            raise Forbidden("workflow.manage")

    def can_run(actor: Actor, agency_id: int, client_id: int) -> bool:
        """Staff may start an existing automation for a list (not change it), within the clients they may see."""
        def go(conn: Any, p: Any) -> bool:
            return not p.is_agent and "workflow.enroll" in p.allowed
        return bool(service()._read(actor, agency_id, go, client_id=client_id))

    def list_flows(actor: Actor, agency_id: int, client_id: int) -> list[dict[str, Any]]:
        if not can_run(actor, agency_id, client_id):
            return []
        return [f for f in workflows.list_workflows(service(), actor, agency_id, client_id)
                if f["trigger"] == "list" and f["active"]]

    # ------------------------------------------------------------------ pipeline
    @app.route("/agency/c/<int:client_id>/pipeline", methods=["GET", "POST"], endpoint="agency_pipeline")
    @pages.guarded
    def agency_pipeline(client_id: int) -> Any:
        crm = service()
        actor, agency_id, _row, _rows = pages.context()
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "add":
                pipelines.add_deal(crm, actor, agency_id, client_id, contact_id=f.get("contact_id", 0, type=int),
                                   title=f.get("title", ""), value=f.get("value", "0"),
                                   stage_id=f.get("stage_id", type=int))
                pages.notice("Deal added.")
            elif op == "move":
                pipelines.move_deal(crm, actor, agency_id, client_id, f.get("deal_id", 0, type=int),
                                    f.get("stage_id", 0, type=int))
            elif op == "stages":
                pipelines.set_stages(crm, actor, agency_id, client_id, f.get("pipeline_id", 0, type=int),
                                     f.get("names", "").splitlines())
                pages.notice("Stages saved.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(f.get("back") if (f.get("back") or "").startswith("/agency/") else
                            url_for("agency_pipeline", client_id=client_id))
        found = pipelines.board(crm, actor, agency_id, client_id, request.args.get("pipeline", type=int))
        contacts, _total = crm.list_contacts(actor, agency_id, client_id)
        manage = can_manage(actor, agency_id, client_id)
        return pages.client_page("pipeline.html", client_id, board=found, contacts=contacts, can_manage=manage,
                                 list_flows=[] if manage else list_flows(actor, agency_id, client_id))

    # ------------------------------------------------------------------ automations
    @app.route("/agency/c/<int:client_id>/automations", methods=["GET", "POST"], endpoint="agency_automations")
    @pages.guarded
    def agency_automations(client_id: int) -> Any:
        crm = service()
        actor, agency_id, _row, _rows = pages.context()
        require_manage(actor, agency_id, client_id)
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "template":
                wf = workflows.from_template(crm, actor, agency_id, client_id, f.get("key", ""))
                pages.notice("Added. Check its messages, then it runs by itself.")
                return redirect(url_for("agency_automation", client_id=client_id, workflow_id=wf))
            if op == "review":
                workflows.set_review(crm, actor, agency_id, client_id, link=f.get("link", ""), message=f.get("message", ""))
                pages.notice("Review link saved.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_automations", client_id=client_id))
        return pages.client_page("automations.html", client_id, flows=workflows.list_workflows(crm, actor, agency_id, client_id),
                                 templates=workflows.TEMPLATES, triggers=workflows.TRIGGERS,
                                 review=workflows.review_settings(crm, actor, agency_id, client_id),
                                 running=app.config.get("MESSAGING_RUNTIME") is not None)

    @app.route("/agency/c/<int:client_id>/automations/<int:workflow_id>", methods=["GET", "POST"],
               endpoint="agency_automation")
    @pages.guarded
    def agency_automation(client_id: int, workflow_id: int) -> Any:
        crm = service()
        actor, agency_id, _row, _rows = pages.context()
        manage = can_manage(actor, agency_id, client_id)
        if not manage and not can_run(actor, agency_id, client_id):
            raise Forbidden("workflow.manage")
        flow = workflows.get_workflow(crm, actor, agency_id, client_id, workflow_id)
        if not manage and not (flow["trigger"] == "list" and flow["active"]):
            raise NotFound()   # staff see only automations they can run for a list
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if not manage and op != "run":
                raise Forbidden("workflow.manage")   # staff run, never change
            if op == "toggle":
                workflows.update_workflow(crm, actor, agency_id, client_id, workflow_id, active=not flow["active"])
                pages.notice("Turned on." if not flow["active"] else "Turned off. Contacts waiting in it were stopped.")
            elif op == "messages":
                steps = flow["steps"]
                for i, step in enumerate(steps):
                    if step["type"] in ("text", "email") and f"step_{i}_body" in f:
                        step["body"] = f.get(f"step_{i}_body", "")
                    if step["type"] == "email" and f"step_{i}_subject" in f:
                        step["subject"] = f.get(f"step_{i}_subject", "")
                workflows.update_workflow(crm, actor, agency_id, client_id, workflow_id, steps=steps,
                                          **({"name": f["name"]} if f.get("name") else {}))
                pages.notice("Saved.")
            elif op == "run":
                ids = [int(x) for x in f.getlist("contact_ids") if x.isdigit()]
                tag = f.get("tag_id", type=int)
                added = workflows.enroll_list(crm, actor, agency_id, client_id, workflow_id, contact_ids=ids, tag_id=tag)
                pages.notice(f"Started for {added} contacts.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_automation", client_id=client_id, workflow_id=workflow_id))
        return pages.client_page("automation.html", client_id, flow=flow, step_labels=workflows.STEPS,
                                 triggers=workflows.TRIGGERS, tags=crm.list_tags(actor, agency_id, client_id),
                                 can_manage=manage)

    # ------------------------------------------------------------------ the contact page
    def contact_extras(actor: Actor, agency_id: int, client_id: int, contact_id: int) -> dict[str, Any]:
        crm = service()
        stages = pipelines.board(crm, actor, agency_id, client_id)["stages"]
        return {"deals": pipelines.deals_for_contact(crm, actor, agency_id, client_id, contact_id), "deal_stages": stages,
                "contact_runs": workflows.runs_for_contact(crm, actor, agency_id, client_id, contact_id)}
    app.config.setdefault("AGENCY_CONTACT_MORE", []).append(contact_extras)

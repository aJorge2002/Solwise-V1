"""Pipeline board and automations pages in the Agency area (2026-11-23, project 5). Same rules as the other Agency
pages: private, no-store, POSTs need the same origin and CSRF, 404 outside the member's agency or visible clients.
Members (staff too) see and move deals; automations and stages are owner and admin only."""

from __future__ import annotations

from typing import Any

from flask import jsonify, make_response, redirect, request, url_for
from werkzeug.exceptions import RequestEntityTooLarge

from gambit.web.ui_words import contacts_word
from gambit.automations import campaigns, describe, hooks, pipelines, workflows
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.web.agency_routes import AgencyPages
from gambit.web.capture_routes import Limits
from gambit.web.chat_limits import ChatRateLimit

ENDPOINTS = ("agency_pipeline", "agency_automations", "agency_automation", "agency_email_list")
PUBLIC_ENDPOINTS = ("hook_automation",)   # 2026-11-24: another app starts an automation through its secret address


def money_cents(cents: int | None) -> str:
    value = (cents or 0) / 100
    return f"${value:,.0f}" if float(value).is_integer() else f"${value:,.2f}"


def stopped_note(count: int) -> str:
    """The notice's second sentence when a change to the steps stopped contacts waiting in the automation."""
    if not count:
        return ""
    return (" 1 contact waiting in it was stopped because the steps changed." if count == 1 else
            f" {count} contacts waiting in it were stopped because the steps changed.")


def edited_steps(steps: list[dict[str, Any]], form: Any) -> list[dict[str, Any]]:
    """The steps with the builder form's fields put in (``step_<i>_<field>``); a field not sent keeps its value.
    ``update_workflow`` checks the result (2026-11-24)."""
    fields = {"text": {"body": "body"}, "email": {"subject": "subject", "body": "body"},
              "wait": {"amount": "amount", "unit": "unit"}, "before_appointment": {"hours": "hours"},
              "move_stage": {"stage_id": "stage"}, "send_to_app": {"url": "url"},
              **{k: {"prompt": "prompt", "approve": "approve", "replies": "replies",
                                 "listen_days": "listen_days"} for k in workflows.AI_STEPS},
              **{k: {"tag_id": "tag"} for k in workflows.TAG_STEPS}}
    out = []
    for i, old in enumerate(steps):
        step = dict(old)
        for key, field in fields.get(old["type"], {}).items():
            if f"step_{i}_{field}" in form:
                step[key] = form.get(f"step_{i}_{field}", "")
                if key == "approve":   # 2026-11-24 (agents): a yes or no choice
                    step[key] = step[key] == "1"
        out.append(step)
    return out


def register_automation_pages(app: Any, *, pages: AgencyPages, service: Any, ledger: Any = None, limits: Any = None) -> None:
    """``ledger`` (a callable giving the AI ledger) and ``limits`` meter Sol's builds (2026-11-24 review); without them
    a priced Sol builder is not set up."""
    app.jinja_env.filters["money_cents"] = money_cents
    # 2026-11-24: Sol's builds per agency per day, in memory like the other limits (a restart clears the counts)
    app.config.setdefault("AUTOMATION_SOL_LIMIT", ChatRateLimit(per_hour=describe.DAILY_BUILDS, per_day=describe.DAILY_BUILDS))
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
            if op == "build":   # 2026-11-24: built from scratch, it starts off with one email to change
                trig = f.get("trigger", "")
                ref = f.get("form_id", type=int) if trig == "form" else f.get("stage_id", type=int) if trig == "stage" else None
                wf = workflows.add_workflow(crm, actor, agency_id, client_id, name=f.get("name", ""), trigger=trig,
                                            steps=[dict(workflows.STARTER)], trigger_ref=ref or None, active=False)
                pages.notice("Built. It is off for now: set up its steps, then turn it on.")
                return redirect(url_for("agency_automation", client_id=client_id, workflow_id=wf))
            if op == "describe":   # 2026-11-24: Sol builds it from one sentence; it starts off
                builder = app.config.get("AUTOMATION_BUILDER")
                if builder is None:
                    raise Invalid(describe.NOT_SET_UP)
                limit, key = app.config["AUTOMATION_SOL_LIMIT"], f"agency:{agency_id}"
                if limit.check(key) is not None:
                    raise Invalid(describe.limit_message())
                choices = describe.choices_for(crm, actor, agency_id, client_id)
                built = describe.build_from_words(f.get("words", ""), choices=choices, client=builder,
                                                  on_call=lambda: limit.record(key),
                                                  ledger=ledger() if ledger is not None else None, limits=limits,
                                                  owner=actor.id)
                wf = describe.save_built(crm, actor, agency_id, client_id, built, choices)
                pages.notice("Sol built this. Check it, then turn it on.")
                return redirect(url_for("agency_automation", client_id=client_id, workflow_id=wf))
            if op == "review":
                workflows.set_review(crm, actor, agency_id, client_id, link=f.get("link", ""), message=f.get("message", ""))
                pages.notice("Review link saved.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_automations", client_id=client_id))
        groups = [(g, [(k, t) for k, t in workflows.TEMPLATES.items() if t["group"] == g]) for g in workflows.GROUPS]
        return pages.client_page("automations.html", client_id, flows=workflows.list_workflows(crm, actor, agency_id, client_id),
                                 groups=groups, triggers=workflows.TRIGGERS,
                                 choices=workflows.builder_choices(crm, actor, agency_id, client_id),
                                 review=workflows.review_settings(crm, actor, agency_id, client_id),
                                 running=app.config.get("MESSAGING_RUNTIME") is not None,
                                 sol_ready=app.config.get("AUTOMATION_BUILDER") is not None, sol_max=describe.MAX_WORDS)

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
            elif op in ("messages", "save"):   # 2026-11-24: one form saves every step; its buttons also move or remove one
                steps = edited_steps(flow["steps"], f)
                what, _, at = f.get("do", "save").partition(":")
                i = int(at) if at.isdigit() else -1
                moved = False   # 2026-11-24 review: a move or a removal stops the contacts waiting in it
                if what == "remove" and 0 <= i < len(steps):
                    if len(steps) == 1:
                        raise Invalid("An automation needs at least one step. Add another step before you remove this one.")
                    steps.pop(i)
                    moved = True
                elif what == "up" and 0 < i < len(steps):
                    steps[i - 1], steps[i] = steps[i], steps[i - 1]
                    moved = True
                elif what == "down" and 0 <= i < len(steps) - 1:
                    steps[i], steps[i + 1] = steps[i + 1], steps[i]
                    moved = True
                values: dict[str, Any] = {"steps": steps, **({"name": f["name"]} if f.get("name") else {})}
                if f.get("trigger"):
                    trig = f["trigger"]
                    values["trigger"] = trig
                    values["trigger_ref"] = (f.get("form_id", type=int) if trig == "form" else
                                             f.get("stage_id", type=int) if trig == "stage" else None) or None
                stopped = workflows.update_workflow(crm, actor, agency_id, client_id, workflow_id, restructured=moved,
                                                    **values)
                pages.notice({"up": "Moved up.", "down": "Moved down.", "remove": "Step removed."}.get(what, "Saved.")
                             + stopped_note(stopped))
            elif op == "add_step":
                kind = f.get("step_type", "")
                tags = workflows.builder_choices(crm, actor, agency_id, client_id)["tags"]
                stage = pipelines.board(crm, actor, agency_id, client_id)["stages"][0]["id"] if kind == "move_stage" else None
                step = workflows.starter_step(kind, tag_id=tags[0]["id"] if tags else None, stage_id=stage,
                                              url=f.get("step_url", "") if kind == "send_to_app" else "")
                stopped = workflows.update_workflow(crm, actor, agency_id, client_id, workflow_id,
                                                    steps=flow["steps"] + [step], restructured=True)
                pages.notice("Step added at the end." + stopped_note(stopped))
            elif op == "hook":   # 2026-11-24: a new secret address for another app; shown this once only
                token = hooks.new_address(crm, actor, agency_id, client_id, workflow_id)
                base = app.config.get("PUBLIC_URL_FOR_LINKS") or request.host_url.rstrip("/")
                pages.notice(f"New address made. Copy it now, it is shown only this once: "
                             f"{base}{url_for('hook_automation', token=token)} The old address no longer works.")
            elif op == "run":
                ids = [int(x) for x in f.getlist("contact_ids") if x.isdigit()]
                tag = f.get("tag_id", type=int)
                added = workflows.enroll_list(crm, actor, agency_id, client_id, workflow_id, contact_ids=ids, tag_id=tag)
                pages.notice(f"Started for {added} contacts.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_automation", client_id=client_id, workflow_id=workflow_id))
        sends = manage and any(s["type"] == "send_to_app" for s in flow["steps"])
        return pages.client_page("automation.html", client_id, flow=flow, step_labels=workflows.STEPS,
                                 add_kinds=workflows.offered_steps(),
                                 triggers=workflows.TRIGGERS, tags=crm.list_tags(actor, agency_id, client_id),
                                 can_manage=manage, units=workflows.UNITS, tag_steps=workflows.TAG_STEPS,
                                 choices=workflows.builder_choices(crm, actor, agency_id, client_id) if manage else None,
                                 hook=hooks.address_info(crm, actor, agency_id, client_id, workflow_id)
                                 if manage and flow["trigger"] == "webhook" else None,
                                 signing_key=hooks.key_from_root(app.config.get("AUTOMATION_SIGNING_ROOT"), workflow_id)
                                 if sends else None, sends=sends)

    # ------------------------------------------------------------------ email a list (2026-11-24, part F)
    @app.route("/agency/c/<int:client_id>/email-list", methods=["GET", "POST"], endpoint="agency_email_list")
    @pages.guarded
    def agency_email_list(client_id: int) -> Any:
        crm = service()
        actor, agency_id, _row, _rows = pages.context()
        require_manage(actor, agency_id, client_id)
        if request.method == "POST" and request.form.get("op") == "stop":   # 3c (spec 8.12, 10): Stop sending
            got = campaigns.stop(crm, actor, agency_id, client_id, request.form.get("workflow", type=int) or 0)
            n, m = got["stopped"], got["gone"]
            pages.notice("Nothing was waiting. All of it had gone." if not n else
                         f"Stopped. {n} email{'' if n == 1 else 's'} did not go."
                         + (f" {m} had already gone." if m else ""))
            return redirect(url_for("agency_email_list", client_id=client_id))
        if request.method == "POST":
            f = request.form
            got = campaigns.send(crm, actor, agency_id, client_id, subject=f.get("subject", ""), body=f.get("body", ""),
                                 tag_id=f.get("tag_id", type=int))
            pages.notice(f"Sending to {contacts_word(got['can_email'])}. Emails go out over the next few minutes.")
            return redirect(url_for("agency_email_list", client_id=client_id))
        audiences = campaigns.audiences(crm, actor, agency_id, client_id)
        picked = next((a for a in audiences if a["id"] == request.args.get("tag", type=int)), None)
        return pages.client_page("email_list.html", client_id, audiences=audiences, picked=picked,
                                 sends=campaigns.past_sends(crm, actor, agency_id, client_id),
                                 placeholders=campaigns.PLACEHOLDERS,
                                 running=app.config.get("MESSAGING_RUNTIME") is not None)

    # ------------------------------------------------------------------ another app starts an automation (public)
    hook_limit = Limits(hooks.PER_MINUTE, 60)
    hook_ip_limit = Limits(hooks.PER_MINUTE_PER_IP, 60)   # 2026-11-24 review: checked first, so random tokens cost little

    @app.post("/hooks/automation/<token>", endpoint="hook_automation")
    def hook_automation(token: str) -> Any:
        """No session and no CSRF: the secret address is the key. Never logs the token."""
        def answer(body: dict[str, Any], status: int) -> Any:
            response = make_response(jsonify(body), status)
            response.headers["Cache-Control"] = "no-store"
            return response
        busy = {"ok": False, "error": "Too many requests. Wait a minute, then send again."}
        if not hook_ip_limit.allow(f"hookip:{request.remote_addr}"):
            return answer(busy, 429)
        if not hook_limit.allow("hook:" + hooks.token_hash(token)):
            return answer(busy, 429)
        too_big = {"ok": False, "error": "That is too much to send. Keep it under 20 KB."}
        if (request.content_length or 0) > hooks.MAX_BODY:
            return answer(too_big, 413)
        request.max_content_length = hooks.MAX_BODY   # also caps a body sent without a length
        try:
            data = request.get_json(silent=True) if request.is_json else request.form.to_dict()
        except RequestEntityTooLarge:
            return answer(too_big, 413)
        if not isinstance(data, dict):
            return answer({"ok": False, "error": "Send JSON or form fields."}, 400)
        try:
            hooks.receive(service(), token, data)
        except NotFound:
            return answer({"ok": False, "error": "Not found."}, 404)
        except Invalid as error:
            return answer({"ok": False, "error": str(error)}, 400)
        return answer({"ok": True}, 200)

    # ------------------------------------------------------------------ the contact page
    def contact_extras(actor: Actor, agency_id: int, client_id: int, contact_id: int) -> dict[str, Any]:
        crm = service()
        stages = pipelines.board(crm, actor, agency_id, client_id)["stages"]
        return {"deals": pipelines.deals_for_contact(crm, actor, agency_id, client_id, contact_id), "deal_stages": stages,
                "contact_runs": workflows.runs_for_contact(crm, actor, agency_id, client_id, contact_id)}
    app.config.setdefault("AGENCY_CONTACT_MORE", []).append(contact_extras)

"""Account templates pages in the Agency area (2026-11-24, spec docs/superpowers/specs/2026-11-24-account-templates-design.md):
the agency page lists the ready packs and the saved templates (rename, delete, download, upload); the client page saves
the client as a template and applies one with a preview first, then offers "Turn them all on" for what it added; the add
client form can start from one. Same rules as the other Agency pages: private, no-store, POSTs need the same origin and
CSRF, owner and admin only (staff and agents get 404), another agency's template or client is 404."""

from __future__ import annotations

from typing import Any

from flask import make_response, redirect, request, url_for

from gambit.automations import account_templates as at
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.store import slugify
from gambit.web.agency_routes import AgencyPages

ENDPOINTS = ("agency_account_templates", "agency_client_account_template")


class Setups:
    """What the add client form uses (``app.config["AGENCY_ACCOUNT_TEMPLATES"]``)."""

    def __init__(self, service: Any) -> None:
        self.service = service

    def choices(self, actor: Actor, agency_id: int) -> list[dict[str, Any]]:
        try:
            return at.choices(self.service(), actor, agency_id)
        except Forbidden:
            return []   # staff never see the select

    def apply(self, actor: Actor, agency_id: int, client_id: int, ref: str) -> dict[str, Any]:
        crm = self.service()
        try:
            name, body = at.body_for(crm, actor, agency_id, ref)
        except NotFound:
            raise Invalid("That template is not there any more. Pick another.") from None
        return at.apply(crm, actor, agency_id, client_id, body, name=name)


def register_account_template_pages(app: Any, *, pages: AgencyPages, service: Any) -> None:
    app.config["AGENCY_ACCOUNT_TEMPLATES"] = Setups(service)

    def require_manage(actor: Actor, agency_id: int, client_id: int | None = None) -> None:
        def go(conn: Any, p: Any) -> bool:
            return not p.is_agent and "workflow.manage" in p.allowed
        if not service()._read(actor, agency_id, go, client_id=client_id):
            raise Forbidden("workflow.manage")

    def download(name: str, description: str, body: dict[str, Any]) -> Any:
        response = make_response(at.to_file(name, description, body))
        response.headers["Content-Type"] = "application/json; charset=utf-8"
        response.headers["Content-Disposition"] = f'attachment; filename="{slugify(name) or "template"}.json"'
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/agency/account-templates", methods=["GET", "POST"], endpoint="agency_account_templates")
    @pages.guarded
    def agency_account_templates() -> Any:
        crm = service()
        actor, agency_id, _row, _rows = pages.context()
        require_manage(actor, agency_id)
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "download":
                ref = f.get("ref", "")
                name, body = at.body_for(crm, actor, agency_id, ref)
                described = {c["ref"]: c["description"] for c in at.choices(crm, actor, agency_id)}
                return download(name, described.get(ref, ""), body)
            if op == "upload":
                upload = request.files.get("file")
                if upload is None or not upload.filename:
                    raise Invalid("Choose a template file first.")
                name, description, body = at.read_file(upload.read(at.MAX_FILE + 1))
                at.save_upload(crm, actor, agency_id, name=name, description=description, body=body)
                pages.notice(f"Saved {name}. Open a client to apply it.")
            elif op == "rename":
                at.rename_saved(crm, actor, agency_id, template_id(f.get("template_id", "")), name=f.get("name", ""),
                                description=f.get("description", ""))
                pages.notice("Saved.")
            elif op == "delete":
                at.delete_saved(crm, actor, agency_id, template_id(f.get("template_id", "")))
                pages.notice("Template deleted. Clients set up from it keep what they have.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_account_templates"))
        packs = [c for c in at.choices(crm, actor, agency_id) if c["kind"] == "pack"]
        return pages.render("account_templates.html", packs=packs, saved=at.list_saved(crm, actor, agency_id),
                            max_saved=at.MAX_SAVED)

    @app.route("/agency/c/<int:client_id>/account-template", methods=["GET", "POST"],
               endpoint="agency_client_account_template")
    @pages.guarded
    def agency_client_account_template(client_id: int) -> Any:
        crm = service()
        actor, agency_id, _row, _rows = pages.context()
        require_manage(actor, agency_id, client_id)
        here = url_for("agency_client_account_template", client_id=client_id)
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "save":
                at.save_from_client(crm, actor, agency_id, client_id, name=f.get("name", ""),
                                    description=f.get("description", ""))
                notes = at.capture_notes(crm, actor, agency_id, client_id)
                pages.notice("Saved as a template." + (" " + " ".join(notes) if notes else ""))
            elif op == "apply":
                name, body = at.body_for(crm, actor, agency_id, f.get("ref", ""))
                report = at.apply(crm, actor, agency_id, client_id, body, name=name)
                pages.notice(applied_note(name, report))
                return redirect(url_for("agency_client_account_template", client_id=client_id, done=report["batch"]))
            elif op == "turn_on":
                count = at.turn_on_added(crm, actor, agency_id, client_id, f.get("batch", ""))
                pages.notice(f"Turned on {count} automation{'' if count == 1 else 's'}.")
                return redirect(url_for("agency_client_account_template", client_id=client_id, done=f.get("batch", "")))
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(here)
        ref = request.args.get("ref", "")
        chosen = shown = None
        if ref:
            name, body = at.body_for(crm, actor, agency_id, ref)
            chosen, shown = {"ref": ref, "name": name}, at.preview(crm, actor, agency_id, client_id, body)
        batch = request.args.get("done", "")
        return pages.client_page("account_template.html", client_id, choices=at.choices(crm, actor, agency_id),
                                 chosen=chosen, shown=shown, sections=at.SECTIONS, batch=batch,
                                 added=at.added_in(crm, actor, agency_id, client_id, batch) if batch else [])


def template_id(raw: str) -> int:
    """A saved template's id from a form: plain digits that fit SQLite's integer, else not found (404)."""
    raw = (raw or "").strip()
    if not (raw.isascii() and raw.isdigit()) or len(raw) >= 19:
        raise NotFound()
    return int(raw)


def applied_note(name: str, report: dict[str, Any]) -> str:
    added = sum(len(v) for v in report["added"].values())
    skipped = sum(len(v) for v in report["skipped"].values())
    parts = [f"Applied {name}: added {added}, skipped {skipped} already here."]
    if report["added"]["automations"]:
        parts.append("Its automations are off. Check them, then turn them on.")
    if report.get("booking_off"):
        parts.append("Booking types stay off until this client has a person who can be booked.")
    return " ".join(parts + report["notes"])

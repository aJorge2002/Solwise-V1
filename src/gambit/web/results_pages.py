"""Results (2026-11-23, project 6): the Retell webhook (public, signed with the agency's Retell key) and each client's
results report page (members; settings and sending for owners and admins; cost for owners and admins)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from flask import abort, make_response, redirect, request, url_for

from gambit.crm import today
from gambit.crm.errors import Forbidden, Invalid
from gambit.results import report, retell
from gambit.web.agency_routes import AgencyPages

ENDPOINTS = ("agency_report", "agency_results", "agency_results_send")   # 2026-11-27: Stage 7 monthly reports
PUBLIC_ENDPOINTS = ("hook_retell",)


def register_results_pages(app: Any, *, pages: AgencyPages, service: Callable[[], Any],
                           sealer: Callable[[], Any], public_url: Callable[[], str | None] = lambda: None) -> None:
    @app.post("/hooks/retell", endpoint="hook_retell")
    def hook_retell() -> Any:
        if sealer() is None:
            abort(404)
        body = request.get_data(as_text=True) or ""
        if len(body) > 2_000_000:
            abort(413)
        outcome = retell.handle(service(), sealer(), body, request.headers.get("x-retell-signature", ""))
        if outcome == "refused":
            abort(403)
        response = make_response("", 200)
        response.headers["Cache-Control"] = "no-store"
        return response

    # ------------------------------------------------------------------ Stage 7: monthly client reports (2026-11-27)
    @app.get("/agency/results", endpoint="agency_results")
    @pages.guarded
    def agency_results() -> Any:
        from gambit.results import drafts
        actor, agency_id, _row, _rows = pages.context()
        return pages.render("results.html", drafts=drafts.ready(service(), actor, agency_id),
                            results=pages.month_band())   # 2026-12-09: the agency's own numbers too

    @app.post("/agency/results/<int:draft_id>/send", endpoint="agency_results_send")
    @pages.guarded
    def agency_results_send(draft_id: int) -> Any:
        from gambit.results import drafts
        actor, agency_id, _row, _rows = pages.context()

        def app_link(client_id: int) -> str:
            """The business owner's app, on GAMBIT_PUBLIC_URL when set (the email leaves this server)."""
            if "client_app_home" not in app.view_functions:
                return ""
            root = public_url()
            path = url_for("client_app_home", client_id=client_id)
            return root.rstrip("/") + path if root else url_for("client_app_home", client_id=client_id, _external=True)
        try:
            to = drafts.send(service(), actor, agency_id, draft_id, app_link=app_link)
            pages.notice(f"Sent to {to}. It reaches them within a few minutes.")
        except Invalid as refused:
            pages.notice(str(refused))
        return redirect(url_for("agency_results"))

    @app.route("/agency/c/<int:client_id>/report", methods=["GET", "POST"], endpoint="agency_report")
    @pages.guarded
    def agency_report(client_id: int) -> Any:
        crm = service()
        actor, agency_id, _row, _rows = pages.context()
        client = crm.get_client(actor, agency_id, client_id)
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "settings":
                report.set_reporting(crm, actor, agency_id, client_id, summary_email=f.get("summary_email", ""),
                                     report_email=f.get("report_email", ""), monthly=f.get("monthly") == "1")
                pages.notice("Saved.")
            elif op == "retell_done":
                retell.deleted_in_retell(crm, actor, agency_id, client_id)
                pages.notice("Cleared.")
            elif op == "send":
                to = report.email_report(crm, actor, agency_id, client_id, start=f.get("start", ""), end=f.get("end", ""),
                                         url=lambda path: path)
                pages.notice(f"Report on its way to {to}.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_report", client_id=client_id, start=f.get("start") or None,
                                    end=f.get("end") or None))
        period = request.args.get("period", "month")
        start, end = report.preset(period, today.today_for(client, crm._now()))
        start, end = request.args.get("start") or start, request.args.get("end") or end
        found = report.build(crm, actor, agency_id, client_id, start=start, end=end)
        try:
            retell_calls = retell.calls_to_delete(crm, actor, agency_id, client_id)
        except Forbidden:
            retell_calls = []
        return pages.client_page("report.html", client_id, found=found, labels=report.LABELS, period=period, wins=report.wins,
                                 retell_calls=retell_calls,
                                 settings=report.reporting(crm, actor, agency_id, client_id),
                                 last_day=date.fromisoformat(end).toordinal() - 1, date_from_ordinal=date.fromordinal)

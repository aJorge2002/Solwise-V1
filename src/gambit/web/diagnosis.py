"""The unified business diagnosis page: ``GET /diagnosis/<business_id>``.

Read-only. It opens this signed-in owner's latest saved financial report for the business and the business's saved
website research, and hands both to ``gambit.insights.diagnosis``. It never calls the AI, never fetches a website,
and never writes anything: no database row, no file, no cache.

What the route guarantees:

* Signed in (the endpoint is in ``PRIVATE_ENDPOINTS``) and ``Cache-Control: no-store``.
* The business id is untrusted: it must name a real, saved, non-sample business or the answer is a plain 404.
  Choosing a business proves nothing about owning it. The financial report is found only through the CALLER's own
  workspace for that business, and the research only in the CALLER's research folder, so another account's
  evidence can never appear here.
* A saved report that fails its integrity check or cannot be read is explained, never guessed at.
* ``?report=<id>`` is an explicit owner choice of which saved report to diagnose (used when saved times tie). It is checked
  against the caller's own reports for this business, is never stored, and changes nothing about the default ordering.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from flask import abort, g, make_response, render_template, request

from gambit.books_store.repository import BooksStoreError
from gambit.insights.diagnosis import build_diagnosis, choose_latest_report, choose_report

log = logging.getLogger(__name__)

FINANCIAL_UNREADABLE = "The report did not pass its integrity check and was not used."


def register_diagnosis_routes(
    app: Any, *, auth_on: Callable[[], bool], disabled_page: Callable[[], Any], ensure_csrf: Callable[[], str],
    books: Callable[[], Any], find_business: Callable[[str], Any],
    load_research: Callable[[str], tuple[dict[str, Any] | None, str | None]],
) -> None:
    @app.get("/diagnosis/<business_id>", endpoint="business_diagnosis")
    def business_diagnosis(business_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        business = find_business(business_id)
        if business is None:
            abort(404)
        ensure_csrf()
        owner, service = g.user.id, books()

        report, report_id, financial_problem = None, None, None
        workspace = service.find_workspace_for_business(owner, business.business_id)  # this owner's only; reading creates nothing
        reports = service.list_reports(owner, workspace.workspace_id) if workspace is not None else []
        requested = request.args.get("report")
        if requested is None:
            selection = choose_latest_report(reports)  # by saved time; a tie is never broken silently (see its docstring)
        else:
            # An explicit choice. The id is untrusted: it must be one of THIS owner's reports for THIS business (the listing above
            # is already scoped to both), so another owner's or another business's report is a plain 404, like an unknown id.
            selection = choose_report(reports, requested)
            if selection is None:
                abort(404)
        if selection["state"] in ("unique", "chosen"):
            try:
                report, report_id = service.get_report(owner, selection["report_id"]), selection["report_id"]
            except BooksStoreError:
                log.error("A stored financial report failed its integrity check (report_id=%s)", selection["report_id"][:80])
                financial_problem = FINANCIAL_UNREADABLE

        research, research_problem = load_research(business.business_id)
        diagnosis = build_diagnosis(
            business_name=business.name, report=report, report_id=report_id, research=research, selection=selection,
            research_problem=research_problem, financial_problem=financial_problem,
        )
        return make_response(render_template("diagnosis.html", page="financials", business=business, d=diagnosis))

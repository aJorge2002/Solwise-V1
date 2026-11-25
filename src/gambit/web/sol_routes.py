"""Sol's routes (spec 2026-10-13, section 3.2). All four are private endpoints: with accounts on, a signed-out request is sent to
sign in before the route runs, so it never reaches a search, a fetch or a model. POSTs need CSRF and same origin; every answer
is ``no-store``. Page hints from the browser (path, tab, report, sales) are only hints: the report and sales ids are checked
against this owner's own (anything else is the same 404 as elsewhere), and the model only ever sees what code selects."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from typing import Any

from flask import g, jsonify, make_response, request, url_for
from werkzeug.exceptions import NotFound

from gambit.insights import chat, sol, sol_chips
from gambit.insights.patterns import notable_patterns
from gambit.insights.sales_overview import build_overview
from gambit.research import groq
from gambit.web import sol_limits
from gambit.web.areas_page import load_owner_data
from gambit.web.owner_refs import saved_owner_refs
from gambit.web.sales_flow import upload_currency

CONSENT_VERSION = 1
_TAB = re.compile(r"[a-z]{1,20}")
_PAGES = (("/dashboard", "dashboard"), ("/areas", "dashboard"), ("/financials/reports", "report"), ("/financials/check", "upload"),
          ("/workspace", "upload"), ("/help", "help"))


def page_kind(path: str) -> str:
    for prefix, kind in _PAGES:
        if path.startswith(prefix):
            return kind
    return "other"


def register_sol_routes(app: Any, *, auth_on: Callable[[], bool], check_csrf: Callable[[], None], require_same_origin: Callable[[], None],
                        ledger: Callable[[], Any], client_factory: Callable[[], Any], environ: Callable[[], Any], pricing: Any,
                        limits: Any, books: Callable[[], Any], sales_store: Callable[[], Any], chat_store: Callable[[], Any],
                        sol_limit: Callable[[], Any], tools_enabled: Callable[[], bool],
                        search: Callable[[str, str], Mapping[str, Any]]) -> None:
    def reply_json(payload: dict[str, Any], status: int = 200) -> Any:
        response = make_response(jsonify(payload), status)
        response.headers["Cache-Control"] = "no-store"
        return response

    def hint(source: Mapping[str, Any], name: str, limit: int = 80) -> str:
        return str(source.get(name, ""))[:limit]

    def build_context(owner: str, source: Mapping[str, Any]) -> sol.SolContext:
        data = load_owner_data(owner, hint(source, "report"), hint(source, "sales"), books=books, sales_store=sales_store)
        report, upload = data.report, data.upload
        sales = None
        if upload is not None:
            sales = chat.SalesContext(build_overview(upload, data.lines), upload_currency(upload), upload.date_from, upload.date_to)
        tab = hint(source, "tab", 20)
        return sol.SolContext(
            page=page_kind(hint(source, "path", 120)), tab=tab if _TAB.fullmatch(tab) else None,
            business=(getattr(data.summary, "business_label", None) or None) if data.summary is not None else None,
            report=report, patterns=notable_patterns(report) if report else [], sales=sales,
            findings=tuple(f.text for f in data.view.findings),
            waiting=tuple(f"{a.title}: {a.unlock}" for a in data.view.areas if a.status == "needs_file" and a.unlock),
            resolved=tuple(i for i in (data.summary.report_id if data.summary else "", upload.upload_id if upload else "") if i),
            dashboard_url=url_for("dashboard"),
            line_refs=saved_owner_refs(report, books().line_sources(owner, data.summary.report_id))
            if report is not None and data.summary is not None else None)

    @app.get("/sol/panel", endpoint="sol_panel")
    def sol_panel() -> Any:
        if not auth_on():
            return reply_json({"state": "unavailable", "text": sol.MESSAGES["unavailable"]}, 503)
        owner, store = g.user.id, chat_store()
        history = []
        for row in store.sol_history(owner):
            if row["role"] == "owner":
                history.append({"role": "me", "text": row["body"]})
            else:
                try:
                    history.append({"role": "sol", **json.loads(row["body"])})
                except ValueError:
                    continue
        tab = hint(request.args, "tab", 20)
        chips = sol_chips.chips_for(page_kind(hint(request.args, "path", 120)), signed_in=True, has_report=bool(books().list_reports(owner)),
                                    has_sales=bool(sales_store().list_uploads(owner)), tab=tab if _TAB.fullmatch(tab) else None)
        return reply_json({"consented": store.sol_consent(owner, CONSENT_VERSION), "history": history, "chips": chips,
                           "daily": sol_limit().per_day})

    @app.post("/sol/consent", endpoint="sol_consent")
    def sol_consent() -> Any:
        if not auth_on():
            return reply_json({"state": "unavailable"}, 503)
        require_same_origin()
        check_csrf()
        chat_store().accept_sol_consent(g.user.id, CONSENT_VERSION)
        return reply_json({"ok": True})

    @app.post("/sol/clear", endpoint="sol_clear")
    def sol_clear() -> Any:
        if not auth_on():
            return reply_json({"state": "unavailable"}, 503)
        require_same_origin()
        check_csrf()
        chat_store().clear_sol(g.user.id)
        return reply_json({"ok": True})

    @app.post("/sol/ask", endpoint="sol_ask")
    def sol_ask() -> Any:
        if not auth_on():
            return reply_json({"state": "unavailable", "text": sol.MESSAGES["unavailable"]}, 503)
        require_same_origin()
        check_csrf()
        owner, store = g.user.id, chat_store()
        if not store.sol_consent(owner, CONSENT_VERSION):
            return reply_json({"state": "consent_needed"}, 403)
        question = chat.clean_question(request.form.get("question", "")[:2000])
        if not question:
            return reply_json({"state": "empty", "text": sol.MESSAGES["empty"]}, 400)
        if len(question) > sol.MAX_QUESTION_CHARS:
            return reply_json({"state": "too_long", "text": sol.MESSAGES["too_long"]}, 400)
        try:
            ctx = build_context(owner, request.form)  # a report or sales id that is not this owner's is a plain 404
        except NotFound:
            return reply_json({"state": "failed", "text": "I couldn't find that report. Reload the page and try again."}, 404)
        history = sol.exchanges_from_rows(store.sol_history(owner))
        key = sol.question_key(question, ctx, history=history)
        saved = store.find_sol_answer(owner, key)
        if saved is not None:  # the same question about the same figures: the saved answer, no new request
            return reply_json(json.loads(saved))
        limiter = sol_limit()
        limited = limiter.check(owner)
        if limited is not None:
            _, wait = limited
            response = reply_json({"state": "limit", "text": sol_limits.limit_message(wait, limiter.per_day)}, 429)
            response.headers["Retry-After"] = str(wait)
            return response
        if not limiter.try_begin(owner):
            return reply_json({"state": "busy", "text": "Sol is still working on your last question. Wait for it, then ask again."}, 429)
        try:
            api_key = groq.api_key_from(environ())
            factory = client_factory()
            client = factory(api_key) if api_key and factory is not None else (groq.GroqClient(api_key) if api_key else None)
            reply = sol.ask(question=question, ctx=ctx, history=history, owner_id=owner,
                            client=client, ledger=ledger(), pricing=pricing, limits=limits, search=search,
                            tools_enabled=tools_enabled())
        finally:
            limiter.end(owner)
        if reply.reserved:  # counted when a provider request was reserved
            limiter.record(owner)
        if reply.state == "answered":
            store.add_sol_exchange(owner, question, json.dumps(reply.to_dict(), sort_keys=True), key if reply.cacheable else "")
        return reply_json(reply.to_dict())

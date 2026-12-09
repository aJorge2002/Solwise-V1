"""The free client report (2026-11-28, owner: the brief, high on the home page, a real lead preview with details blacked
out on purpose and the full report unlocked by a free account).

POST /report starts one report (the only route here that uses the network: the Leads candidate source and the businesses'
own pages, bounded in ``leadreport.engine``). GET /report shows progress, then the report: blacked out for a visitor who is
not signed in (the hidden parts never reach the browser), complete for its signed in owner. GET /report/status is the
progress poll (no network). GET /report/leads opens Leads with the same search filled in.

Limits: per network address (memory), per server per day (reports.db), three running at once; the same place and kind
within 24 hours reuse the saved market and cost nothing."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from collections.abc import Callable
from typing import Any

from flask import Flask, abort, jsonify, make_response, redirect, render_template, request, session, url_for

from gambit.leadreport import engine, form as report_form
from gambit.leadreport.store import ReportStore
from gambit.web.brief_routes import AddressLimit

log = logging.getLogger(__name__)

COOKIE = "solwise_report"
COOKIE_SECONDS = 7 * 24 * 3600
PER_ADDRESS_HOUR = 4
# 2026-12-09 (event readiness): people on one venue Wi-Fi share an address, so the per-address hourly limit is a setting
# (1 to 1000); the daily server cap and the 3-at-once limit still bound the load.
PER_ADDRESS_ENV = "GAMBIT_REPORT_PER_ADDRESS_HOUR"
DAILY_ENV = "GAMBIT_REPORT_DAILY"
DEFAULT_DAILY = 150
AT_ONCE = 3
ENDPOINTS = frozenset({"report_leads"})   # needs sign in


def register_client_report_routes(app: Flask, *, auth_on: Callable[[], bool], current_user: Callable[[], Any],
                           ensure_csrf: Callable[[], str], csrf_ok: Callable[[], bool], same_origin: Callable[[], None],
                           no_store: Callable[[Any], Any], production: bool, environ: Callable[[], Any],
                           sources: Callable[[], tuple[Callable[..., Any], Callable[[str], Any]] | None],
                           inline: Callable[[], bool], sales_open: Callable[[], bool], funnel: Callable[[str, str], None]) -> None:
    lazy: dict[str, Any] = {}
    lock = threading.Lock()
    per_address = str((environ() or os.environ).get(PER_ADDRESS_ENV, "") or "").strip()
    addresses = AddressLimit(per_hour=max(1, min(1000, int(per_address))) if per_address.isdigit() else PER_ADDRESS_HOUR)
    running = threading.BoundedSemaphore(AT_ONCE)

    def store() -> ReportStore:
        with lock:
            if "store" not in lazy:
                lazy["store"] = ReportStore()
            return lazy["store"]

    def daily_cap() -> int:
        text = str((environ() or os.environ).get(DAILY_ENV, "") or "").strip()
        return int(text) if text.isdigit() else DEFAULT_DAILY

    def viewer() -> Any:
        return current_user() if auth_on() else None

    def visitor() -> str:
        return "v:" + hashlib.sha256((request.remote_addr or "").encode()).hexdigest()[:12]

    def current() -> Any:
        """This visitor's report: their cookie's (claimed on their first signed in view), else their latest saved one."""
        token = request.cookies.get(COOKIE)
        found = store().get(token) if token else None
        user = viewer()
        if found is not None and user is not None and found.owner_id is None and store().claim(token, user.id):
            funnel("report_claimed", user.id)
            found = store().get(token)
        if found is not None and found.owner_id is not None and (user is None or found.owner_id != user.id):
            found = None   # someone else's, or signed out of: never shown
        if found is None and user is not None:
            found = store().latest_for(user.id)
        return found

    def form_page(*, errors: dict[str, str] | None = None, values: Any = None, notice: str = "", status: int = 200) -> Any:
        ensure_csrf()
        return no_store(make_response(render_template(
            "report_form.html", page="report", errors=errors or {}, values=values or {}, notice=notice,
            offers=report_form.OFFERS, kinds=report_form.KINDS, default_kind=report_form.DEFAULT_KIND), status))

    def work(token_hash: str, inputs: report_form.ReportInputs, found: tuple[Callable[..., Any], Callable[[str], Any]]) -> None:
        try:
            market = store().cached_market(inputs.cache_key())
            if market is None:
                candidates, fetcher = found
                market = engine.build_market(inputs, candidates=candidates, fetcher_factory=fetcher,
                                             progress=lambda text: store().stage(token_hash, text))
                if market["checked"]:
                    store().save_market(inputs.cache_key(), market)
            store().finish(token_hash, engine.report_for(inputs, market))
        except Exception:   # noqa: BLE001 - a failed report says so; it never takes the page down
            log.exception("Client report failed")
            store().finish(token_hash, None)
        finally:
            running.release()

    @app.get("/report/new", endpoint="report_new")
    def report_new() -> Any:
        return form_page(values=request.args)

    @app.post("/report", endpoint="report_start")
    def report_start() -> Any:
        same_origin()
        if not csrf_ok():
            return form_page(values=request.form, status=400,
                             notice="This page was open a while, so nothing was started. Press the button again.")
        inputs, errors = report_form.parse(request.form)
        if inputs is None:
            return form_page(errors=errors, values=request.form, status=400)
        cached = store().cached_market(inputs.cache_key())
        found = sources()
        if cached is None:
            if found is None:
                return form_page(values=request.form, status=503, notice=(
                    "Free reports are switched off on this server right now. You can still make a free account and run "
                    "a search in Leads."))
            if not addresses.take(request.remote_addr or ""):
                return form_page(values=request.form, status=429, notice=(
                    "That's a lot of reports from here in one hour. Try again a little later, or make a free account."))
            if not store().take_daily(daily_cap()):
                return form_page(values=request.form, status=429, notice=(
                    "Today's free reports are all used. Try again tomorrow, or make a free account."))
        if not running.acquire(blocking=False):
            return form_page(values=request.form, status=503, notice="Several reports are being made right now. Try again in a minute.")
        user = viewer()
        token = store().create(inputs.as_dict(), owner_id=user.id if user is not None else None)
        found_hash = store().get(token).token_hash
        funnel("report_started", user.id if user is not None else visitor())
        job = lambda: work(found_hash, inputs, found or (None, None))  # noqa: E731
        if inline() or cached is not None:
            job()
        else:
            threading.Thread(target=job, name="client-report", daemon=True).start()
        response = redirect(url_for("report_page"))
        response.set_cookie(COOKIE, token, max_age=COOKIE_SECONDS, httponly=True, samesite="Lax",
                            secure=production or request.is_secure)
        return no_store(response)

    @app.get("/report", endpoint="report_page")
    def report_page() -> Any:
        found = current()
        if found is None:
            return redirect(url_for("report_new"))
        ensure_csrf()   # the "Try again" form on a busy map
        inputs = report_form.ReportInputs.from_dict(found.inputs)
        if found.status == "running":
            return no_store(make_response(render_template("report_progress.html", page="report", inputs=inputs,
                                                          stage=found.stage)))
        if found.status == "failed" or found.result is None:
            return form_page(values=found.inputs, status=200, notice=(
                "That report could not be finished (the map or the websites did not answer in time). Try again."))
        user = viewer()
        unlocked = user is not None and found.owner_id == user.id
        result = found.result
        shown = result["leads"][: result.get("show", 3)]
        hidden = result["leads"][len(shown):]
        if not unlocked:   # the blacked out parts never leave the server: only the gaps and a masked name
            shown = [{"masked": engine.mask(lead["name"]), "fitting": lead["fitting"],
                      "gaps": [{k: g[k] for k in ("key", "label", "gap", "offer", "fix", "fits")} for g in lead["gaps"]]}
                     for lead in shown]
        funnel("report_viewed_full" if unlocked else "report_viewed", user.id if user is not None else visitor())
        return no_store(make_response(render_template(
            "report.html", page="report", inputs=inputs, result=result, unlocked=unlocked, shown=shown,
            hidden=hidden if unlocked else [], hidden_count=len(hidden), mask=engine.mask, fixes=engine.FIXES,
            sales_open=sales_open(), signed_in=user is not None,
            checked_on=time.strftime("%B %d, %Y", time.gmtime(found.created_at)).replace(" 0", " "),
            signup_href=url_for("signup", next=url_for("report_page")),
            login_href=url_for("login", next=url_for("report_page")))))

    @app.get("/report/status", endpoint="report_status")
    def report_status() -> Any:
        found = current()
        if found is None:
            abort(404)
        return no_store(jsonify({"status": found.status, "stage": found.stage}))

    @app.get("/report/leads", endpoint="report_leads")
    def report_leads() -> Any:
        """Signed in: open Leads with this report's search filled in (nothing runs until they press Find leads)."""
        user = viewer()
        if user is None:
            return redirect(url_for("login", next=url_for("report_page")))
        found = current()
        if found is None:
            return redirect(url_for("work_outreach"))
        inputs = report_form.ReportInputs.from_dict(found.inputs)
        session["outreach_form"] = {"where": inputs.place, "service": inputs.service, "buyer_kind": inputs.kind, "count": 10}
        return redirect(url_for("work_outreach"))

    app.extensions["report_store"] = store

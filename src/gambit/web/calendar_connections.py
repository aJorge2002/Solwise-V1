"""Connected calendars routes (2026-10-20): Google Calendar (two-way on request) and Calendly (booked meetings, booking links).

All private endpoints. Every network call comes from something the owner pressed: Connect (a POST, then the provider's
redirect back to the callback), Refresh, Also add to Google, Update on Google, Delete from Google, Disconnect. The callback
accepts only the one-time ``state`` Solwise made for this owner and provider within the last 10 minutes (kept in the signed
session with the PKCE verifier), so another account's or a forged redirect connects nothing. Tokens never reach a page."""

from __future__ import annotations

import logging
import secrets
import time
from collections.abc import Callable
from datetime import date
from typing import Any

from flask import abort, g, make_response, redirect, render_template, request, session, url_for

from gambit.integrations.config import NAMES
from gambit.integrations.http import MESSAGES, ProviderError
from gambit.integrations.service import Calendars
from gambit.integrations.store import fingerprint
from gambit.workspace import dates

log = logging.getLogger(__name__)
STATE_SECONDS = 600
ENDPOINTS = ("work_connections", "work_connect", "work_connect_callback", "work_connection_refresh", "work_disconnect",
             "work_event_google", "work_event_google_remove")


def register_calendar_connection_routes(app: Any, *, auth_on: Callable[[], bool], disabled_page: Callable[[], Any],
                                        ensure_csrf: Callable[[], str], check_csrf: Callable[[], None],
                                        require_same_origin: Callable[[], None], calendars: Callable[[], Calendars | None],
                                        workspace_store: Callable[[], Any], public_url: Callable[[], str | None]) -> None:

    def guard(provider: str | None = None) -> Calendars:
        """The service, or 404 when this server offers no calendar connections (no token key) or the provider is unknown."""
        cal = calendars() if auth_on() else None
        if cal is None or (provider is not None and provider not in NAMES):
            abort(404)
        return cal

    def post_guard() -> None:
        require_same_origin()
        check_csrf()

    def flash(text: str) -> None:
        session["work_notice"] = text

    def owner_today() -> date:
        tz = workspace_store().settings(g.user.id)["timezone"] or dates.DEFAULT_TZ
        return dates.today_in(tz)

    def redirect_uri(provider: str) -> str:
        path = url_for("work_connect_callback", provider=provider)
        base = public_url()
        return base + path if base else url_for("work_connect_callback", provider=provider, _external=True)

    def failed(provider: str, error: ProviderError) -> str:
        if error.code == "needs_end":
            return "Google Calendar needs an end time. Add one to this event, then try again. Nothing was sent."
        return MESSAGES.get(error.code, MESSAGES["failed"]).format(name=NAMES[provider])

    def back(default: str) -> Any:
        target = str(request.form.get("next") or "")
        return redirect(target if target.startswith("/work/") and "//" not in target else default)

    @app.get("/work/connections", endpoint="work_connections")
    def work_connections() -> Any:
        if not auth_on():
            abort(404)
        cal = calendars()   # None: nothing is set up on this server, and the page says so
        ensure_csrf()
        owner = g.user.id
        rows = []
        for provider, name in NAMES.items():
            offered = cal is not None and cal.offered(provider)
            rows.append({"provider": provider, "name": name, "offered": offered,
                         "connection": cal.store().connection(owner, provider) if offered else None})
        settings = workspace_store().settings(owner)
        tz = settings["timezone"] or dates.DEFAULT_TZ
        html = render_template("work_connections.html", page="work", section="calendar", rows=rows, notice=session.pop("work_notice", None),
                               tz=tz, tz_set=bool(settings["timezone"]), today=dates.today_in(tz),
                               links=cal.store().links(owner) if cal is not None and cal.offered("calendly") else [])
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/work/connections/<provider>/connect", endpoint="work_connect")
    def work_connect(provider: str) -> Any:
        cal = guard(provider)
        post_guard()
        if not cal.offered(provider):
            abort(404)
        state = secrets.token_urlsafe(24)
        url, verifier = cal.start(provider, redirect_uri(provider), state)
        session["calendar_oauth"] = {"provider": provider, "state": state, "verifier": verifier, "owner": g.user.id,
                                     "at": int(time.time())}
        return redirect(url)

    @app.get("/work/connections/<provider>/callback", endpoint="work_connect_callback")
    def work_connect_callback(provider: str) -> Any:
        """The provider sends the owner back here after its sign-in screen (the continuation of their Connect press)."""
        cal = guard(provider)
        pending = session.pop("calendar_oauth", None)
        ok = (isinstance(pending, dict) and pending.get("provider") == provider and pending.get("owner") == g.user.id
              and int(time.time()) - int(pending.get("at") or 0) <= STATE_SECONDS
              and secrets.compare_digest(str(pending.get("state") or ""), str(request.args.get("state") or "")))
        if not ok:
            flash(f"That {NAMES[provider]} sign-in could not be matched to your request, so nothing was connected. Try Connect again.")
            return redirect(url_for("work_connections"))
        if request.args.get("error") or not request.args.get("code"):
            flash(f"{NAMES[provider]} was not connected. Nothing was saved.")
            return redirect(url_for("work_connections"))
        code = str(request.args.get("code"))[:2000]
        try:
            tokens = cal.finish(g.user.id, provider, code, redirect_uri(provider), pending["verifier"])
        except ProviderError as error:
            log.warning("Connecting %s failed (code=%s)", provider, error.code)
            flash(f"{NAMES[provider]} was not connected: " + ("you did not allow calendar access." if error.code == "denied"
                                                              else failed(provider, error)))
            return redirect(url_for("work_connections"))
        message = f"{NAMES[provider]} connected" + (f" as {tokens.account}" if tokens.account else "") + "."
        try:
            count = cal.refresh(g.user.id, provider, owner_today())
            message += f" {count} {'meeting' if provider == 'calendly' else 'event'}{'s' if count != 1 else ''} read for the next two months."
        except ProviderError as error:
            message += " " + failed(provider, error) + " Use Refresh to try again."
        flash(message)
        return redirect(url_for("work_calendar"))

    @app.post("/work/connections/<provider>/refresh", endpoint="work_connection_refresh")
    def work_connection_refresh(provider: str) -> Any:
        cal = guard(provider)
        post_guard()
        if not cal.offered(provider) or cal.store().connection(g.user.id, provider) is None:
            abort(404)
        try:
            count = cal.refresh(g.user.id, provider, owner_today())
            flash(f"{NAMES[provider]} refreshed: {count} {'meeting' if provider == 'calendly' else 'event'}{'s' if count != 1 else ''}.")
        except ProviderError as error:
            flash(failed(provider, error))
        return back(url_for("work_calendar"))

    @app.post("/work/connections/<provider>/disconnect", endpoint="work_disconnect")
    def work_disconnect(provider: str) -> Any:
        cal = guard(provider)
        post_guard()
        if cal.store().connection(g.user.id, provider) is None:
            abort(404)
        cal.disconnect(g.user.id, provider)
        flash(f"{NAMES[provider]} disconnected. Solwise deleted its access and the copies it held. Events already added to "
              f"{NAMES[provider]} stay there.")
        return redirect(url_for("work_connections"))

    @app.post("/work/calendar/events/<eid>/google", endpoint="work_event_google")
    def work_event_google(eid: str) -> Any:
        """Add this Solwise event to Google Calendar, or update the copy added before. Only when the owner presses it."""
        cal = guard("google")
        post_guard()
        event = workspace_store().event(g.user.id, eid)
        if event is None or not cal.offered("google") or cal.store().connection(g.user.id, "google") is None:
            abort(404)
        try:
            outcome = cal.push(g.user.id, event)
            flash({"added": "Added to Google Calendar.", "updated": "Updated on Google Calendar.",
                   "unchanged": "Google Calendar already has this version. Nothing was sent."}[outcome])
        except ProviderError as error:
            flash(failed("google", error))
        return redirect(url_for("work_event", eid=eid))

    @app.post("/work/calendar/events/<eid>/google/remove", endpoint="work_event_google_remove")
    def work_event_google_remove(eid: str) -> Any:
        cal = guard("google")
        post_guard()
        if workspace_store().event(g.user.id, eid) is None:
            abort(404)
        try:
            flash("Removed from Google Calendar. It stays on your Solwise calendar." if cal.remove_from_google(g.user.id, eid)
                  else "This event was not on Google Calendar.")
        except ProviderError as error:
            flash(failed("google", error))
        return redirect(url_for("work_event", eid=eid))


def google_status(cal: Calendars | None, owner: str, event: dict[str, Any]) -> dict[str, Any] | None:
    """For an event page: whether Google is connected, and whether this event is on it and up to date."""
    if cal is None or not cal.offered("google"):
        return None
    connection = cal.store().connection(owner, "google")
    if connection is None:
        return {"connected": False}
    done = cal.store().pushed(owner, event["id"])
    return {"connected": True, "reconnect": connection["status"] == "reconnect", "account": connection["account"],
            "pushed": done is not None, "pushed_at": done["pushed_at"] if done else "",
            "current": bool(done and done["fingerprint"] == fingerprint(event))}

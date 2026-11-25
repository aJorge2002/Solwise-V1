"""The business owner's phone app (2026-11-23, project 8): an installable web app at /app for people with a "client"
login (given on the client's page in the Agency area). It shows only their own business: the inbox (read and answer),
today's and upcoming jobs (mark done or no show) and a call-back list. Agency members can open it too, for any client
they can see. Private (sign-in), no-store, POSTs need the same origin and CSRF; another client's records answer 404.

It installs from the browser's "Add to Home Screen" (a web app manifest). There is no service worker and nothing is kept on
the phone: Solwise never installs service workers or asks for notifications (security rule, 2026-10-15)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from flask import abort, g, make_response, redirect, render_template, request, session, url_for

from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound, Queued
from gambit.web.brand_pages import pick_membership

ENDPOINTS = ("client_app", "client_app_home", "client_app_conversation", "client_app_jobs")
OPEN_ENDPOINTS = ("client_app_manifest",)


def register_client_app(app: Any, *, auth_on: Callable[[], bool], memberships: Callable[[Any], list[dict[str, Any]]],
                        service: Callable[[], Any], check_csrf: Callable[[], None], require_same_origin: Callable[[], None]) -> None:
    def who() -> tuple[Actor, int]:
        if not auth_on() or g.get("user") is None:
            abort(404)
        rows = memberships(g.user)
        if not rows:
            abort(404)
        row = pick_membership(rows)   # 2026-11-24 (white label): on a connected domain, only that agency
        if row is None:
            abort(404)
        return Actor.user(g.user.id), row["agency_id"]

    def page(template: str, **values: Any) -> Any:
        response = make_response(render_template(f"app/{template}", **values))
        response.headers["Cache-Control"] = "no-store"
        return response

    def safely(fn: Callable[[], Any], back: str) -> Any:
        if request.method == "POST":
            require_same_origin()
            check_csrf()
        try:
            return fn()
        except (NotFound, Forbidden):
            abort(404)
        except Queued:
            session["app_notice"] = "Waiting for approval."
        except Invalid as problem:
            session["app_notice"] = str(problem)
        return redirect(back)

    @app.get("/app", endpoint="client_app")
    def client_app() -> Any:
        actor, agency_id = who()
        clients = service().visible_clients(actor, agency_id)
        if len(clients) == 1:
            return redirect(url_for("client_app_home", client_id=clients[0]["id"]))
        return page("pick.html", clients=clients)

    def runtime() -> Any:
        return app.config.get("MESSAGING_RUNTIME")

    @app.get("/app/c/<int:client_id>", endpoint="client_app_home")
    def client_app_home(client_id: int) -> Any:
        def go() -> Any:
            actor, agency_id = who()
            crm = service()
            client = crm.get_client(actor, agency_id, client_id)
            rt = runtime()
            conversations = rt.msg.list_conversations(actor, agency_id, client_id) if rt is not None else []
            cap = app.config.get("CAPTURE")
            jobs = cap.appointments(actor, agency_id, client_id, show="upcoming")[:10] if cap is not None else []
            return page("home.html", client=client, conversations=conversations, jobs=jobs,
                        notice=session.pop("app_notice", None))
        return safely(go, url_for("client_app"))

    @app.route("/app/c/<int:client_id>/inbox/<int:conversation_id>", methods=["GET", "POST"],
               endpoint="client_app_conversation")
    def client_app_conversation(client_id: int, conversation_id: int) -> Any:
        here = url_for("client_app_conversation", client_id=client_id, conversation_id=conversation_id)

        def go() -> Any:
            actor, agency_id = who()
            rt = runtime()
            if rt is None:
                abort(404)
            got = rt.msg.get_conversation(actor, agency_id, client_id, conversation_id, mark_read=request.method == "GET")
            if request.method == "POST":
                f = request.form
                rt.msg.queue(actor, agency_id, client_id, got["contact"]["id"], channel=f.get("channel", ""),
                             body=f.get("body", ""), subject=f.get("subject", ""))
                session["app_notice"] = "Sent."
                return redirect(here)
            client = service().get_client(actor, agency_id, client_id)
            options = rt.msg.reply_options(actor, agency_id, client_id, got["contact"]["id"])
            return page("conversation.html", client=client, conv=got["conversation"], contact=got["contact"],
                        items=got["items"], options=options, notice=session.pop("app_notice", None))
        return safely(go, here)

    @app.route("/app/c/<int:client_id>/jobs", methods=["GET", "POST"], endpoint="client_app_jobs")
    def client_app_jobs(client_id: int) -> Any:
        here = url_for("client_app_jobs", client_id=client_id)

        def go() -> Any:
            actor, agency_id = who()
            cap = app.config.get("CAPTURE")
            if cap is None:
                abort(404)
            if request.method == "POST":
                cap.set_status(actor, agency_id, client_id, request.form.get("appointment_id", 0, type=int),
                               request.form.get("status", ""))
                session["app_notice"] = "Saved."
                return redirect(here)
            client = service().get_client(actor, agency_id, client_id)
            return page("jobs.html", client=client, jobs=cap.appointments(actor, agency_id, client_id, show="upcoming"),
                        notice=session.pop("app_notice", None))
        return safely(go, here)

    # ------------------------------------------------------------------ installing
    @app.get("/app/manifest.webmanifest", endpoint="client_app_manifest")
    def client_app_manifest() -> Any:
        shown = app.config["CURRENT_BRAND"]() if "CURRENT_BRAND" in app.config else None
        name = (shown or {}).get("name") or "Solwise"   # 2026-11-24 (white label): the agency's name on its domain
        body = {"name": name, "short_name": name[:30], "start_url": "/app", "scope": "/app", "display": "standalone",
                "background_color": "#ffffff", "theme_color": (shown or {}).get("accent") or "#1d4ed8",
                "icons": [{"src": url_for("static", filename="app-icon.svg"), "sizes": "any", "type": "image/svg+xml",
                           "purpose": "any maskable"}]}
        response = make_response(json.dumps(body))
        response.mimetype = "application/manifest+json"
        return response

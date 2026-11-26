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

ENDPOINTS = ("client_app", "client_app_home", "client_app_conversation", "client_app_jobs",
             "client_app_inbox", "client_app_draft")   # UI revamp 4 (spec 4.7, 9.3)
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

    app.jinja_env.globals.setdefault("ui_ink_for", _ink_for)   # review I3: readable words on the agency's accent

    @app.get("/app/c/<int:client_id>", endpoint="client_app_home")
    def client_app_home(client_id: int) -> Any:
        def go() -> Any:
            actor, agency_id = who()
            crm = service()
            client = crm.get_client(actor, agency_id, client_id)
            rt = runtime()
            # UI revamp 4 (spec 8.13): Okay to send?, New messages (5 unread), Today (today's jobs)
            from gambit.messaging import drafts
            waiting = drafts.for_app(crm, actor, agency_id, client_id)
            conversations = rt.msg.list_conversations(actor, agency_id, client_id, unread_only=True)[:5] if rt is not None else []
            cap = app.config.get("CAPTURE")
            upcoming = cap.appointments(actor, agency_id, client_id, show="upcoming") if cap is not None else []
            now = rt.msg.now() if rt is not None else None   # review M4: the store clock, as the list uses
            today = _local_day(client.get("timezone") or "UTC", None, now=now)
            jobs = [a for a in upcoming if _local_day(client.get("timezone") or "UTC", a["start_utc"]) == today]
            return page("home.html", client=client, waiting=waiting, conversations=conversations, jobs=jobs,
                        notice=session.pop("app_notice", None))
        return safely(go, url_for("client_app"))

    @app.get("/app/c/<int:client_id>/inbox", endpoint="client_app_inbox")
    def client_app_inbox(client_id: int) -> Any:
        def go() -> Any:
            actor, agency_id = who()
            rt = runtime()
            client = service().get_client(actor, agency_id, client_id)
            conversations = rt.msg.list_conversations(actor, agency_id, client_id) if rt is not None else []
            return page("inbox.html", client=client, conversations=conversations, notice=session.pop("app_notice", None))
        return safely(go, url_for("client_app"))

    @app.post("/app/c/<int:client_id>/drafts/<kind>/<int:job_id>", endpoint="client_app_draft")
    def client_app_draft(client_id: int, kind: str, job_id: int) -> Any:
        """Send or skip a waiting draft (spec 9.3). A client login may decide only its own approve each drafts."""
        from gambit.automations import agents
        from gambit.messaging import ai_replies, drafts
        from gambit.web.agency_routes import safe_back
        home = url_for("client_app_home", client_id=client_id)
        if kind not in ("sol", "agent"):
            abort(404)

        def go() -> Any:
            actor, agency_id = who()
            rt = runtime()
            if rt is None:
                abort(404)
            f = request.form
            op = f.get("op", "")
            if op not in ("send", "skip"):
                session["app_notice"] = "Pick Send or Skip."
                return redirect(safe_back(f.get("back"), home))
            if op == "skip":
                if kind == "sol":
                    ai_replies.dismiss(rt.crm, actor, agency_id, client_id, job_id)
                else:
                    agents.skip_draft(rt.msg, actor, agency_id, client_id, job_id)
                session["app_notice"] = "Skipped."
                return redirect(safe_back(f.get("back"), home))
            stored_body, stored_subject = drafts.stored_text(rt.crm, actor, agency_id, client_id, kind, job_id)
            body = f.get("body") if "body" in f else stored_body
            subject = f.get("subject") if "subject" in f else stored_subject
            if not (body or "").strip():
                session["app_notice"] = "Write a message first."
                return redirect(safe_back(f.get("back"), home))
            if kind == "sol":
                ai_replies.send_suggestion(rt.msg, actor, agency_id, client_id, job_id, body, cap=app.config.get("CAPTURE"))
                session["app_notice"] = "Sent."
            else:
                zone = drafts.customer_zone(rt.crm, actor, agency_id, client_id, kind, job_id)
                after = agents.send_draft(rt.msg, actor, agency_id, client_id, job_id, body, subject)
                session["app_notice"] = _sent_words(after, rt.msg.now(), zone)
            return redirect(safe_back(f.get("back"), home))

        return safely(go, safe_back(request.form.get("back"), home))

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
            from gambit.messaging import drafts
            waiting = [d for d in drafts.for_app(service(), actor, agency_id, client_id) if d["conversation_id"] == conversation_id]
            return page("conversation.html", client=client, conv=got["conversation"], contact=got["contact"],
                        items=got["items"], options=options, draft=waiting[0] if waiting else None, here=here,
                        notice=session.pop("app_notice", None))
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
                from gambit.web.agency_routes import safe_back
                return redirect(safe_back(request.form.get("back"), here))   # review M6: Done on Home stays on Home
            client = service().get_client(actor, agency_id, client_id)
            return page("jobs.html", client=client, jobs=cap.appointments(actor, agency_id, client_id, show="upcoming"),
                        notice=session.pop("app_notice", None))
        return safely(go, here)

    # ------------------------------------------------------------------ installing (unchanged)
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


def _utc(text: str) -> "Any":
    from gambit.messaging.rules import utc_naive
    from datetime import timezone as tz
    return utc_naive(str(text)).replace(tzinfo=tz.utc)


def _zone(name: str) -> "Any":
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(name or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def _local_day(timezone: str, utc_text: str | None, now: str | None = None) -> str:
    """The calendar day (YYYY-MM-DD) in the business's time zone, of a time (offsets honoured) or of now (the store's
    clock when given). "" for a time that cannot be read (review M5: a bad row never breaks Home)."""
    from datetime import datetime, timezone as tz
    try:
        when = _utc(utc_text) if utc_text is not None else (_utc(now) if now else datetime.now(tz.utc))
    except (ValueError, TypeError):
        return ""
    return when.astimezone(_zone(timezone)).date().isoformat()


def _sent_words(send_after: str | None, now: str, zone: str) -> str:
    """R24: "Sent." unless the message waits 60 seconds or more, then when it goes out in the customer's own zone
    (review I2: the zone the queue held it by)."""
    if not send_after:
        return "Sent."
    try:
        after, current = _utc(send_after), _utc(now)
    except (ValueError, TypeError):
        return "Sent."
    if (after - current).total_seconds() < 60:
        return "Sent."
    local = after.astimezone(_zone(zone))
    return f"Okay. It goes out at {local.strftime('%I:%M').lstrip('0')} {'am' if local.hour < 12 else 'pm'}."


def _ink_for(accent: str) -> str:
    """White or near black words on the accent, whichever reads (review I3)."""
    text = str(accent or "").lstrip("#")
    if len(text) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in text):
        return "#ffffff"
    r, g, b = (int(text[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lum = sum(w * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for w, c in ((0.2126, r), (0.7152, g), (0.0722, b)))
    return "#111827" if lum > 0.4 else "#ffffff"

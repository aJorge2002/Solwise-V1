"""Public capture pages (project 4, 2026-11-23): a client's booking page, the customer's change or cancel link, forms,
the website chat window and its snippet, and the link a bookable person opens to connect their Google Calendar.

No sign-in and no session CSRF: these pages are framed in the client's own site (third-party cookies do not work there).
Each form carries a signed time token instead (refused when older than 2 hours or sent within 2 seconds), a hidden
field bots fill in, and an in-memory limit per visitor. Forms, booking and chat may be framed by any site; nothing else
may. A wrong link name, a hidden form and an archived client all answer the same 404. Logs name ids, never people."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from flask import abort, g, jsonify, make_response, redirect, render_template, request, session, url_for

from gambit.capture import availability, chat, forms
from gambit.crm.errors import Invalid, NotFound
from gambit.integrations import providers
from gambit.integrations.http import ProviderError
from gambit.web.brand_pages import link_base

log = logging.getLogger(__name__)
ENDPOINTS = ("cap_booking", "cap_booking_type", "cap_manage", "cap_form", "cap_chat_js", "cap_chat", "cap_chat_send",
             "cap_chat_poll", "cap_chat_details", "cap_connect", "cap_connect_callback")
POST_ENDPOINTS = ("cap_booking_type", "cap_manage", "cap_form", "cap_chat_send", "cap_chat_details")
MIN_SECONDS, MAX_SECONDS = 2, 2 * 60 * 60


class Limits:
    """At most ``per`` posts per ``window`` seconds per key (visitor address plus page). Memory only, one process."""

    def __init__(self, per: int, window: int, clock: Callable[[], float] = time.monotonic, *, max_keys: int = 5000) -> None:
        self.per, self.window, self.clock, self.max_keys = per, window, clock, max_keys
        self._seen: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        with self._lock:
            now = self.clock()
            times = self._seen.setdefault(key, deque())
            while times and now - times[0] > self.window:
                times.popleft()
            if len(times) >= self.per:
                return False
            times.append(now)
            if len(self._seen) > self.max_keys:   # 2026-11-24 review: forget keys idle longer than the window
                self._seen = {k: v for k, v in self._seen.items() if v and now - v[-1] <= self.window}
                if len(self._seen) > self.max_keys:   # still too many busy keys: keep the most recent half
                    newest = sorted(self._seen.items(), key=lambda kv: kv[1][-1], reverse=True)[:self.max_keys // 2]
                    self._seen = dict(newest)
                    self._seen.setdefault(key, times)
            return True


def register_capture_routes(app: Any, *, capture: Callable[[], Any], secret: Callable[[], str]) -> None:
    posts, chats = Limits(10, 600), Limits(30, 60)

    def cap() -> Any:
        found = capture()
        if found is None:
            abort(404)
        return found

    def embeddable(response: Any) -> Any:
        g.embeddable = True   # security headers: any site may frame this page
        response.headers["Cache-Control"] = "no-store"
        return response

    def page(template: str, **values: Any) -> Any:
        return embeddable(make_response(render_template(f"capture/{template}", **values)))

    def stamp_token(scope: str) -> str:
        ts = str(int(time.time()))
        sig = hmac.new(secret().encode(), f"{scope}:{ts}".encode(), hashlib.sha256).hexdigest()[:32]
        return f"{ts}.{sig}"

    def fresh(scope: str, value: str) -> bool:
        """The signed time token of a page this server made for ``scope``, neither too new nor too old."""
        ts, _, sig = str(value or "").partition(".")
        good = hmac.new(secret().encode(), f"{scope}:{ts}".encode(), hashlib.sha256).hexdigest()[:32]
        age = time.time() - int(ts) if ts.isdigit() else -1
        return hmac.compare_digest(sig, good) and MIN_SECONDS <= age <= MAX_SECONDS

    def human(scope: str) -> None:
        """Refuse bots and floods before anything is stored."""
        if request.form.get("website"):   # hidden field
            abort(400)
        if not fresh(scope, str(request.form.get("t", ""))):
            abort(400)
        if not posts.allow(f"{request.remote_addr}:{scope}"):
            abort(429)

    # ------------------------------------------------------------------ booking
    @app.get("/b/<slug>", endpoint="cap_booking")
    def cap_booking(slug: str) -> Any:
        found = cap().public_page(slug)
        if found is None or not found["types"]:
            abort(404)
        if len(found["types"]) == 1:
            return redirect(url_for("cap_booking_type", slug=slug, type_slug=found["types"][0]["slug"]))
        return page("booking_list.html", client=found["client"], types=found["types"])

    def week_of(text: str | None, tz: str) -> date:
        today = availability.to_local(cap().now(), tz).date()
        try:
            chosen = date.fromisoformat(text) if text else today
        except ValueError:
            chosen = today
        return max(today, min(chosen, today + timedelta(days=365)))

    @app.route("/b/<slug>/<type_slug>", methods=["GET", "POST"], endpoint="cap_booking_type")
    def cap_booking_type(slug: str, type_slug: str) -> Any:
        c = cap()
        found = c.public_page(slug)
        kind = next((t for t in found["types"] if t["slug"] == type_slug), None) if found else None
        if kind is None:
            abort(404)
        problem, booked = "", None
        if request.method == "POST":
            human(f"b:{slug}")
            f = request.form
            try:
                booked = c.book(slug, type_slug, f.get("start", ""), name=f.get("name", ""), phone=f.get("phone", ""),
                                email=f.get("email", ""), note=f.get("note", ""))
            except Invalid as error:
                problem = str(error)
            except NotFound:
                abort(404)
            if booked:
                return redirect(url_for("cap_manage", token=booked["token"], done="1"))
        start = week_of(request.values.get("date"), found["client"]["timezone"])
        times = c.free_times(slug, type_slug, start=start, days=7) or {}
        return page("booking.html", client=found["client"], kind=kind, times=times, start=start,
                    zone_name=availability.zone_name(found["client"]["timezone"], c.now()),
                    days=[start + timedelta(days=i) for i in range(7)], prev=start - timedelta(days=7),
                    nxt=start + timedelta(days=7), chosen=request.values.get("start", ""), problem=problem,
                    form=request.form if request.method == "POST" else {}, t=stamp_token(f"b:{slug}"))

    @app.route("/b/m/<token>", methods=["GET", "POST"], endpoint="cap_manage")
    def cap_manage(token: str) -> Any:
        c = cap()
        appt = c.appointment_by_token(token)
        if appt is None:
            abort(404)
        problem = ""
        if request.method == "POST":
            human(f"m:{token[:8]}")
            try:
                if request.form.get("op") == "cancel":
                    c.cancel_by_token(token)
                elif request.form.get("op") == "move":
                    c.reschedule_by_token(token, request.form.get("start", ""))
                return redirect(url_for("cap_manage", token=token))
            except Invalid as error:
                problem = str(error)
            except NotFound:
                abort(404)
            appt = c.appointment_by_token(token)
        tz = appt["timezone"]
        start = week_of(request.args.get("date"), tz)
        times = (c.free_times(appt["client_slug"], appt["type_slug"], start=start, days=7) or {}) \
            if request.args.get("move") and appt["status"] in ("requested", "booked") and appt["type_slug"] else {}
        when = availability.to_local(availability_naive(appt["start_utc"]), tz)
        return page("manage.html", appt=appt, when=when, zone_name=availability.zone_name(
            tz, availability_naive(appt["start_utc"])), when_label=availability.local_label(
            availability_naive(appt["start_utc"]), tz), done=request.args.get("done") == "1", times=times, start=start,
            days=[start + timedelta(days=i) for i in range(7)], prev=start - timedelta(days=7), nxt=start + timedelta(days=7),
            moving=bool(request.args.get("move")), problem=problem, t=stamp_token(f"m:{token[:8]}"))

    # ------------------------------------------------------------------ forms
    @app.route("/f/<slug>/<form_slug>", methods=["GET", "POST"], endpoint="cap_form")
    def cap_form(slug: str, form_slug: str) -> Any:
        c = cap()
        found = forms.public_form(c, slug, form_slug)
        if found is None:
            abort(404)
        problem, sent = "", False
        if request.method == "POST":
            human(f"f:{slug}:{form_slug}")
            try:
                forms.submit(c, slug, form_slug, request.form.to_dict(), sms_ok=request.form.get("sms_ok") == "1")
                sent = True
            except Invalid as error:
                problem = str(error)
            except NotFound:
                abort(404)
        return page("form.html", client=found["client"], form=found["form"], sent=sent, problem=problem,
                    values=request.form if (request.method == "POST" and not sent) else {}, t=stamp_token(f"f:{slug}:{form_slug}"))

    # ------------------------------------------------------------------ chat
    @app.get("/w/<slug>.js", endpoint="cap_chat_js")
    def cap_chat_js(slug: str) -> Any:
        if chat.widget(cap(), slug) is None:
            abort(404)
        # 2026-11-24 (white label): a trusted address (the agency's domain or the main site), never this request's Host
        src = link_base(service_agency(slug)) + url_for("cap_chat", slug=slug)
        body = render_template("capture/chat_snippet.js", src=json.dumps(src))
        response = make_response(body)
        response.mimetype = "application/javascript"
        response.headers["Cache-Control"] = "public, max-age=300"
        return response

    def service_agency(slug: str) -> int | None:
        return cap().crm.agency_for_public_path(f"/w/{slug}")

    @app.get("/w/<slug>", endpoint="cap_chat")
    def cap_chat(slug: str) -> Any:
        found = chat.widget(cap(), slug)
        if found is None:
            abort(404)
        return page("chat.html", slug=slug, name=found["name"], greeting=found["greeting"], t=stamp_token(f"w:{slug}"))

    def chat_json(fn: Callable[[], Any]) -> Any:
        if not chats.allow(f"{request.remote_addr}:chat"):
            return jsonify({"error": "Too many messages. Wait a minute."}), 429
        try:
            return fn()
        except Invalid as error:
            return jsonify({"error": str(error)}), 400
        except NotFound:
            return jsonify({"error": "This chat is closed."}), 404

    @app.post("/w/<slug>/send", endpoint="cap_chat_send")
    def cap_chat_send(slug: str) -> Any:
        data = request.get_json(silent=True) or {}

        def go() -> Any:
            c, token = cap(), str(data.get("token") or "") or None
            # a new chat makes a contact: only from a fresh chat page (signed time token), within the per visitor limit
            may_start = False
            if not chat.has_session(c, slug, token):
                if not fresh(f"w:{slug}", str(data.get("t") or "")):   # review R6: the script refreshes on "stale"
                    return jsonify({"error": "This chat window is out of date. Reload the page to start a chat.",
                                    "code": "stale"}), 400
                if not posts.allow(f"{request.remote_addr}:w:{slug}"):
                    return jsonify({"error": "Too many new chats. Wait a few minutes."}), 429
                may_start = True
            token, message = chat.visitor_send(c, slug, token, str(data.get("body") or ""), may_start=may_start)
            return jsonify({"token": token, "id": message})
        return chat_json(go)

    @app.get("/w/<slug>/poll", endpoint="cap_chat_poll")
    def cap_chat_poll(slug: str) -> Any:
        token = request.args.get("token", "")
        after = request.args.get("after", 0, type=int)
        return jsonify({"messages": chat.poll(cap(), slug, token, after=after) if token else []})

    @app.post("/w/<slug>/details", endpoint="cap_chat_details")
    def cap_chat_details(slug: str) -> Any:
        data = request.get_json(silent=True) or {}

        def go() -> Any:
            chat.visitor_details(cap(), slug, str(data.get("token") or ""), name=str(data.get("name") or ""),
                                 email=str(data.get("email") or ""), phone=str(data.get("phone") or ""))
            return jsonify({"ok": True})
        return chat_json(go)

    # ------------------------------------------------------------------ a person connects their Google Calendar
    def callback_uri() -> str:
        return link_base() + url_for("cap_connect_callback")   # 2026-11-24: never an unknown Host

    def connect_ready(c: Any) -> bool:
        """Google is set up and its tokens can be kept sealed (the fake needs no key)."""
        return c.google is not None and (c.sealer is not None or bool(getattr(c.google, "fake", False)))

    def connect_page(person: dict[str, Any], *, offered: bool, done: bool = False) -> Any:
        # a sign in step: never framed by other sites (unlike booking, forms and chat)
        # 2026-12-08 (security M4): the Connect button carries a token from this browser's own session, so another site
        # cannot submit it and tie a visitor's Google Calendar to someone else's booking page
        form_token = session.setdefault("cap_connect_csrf", secrets.token_urlsafe(24))
        response = make_response(render_template("capture/connect.html", person=person, offered=offered, done=done,
                                                 form_token=form_token))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/connect/<token>", methods=["GET", "POST"], endpoint="cap_connect")
    def cap_connect(token: str) -> Any:
        c = cap()
        person = c.person_for_token(token)
        if person is None:
            abort(404)
        if not connect_ready(c):
            return connect_page(person, offered=False)
        if request.method == "POST":
            expected = str(session.get("cap_connect_csrf") or "")
            if not expected or not secrets.compare_digest(expected, str(request.form.get("csrf") or "")):
                abort(400)   # security M4: only this site's own Connect button starts the Google sign in
            state = secrets.token_urlsafe(24)
            verifier, challenge = providers.pkce()
            session["cap_connect"] = {"state": state, "verifier": verifier, "token": token}
            return redirect(c.google.auth_url(callback_uri(), state, challenge))
        return connect_page(person, offered=True, done=request.args.get("done") == "1")

    @app.get("/connect/google/callback", endpoint="cap_connect_callback")
    def cap_connect_callback() -> Any:
        c = cap()
        pending = session.pop("cap_connect", None) or {}
        if not pending or not hmac.compare_digest(str(request.args.get("state", "")), str(pending.get("state", ""))):
            abort(400)
        if request.args.get("error") or not request.args.get("code"):
            return redirect(url_for("cap_connect", token=pending["token"]))
        person = c.person_for_token(str(pending.get("token", "")))
        if person is None:
            abort(404)
        if not connect_ready(c):
            return connect_page(person, offered=False)
        try:
            tokens, email = c.google.exchange(request.args["code"], callback_uri(), pending["verifier"])
            c.connect_google_done(pending["token"], tokens=tokens, email=email)
        except Invalid:   # nothing to keep the tokens safe with: say so plainly
            return connect_page(person, offered=False)
        except ProviderError as error:
            log.warning("A person's Google connection failed (%s)", error.code)
            return redirect(url_for("cap_connect", token=pending["token"]))
        return redirect(url_for("cap_connect", token=pending["token"], done="1"))


def availability_naive(text: str) -> Any:
    from gambit.capture.booking import _naive
    return _naive(text)

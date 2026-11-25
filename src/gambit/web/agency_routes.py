"""The Agency area (2026-11-22, project 1): client accounts, their contacts, the 5-phase checklist, templates, the
activity log, agent approvals and agents. Spec: docs/superpowers/specs/2026-11-22-crm-foundation-design.md.

Only members of an agency see it (the admin command adds them). Every route is private (sign-in, no-store); POSTs need
the same origin and CSRF. With accounts off it does not exist. Another agency's record, a client hidden from this member
and a missing record all answer 404. Nothing here calls an outside service. Logs name ids and counts, never contacts."""

from __future__ import annotations

from collections import OrderedDict

import logging
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any
from urllib.parse import urlsplit

from flask import abort, g, make_response, redirect, render_template, request, session, url_for

from gambit.crm import phases, templates as crm_templates
from gambit.crm.access import ACTIONS, AGENT_NEVER, ROLE_ACTIONS, Actor
from gambit.crm.csvio import TARGETS
from gambit.crm.errors import Forbidden, Invalid, NotFound, Queued
from gambit.crm.service import ABUSE_REASONS, CHANNELS, MAX_ID, MAX_PAGE, SUSPENDED_NOTICE, CrmService

log = logging.getLogger(__name__)
HELD_SECONDS = 1800
MAX_HELD = 20
MAX_IMPORT_BYTES = 5 * 1024 * 1024

ENDPOINTS = (
    "agency", "agency_switch", "agency_client_new", "agency_client", "agency_client_about", "agency_client_phase", "agency_checklist_item",
    "agency_checklist_add", "agency_client_archive", "agency_client_delete", "agency_contacts", "agency_contact_new",
    "agency_contact", "agency_contact_note", "agency_contact_consent", "agency_contact_archive", "agency_contact_delete",
    "agency_import", "agency_import_confirm", "agency_export", "agency_settings", "agency_templates", "agency_activity",
    "agency_approvals", "agency_agents", "agency_start", "agency_agent_edit", "agency_template_edit",
)
# Public, no sign-in (2026-11-23, phase 2): the "Report abuse" form linked from booking, form, chat and pay pages.
PUBLIC_ENDPOINTS = ("report_abuse",)
PUBLIC_PREFIXES = ("/b/", "/f/", "/w/", "/pay/", "/join/")   # public pages that answer "not available" for a suspended agency
REPORTS_PER_HOUR = 5
AGENT_CHOICES = tuple(sorted(a for a in ACTIONS if a not in AGENT_NEVER))
STATUS_LABELS = {"opted_in": "Opted in", "opted_out": "Opted out", "unknown": "Unknown"}
TARGET_LABELS = {"first_name": "First name", "last_name": "Last name", "full_name": "Full name", "company": "Company",
                 "email": "Email", "phone": "Phone", "tags": "Tags", "consent_email": "Email consent",
                 "consent_sms": "Text consent", "consent_call": "Call consent"}


AGENCY_WIDE = ("agency_brand", "agency_approvals")   # endpoints with no client in their address


def dollars(cents: int) -> str:
    """USD for page copy: "$498" for whole dollars, else "$498.50"."""
    whole, part = divmod(int(cents), 100)
    return f"${whole:,}" if not part else f"${cents / 100:,.2f}"


def tile_count(key: str, counts: dict[str, Any]) -> str:
    """The words in a Home tile's count (spec 8.2); every shown tile has one (P13). A tile that is shown has a count: a
    ``None`` here means the shown tiles and ``today.tiles`` disagree, which must fail rather than read "All done"."""
    needed = {"answer": ("answer",), "calendar": ("calendar",), "customers": ("customers",),
              "money": ("money_owed_cents", "late")}[key]
    missing = [name for name in needed if counts[name] is None]
    if missing:
        raise ValueError(f"The {key} tile is shown but its count is unknown: {', '.join(missing)}")
    if key == "answer":
        return f"{counts['answer']} waiting" if counts["answer"] else "All answered"
    if key == "calendar":
        return f"{counts['calendar']} today" if counts["calendar"] else "None today"
    if key == "customers":
        n = counts["customers"]
        return "No one yet" if not n else ("1 person" if n == 1 else f"{n:,} people")
    owed = f"{dollars(counts['money_owed_cents'])} owed" if counts["money_owed_cents"] else "All paid"
    return owed + (f", {counts['late']} late" if counts["late"] else "")


# Review R3 (2026-11-23): contact searches live on the server, keyed by the signed-in session, never in Flask's cookie
# session (a signed but readable cookie, which one search per client could also push past the browser's 4 KB limit).
_SEARCHES: "OrderedDict[tuple[str, int], dict[str, Any]]" = OrderedDict()
_SEARCHES_MAX = 5000


def _search_key(actor: Any, client_id: int) -> tuple[str, int]:
    return (str(session.get("sid") or getattr(actor, "id", "")), int(client_id))


def _remember_search(key: tuple[str, int], wanted: dict[str, Any] | None) -> None:
    _SEARCHES.pop(key, None)
    if wanted:
        _SEARCHES[key] = wanted
        while len(_SEARCHES) > _SEARCHES_MAX:
            _SEARCHES.popitem(last=False)


def safe_back(value: str | None, fallback: str) -> str:
    """Only a path on this site (2026-11-23, phase 2): never another host, a scheme or a backslash trick."""
    text = (value or "").strip()
    if not text.startswith("/") or text.startswith("//") or "\\" in text or any(ord(ch) < 32 for ch in text):
        return fallback
    parts = urlsplit(text)
    return text if not parts.scheme and not parts.netloc else fallback


def id_arg(name: str) -> int | None:
    """An id from the address, or None when absent; a number too big to be an id answers 404."""
    value = request.args.get(name, type=int)
    if value is not None and not 0 <= value <= MAX_ID:
        abort(404)
    return value


def page_arg() -> int:
    """The page number from the address; anything out of range is the first page."""
    value = request.args.get("page", 1, type=int)
    return value if 1 <= value <= MAX_PAGE else 1


class _Recent:
    """At most ``per`` events per hour per key (the visitor's address). Memory only, one process."""

    def __init__(self, per: int, window: float = 3600) -> None:
        self.per, self.window = per, window
        self._seen: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        with self._lock:
            now = time.monotonic()
            times = self._seen.setdefault(key, deque())
            while times and now - times[0] > self.window:
                times.popleft()
            if len(times) >= self.per:
                return False
            times.append(now)
            if len(self._seen) > 5000:
                self._seen = {k: v for k, v in self._seen.items() if v}
            return True


class _Held:
    """Uploaded CSVs waiting for the person to confirm the import: memory only, per user, 30 minutes."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[str, int, bytes, str, float]] = {}
        self._shown: dict[str, dict[int, str]] = {}   # the column mapping whose counts the person last saw
        self._lock = threading.Lock()

    def put(self, user: str, client_id: int, data: bytes, name: str) -> str:
        token = secrets.token_urlsafe(16)
        with self._lock:
            now = time.monotonic()
            self._items = {k: v for k, v in self._items.items() if v[4] > now}
            while len(self._items) >= MAX_HELD:
                self._items.pop(next(iter(self._items)))
            self._items[token] = (user, client_id, data, name, now + HELD_SECONDS)
            self._shown = {k: v for k, v in self._shown.items() if k in self._items}
        return token

    def shown(self, token: str) -> dict[int, str] | None:
        with self._lock:
            return self._shown.get(token)

    def set_shown(self, token: str, mapping: dict[int, str]) -> None:
        with self._lock:
            if token in self._items:
                self._shown[token] = dict(mapping)

    def get(self, token: str, user: str, client_id: int) -> tuple[bytes, str] | None:
        with self._lock:
            item = self._items.get(token)
        if item is None or item[0] != user or item[1] != client_id or item[4] < time.monotonic():
            return None
        return item[2], item[3]

    def drop(self, token: str) -> None:
        with self._lock:
            self._items.pop(token, None)
            self._shown.pop(token, None)


@dataclass(frozen=True)
class AgencyPages:
    """The page helpers other Agency areas reuse (the messaging pages, project 2)."""
    context: Callable[[], tuple[Actor, int, dict[str, Any], list[dict[str, Any]]]]
    render: Callable[..., Any]
    client_page: Callable[..., Any]
    guarded: Callable[[Callable[..., Any]], Callable[..., Any]]
    notice: Callable[[str], None]
    page: Callable[[str], Any]
    memberships: Callable[[Any], list[dict[str, Any]]]


def register_agency_routes(app: Any, *, auth_on: Callable[[], bool], ensure_csrf: Callable[[], str],
                           check_csrf: Callable[[], None], require_same_origin: Callable[[], None],
                           service: Callable[[], CrmService], current_user: Callable[[], Any],
                           signup_open: Callable[[], bool] = lambda: False) -> AgencyPages:
    held = _Held()
    reports = _Recent(REPORTS_PER_HOUR)

    # ------------------------------------------------------------------ helpers
    def memberships(user: Any) -> list[dict[str, Any]]:
        if "agency_rows" not in g:
            g.agency_rows = service().memberships_for(user.id, user.email, user.email_confirmed) if user else []
        return g.agency_rows

    @app.context_processor
    def agency_nav() -> dict[str, Any]:
        if not auth_on():
            return {"agency_nav": False}
        try:
            user = g.get("user") or current_user()
            # 2026-11-23: with open sign-up every signed-in user sees "Clients" and can start an agency
            # 2026-11-23 (phase 2): a business owner's "client" login uses the phone app, so it does not see "Clients"
            rows = memberships(user) if user else []
            if rows:
                return {"agency_nav": any(r["role"] != "client" for r in rows)}
            return {"agency_nav": bool(user and signup_open())}
        except Exception:   # noqa: BLE001 - the sidebar must never break a page
            log.exception("Agency nav check failed")
            return {"agency_nav": False}

    def context() -> tuple[Actor, int, dict[str, Any], list[dict[str, Any]]]:
        if not auth_on() or g.get("user") is None:
            abort(404)
        rows = memberships(g.user)
        if not rows:
            abort(404)
        chosen = session.get("agency_id")
        row = next((r for r in rows if r["agency_id"] == chosen), rows[0])
        if row["role"] == "client" and app.view_functions.get("client_app") is not None:
            abort(redirect(url_for("client_app")))   # a business owner's login uses the phone app (project 8)
        return Actor.user(g.user.id), row["agency_id"], row, rows

    def page(html: str) -> Any:
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        return response

    def post_guard() -> None:
        require_same_origin()
        check_csrf()

    def notice(message: str) -> None:
        session["agency_notice"] = message

    def remember(agency_id: int, client_id: int | None) -> None:
        saved = dict(session.get("agency_client") or {})
        if client_id is None:
            saved.pop(str(agency_id), None)
        else:
            saved[str(agency_id)] = client_id
        session["agency_client"] = saved

    def guarded(fn: Callable[..., Any]) -> Callable[..., Any]:
        """404 for not-found or not-allowed; Invalid and Queued come back to the page as a notice."""
        @wraps(fn)
        def inner(*args: Any, **kwargs: Any) -> Any:
            if any(isinstance(v, int) and not 0 <= v <= MAX_ID for v in kwargs.values()):
                abort(404)   # an id too big for the database is simply not found
            if request.method == "POST":
                post_guard()
            try:
                return fn(*args, **kwargs)
            except (NotFound, Forbidden):
                abort(404)
            except Queued as queued:
                notice(f"Waiting for approval (request #{queued.approval_id}).")
            except Invalid as problem:
                notice(str(problem))
            return redirect(safe_back(request.form.get("back"), request.path))
        return inner

    def render(template: str, **values: Any) -> Any:
        actor, agency_id, row, rows = context()
        svc = service()
        clients = svc.visible_clients(actor, agency_id)
        values.setdefault("client", None)
        return page(render_template(
            f"agency/{template}", page="work", agency=row, agencies=rows, clients=clients, phase_labels=phases.LABELS,
            working=phases.WORKING, all_phases=phases.ALL, notice=session.pop("agency_notice", None),
            notice_link=session.pop("agency_notice_link", None), can=ROLE_ACTIONS.get(row["role"], frozenset()),
            suspended_notice=None if svc.agency_active(agency_id) else SUSPENDED_NOTICE,
            is_admin=row["role"] in ("owner", "admin"), status_labels=STATUS_LABELS, **values))

    def client_page(template: str, client_id: int, **values: Any) -> Any:
        actor, agency_id, _row, _rows = context()
        client = service().get_client(actor, agency_id, client_id)
        remember(agency_id, client_id)
        return render(template, client=client, **values)

    # ------------------------------------------------------------------ suspended agencies and abuse reports (phase 2)
    @app.before_request
    def suspended_public_pages() -> Any:
        """A suspended agency's booking, form, chat and pay pages answer a plain "not available" page (2026-11-23)."""
        if not request.path.startswith(PUBLIC_PREFIXES):
            return None
        try:
            svc = service()
            agency_id = svc.agency_for_public_path(request.path)
            if agency_id is None or svc.agency_active(agency_id):
                return None
        except Exception:   # noqa: BLE001 - the page's own route decides when the store cannot answer
            log.exception("Suspension check failed")
            return None
        response = make_response(render_template("agency/not_available.html"), 404)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/report-abuse", methods=["GET", "POST"], endpoint="report_abuse")
    def report_abuse() -> Any:
        """Anyone can report a public page. A first-party page (not framed), so the session CSRF token works without
        sign-in; plus a hidden field bots fill in and at most 5 reports an hour per visitor address."""
        token = ensure_csrf()
        page_url = (request.values.get("page") or "").strip()[:500]
        values: dict[str, Any] = {"token": token, "page_url": page_url, "reasons": ABUSE_REASONS, "problem": "",
                                  "done": False, "chosen": "", "details": "", "email": ""}
        status = 200
        if request.method == "POST":
            require_same_origin()
            check_csrf()
            f = request.form
            values.update(chosen=f.get("reason", ""), details=(f.get("details") or "")[:1000],
                          email=(f.get("email") or "")[:254])
            if f.get("website"):
                abort(400)
            if not reports.allow(request.remote_addr or "?"):
                values["problem"], status = "Too many reports from here. Try again in an hour.", 429
            else:
                try:
                    service().report_abuse(page_url, f.get("reason", ""), details=values["details"], email=values["email"])
                    values["done"] = True
                    log.info("Abuse report received")
                except Invalid as problem:
                    values["problem"], status = str(problem), 400
        response = make_response(render_template("agency/report_abuse.html", **values), status)
        response.headers["Cache-Control"] = "no-store"
        return response

    # ------------------------------------------------------------------ home and switching
    def wants_to_start() -> bool:
        return bool(signup_open() and auth_on() and g.get("user") is not None and not memberships(g.user))

    @app.post("/agency/start", endpoint="agency_start")
    def agency_start() -> Any:
        """Open sign-up (2026-11-23, owner): a signed-in user who is in no agency starts one and becomes its owner."""
        if not signup_open() or not auth_on():
            abort(404)
        if g.get("user") is None:
            return redirect(url_for("login"))
        post_guard()
        if memberships(g.user):
            return redirect(url_for("agency"))   # one agency per person from here; more by invitation
        name = (request.form.get("name") or "").strip()[:120]
        if not name:
            notice("Name your agency to start.")
            return redirect(url_for("agency"))
        svc = service()
        svc.create_agency(name, g.user.email, limited=True)   # 14 days of new agency limits (phase 2)
        g.pop("agency_rows", None)
        rows = svc.memberships_for(g.user.id, g.user.email, g.user.email_confirmed)
        if rows:
            session["agency_id"] = rows[0]["agency_id"]
        log.info("Agency started through open sign-up")
        notice("Your agency is ready. Add your first client.")
        return redirect(url_for("agency"))

    @app.get("/agency", endpoint="agency")
    @guarded
    def agency_home() -> Any:
        if wants_to_start():
            return page(render_template("agency/start.html", page="work", notice=session.pop("agency_notice", None)))
        actor, agency_id, _row, _rows = context()
        remembered = (session.get("agency_client") or {}).get(str(agency_id))
        if remembered is not None:
            try:
                service().get_client(actor, agency_id, int(remembered))
            except NotFound:
                remember(agency_id, None)   # removed, hidden or deleted: forget it and show the list
        archived = request.args.get("archived") == "1"
        rows = service().visible_clients(actor, agency_id, include_archived=archived)
        return render("index.html", rows=rows, archived=archived)

    @app.post("/agency/switch", endpoint="agency_switch")
    @guarded
    def agency_switch() -> Any:
        actor, agency_id, _row, rows = context()
        wanted = request.form.get("agency_id", type=int)
        if wanted and wanted != agency_id and any(r["agency_id"] == wanted for r in rows):
            session["agency_id"] = wanted
            return redirect(url_for("agency"))
        client_id = request.form.get("client_id", type=int)
        if client_id:
            service().get_client(actor, agency_id, client_id)
            return redirect(url_for("agency_client", client_id=client_id))
        return redirect(url_for("agency"))

    # ------------------------------------------------------------------ client accounts
    @app.route("/agency/clients/new", methods=["GET", "POST"], endpoint="agency_client_new")
    @guarded
    def agency_client_new() -> Any:
        actor, agency_id, _row, _rows = context()
        setups = app.config.get("AGENCY_ACCOUNT_TEMPLATES")   # 2026-11-24: account templates (their pages set this)
        if request.method == "POST":
            f, svc = request.form, service()
            ref = (f.get("account_template") or "").strip() if setups is not None else ""
            with svc.transaction():   # the client and its template together, or neither
                cid = svc.create_client(actor, agency_id, name=f.get("name", ""), website=f.get("website", ""),
                                        phone=f.get("phone", ""), address=f.get("address", ""),
                                        timezone=f.get("timezone", ""), phase=f.get("phase", "prospect"),
                                        template_id=f.get("template_id", type=int) or None)
                report = setups.apply(actor, agency_id, cid, ref) if ref else None
            if report is not None:
                notice("Client added and set up. Its automations are off: check them, then turn them on.")
                return redirect(url_for("agency_client_account_template", client_id=cid, done=report["batch"]))
            return redirect(url_for("agency_client", client_id=cid))
        return render("client_new.html", templates=service().list_templates(actor, agency_id),
                      account_templates=setups.choices(actor, agency_id) if setups is not None else [])

    @app.route("/agency/c/<int:client_id>", methods=["GET", "POST"], endpoint="agency_client")
    @guarded
    def agency_client(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        svc = service()
        if request.method == "POST":
            f = request.form
            target = url_for("agency_client", client_id=client_id)
            if f.get("op") == "invite_app":   # project 8: the business owner's phone app
                svc.invite_client_user(actor, agency_id, client_id, f.get("email", ""))
                notice("Done. They sign in on their phone with that email and open the app.")
                return redirect(safe_back(f.get("back"), target))
            svc.update_client(actor, agency_id, client_id, **{k: f.get(k, "") for k in
                                                              ("name", "website", "phone", "address", "timezone")})
            notice("Saved.")
            return redirect(safe_back(f.get("back"), target))
        return client_page("home.html", client_id, **home_values(actor, agency_id, client_id))

    def home_values(actor: Any, agency_id: int, client_id: int) -> dict[str, Any]:
        """The client Home (UI revamp 1.14, spec 8.2): tiles, Needs you with the Set up row, and This month."""
        from gambit.automations import workflows
        from gambit.crm import today
        from gambit.messaging import ai_replies
        from gambit.results import report
        from gambit.web import ui_nav
        svc = service()
        _actor, _agency, row, _rows = context()
        can = ROLE_ACTIONS.get(row["role"], frozenset())
        features = ui_nav.features_from(app.config, ai_replies=ai_replies.is_on(), ai_agents=workflows.ai_agents_on())
        client = svc.get_client(actor, agency_id, client_id)
        now = svc._now()
        day = today.today_for(client, now)
        counts = today.tiles(svc, actor, agency_id, client_id, features, day)
        tiles = [{"href": url_for(t.endpoint, client_id=client_id), "icon": t.icon, "word": t.word,
                  "count": tile_count(t.key, counts)} for t in ui_nav.tiles_shown(can, features)]
        start, end = report.preset("month", day)
        month = today.month(svc, actor, agency_id, client_id, features, start, end)
        values: dict[str, Any] = {"tiles": tiles, "month": month, "paid": None if month["paid_cents"] is None
                                  else dollars(month["paid_cents"]), "rows": [], "more": 0,
                                  "archived": bool(client.get("archived_at"))}
        if values["archived"]:   # the tiles still show; no Needs you and no Set up row
            return values
        steps = today.setup_steps(svc, None, actor, agency_id, client_id, features)
        left = [s for s in steps if not s["done"]]
        setup_row = None
        if left:
            first = left[0]
            href = url_for(first["endpoint"], **({} if first["endpoint"] in AGENCY_WIDE else {"client_id": client_id}))
            setup_row = {"kind": "setup", "title": "Set up", "done": len(steps) - len(left), "total": len(steps),
                         "button": f"Next: {first['word']}", "href": href + first["anchor"]}
        needs_all = request.args.get("needs") == "all"
        found = today.needs_you(svc, actor, agency_id, [client_id], features, now, limit=100 if needs_all else 5,
                                setup_row=setup_row)
        for r in found["rows"]:
            if r["kind"] != "setup":
                r["href"] = url_for(r["endpoint"], **r["values"]) + r["anchor"]
        values.update(rows=found["rows"], more=found["more"], needs_all=needs_all)   # needs=all: no link to itself
        return values

    @app.get("/agency/c/<int:client_id>/about", endpoint="agency_client_about")   # 2026-11-25: today's overview, moved here
    @guarded
    def agency_client_about(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        svc = service()
        return client_page("client.html", client_id, checklist=svc.checklist(actor, agency_id, client_id),
                           templates=svc.list_templates(actor, agency_id))

    @app.post("/agency/c/<int:client_id>/phase", endpoint="agency_client_phase")
    @guarded
    def agency_client_phase(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        service().set_phase(actor, agency_id, client_id, request.form.get("phase", ""))
        return redirect(safe_back(request.form.get("back"), url_for("agency_client", client_id=client_id)))

    @app.post("/agency/c/<int:client_id>/checklist/<int:item_id>", endpoint="agency_checklist_item")
    @guarded
    def agency_checklist_item(client_id: int, item_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        service().set_item_done(actor, agency_id, client_id, item_id, request.form.get("done") == "1")
        return redirect(safe_back(request.form.get("back"), url_for("agency_client", client_id=client_id) + "#checklist"))

    @app.post("/agency/c/<int:client_id>/checklist", endpoint="agency_checklist_add")
    @guarded
    def agency_checklist_add(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        f = request.form
        service().add_checklist_item(actor, agency_id, client_id, phase=f.get("phase", ""), title=f.get("title", ""),
                                     tool=f.get("tool", ""))
        return redirect(safe_back(f.get("back"), url_for("agency_client", client_id=client_id) + "#checklist"))

    @app.post("/agency/c/<int:client_id>/archive", endpoint="agency_client_archive")
    @guarded
    def agency_client_archive(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        archived = request.form.get("archived", "1") == "1"
        service().archive_client(actor, agency_id, client_id, archived=archived)
        notice("Client archived." if archived else "Client restored.")
        if archived:
            return redirect(url_for("agency"))
        return redirect(safe_back(request.form.get("back"), url_for("agency_client", client_id=client_id)))

    @app.post("/agency/c/<int:client_id>/delete", endpoint="agency_client_delete")
    @guarded
    def agency_client_delete(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        delete = app.config.get("AGENCY_CLIENT_DELETE")   # messaging (project 2) releases the client's numbers first
        if delete is not None:
            delete(actor, agency_id, client_id, request.form.get("confirm_name", ""))
        else:
            service().delete_client(actor, agency_id, client_id, request.form.get("confirm_name", ""))
        remember(agency_id, None)
        log.info("Agency %s deleted client %s", agency_id, client_id)
        notice("Client and all its contacts deleted.")
        return redirect(url_for("agency"))

    # ------------------------------------------------------------------ contacts
    @app.route("/agency/c/<int:client_id>/contacts", methods=["GET", "POST"], endpoint="agency_contacts")
    @guarded
    def agency_contacts(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        svc = service()
        if request.method == "POST" and request.form.get("op") == "search":
            # 2026-11-23 (phase 2): the search is posted and kept in the session, so searched names and emails never sit
            # in the address, the browser history or the server's request log
            f = request.form
            wanted = {"q": (f.get("q") or "").strip()[:200], "tag": f.get("tag", "") if f.get("tag", "").isdigit() else "",
                      "consent": f.get("consent", "")[:20], "archived": f.get("archived") == "1"}
            _remember_search(_search_key(actor, client_id), wanted if any(wanted.values()) else None)
            return redirect(url_for("agency_contacts", client_id=client_id))
        if request.method == "POST":
            ids = [int(i) for i in request.form.getlist("ids") if i.isdigit()]
            if not ids:
                raise Invalid("Tick at least one contact.")
            add = [int(request.form["add_tag"])] if request.form.get("add_tag", "").isdigit() else []
            remove = [int(request.form["remove_tag"])] if request.form.get("remove_tag", "").isdigit() else []
            done = svc.bulk_update(actor, agency_id, client_id, ids, add_tags=add, remove_tags=remove,
                                   archive=request.form.get("archive") == "1")
            notice(f"Updated {done} contacts.")
            return redirect(safe_back(request.form.get("back"), url_for("agency_contacts", client_id=client_id)))
        tags = svc.list_tags(actor, agency_id, client_id)
        chosen = _SEARCHES.get(_search_key(actor, client_id)) or {}
        consent = None
        if str(chosen.get("consent", "")).count(":") == 1:
            channel, status = chosen["consent"].split(":")
            consent = (channel, status) if channel in CHANNELS and status in STATUS_LABELS else None
        tag_id = int(chosen["tag"]) if str(chosen.get("tag", "")).isdigit() else None
        if tag_id is not None and all(t["id"] != tag_id for t in tags):
            tag_id = None   # a tag deleted since the search was made
        page_no = page_arg()
        rows, total = svc.list_contacts(actor, agency_id, client_id, q=chosen.get("q", ""), tag_id=tag_id, consent=consent,
                                        include_archived=bool(chosen.get("archived")), page=page_no)
        return client_page("contacts.html", client_id, rows=rows, total=total, tags=tags, q=chosen.get("q", ""),
                           tag_id=tag_id, consent=":".join(consent) if consent else "", page_no=page_no,
                           archived=bool(chosen.get("archived")), page_size=50)

    @app.post("/agency/c/<int:client_id>/contacts/new", endpoint="agency_contact_new")
    @guarded
    def agency_contact_new(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        f = request.form
        try:
            cid = service().create_contact(actor, agency_id, client_id, first_name=f.get("first_name", ""),
                                           last_name=f.get("last_name", ""), company=f.get("company", ""),
                                           email=f.get("email", ""), phone=f.get("phone", ""))
        except Invalid as problem:
            if problem.existing_id:
                notice(f"{problem} Opened it for you.")
                return redirect(url_for("agency_contact", client_id=client_id, contact_id=problem.existing_id))
            raise
        return redirect(url_for("agency_contact", client_id=client_id, contact_id=cid))

    @app.route("/agency/c/<int:client_id>/contacts/<int:contact_id>", methods=["GET", "POST"], endpoint="agency_contact")
    @guarded
    def agency_contact(client_id: int, contact_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        svc = service()
        if request.method == "POST":
            f = request.form
            try:
                with svc.transaction():
                    svc.update_contact(actor, agency_id, client_id, contact_id,
                                       **{k: f.get(k, "") for k in ("first_name", "last_name", "company", "email", "phone")})
                    svc.set_contact_tags(actor, agency_id, client_id, contact_id,
                                         [int(t) for t in f.getlist("tags") if t.isdigit()])
                    for field in svc.list_fields(actor, agency_id, client_id):
                        if f"field_{field['id']}" in f:
                            svc.set_field_value(actor, agency_id, client_id, contact_id, field["id"],
                                                f.get(f"field_{field['id']}", ""))
            except Invalid as problem:
                link_existing(svc, actor, agency_id, client_id, problem.existing_id)
                raise
            notice("Saved.")
            return redirect(url_for("agency_contact", client_id=client_id, contact_id=contact_id))
        contact = svc.get_contact(actor, agency_id, client_id, contact_id)
        values = {v["id"]: v["value"] for v in contact["fields"]}
        return client_page("contact.html", client_id, contact=contact, values=values,
                           tags=svc.list_tags(actor, agency_id, client_id), fields=svc.list_fields(actor, agency_id, client_id),
                           history=svc.activity(actor, agency_id, client_id=client_id, target=("contact", contact_id), limit=50),
                           channels=CHANNELS, **contact_extras(actor, agency_id, client_id, contact_id))

    def link_existing(svc: CrmService, actor: Actor, agency_id: int, client_id: int, existing_id: int | None) -> None:
        """A duplicate email or phone (2026-11-23, phase 2): link the contact that has it, if this member may open it."""
        if not existing_id:
            return
        try:
            svc.get_contact(actor, agency_id, client_id, existing_id)
        except (NotFound, Forbidden):
            return
        session["agency_notice_link"] = {"href": url_for("agency_contact", client_id=client_id, contact_id=existing_id),
                                         "text": "Open the contact that has it"}

    def contact_extras(actor: Actor, agency_id: int, client_id: int, contact_id: int) -> dict[str, Any]:
        """More for the contact page from other areas (the messaging pages add the conversation and calls)."""
        extra = app.config.get("AGENCY_CONTACT_EXTRAS")
        values = extra(actor, agency_id, client_id, contact_id) if extra is not None else {}
        for more in app.config.get("AGENCY_CONTACT_MORE", []):   # project 5: deals and automations
            values.update(more(actor, agency_id, client_id, contact_id))
        return values

    @app.post("/agency/c/<int:client_id>/contacts/<int:contact_id>/note", endpoint="agency_contact_note")
    @guarded
    def agency_contact_note(client_id: int, contact_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        service().add_note(actor, agency_id, client_id, contact_id, request.form.get("body", ""))
        return redirect(url_for("agency_contact", client_id=client_id, contact_id=contact_id) + "#notes")

    @app.post("/agency/c/<int:client_id>/contacts/<int:contact_id>/consent", endpoint="agency_contact_consent")
    @guarded
    def agency_contact_consent(client_id: int, contact_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        f = request.form
        service().record_consent(actor, agency_id, client_id, contact_id, channel=f.get("channel", ""),
                                 status=f.get("status", ""), source=f.get("source", ""), evidence=f.get("evidence", ""))
        return redirect(url_for("agency_contact", client_id=client_id, contact_id=contact_id) + "#consent")

    @app.post("/agency/c/<int:client_id>/contacts/<int:contact_id>/archive", endpoint="agency_contact_archive")
    @guarded
    def agency_contact_archive(client_id: int, contact_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        archived = request.form.get("archived", "1") == "1"
        service().archive_contact(actor, agency_id, client_id, contact_id, archived=archived)
        return redirect(url_for("agency_contact", client_id=client_id, contact_id=contact_id))

    @app.post("/agency/c/<int:client_id>/contacts/<int:contact_id>/delete", endpoint="agency_contact_delete")
    @guarded
    def agency_contact_delete(client_id: int, contact_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        service().delete_contact(actor, agency_id, client_id, contact_id)
        notice("Contact deleted for good.")
        return redirect(url_for("agency_contacts", client_id=client_id))

    # ------------------------------------------------------------------ import and export
    @app.route("/agency/c/<int:client_id>/import", methods=["GET", "POST"], endpoint="agency_import")
    @guarded
    def agency_import(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        if request.method == "GET":
            return client_page("import.html", client_id, preview=None)
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            raise Invalid("Choose a CSV file first.")
        data = upload.read(MAX_IMPORT_BYTES + 1)
        if len(data) > MAX_IMPORT_BYTES:
            raise Invalid("That file is larger than 5 MB. Split it and import each part.")
        name = (upload.filename or "import.csv").rsplit("/", 1)[-1].rsplit("\\", 1)[-1][:120]
        preview = service().preview_import(actor, agency_id, client_id, data, None)
        token = held.put(g.user.id, client_id, data, name)
        held.set_shown(token, preview["mapping"])
        return client_page("import.html", client_id, preview=preview, token=token, file_name=name, targets=TARGETS,
                           target_labels=TARGET_LABELS)

    @app.post("/agency/c/<int:client_id>/import/confirm", endpoint="agency_import_confirm")
    @guarded
    def agency_import_confirm(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        f = request.form
        item = held.get(f.get("token", ""), g.user.id, client_id)
        if item is None:
            raise Invalid("That upload has expired. Choose the file again.")
        data, name = item
        mapping = {int(k[4:]): v for k, v in f.items() if k.startswith("map_") and k[4:].isdigit() and v}
        if mapping != held.shown(f.get("token", "")):
            # 2026-11-23 (phase 2): the columns were changed after the counts were shown; show the new counts first
            preview = service().preview_import(actor, agency_id, client_id, data, mapping)
            held.set_shown(f.get("token", ""), preview["mapping"])
            notice("You changed the columns, so the counts below are new. Check them, then press Import.")
            return client_page("import.html", client_id, preview=preview, token=f.get("token", ""), file_name=name,
                               targets=TARGETS, target_labels=TARGET_LABELS, overwrite=f.get("overwrite") == "1",
                               consent_confirmed=f.get("consent_confirmed") == "1")
        try:
            result = service().run_import(actor, agency_id, client_id, data, mapping, overwrite=f.get("overwrite") == "1",
                                          consent_confirmed=f.get("consent_confirmed") == "1", file_name=name)
        finally:
            held.drop(f.get("token", ""))
        problems = len(result["problems"])
        notice(f"Imported: {result['created']} new, {result['updated']} updated"
               + (f", {problems} rows skipped." if problems else "."))
        return redirect(url_for("agency_contacts", client_id=client_id))

    @app.post("/agency/c/<int:client_id>/export", endpoint="agency_export")
    @guarded
    def agency_export(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        data = service().export_contacts(actor, agency_id, client_id)
        response = make_response(data)
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = f'attachment; filename="contacts-{client_id}.csv"'
        response.headers["Cache-Control"] = "no-store"
        return response

    # ------------------------------------------------------------------ tags and fields
    @app.route("/agency/c/<int:client_id>/settings", methods=["GET", "POST"], endpoint="agency_settings")
    @guarded
    def agency_settings(client_id: int) -> Any:
        actor, agency_id, _row, _rows = context()
        svc = service()
        if request.method == "POST":
            f, op = request.form, request.form.get("op")
            if op == "tag_create":
                svc.create_tag(actor, agency_id, client_id, name=f.get("name", ""), color=f.get("color", ""))
            elif op == "tag_delete":
                svc.delete_tag(actor, agency_id, client_id, f.get("tag_id", 0, type=int))
            elif op == "field_create":
                choices = [c for c in f.get("choices", "").split(",")]
                svc.create_field(actor, agency_id, client_id, key=f.get("label", ""), label=f.get("label", ""),
                                 type=f.get("type", "text"), choices=choices)
            elif op == "field_delete":
                svc.delete_field(actor, agency_id, client_id, f.get("field_id", 0, type=int))
            return redirect(url_for("agency_settings", client_id=client_id))
        return client_page("settings.html", client_id, tags=svc.list_tags(actor, agency_id, client_id),
                           fields=svc.list_fields(actor, agency_id, client_id))

    # ------------------------------------------------------------------ agency-wide pages
    @app.route("/agency/templates", methods=["GET", "POST"], endpoint="agency_templates")
    @guarded
    def agency_templates() -> Any:
        actor, agency_id, _row, _rows = context()
        svc = service()
        if request.method == "POST":
            f, client_id = request.form, request.form.get("client_id", 0, type=int)
            if f.get("op") == "create":
                svc.create_template_from_client(actor, agency_id, client_id, f.get("name", ""))
                notice("Template saved.")
            elif f.get("op") == "apply":
                added = svc.apply_template(actor, agency_id, client_id, f.get("template_id", 0, type=int))
                notice(f"Added {added['tags']} tags, {added['fields']} fields and {added['checklist']} checklist items.")
            return redirect(url_for("agency_templates"))
        return render("templates.html", templates=svc.list_templates(actor, agency_id))

    @app.route("/agency/templates/<int:template_id>", methods=["GET", "POST"], endpoint="agency_template_edit")
    @guarded
    def agency_template_edit(template_id: int) -> Any:
        """Owner and admin (template.create, 2026-11-23): rename a template and change its tags, fields and checklist."""
        actor, agency_id, row, _rows = context()
        if "template.create" not in ROLE_ACTIONS.get(row["role"], frozenset()):
            abort(404)
        svc = service()
        if request.method == "POST":
            f = request.form
            body = crm_templates.body_from_text(f.get("tags", ""), f.get("fields", ""),
                                                {p: f.get(f"checklist_{p}", "") for p in phases.WORKING})
            svc.update_template(actor, agency_id, template_id, name=f.get("name", ""), body=body)
            notice("Template saved. Clients that already used it keep what they have.")
            return redirect(url_for("agency_templates"))
        tpl = svc.get_template(actor, agency_id, template_id)
        return render("template_edit.html", tpl=tpl, text=crm_templates.body_to_text(tpl["body"]))

    @app.get("/agency/activity", endpoint="agency_activity")
    @guarded
    def agency_activity() -> Any:
        actor, agency_id, _row, _rows = context()
        client_id = id_arg("client")
        svc = service()
        people = svc.activity_people(actor, agency_id)
        who = request.args.get("actor") or None
        what = request.args.get("action") or None
        who = who if who in people["names"] else None
        what = what if what in people["actions"] else None
        rows = svc.activity(actor, agency_id, client_id=client_id, actor_filter=who, action=what, limit=200)
        batches: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            batches.setdefault(r["batch_id"], []).append(r)
        return render("activity.html", batches=list(batches.values()), filter_client=client_id, filter_actor=who or "",
                      filter_action=what or "", people=people["names"], actions=people["actions"])

    @app.route("/agency/approvals", methods=["GET", "POST"], endpoint="agency_approvals")
    @guarded
    def agency_approvals() -> Any:
        actor, agency_id, _row, _rows = context()
        svc = service()
        if request.method == "POST":
            note = svc.decide_approval(actor, agency_id, request.form.get("approval_id", 0, type=int),
                                       request.form.get("decision") == "approve")
            notice(note)
            return redirect(url_for("agency_approvals"))
        agents = {str(a["id"]): a["name"] for a in svc.list_agents(actor, agency_id)}
        return render("approvals.html", pending=svc.pending_approvals(actor, agency_id), agent_names=agents)

    @app.route("/agency/agents", methods=["GET", "POST"], endpoint="agency_agents")
    @guarded
    def agency_agents() -> Any:
        actor, agency_id, _row, _rows = context()
        svc = service()
        if request.method == "POST":
            f = request.form
            if f.get("op") == "register":
                svc.register_agent(actor, agency_id, name=f.get("name", ""), purpose=f.get("purpose", ""),
                                   allowed_actions=f.getlist("actions"),
                                   client_ids=[int(c) for c in f.getlist("clients") if c.isdigit()])
                notice("Agent registered.")
            elif f.get("op") in ("pause", "resume"):
                svc.set_agent_status(actor, agency_id, f.get("agent_id", 0, type=int),
                                     "paused" if f.get("op") == "pause" else "active")
            return redirect(url_for("agency_agents"))
        return render("agents.html", agents=svc.list_agents(actor, agency_id), choices=AGENT_CHOICES)

    @app.route("/agency/agents/<int:agent_id>", methods=["GET", "POST"], endpoint="agency_agent_edit")
    @guarded
    def agency_agent_edit(agent_id: int) -> Any:
        """Owner and admin (agent.manage, 2026-11-23): change what an agent may do and which clients it sees."""
        actor, agency_id, _row, _rows = context()
        svc = service()
        agent = next((a for a in svc.list_agents(actor, agency_id) if a["id"] == agent_id), None)
        if agent is None:
            abort(404)
        if request.method == "POST":
            f = request.form
            svc.update_agent(actor, agency_id, agent_id, allowed_actions=f.getlist("actions"),
                             client_ids=[int(c) for c in f.getlist("clients") if c.isdigit()])
            notice(f"{agent['name']} changed.")
            return redirect(url_for("agency_agents"))
        return render("agent_edit.html", agent_row=agent, choices=AGENT_CHOICES)

    return AgencyPages(context=context, render=render, client_page=client_page, guarded=guarded, notice=notice,
                       page=page, memberships=memberships)

"""White label part 1 (2026-11-24, spec docs/superpowers/specs/2026-11-24-white-label-design.md): the agency's Brand page,
its logo address, the brand on public pages, the phone app and its sign in, and custom domains.

The Brand page is for owners and admins (staff and agents get 404), private, no-store; POSTs need the same origin and CSRF.
The logo is public at /brand/<agency>/logo (only PNG, JPEG or WebP were ever stored), sent with its own type and nosniff.

Hosts: a request's Host is trusted only when it is a domain the Solwise owner marked connected. On that host the sign in
and the phone app wear that agency's brand, "/" goes to the app, and another agency's public pages answer 404. Links that
leave the page (emails, copied links) start with ``link_base``: the agency's connected domain, else GAMBIT_PUBLIC_URL, else
this computer's own address in local work; never any other Host value. Cookies stay host only (no cookie domain is set),
so a sign in on one host never applies on another."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from flask import abort, current_app, g, has_request_context, make_response, redirect, request, session, url_for

from gambit.crm import brand
from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import MAX_ID
from gambit.web.agency_routes import AgencyPages

log = logging.getLogger(__name__)
ENDPOINTS = ("agency_brand",)
PUBLIC_ENDPOINTS = ("brand_logo",)
BRANDED_PREFIXES = ("/b/", "/f/", "/w/", "/pay/", "/connect/", "/join/")   # /join/: plan sign up pages (part 2)
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})
STATUS_LABELS = {"waiting": "Waiting for Solwise to connect it", "connected": "Connected"}


def _main_host() -> str:
    base = current_app.config.get("PUBLIC_URL_FOR_LINKS") or ""
    return (urlsplit(base).hostname or "").lower() if base else ""


def link_base(agency_id: int | None = None) -> str:
    """Where an absolute link starts (no trailing slash). See the module notes: a Host header Solwise does not know is
    never used."""
    service = current_app.config.get("BRAND_SERVICE")
    if agency_id is not None and service is not None:
        try:
            host = brand.connected_host(service(), agency_id)
        except Exception:   # noqa: BLE001 - a link must still be made when the store cannot answer
            log.exception("Connected domain lookup failed")
            host = None
        if host:
            return f"https://{host}"
    base = current_app.config.get("PUBLIC_URL_FOR_LINKS") or ""
    if base:
        return base.rstrip("/")
    if has_request_context() and (urlsplit(request.host_url).hostname or "") in LOOPBACK:
        return request.host_url.rstrip("/")
    return "http://localhost"


def pick_membership(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The agency the phone app works in: on a connected domain only that agency (None when not a member there), else the
    one chosen in this session, else the first."""
    host = g.get("host_agency")
    if host is not None:
        return next((r for r in rows if r["agency_id"] == host), None)
    chosen = session.get("agency_id")
    return next((r for r in rows if r["agency_id"] == chosen),   # final review I1: a staff agency first
                next((r for r in rows if r["role"] != "client"), rows[0]) if rows else None)


def register_brand_pages(app: Any, *, pages: AgencyPages, service: Callable[[], Any], auth_on: Callable[[], bool]) -> None:
    app.config["BRAND_SERVICE"] = service

    # ------------------------------------------------------------------ which host, which brand
    @app.before_request
    def brand_host() -> Any:
        g.host_agency = None
        if not auth_on():
            return None
        host = brand.host_of(request.host)
        if not host or host in LOOPBACK or host == _main_host():
            return None
        try:
            g.host_agency = brand.agency_for_host(service(), host)
            owner = service().agency_for_public_path(request.path) if g.host_agency is not None else None
        except Exception:   # noqa: BLE001 - when the store cannot answer, the host simply gets no brand
            log.exception("Host check failed")
            g.host_agency = None
            return None
        if g.host_agency is None:
            return None
        path = request.path
        if path == "/":
            return redirect("/app")
        if path.startswith(BRANDED_PREFIXES):
            if owner is not None and owner != g.host_agency:
                # another agency's page is never shown under this agency's domain; never cached (2026-11-24 review: a
                # forged forwarded host must not leave a cached 404 for the real page)
                gone = make_response("Not found", 404)
                gone.headers["Cache-Control"] = "no-store"
                return gone
            if path.startswith("/connect/") and request.method == "GET":
                # Google's sign in returns to the main site, where this browser's session must live
                return redirect(link_base() + path, code=302)
        return None

    def agency_shown() -> int | None:
        path = request.path
        if path.startswith(BRANDED_PREFIXES):
            return service().agency_for_public_path(path)
        if path == "/app" or path.startswith("/app/"):
            user = g.get("user")
            if user is not None:
                row = pick_membership(pages.memberships(user))
                return row["agency_id"] if row else None
            return g.get("host_agency")
        if request.endpoint in ("login", "login_submit"):
            return g.get("host_agency")
        return None

    def current_brand() -> dict[str, Any] | None:
        if "brand_view" in g:
            return g.brand_view
        g.brand_view = None
        if not auth_on() or not has_request_context():
            return None
        try:
            found = brand.public(service(), agency_shown())
        except Exception:   # noqa: BLE001 - the brand must never break a page
            log.exception("Brand lookup failed")
            found = None
        if found is not None:
            found["logo_url"] = url_for("brand_logo", agency_id=found["agency_id"]) if found["has_logo"] else ""
        g.brand_view = found
        return found

    app.config["CURRENT_BRAND"] = current_brand

    @app.context_processor
    def brand_context() -> dict[str, Any]:
        return {"brand": current_brand()}

    # ------------------------------------------------------------------ the logo
    @app.get("/brand/<int:agency_id>/logo", endpoint="brand_logo")
    def brand_logo(agency_id: int) -> Any:
        if not auth_on() or not 0 <= agency_id <= MAX_ID:
            abort(404)
        found = brand.logo(service(), agency_id)
        if found is None:
            abort(404)
        response = make_response(found[0])
        response.headers["Content-Type"] = found[1]
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Disposition"] = "inline"
        response.headers["Cache-Control"] = "public, max-age=300"
        return response

    # ------------------------------------------------------------------ the Brand page (owners and admins)
    @app.route("/agency/brand", methods=["GET", "POST"], endpoint="agency_brand")
    @pages.guarded
    def agency_brand() -> Any:
        crm = service()
        actor, agency_id, _row, _rows = pages.context()
        current = brand.settings(crm, actor, agency_id)   # staff and agents: Forbidden, so 404
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "brand":
                upload = request.files.get("logo")
                logo = None
                if upload is not None and upload.filename:
                    logo = (upload.read(brand.MAX_LOGO + 1), upload.mimetype or "")
                brand.save(crm, actor, agency_id, display_name=f.get("display_name", ""), accent=f.get("accent", ""),
                           support_email=f.get("support_email", ""), show_powered=f.get("show_powered") == "1",
                           logo=logo, remove_logo=f.get("remove_logo") == "1" and logo is None)
                pages.notice("Saved. Your clients' pages show it now.")
            elif op == "add_domain":
                brand.add_domain(crm, actor, agency_id, f.get("host", ""))
                pages.notice("Added. Set the DNS line below, then Solwise connects it.")
            elif op == "slug":   # 2026-11-24 (white label part 2): the name in its plan sign up links
                from gambit.money import resale
                resale.set_agency_slug(crm, actor, agency_id, f.get("slug", ""))
                pages.notice("Saved. Your sign up links use it now.")
            elif op == "remove_domain":
                raw = (f.get("domain_id") or "").strip()
                if not (raw.isascii() and raw.isdigit()) or len(raw) >= 19:
                    raise NotFound()
                brand.remove_domain(crm, actor, agency_id, int(raw))
                pages.notice("Domain removed.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_brand"))
        from gambit.money import resale
        return pages.render("brand.html", current=current, domains=brand.domains(crm, actor, agency_id),
                            slug=resale.agency_slug(crm, agency_id),
                            dns_target=brand.DNS_TARGET, domain_labels=STATUS_LABELS, max_logo_kb=brand.MAX_LOGO // 1024)

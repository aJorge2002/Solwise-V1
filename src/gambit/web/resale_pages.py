"""White label part 2, earn on it (2026-11-24): the agency's Plans and Rebilling pages (owners and admins; staff, client
logins and agents get 404; POSTs need the same origin and CSRF) and each plan's public sign up page
/join/<agency slug>/<plan slug> in the agency's brand.

The sign up page is first party (not framed), so the session CSRF token works without sign in, plus a hidden field bots
fill in and limits: 5 tries an hour per visitor address, and 30 checkouts an hour per agency. It is refused (404) when the
agency has no Stripe set up, is paused, has no room for a client or the plan is off. Submitting keeps a pending sign up
and goes to the agency's Stripe checkout; the client is made only when the agency's Stripe webhook says paid."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from flask import abort, make_response, redirect, render_template, request, url_for

from gambit.crm.errors import Invalid, NotFound
from gambit.crm.service import MAX_ID
from gambit.money import resale
from gambit.web.agency_routes import AgencyPages
from gambit.web.brand_pages import link_base
from gambit.web.capture_routes import Limits

log = logging.getLogger(__name__)
ENDPOINTS = ("agency_plans", "agency_rebilling")
PUBLIC_ENDPOINTS = ("join_plan",)
TRIES_PER_VISITOR = 5      # sign up tries an hour from one address
CHECKOUTS_PER_AGENCY = 30  # checkouts started an hour for one agency


def _id(value: str | None) -> int:
    raw = (value or "").strip()
    if not (raw.isascii() and raw.isdigit()) or len(raw) >= 19 or int(raw) > MAX_ID:
        raise NotFound()
    return int(raw)


def register_resale_pages(app: Any, *, pages: AgencyPages, money: Callable[[], dict[str, Any] | None],
                          ensure_csrf: Callable[[], str], check_csrf: Callable[[], None],
                          require_same_origin: Callable[[], None]) -> None:
    def m() -> dict[str, Any]:
        found = money()
        if found is None:
            abort(404)
        return found

    per_visitor, per_agency = Limits(TRIES_PER_VISITOR, 3600), Limits(CHECKOUTS_PER_AGENCY, 3600)

    # ------------------------------------------------------------------ members
    @app.route("/agency/plans", methods=["GET", "POST"], endpoint="agency_plans")
    @pages.guarded
    def agency_plans() -> Any:
        crm = m()["crm"]
        actor, agency_id, _row, _rows = pages.context()
        plans = resale.list_plans(crm, actor, agency_id)   # staff, client logins and agents: Forbidden, so 404
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "create":
                resale.create_plan(crm, actor, agency_id, name=f.get("name", ""), monthly=f.get("monthly", ""),
                                   description=f.get("description", ""), template_ref=f.get("template_ref", ""))
                pages.notice("Plan made. Share its sign up link.")
            elif op == "save":
                resale.update_plan(crm, actor, agency_id, _id(f.get("plan_id")), name=f.get("name", ""),
                                   monthly=f.get("monthly", ""), description=f.get("description", ""),
                                   template_ref=f.get("template_ref", ""), active=f.get("active") == "1")
                pages.notice("Saved.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_plans"))
        from gambit.automations import account_templates
        start = f"{link_base(agency_id)}/join/{resale.agency_slug(crm, agency_id)}/"
        for plan in plans:
            plan["link"] = start + plan["slug"]
        return pages.render("plans.html", plans=plans, choices=account_templates.choices(crm, actor, agency_id),
                            stripe_ready=resale.stripe_ready(crm, agency_id))

    @app.route("/agency/rebilling", methods=["GET", "POST"], endpoint="agency_rebilling")
    @pages.guarded
    def agency_rebilling() -> Any:
        crm = m()["crm"]
        actor, agency_id, _row, _rows = pages.context()
        view = resale.rebilling(crm, actor, agency_id)   # staff, client logins and agents: 404
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            values = {key: f.get(key, "") for key in resale.GROUP_KEYS}
            if op == "markups":
                resale.save_markups(crm, actor, agency_id, auto_send=f.get("auto_send") == "1", **values)
                pages.notice("Saved.")
            elif op == "client":
                resale.save_client_markups(crm, actor, agency_id, _id(f.get("client_id")), **values)
                pages.notice("Saved.")
            elif op == "draft":
                made = resale.draft_usage_invoices(crm, actor, agency_id)
                pages.notice(f"Made {len(made)} draft invoices. Open each one to check it and press Send." if made else
                             "No new drafts. Every client with usage last month already has one, or none had usage.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_rebilling"))
        return pages.render("rebilling.html", view=view, groups=resale.GROUPS, max_markup=resale.MAX_MARKUP)

    # ------------------------------------------------------------------ public
    def public_page(status: int = 200, **values: Any) -> Any:
        response = make_response(render_template("capture/join.html", client=None, **values), status)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/join/<agency_slug>/<plan_slug>", methods=["GET", "POST"], endpoint="join_plan")
    def join_plan(agency_slug: str, plan_slug: str) -> Any:
        found = m()
        crm = found["crm"]
        token = ensure_csrf()
        try:
            view = resale.join_view(crm, agency_slug, plan_slug)
        except NotFound:
            abort(404)
        except resale.Closed as closed:
            return public_page(404, view=None, closed=str(closed), token=token, form={}, problem="", paid_now=False)
        values: dict[str, Any] = {"view": view, "closed": "", "token": token, "form": {}, "problem": "",
                                  "paid_now": request.args.get("paid") == "1"}
        if request.method != "POST":
            return public_page(**values)
        require_same_origin()
        check_csrf()
        f = request.form
        if f.get("website"):
            abort(400)
        values["form"] = {k: (f.get(k) or "")[:254] for k in ("business_name", "owner_name", "email", "phone")}
        if not per_visitor.allow(f"ip:{request.remote_addr}"):
            return public_page(429, **values | {"problem": "Too many tries from here. Wait an hour, then try again."})
        try:
            resale.check_form(f)
        except Invalid as problem:
            return public_page(400, **values | {"problem": str(problem)})
        if not per_agency.allow(f"agency:{view['agency_id']}"):
            return public_page(429, **values | {"problem": "Many people are signing up right now. Try again in an hour."})
        try:
            url = resale.start_signup(crm, found["sealer"], found["stripe"], agency_slug, plan_slug, form=f,
                                      base=link_base(view["agency_id"]))
        except NotFound:
            abort(404)
        except resale.Closed as closed:
            return public_page(404, **values | {"view": None, "closed": str(closed)})
        except Invalid as problem:
            return public_page(400, **values | {"problem": str(problem)})
        except Exception as error:   # noqa: BLE001 - Stripe could not start a checkout
            log.warning("A sign up checkout for agency %s could not start (%s)", view["agency_id"], type(error).__name__)
            return public_page(503, **values | {"problem": "Card payments could not start. Try again in a few minutes."})
        return redirect(url, code=303)

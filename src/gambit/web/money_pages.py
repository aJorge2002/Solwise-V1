"""Money pages (2026-11-23, project 7). Members' pages (owners and admins): a client's billing (invoices, retainers,
payments), one invoice, and the agency's money overview. Public: the pay pages a client opens from the email (Stripe's
hosted checkout takes the card) and Stripe's webhook per agency, verified with that agency's signing secret."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import abort, make_response, redirect, render_template, request, url_for

from gambit.crm.errors import Invalid, NotFound
from gambit.money import billing
from gambit.web.agency_routes import AgencyPages
from gambit.web.brand_pages import link_base
from gambit.web.capture_routes import Limits

ENDPOINTS = ("agency_billing", "agency_invoice", "agency_money")
PUBLIC_ENDPOINTS = ("pay_invoice", "pay_retainer", "hook_stripe")


def lines_from_form(f: Any) -> list[dict[str, Any]]:
    out = []
    for i in range(1, 21):
        text = f.get(f"desc_{i}", "").strip()
        if text:
            out.append({"description": text, "quantity": f.get(f"qty_{i}", "1") or "1", "unit": f.get(f"unit_{i}", "0")})
    return out


def register_money_pages(app: Any, *, pages: AgencyPages, money: Callable[[], dict[str, Any] | None]) -> None:
    def m() -> dict[str, Any]:
        found = money()
        if found is None:
            abort(404)
        return found

    # every press of Pay asks Stripe for a checkout: at most 10 per visitor and 20 per invoice or retainer in 10 minutes
    per_visitor, per_link = Limits(10, 600), Limits(20, 600)

    def too_many(token: str) -> bool:
        return not (per_visitor.allow(f"ip:{request.remote_addr}") and per_link.allow(f"link:{token}"))

    @app.context_processor
    def money_nav() -> dict[str, Any]:
        return {"money_on": money() is not None}

    def base(agency_id: int | None = None) -> str:
        return link_base(agency_id)   # 2026-11-24 (white label): the agency's own domain when connected; never an unknown Host

    # ------------------------------------------------------------------ members
    @app.route("/agency/c/<int:client_id>/billing", methods=["GET", "POST"], endpoint="agency_billing")
    @pages.guarded
    def agency_billing(client_id: int) -> Any:
        crm = m()["crm"]
        actor, agency_id, _row, _rows = pages.context()
        found = billing.client_billing(crm, actor, agency_id, client_id)
        problem = None
        if request.method == "POST" and request.form.get("op") == "invoice_send":   # 3d (spec 8.9): Send now
            f = request.form
            problem = send_now_problem(f)
            if problem is None:
                try:
                    inv = billing.create_invoice(crm, actor, agency_id, client_id, title=f.get("title", ""),
                                                 to_email=f.get("to_email", ""), due_date=f.get("due_date", ""),
                                                 lines=lines_from_form(f))
                except Invalid as refused:
                    problem = str(refused)
                else:
                    return redirect(url_for("agency_invoice", client_id=client_id, invoice_id=inv, confirm="send"))
        elif request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "invoice":
                inv = billing.create_invoice(crm, actor, agency_id, client_id, title=f.get("title", ""),
                                             to_email=f.get("to_email", ""), due_date=f.get("due_date", ""),
                                             lines=lines_from_form(f))
                return redirect(url_for("agency_invoice", client_id=client_id, invoice_id=inv))
            if op == "retainer":
                billing.create_retainer(crm, actor, agency_id, client_id, name=f.get("name", ""), monthly=f.get("monthly", ""))
                pages.notice("Retainer made. Send the client its link to start paying monthly.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_billing", client_id=client_id))
        for r in found["retainers"]:
            r["link"] = base(agency_id) + url_for("pay_retainer", token=r["pay_token"])
        typed = request.form if problem else {}   # spec 10: a refusal keeps what was typed
        return pages.client_page("billing.html", client_id, found=found, problem=problem, typed=typed)

    def send_now_problem(f: Any) -> str | None:
        """3d: Send now needs an address and a total above $0 before anything is made."""
        if not (f.get("to_email") or "").strip():
            return "Add the email to send it to."
        if any((f.get(f"unit_{i}") or "").strip() and not (f.get(f"desc_{i}") or "").strip() for i in range(1, 21)):
            return "Add what each line is for."   # 3d review M4: a price with no words was dropped silently
        try:
            total = sum(quantity * unit for _text, quantity, unit in billing._clean_lines(lines_from_form(f)))
        except Invalid as refused:
            return str(refused)
        return None if total > 0 else "Add an amount."

    @app.route("/agency/c/<int:client_id>/billing/invoices/<int:invoice_id>", methods=["GET", "POST"],
               endpoint="agency_invoice")
    @pages.guarded
    def agency_invoice(client_id: int, invoice_id: int) -> Any:
        crm = m()["crm"]
        actor, agency_id, _row, _rows = pages.context()
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "save":
                billing.set_lines(crm, actor, agency_id, client_id, invoice_id, lines=lines_from_form(f),
                                  title=f.get("title", ""), to_email=f.get("to_email", ""), due_date=f.get("due_date", ""))
                pages.notice("Saved.")
            elif op == "usage":
                added = billing.add_usage_lines(crm, actor, agency_id, client_id, invoice_id, month=f.get("month", ""))
                pages.notice(f"Added {added} usage lines." if added else "No usage that month.")
            elif op == "send":
                to = billing.send_invoice(crm, actor, agency_id, client_id, invoice_id, url=lambda path: base(agency_id) + path)
                pages.notice(f"Sent to {to}.")
            elif op == "paid":
                billing.mark_paid(crm, actor, agency_id, client_id, invoice_id, how=f.get("how", "check"))
                pages.notice("Marked as paid.")
            elif op == "void":
                billing.void_invoice(crm, actor, agency_id, client_id, invoice_id)
                pages.notice("Voided.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_invoice", client_id=client_id, invoice_id=invoice_id))
        inv = billing.get_invoice(crm, actor, agency_id, client_id, invoice_id)   # 404 first (3d review I1)
        if request.args.get("notice") == "draft":   # 3d: "Not now" sets the notice once, and only for a draft
            if inv["status"] == "draft":
                pages.notice("Saved as a draft. Send it when you are ready.")
            return redirect(url_for("agency_invoice", client_id=client_id, invoice_id=invoice_id))
        ask = (request.args.get("confirm") == "send" and inv["status"] in ("draft", "sent") and bool(inv["to_email"])
               and inv["total_cents"] > 0)
        return pages.client_page("invoice.html", client_id, inv=inv, ask=ask, pay_link=base(agency_id) + url_for("pay_invoice",
                                                                                               token=inv["pay_token"]))

    @app.get("/agency/money", endpoint="agency_money")
    @pages.guarded
    def agency_money() -> Any:
        actor, agency_id, _row, _rows = pages.context()
        return pages.render("money.html", over=billing.overview(m()["crm"], actor, agency_id))

    # ------------------------------------------------------------------ public
    def public_page(template: str, **values: Any) -> Any:
        response = make_response(render_template(f"capture/{template}", **values))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/pay/<token>", methods=["GET", "POST"], endpoint="pay_invoice")
    def pay_invoice(token: str) -> Any:
        found = m()
        inv = billing.invoice_for_token(found["crm"], token)
        if inv is None:
            abort(404)
        problem = ""
        if request.method == "POST" and too_many(token):
            response = public_page("pay.html", client=None, inv=inv, problem="Too many tries. Wait a few minutes, then "
                                   "press Pay again.", paid_now=False)
            return response, 429
        if request.method == "POST":
            try:
                return redirect(billing.start_checkout(found["crm"], found["sealer"], found["stripe"], token,
                                                       base=base(inv["agency_id"])),
                                code=303)
            except NotFound:
                abort(404)
            except Invalid as error:
                problem = str(error)
        return public_page("pay.html", client=None, inv=inv, problem=problem, paid_now=request.args.get("paid") == "1")

    @app.route("/pay/r/<token>", methods=["GET", "POST"], endpoint="pay_retainer")
    def pay_retainer(token: str) -> Any:
        found = m()
        ret = billing.retainer_for_token(found["crm"], token)
        if ret is None:
            abort(404)
        problem = ""
        if request.method == "POST" and too_many(token):
            response = public_page("pay_retainer.html", client=None, ret=ret, problem="Too many tries. Wait a few "
                                   "minutes, then try again.", paid_now=False)
            return response, 429
        if request.method == "POST":
            try:
                return redirect(billing.start_retainer_checkout(found["crm"], found["sealer"], found["stripe"], token,
                                                                base=base(ret["agency_id"])), code=303)
            except NotFound:
                abort(404)
            except Invalid as error:
                problem = str(error)
        return public_page("pay_retainer.html", client=None, ret=ret, problem=problem,
                           paid_now=request.args.get("paid") == "1")

    @app.post("/hooks/stripe/<int:agency_id>", endpoint="hook_stripe")
    def hook_stripe(agency_id: int) -> Any:
        found = m()
        payload = request.get_data()
        if len(payload) > 1_000_000:
            abort(413)
        outcome = billing.handle_webhook(found["crm"], found["sealer"], found["stripe"], agency_id, payload,
                                         request.headers.get("Stripe-Signature", ""), link=base)
        if outcome == "refused":
            abort(400)
        response = make_response("", 200)
        response.headers["Cache-Control"] = "no-store"
        return response

"""The Outreach tab (2026-11-21): find prospects from public sources, review each draft (accept, edit, reject, approve a
held prospect), and send only the accepted ones from the user's own Gmail (or the test outbox in demo mode).

Every route is private and owner scoped (another owner's run or draft is a plain 404), POSTs need CSRF and the same
origin, pages are ``no-store``. Network and paid calls start only from a press: Run, Approve, Send, Connect Gmail. The
public unsubscribe page ``/u/<token>`` is the one exception to sign in: the signed token is its authority, and its POST
needs no CSRF because mail providers send the one click ``List-Unsubscribe-Post`` request themselves."""

from __future__ import annotations

import logging
import secrets
import time
import urllib.parse
from collections.abc import Callable
from typing import Any

from flask import abort, g, make_response, redirect, render_template, request, session, url_for

from gambit.outreach import runs
from gambit.outreach.buyers import BUYER_KINDS, MAX_COUNT, RunInputs
from gambit.outreach.checks import copy_problems
from gambit.outreach.config import OutreachConfig
from gambit.outreach.drafting import build_packet
from gambit.outreach.optout import make_token, read_token
from gambit.outreach.render import render
from gambit.outreach.sending import adapter_for, resolve_uncertain, send_accepted
from gambit.outreach.store import OutreachStore, RunActive
from gambit.outreach.textrules import has_dash

log = logging.getLogger(__name__)
STATE_SECONDS = 600
MAX_FACTS = 6
ENDPOINTS = ("work_outreach", "work_outreach_sender", "work_outreach_run_start", "work_outreach_run", "work_outreach_accept",
             "work_outreach_edit", "work_outreach_reject", "work_outreach_approve", "work_outreach_send", "work_outreach_resolve",
             "work_outreach_gmail_connect", "work_outreach_gmail_callback", "work_outreach_gmail_disconnect")
PUBLIC_ENDPOINTS = ("outreach_unsubscribe",)


def register_outreach_routes(app: Any, *, auth_on: Callable[[], bool], ensure_csrf: Callable[[], str],
                             check_csrf: Callable[[], None], require_same_origin: Callable[[], None],
                             store: Callable[[], OutreachStore], config: OutreachConfig, deps_for: Callable[[str], runs.RunDeps],
                             runner: Callable[..., Any], calendars: Callable[[], Any], public_url: Callable[[], str | None],
                             secret: Callable[[], str], onboarding: Callable[[str], dict[str, Any]]) -> None:

    def page_response(html: str) -> Any:
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        return response

    def guard() -> str:
        if not auth_on():
            abort(404)
        return g.user.id

    def post_guard() -> str:
        owner = guard()
        require_same_origin()
        check_csrf()
        return owner

    def flash(message: str) -> None:
        session["outreach_notice"] = message

    def base_url() -> str:
        return (public_url() or request.url_root).rstrip("/")

    def unsubscribe_url(owner: str) -> Callable[[str], str]:
        root = base_url()
        return lambda address: f"{root}{url_for('outreach_unsubscribe', token=make_token(owner, address, secret()))}"

    def gmail_state(owner: str) -> dict[str, Any]:
        if config.demo:
            return {"mode": "demo"}
        cal = calendars()
        if cal is None or not cal.offered("gmail"):
            return {"mode": "live", "offered": False}
        return {"mode": "live", "offered": True, "connection": cal.store().connection(owner, "gmail")}

    def own_run(owner: str, run_id: int) -> dict[str, Any]:
        run = store().run(owner, run_id)
        if run is None:
            abort(404)
        return run

    def own_draft(owner: str, draft_id: int) -> dict[str, Any]:
        draft = store().draft(owner, draft_id)
        if draft is None:
            abort(404)
        return draft

    # ------------------------------------------------------------------ the tab
    @app.get("/work/outreach", endpoint="work_outreach")
    def work_outreach() -> Any:
        owner = guard()
        ensure_csrf()
        sender = store().sender(owner)
        answers = onboarding(owner) if sender is None else {}
        suggested = str(answers.get("business_description") or "").strip()
        facts_text = "\n".join(f["text"] for f in sender["facts"]) if sender else suggested
        return page_response(render_template(
            "work_outreach.html", page="work", sender=sender, facts_text=facts_text, suggested=bool(suggested and not sender),
            gmail=gmail_state(owner), runs=store().runs(owner), kinds=BUYER_KINDS.values(), max_count=MAX_COUNT,
            notice=session.pop("outreach_notice", None), form=session.pop("outreach_form", None) or {}))

    @app.post("/work/outreach/sender", endpoint="work_outreach_sender")
    def work_outreach_sender() -> Any:
        owner = post_guard()
        f = request.form

        def field(name: str, limit: int = 200) -> str:
            return " ".join(str(f.get(name) or "").split())[:limit]

        lines = [" ".join(x.split())[:240] for x in str(f.get("facts") or "").splitlines() if x.strip()][:MAX_FACTS]
        alternatives = {}
        for key in ("business_name", "sender_name", "postal_address"):
            alt = field(f"{key}_alt")
            if alt and field(key):
                alternatives[field(key)] = alt
        store().save_sender(owner, business_name=field("business_name"), sender_name=field("sender_name"),
                            postal_address=field("postal_address", 300), reply_to=field("reply_to", 254),
                            facts=[{"id": f"S{i + 1}", "text": t, "approved": True} for i, t in enumerate(lines)],
                            alternatives=alternatives)
        flash("Sender details saved. Only the facts listed there are used in emails.")
        return redirect(url_for("work_outreach"))

    @app.post("/work/outreach/runs", endpoint="work_outreach_run_start")
    def work_outreach_run_start() -> Any:
        owner = post_guard()
        sender = store().sender(owner)
        if not sender or not sender.get("business_name") or not sender.get("facts"):
            flash("Add your sender details and at least one fact about your business first.")
            return redirect(url_for("work_outreach"))
        try:
            inputs = RunInputs.parse(request.form)
        except ValueError as error:
            flash(str(error))
            session["outreach_form"] = {k: str(request.form.get(k) or "")[:200] for k in
                                        ("service", "cities", "zips", "buyer_kind", "extra_words", "next_step", "count")}
            return redirect(url_for("work_outreach"))
        try:
            run_id = store().create_run(owner, inputs)
        except RunActive:
            flash("A run is already in progress. Wait for it to finish.")
            return redirect(url_for("work_outreach"))
        runner(owner, run_id, store(), deps_for(owner))
        return redirect(url_for("work_outreach_run", run_id=run_id))

    @app.get("/work/outreach/runs/<int:run_id>", endpoint="work_outreach_run")
    def work_outreach_run(run_id: int) -> Any:
        owner = guard()
        ensure_csrf()
        run = own_run(owner, run_id)
        inputs = RunInputs.from_dict(run["inputs"])
        sender = store().sender(owner) or {}
        link = unsubscribe_url(owner)
        drafts = store().drafts(owner, run_id)
        for d in drafts:
            d["rendered"] = render(sender, inputs, d, d["subject"], d["body"], unsubscribe_url=link(d["contact_email"] or ""))
        drafted = {d["prospect_id"] for d in drafts}
        others = [p for p in store().prospects(owner, run_id) if p["id"] not in drafted]
        return page_response(render_template(
            "work_outreach_run.html", page="work", run=run, inputs=inputs, drafts=drafts, others=others,
            kind_label=inputs.kind.label, gmail=gmail_state(owner), notice=session.pop("outreach_notice", None),
            accepted=sum(1 for d in drafts if d["status"] == "accepted")))

    # ------------------------------------------------------------------ review
    @app.post("/work/outreach/drafts/<int:draft_id>/accept", endpoint="work_outreach_accept")
    def work_outreach_accept(draft_id: int) -> Any:
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        if draft["status"] in ("proposed", "rejected") and not draft["problems"]:
            store().set_draft(owner, draft_id, status="accepted")
        elif draft["problems"]:
            flash("Fix the problems listed on this email (Edit), then it is accepted.")
        return redirect(url_for("work_outreach_run", run_id=draft["run_id"]) + f"#draft-{draft_id}")

    @app.post("/work/outreach/drafts/<int:draft_id>/reject", endpoint="work_outreach_reject")
    def work_outreach_reject(draft_id: int) -> Any:
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        if draft["status"] in ("proposed", "accepted", "held", "failed"):
            store().set_draft(owner, draft_id, status="rejected")
        return redirect(url_for("work_outreach_run", run_id=draft["run_id"]) + f"#draft-{draft_id}")

    @app.post("/work/outreach/drafts/<int:draft_id>/edit", endpoint="work_outreach_edit")
    def work_outreach_edit(draft_id: int) -> Any:
        """Save the user's edit and check it again: a passing edit is accepted; otherwise it is held with the problems."""
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        if draft["status"] in ("sent", "submitting", "uncertain"):
            abort(409)
        run = own_run(owner, draft["run_id"])
        inputs = RunInputs.from_dict(run["inputs"])
        sender = store().sender(owner) or {}
        subject = " ".join(str(request.form.get("subject") or "").split())[:120]
        body = str(request.form.get("body") or "").replace("\r\n", "\n").strip()[:2000]
        prospect = store().prospect(owner, draft["prospect_id"]) or {}
        edited = {"subject": subject, "body": body, "facts_used": draft["facts_used"]}
        problems = copy_problems(build_packet(sender, inputs, prospect), edited, sender, prospect)
        store().set_draft(owner, draft_id, status="held" if problems else "accepted", subject=subject, body=body,
                          problems=problems, edited=True)
        if problems:
            flash("Your edit was saved but not accepted. Fix the problems listed on the email.")
        return redirect(url_for("work_outreach_run", run_id=draft["run_id"]) + f"#draft-{draft_id}")

    @app.post("/work/outreach/prospects/<int:prospect_id>/approve", endpoint="work_outreach_approve")
    def work_outreach_approve(prospect_id: int) -> Any:
        """A held prospect with a published address (for example info@): the user approves writing to it, then it is drafted."""
        owner = post_guard()
        prospect = store().prospect(owner, prospect_id)
        if prospect is None:
            abort(404)
        run = own_run(owner, prospect["run_id"])
        if prospect["decision"] == "held" and prospect["contact_email"] and prospect["email_status"] == "published" \
                and not any(d["prospect_id"] == prospect_id for d in store().drafts(owner, run["id"])):
            store().set_prospect_decision(owner, prospect_id, "approved")
            deps = deps_for(owner)
            try:
                runs.make_draft(owner, run["id"], store().prospect(owner, prospect_id), store().sender(owner) or {},
                                RunInputs.from_dict(run["inputs"]), store=store(), deps=deps, meter=runs._Meter(owner, deps))
            except runs.BudgetStop as stop:
                flash(str(stop))
        return redirect(url_for("work_outreach_run", run_id=run["id"]) + "#drafts")

    # ------------------------------------------------------------------ send
    @app.post("/work/outreach/runs/<int:run_id>/send", endpoint="work_outreach_send")
    def work_outreach_send(run_id: int) -> Any:
        owner = post_guard()
        run = own_run(owner, run_id)
        if not config.demo:   # every live email carries an unsubscribe link: it must work and contain no dash
            base = public_url() or ""
            host = urllib.parse.urlsplit(base).hostname or ""
            if not base or host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost"):
                flash("Set GAMBIT_PUBLIC_URL to this server's public address first, so unsubscribe links work. Nothing was sent.")
                return redirect(url_for("work_outreach_run", run_id=run_id))
            if has_dash(base):
                flash("This server's public address contains a dash, and emails cannot contain dashes. Use an address "
                      "without one in GAMBIT_PUBLIC_URL. Nothing was sent.")
                return redirect(url_for("work_outreach_run", run_id=run_id))
        adapter = adapter_for(config, calendars(), owner)
        if adapter is None:
            flash("Connect your Gmail first. Nothing was sent.")
            return redirect(url_for("work_outreach_run", run_id=run_id))
        summary = send_accepted(owner, run_id, store=store(), adapter=adapter, sender=store().sender(owner),
                                inputs=RunInputs.from_dict(run["inputs"]), unsubscribe_url=unsubscribe_url(owner))
        verb = "Saved {n} to the test outbox" if config.demo else "Sent {n} from {account}"
        parts = [verb.format(n=summary.sent, account=getattr(adapter, "from_addr", "your Gmail")) + "."]
        if summary.held:
            parts.append(f"{summary.held} held for a problem shown on the email.")
        if summary.uncertain:
            parts.append(f"{summary.uncertain} may not have gone out; check your Sent folder and answer on the email.")
        if summary.failed:
            parts.append(f"{summary.failed} refused by Gmail; nothing was sent for those.")
        flash(" ".join(parts))
        return redirect(url_for("work_outreach_run", run_id=run_id))

    @app.post("/work/outreach/drafts/<int:draft_id>/resolve", endpoint="work_outreach_resolve")
    def work_outreach_resolve(draft_id: int) -> Any:
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        resolve_uncertain(owner, draft_id, str(request.form.get("outcome") or ""), store=store())
        return redirect(url_for("work_outreach_run", run_id=draft["run_id"]) + f"#draft-{draft_id}")

    # ------------------------------------------------------------------ Gmail
    def gmail_redirect_uri() -> str:
        path = url_for("work_outreach_gmail_callback")
        base = public_url()
        return base + path if base else url_for("work_outreach_gmail_callback", _external=True)

    @app.post("/work/outreach/gmail/connect", endpoint="work_outreach_gmail_connect")
    def work_outreach_gmail_connect() -> Any:
        owner = post_guard()
        cal = calendars()
        if config.demo or cal is None or not cal.offered("gmail"):
            abort(404)
        state = secrets.token_urlsafe(24)
        url, verifier = cal.start("gmail", gmail_redirect_uri(), state)
        session["gmail_oauth"] = {"state": state, "verifier": verifier, "owner": owner, "at": int(time.time())}
        return redirect(url)

    @app.get("/work/outreach/gmail/callback", endpoint="work_outreach_gmail_callback")
    def work_outreach_gmail_callback() -> Any:
        from gambit.integrations.http import ProviderError
        owner = guard()
        cal = calendars()
        if config.demo or cal is None or not cal.offered("gmail"):
            abort(404)
        pending = session.pop("gmail_oauth", None)
        ok = (isinstance(pending, dict) and pending.get("owner") == owner
              and int(time.time()) - int(pending.get("at") or 0) <= STATE_SECONDS
              and secrets.compare_digest(str(pending.get("state") or ""), str(request.args.get("state") or "")))
        if not ok or request.args.get("error") or not request.args.get("code"):
            flash("Gmail was not connected. Nothing was saved.")
            return redirect(url_for("work_outreach"))
        try:
            tokens = cal.finish(owner, "gmail", str(request.args.get("code"))[:2000], gmail_redirect_uri(), pending["verifier"])
        except ProviderError as error:
            log.info("Connecting Gmail failed (code=%s)", error.code)
            flash("Gmail was not connected" + (": you did not allow sending." if error.code == "denied" else ". Try again."))
            return redirect(url_for("work_outreach"))
        flash("Gmail connected" + (f" as {tokens.account}" if tokens.account else "") + ". Emails you accept are sent from it.")
        return redirect(url_for("work_outreach"))

    @app.post("/work/outreach/gmail/disconnect", endpoint="work_outreach_gmail_disconnect")
    def work_outreach_gmail_disconnect() -> Any:
        owner = post_guard()
        cal = calendars()
        if cal is not None and cal.offered("gmail"):
            cal.disconnect(owner, "gmail")
        flash("Gmail disconnected. Solwise can no longer send from it.")
        return redirect(url_for("work_outreach"))

    # ------------------------------------------------------------------ public unsubscribe
    @app.route("/u/<token>", methods=["GET", "POST"], endpoint="outreach_unsubscribe")
    def outreach_unsubscribe(token: str) -> Any:
        found = read_token(token[:400], secret())
        if found is None:
            abort(404)
        owner, address = found
        if request.method == "POST":
            store().suppress(owner, address, "unsubscribe")
            return page_response(render_template("outreach_unsubscribe.html", page="", done=True))
        return page_response(render_template("outreach_unsubscribe.html", page="", done=False, token=token))

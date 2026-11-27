"""Workspace routes (2026-10-20): Chat, Plans (with tasks and the saved ideas) and Calendar, under ``/work``.

Every route is a private endpoint (``PRIVATE_ENDPOINTS``): with accounts on, a signed-out request is sent to sign in before the
route runs. Every read and write passes the signed-in owner's id to the store, which filters by it, so another account's id
is the same "not found" as a missing one. POSTs need CSRF and the same origin. The assistant reads only this owner's reports,
chosen here (``load_owner_data``), and only when the conversation includes them. A proposal from the assistant is saved only
through ``actions.execute`` with a request key derived from its message, so a repeated click or request never makes a second
copy. Responses are ``no-store``. JSON for the page script, plain redirects for forms without JavaScript."""

from __future__ import annotations

import json
import logging
import re
import secrets
from collections.abc import Callable, Mapping
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from flask import abort, g, jsonify, make_response, redirect, render_template, request, url_for
from werkzeug.exceptions import NotFound

from gambit.insights import chat
from gambit.insights.owner_overview import pl_period_text
from gambit.insights.patterns import notable_patterns
from gambit.insights.sales_overview import build_overview
from gambit.research import groq
from gambit.web import owner_text
from gambit.web.areas_page import load_owner_data
from gambit.web.chat_limits import ChatRateLimit
from gambit.web.owner_refs import saved_owner_refs
from gambit.web.work_map import build_map
from gambit.web.plans_board import build_board, workflow
from gambit.web.plan_builder import ENDPOINTS as BUILDER_ENDPOINTS, headlines, money, payback_phrase, payback_text, register_plan_builder_routes, roi_text
from gambit.web.sales_flow import upload_currency
from gambit.workspace import actions, advisor, dates
from gambit.workspace.markdown import render as render_markdown
from gambit.workspace.store import IDEA_STATUSES, PLAN_STATUSES, TASK_STATUSES, LimitReached, PlanCapReached, WorkspaceStore, cap_message

log = logging.getLogger(__name__)
_ID = re.compile(r"[A-Za-z0-9_-]{6,40}")
_KEY = re.compile(r"[A-Za-z0-9_-]{16,64}")
DAILY_ENV = "GAMBIT_WORKSPACE_USER_DAILY_MESSAGES"
DEFAULT_DAILY = 40
STARTERS = ("Help me think through an idea.", "Plan my business priorities this week.",
            "Help me turn this finding into an action plan.", "Challenge my growth strategy.")
KIND_LABELS = {"answer": "", "fact": "From your figures", "calculation": "Calculated by Solwise", "assumption": "Assumption",
               "suggestion": "Suggestion", "question": "Question for you", "caution": "Keep in mind"}
TASK_STATUS_WORDS = {"todo": "To do", "in_progress": "In progress", "done": "Done"}
ENDPOINTS = ("work_home", "work_chat", "work_conversation", "work_send", "work_retry", "work_rename", "work_archive",
             "work_conversation_delete", "work_context", "work_proposal_save", "work_save_idea_from", "work_settings",
             "work_plans", "work_plan", "work_plan_new", "work_plan_edit", "work_plan_delete", "work_plan_tasks",
             "work_task_new", "work_task_edit", "work_task_status", "work_task_delete", "work_task_schedule", "work_task_steps",
             "work_ideas", "work_idea", "work_idea_new", "work_idea_edit", "work_idea_delete", "work_idea_develop",
             "work_calendar", "work_event", "work_event_new", "work_event_edit", "work_event_delete", *BUILDER_ENDPOINTS)


def daily_from_env(environ: Mapping[str, str] | None) -> int:
    text = str((environ or {}).get(DAILY_ENV, "") or "").strip()
    return int(text) if text.isdigit() and 1 <= int(text) <= 9999 else DEFAULT_DAILY


def register_workspace_routes(app: Any, *, auth_on: Callable[[], bool], disabled_page: Callable[[], Any],
                              ensure_csrf: Callable[[], str], check_csrf: Callable[[], None],
                              require_same_origin: Callable[[], None], store: Callable[[], WorkspaceStore],
                              books: Callable[[], Any], sales_store: Callable[[], Any], ledger: Callable[[], Any],
                              client_factory: Callable[[], Any], environ: Callable[[], Any], pricing: Any, limits: Any,
                              limiter: Callable[[], ChatRateLimit], calendars: Callable[[], Any] = lambda: None,
                              other_reports: Callable[[str], int] = lambda owner: 0) -> None:

    # ---------------------------------------------------------------- helpers

    def wants_json() -> bool:
        return "application/json" in request.headers.get("Accept", "")

    def no_store(response: Any) -> Any:
        response.headers["Cache-Control"] = "no-store"
        return response

    def page(template: str, status: int = 200, **context: Any) -> Any:
        ensure_csrf()
        owner = g.user.id
        settings = store().settings(owner)
        tz = settings["timezone"] or dates.DEFAULT_TZ
        html = render_template(template, page="work", tz=tz, tz_set=bool(settings["timezone"]), form_key=new_key,
                               today=dates.today_in(tz), ai_on=ai_available(), task_words=TASK_STATUS_WORDS, **context)
        return no_store(make_response(html, status))

    def new_key() -> str:
        return "form-" + secrets.token_urlsafe(18)

    def form_key(raw: object) -> str | None:
        text = str(raw or "")
        return text if text.startswith("form-") and _KEY.fullmatch(text[5:]) else None

    def check_id(value: str) -> str:
        if not _ID.fullmatch(value or ""):
            abort(404)
        return value

    def post_guard() -> None:
        require_same_origin()
        check_csrf()

    def owner_tz() -> str:
        return store().settings(g.user.id)["timezone"] or dates.DEFAULT_TZ

    def ai_available() -> bool:
        return bool(groq.api_key_from(environ()))

    def back(default: str) -> Any:
        target = str(request.form.get("next") or "")
        return redirect(target if target.startswith("/work/") and "//" not in target else default)

    def error_or_back(errors: dict[str, str], default: str) -> Any:
        if wants_json():
            return no_store(make_response(jsonify({"ok": False, "errors": errors}), 400))
        from flask import session
        session["work_notice"] = "Not saved: " + " ".join(errors.values())
        return back(default)

    def notice() -> str | None:
        from flask import session
        return session.pop("work_notice", None)

    def flash(text: str) -> None:
        from flask import session
        session["work_notice"] = text

    # ---------------------------------------------------------------- the assistant's context (this owner's only)

    def build_context(owner: str, conversation: Mapping[str, Any]) -> advisor.Context:
        tz = owner_tz()
        today = dates.today_in(tz)
        report = patterns = sales = refs = None
        business = None
        sources: list[dict[str, str]] = []
        if conversation.get("use_reports", True):
            try:
                data = load_owner_data(owner, "", "", books=books, sales_store=sales_store)
            except NotFound:
                data = None
            if data is not None:
                if data.report is not None and data.summary is not None:
                    report = data.report
                    patterns = notable_patterns(report)
                    refs = saved_owner_refs(report, books().line_sources(owner, data.summary.report_id))
                    label = (data.summary.business_label or "").strip()
                    business = label if label and label.casefold() != "unnamed business" else None
                    span = pl_period_text(report)
                    sources.append({"kind": "pl", "id": data.summary.report_id, "label": "Profit and loss" + (f", {span}" if span else ""),
                                    "url": url_for("financial_report", report_id=data.summary.report_id)})
                if data.upload is not None:
                    sales = chat.SalesContext(build_overview(data.upload, data.lines), upload_currency(data.upload),
                                              data.upload.date_from, data.upload.date_to)
                    sources.append({"kind": "sales", "id": data.upload.upload_id,
                                    "label": f"Sales, {data.upload.date_from.strftime('%b %Y')} to {data.upload.date_to.strftime('%b %Y')}",
                                    "url": url_for("sales_overview", sales_id=data.upload.upload_id)})
        items: list[str] = []
        if conversation.get("use_items", True):
            s = store()
            heads = headlines(s, owner)
            for p in s.plans(owner, statuses=("draft", "active"))[:5]:
                head = heads.get(p["id"])
                numbers = ""
                if head is not None:   # the Plan Builder's own calculation (Likely view), labelled as the owner's plan, not a fact
                    numbers = (f"; owner's Plan Builder estimate over {head['horizon']} months: net gain {money(head['net'], head['currency'])}, "
                               f"{payback_phrase(head['payback'], head['horizon'])}, ROI {roi_text(head['roi'])}, "
                               f"cash needed {money(head['cash_needed'], head['currency'])}")
                items.append(f"Plan ({p['status']}): {p['title']}" + (f", target {p['target_date']}" if p["target_date"] else "") + numbers)
            for t in [t for t in s.tasks(owner) if t["status"] != "done"][:8]:
                items.append(f"Task ({TASK_STATUS_WORDS[t['status']]}): {t['title']}" + (f", due {t['due_date']}" if t["due_date"] else ""))
            for e in s.events(owner, today.isoformat(), (today + timedelta(days=14)).isoformat())[:6]:
                items.append(f"Calendar: {e['title']} on {e['date']}" + (f" at {e['start_time']}" if e["start_time"] else ""))
            busy = external_by_day(owner, tz, today, today + timedelta(days=14))
            blocks = [(day, e) for day in sorted(busy) for e in busy[day]][:10]
            for day, e in blocks:   # times only: the titles of the owner's other calendars are never sent to the AI
                name = "Google Calendar" if e["provider"] == "google" else "Calendly"
                items.append(f"Busy ({name}): {day}" + (" all day" if e["all_day"] else f" {e['shown'].start}" + (f"-{e['shown'].end}" if e["shown"].end else "")))
            cal = calendars()
            if cal is not None and cal.offered("calendly"):
                for link in cal.store().links(owner)[:6]:
                    items.append(f"Calendly booking link the owner can share: {link['name']}" + (f" ({link['minutes']} min)" if link["minutes"] else ""))
        return advisor.Context(today=today, timezone=tz, business=business, report=report, patterns=patterns or (), sales=sales,
                               line_refs=refs, sources=tuple(sources), items=tuple(items))

    def context_summary(owner: str, conversation: Mapping[str, Any] | None) -> dict[str, Any]:
        """What the context control shows: the business and reports the assistant would read, and whether it is on."""
        reports = books().list_reports(owner)
        uploads = sales_store().list_uploads(owner)
        newest = reports[-1] if reports else None
        label = (newest.business_label or "").strip() if newest else ""
        span = ""
        if newest is not None:
            try:
                span = pl_period_text(books().get_report(owner, newest.report_id))
            except Exception as exc:   # the label falls back to the saved date
                log.warning("Workspace: a report period could not be read (%s)", type(exc).__name__)
        read = (["Profit and loss, " + (span or "saved " + newest.created_at[:10])] if newest else [])             + ([f"Sales, {uploads[0].date_from.strftime('%b %Y')} to {uploads[0].date_to.strftime('%b %Y')}"] if uploads else [])
        # 2026-10-24: the assistant reads the newest profit and loss and the newest sales file only; say how many saved
        # reports that leaves out (older versions, balance sheets, cash flow, aging, stock), so "2 reports" is not a mystery
        saved = len(reports) + len(uploads) + other_reports(owner)
        return {"business": label if label and label.casefold() != "unnamed business" else "",
                "has_reports": bool(reports or uploads),
                "reports": read, "saved": saved, "left_out": max(0, saved - len(read)),
                "use_reports": bool(conversation["use_reports"]) if conversation else True,
                "use_items": bool(conversation["use_items"]) if conversation else True}

    def ai_client() -> Any | None:
        api_key = groq.api_key_from(environ())
        if not api_key:
            return None
        factory = client_factory()
        return factory(api_key) if factory is not None else groq.GroqClient(api_key)

    # ---------------------------------------------------------------- messages as the page shows them

    def view_message(m: Mapping[str, Any], saved_from: Mapping[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
        if m["role"] == "owner":
            return {"id": m["id"], "role": "owner", "text": m["body"], "created_at": m["created_at"]}
        try:
            body = json.loads(m["body"])
        except ValueError:
            body = {"state": "failed", "message": advisor.MESSAGES["failed"]}
        report_ids = {r.report_id for r in books().list_reports(g.user.id)}
        upload_ids = {u.upload_id for u in sales_store().list_uploads(g.user.id)}
        sources = []
        for s in body.get("sources") or []:   # a source deleted since is said so, never linked
            alive = (s.get("kind") == "pl" and s.get("id") in report_ids) or (s.get("kind") == "sales" and s.get("id") in upload_ids)
            sources.append({**s, "deleted": not alive})
        blocks = [{"kind": b.get("kind", "answer"), "label": KIND_LABELS.get(b.get("kind", "answer"), ""),
                   "html": render_markdown(b.get("text", "")), "uses": b.get("uses", [])} for b in body.get("blocks") or []]
        return {"id": m["id"], "role": "assistant", "state": m["state"], "reply_to": m["reply_to"], "blocks": blocks, "figures": body.get("figures") or [],
                "sources": sources, "removed": body.get("removed", 0), "message": body.get("message", ""),
                "proposal": body.get("proposal"), "saved": saved_from or {}, "has_suggestion": any(b["kind"] == "suggestion" for b in blocks)}

    def conversation_view(owner: str, cid: str) -> list[dict[str, Any]]:
        out = []
        for m in store().messages(owner, cid):
            saved = store().items_from_message(owner, m["id"]) if m["role"] == "assistant" else None
            out.append(view_message(m, saved))
        return out

    def message_html(owner: str, mids: list[str]) -> str:
        views, cid = [], ""
        for mid in mids:
            m = store().message(owner, mid)
            if m is not None:
                cid = m["conversation_id"]
                views.append(view_message(m, store().items_from_message(owner, mid) if m["role"] == "assistant" else None))
        return render_template("_work_messages.html", messages=views, conversation_id=cid, tz=owner_tz(), form_key=new_key)

    def run_reply(owner: str, conversation: Mapping[str, Any], owner_message: Mapping[str, Any]) -> Mapping[str, Any]:
        """Ask the assistant about one saved owner message and save its reply (or the failure) next to it."""
        ctx = build_context(owner, conversation)
        history = advisor.history_from(store().messages(owner, conversation["id"]), owner_message["seq"])
        limit = limiter()
        limited = limit.check(owner)
        if limited is not None:
            reply = advisor.Reply("limit", message=advisor.MESSAGES["limit"])
        elif not limit.try_begin(owner):
            reply = advisor.Reply("busy", message="The assistant is still working on your last message. Wait for it, then try again.")
        else:
            try:
                reply = advisor.ask(question=owner_message["body"], history=history, ctx=ctx, owner_id=owner, client=ai_client(),
                                    ledger=ledger(), pricing=pricing, limits=limits, use_items=bool(conversation.get("use_items", True)))
            except Exception as exc:   # the owner's message is already saved; the reply says what to do
                log.error("Workspace reply failed (%s)", type(exc).__name__)
                reply = advisor.Reply("failed", message=advisor.MESSAGES["failed"])
            finally:
                limit.end(owner)
            if reply.reserved:
                limit.record(owner)
        saved = store().save_reply(owner, owner_message["id"], reply.to_dict(), "answered" if reply.state == "answered" else "failed")
        proposal = reply.proposal
        if reply.state == "answered" and proposal and proposal.get("direct"):   # the owner asked for exactly this: done now
            try:
                execute_proposal(owner, saved, proposal["type"], proposal["fields"], conversation["id"])
            except (actions.Invalid, LimitReached, KeyError):
                pass   # left as a preview with its Save button
        return saved

    def execute_proposal(owner: str, message: Mapping[str, Any], kind: str, data: Mapping[str, Any], cid: str,
                         plan_id: str | None = None) -> actions.Saved:
        body = json.loads(message["body"])
        links: dict[str, Any] = {"conversation_id": cid, "message_id": message["id"] if kind == "idea" else None, "plan_id": plan_id}
        cited = [s for s in body.get("sources") or [] if s.get("kind") == "pl"]
        if kind == "plan" and cited and body.get("figures"):
            first = body["figures"][0]
            links.update(source_kind="pl", source_id=cited[0]["id"],
                         source_label=f"{first.get('label', '')} ({first.get('period', '')}): {first.get('value', '')}")
        return actions.execute(store(), owner, kind, data, request_key=f"proposal:{message['id']}:{kind}", default_tz=owner_tz(),
                               links=links)

    # ---------------------------------------------------------------- chat

    @app.get("/work", endpoint="work_home")
    def work_home() -> Any:
        """The Workspace's first tab: a map of the owner's business (``web/work_map.py``). Reading only."""
        if not auth_on():
            return disabled_page()
        owner = g.user.id
        view = build_map(owner, store=store(), books=books, sales_store=sales_store, today=dates.today_in(owner_tz()),
                         heads=headlines(store(), owner))
        return page("work_map.html", map=view, notice=notice())

    @app.get("/work/chat", endpoint="work_chat")
    def work_chat() -> Any:
        if not auth_on():
            return disabled_page()
        owner = g.user.id
        prefill = str(request.args.get("ask", ""))[:500].strip()   # 2026-10-24: a follow-up from the Overview (no scripts)
        report_id, finding =str(request.args.get("report", ""))[:40], str(request.args.get("finding", ""))[:12]
        if report_id and re.fullmatch(r"N\d{3}", finding) and _ID.fullmatch(report_id):
            report = books().get_report(owner, report_id)   # this owner's only; anything else is ignored
            pattern = next((p for p in notable_patterns(report) if p.id == finding), None) if report else None
            if pattern is not None:
                prefill = f"Help me turn this finding into an action plan: {owner_text.plain(chat.owner_words(report, pattern.text))}"
        task_arg = str(request.args.get("task", ""))[:40]
        if task_arg and _ID.fullmatch(task_arg):
            task = store().task(owner, task_arg)   # this owner's only
            if task is not None:
                prefill = f"Break this task into small, concrete steps I can check off, in order: \"{task['title']}\""
        plan_arg = str(request.args.get("plan", ""))[:40]
        if plan_arg and _ID.fullmatch(plan_arg):
            built = store().plan(owner, plan_arg)   # this owner's only
            if built is not None:
                prefill = (f"Pressure-test my plan \"{built['title']}\": what am I assuming that could be wrong, and what "
                           "should I check first?")
        return chat_page(owner, None, prefill=prefill)

    @app.get("/work/chat/<cid>", endpoint="work_conversation")
    def work_conversation(cid: str) -> Any:
        if not auth_on():
            return disabled_page()
        owner = g.user.id
        conversation = store().conversation(owner, check_id(cid))
        if conversation is None:
            abort(404)
        return chat_page(owner, conversation)

    def chat_page(owner: str, conversation: Mapping[str, Any] | None, prefill: str = "") -> Any:
        query = str(request.args.get("q", ""))[:80].strip()
        archived = request.args.get("archived") == "1"
        consented = store().settings(owner)["consent_version"] >= advisor.CONSENT_VERSION
        return page("work_chat.html", conversation=conversation,
                    conversations=store().conversations(owner, archived=archived, query=query), query=query, archived=archived,
                    messages=conversation_view(owner, conversation["id"]) if conversation else [], starters=STARTERS,
                    prefill=prefill, consented=consented, context=context_summary(owner, conversation),
                    idea_count=len(store().ideas(owner, status="exploring")), notice=notice(),
                    saved_here=_saved_in(owner, conversation["id"]) if conversation else {})

    def _saved_in(owner: str, cid: str) -> dict[str, list[dict[str, Any]]]:
        s = store()
        return {"ideas": [i for i in s.ideas(owner) if i["conversation_id"] == cid],
                "plans": [p for p in s.plans(owner) if p["conversation_id"] == cid]}

    @app.post("/work/chat/send", endpoint="work_send")
    def work_send() -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        text = actions.clean(request.form.get("text", ""), advisor.MAX_MESSAGE_CHARS + 1, lines=True)
        key = str(request.form.get("client_key", ""))[:64]
        key = key if _KEY.fullmatch(key) else None

        def refuse(state: str, message: str, status: int) -> Any:
            if wants_json():
                return no_store(make_response(jsonify({"ok": False, "state": state, "message": message}), status))
            flash(message)
            cid = request.form.get("conversation_id", "")
            return redirect(url_for("work_conversation", cid=cid) if _ID.fullmatch(cid or "") else url_for("work_chat"))

        if not text:
            return refuse("empty", "Type a message first.", 400)
        if len(text) > advisor.MAX_MESSAGE_CHARS:
            return refuse("too_long", f"Please keep a message to {advisor.MAX_MESSAGE_CHARS} characters.", 400)
        if not ai_available():
            return refuse("unavailable", advisor.MESSAGES["unavailable"], 503)
        settings = store().settings(owner)
        if settings["consent_version"] < advisor.CONSENT_VERSION:
            if request.form.get("consent") != "1":
                return refuse("consent_needed", "Agree to how the assistant uses your messages first. Your message is still in the box.", 403)
            store().set_settings(owner, consent_version=advisor.CONSENT_VERSION)
        cid = request.form.get("conversation_id", "")
        conversation = store().conversation(owner, cid) if _ID.fullmatch(cid or "") else None
        if cid and conversation is None:
            return refuse("not_found", "That conversation is no longer here.", 404)
        if key:   # the same send again (a retry after a dropped connection): the first message and its reply, nothing new
            existing = next((m for c in [conversation] if c for m in store().messages(owner, c["id"]) if m["request_key"] == key), None)
            if existing is None and conversation is None:
                for c in store().conversations(owner, limit=5):
                    existing = next((m for m in store().messages(owner, c["id"]) if m["request_key"] == key), None)
                    if existing:
                        conversation = c
                        break
            if existing is not None and conversation is not None:
                reply = store().reply_to(owner, existing["id"])
                if reply is None or reply["state"] == "failed":
                    reply = run_reply(owner, conversation, existing)
                return sent(owner, conversation, existing, reply)
        try:
            if conversation is None:
                title = actions.clean(text, 60) or "New conversation"
                conversation = store().create_conversation(owner, title if len(text) <= 60 else title.rsplit(" ", 1)[0] + "…")
                if request.form.get("use_reports") == "0":
                    store().update_conversation(owner, conversation["id"], use_reports=False)
                    conversation = store().conversation(owner, conversation["id"])
            message, created = store().add_owner_message(owner, conversation["id"], text, key)
        except LimitReached:
            return refuse("full", "This conversation (or your list of conversations) is full. Start a new one, or delete old ones.", 400)
        reply = store().reply_to(owner, message["id"])
        if created or reply is None:
            reply = run_reply(owner, conversation, message)
        return sent(owner, conversation, message, reply)

    def sent(owner: str, conversation: Mapping[str, Any], message: Mapping[str, Any], reply: Mapping[str, Any]) -> Any:
        url = url_for("work_conversation", cid=conversation["id"])
        if wants_json():
            return no_store(jsonify({"ok": True, "conversation_id": conversation["id"], "conversation_url": url,
                                     "title": conversation["title"], "state": reply["state"],
                                     "html": message_html(owner, [message["id"], reply["id"]])}))
        return redirect(url_for("work_conversation", cid=conversation["id"], at=f"m-{reply['id']}"))

    @app.post("/work/chat/<cid>/retry/<mid>", endpoint="work_retry")
    def work_retry(cid: str, mid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        conversation = store().conversation(owner, check_id(cid))
        message = store().message(owner, check_id(mid))
        if conversation is None or message is None or message["role"] != "owner" or message["conversation_id"] != cid:
            abort(404)
        reply = store().reply_to(owner, mid)
        if reply is None or reply["state"] == "failed":
            reply = run_reply(owner, conversation, message)
        return sent(owner, conversation, message, reply)

    @app.post("/work/chat/<cid>/rename", endpoint="work_rename")
    def work_rename(cid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        title = actions.clean(request.form.get("title"), 80)
        if not title or not store().update_conversation(g.user.id, check_id(cid), title=title):
            return error_or_back({"title": "Give the conversation a name."}, url_for("work_conversation", cid=cid))
        return back(url_for("work_conversation", cid=cid))

    @app.post("/work/chat/<cid>/archive", endpoint="work_archive")
    def work_archive(cid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        archived = request.form.get("archived", "1") == "1"
        if not store().update_conversation(g.user.id, check_id(cid), archived=archived):
            abort(404)
        flash("Conversation archived. Find it under Archived." if archived else "Conversation restored.")
        return redirect(url_for("work_chat") if archived else url_for("work_conversation", cid=cid))

    @app.post("/work/chat/<cid>/delete", endpoint="work_conversation_delete")
    def work_conversation_delete(cid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        if not store().delete_conversation(g.user.id, check_id(cid)):
            abort(404)
        flash("Conversation deleted. Ideas, plans and events you saved from it are kept.")
        return redirect(url_for("work_chat"))

    @app.post("/work/chat/<cid>/context", endpoint="work_context")
    def work_context(cid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        # each box sends a hidden "0" first and, when ticked, "1" after it: the last value is the owner's choice
        changes = {k: request.form.getlist(k)[-1] == "1" for k in ("use_reports", "use_items") if k in request.form}
        if not changes or not store().update_conversation(g.user.id, check_id(cid), **changes):
            abort(404)
        return back(url_for("work_conversation", cid=cid))

    @app.post("/work/messages/<mid>/save", endpoint="work_proposal_save")
    def work_proposal_save(mid: str) -> Any:
        """Save (or schedule) what an assistant message proposed, with the owner's edits. Idempotent per message and kind."""
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        message = store().message(owner, check_id(mid))
        if message is None or message["role"] != "assistant" or message["state"] != "answered":
            abort(404)
        body = json.loads(message["body"])
        proposal = body.get("proposal") or {}
        kind = request.form.get("kind", "")
        if kind not in ("idea", "plan", "tasks", "event") or (kind != "tasks" and kind != proposal.get("type")) \
                or (kind == "tasks" and proposal.get("type") not in ("tasks", "plan")):
            abort(400)
        form = request.form
        if kind == "tasks":
            titles = form.getlist("task_title")
            data = {"tasks": [{"title": t, "due_date": d, "minutes": m} for t, d, m in
                              zip(titles, form.getlist("task_due") + [""] * len(titles), form.getlist("task_minutes") + [""] * len(titles))
                              if actions.clean(t, 160)]}
            plan = store().items_from_message(owner, mid).get("plans", [None])[0]
            plan_id = plan["id"] if plan else None
        else:
            data = {k: form.get(k, "") for k in ("title", "description", "tags", "goal", "rationale", "steps", "target_date",
                                                  "date", "start_time", "end_time", "all_day", "notes")}
            plan_id = None
        url = url_for("work_conversation", cid=message["conversation_id"], at=f"m-{mid}")
        try:
            saved = execute_proposal(owner, message, kind, data, message["conversation_id"], plan_id=plan_id)
        except actions.Invalid as error:
            return error_or_back(error.errors, url)
        except LimitReached:
            return error_or_back({"limit": "You have as many of these as Solwise keeps. Delete some first."}, url)
        if wants_json():
            return no_store(jsonify({"ok": True, "created": saved.created, "html": message_html(owner, [mid])}))
        flash({"idea": "Idea saved.", "plan": "Plan saved.", "tasks": "Tasks created.", "event": "Added to your Solwise calendar."}[kind]
              if saved.created else "Already saved. Nothing was added twice.")
        return redirect(url)

    @app.post("/work/messages/<mid>/idea", endpoint="work_save_idea_from")
    def work_save_idea_from(mid: str) -> Any:
        """Save one assistant reply (its suggestions) as an idea: one click, editable afterwards."""
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        message = store().message(owner, check_id(mid))
        if message is None or message["role"] != "assistant" or message["state"] != "answered":
            abort(404)
        body = json.loads(message["body"])
        parts = [b["text"] for b in body.get("blocks") or [] if b.get("kind") in ("suggestion", "answer", "assumption")]
        asked = store().message(owner, message["reply_to"]) if message.get("reply_to") else None
        title = actions.clean(request.form.get("title") or (asked["body"] if asked else "Idea"), 120)
        saved = actions.execute(store(), owner, "idea", {"title": title, "description": "\n\n".join(parts)[:4000]},
                                request_key=f"proposal:{mid}:idea-from", default_tz=owner_tz(),
                                links={"conversation_id": message["conversation_id"], "message_id": mid})
        if wants_json():
            return no_store(jsonify({"ok": True, "created": saved.created, "url": url_for("work_idea", iid=saved.items[0]["id"])}))
        flash("Idea saved." if saved.created else "Already saved as an idea.")
        return redirect(url_for("work_conversation", cid=message["conversation_id"], at=f"m-{mid}"))

    @app.post("/work/settings", endpoint="work_settings")
    def work_settings() -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        tz = dates.valid_zone(request.form.get("timezone"))
        if tz is None:
            return error_or_back({"timezone": "Choose a timezone from the list."}, url_for("work_calendar"))
        store().set_settings(g.user.id, timezone=tz)
        if wants_json():
            return no_store(jsonify({"ok": True, "timezone": tz}))
        flash(f"Timezone set to {tz}.")
        return back(url_for("work_calendar"))

    # ---------------------------------------------------------------- plans, tasks, ideas

    def task_filter(tasks: list[dict[str, Any]], which: str, today: date) -> list[dict[str, Any]]:
        iso = today.isoformat()
        if which == "upcoming":
            return [t for t in tasks if t["status"] != "done" and (not t["due_date"] or t["due_date"] >= iso)]
        if which == "overdue":
            return [t for t in tasks if t["status"] != "done" and t["due_date"] and t["due_date"] < iso]
        if which == "completed":
            return [t for t in tasks if t["status"] == "done"]
        return tasks

    @app.get("/work/plans", endpoint="work_plans")
    def work_plans() -> Any:
        if not auth_on():
            return disabled_page()
        owner = g.user.id
        tab = request.args.get("tab", "plans")
        tab = tab if tab in ("plans", "tasks", "ideas") else "plans"
        which = request.args.get("filter", "upcoming")
        which = which if which in ("upcoming", "overdue", "completed", "all") else "upcoming"
        status = request.args.get("status", "")
        today = dates.today_in(owner_tz())
        all_tasks = store().tasks(owner)
        plans = store().plans(owner)
        heads = headlines(store(), owner)
        board = None
        if tab == "plans":   # the board, with the map's findings and ideas that could become plans
            view = build_map(owner, store=store(), books=books, sales_store=sales_store, today=today, heads=heads)
            sparks = [{"kind": b["id"], "label": n["label"], "url": n["url"] if b["id"] == "signals" else url_for("work_build_kits", idea=n["url"].rsplit("/", 1)[-1])}
                      for b in view["branches"] if b["id"] in ("signals", "ideas") for n in b["nodes"]]
            board = build_board(store(), owner, heads, today, sparks)
        return page("work_plans.html", tab=tab, which=which, plans=plans, plan_names={p["id"]: p["title"] for p in plans}, board=board,
                    heads=heads, money=money, payback_text=payback_text, payback_phrase=payback_phrase, roi_text=roi_text,
                    tasks=task_filter(all_tasks, which, today), counts={w: len(task_filter(all_tasks, w, today))
                                                                         for w in ("upcoming", "overdue", "completed", "all")},
                    plan_progress={p["id"]: (sum(1 for t in all_tasks if t["plan_id"] == p["id"] and t["status"] == "done"),
                                             sum(1 for t in all_tasks if t["plan_id"] == p["id"])) for p in plans},
                    ideas=store().ideas(owner, status=status if status in IDEA_STATUSES else None), idea_status=status,
                    idea_statuses=IDEA_STATUSES, plan_statuses=PLAN_STATUSES, task_statuses=TASK_STATUSES, notice=notice())

    @app.get("/work/ideas", endpoint="work_ideas")
    def work_ideas() -> Any:
        if not auth_on():
            return disabled_page()
        return redirect(url_for("work_plans", tab="ideas"))

    def plan_source(owner: str, plan: Mapping[str, Any]) -> dict[str, Any] | None:
        if plan["source_kind"] != "pl" or not plan["source_id"]:
            return None
        alive = any(r.report_id == plan["source_id"] for r in books().list_reports(owner))
        return {"label": plan["source_label"], "deleted": not alive,
                "url": url_for("financial_report", report_id=plan["source_id"]) if alive else ""}

    @app.get("/work/plans/<pid>", endpoint="work_plan")
    def work_plan(pid: str) -> Any:
        if not auth_on():
            return disabled_page()
        owner = g.user.id
        plan = store().plan(owner, check_id(pid))
        if plan is None:
            abort(404)
        idea = store().idea(owner, plan["idea_id"]) if plan["idea_id"] else None
        conversation = store().conversation(owner, plan["conversation_id"]) if plan["conversation_id"] else None
        tasks = store().tasks(owner, plan_id=pid)
        today = dates.today_in(owner_tz())
        sessions = [e for e in store().events(owner, (today - timedelta(days=60)).isoformat(), (today + timedelta(days=365)).isoformat())
                    if e["plan_id"] == pid or e["task_id"] in {t["id"] for t in tasks}]
        plans = store().plans(owner)
        return page("work_plan.html", plan=plan, idea=idea, conversation=conversation, tasks=tasks, sessions=sessions,
                    plans=plans, plan_names={p["id"]: p["title"] for p in plans},
                    source=plan_source(owner, plan), plan_statuses=PLAN_STATUSES, task_statuses=TASK_STATUSES,
                    flow=workflow(plan, headlines(store(), owner).get(pid), tasks),
                    head=headlines(store(), owner).get(pid), money=money, payback_text=payback_text, payback_phrase=payback_phrase, roi_text=roi_text,
                    editing=request.args.get("edit") == "1", notice=notice())

    @app.post("/work/plans/new", endpoint="work_plan_new")
    def work_plan_new() -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        key = form_key(request.form.get("request_key")) or "form-" + secrets.token_urlsafe(18)
        try:
            saved = actions.execute(store(), g.user.id, "plan", request.form, request_key=key, default_tz=owner_tz(),
                                    links={"idea_id": request.form.get("idea_id") or None})
        except actions.Invalid as error:
            return error_or_back(error.errors, url_for("work_plans"))
        except (LimitReached, KeyError) as error:
            return error_or_back({"plan": cap_message(error, "That plan could not be saved.")}, url_for("work_plans"))
        return redirect(url_for("work_plan", pid=saved.items[0]["id"]))

    @app.post("/work/plans/<pid>/edit", endpoint="work_plan_edit")
    def work_plan_edit(pid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        plan = store().plan(owner, check_id(pid))
        if plan is None:
            abort(404)
        try:
            if set(request.form) <= {"csrf", "status", "next"}:   # the quick status control
                fields = {"status": request.form.get("status", "")}
                if fields["status"] not in PLAN_STATUSES:
                    raise actions.Invalid({"status": "Choose draft, active, completed or archived."})
            else:
                fields = actions.plan_fields({**plan, **request.form.to_dict()})
        except actions.Invalid as error:
            return error_or_back(error.errors, url_for("work_plan", pid=pid))
        try:
            store().update_plan(owner, pid, **fields)
        except PlanCapReached as error:
            if wants_json():
                return no_store(jsonify({"ok": False, "error": cap_message(error, "")})), 409
            return error_or_back({"status": cap_message(error, "")}, url_for("work_plan", pid=pid))
        if wants_json():   # the Plans board moves a card without a page load
            return no_store(jsonify({"ok": True, "status": fields.get("status", plan["status"])}))
        flash("Plan saved.")
        return back(url_for("work_plan", pid=pid))

    @app.post("/work/plans/<pid>/delete", endpoint="work_plan_delete")
    def work_plan_delete(pid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        if not store().delete_plan(g.user.id, check_id(pid)):
            abort(404)
        flash("Plan deleted. Its tasks and calendar entries are kept, without the link.")
        return redirect(url_for("work_plans"))

    @app.post("/work/plans/<pid>/tasks", endpoint="work_plan_tasks")
    def work_plan_tasks(pid: str) -> Any:
        """One task per step of the plan. Repeating it adds nothing twice (each step has its own request key)."""
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        plan = store().plan(owner, check_id(pid))
        if plan is None:
            abort(404)
        if not plan["steps"]:
            return error_or_back({"steps": "Add steps to the plan first."}, url_for("work_plan", pid=pid))
        # one call, so each task keeps its step's position; each step has its own key ("plan:<id>:step:<n>")
        saved = actions.execute(store(), owner, "tasks", {"tasks": [{"title": step} for step in plan["steps"]]},
                                request_key=f"plan:{pid}:step", default_tz=owner_tz(), links={"plan_id": pid})
        made = saved.new
        flash(f"{made} task{'s' if made != 1 else ''} created." if made else "Every step already has a task. Nothing was added twice.")
        return redirect(url_for("work_plan", pid=pid))

    @app.post("/work/tasks/new", endpoint="work_task_new")
    def work_task_new() -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        key = form_key(request.form.get("request_key")) or "form-" + secrets.token_urlsafe(18)
        try:
            actions.execute(store(), g.user.id, "tasks", request.form, request_key=key, default_tz=owner_tz(),
                            links={"plan_id": request.form.get("plan_id") or None})
        except actions.Invalid as error:
            return error_or_back(error.errors, url_for("work_plans", tab="tasks"))
        except (LimitReached, KeyError):
            return error_or_back({"task": "That task could not be saved."}, url_for("work_plans", tab="tasks"))
        flash("Task added.")
        return back(url_for("work_plans", tab="tasks"))

    @app.post("/work/tasks/<tid>/edit", endpoint="work_task_edit")
    def work_task_edit(tid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        task = store().task(owner, check_id(tid))
        if task is None:
            abort(404)
        try:
            fields = actions.task_fields({**task, **request.form.to_dict()})
            plan_id = request.form.get("plan_id", task["plan_id"] or "") or None
            store().update_task(owner, tid, **fields, plan_id=plan_id)
        except actions.Invalid as error:
            return error_or_back(error.errors, url_for("work_plans", tab="tasks"))
        except KeyError:
            abort(404)
        flash("Task saved.")
        return back(url_for("work_plans", tab="tasks"))

    @app.post("/work/tasks/<tid>/status", endpoint="work_task_status")
    def work_task_status(tid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        status = request.form.get("status", "")
        if status not in TASK_STATUSES:
            abort(400)
        if store().update_task(g.user.id, check_id(tid), status=status) is None:
            abort(404)
        if wants_json():
            return no_store(jsonify({"ok": True, "status": status}))
        return back(url_for("work_plans", tab="tasks"))

    @app.post("/work/tasks/<tid>/steps", endpoint="work_task_steps")
    def work_task_steps(tid: str) -> Any:
        """Break a task down: add, tick, rename, move or remove its smaller steps (``op``). JSON for the page script."""
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        task = store().task(owner, check_id(tid))
        if task is None:
            abort(404)
        try:
            checklist = actions.checklist_change(task.get("checklist") or [], str(request.form.get("op", "")), request.form)
        except actions.Invalid as error:
            return error_or_back(error.errors, back_target(url_for("work_plans", tab="tasks")) + f"#task-{tid}")
        store().update_task(owner, tid, checklist=checklist)
        if wants_json():
            done = sum(1 for i in checklist if i["done"])
            return no_store(jsonify({"ok": True, "checklist": checklist, "done": done, "total": len(checklist)}))
        target = re.sub(r"[?&]steps=[^&#]*", "", back_target(url_for("work_plans", tab="tasks")).split("#")[0]).rstrip("?&")
        target = target.replace("?&", "?") if "?" in target else target.replace("&", "?", 1)
        return redirect(target + ("&" if "?" in target else "?") + f"steps={tid}#task-{tid}")   # its steps stay open

    @app.post("/work/tasks/<tid>/delete", endpoint="work_task_delete")
    def work_task_delete(tid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        if not store().delete_task(g.user.id, check_id(tid)):
            abort(404)
        flash("Task deleted. Work sessions you scheduled for it are kept on the calendar.")
        return back(url_for("work_plans", tab="tasks"))

    @app.post("/work/tasks/<tid>/schedule", endpoint="work_task_schedule")
    def work_task_schedule(tid: str) -> Any:
        """Schedule time to work on a task: a work session on the calendar (a due date alone is never an appointment)."""
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        task = store().task(owner, check_id(tid))
        if task is None:
            abort(404)
        key = form_key(request.form.get("request_key")) or "form-" + secrets.token_urlsafe(18)
        data = {**request.form.to_dict(), "title": request.form.get("title") or f"Work on: {task['title']}", "kind": "session"}
        try:
            saved = actions.execute(store(), owner, "event", data, request_key=key, default_tz=owner_tz(),
                                    links={"task_id": tid, "plan_id": task["plan_id"]})
        except actions.Invalid as error:
            return error_or_back(error.errors, back_target(url_for("work_plans", tab="tasks")))
        event = saved.items[0]
        flash(f"Work session added to your Solwise calendar: {dates.long_date(date.fromisoformat(event['date']))}"
              + (f", {dates.time_words(event['start_time'])}" if event["start_time"] else "") + ".")
        return back(url_for("work_calendar", view="week", date=event["date"]))

    def back_target(default: str) -> str:
        target = str(request.form.get("next") or "")
        return target if target.startswith("/work/") and "//" not in target else default

    @app.get("/work/ideas/<iid>", endpoint="work_idea")
    def work_idea(iid: str) -> Any:
        if not auth_on():
            return disabled_page()
        owner = g.user.id
        idea = store().idea(owner, check_id(iid))
        if idea is None:
            abort(404)
        conversation = store().conversation(owner, idea["conversation_id"]) if idea["conversation_id"] else None
        plans = [p for p in store().plans(owner) if p["idea_id"] == iid]
        return page("work_idea.html", idea=idea, conversation=conversation, plans=plans, idea_statuses=IDEA_STATUSES, notice=notice())

    @app.post("/work/ideas/new", endpoint="work_idea_new")
    def work_idea_new() -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        key = form_key(request.form.get("request_key")) or "form-" + secrets.token_urlsafe(18)
        try:
            saved = actions.execute(store(), g.user.id, "idea", request.form, request_key=key, default_tz=owner_tz())
        except actions.Invalid as error:
            return error_or_back(error.errors, url_for("work_plans", tab="ideas"))
        except LimitReached:
            return error_or_back({"idea": "You have as many ideas as Solwise keeps."}, url_for("work_plans", tab="ideas"))
        return redirect(url_for("work_idea", iid=saved.items[0]["id"]))

    @app.post("/work/ideas/<iid>/edit", endpoint="work_idea_edit")
    def work_idea_edit(iid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        idea = store().idea(owner, check_id(iid))
        if idea is None:
            abort(404)
        try:
            fields = actions.idea_fields({**idea, **request.form.to_dict()})
        except actions.Invalid as error:
            return error_or_back(error.errors, url_for("work_idea", iid=iid))
        store().update_idea(owner, iid, **fields)
        flash("Idea saved.")
        return back(url_for("work_idea", iid=iid))

    @app.post("/work/ideas/<iid>/delete", endpoint="work_idea_delete")
    def work_idea_delete(iid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        if not store().delete_idea(g.user.id, check_id(iid)):
            abort(404)
        flash("Idea deleted. Plans made from it are kept.")
        return redirect(url_for("work_plans", tab="ideas"))

    @app.post("/work/ideas/<iid>/develop", endpoint="work_idea_develop")
    def work_idea_develop(iid: str) -> Any:
        """Start a plan from an idea (a draft, open to edit). Doing it twice opens the same draft."""
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        idea = store().idea(owner, check_id(iid))
        if idea is None:
            abort(404)
        saved = actions.execute(store(), owner, "plan", {"title": idea["title"], "goal": "", "rationale": idea["description"][:1500],
                                                         "status": "draft"},
                                request_key=f"idea:{iid}:plan", default_tz=owner_tz(),
                                links={"idea_id": iid, "conversation_id": idea["conversation_id"]})
        return redirect(url_for("work_plan", pid=saved.items[0]["id"], edit="1"))

    # ---------------------------------------------------------------- calendar

    def connected(owner: str) -> list[dict[str, Any]]:
        """The calendar connections this owner has (none when the server offers none)."""
        cal = calendars()
        if cal is None:
            return []
        out = []
        for provider, name in (("google", "Google Calendar"), ("calendly", "Calendly")):
            if cal.offered(provider):
                c = cal.store().connection(owner, provider)
                out.append({"provider": provider, "name": name, "connection": c})
        return out

    def external_by_day(owner: str, tz: str, first: date, last: date) -> dict[str, list[dict[str, Any]]]:
        """Google and Calendly events from the last refresh, placed on the owner's own local days (read only here)."""
        cal = calendars()
        out: dict[str, list[dict[str, Any]]] = {}
        if cal is None:
            return out
        from datetime import datetime as _dt
        for e in cal.store().events(owner):
            if e["all_day"]:
                start, end = dates.parse_date(e["date"]), dates.parse_date(e["end_date"])
                if start is None:
                    continue
                days = max(1, min(14, ((end or start + timedelta(days=1)) - start).days))
                for i in range(days):
                    d = start + timedelta(days=i)
                    if first <= d <= last:
                        out.setdefault(d.isoformat(), []).append({**e, "external": True, "all_day": True,
                                                                  "shown": dates.Shown(d, "", "", False, "")})
                continue
            try:
                begin = _dt.fromisoformat(e["start_utc"].replace("Z", "+00:00")).astimezone(dates.zone(tz))
                finish = _dt.fromisoformat(e["end_utc"].replace("Z", "+00:00")).astimezone(dates.zone(tz)) if e["end_utc"] else None
            except ValueError:
                continue
            if first <= begin.date() <= last:
                out.setdefault(begin.date().isoformat(), []).append({**e, "external": True, "all_day": False, "shown": dates.Shown(
                    begin.date(), begin.strftime("%H:%M"), finish.strftime("%H:%M") if finish else "", False, "")})
        return out

    @app.get("/work/calendar", endpoint="work_calendar")
    def work_calendar() -> Any:
        if not auth_on():
            return disabled_page()
        owner = g.user.id
        tz = owner_tz()
        today = dates.today_in(tz)
        view = request.args.get("view", "month")
        view = view if view in ("month", "week", "agenda") else "month"
        anchor = dates.parse_date(request.args.get("date")) or today
        if abs((anchor - today).days) > 3650:   # review minors M-b: a far date shows today, not an overflow (500)
            anchor = today
        if view == "month":
            grid = dates.month_grid(anchor)
            first, last = grid[0][0], grid[-1][-1]
            prev, nxt = dates.shift_month(anchor, -1), dates.shift_month(anchor, 1)
        elif view == "week":
            days = dates.week_days(anchor)
            grid = [days]
            first, last = days[0], days[-1]
            prev, nxt = anchor - timedelta(days=7), anchor + timedelta(days=7)
        else:
            first, last = anchor, anchor + timedelta(days=30)
            grid = []
            prev, nxt = anchor - timedelta(days=30), anchor + timedelta(days=30)
        # events are stored by their own date; a day either side is read so a converted time can cross midnight
        raw = store().events(owner, (first - timedelta(days=1)).isoformat(), (last + timedelta(days=1)).isoformat())
        by_day: dict[str, list[dict[str, Any]]] = {}
        for e in raw:
            shown = dates.shown_in(e, tz)
            if first <= shown.date <= last:
                by_day.setdefault(shown.date.isoformat(), []).append({**e, "shown": shown})
        for key, items in external_by_day(owner, tz, first, last).items():
            by_day.setdefault(key, []).extend(items)
        # 2026-11-23 (project 4): the one calendar also shows the agency's client appointments this member can see
        extras = app.config.get("CALENDAR_EXTRAS")
        clients_for = app.config.get("CALENDAR_CLIENTS")
        calendar_clients = clients_for(g.user) if clients_for is not None else []
        if extras is not None:
            try:
                for key, items in extras(g.user, tz, first, last, request.args.get("client", type=int)).items():
                    by_day.setdefault(key, []).extend(items)
            except Exception:   # noqa: BLE001 - the member's own calendar must still show
                log.exception("Could not add agency appointments to the calendar")
        for items in by_day.values():
            items.sort(key=lambda e: (not e["all_day"], e["shown"].start))
        deadlines: dict[str, list[dict[str, Any]]] = {}
        for t in store().tasks(owner):
            if t["due_date"] and first.isoformat() <= t["due_date"] <= last.isoformat():
                deadlines.setdefault(t["due_date"], []).append(t)
        open_tasks = [t for t in store().tasks(owner) if t["status"] != "done"]
        cal = calendars()
        links = cal.store().links(owner) if cal is not None and cal.offered("calendly") else []
        return page("work_calendar.html", connected=connected(owner), booking_links=links, view=view, anchor=anchor, grid=grid, first=first, last=last, prev=prev, nxt=nxt,
                    by_day=by_day, deadlines=deadlines, open_tasks=open_tasks, plans=store().plans(owner, statuses=("draft", "active")),
                    zones=dates.common_zones(), agenda_days=[first + timedelta(days=i) for i in range((last - first).days + 1)],
                    long_date=dates.long_date, short_date=dates.short_date, time_words=dates.time_words, notice=notice(),
                    new_date=request.args.get("new", ""), calendar_clients=calendar_clients,
                    calendar_client=request.args.get("client", type=int))

    @app.get("/work/calendar/events/<eid>", endpoint="work_event")
    def work_event(eid: str) -> Any:
        if not auth_on():
            return disabled_page()
        owner = g.user.id
        event = store().event(owner, check_id(eid))
        if event is None:
            abort(404)
        task = store().task(owner, event["task_id"]) if event["task_id"] else None
        plan = store().plan(owner, event["plan_id"]) if event["plan_id"] else None
        from gambit.web.calendar_connections import google_status
        return page("work_event.html", event=event, task=task, plan=plan, shown=dates.shown_in(event, owner_tz()),
                    google=google_status(calendars(), owner, event),
                    zones=dates.common_zones(), long_date=dates.long_date, time_words=dates.time_words, notice=notice())

    @app.post("/work/calendar/events/new", endpoint="work_event_new")
    def work_event_new() -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        key = form_key(request.form.get("request_key")) or "form-" + secrets.token_urlsafe(18)
        try:
            saved = actions.execute(store(), g.user.id, "event", request.form, request_key=key, default_tz=owner_tz(),
                                    links={"plan_id": request.form.get("plan_id") or None, "task_id": request.form.get("task_id") or None})
        except actions.Invalid as error:
            return error_or_back(error.errors, url_for("work_calendar", view=request.form.get("view", "month"),
                                                       date=request.form.get("date") or None))
        except (LimitReached, KeyError):
            return error_or_back({"event": "That event could not be saved."}, url_for("work_calendar"))
        event = saved.items[0]
        flash("Added to your Solwise calendar." if saved.created else "Already on your calendar. Nothing was added twice.")
        return redirect(url_for("work_calendar", view=request.form.get("view", "month"), date=event["date"]))

    @app.post("/work/calendar/events/<eid>/edit", endpoint="work_event_edit")
    def work_event_edit(eid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        event = store().event(owner, check_id(eid))
        if event is None:
            abort(404)
        merged = {**event, **request.form.to_dict()}
        if "all_day" not in request.form:
            merged["all_day"] = ""
        try:
            fields = actions.event_fields(merged, owner_tz())
        except actions.Invalid as error:
            return error_or_back(error.errors, url_for("work_event", eid=eid))
        fields["kind"] = event["kind"]
        store().update_event(owner, eid, **fields)
        flash("Event saved.")
        return redirect(url_for("work_calendar", view="week", date=fields["date"]))

    @app.post("/work/calendar/events/<eid>/delete", endpoint="work_event_delete")
    def work_event_delete(eid: str) -> Any:
        if not auth_on():
            return disabled_page()
        post_guard()
        owner = g.user.id
        event = store().event(owner, check_id(eid))
        if event is None:
            abort(404)
        also = ""
        cal = calendars()
        if request.form.get("also_google") == "1" and cal is not None and cal.offered("google"):
            from gambit.integrations.http import ProviderError
            try:
                also = " It was also removed from Google Calendar." if cal.remove_from_google(owner, eid) else ""
            except ProviderError:
                also = " Google Calendar could not be reached, so it is still there; remove it in Google if you want it gone."
        if not store().delete_event(owner, eid):
            abort(404)
        if cal is not None and cal.offered("google"):
            cal.store().forget_push(owner, eid)
        flash("Event deleted." + also)
        return redirect(url_for("work_calendar", view="week", date=event["date"]))

    # ---------------------------------------------------------------- the Plan Builder (2026-10-20)

    register_plan_builder_routes(app, SimpleNamespace(
        auth_on=auth_on, disabled_page=disabled_page, page=page, post_guard=post_guard, store=store, check_id=check_id,
        form_key=form_key, owner_tz=owner_tz, flash=flash, error_or_back=error_or_back, wants_json=wants_json, no_store=no_store,
        notice=notice, books=books, sales_store=sales_store, today=lambda: dates.today_in(owner_tz())))

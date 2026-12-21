"""The free business brief flow (2026-11-08 onboarding spec): opening -> four questions -> brief -> free account ->
plans -> checkout -> the first paid task.

Every screen is a plain form (works without scripts; Back, refresh and the keyboard just work). Answers live on the
server (drafts.db), found by an HttpOnly cookie; nothing the owner typed goes into a URL, analytics or browser storage.
The two AI calls are POST-only, reserved and capped (per draft, per network address per hour, per server per day); when
any limit, the key or the model fails, the owner gets the honest basic brief instead. Signing in claims the draft once."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from flask import Flask, abort, current_app, g, make_response, redirect, render_template, request, url_for

from gambit.billing import plans
from gambit.brief import ai, fallback
from gambit.brief import questions as q
from gambit.brief import website as w
from gambit.brief.store import DraftStore, StaleDraft
from gambit.research import groq

log = logging.getLogger(__name__)

COOKIE = "solwise_brief"
CLARIFY_PER_DRAFT = 1
BRIEFS_PER_DRAFT = 2          # one at the end, one more after substantive edits; unchanged answers reuse the first
PER_ADDRESS_HOUR = 12         # AI calls per network address per hour (memory only; a soft signal, not an identity)
DAILY_ENV = "GAMBIT_ONBOARDING_DAILY_AI_CALLS"
DEFAULT_DAILY = 300
ENDPOINTS = frozenset({"first_task_page"})   # private: needs sign-in and paid or test access

FREQUENCY_PLAN = {"monthly": plans.SOLWISE.id, "weekly": plans.SOLWISE.id, "frequent": plans.SOLWISE.id, "unsure": plans.SOLWISE.id}   # one plan (2026-12-21)
FREQUENCY_BADGE = {"monthly": "Suggested for monthly reviews", "weekly": "Suggested for weekly reviews",
                   "frequent": "Suggested for frequent reviews", "unsure": "One plan covers every review schedule"}


class AddressLimit:
    def __init__(self, per_hour: int = PER_ADDRESS_HOUR, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_hour, self.clock = per_hour, clock
        self._seen: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def take(self, address: str) -> bool:
        key = hashlib.sha256(("addr:" + address).encode()).hexdigest()[:16]   # never kept in readable form
        with self._lock:
            now = self.clock()
            times = self._seen.setdefault(key, deque())
            while times and now - times[0] >= 3600:
                times.popleft()
            if len(times) >= self.per_hour:
                return False
            times.append(now)
            if len(self._seen) > 50_000:
                self._seen = {k: v for k, v in self._seen.items() if v}
            return True


def suggested_plan(answers: dict[str, Any] | None) -> tuple[str | None, str]:
    """(plan id, badge) from the stated check-in frequency only; never from inferred willingness to pay."""
    frequency = (answers or {}).get("review_frequency")
    if frequency not in FREQUENCY_PLAN:
        return None, ""
    return FREQUENCY_PLAN[frequency], FREQUENCY_BADGE[frequency]


def first_task(answers: dict[str, Any]) -> dict[str, Any]:
    """The first real task after access starts, fitted to the answers and to what Solwise actually does."""
    records = answers.get("available_records") or []
    goal = answers.get("primary_goal")
    phrase = q.goal_phrase(answers)
    ask = (answers.get("goal_text") or answers.get("obstacle") or f"Help me {phrase.lower()}.")[:400]
    if goal == "decision" and answers.get("business_type") != "prelaunch":
        return {"kind": "plan", "endpoint": "work_build_kits", "args": {}, "button": "Lay out the decision as a plan",
                "text": "Start a plan from a kit (price change, hire, new product and more): money in and out, payback, what has to be true, then tasks.",
                "second": ("work_chat", {"ask": ask}, "Talk it through with the assistant first")}
    if any(r in records for r in ("sales_records", "costs", "business_report")):
        return {"kind": "upload", "endpoint": "workspace", "args": {}, "button": "Add your first report",
                "text": "Add a profit and loss, sales or order export, balance sheet, cash-flow or aging report as CSV, Excel or a PDF with selectable text. Solwise checks every total before showing results. It cannot read photos of paper, or know costs or hours your file does not contain.",
                "second": ("work_chat", {"ask": ask}, "Ask your question first")}
    if "notes" in records:
        return {"kind": "chat", "endpoint": "work_chat", "args": {"ask": ask}, "button": "Ask your question",
                "text": "Your question is filled in for the assistant; you choose whether to send it. Each answer counts as one AI reply on your plan.",
                "second": ("work_build_kits", {}, "Or start a plan")}
    return {"kind": "start", "endpoint": "work_chat", "args": {"ask": ask}, "button": "Get a small starting task",
            "text": "No records needed. Ask the assistant for one small task to start with, or walk through a real public company's figures to see how Solwise reads a report.",
            "second": ("apple_demo", {}, "Walk through the example company")}


def register_brief_routes(app: Flask, *, auth_on: Callable[[], bool], current_user: Callable[[], Any],
                          ensure_csrf: Callable[[], str], check_csrf: Callable[[], None], same_origin: Callable[[], None],
                          no_store: Callable[[Any], Any], billing: Any, ledger: Callable[[], Any],
                          client_factory: Callable[[], Any], environ: Callable[[], Any], pricing: Any, limits: Any,
                          production: bool, site_fetcher: Callable[[], Any] | None = None) -> None:
    lazy: dict[str, Any] = {}
    lock = threading.Lock()
    addresses = AddressLimit()

    def store() -> DraftStore:
        with lock:
            if "store" not in lazy:
                lazy["store"] = DraftStore()
            return lazy["store"]

    def daily_cap() -> int:
        text = str((environ() or os.environ).get(DAILY_ENV, "") or "").strip()
        return int(text) if text.isdigit() else DEFAULT_DAILY

    def ai_client() -> Any | None:
        key = groq.api_key_from(environ())
        if not key:
            return None
        factory = client_factory()
        return factory(key) if factory is not None else groq.GroqClient(key, timeout=ai.TIMEOUT_SECONDS)

    def record(name: str, subject: str) -> None:
        if billing is not None and subject:
            try:
                billing.store.record(name, subject)
            except Exception as error:  # noqa: BLE001 - a lost funnel row must never break the flow
                log.warning("Funnel step not recorded (%s)", type(error).__name__)

    def viewer() -> Any:
        return current_user() if auth_on() else None

    def current() -> tuple[Any, str | None]:
        """(draft, cookie token) for this visitor: their cookie's draft (claimed on sign-in), else their saved one."""
        token = request.cookies.get(COOKIE)
        draft = store().get(token) if token else None
        user = viewer()
        if draft is not None and user is not None and draft.owner_id is None:
            if store().claim(token, user.id):
                draft = store().get(token)
                record("brief_claimed", user.id)
        if draft is not None and draft.owner_id is not None and (user is None or draft.owner_id != user.id):
            draft = None          # someone else's (or signed out of): never shown, never edited
        if draft is None and user is not None:
            draft, token = store().for_owner(user.id), None
        return draft, token

    def subject(draft: Any) -> str:
        return draft.owner_id or ("d:" + draft.token_hash[:20])

    def with_cookie(response: Any, token: str | None) -> Any:
        if token:
            response.set_cookie(COOKIE, token, max_age=24 * 3600, httponly=True, samesite="Lax",
                                secure=production or request.is_secure)
        return no_store(response)

    def lookup() -> dict[str, Any] | None:
        """For other pages (pricing, sign-up): the visitor's answers and brief, if any."""
        try:
            draft, _ = current()
        except Exception as error:  # noqa: BLE001
            log.warning("Brief lookup failed (%s)", type(error).__name__)
            return None
        if draft is None:
            return None
        return {"answers": draft.answers, "brief": draft.brief, "goal": q.goal_phrase(draft.answers) if draft.answers.get("primary_goal") else ""}

    app.extensions["brief_lookup"] = lookup

    # ----------------------------------------------------------------- screens

    def render_step(step: int, draft: Any, *, errors: dict[str, str] | None = None, form: Any = None, status: int = 200,
                    notice: str = "") -> Any:
        answers = dict(draft.answers) if draft else {}
        heading, helper = q.HEADINGS[step]
        follow = q.default_follow_up(answers) if step == 4 else {}
        if step == 4:
            heading = follow["question"]
        ensure_csrf()
        context = {
            "step": step, "total": q.TOTAL, "heading": heading, "helper": helper, "answers": answers, "form": form,
            "site": answers.get("website") or {}, "site_host": w.host_of, "icons": q.ICONS, "default_icon": q.DEFAULT_ICON,
            "errors": errors or {}, "notice": notice, "revision": draft.revision if draft else 0,
            "recap": [r for r in q.recap(answers) if r[0] < step] if step < q.TOTAL else q.recap(answers),
            "business_types": q.BUSINESS_TYPES, "goals": q.goal_options(answers),
            "follow": follow, "follow_options": q.follow_up_options(follow) if step == 4 else [],
            "records": q.RECORDS,
            "back": url_for("onboarding_step", step=step - 1) if step > 1 else url_for("home"),
            "sales_open": billing is not None and billing.sales_open,
        }
        return no_store(make_response(render_template("get_started.html", page="get_started", **context), status))

    @app.get("/get-started", endpoint="onboarding_quiz")
    def onboarding_quiz() -> Any:
        user = viewer()
        if user is not None and billing is not None and billing.entitlement_for(user.id).active and not request.args.get("again"):
            return redirect(url_for("workspace"))   # a returning customer goes to work; ?again=1 reruns it on purpose
        draft, _ = current()
        if draft is None:
            record("onboarding_started", "v:" + hashlib.sha256((request.remote_addr or "").encode()).hexdigest()[:12])
        nxt = q.next_step(draft.answers) if draft else 1
        if draft is not None and nxt is None:
            return redirect(url_for("onboarding_brief") if draft.brief else url_for("onboarding_step", step=q.TOTAL))
        return redirect(url_for("onboarding_step", step=nxt or 1))

    @app.get("/get-started/q/<int:step>", endpoint="onboarding_step")
    def onboarding_step(step: int) -> Any:
        if not 1 <= step <= q.TOTAL:
            abort(404)
        draft, _ = current()
        nxt = q.next_step(draft.answers) if draft else 1
        if nxt is not None and step > nxt:
            return redirect(url_for("onboarding_step", step=nxt))
        if draft is not None:
            record(f"question_viewed:q{step}", subject(draft))
        return render_step(step, draft)

    @app.post("/get-started/q/<int:step>", endpoint="onboarding_answer")
    def onboarding_answer(step: int) -> Any:
        if not 1 <= step <= q.TOTAL:
            abort(404)
        same_origin()
        check_csrf()
        draft, token = current()
        new_token = None
        if draft is None:
            if step != 1:
                return redirect(url_for("onboarding_step", step=1))
            new_token, draft = store().create()
            token = new_token
        result = q.read_step(step, request.form, draft.answers)
        if result.errors:
            return with_cookie(render_step(step, draft, errors=result.errors, form=request.form, status=400), new_token)
        answers, follow_stale, brief_stale = q.apply(draft.answers, step, result.changes)
        try:
            revision = int(request.form.get("revision", draft.revision))
        except ValueError:
            revision = -1
        try:
            draft = store().save(draft.token_hash, revision, answers, clear_brief=brief_stale)
        except StaleDraft:
            fresh, _ = current()
            return with_cookie(render_step(step, fresh, status=409, notice=(
                "These answers were changed in another tab, so nothing was overwritten. Here is the latest version.")), new_token)
        record(f"question_answered:q{step}", subject(draft))
        if step == 2 and (draft.answers.get("website") or {}).get("status") == "pending":
            draft = read_site(draft)
        nxt = q.next_step(draft.answers)
        if step in q.REWARDS and (nxt is None or nxt > step):   # a reward after a fresh answer, not after an edit of an earlier one
            if nxt is None:
                draft = make_brief(draft)
            return with_cookie(redirect(url_for(q.REWARDS[step])), new_token)
        if nxt is None:
            draft = make_brief(draft)
            return with_cookie(redirect(url_for("onboarding_brief")), new_token)
        return with_cookie(redirect(url_for("onboarding_step", step=nxt)), new_token)

    def read_site(draft: Any) -> Any:
        """Read the website the owner just typed (bounded: per draft, per address, by time) and save what was found."""
        answers = dict(draft.answers)
        site = answers["website"]
        reads = int(answers.get("_site_reads") or 0)
        factory = site_fetcher() if site_fetcher is not None else None
        if factory is None or reads >= w.READS_PER_DRAFT or not addresses.take(request.remote_addr or ""):
            answers["website"] = {**site, "status": "failed", "reason": "limit"}
        else:
            answers["_site_reads"] = reads + 1
            answers["website"] = w.read(site, factory)
        record("website_read" if answers["website"]["status"] == "read" else "website_failed", subject(draft))
        try:
            return store().save(draft.token_hash, draft.revision, answers, clear_brief=True)
        except StaleDraft:
            fresh, _ = current()
            return fresh or draft

    @app.get("/get-started/peek", endpoint="onboarding_peek")
    def onboarding_peek() -> Any:
        """After question 1: the fictional example brief closest to this business, so the owner sees what is coming."""
        draft, _ = current()
        if draft is None or not draft.answers.get("business_type"):
            return redirect(url_for("onboarding_quiz"))
        kind = draft.answers["business_type"]
        case = kind if kind in fallback.EXAMPLES else "service"
        record("peek_viewed", subject(draft))
        return render_reward("peek", draft, example=fallback.EXAMPLES[case], case=case, business=PEEK_NAMES[case])

    @app.get("/get-started/site", endpoint="onboarding_site")
    def onboarding_site() -> Any:
        """After question 2: what was read from the website, or an honest reason it was not."""
        draft, _ = current()
        site = (draft.answers.get("website") if draft else None) or {}
        if not site.get("status") or site["status"] == "pending":
            return redirect(url_for("onboarding_quiz"))
        record("site_viewed", subject(draft))
        return render_reward("site", draft, site=site, pages=w.page_labels(site), reason=w.reason_text(site))

    def render_reward(kind: str, draft: Any, **extra: Any) -> Any:
        nxt = q.next_step(draft.answers)
        ensure_csrf()
        return no_store(make_response(render_template(
            "brief_reward.html", page="get_started", kind=kind, total=q.TOTAL, answers=draft.answers,
            step={"peek": 1, "site": 2}[kind],
            next_url=url_for("onboarding_step", step=nxt) if nxt else url_for("onboarding_brief"),
            sales_open=billing is not None and billing.sales_open, **extra)))

    def make_brief(draft: Any, regenerate: bool = False) -> Any:
        answers = draft.answers
        if q.next_step(answers) is not None:
            return draft
        key = hashlib.sha256(json.dumps({k: v for k, v in answers.items() if k != "_steps"}, sort_keys=True).encode()).hexdigest()
        if draft.brief and draft.brief_key == key and (draft.brief.get("source") != "basic" or not regenerate):
            return draft            # unchanged answers: the same brief, no new call (a template may be retried once on request)
        record("preview_requested", subject(draft))
        made = None
        if (client := ai_client()) is not None and store().reserve_call(draft.token_hash, "brief", BRIEFS_PER_DRAFT, daily_cap()) \
                and addresses.take(request.remote_addr or ""):
            made = ai.brief(answers, client=client, ledger=ledger(), owner="anon:" + draft.token_hash[:16], pricing=pricing, limits=limits)
        if made is None:
            made = fallback.basic_brief(answers)
            record("preview_fallback", subject(draft))
        else:
            record("preview_generated", subject(draft))
        store().save_brief(draft.token_hash, made, key)
        return store().get_by_hash(draft.token_hash) or draft

    @app.post("/get-started/brief", endpoint="onboarding_regenerate")
    def onboarding_regenerate() -> Any:
        same_origin()
        check_csrf()
        draft, _ = current()
        if draft is None:
            return redirect(url_for("onboarding_quiz"))
        make_brief(draft, regenerate=True)
        return redirect(url_for("onboarding_brief"))

    @app.get("/get-started/brief", endpoint="onboarding_brief")
    def onboarding_brief() -> Any:
        draft, _ = current()
        if draft is None or not draft.brief:
            return redirect(url_for("onboarding_quiz"))
        record("preview_viewed", subject(draft))
        return render_brief(draft.brief, draft.answers, example=False)

    @app.get("/get-started/preview")
    def onboarding_preview() -> Any:   # the first launch's preview address
        return redirect(url_for("onboarding_brief"))

    @app.get("/get-started/example", endpoint="onboarding_example")
    def onboarding_example() -> Any:
        case = request.args.get("case") if request.args.get("case") in fallback.EXAMPLES else "service"
        return render_brief(fallback.EXAMPLES[case], {}, example=True, case=case)

    def render_brief(brief: dict[str, Any], answers: dict[str, Any], *, example: bool, case: str = "") -> Any:
        user = viewer()
        ensure_csrf()
        plan_id, _badge = suggested_plan(answers)
        pricing_url = url_for("plans", plan=plan_id) if plan_id else url_for("plans")
        if user is not None or not auth_on():
            continue_url = pricing_url
        else:
            continue_url = url_for("signup", next=pricing_url)
        return no_store(make_response(render_template(
            "brief.html", page="get_started", brief=brief, answers=answers, example=example, case=case,
            examples=fallback.EXAMPLES, notice=fallback.BASIC_NOTICE if brief.get("source") == "basic" else "",
            told=_told(brief, answers), site_pages=w.page_labels(answers.get("website")) if w.was_read(answers.get("website")) else [],
            continue_url=continue_url, pricing_url=pricing_url, signed_in=user is not None,
            login_url=url_for("login", next=pricing_url), sales_open=billing is not None and billing.sales_open,
            bridge=_bridge(answers))))

    @app.post("/get-started/start-over", endpoint="onboarding_start_over")
    def onboarding_start_over() -> Any:
        same_origin()
        check_csrf()
        token = request.cookies.get(COOKIE)
        if token:
            store().delete(token)
        response = redirect(url_for("onboarding_step", step=1))
        response.delete_cookie(COOKIE)
        return response

    # ------------------------------------------------------- first paid session

    @app.get("/start-here", endpoint="first_task_page")
    def first_task_page() -> Any:
        draft, _ = current()
        answers = draft.answers if draft else {}
        task = first_task(answers)
        return no_store(make_response(render_template(
            "first_task.html", page="workspace", answers=answers, task=task,
            goal=q.work_on_phrase(answers) if answers.get("primary_goal") else "",
            obstacle=answers.get("obstacle") or answers.get("goal_text") or "", brief=draft.brief if draft else None)))


PEEK_NAMES = {"service": "service business", "retail": "shop", "prelaunch": "business getting ready to launch"}


def _told(brief: dict[str, Any], answers: dict[str, Any]) -> str:
    return brief.get("business_summary") or ""


BRIDGES = {
    "profit": "Bring a profit and loss or cost records into Solwise to check where the money goes, then save your next step as a plan.",
    "sales": "Bring a sales or order export into Solwise to see which items, customers and months moved, then save your next step.",
    "priorities": "Use Solwise's plans to turn one priority into tasks with steps and a calendar, and ask follow-up questions as you go.",
    "decision": "Lay the decision out in a Solwise plan: money in and out, payback and what has to be true, checked against your reports.",
    "unsure": "Ask follow-up questions about your own reports, and save the next step you choose.",
}


def _bridge(answers: dict[str, Any]) -> str:
    if answers.get("business_type") == "prelaunch":
        return "Use Solwise's plans to test your assumptions step by step, and add real figures once you start selling."
    return BRIDGES.get(answers.get("primary_goal") or "unsure", BRIDGES["unsure"])

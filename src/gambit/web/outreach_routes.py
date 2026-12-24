"""The Outreach tab (2026-11-21): find prospects from public sources, review each draft (accept, edit, reject, approve a
held prospect), and send only the accepted ones from the user's own Gmail (or the test outbox in demo mode).

Every route is private and owner scoped (another owner's run or draft is a plain 404), POSTs need CSRF and the same
origin, pages are ``no-store``. Network and paid calls start only from a press: Run, Approve, Send, Connect Gmail. The
public unsubscribe page ``/u/<token>`` is the one exception to sign in: the signed token is its authority, and its POST
needs no CSRF because mail providers send the one click ``List-Unsubscribe-Post`` request themselves."""

from __future__ import annotations

import re

import json
import logging
import os
import secrets
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from flask import abort, g, jsonify, make_response, redirect, render_template, request, session, url_for

from gambit.discovery import business_list, local_places
from gambit.outreach import calls, cards as lead_cards
from gambit.outreach.details import format_phone
from gambit.outreach import pipeline, runs, worklist
from gambit.outreach.buyers import BUYER_KINDS, MAX_COUNT, MAX_RESEARCH_DOLLARS, RunInputs, guess_kind
from gambit.outreach.checks import copy_problems
from gambit.outreach.config import OutreachConfig
from gambit.outreach.drafting import build_packet
from gambit.outreach.optout import make_token, read_token_rotated
from gambit.outreach.render import render
from gambit.outreach.sending import adapter_for, resolve_uncertain, send_accepted
from gambit.outreach.openai_client import MAX_ANALYSIS_TOKENS
from gambit.outreach import site_reading
from gambit.outreach.profile import DEFAULT_NEXT_STEP, best_profile, read_own_site
from gambit.outreach.store import MAX_SENDER_FACTS, OutreachStore, RunActive
from gambit.outreach.textrules import has_dash

log = logging.getLogger(__name__)
STATE_SECONDS = 600
DEMO_SITE = "fixture://clearview.example/"
# A website address typed as the answer to "What do you sell?" ("solwise.org", "https://www.solwise.org/pricing")
WEBSITE_RE = re.compile(r"(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}(?:[/?#]\S*)?", re.I)
MAX_FACTS = MAX_SENDER_FACTS
from gambit.web.profile_routes import PROFILE_ENDPOINTS  # noqa: E402 - listed with the outreach endpoints
LEADS_PAGE = 50   # 2026-12-22: Your leads shows this many, then "Show more"
UNDO_SECONDS = 60   # Stage 6: the page shows Undo for 10 seconds; the server allows a little longer
ENDPOINTS = ("work_outreach", "work_outreach_sender", "work_outreach_run_start", "work_outreach_run", "work_outreach_accept",
             "work_outreach_edit", "work_outreach_reject", "work_outreach_approve", "work_outreach_send", "work_outreach_resolve",
             "work_outreach_gmail_connect", "work_outreach_gmail_callback", "work_outreach_gmail_disconnect",
             "work_outreach_run_delete", "work_outreach_run_delete_all",
             "work_outreach_website", "work_outreach_events",
             "work_outreach_contacts", "work_outreach_website_find", "work_outreach_website_use",   # 2026-12-19:
             "work_outreach_website_correct", "work_outreach_website_restore",   # contact intelligence
             "work_outreach_recipient", "work_outreach_rewrite",   # 2026-11-26: Outreach Pro
             "work_outreach_won",   # 2026-11-26: one product, a won lead becomes a client
             "work_outreach_followup",   # 2026-11-26: follow ups due, sent on the user's press
             "work_outreach_stage", "work_outreach_bulk", "work_outreach_again",   # 2026-11-27: Stage 4 leads pipeline
             "work_outreach_undo",   # 2026-11-27: Stage 6 Undo instead of confirm
             "work_outreach_leads", "work_outreach_lead",   # 2026-12-22: every lead, and one lead's own page
             "work_outreach_calls", "work_outreach_calls_add", "work_outreach_calls_log",   # 2026-12-13: call list
             "work_outreach_calls_callback", "work_outreach_calls_dnc",
             "work_outreach_audit_choice",   # 2026-12-13 (Part 4): the link to what Solwise found is the user's choice
             "work_outreach_proposal_preview", "work_outreach_proposal_draft",   # 2026-12-17: fixture preview
             "work_outreach_proposal_request", "work_outreach_proposal_request_save",   # 2026-12-17: Phase 2, one
             "work_outreach_proposal_request_confirm", "work_outreach_proposal_request_draft",   # manually entered
             "work_outreach_proposal_request_remove", "work_outreach_proposal_request_stale",   # request
             "work_outreach_resume", "work_outreach_resume_save", "work_outreach_resume_approve",   # 2026-12-18:
             "work_outreach_resume_reject", "work_outreach_resume_delete", "work_outreach_resume_fact_remove",   # résumé
             "work_outreach_resume_upload", "work_outreach_resume_replace",
             "work_outreach_proposal_discovery", "work_outreach_proposal_discovery_take",   # 2026-12-18: Phase 3
             "work_outreach_proposal_match", "work_outreach_proposal_match_search",   # 2026-12-19: search and
             "work_outreach_proposal_match_take",   # match
             *PROFILE_ENDPOINTS)   # 2026-12-19: business profile
PUBLIC_ENDPOINTS = ("outreach_unsubscribe", "outreach_audit")   # 2026-11-26 (value lift): the lead audit page
SETUP_MAX_AGE_SECONDS = 3600   # 2026-12-13: a Write email press waits this long for the sender details
PREVIEW_DB_FILENAME = "proposal_preview.db"   # 2026-12-17: proposal request preview drafts, beside outreach.db


def delete_preview_owner(main: OutreachStore, owner: str) -> None:
    """Delete one owner's proposal preview drafts and their manually entered request (part of Delete all data,
    2026-12-17). Other owners' rows stay; a store that was never created is not created here. The request goes first,
    then the drafts with their claims in one transaction that also stops a press already under way (review_drafts).
    The pasted résumé and its excerpts go too (2026-12-18); facts approved from it are sender facts, deleted with the
    sender details by the main store."""
    from gambit.outreach.proposal_manual import MANUAL_DB_FILENAME, ManualRequestStore
    from gambit.outreach.resume_reader import RESUME_DB_FILENAME, ResumeStore
    from gambit.outreach.review_drafts import ReviewDraftStore
    resume = main.path.with_name(RESUME_DB_FILENAME)
    if resume.exists():
        ResumeStore(resume).delete_owner(owner)
    manual = main.path.with_name(MANUAL_DB_FILENAME)
    if manual.exists():
        ManualRequestStore(manual).delete_owner(owner)
    path = main.path.with_name(PREVIEW_DB_FILENAME)
    if path.exists():
        ReviewDraftStore(path).delete_owner(owner)
    from gambit.outreach.proposal_sources import FOUND_DB_FILENAME, FoundStore
    found = main.path.with_name(FOUND_DB_FILENAME)
    if found.exists():   # 2026-12-19: requests found by this owner's searches, proposed sources, the last search
        FoundStore(found).delete_owner(owner)
    from gambit.outreach.business_profile import DB_FILENAME as PROFILE_DB, BusinessProfileStore
    profile = main.path.with_name(PROFILE_DB)
    if profile.exists():   # 2026-12-19: the business profile, its services and its saved search settings
        BusinessProfileStore(profile).delete_owner(owner)


def register_outreach_routes(app: Any, *, auth_on: Callable[[], bool], ensure_csrf: Callable[[], str],
                             check_csrf: Callable[[], None], require_same_origin: Callable[[], None],
                             store: Callable[[], OutreachStore], config: OutreachConfig, deps_for: Callable[[str], runs.RunDeps],
                             runner: Callable[..., Any], calendars: Callable[[], Any], public_url: Callable[[], str | None],
                             secret: Callable[[], str], onboarding: Callable[[str], dict[str, Any]]) -> None:

    app.add_template_filter(worklist.day, "short_day")

    def page_response(html: str) -> Any:
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        return response

    def agency_frame() -> dict[str, Any] | None:
        """2026-11-26 (one product): members see Leads inside the agency frame; others keep the workspace frame."""
        get = app.extensions.get("agency_frame")
        return get() if get is not None else None

    def agency_clients() -> tuple[frozenset[str], frozenset[str]]:
        """The signed-in member's agency clients (name keys, website domains), or empty sets outside an agency."""
        from gambit.outreach.sources import domain_of, name_key
        ctx = agency_frame()
        if ctx is None:
            return frozenset(), frozenset()
        try:
            conn = ctx["service"].store.connect()
            try:
                rows = conn.execute("SELECT name, website FROM client_accounts WHERE agency_id = ? AND archived_at = ''",
                                    (ctx["agency_id"],)).fetchall()
            finally:
                conn.close()
        except Exception:   # noqa: BLE001 - the check is a filter; a CRM problem must not stop finding leads
            log.warning("Agency clients could not be read for the outreach run")
            return frozenset(), frozenset()
        return (frozenset(name_key(str(r[0] or "")) for r in rows if r[0]),
                frozenset(d for r in rows if (d := domain_of(str(r[1] or "")))))

    def framed(template: str, **values: Any) -> Any:
        ctx = agency_frame()
        if ctx is None:
            return page_response(render_template(template, layout="", won_ok=False, money_ok=False, **values))
        shown = {k: v for k, v in ctx.items() if k not in ("actor", "service", "agency_id")}
        return page_response(render_template(template, layout="agency/_layout.html", won_ok="client.create" in ctx["can"],
                                             money_ok="billing.manage" in ctx["can"] and app.config.get("MONEY") is not None,
                                             **shown, **values))

    def tier_room(agency_id: int) -> tuple[int, str] | None:
        found = app.extensions.get("agency_client_room")   # 2026-11-27: agency tiers (None without the paywall)
        return found(agency_id) if found is not None else None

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
        session.pop("outreach_undo_show", None)   # Stage 6 review I1: Undo belongs to the reject's own notice only

    def base_url() -> str:
        return (public_url() or request.url_root).rstrip("/")

    def unsubscribe_url(owner: str) -> Callable[[str], str]:
        root = base_url()
        return lambda address: f"{root}{url_for('outreach_unsubscribe', token=make_token(owner, address, secret()))}"

    def audit_link(owner: str) -> Callable[[dict[str, Any]], str]:
        """The audit page link for a researched lead, "" for any other prospect (value lift, 2026-11-26).

        2026-12-13 (Part 4): no law or send check needs it (the address, the advertising line and the unsubscribe link
        are what every email must carry), so it goes in only when the user ticked Include it for that lead."""
        from gambit.outreach.optout import make_audit_token
        root = base_url()
        return lambda p: (f"{root}{url_for('outreach_audit', token=make_audit_token(owner, int(p['id']), secret()))}"
                          if (offers_audit(p) and (p.get("details") or {}).get("share_audit") and p.get("id")) else "")

    def offers_audit(p: dict[str, Any]) -> bool:
        """Whether this lead has a research page the user could choose to link to."""
        return bool((p.get("details") or {}).get("brief"))

    def live_url_problem() -> str:
        """Every live email carries an unsubscribe link: it must work and contain no dash (shared by first emails and
        follow ups, follow ups review 4)."""
        if config.demo:
            return ""
        base = public_url() or ""
        host = urllib.parse.urlsplit(base).hostname or ""
        if not base or host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost"):
            return "Set GAMBIT_PUBLIC_URL to this server's public address first, so unsubscribe links work. Nothing was sent."
        if has_dash(base):
            return ("This server's public address contains a dash, and emails cannot contain dashes. Use an address "
                    "without one in GAMBIT_PUBLIC_URL. Nothing was sent.")
        return ""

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

    def profile_services(search: dict[str, Any] | None, organization: str) -> str:
        """The profile services a business in a profile search was found for ("" otherwise): ranks its people."""
        if not search:
            return ""
        from gambit.outreach.business_profile import prospect_context
        return ", ".join(s for s in prospect_context(search, {"organization": organization})["services"] if s)

    def can_research_contacts(prospect: dict[str, Any], run: dict[str, Any]) -> bool:
        site = prospect.get("website") or ""
        return (run["status"] != "running" and prospect["decision"] != "skipped"
                and site.startswith("fixture://" if config.demo else ("http://", "https://"))
                and "portal" not in (prospect.get("next_action") or "").lower())

    def lead_back(run_id: int, prospect_id: int, anchor: str = "") -> str:
        """2026-12-22: a press returns to the page it was made on: the lead's own page (``back=lead``, set by its forms)
        or its card in the search's results. Only these two, never an address from the form."""
        if request.form.get("back") == "lead":
            return url_for("work_outreach_lead", prospect_id=prospect_id)
        return url_for("work_outreach_run", run_id=run_id) + f"#{anchor or f'prospect-{prospect_id}'}"

    def own_draft(owner: str, draft_id: int) -> dict[str, Any]:
        draft = store().draft(owner, draft_id)
        if draft is None:
            abort(404)
        return draft

    # ------------------------------------------------------------------ the tab
    @app.get("/work/outreach", endpoint="work_outreach")
    def work_outreach() -> Any:
        return leads_page(guard())

    def leads_page(owner: str, *, sender_error: str = "") -> Any:
        ensure_csrf()
        sender = store().sender(owner)
        answers = onboarding(owner) if sender is None else {}
        suggested = str(answers.get("business_description") or "").strip()
        suggested_site = str(answers.get("website") or "").strip()[:300]   # 2026-12-08: asked once, in the onboarding brief
        facts_text = "\n".join(f["text"] for f in sender["facts"]) if sender else suggested
        if sender_error:
            facts_text = request.form.get("facts", "")
        services = profile_store().services(owner)
        pending = bool(sender and sender.get("facts") and not all(f.get("approved") for f in sender["facts"]))
        starts = app.extensions.get("profile_starts")   # 2026-12-22: a search from a saved service, in one press
        return framed(
            "work_outreach.html", page="work", sender=sender, waiting=waiting(owner)["work"], starts=starts(owner) if starts else [], facts_text=facts_text, suggested=bool(suggested and not sender),
            resume_facts=[f["text"] for f in (sender or {}).get("facts", []) if f.get("source") == "resume"],
            suggestions=any(f.get("suggested") for f in (sender or {}).get("facts", [])),
            pending=pending, profile=(sender or {}).get("profile") or {}, demo=config.demo, demo_site=DEMO_SITE, suggested_site=suggested_site,
            gmail=gmail_state(owner), runs=store().runs(owner), kinds=BUYER_KINDS.values(), max_count=MAX_COUNT,
            notice=session.pop("outreach_notice", None), form=session.pop("outreach_form", None) or {},
            sender_error=sender_error, sender_ready=runs.sender_ready(sender),
            setup=bool(sender_error or session.get("outreach_setup")) or request.args.get("edit") == "sender",
            has_profile=bool(services or profile_store().profile(owner)),
            active_services=[s for s in services if s["status"] == "active"],
            max_facts=MAX_FACTS,
            coverage=business_list.coverage(business_list.configured_path(os.environ))
            or local_places.coverage(local_places.configured_path(os.environ)),
            research_offered=runs.offers_research(deps_for(owner)), max_research=MAX_RESEARCH_DOLLARS)   # 2026-12-13: beside Nationwide

    # ------------------------------------------------------------------ proposal request preview (2026-12-17)
    # Private and clearly labelled: two replayed fixture requests (SOS, Kepler), never fetched or checked live. Drafts
    # go to their own store beside outreach.db (proposal_preview.db), so they never join the Leads list, and no route
    # here can accept, schedule or send one. Drafting uses the existing free offline writer only (no AI call).
    preview_stores: dict[str, Any] = {}

    def preview_store() -> Any:
        from gambit.outreach.review_drafts import ReviewDraftStore
        path = str(store().path.with_name(PREVIEW_DB_FILENAME))
        if path not in preview_stores:
            preview_stores[path] = ReviewDraftStore(path)
        return preview_stores[path]

    def preview_draft(owner: str, key: str) -> dict[str, Any] | None:
        """This owner's preview draft for ``key``: the newest run whose service names it ("preview:<key>")."""
        pstore = preview_store()
        for run in pstore.runs(owner):
            if run["inputs"].get("extra_words") == [f"preview:{key}"]:
                drafts = pstore.drafts(owner, run["id"])
                if drafts:
                    return drafts[-1]
        return None

    def draft_once(owner: str, key: str, started: float, save: Callable[[Any], None]) -> None:
        """The one draft path for both routes (review_drafts): claim (owner, key) with a token, then write through the
        claim, so every row checks it in the database. A press that finds the claim held, or a draft already saved,
        gets the normal "already waiting" result. A press whose request was deleted, or whose claim was taken over,
        saves nothing. A save that fails removes what it wrote and releases its own claim, so the request can be
        drafted again; it never touches a newer press's claim."""
        from gambit.outreach.proposal_manual import QuoteNotKept, SubjectNotKept
        from gambit.outreach.review_drafts import ClaimLost
        pstore = preview_store()
        try:
            token = pstore.claim(owner, key, started)
        except ClaimLost:
            flash("This request was removed, so nothing was drafted. Nothing was saved or sent.")
            return
        if token is None or preview_draft(owner, key) is not None:
            if token is not None:
                pstore.abandon(owner, key, token)
            flash("A draft for this request is already waiting for your review.")
            return
        try:
            save(pstore.claimed(owner, key, token))
        except ClaimLost:
            log.info("Proposal draft: the press lost its claim (taken over or deleted), so it saved nothing")
            pstore.abandon(owner, key, token)
            flash("This request changed while the draft was being saved, so this press saved nothing. Nothing was sent.")
            return
        except QuoteNotKept:
            log.info("Proposal draft: the draft did not carry the quote intact, so it saved nothing")
            pstore.abandon(owner, key, token)
            flash("The draft could not show your quote exactly as posted, so nothing was saved or sent. Start over and "
                  "enter a shorter exact excerpt from the posting.")
            return
        except SubjectNotKept:
            log.info("Proposal draft: the draft did not use the buyer's required subject exactly, so it saved nothing")
            pstore.abandon(owner, key, token)
            flash("The draft could not use the buyer's required subject exactly as written, so nothing was saved or "
                  "sent.")
            return
        except Exception:
            log.exception("Proposal draft: the save failed, so the request can be drafted again")
            pstore.abandon(owner, key, token)
            flash("The draft could not be saved. Nothing was sent; try Draft for review again.")
            return
        flash("Draft saved for your review. Nothing was sent or queued.")

    @app.get("/work/outreach/proposal-preview", endpoint="work_outreach_proposal_preview")
    def work_outreach_proposal_preview() -> Any:
        from gambit.outreach.proposal_fixtures import PREVIEW, REPLAY_DATE
        from gambit.outreach.proposal_requests import lead_card, qualify
        owner = guard()
        ensure_csrf()
        items = []
        for request_ in PREVIEW:
            result = qualify(request_, REPLAY_DATE)
            items.append({"key": request_.key, "card": lead_card(request_), "status": result.status,
                          "may_draft": result.may_draft, "open_label": result.open_label,
                          "instruction": request_.direct_proposals.excerpt,
                          "instruction_url": request_.direct_proposals.url or request_.contact_evidence_url,
                          "problems": [c.reason for c in result.problems()], "notes": list(request_.notes),
                          "draft": preview_draft(owner, request_.key)})
        return framed("work_outreach_proposal_preview.html", page="work", items=items,
                      has_sender=store().sender(owner) is not None, notice=session.pop("outreach_notice", None))

    @app.post("/work/outreach/proposal-preview/<key>/draft", endpoint="work_outreach_proposal_draft")
    def work_outreach_proposal_draft(key: str) -> Any:
        from gambit.outreach.proposal_fixtures import PREVIEW, PREVIEW_OFFERS, REPLAY_DATE
        from gambit.outreach.proposal_requests import designated_emails, qualify
        owner = post_guard()
        started = preview_store().seconds()   # before anything is read: a deletion after this stops the press
        request_ = next((r for r in PREVIEW if r.key == key), None)
        if request_ is None:
            abort(404)
        back = redirect(url_for("work_outreach_proposal_preview"), 303)
        if not qualify(request_, REPLAY_DATE).may_draft or not designated_emails(request_):
            log.info("Proposal preview: drafting refused for a request that needs review")
            flash(f"{request_.buyer} needs review, so it cannot be drafted. Nothing was saved or sent.")
            return work_outreach_proposal_preview(), 409   # the page itself, with the reason
        sender = store().sender(owner)
        if sender is None:
            flash("Save your sender details on Leads first, then draft. Nothing was saved or sent.")
            return back
        service, quote = PREVIEW_OFFERS[key]
        draft_once(owner, key, started,
                   lambda claimed: save_review_draft(claimed, owner, sender, request_, key, service, quote,
                                                     f"{REPLAY_DATE.isoformat()}T00:00:00Z"))
        return back

    def save_review_draft(pstore: Any, owner: str, sender: dict[str, Any], request_: Any, key: str, service: str,
                          quote: str, seen_at: str, keep_quote: bool = False, write: Any = None,
                          keep_subject: str = "") -> None:
        """One draft for human review in the preview store, never in Leads: the free offline writer only (no AI call,
        nothing metered), saved as proposed or held; nothing is queued, scheduled or sent. A quote, when given, is
        the buyer's own words from the request and is attributed to the posted request. ``pstore`` is the store as
        this press's claim sees it: every row is written only while the claim holds (draft_once cleans up).
        With ``keep_quote`` (a manually entered request, 2026-12-17) the draft is written only if its text carries
        the quote exactly as entered; otherwise QuoteNotKept is raised before the draft row, so nothing is kept.
        ``write`` (manual requests only) replaces the general free writer; the copy checks still decide the status.
        With ``keep_subject`` (a buyer's required subject, 2026-12-18) the draft is written only if its subject is
        exactly that text; otherwise SubjectNotKept is raised before the draft row, so nothing is kept."""
        from gambit.outreach.buyers import ANYWHERE
        from gambit.outreach.proposal_requests import designated_emails
        from gambit.outreach.qualify import Decision, EvidenceItem
        inputs = RunInputs(service=service, cities=(ANYWHERE,), zips=(),
                           buyer_kind="other", extra_words=(f"preview:{key}",),
                           next_step="a short call to confirm the scope", count=1)
        email_ = designated_emails(request_)[0]
        source = request_.direct_proposals.url or request_.source_url
        evidence = ([EvidenceItem("R1", "request", source, quote, seen_at)] if quote
                    else [EvidenceItem("R1", "request_link", source, request_.deliverable, seen_at)])
        decision = Decision("qualified", f"Published request: {request_.deliverable}", demand_level="fit",
                            contact_email=email_, email_status="published", next_action="Email them",
                            evidence=evidence)
        deps = replace(deps_for(owner), writer=None)   # the free offline writer only: no AI call, nothing metered
        run_id = pstore.create_run(owner, inputs)
        pid = pstore.add_prospect(owner, run_id, request_.buyer, email_.split("@", 1)[1], request_.source_url,
                                  "published_request", decision)
        if pid is None:
            raise RuntimeError("This owner already has a prospect with that proposal email.")
        runs.make_draft(owner, run_id, pstore.prospect(owner, pid), sender, inputs,
                        store=(_KeepsQuote(pstore, quote if keep_quote else "", keep_subject)
                               if (keep_quote and quote) or keep_subject else pstore), deps=deps,
                        meter=runs._Meter(owner, deps), **({"write": write} if write else {}))
        pstore.update_run(owner, run_id, status="done", qualified=1, drafted=1)

    class _KeepsQuote:
        """The claimed store, except that a draft whose body does not carry ``quote`` intact (in quotation
        marks, exactly as entered), or whose subject is not ``subject`` exactly, is refused before it is written.
        Either may be empty (not checked). Everything else passes through."""

        def __init__(self, inner: Any, quote: str, subject: str = "") -> None:
            self._inner, self._quote, self._subject = inner, quote, subject

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def add_draft(self, owner: str, run_id: int, prospect_id: int, subject: str, body: str, *args: Any,
                      **kwargs: Any) -> Any:
            from gambit.outreach.proposal_manual import QuoteNotKept, SubjectNotKept, quoted
            if self._quote and quoted(self._quote) not in body:
                raise QuoteNotKept()
            if self._subject and subject != self._subject:
                raise SubjectNotKept()
            return self._inner.add_draft(owner, run_id, prospect_id, subject, body, *args, **kwargs)

    # ------------------------------------------------------------------ one manually entered request (2026-12-17)
    # Phase 2: the signed-in user types in one real public request. Solwise never fetches the source; the user opens it
    # and confirms the deadline and proposal email (and the remote, project and individual terms) against the posting,
    # saved with the time as user-confirmed evidence. The existing checks decide; only a qualifying request offers
    # Draft for review, which saves one draft to the preview store (never Leads). No route here approves, queues or sends.
    manual_stores: dict[str, Any] = {}

    def manual_store() -> Any:
        from gambit.outreach.proposal_manual import MANUAL_DB_FILENAME, ManualRequestStore
        path = str(store().path.with_name(MANUAL_DB_FILENAME))
        if path not in manual_stores:
            manual_stores[path] = ManualRequestStore(path)
        return manual_stores[path]

    def manual_view(owner: str, form: dict[str, Any] | None = None, errors: list[str] | None = None) -> Any:
        from gambit.outreach.proposal_context import TARGETS
        from gambit.outreach.proposal_discovery import EVIDENCE
        from gambit.outreach.proposal_manual import CONFIRMATIONS, TIME_ZONES, assess, today
        ensure_csrf()
        entry = manual_store().get(owner)
        view = assess(entry, today(), **source_checks(owner, entry)) if entry else None
        draft = preview_draft(owner, view["request"].key) if view else None
        return framed("work_outreach_proposal_request.html", page="work", entry=entry, view=view, draft=draft,
                      confirmations=CONFIRMATIONS, context_targets=TARGETS, evidence_labels=EVIDENCE, time_zones=TIME_ZONES, form=form or {}, errors=errors or [],
                      has_sender=store().sender(owner) is not None, notice=session.pop("outreach_notice", None))

    @app.get("/work/outreach/proposal-request", endpoint="work_outreach_proposal_request")
    def work_outreach_proposal_request() -> Any:
        return manual_view(guard())

    @app.post("/work/outreach/proposal-request", endpoint="work_outreach_proposal_request_save")
    def work_outreach_proposal_request_save() -> Any:
        from gambit.outreach.proposal_manual import parse_form
        owner = post_guard()
        fields, errors = parse_form(request.form)
        if errors:
            return manual_view(owner, fields, errors), 400
        if not manual_store().add(owner, fields):
            flash("You already have a request here. Start over to enter a different one. Nothing was changed.")
        else:
            flash("Request saved. Open the source and confirm the details against the posting.")
        return redirect(url_for("work_outreach_proposal_request"), 303)

    # Each form names the request it was shown for (review, 2026-12-17): a press from a stale tab, made after that
    # request was replaced or removed, changes nothing. Its confirmations never reach a request the user did not see.
    STALE_REQUEST = ("This request changed in another tab or window, so nothing was saved or sent. Reload the page "
                     "and check the request shown before you try again.")

    def source_checks(owner: str, entry: dict[str, Any]) -> dict[str, Any]:
        """What the request was taken from, read again now (2026-12-19): the verified-list record, the listing saved
        from a search, and the approved facts the match relied on."""
        from gambit.outreach.proposal_match import Capabilities, facts_no_longer_approved
        return {"list_changed": list_changed(entry), "found_changed": found_changed(owner, entry),
                "found_read_on": found_read_on(owner, entry),
                "facts_removed": tuple(facts_no_longer_approved(entry["fields"],
                                                                Capabilities.from_sender(store().sender(owner))))}

    def found_changed(owner: str, entry: dict[str, Any]) -> bool:
        """True when the request was taken from a search and that saved listing changed, left or is malformed."""
        from gambit.outreach.proposal_match import FOUND_KEY, FOUND_VERSION
        fields = entry["fields"]
        if FOUND_KEY not in fields and FOUND_VERSION not in fields:
            return False
        key, version = fields.get(FOUND_KEY), fields.get(FOUND_VERSION)
        if not (isinstance(key, str) and isinstance(version, str) and re.fullmatch(r"[0-9a-f]{12}", version)
                and re.fullmatch(r"f-[0-9a-f]{14}", key)):
            return True
        saved = found_store().get(owner, key)
        return saved is None or saved.version != version

    def found_read_on(owner: str, entry: dict[str, Any]) -> str:
        """The oldest read time of a found listing's evidence when it is older than FOUND_STALE_DAYS, else ""."""
        from datetime import datetime, timedelta, timezone as tz
        from gambit.outreach.proposal_manual import FOUND_STALE_DAYS
        from gambit.outreach.proposal_match import FOUND_KEY
        key = entry["fields"].get(FOUND_KEY)
        saved = found_store().get(owner, key) if isinstance(key, str) else None
        times = []
        for fact in (saved.evidence.values() if saved else ()):
            try:
                times.append(datetime.strptime(fact.checked_at, "%Y-%m-%d %H:%M UTC").replace(tzinfo=tz.utc))
            except ValueError:
                continue
        if times and datetime.now(tz.utc) - min(times) > timedelta(days=FOUND_STALE_DAYS):
            return min(times).strftime("%Y-%m-%d %H:%M UTC")
        return ""

    def list_changed(entry: dict[str, Any]) -> bool:
        """True when the request was taken from the verified list and that record is no longer the same
        (2026-12-18). Requests typed in by hand, or saved before the record identity was kept, never read the list."""
        from gambit.outreach.proposal_discovery import changed_since_taken, taken_from_list
        fields = entry["fields"]
        return taken_from_list(fields) and changed_since_taken(fields, discovery_catalog())

    def stale_request(owner: str) -> Any:
        log.info("Manual proposal request: a press for a request that is no longer shown changed nothing")
        flash(STALE_REQUEST)
        return manual_view(owner), 409

    def shown_request(owner: str, request_id: str) -> dict[str, Any] | None:
        """The owner's request, only when it is the one this form was shown for."""
        entry = manual_store().get(owner)
        return entry if entry is not None and request_id and entry["id"] == request_id else None

    @app.post("/work/outreach/proposal-request/confirm", endpoint="work_outreach_proposal_request_stale")
    @app.post("/work/outreach/proposal-request/draft", endpoint="work_outreach_proposal_request_stale")
    @app.post("/work/outreach/proposal-request/remove", endpoint="work_outreach_proposal_request_stale")
    def work_outreach_proposal_request_stale() -> Any:
        """A form that does not name its request (a page from before this check): refused, nothing changes."""
        return stale_request(post_guard())

    @app.post("/work/outreach/proposal-request/<request_id>/confirm", endpoint="work_outreach_proposal_request_confirm")
    def work_outreach_proposal_request_confirm(request_id: str) -> Any:
        from gambit.outreach.proposal_manual import CONFIRMATIONS, recheck_due, today
        owner = post_guard()
        entry = shown_request(owner, request_id)
        if entry is None:
            return stale_request(owner)
        names = {name for name in CONFIRMATIONS if request.form.get(name) == "yes"}
        if not entry["fields"].get("quote"):
            names.discard("quote")   # nothing to confirm without a quote
        if not recheck_due(entry, today()):
            names.discard("recheck")   # a recheck counts only once its date has arrived (2026-12-18)
        if not manual_store().confirm(owner, request_id, names):   # replaced since it was read: nothing saved
            return stale_request(owner)
        flash("Your confirmations are saved. Nothing was sent.")
        return redirect(url_for("work_outreach_proposal_request"), 303)

    @app.post("/work/outreach/proposal-request/<request_id>/draft", endpoint="work_outreach_proposal_request_draft")
    def work_outreach_proposal_request_draft(request_id: str) -> Any:
        from gambit.outreach.proposal_manual import assess, manual_write, today
        owner = post_guard()
        started = preview_store().seconds()   # before the request is read: Start over after this stops the press
        entry = shown_request(owner, request_id)
        if entry is None:
            return stale_request(owner)
        view = assess(entry, today(), **source_checks(owner, entry))   # read again here, not trusted from the page
        back = redirect(url_for("work_outreach_proposal_request"), 303)
        if not view["may_draft"]:
            log.info("Manual proposal request: drafting refused for a request that needs review")
            flash(f"{entry['fields']['buyer']} needs review, so it cannot be drafted. Nothing was saved or sent.")
            return manual_view(owner), 409
        sender = store().sender(owner)
        if sender is None:
            flash("Save your sender details on Leads first, then draft. Nothing was saved or sent.")
            return back
        key = view["request"].key   # "manual-<request_id>": Start over of this request fences this press (draft_once)
        scope = entry["fields"]["scope"]
        subject = entry["fields"].get("subject") or ""   # the buyer's required subject, from the verified list
        draft_once(owner, key, started,
                   lambda claimed: save_review_draft(claimed, owner, sender, view["request"], key,
                                                     scope[:1].lower() + scope[1:],
                                                     entry["fields"].get("quote") or "", entry["created_at"],
                                                     keep_quote=True, keep_subject=subject,
                                                     write=lambda packet: manual_write(
                                                         packet, buyer=entry["fields"]["buyer"], scope=scope,
                                                         subject=subject, prefer=tuple(
                                                             t for t in entry["fields"].get("match_facts") or []
                                                             if isinstance(t, str)))))
        # 2026-12-19: the source may have changed while the draft was prepared. Read it again before showing success;
        # if it changed, the draft just saved is removed and the request is held.
        after = assess(entry, today(), **source_checks(owner, entry))
        if not after["may_draft"]:
            preview_store().forget(owner, key)
            log.info("Manual proposal request: the source changed while drafting; the draft was removed")
            flash("The source changed while the draft was prepared, so the draft was removed. Nothing was sent.")
            return manual_view(owner), 409
        return back

    @app.post("/work/outreach/proposal-request/<request_id>/remove", endpoint="work_outreach_proposal_request_remove")
    def work_outreach_proposal_request_remove(request_id: str) -> Any:
        owner = post_guard()
        # Only the request this form was shown for, matched on owner and request id: a stale Start over never removes
        # a newer request. Then its draft, claim and any save under way, in one transaction that also stops a press
        # that began before this one (review_drafts).
        if shown_request(owner, request_id) is None or not manual_store().delete(owner, request_id):
            return stale_request(owner)
        preview_store().forget(owner, f"manual-{request_id}")
        flash("The request and its draft were removed. Nothing was sent.")
        return redirect(url_for("work_outreach_proposal_request"), 303)

    # ------------------------------------------------------------------ résumé reader (2026-12-18)
    # A pasted résumé (no upload, fetch or AI call), its short experience bullets as exact excerpts, and the user's
    # decision on each. Only Approve adds an excerpt to the sender facts, once; pending and rejected excerpts never
    # reach the draft writer. Every form names the résumé it was shown for, so a stale tab changes nothing.
    resume_stores: dict[str, Any] = {}

    def resume_store() -> Any:
        from gambit.outreach.resume_reader import RESUME_DB_FILENAME, ResumeStore
        path = str(store().path.with_name(RESUME_DB_FILENAME))
        if path not in resume_stores:
            resume_stores[path] = ResumeStore(path)
        return resume_stores[path]

    def resume_review(owner: str, sender: dict[str, Any] | None) -> dict[str, Any] | None:
        from gambit.outreach.resume_relevance import review_resume
        saved = resume_store().get(owner)
        if not saved:
            return None
        return review_resume(saved, profile_store().profile(owner) or {}, profile_store().services(owner), sender or {})

    def review_excerpt(owner: str, resume_id: str, excerpt_id: str) -> dict[str, Any] | None:
        reader = resume_store()
        existing = reader.excerpt(owner, resume_id, excerpt_id)
        if existing:
            return existing
        # Recompute on the server. No posted wording, offsets or profile from another owner are trusted.
        resume = resume_review(owner, store().sender(owner))
        if resume and resume["id"] == resume_id:
            for row in resume["excerpts"]:
                if row.get("passage") and row["id"] == excerpt_id:
                    reader.remember_passage(owner, resume_id, row)
                    return reader.excerpt(owner, resume_id, excerpt_id)
        return None

    def resume_view(owner: str, form: dict[str, Any] | None = None, errors: list[str] | None = None,
                    review: dict[str, Any] | None = None) -> Any:
        from gambit.outreach.resume_reader import MAX_RESUME_CHARS
        from gambit.outreach.resume_upload import MAX_UPLOAD_BYTES
        ensure_csrf()
        sender = store().sender(owner)
        return framed("work_outreach_resume.html", page="work", resume=resume_review(owner, sender), website=(sender or {}).get("website"),
                      facts=[f for f in (sender or {}).get("facts", []) if f.get("source") == "resume"],
                      approved_texts=[f["text"] for f in (sender or {}).get("facts", []) if f.get("approved")],
                      sender_texts=[f["text"] for f in (sender or {}).get("facts", [])], max_facts=MAX_FACTS,
                      has_sender=sender is not None, form=form or {}, errors=errors or [], review=review,
                      max_chars=MAX_RESUME_CHARS, max_mb=MAX_UPLOAD_BYTES // (1024 * 1024),
                      notice=session.pop("outreach_notice", None))

    RESUME_STALE = ("This résumé changed in another tab or window, so nothing was saved. Reload the page and check "
                    "the excerpt shown before you try again.")

    def resume_stale(owner: str) -> Any:
        log.info("Résumé reader: a press for a résumé or excerpt that is no longer shown changed nothing")
        flash(RESUME_STALE)
        return resume_view(owner), 409

    @app.get("/work/outreach/resume", endpoint="work_outreach_resume")
    def work_outreach_resume() -> Any:
        return resume_view(guard())

    @app.post("/work/outreach/resume", endpoint="work_outreach_resume_save")
    def work_outreach_resume_save() -> Any:
        from gambit.outreach.resume_reader import MAX_RESUME_CHARS
        owner = post_guard()
        body = str(request.form.get("resume") or "")
        problem = resume_text_problem(body)
        if problem:
            return resume_view(owner, {"resume": body[:MAX_RESUME_CHARS]}, [problem]), 400
        if not resume_store().add(owner, body):
            flash("You already have a résumé here. Delete it first to paste a different one. Nothing was changed.")
        else:
            flash("Résumé saved. Nothing is approved until you press Approve on an excerpt.")
        return redirect(url_for("work_outreach_resume"), 303)

    def resume_text_problem(body: str) -> str | None:
        from gambit.outreach.resume_reader import MAX_RESUME_CHARS
        if not body.strip():
            return "Paste the text of your résumé."
        if len(body) > MAX_RESUME_CHARS:
            return f"Paste up to {MAX_RESUME_CHARS:,} characters."
        return None

    @app.post("/work/outreach/resume/upload", endpoint="work_outreach_resume_upload")
    def work_outreach_resume_upload() -> Any:
        """Read a PDF or .docx on this computer and show its text for review. Nothing is saved here: the file is read
        into memory, its text extracted, and the bytes dropped; Save (or Replace) on the review form stores the text."""
        from gambit.outreach.resume_reader import MAX_RESUME_CHARS
        from gambit.outreach.resume_upload import MAX_UPLOAD_BYTES, UploadRefused, read_upload
        owner = post_guard()
        upload = request.files.get("file")
        filename = str(getattr(upload, "filename", "") or "")
        try:
            data = upload.stream.read(MAX_UPLOAD_BYTES + 1) if upload else b""
        finally:
            if upload:
                upload.close()
        try:
            text = read_upload(filename, data, MAX_RESUME_CHARS)
        except UploadRefused as refused:
            log.info("Résumé reader: an upload was not read (%s)", refused.code)
            unchanged = " Your saved résumé was not changed." if resume_store().get(owner) else ""
            return resume_view(owner, errors=[refused.message + unchanged]), 400
        finally:
            del data
        name = filename.replace("\\", "/").rsplit("/", 1)[-1][:80] or "your file"
        return resume_view(owner, review={"text": text, "filename": name})

    @app.post("/work/outreach/resume/<resume_id>/replace", endpoint="work_outreach_resume_replace")
    def work_outreach_resume_replace(resume_id: str) -> Any:
        owner = post_guard()
        current = resume_store().get(owner)
        if current is None or current["id"] != resume_id:
            return resume_stale(owner)
        body = str(request.form.get("resume") or "")
        problem = resume_text_problem(body)
        if problem:
            return resume_view(owner, errors=[problem], review={"text": body, "filename": "your text"}), 400
        if request.form.get("confirm") != "yes":
            flash("Tick the box to confirm. Your résumé was not changed.")
            return resume_view(owner, review={"text": body, "filename": "your text"}), 400
        if not resume_store().replace(owner, resume_id, body):
            return resume_stale(owner)
        flash("Résumé replaced. Nothing is approved until you press Approve on an excerpt. Approved excerpts from "
              "before stay as sender facts.")
        return redirect(url_for("work_outreach_resume"), 303)

    @app.post("/work/outreach/resume/<resume_id>/excerpts/<excerpt_id>/approve", endpoint="work_outreach_resume_approve")
    def work_outreach_resume_approve(resume_id: str, excerpt_id: str) -> Any:
        owner = post_guard()
        found = review_excerpt(owner, resume_id, excerpt_id)
        if found is None:
            return resume_stale(owner)
        outcome: dict[str, str] = {}

        def add_once(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
            # One fact per excerpt: approving it again, or an excerpt already typed in word for word, adds nothing.
            for fact in facts:
                if fact.get("excerpt_id") == excerpt_id or fact.get("text") == found["text"]:
                    if not fact.get("approved"):
                        # Explicit approval of the exact displayed excerpt also restores a paused fact.
                        fact.update(approved=True, source="resume", excerpt_id=excerpt_id)
                        fact.pop("suggested", None)
                        outcome["result"] = "added"
                    else:
                        outcome["result"] = "exists"
                    return facts
            if len(facts) >= MAX_FACTS:
                outcome["result"] = "full"
                return facts
            used = {int(f["id"][1:]) for f in facts if str(f.get("id", "")).startswith("S") and f["id"][1:].isdigit()}
            outcome["result"] = "added"
            return [*facts, {"id": f"S{max(used, default=0) + 1}", "text": found["text"], "approved": True,
                             "source": "resume", "excerpt_id": excerpt_id}]

        if store().edit_sender_facts(owner, add_once) is None:
            flash("Save your sender details on Leads first, then approve an excerpt. Nothing was saved.")
            return redirect(url_for("work_outreach_resume"), 303)
        if outcome["result"] == "full":
            flash(f"You already have {MAX_FACTS} sender facts. Remove one first. Nothing was saved.")
            return redirect(url_for("work_outreach_resume"), 303)
        resume_store().decide(owner, resume_id, excerpt_id, "approved")
        flash("Approved and saved as a sender fact, exactly as pasted. Nothing was sent." if outcome["result"] == "added"
              else "That excerpt is already one of your sender facts, so nothing was added.")
        return redirect(url_for("work_outreach_resume"), 303)

    @app.post("/work/outreach/resume/<resume_id>/excerpts/<excerpt_id>/reject", endpoint="work_outreach_resume_reject")
    def work_outreach_resume_reject(resume_id: str, excerpt_id: str) -> Any:
        owner = post_guard()
        found = review_excerpt(owner, resume_id, excerpt_id)
        if found is None or found["status"] == "approved":   # an approved excerpt is removed as a fact, below
            return resume_stale(owner)
        resume_store().decide(owner, resume_id, excerpt_id, "rejected")
        flash("Rejected. It will not be used in any email.")
        return redirect(url_for("work_outreach_resume"), 303)

    @app.post("/work/outreach/resume/<resume_id>/delete", endpoint="work_outreach_resume_delete")
    def work_outreach_resume_delete(resume_id: str) -> Any:
        owner = post_guard()
        current = resume_store().get(owner)
        if current is None or current["id"] != resume_id:
            return resume_stale(owner)
        if request.form.get("confirm") != "yes":
            flash("Tick the box to confirm. Nothing was deleted.")
            return resume_view(owner), 400
        if not resume_store().delete(owner, resume_id):
            return resume_stale(owner)
        flash("The résumé and its pending and rejected excerpts were deleted. Approved excerpts stay as sender facts "
              "until you remove them.")
        return redirect(url_for("work_outreach_resume"), 303)

    @app.post("/work/outreach/resume/facts/<fact_id>/remove", endpoint="work_outreach_resume_fact_remove")
    def work_outreach_resume_fact_remove(fact_id: str) -> Any:
        owner = post_guard()
        removed: dict[str, Any] = {}

        def drop(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
            keep = []
            for f in facts:
                if f.get("id") == fact_id and f.get("source") == "resume" and not removed:
                    removed.update(f)
                else:
                    keep.append(f)
            return keep

        store().edit_sender_facts(owner, drop)
        if not removed:   # only a fact approved from the résumé is removed here; typed facts are edited on Leads
            return resume_stale(owner)
        current = resume_store().get(owner)
        if current and removed.get("excerpt_id"):
            resume_store().decide(owner, current["id"], removed["excerpt_id"], "pending")
        flash("Removed. Future drafts will not use it; drafts already saved keep their text. Nothing was sent.")
        return redirect(url_for("work_outreach_resume"), 303)

    def sender_facts_from_form(owner: str, lines: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Preserve service links, exact résumé text and decisions made in Supporting facts.

        Save approves new lines and new website suggestions. It never reactivates unchanged paused facts.
        """
        stored = (store().sender(owner) or {}).get("facts", [])
        unused = list(stored)
        kept = []
        last = max((int(f["id"][1:]) for f in stored if str(f.get("id", "")).startswith("S")
                    and f["id"][1:].isdigit()), default=0)
        for line in lines:
            match = next((f for f in unused if " ".join(f["text"].split()) == line), None)
            if match is not None:
                unused.remove(match)
                if match.pop("suggested", False):
                    match["approved"] = True
                kept.append(match)
            else:
                last += 1
                kept.append({"id": f"S{last}", "text": line, "approved": True})
        return kept, [f for f in unused if f.get("source") == "resume"]

    # ------------------------------------------------------------------ verified requests to choose from (2026-12-18)
    # Phase 3: a hand-kept file of requests verified against the buyers' postings (proposal_discovery.json beside
    # outreach.db). The list is read only; Take into review copies one record into the owner's Phase 2 request and
    # confirms nothing, so every Phase 2 confirmation and check still applies. Nothing here fetches, drafts or sends.
    def discovery_catalog() -> Any:
        from gambit.outreach.proposal_discovery import DISCOVERY_FILENAME, load
        return load(store().path.with_name(DISCOVERY_FILENAME))

    def discovery_view(owner: str) -> Any:
        from gambit.outreach.proposal_context import TARGETS
        from gambit.outreach.proposal_discovery import EVIDENCE, view
        from gambit.outreach.proposal_manual import today
        ensure_csrf()
        catalog = discovery_catalog()
        mine = manual_store().get(owner)
        on = today()
        return framed("work_outreach_proposal_discovery.html", page="work", catalog=catalog, evidence_labels=EVIDENCE,
                      context_targets=TARGETS,
                      items=[view(r, on) for r in catalog.requests],
                      in_review=mine["fields"].get("source_url") if mine else None,
                      notice=session.pop("outreach_notice", None))

    @app.get("/work/outreach/proposal-discovery", endpoint="work_outreach_proposal_discovery")
    def work_outreach_proposal_discovery() -> Any:
        return discovery_view(guard())

    @app.post("/work/outreach/proposal-discovery/<key>/take", endpoint="work_outreach_proposal_discovery_take")
    def work_outreach_proposal_discovery_take(key: str) -> Any:
        from gambit.outreach.proposal_discovery import is_open
        from gambit.outreach.proposal_manual import today
        owner = post_guard()
        found = discovery_catalog().find(key)
        if found is None or request.form.get("version") != found.version:
            log.info("Proposal discovery: a take for a record that changed or left the list took nothing")
            flash("This request changed or left the list since the page was loaded, so nothing was taken. Check the "
                  "request shown before you try again.")
            return discovery_view(owner), 409
        if not is_open(found, today()):
            flash(f"{found.fields['buyer']} is closed, so it cannot be taken into review. Nothing was saved.")
            return discovery_view(owner), 409
        if not manual_store().add(owner, found.handoff()):
            flash("You already have a request in review. Start over there to take a different one. Nothing was "
                  "changed.")
        else:
            flash("Taken into review. Open the source and confirm each detail against the posting yourself: nothing "
                  "was confirmed for you, and nothing was sent.")
        return redirect(url_for("work_outreach_proposal_request"), 303)

    # Search and match (2026-12-19): saved requests, then curated sources, then the wider web, only on the user's
    # press. Matching reads this owner's approved facts only; nothing is sent, queued or scheduled from here.
    found_stores: dict[str, Any] = {}

    def found_store() -> Any:
        from gambit.outreach.proposal_sources import FOUND_DB_FILENAME, FoundStore
        path = str(store().path.with_name(FOUND_DB_FILENAME))
        if path not in found_stores:
            found_stores[path] = FoundStore(path)
        return found_stores[path]

    def match_encoder() -> dict[str, Any]:
        """The local semantic encoder for one search, loaded only when a search runs (never on a page load). Tests set
        PROPOSAL_ENCODER to a fake encoder; without it the pinned model is read from the data folder when it has
        been set up (scripts/setup_semantic_model.py), else matching ranks by shared words and says why."""
        from gambit.outreach.proposal_semantic import app_model_dir, local_encoder
        given = app.config.get("PROPOSAL_ENCODER")
        if given is not None:
            return {"encoder": given} if callable(given) else {"encoder": None, "encoder_note": str(given)}
        encoder, why = local_encoder(app_model_dir(store().path.parent))
        return {"encoder": encoder, "encoder_note": why}

    # 2026-12-19 (deployment): with GAMBIT_SEMANTIC_PRELOAD on (the production image sets it), the local model is read
    # from its folder once, in the background, when the server starts, so the first search after a restart does not
    # spend its time inside the tunnel's limit loading it. Nothing is downloaded (the model is read offline, as on a
    # search); a model that is missing or fails is reported in the log and the search falls back as before.
    if (os.environ.get("GAMBIT_SEMANTIC_PRELOAD", "").strip().lower() in ("1", "on", "true", "yes")
            and app.config.get("PROPOSAL_ENCODER") is None):
        def warm_up() -> None:
            from gambit.outreach.proposal_semantic import app_model_dir, local_encoder
            started = time.monotonic()
            try:
                encoder, why = local_encoder(app_model_dir(store().path.parent))
            except Exception as error:   # never stops the server; the first search tries again
                encoder, why = None, f"the semantic model failed to load ({type(error).__name__})"
            log.info("Proposal match: semantic ranking %s (%.1f s)", "ready" if encoder else f"not ready: {why}",
                     time.monotonic() - started)
        import threading
        threading.Thread(target=warm_up, name="semantic-warm-up", daemon=True).start()

    profile_stores: dict[str, Any] = {}

    def profile_store() -> Any:
        from gambit.outreach.business_profile import DB_FILENAME as PROFILE_DB, BusinessProfileStore
        path = str(store().path.with_name(PROFILE_DB))
        if path not in profile_stores:
            profile_stores[path] = BusinessProfileStore(path)
        return profile_stores[path]

    def profile_search_settings(owner: str, form: Any) -> tuple[Any, dict[str, Any]] | None:
        """The capabilities and saved settings for a posted-request search started from the business profile, or None
        (with the reason flashed) when the chosen services cannot be searched."""
        from gambit.outreach import business_profile as bp
        from gambit.web.profile_routes import overrides_from
        services = bp.selected(profile_store().services(owner), form.getlist("services"))
        if not services:
            flash("Choose at least one active service to search for.")
            return None
        profile = profile_store().profile(owner)
        if ((profile or {}).get("customers") or {}).get("opportunities") == "prospects":
            flash("Your profile says businesses to approach only. Change it under Ideal customers to search posted "
                  "projects. Nothing was searched.")
            return None
        configs = bp.configs_for(profile, services, overrides_from(form))
        sender = store().sender(owner)
        caps = bp.capabilities_for(sender, configs)
        if not caps.facts:   # 2026-12-19 review: the services' own words are never a capability without an approved fact
            flash("Approve at least one supporting fact first: matches use only your approved facts. Nothing was searched.")
            return None
        snap = bp.snapshot(configs, profile_store().revision(owner))
        snap["search_id"] = profile_store().record_search(owner, "posted", snap)
        return caps, snap

    def profile_caps_now(owner: str, last: dict[str, Any]) -> Any:
        from gambit.outreach import business_profile as bp
        ids = [str(s.get("service_id") or "") for s in last.get("services") or [] if isinstance(s, dict)]
        services = bp.selected(profile_store().services(owner), ids)
        if not services or len(services) != len([i for i in ids if i]):
            return None
        return bp.capabilities_for(store().sender(owner), bp.configs_for(profile_store().profile(owner), services))

    def match_view(owner: str, status: int = 200) -> Any:
        from gambit.outreach.match_page import arrange
        from gambit.outreach.proposal_match import Capabilities, target_count
        from gambit.outreach.proposal_sources import SOURCES
        ensure_csrf()
        caps = Capabilities.from_sender(store().sender(owner))
        mine, last = manual_store().get(owner), found_store().last(owner)
        return framed("work_outreach_proposal_match.html", page="work", caps=caps, last=last, view=arrange(last or {}),
                      sources=app.config.get("PROPOSAL_SOURCES") or SOURCES, proposed=found_store().proposed(owner),
                      target=target_count(),
                      web_ready=app.config.get("PROPOSAL_WEB_SEARCH") is not None,
                      in_review=mine["fields"].get("source_url") if mine else None,
                      notice=session.pop("outreach_notice", None)), status

    @app.get("/work/outreach/proposal-match", endpoint="work_outreach_proposal_match")
    def work_outreach_proposal_match() -> Any:
        return match_view(guard())

    # 2026-12-19 (deployment): at most PROPOSAL_MAX_SEARCHES (default 2) searches run at once, for everyone together.
    # The server has 2 CPUs; measured with the real model, 8 large searches at once took over a minute each, which
    # with page reading would pass the tunnel's limit (about 100 s) for all of them. A search past the limit is not
    # queued: it is answered at once with "try again shortly", and nothing is read, saved or sent.
    search_slots: dict[str, Any] = {}

    def search_slot() -> Any:
        if "slots" not in search_slots:
            import threading
            search_slots["slots"] = threading.BoundedSemaphore(int(app.config.get("PROPOSAL_MAX_SEARCHES") or 2))
        return search_slots["slots"]

    @app.post("/work/outreach/proposal-match/search", endpoint="work_outreach_proposal_match_search")
    def work_outreach_proposal_match_search() -> Any:
        owner = post_guard()
        slots = search_slot()
        if not slots.acquire(blocking=False):
            log.info("Proposal match: a search was turned away (the most searches at once are already running)")
            flash("Other searches are running right now. Try again in a minute. Nothing was sent.")
            return redirect(url_for("work_outreach_proposal_match"), 303)
        try:
            return run_match_search(owner)
        finally:
            slots.release()

    def run_match_search(owner: str) -> Any:
        from datetime import datetime, timezone as tz
        from gambit.outreach.proposal_manual import today
        from gambit.outreach.proposal_match import Capabilities, find_matches, saved_stage, to_payload
        from gambit.outreach.proposal_sources import (SEARCH_FETCH_SECONDS, SOURCES, curated_stage, site_fetch,
                                                      web_stage, within)
        caps = Capabilities.from_sender(store().sender(owner))
        profile_search = None
        if request.form.get("profile") == "1":   # 2026-12-19: searched from the business profile
            chosen = profile_search_settings(owner, request.form)
            if chosen is None:
                return redirect(url_for("work_outreach_profile_find"), 303)
            caps, profile_search = chosen
        found = found_store()
        # one time limit for all the reading in this search (cached pages are free), under the tunnel's limit
        fetch = found.fetcher(within(app.config.get("PROPOSAL_FETCH") or site_fetch,
                                     app.config.get("PROPOSAL_FETCH_SECONDS") or SEARCH_FETCH_SECONDS))
        stages = [saved_stage(discovery_catalog, lambda: found.saved(owner)),
                  curated_stage(fetch, app.config.get("PROPOSAL_SOURCES") or SOURCES),
                  web_stage(app.config.get("PROPOSAL_WEB_SEARCH"), fetch, found, owner)]
        out = find_matches(caps, stages, on=today(), **match_encoder())
        found.save(owner, [m.candidate for m in out.matches if m.candidate.origin in ("curated", "web")])
        payload = to_payload(out, datetime.now(tz.utc).strftime("%Y-%m-%d %H:%M UTC"))
        if profile_search is not None:
            payload["profile_search"] = profile_search
        found.remember(owner, payload)
        log.info("Proposal match: a search ran (%d matches, %d qualifying; ranking: %s, %s)", len(out.matches),
                 out.qualifying, out.ranking.method, out.ranking.note)   # semantic, or the fallback and why
        flash("Search finished. Nothing was sent." if caps else
              "Approve at least one sender fact first: matches use only your approved facts.")
        return redirect(url_for("work_outreach_proposal_match"), 303)

    @app.post("/work/outreach/proposal-match/take", endpoint="work_outreach_proposal_match_take")
    def work_outreach_proposal_match_take() -> Any:
        from gambit.outreach.proposal_discovery import is_open
        from gambit.outreach.proposal_manual import today
        from gambit.outreach.proposal_match import (MATCH_FACTS, Capabilities, cited_facts, eligibility, fit,
                                                    found_handoff, from_verified)
        owner = post_guard()
        key, origin, version = (request.form.get(n, "") for n in ("key", "origin", "version"))
        caps = Capabilities.from_sender(store().sender(owner))
        last_profile = (found_store().last(owner) or {}).get("profile_search")

        def profile_refusal(c: Any) -> str:
            """2026-12-19: a search from the profile is checked again against the profile as it is now, for list
            requests as for saved ones (review: list requests skipped this)."""
            if not last_profile:
                return ""
            from gambit.outreach.proposal_match import by_service
            now_caps = profile_caps_now(owner, last_profile)
            if now_caps is None:
                return ("The services this search used were archived or removed, so nothing was taken. Search again "
                        "from your business profile.")
            if by_service(c, today(), now_caps)[0].status == "blocked":
                return f"{c.buyer} is blocked for your services, so it cannot be taken into review. Nothing was saved."
            return ""

        if origin == "list":
            listed = discovery_catalog().find(key)
            if listed is None or listed.version != version or not is_open(listed, today()):
                flash("This request changed, closed or left the list since the search, so nothing was taken. Find "
                      "matches again.")
                return match_view(owner, 409)
            refusal = profile_refusal(from_verified(listed))
            if refusal:
                flash(refusal)
                return match_view(owner, 409)
            fields = {**listed.handoff(),
                      MATCH_FACTS: [r.fact.text for r in fit(from_verified(listed), caps)[1]][:3]}
        else:
            saved = found_store().get(owner, key)
            if saved is None or saved.version != version:
                flash("This listing changed or is no longer saved, so nothing was taken. Find matches again.")
                return match_view(owner, 409)
            checks = eligibility(saved, today())
            refusal = profile_refusal(saved)
            if refusal:
                flash(refusal)
                return match_view(owner, 409)
            if checks.status == "blocked":
                flash(f"{saved.buyer} is blocked, so it cannot be taken into review. Nothing was saved.")
                return match_view(owner, 409)
            fields = found_handoff(saved, caps, checks.review)
        # A match kept by meaning cites the approved facts the last search found close (this owner's own search).
        fields[MATCH_FACTS] = cited_facts(fields[MATCH_FACTS], found_store().last(owner), key, version, caps)
        if not manual_store().add(owner, fields):
            flash("You already have a request in review. Start over there to take a different one. Nothing was "
                  "changed.")
        else:
            flash("Taken into review. Open the source and confirm each detail against the posting yourself: nothing "
                  "was confirmed for you, and nothing was sent.")
        return redirect(url_for("work_outreach_proposal_request"), 303)

    @app.post("/work/outreach/sender", endpoint="work_outreach_sender")
    def work_outreach_sender() -> Any:
        owner = post_guard()
        f = request.form

        def field(name: str, limit: int = 200) -> str:
            return " ".join(str(f.get(name) or "").split())[:limit]

        lines = [" ".join(x.split()) for x in str(f.get("facts") or "").splitlines() if x.strip()]
        if len(lines) > MAX_FACTS or any(len(line) > 240 for line in lines):
            response = leads_page(owner, sender_error=(
                f"Use up to {MAX_FACTS} facts, each 240 characters or fewer. Your changes have not been saved."))
            response.status_code = 422
            return response
        alternatives = {}
        for key in ("business_name", "sender_name", "postal_address"):
            alt = field(f"{key}_alt")
            if alt and field(key):
                alternatives[field(key)] = alt
        kept, dropped = sender_facts_from_form(owner, lines)
        store().save_sender(owner, business_name=field("business_name"), sender_name=field("sender_name"),
                            postal_address=field("postal_address", 300), reply_to=field("reply_to", 254),
                            facts=kept, alternatives=alternatives)
        current = resume_store().get(owner) if dropped else None
        for fact in dropped:   # edited or deleted here: its excerpt goes back to Not reviewed, to approve again
            if current and fact.get("excerpt_id"):
                resume_store().decide(owner, current["id"], fact["excerpt_id"], "pending")
        store().confirm_profile(owner)
        flash("Sender details saved. Only approved facts can be used in emails.")
        back = session.pop("outreach_setup", None)   # 2026-12-13: write the email that asked for them, then back to it
        # review: only a recent Write email press, and only while that lead still exists; an old one is dropped
        if isinstance(back, dict) and str(back.get("prospect_id", "")).isdigit() and runs.sender_ready(store().sender(owner)) \
                and 0 <= time.time() - float(back.get("at") or 0) <= SETUP_MAX_AGE_SECONDS \
                and store().prospect(owner, int(back["prospect_id"])) is not None:
            pid = int(back["prospect_id"])
            return work_outreach_approve(pid, url_for("work_outreach_lead", prospect_id=pid) if back.get("lead") else "")
        return redirect(url_for("work_outreach"))

    @app.post("/work/outreach/website", endpoint="work_outreach_website")
    def work_outreach_website() -> Any:
        """Read the user's own website (round 2): suggest the service, buyers, next step and facts. Facts wait for Save."""
        owner = post_guard()
        if read_site_profile(owner, str(request.form.get("website") or "")) is not None:
            flash("Read your website. Review the details below. Suggestions only fill available fact slots.")
        return redirect(url_for("work_outreach"))

    def read_site_profile(owner: str, website: str, *, quick: bool = False) -> tuple[dict[str, Any], list[Any]] | None:
        """The owner's website read and saved as suggestions: (profile, pages), or None with the reason flashed."""
        from gambit.research.safe_fetch import FetchBlocked, check_url
        url = " ".join(website.split())[:300]
        if url and "://" not in url:
            url = "https://" + url
        if config.demo and not url.startswith("fixture://"):
            url = DEMO_SITE   # demo mode has no network: it reads the sample business site
        elif not config.demo:
            try:
                check_url(url)
            except FetchBlocked as blocked:
                flash(f"That website address cannot be read: {blocked.message}")
                return None
        deps = deps_for(owner)
        try:
            pages = read_own_site(url, deps.fetcher_factory)
        except FetchBlocked as blocked:
            flash(f"Your website could not be read: {blocked.message}")
            return None
        ask = None if deps.assessor is None else lambda text: runs._Meter(owner, deps).call(
            runs.PURPOSE_PROFILE, len(text) // 3 + 600, MAX_ANALYSIS_TOKENS, lambda: deps.assessor.analyze_site(text))
        try:
            prof = best_profile(pages, ask, quick=quick)
        except Exception as error:   # budget or provider trouble: fall back to the plain reading
            log.warning("Outreach site reading by AI failed (%s)", getattr(error, "code", type(error).__name__))
            prof = best_profile(pages, None)
        facts = prof.pop("facts")
        store().save_profile(owner, website=url, profile=prof, business_name=prof.get("business_name", ""), facts=facts)
        return prof, pages

    def find_from_site(owner: str, website: str) -> Any:
        """2026-12-21 (owner): a website address in, clients out. The site says what it sells and to whom; the search
        runs near the business when it gives an address, nationwide when it sells online. When the site leaves out
        something a search needs, the form comes back filled in and says what is missing."""
        got = read_site_profile(owner, website, quick=True)
        if got is None:
            session["outreach_form"] = {"service": " ".join(website.split())[:200]}
            return redirect(url_for("work_outreach"))
        prof, pages = got
        sells, buyers = prof["service"], ", ".join(prof["extra_words"])
        where = str(request.form.get("where") or "").strip()
        nationwide = request.form.get("scope") == "nationwide"
        if not where and not nationwide:
            where = "" if site_reading.sold_online(sells) else site_reading.home_place(pages)
            nationwide = not where and not site_reading.needs_a_place(sells)
        form = {"service": sells, "extra_words": buyers, "buyer_kind": prof["buyer_kind"] or guess_kind(sells, buyers),
                "next_step": prof.get("next_step") or DEFAULT_NEXT_STEP, "where": where,
                "scope": "nationwide" if nationwide else "", "count": request.form.get("count") or "10"}
        missing = ("what you sell" if not sells else "who buys from you" if not form["buyer_kind"] else
                   "where your buyers are" if not where and not nationwide else "")
        inputs = None
        if not missing:
            try:
                inputs = searchable(RunInputs.parse(form))
            except ValueError as error:
                flash(str(error))
        else:
            flash(f"Read your website, but it does not say {missing}. Add that below, then press Find buyers.")
        run_id = launch_run(owner, inputs) if inputs is not None else None
        if run_id is None:
            session["outreach_form"] = {k: str(v or "")[:200] for k, v in form.items()}
            return redirect(url_for("work_outreach"))
        who = ", ".join(w if w[1:2].isupper() else w[:1].lower() + w[1:] for w in inputs.kind.label.split(", "))   # keeps "IT"
        why = "" if prof["buyers_from"] == "named" else " (your website does not name its buyers, so these are likely ones)"
        flash(f"From your website: you sell {sells}. Looking for {who}{why}, "
              f"{'nationwide' if nationwide else 'around ' + where}. Not right? Change it under Leads and search again.")
        return redirect(url_for("work_outreach_run", run_id=run_id))

    @app.post("/work/outreach/runs", endpoint="work_outreach_run_start")
    def work_outreach_run_start() -> Any:
        owner = post_guard()
        typed = str(request.form.get("service") or "").strip()
        if WEBSITE_RE.fullmatch(typed):   # 2026-12-21: a website address is enough
            return find_from_site(owner, typed)
        # 2026-12-13 (Leads first run): finding buyers needs no sender details; Write email asks for them when needed
        sender = store().sender(owner) or {}
        prof = sender.get("profile") or {}
        if not prof.get("confirmed"):
            prof = {}   # the AI's picks are defaults only after the user pressed Save; until then the visible fields are used
        form = {k: request.form.get(k) for k in ("service", "cities", "zips", "where", "scope", "buyer_kind", "extra_words", "next_step", "count",
                                          "research", "budget")}
        form["service"] = form["service"] or prof.get("service") or ""
        form["extra_words"] = form["extra_words"] or ", ".join(prof.get("extra_words") or [])
        # 2026-12-13 (review): left empty, the kind of buyer comes from what they typed first, the saved profile second
        form["buyer_kind"] = form["buyer_kind"] or guess_kind(form["service"], form["extra_words"] or "") \
            or prof.get("buyer_kind") or ("other" if form["extra_words"] else "")
        form["next_step"] = form["next_step"] or prof.get("next_step") or DEFAULT_NEXT_STEP
        try:
            inputs = searchable(RunInputs.parse(form))
        except ValueError as error:
            flash(str(error))
            session["outreach_form"] = {k: str(v or "")[:200] for k, v in form.items()}
            if not form["buyer_kind"] or "Search options" in str(error):   # 2026-12-22: open the field the message asks for
                session["outreach_form"]["ask_buyers"] = "1"
            return redirect(url_for("work_outreach"))
        run_id = launch_run(owner, inputs)
        if run_id is None:
            session["outreach_form"] = {k: str(v or "")[:200] for k, v in form.items()}
            return redirect(url_for("work_outreach"))
        return redirect(url_for("work_outreach_run", run_id=run_id))

    def searchable(inputs: RunInputs) -> RunInputs:
        """2026-12-21: buyers in the user's own words become a real search of the business list. A free search whose
        words name no kind of business is refused here, instead of running and finding nothing."""
        from gambit.outreach import own_words
        if config.demo:   # the demo's fixed businesses answer any words
            return inputs
        inputs = own_words.resolve(inputs)
        if inputs.buyer_kind == "other" and not inputs.plan and not inputs.anywhere and not inputs.research_budget:
            raise ValueError("Solwise cannot tell which businesses to look for from "
                             f"\"{', '.join(inputs.extra_words)}\". Name kinds of business under Search options, such as "
                             "marketing agencies, dentists or plumbers.")
        return inputs

    def launch_run(owner: str, inputs: RunInputs, *, before_start: Callable[[int], None] | None = None) -> int | None:
        """Start a Leads search (the Leads form and, since 2026-12-19, the business profile). None, with the reason
        flashed, when it cannot start. ``before_start`` runs with the new run's id before its work begins."""
        lead_check = app.extensions.get("agency_lead_check")   # 2026-11-27: agency tiers (None without the paywall)
        refusal = lead_check(owner, inputs.count, store()) if lead_check is not None else None
        research_check = app.extensions.get("agency_research_check")   # 2026-12-21: the plan's monthly paid research
        if not refusal and research_check is not None and inputs.research_budget > 0:
            allowed, refusal = research_check(owner, inputs.research_budget, store())
            if not refusal:
                inputs = replace(inputs, research_budget=allowed)
        if refusal:
            flash(refusal)
            return None
        try:
            run_id = store().create_run(owner, inputs)
        except RunActive:
            flash("A run is already in progress. Wait for it to finish.")
            return None
        # 2026-12-13 (owner): Find buyers is free (no paid provider) unless this search's paid research was approved
        deps = runs.for_search(deps_for(owner), inputs)
        deps.known_clients = agency_clients()   # 2026-12-08 (integration): never research or pitch a current client
        if inputs.categories or inputs.plan:   # 2026-12-19: a profile search remembers why each business was found
            profiles = profile_store()   # resolved here: the run works in its own thread
            deps.attribute = lambda who, rid, cands: profiles.attribute(
                who, rid, {c.name.lower(): list(c.categories) for c in cands})
            deps.service_for = lambda who, rid, cand: profile_services(profiles.search_for_run(who, rid), cand.name)
        if before_start is not None:
            before_start(run_id)
        runner(owner, run_id, store(), deps)
        return run_id

    # 2026-12-19: the business profile pages, once launch_run (above) exists
    from gambit.web.profile_routes import register_profile_routes
    register_profile_routes(app, guard=guard, post_guard=post_guard, framed=framed, flash=flash, ensure_csrf=ensure_csrf,
                            store=store, profile_store=profile_store, resume_store=resume_store, launch_run=launch_run,
                            match_encoder=match_encoder, found_store=found_store, max_facts=MAX_FACTS)

    @app.get("/work/outreach/runs/<int:run_id>/events", endpoint="work_outreach_events")
    def work_outreach_events(run_id: int) -> Any:
        """The live feed (round 2): new events after ``after``, plus the run's status and counts. Reads the store only."""
        owner = guard()
        run = own_run(owner, run_id)
        try:
            after = max(0, int(request.args.get("after") or 0))
        except ValueError:
            after = 0
        leads = sum(1 for p in store().prospects(owner, run_id) if (p.get("details") or {}).get("lead"))
        response = jsonify({"status": run["status"], "message": run["message"], "wanted": RunInputs.from_dict(run["inputs"]).count,
                            "counts": {**{k: run[k] for k in ("found", "qualified", "held", "skipped", "drafted")}, "leads": leads},
                            "events": store().events(owner, run_id, after=after)})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/work/outreach/runs/<int:run_id>/delete", endpoint="work_outreach_run_delete")
    def work_outreach_run_delete(run_id: int) -> Any:
        owner = post_guard()
        run = own_run(owner, run_id)
        if store().delete_run(owner, run_id):
            flash("Deleted that search. Who you already emailed, and who unsubscribed, is still remembered.")
        elif run["status"] == "running":
            flash("That search is still running. Delete it when it finishes.")
        return redirect(url_for("work_outreach"))

    @app.post("/work/outreach/runs/delete-all", endpoint="work_outreach_run_delete_all")
    def work_outreach_run_delete_all() -> Any:
        owner = post_guard()
        n = store().delete_all_runs(owner)
        flash(f"Deleted {n} search{'es' if n != 1 else ''}. Who you already emailed, and who unsubscribed, is still remembered.")
        return redirect(url_for("work_outreach"))

    def dress(owner: str, run: dict[str, Any], inputs: RunInputs, sender: dict[str, Any], prospects: list[dict[str, Any]],
              drafts: list[dict[str, Any]]) -> dict[str, Any]:
        """What the cards need beyond the stored rows, for a search's results and (2026-12-22) one lead's page: each email
        as it will be received, what can still be researched, and research without unavailable addresses. Changes the
        given rows in place and returns the research coverage counts."""
        link, audit = unsubscribe_url(owner), audit_link(owner)
        by_id = {p["id"]: p for p in prospects}
        for d in drafts:
            of = by_id.get(d["prospect_id"], {})
            d["audit_url"] = audit({**of, "id": d["prospect_id"]})
            d["offers_audit"] = offers_audit(of)   # 2026-12-13 (Part 4): the choice
            d["rendered"] = render(sender, inputs, d, d["subject"], d["body"], unsubscribe_url=link(d["contact_email"] or ""),
                                   audit_url=d["audit_url"])
            d["details"] = of.get("details") or {}   # 2026-11-23: the lead's phone, address and background on its card
            d["decision"] = of.get("decision") or ""
        for p in prospects:
            p["can_research_contacts"] = can_research_contacts(p, run)
            p["can_research_website"] = run["status"] != "running" and p["decision"] != "skipped"
        panels = [panel for p in prospects if (panel := (p.get("details") or {}).get("contact_research"))]
        if panels:
            unavailable = store().unavailable_contacts(owner, {row["email"] for panel in panels
                                                               for row in panel["contacts"] if row["email"]})
            for panel in panels:
                panel["contacts"] = [row for row in panel["contacts"] if row["email"] not in unavailable]
        # review (2026-12-19): counted after unavailable addresses are removed, and never from stale research
        from gambit.outreach.website_discovery import coverage as research_coverage
        return research_coverage(prospects)

    def blocked_ids(owner: str, prospects: list[dict[str, Any]]) -> set[int]:
        """Review: never offer Write email to an address that unsubscribed or was already emailed."""
        return {p["id"] for p in prospects if p.get("contact_email") and (
            store().is_suppressed(owner, p["contact_email"]) or store().contacted(owner, p["contact_email"]))}

    # ------------------------------------------------------------------ your leads (2026-12-22, product experience)
    def lead_rows(owner: str, *, in_hand: bool = False) -> list[dict[str, Any]]:
        """Every lead with its stage and its one next step (worklist.next_step). Reads the store only. ``in_hand``: only
        leads with an email or call under way, enough to count what waits."""
        rows = []
        now, fit_min = store()._clock(), deps_for(owner).fit_min
        for p in store().leads(owner, in_hand=in_hand):
            if lead_cards.is_lead(p, p["draft"]):
                steps = worklist.steps(p, p["draft"], follow=p["follow"], call=p["call"], now=now, blocked=p["blocked"], fit_min=fit_min)
                rows.append({"p": p, "stage": pipeline.stage_of(p, p["draft"]), "step": steps[0], "steps": steps})
        return rows

    def waiting(owner: str) -> dict[str, Any]:
        """What waits for this person, for Home and Find buyers: {leads: how many leads, work: worklist.summary}."""
        rows = lead_rows(owner, in_hand=True)
        return {"leads": sum(1 for r in rows if r["step"]["needs"]), "work": worklist.summary(rows)}
    app.extensions["leads_waiting"] = waiting
    app.extensions["lead_rows"] = lead_rows   # 2026-12-23: Discover's Business side shows the same leads with the same next step

    def in_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(rows, key=lambda r: (r["step"]["rank"], r["step"]["at"], -r["p"]["id"]))

    @app.get("/work/outreach/leads", endpoint="work_outreach_leads")
    def work_outreach_leads() -> Any:
        """Every lead from every search, by what it needs or by stage. Opens on what needs you, else on all of them."""
        owner = guard()
        ensure_csrf()
        rows = lead_rows(owner)
        needs = [r for r in rows if r["step"]["needs"]]
        views = [{"key": "needs", "label": "Needs you", "n": len(needs)}, {"key": "all", "label": "All", "n": len(rows)},
                 *pipeline.counts([r["stage"] for r in rows])]
        held = [{"p": p, "stage": "new", "step": {"kind": "held", "needs": False, "button": "Open", "rank": 0, "at": "", "words":
                 f"Held for you: {p['reason'].rstrip('.')}."}} for p in store().leads(owner)
                if p["decision"] == "held" and (not lead_cards.is_lead(p, p["draft"]) or p["draft"] is None and lead_cards.held_to_read(p) and not lead_cards.email_group(p))]   # not leads until you approve them
        views.append({"key": "held", "label": "Held for you", "n": len(held)})
        show = request.args.get("show") or ""
        if show not in {v["key"] for v in views}:
            show = "needs" if needs else "all"
        picked = in_order(needs if show == "needs" else held if show == "held" else rows if show == "all" else [r for r in rows if r["stage"] == show])
        follow = {r["p"]["id"] for r in needs if any(x["kind"] == "follow_up" for x in r["steps"])}   # one you moved on is not chased
        shown = max(LEADS_PAGE, min(request.args.get("n", LEADS_PAGE, type=int) or LEADS_PAGE, 5000))
        for r in picked[:shown]:
            why = lead_cards.reason(r["p"])
            r["why"] = why.get("fit") or (f"The kind of buyer you asked for ({why['label']}). No clear need seen yet." if why.get("label")
                                          else "No clear need seen yet.")
            entry = r["p"]["call"] or {}
            r["due_call"] = f"Due {calls.shown(entry['callback_at'])}." + (f" {entry['last_note']}" if entry.get("last_note") else "") \
                if entry.get("callback_at") else ""
        return framed("work_outreach_leads.html", page="work", rows=picked[:shown], total=len(picked), shown=shown,
                      more=min(shown + LEADS_PAGE, len(picked)), any_leads=bool(rows or held), views=views, show=show,
                      stages=pipeline.LABEL, groups=worklist.groups(picked[:shown]) if show == "needs" else [],
                      together=worklist.together(needs),
                      due={f["prospect_id"]: f for f in store().due_followups(owner, store()._clock()) if f["prospect_id"] in follow},
                      open_followups={f["prospect_id"]: f for f in store().open_followups(owner)},
                      notice=session.pop("outreach_notice", None))

    @app.get("/work/outreach/leads/<int:prospect_id>", endpoint="work_outreach_lead")
    def work_outreach_lead(prospect_id: int) -> Any:
        """One lead's own page: what to do next, why it might fit, how to reach it and what already happened."""
        owner = guard()
        ensure_csrf()
        prospect = store().prospect(owner, prospect_id)
        if prospect is None or prospect["decision"] == "skipped":
            abort(404)
        run = own_run(owner, prospect["run_id"])
        inputs, sender = RunInputs.from_dict(run["inputs"]), store().sender(owner) or {}
        drafts = [d for d in store().drafts(owner, run["id"]) if d["prospect_id"] == prospect_id][-1:]
        dress(owner, run, inputs, sender, [prospect], drafts)
        fit_min, blocked = deps_for(owner).fit_min, prospect_id in blocked_ids(owner, [prospect])
        c = lead_cards.card(prospect, drafts[0] if drafts else None, fit_min, blocked=blocked)
        c["stage"] = pipeline.stage_of(prospect, c["draft"])
        rows = in_order(lead_rows(owner, in_hand=True))
        steps = next((r["steps"] for r in rows if r["p"]["id"] == prospect_id), [])
        if not steps and lead_cards.is_lead(prospect, c["draft"]):   # nothing under way yet: what it offers
            steps = worklist.steps(prospect, c["draft"], now=store()._clock(), blocked=blocked, fit_min=fit_min)
        kinds = {x["kind"] for x in steps}
        order = [r for r in rows if r["step"]["needs"] or r["p"]["id"] == prospect_id]
        at = next((n for n, r in enumerate(order) if r["p"]["id"] == prospect_id), -1)
        after = [r for r in order[at + 1:] + order[:max(at, 0)] if r["step"]["needs"]]   # the one after this, then round
        history = store().lead_history(owner, prospect_id)
        entry = history["call"] if history["call"] and history["call"]["status"] == "open" else None
        if entry:
            entry["last_note"] = next((e["note"] for e in reversed(history["calls"]) if e["note"]), "")
        due = next((f for f in store().due_followups(owner, store()._clock()) if f["prospect_id"] == prospect_id
                    and "follow_up" in kinds), None)
        unsure = next((f for f in store().open_followups(owner) if f["prospect_id"] == prospect_id), None)
        held = (prospect["decision"] == "held" and bool(prospect["contact_email"]) and prospect["email_status"] == "published"
                and c["draft"] is None and c["action"]["kind"] not in ("write", "blocked"))   # as in Held for you
        search = profile_store().search_for_run(owner, run["id"]) if inputs.categories or inputs.plan else None
        explanations = {}
        if search:
            from gambit.outreach.business_profile import prospect_context
            explanations = {prospect_id: prospect_context(search, prospect)}
        return framed("work_outreach_lead.html", page="work", lead_page=True, c=c, p=prospect, run=run, inputs=inputs,
                      steps=steps, kinds=kinds, stage_label=pipeline.LABEL[c["stage"]], stages=pipeline.STAGES,
                      following=after[0] if after else None, waiting_after=len(after), due=due, unsure=unsure, held=held,
                      listed=(prospect_id,) if entry else (), entry=entry,
                      outcomes=calls.CALL_OUTCOMES, zone=calls.ZONE_LABEL, tel=lead_cards.tel, phone_shown=format_phone,
                      timeline=worklist.timeline(prospect, run, c["draft"], history),
                      gmail=gmail_state(owner),
                      undo=undo_now(run["id"]), can_write=runs.sender_ready(sender), explanations=explanations,
                      notice=session.pop("outreach_notice", None))

    @app.get("/work/outreach/runs/<int:run_id>", endpoint="work_outreach_run")
    def work_outreach_run(run_id: int) -> Any:
        owner = guard()
        ensure_csrf()
        run = own_run(owner, run_id)
        inputs = RunInputs.from_dict(run["inputs"])
        sender = store().sender(owner) or {}
        prospects, drafts = store().prospects(owner, run_id), store().drafts(owner, run_id)
        coverage = dress(owner, run, inputs, sender, prospects, drafts)
        # 2026-12-13 (Leads first run): one results page for every search. Each card has one reason with its source, where
        # its contact came from and one primary action; cards with evidence tied to the offer first, weaker ones folded.
        good, weaker = lead_cards.build(prospects, drafts, deps_for(owner).fit_min, blocked=blocked_ids(owner, prospects))
        cards = good + weaker
        by_prospect = {d["prospect_id"]: d for d in drafts}
        for c in cards:
            c["stage"] = pipeline.stage_of(c["prospect"], c["draft"])
            c["label"] = pipeline.LABEL[c["stage"]]
        in_cards = {c["prospect"]["id"] for c in cards}
        tally = lead_cards.tally(good, weaker)
        names = {p["id"]: p["organization"][:200] for p in prospects}   # 2026-12-22: already on the call list, said on the card
        listed = {e["prospect_id"] for e in store().call_list(owner, store()._clock()) if names.get(e["prospect_id"]) == e["organization"]}
        stage_counts = pipeline.counts([c["stage"] for c in cards])   # Stage 4: the board and the counts line
        board = [{**s, "cards": [c for c in cards if c["stage"] == s["key"]]} for s in stage_counts]
        search = profile_store().search_for_run(owner, run_id) if inputs.categories or inputs.plan else None
        explanations = {}
        if search:
            from gambit.outreach.business_profile import prospect_context
            explanations = {p["id"]: prospect_context(search, p) for p in prospects}
        return framed(
            "work_outreach_run_pro.html", page="work", run=run, inputs=inputs, cards=good, weaker=weaker,
            kind_label=inputs.kind.label, view="board" if request.args.get("view") == "board" else "list",
            undo=undo_now(run_id), undo_one=undo_one(run_id), stage_counts=stage_counts, board=board, stages=pipeline.STAGES,
            max_rewrite=pipeline.MAX_BULK_REWRITE, gmail=gmail_state(owner), notice=session.pop("outreach_notice", None),
            events=store().events(owner, run_id), tally=tally, listed=listed,
            to_add=sum(1 for c in cards if c["action"]["kind"] == "call" and c["prospect"]["id"] not in listed),
            coverage=coverage if any(((p.get("details") or {}).get("website_research") or (p.get("details") or {})
                                      .get("contact_research")) for p in prospects) else None,
            # review: once a run is done its message uses the same counts as the summary line
            finish=(lead_cards.finish_message(lead_cards.tally(good, weaker, found=True), inputs.count, inputs.anywhere, nationwide=inputs.nationwide,
                                              ready_target=True, run_message=run.get("message") or "")
                    if run["status"] == "done" and run.get("found") else run.get("message") or ""),
            held=[p for p in prospects if p["id"] not in in_cards and p["decision"] != "skipped"],
            skipped=[p for p in prospects if p["id"] not in in_cards and p["decision"] == "skipped"],
            accepted=sum(1 for c in cards if (c["draft"] or {}).get("status") == "accepted" and c["stage"] not in pipeline.CLOSED), drafted=len(by_prospect),
            can_write=runs.sender_ready(sender),
            # 2026-12-19: only a profile search (it has categories) opens the profile store; older runs never touch it
            profile_search=search, explanations=explanations)

    # ------------------------------------------------------------------ review
    def unaccept(owner: str, prospect: dict[str, Any]) -> bool:
        """2026-12-23: closing a lead takes back an accepted email, so it can never go out with the others."""
        taken = [d for d in store().drafts(owner, prospect["run_id"]) if d["prospect_id"] == prospect["id"] and d["status"] == "accepted"]
        for d in taken:
            store().set_draft(owner, d["id"], status="proposed")
        return bool(taken)

    def reopened(owner: str, draft: dict[str, Any]) -> bool:
        """Accepting an email on a lead marked Not a fit puts the lead back; one that is won is not emailed (False)."""
        stage = pipeline.stage_of(store().prospect(owner, draft["prospect_id"]) or {}, None)
        if stage == "not_a_fit":
            store().set_stage(owner, draft["prospect_id"], "")
        return stage != "won"

    def reject(owner: str, draft: dict[str, Any]) -> None:
        """Not a fit, whatever stage was chosen before (Undo gives that back)."""
        prospect = store().prospect(owner, draft["prospect_id"]) or {}
        draft["stage_was"] = prospect.get("stage") or ""
        store().set_draft(owner, draft["id"], status="rejected")
        if draft["stage_was"] not in ("", "won"):
            store().set_stage(owner, draft["prospect_id"], "")

    def approve_recipient(owner: str, draft: dict[str, Any]) -> None:
        """2026-12-21: accepting an email is the user's approval of the address shown on it. Before, a general inbox
        (info@) got a draft that could be accepted and was then held at Send as "not approved". Only an address the one
        rule calls ready (``cards.email_group``) is approved here; a lead held for any other reason stays held."""
        prospect = store().prospect(owner, draft["prospect_id"])
        if prospect and prospect["decision"] == "held" and lead_cards.email_group(prospect, deps_for(owner).fit_min):
            store().set_prospect_decision(owner, prospect["id"], "approved")

    @app.post("/work/outreach/drafts/<int:draft_id>/accept", endpoint="work_outreach_accept")
    def work_outreach_accept(draft_id: int) -> Any:
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        if not draft["contact_email"]:   # 2026-11-26: a lead with no address yet
            flash("Add their email first, then accept.")
        elif draft["status"] in ("proposed", "rejected") and not draft["problems"] and not reopened(owner, draft):
            flash("You marked this lead won, so its email is not sent. Move it to another stage first.")
        elif draft["status"] in ("proposed", "rejected") and not draft["problems"]:
            store().set_draft(owner, draft_id, status="accepted")
            approve_recipient(owner, draft)
        elif draft["problems"]:
            flash("Fix the problems listed on this email (Edit), then it is accepted.")
        return redirect(lead_back(draft["run_id"], draft["prospect_id"], f"draft-{draft_id}"))

    @app.post("/work/outreach/drafts/<int:draft_id>/audit-link", endpoint="work_outreach_audit_choice")
    def work_outreach_audit_choice(draft_id: int) -> Any:
        """Include (``include=1``) or leave out the link to what Solwise found about this lead. Kept on the lead, so the
        first email and the preview follow it; a sent email is not changed."""
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        prospect = store().prospect(owner, int(draft["prospect_id"]))
        if prospect is None or not offers_audit(prospect) or draft["status"] in ("sent", "uncertain"):
            abort(404)
        det = dict(prospect.get("details") or {})
        det["share_audit"] = request.form.get("include") == "1"
        store().set_prospect_details(owner, int(prospect["id"]), json.dumps(det))
        flash("The email now ends with a link to what Solwise found." if det["share_audit"]
              else "The link to what Solwise found is left out of the email.")
        return redirect(lead_back(draft["run_id"], draft["prospect_id"], f"draft-{draft_id}"))

    @app.post("/work/outreach/drafts/<int:draft_id>/reject", endpoint="work_outreach_reject")
    def work_outreach_reject(draft_id: int) -> Any:
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        if draft["status"] in ("proposed", "accepted", "held", "failed"):
            reject(owner, draft)
            flash(f"Rejected {draft.get('organization') or 'this lead'}.")
            remember_undo(draft["run_id"], [draft])   # Stage 6: Undo instead of confirm (after its notice)
        return redirect(lead_back(draft["run_id"], draft["prospect_id"], f"draft-{draft_id}"))

    def undo_now(run_id: int) -> bool:
        """Whether the page right after a Reject shows Undo (only for that run, only while it can still be done)."""
        if not session.pop("outreach_undo_show", False):   # review I1: only on the page right after the reject
            return False
        undo = session.get("outreach_undo") or {}
        return undo.get("run_id") == run_id and time.time() - float(undo.get("at") or 0) <= 10

    def undo_one(run_id: int) -> int:
        """The email a single Reject took, whose Undo belongs on its own card (0: several, or none)."""
        undo = session.get("outreach_undo") or {}
        return undo["drafts"][0][0] if undo.get("run_id") == run_id and len(undo.get("drafts") or []) == 1 else 0

    def remember_undo(run_id: int, drafts: list[dict[str, Any]]) -> None:
        """Stage 6: what a reject can put back, kept in the session for UNDO_SECONDS (the page shows Undo for 10)."""
        session["outreach_undo"] = {"run_id": int(run_id), "at": time.time(),
                                    "drafts": [[int(d["id"]), str(d["status"]), str(d.get("stage_was") or "")] for d in drafts][:200]}
        session["outreach_undo_show"] = True

    @app.post("/work/outreach/runs/<int:run_id>/undo", endpoint="work_outreach_undo")
    def work_outreach_undo(run_id: int) -> Any:
        """Put back the leads the last Reject took, if they are still rejected (never another run's, never late)."""
        owner = post_guard()
        own_run(owner, run_id)
        undo = session.pop("outreach_undo", None) or {}
        one = undo.get("drafts") or []
        back = url_for("work_outreach_run", run_id=run_id) + (f"#draft-{one[0][0]}" if len(one) == 1 else "#drafts")
        lead = str(request.form.get("lead") or "")
        if request.form.get("back") == "lead" and lead.isdigit() and store().prospect(owner, int(lead)) is not None:
            back = lead_back(run_id, int(lead))
        if undo.get("run_id") != run_id or not undo.get("drafts"):
            flash("Nothing to put back.")   # review M2: pressed twice, or from an old page
            return redirect(back)
        if time.time() - float(undo.get("at") or 0) > UNDO_SECONDS:
            flash("It is too late to undo. Accept the lead again if you want it.")
            return redirect(back)
        put_back = 0
        for draft_id, was, *stage in undo["drafts"]:
            d = store().draft(owner, int(draft_id))
            if d is not None and d["run_id"] == run_id and d["status"] == "rejected" and \
                    was in ("proposed", "accepted", "held", "failed"):
                now = (store().prospect(owner, d["prospect_id"]) or {}).get("stage") or ""
                if stage and stage[0] and not now:
                    store().set_stage(owner, d["prospect_id"], stage[0])
                    now = stage[0]
                store().set_draft(owner, d["id"], status="proposed" if was == "accepted" and now in pipeline.CLOSED else was)
                put_back += 1
        flash("Nothing to put back. That lead changed since." if not put_back else
              "Put back." if put_back == 1 else f"Put back {put_back}.")
        return redirect(back)

    # ------------------------------------------------------------------ Stage 4: pipeline
    @app.post("/work/outreach/prospects/<int:prospect_id>/stage", endpoint="work_outreach_stage")
    def work_outreach_stage(prospect_id: int) -> Any:
        """Move a lead to a stage (a form post; the board and each card's Move to)."""
        owner = post_guard()
        prospect = store().prospect(owner, prospect_id)
        if prospect is None:
            abort(404)
        stage = str(request.form.get("stage") or "")
        if stage in pipeline.LABEL:
            store().set_stage(owner, prospect_id, stage)
            taken = stage in pipeline.CLOSED and unaccept(owner, prospect)
            flash(f"Moved {prospect['organization']} to {pipeline.LABEL[stage]}." + (" Its email will not be sent." if taken else ""))
        else:
            flash("Choose a stage first.")
        if request.form.get("back") == "lead":
            return redirect(lead_back(prospect["run_id"], prospect_id))
        board = request.form.get("view") == "board"
        return redirect(url_for("work_outreach_run", run_id=prospect["run_id"], **({"view": "board"} if board else {}))
                        + ("" if board else anchor(owner, prospect)))

    def anchor(owner: str, prospect: dict[str, Any]) -> str:
        """Review M6: a card with an email is ``draft-N``, one without is ``prospect-N``."""
        draft = next((d for d in store().drafts(owner, prospect["run_id"]) if d["prospect_id"] == prospect["id"]), None)
        return f"#draft-{draft['id']}" if draft else f"#prospect-{prospect['id']}"

    @app.post("/work/outreach/runs/<int:run_id>/bulk", endpoint="work_outreach_bulk")
    def work_outreach_bulk(run_id: int) -> Any:
        """Accept, Reject or Write them again for the ticked leads, by the same rules as one at a time."""
        owner = post_guard()
        own_run(owner, run_id)
        op = request.form.get("op")
        wanted: list[int] = []
        for raw in request.form.getlist("draft")[:200]:
            if raw.isdigit() and int(raw) not in wanted:
                wanted.append(int(raw))
        found = [d for d in (store().draft(owner, i) for i in wanted) if d is not None and d["run_id"] == run_id]
        back = url_for("work_outreach_run", run_id=run_id) + "#drafts"
        if op not in ("accept", "reject", "rewrite"):
            abort(400)
        if not found:
            flash("Tick one or more leads first.")
            return redirect(back)
        if op == "accept":
            able = [d for d in found if d["contact_email"] and d["status"] in ("proposed", "rejected") and not d["problems"]]
            done = [d for d in able if reopened(owner, d)]
            for d in done:
                store().set_draft(owner, d["id"], status="accepted")
                approve_recipient(owner, d)
            already = sum(1 for d in found if d["status"] in ("accepted", "submitting", "sent", "uncertain"))   # review M5
            rest, won = len(found) - len(able) - already, len(able) - len(done)
            flash(f"Accepted {len(done)}." + (f" {already} already accepted or sent." if already else "")
                  + (f" {won} left out: you marked {'it' if won == 1 else 'them'} won." if won else "")
                  + (f" {rest} need an email address or a fix first." if rest else ""))
        elif op == "reject":
            done = [d for d in found if d["status"] in ("proposed", "accepted", "held", "failed")]
            for d in done:
                reject(owner, d)
            flash(f"Rejected {len(done)}.")
            if done:   # review M3: nothing rejected, nothing to undo
                remember_undo(run_id, done)   # Stage 6: Undo puts them all back (after its notice)
        else:
            instruction = " ".join(str(request.form.get("instruction") or "").split())[:160]
            open_ = [d for d in found if d["status"] not in ("sent", "submitting", "uncertain")][:pipeline.MAX_BULK_REWRITE]
            written, fix = 0, 0
            for d in open_:
                outcome = write_again(owner, d, instruction)
                if outcome not in ("ok", "fix"):
                    flash(f"Wrote {written} again. " + outcome)
                    return redirect(back)
                written += 1
                fix += outcome == "fix"
            more = len(found) - len(open_)
            flash(f"Wrote {written} again." + (f" {fix} need a fix before you accept them." if fix else "")
                  + (f" {more} were not written again (sent ones, or more than {pipeline.MAX_BULK_REWRITE} at once)."
                     if more else ""))
        return redirect(back)

    @app.post("/work/outreach/runs/<int:run_id>/again", endpoint="work_outreach_again")
    def work_outreach_again(run_id: int) -> Any:
        """Run again: the same search, keeping only businesses no earlier search found (a new search, same checks)."""
        owner = post_guard()
        run = own_run(owner, run_id)
        # 2026-12-13 (review): like a new search, no sender details needed. (owner): Run again is always free; paid
        # research is chosen again on the form, never repeated silently
        try:
            inputs = searchable(replace(RunInputs.from_dict(run["inputs"]), research_budget=0))
        except ValueError as error:   # an earlier search whose words name no kind of business
            flash(str(error))
            return redirect(url_for("work_outreach"))
        lead_check = app.extensions.get("agency_lead_check")   # agency tiers (None without the paywall)
        refusal = lead_check(owner, inputs.count, store()) if lead_check is not None else None
        if refusal:
            flash(refusal)
            return redirect(url_for("work_outreach"))
        try:
            again = store().create_run(owner, inputs, again_of=run_id)
        except RunActive:
            flash("A run is already in progress. Wait for it to finish.")
            return redirect(url_for("work_outreach"))
        runner(owner, again, store(), runs.for_search(deps_for(owner), inputs))   # 2026-12-13 (owner): free
        return redirect(url_for("work_outreach_run", run_id=again))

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
        edited = {"subject": subject, "body": body, "facts_used": draft["facts_used"],   # review I2: keep the other two
                  "call_opener": draft.get("call_opener") or "", "text_message": draft.get("text_message") or ""}
        if draft.get("followup_1") or draft.get("followup_2"):   # follow ups review 2: they are checked on Edit too
            edited.update({"follow_up_1": draft.get("followup_1") or "", "follow_up_2": draft.get("followup_2") or ""})
        problems = copy_problems(build_packet(sender, inputs, prospect), edited, sender, prospect)
        won = not problems and not reopened(owner, draft)   # 2026-12-23: a won lead's email is saved, not accepted
        store().set_draft(owner, draft_id, status="held" if problems else "proposed" if won else "accepted", subject=subject, body=body,
                          problems=problems, edited=True)
        if won:
            flash("Saved. You marked this lead won, so its email is not sent.")
        elif not problems:
            approve_recipient(owner, draft)
        if problems:
            flash("Your edit was saved but not accepted. Fix the problems listed on the email.")
        return redirect(lead_back(draft["run_id"], draft["prospect_id"], f"draft-{draft_id}"))

    @app.post("/work/outreach/prospects/<int:prospect_id>/contacts", endpoint="work_outreach_contacts")
    def work_outreach_contacts(prospect_id: int) -> Any:
        """One explicit look at the saved website. Never change an address or prepare a message."""
        from gambit.outreach.contacts import discover
        from gambit.research.safe_fetch import FetchBlocked
        owner = post_guard()
        db = store()
        prospect = db.prospect(owner, prospect_id)
        if not prospect:
            abort(404)
        run = own_run(owner, prospect["run_id"])
        back = lead_back(run["id"], prospect_id)
        url = prospect["website"]
        if not can_research_contacts(prospect, run):
            abort(404)
        inputs = RunInputs.from_dict(run["inputs"])
        service = inputs.service
        search = profile_store().search_for_run(owner, run["id"]) if inputs.categories or inputs.plan else None
        service = profile_services(search, prospect["organization"]) or service
        try:
            result = discover(deps_for(owner).fetcher_factory(url), url, prospect["organization"], service,
                              unavailable=lambda emails: db.unavailable_contacts(owner, emails))
        except FetchBlocked:
            flash("Could not read this website. Any earlier contact results are unchanged.")
            return redirect(back)
        if not db.save_contact_research(owner, prospect_id, result, website=url):
            flash("This lead's website changed while it was being read. Nothing was saved; look again.")
        return redirect(back)

    def website_prospect(prospect_id: int) -> tuple[str, dict[str, Any], str]:
        """2026-12-19: the owner's lead for a website action, or 404 (another owner's, a skipped lead, a running search)."""
        owner = post_guard()
        prospect = store().prospect(owner, prospect_id)
        if not prospect or prospect["decision"] == "skipped":
            abort(404)
        run = own_run(owner, prospect["run_id"])
        if run["status"] == "running":
            abort(404)
        return owner, prospect, lead_back(run["id"], prospect_id)

    @app.post("/work/outreach/prospects/<int:prospect_id>/website/find", endpoint="work_outreach_website_find")
    def work_outreach_website_find(prospect_id: int) -> Any:
        """Look the business up in the website index (local), then read the likely website to check it. Review only."""
        from gambit.outreach import website_discovery
        owner, prospect, back = website_prospect(prospect_id)
        listing = website_discovery.listing_from_prospect(prospect)
        saved = (prospect.get("details") or {}).get("website_research") or {}
        if saved.get("applied"):   # review: a new search would drop the listing's website kept for Restore
            flash("This lead already uses a website you chose. Restore the listing's website to search again.")
            return redirect(back)
        if saved.get("status") in ("likely", "confirmed") and saved.get("url"):
            finding = saved   # Verify: the suggestion already found
        else:
            others = {p["domain"] for p in store().prospects(owner, prospect["run_id"]) if p["id"] != prospect_id} - {""}
            finding = website_discovery.lookup(getattr(deps_for(owner), "sites_db", None), listing, taken_hosts=others,
                                               failed=saved.get("listing_failed", ""))
        if finding["status"] == "unavailable":
            flash("Website lookup is not set up on this server. You can still enter the website yourself.")
            return redirect(back)
        finding = website_discovery.check(finding, listing, deps_for(owner).fetcher_factory)
        now = store().prospect(owner, prospect_id) or {}
        if ((now.get("details") or {}).get("website_research") or {}) != saved or now.get("website") != prospect.get("website"):
            flash("This lead changed while its website was being checked. Nothing was saved; look again.")
            return redirect(back)
        store().save_website_research(owner, prospect_id, {**finding, "checked_by": "you"})
        flash({"confirmed": "Website found and checked. Review it before you use it.",
               "likely": "A likely website was found. Review the evidence before you use it.",
               "ambiguous": "More than one possible website. Nothing was chosen; see the options.",
               "rejected": "The possible website did not belong to this business. Nothing was chosen.",
               }.get(finding["status"], "No reliable website found in public records. You can enter it yourself."))
        return redirect(back)

    @app.post("/work/outreach/prospects/<int:prospect_id>/website/use", endpoint="work_outreach_website_use")
    def work_outreach_website_use(prospect_id: int) -> Any:
        """Use the suggested website for this lead (the user's choice). The listing's website is kept to restore."""
        from gambit.outreach import website_discovery
        owner, prospect, back = website_prospect(prospect_id)
        finding = (prospect.get("details") or {}).get("website_research") or {}
        checked = finding.get("status") == "confirmed" or (finding.get("status") == "likely" and finding.get("fetched") == "ok"
                                                           and finding.get("checks"))
        if not checked or not finding.get("url") or finding.get("applied") \
                or str(request.form.get("url") or "") != finding["url"]:
            flash("That suggestion has changed. Check it again before using it.")
            return redirect(back)
        site, domain, research = website_discovery.apply(prospect, finding, by="suggestion")
        if not store().set_prospect_website(owner, prospect_id, site, domain, research):
            abort(404)
        flash(f"This lead now uses {domain}. Your recipient and drafts are unchanged.")
        return redirect(back)

    @app.post("/work/outreach/prospects/<int:prospect_id>/website/correct", endpoint="work_outreach_website_correct")
    def work_outreach_website_correct(prospect_id: int) -> Any:
        """The website the user typed for this lead."""
        from gambit.outreach import website_discovery
        owner, prospect, back = website_prospect(prospect_id)
        if config.demo and str(request.form.get("website") or "").startswith("fixture://"):
            finding: Any = {"status": "corrected", "url": str(request.form["website"])[:300], "host": "",
                            "source": "Entered by you", "evidence": ["entered by you"], "reasons": [], "set_aside": []}
        else:
            finding = website_discovery.manual(str(request.form.get("website") or ""),
                                               website_discovery.listing_from_prospect(prospect))
        if isinstance(finding, str):
            flash(f"That website cannot be used: {finding}")
            return redirect(back)
        site, domain, research = website_discovery.apply(prospect, finding, by="you")
        if not store().set_prospect_website(owner, prospect_id, site, domain, research):
            abort(404)
        flash(f"This lead now uses {domain or site}. Your recipient and drafts are unchanged.")
        return redirect(back)

    @app.post("/work/outreach/prospects/<int:prospect_id>/website/restore", endpoint="work_outreach_website_restore")
    def work_outreach_website_restore(prospect_id: int) -> Any:
        from gambit.outreach import website_discovery
        owner, prospect, back = website_prospect(prospect_id)
        restored = website_discovery.restore(prospect)
        if restored is None:
            abort(404)
        if not store().set_prospect_website(owner, prospect_id, *restored):
            abort(404)
        flash("Back to the website from the map listing.")
        return redirect(back)

    @app.post("/work/outreach/prospects/<int:prospect_id>/recipient", endpoint="work_outreach_recipient")
    def work_outreach_recipient(prospect_id: int) -> Any:
        """2026-11-26 (Outreach Pro): the address the user found for a lead with none. Checked like any other address."""
        from gambit.outreach.details import details_from_json
        from gambit.outreach.htmlparse import SINGLE_EMAIL_RE
        from gambit.outreach.qualify import UNSUITABLE_LOCAL
        owner = post_guard()
        prospect = store().prospect(owner, prospect_id)
        if prospect is None:
            abort(404)
        back = lead_back(prospect["run_id"], prospect_id)
        email = "".join(str(request.form.get("email") or "").split()).lower()[:254]
        if prospect["contact_email"]:
            flash("This lead already has an address.")
        elif not (prospect.get("details") or {}).get("lead") or prospect["decision"] == "skipped":   # review M8
            flash("Only a lead can be given an address here.")
        elif not SINGLE_EMAIL_RE.fullmatch(email):
            flash("That does not look like one email address.")
        elif email.split("@")[0] in UNSUITABLE_LOCAL:
            flash("That inbox cannot act on this (for example careers or billing). Use the owner's or the office's address.")
        elif store().is_suppressed(owner, email):
            flash("That address unsubscribed from your emails.")
        elif store().contacted(owner, email) or store().has_contact(owner, email):
            flash("You already have that address in another search.")
        elif store().set_recipient(owner, prospect_id, email):
            det = details_from_json(__import__("json").dumps(prospect.get("details") or {}))
            det.email_from = {"how": "typed", "source_url": ""}
            store().set_prospect_details(owner, prospect_id, det.to_json())
            store().set_prospect_decision(owner, prospect_id, "approved")
            flash(f"Added {email}. Check the email, then Accept.")
        else:
            flash("You already have that address in another search.")
        return redirect(back)

    @app.post("/work/outreach/drafts/<int:draft_id>/rewrite", endpoint="work_outreach_rewrite")
    def work_outreach_rewrite(draft_id: int) -> Any:
        """2026-11-26 (Outreach Pro): Write it again with a one line instruction (one paid call on the press)."""
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        back = lead_back(draft["run_id"], draft["prospect_id"], f"draft-{draft_id}")
        if draft["status"] in ("sent", "submitting", "uncertain"):
            abort(409)
        instruction = " ".join(str(request.form.get("instruction") or "").split())[:160]
        outcome = write_again(owner, draft, instruction)
        flash({"ok": "Written again.", "fix": "Written again. It needs a fix before you accept it."}.get(outcome, outcome))
        return redirect(back)

    def write_again(owner: str, draft: dict[str, Any], instruction: str) -> str:
        """One Write it again (one paid call). Returns "ok", "fix" (written, needs a fix) or the reason nothing changed.
        Stage 4: shared by the card's Write it again and the list's Write them again."""
        from gambit.outreach import claude_client
        from gambit.outreach.checks import protected_spans
        from gambit.outreach.drafting import PRO_PROMPT, offline_repair
        from gambit.outreach.drafting import offline_write
        run = own_run(owner, draft["run_id"])
        deps = runs.for_run(deps_for(owner), run)   # 2026-12-14 (owner): a free search's lead is written again for free
        inputs = RunInputs.from_dict(run["inputs"])
        sender = store().sender(owner) or {}
        prospect = store().prospect(owner, draft["prospect_id"]) or {}
        packet = build_packet(sender, inputs, prospect)
        if deps.writer is None:   # the free writer: the same checks, no instruction followed
            new = offline_write(packet)
            problems = copy_problems(packet, new, sender, prospect)
            if problems:
                new = offline_repair(new, protected_spans(sender, prospect))
                problems = copy_problems(packet, new, sender, prospect)
            save_rewrite(owner, draft, new, problems, instruction)
            if instruction:
                return ("Written again by the free writer from what Solwise found. It cannot follow an instruction: "
                        "edit the text yourself, or search again with paid AI research.")
            return "fix" if problems else "ok"
        if config.openai is None or config.openai.provider != "claude":   # review M9
            return "Writing again needs the AI writer, which is not set up on this server."
        if not packet.get("pro"):
            return "Write it again works on leads with a research brief."
        est = (len(PRO_PROMPT) + len(str(packet)) + len(instruction)) // 3 + 400
        meter = runs.run_meter(owner, deps, store(), run)
        try:
            new = meter.call(runs.PURPOSE_WRITE, est, claude_client.MAX_WRITE_TOKENS,
                             lambda: deps.writer.write(packet, instruction=instruction))
        except runs.BudgetStop as stop:
            return str(stop)
        except Exception as error:   # the provider's own text is never shown
            log.info("Outreach rewrite failed (%s)", getattr(error, "code", type(error).__name__))
            return "The email could not be written again just now. Nothing was changed."
        problems = copy_problems(packet, new, sender, prospect)
        if problems:
            new = offline_repair(new, protected_spans(sender, prospect))
            problems = copy_problems(packet, new, sender, prospect)
        save_rewrite(owner, draft, new, problems, instruction)
        return "fix" if problems else "ok"

    def save_rewrite(owner: str, draft: dict[str, Any], new: dict[str, Any], problems: list[str], instruction: str) -> None:
        store().set_draft(owner, draft["id"], status="held" if problems else "proposed", subject=new["subject"], body=new["body"],
                          call_opener=str(new.get("call_opener") or ""), text_message=str(new.get("text_message") or ""),
                          followup_1=str(new.get("follow_up_1") or ""), followup_2=str(new.get("follow_up_2") or ""),
                          facts_used=list(new.get("facts_used") or []), problems=problems, instruction=instruction)

    @app.post("/work/outreach/prospects/<int:prospect_id>/won", endpoint="work_outreach_won")
    def work_outreach_won(prospect_id: int) -> Any:
        """2026-11-26 (one product): Won, make them a client. One press after the confirm: the client (name, website,
        phone, address), a contact with the lead's email and phone, and a note with the cited research brief, all in one
        transaction (review I1). A second press, or the agency's client of the same name, opens that client (I2)."""
        from gambit.crm.errors import Forbidden, Invalid, NotFound
        from gambit.outreach.qualify import UNSUITABLE_LOCAL, UNCERTAIN_LOCAL
        owner = post_guard()
        prospect = store().prospect(owner, prospect_id)
        if prospect is None:
            abort(404)
        det = dict(prospect.get("details") or {})
        if not det.get("lead") or prospect["decision"] == "skipped":   # review M10: leads only
            abort(404)
        ctx = agency_frame()
        if ctx is None or "client.create" not in ctx["can"]:
            abort(404)
        svc, actor, agency_id = ctx["service"], ctx["actor"], ctx["agency_id"]
        back = lead_back(prospect["run_id"], prospect_id)
        if det.get("client_id") and int(det.get("client_agency_id") or 0) == agency_id:   # review I4: same agency only
            try:
                svc.get_client(actor, agency_id, int(det["client_id"]))
                return redirect(url_for("agency_client", client_id=int(det["client_id"])))
            except (NotFound, Forbidden):
                pass   # deleted or hidden: Won may run again
        org = str(prospect.get("organization") or "").strip()[:120]
        phone = next((str(c.get("value") or "") for c in det.get("phones") or []), "")
        address = next((str(c.get("value") or "") for c in det.get("addresses") or []), "")
        brief = det.get("brief") or {}
        email = str(prospect.get("contact_email") or "")
        person = str((brief.get("owner") or {}).get("text") or "").split()
        if email.split("@")[0].lower() in UNSUITABLE_LOCAL | UNCERTAIN_LOCAL | {"office", "hello", "admin", "service", "help"}:   # review M7: a shared inbox is no person's
            person = []
        first, last = (person[0], " ".join(person[1:])) if person else ("", "")
        price_note = ""
        try:
            with svc.transaction() as conn:
                same = conn.execute("SELECT id FROM client_accounts WHERE agency_id = ? AND lower(name) = lower(?) AND "
                                    "archived_at = '' ORDER BY id LIMIT 1", (agency_id, org)).fetchone()
                if same is not None:
                    client_id = int(same[0])
                else:
                    client_id = svc.create_client(actor, agency_id, name=org, website=str(prospect.get("website") or "")[:300],
                                                  phone=phone[:40], address=address[:200], phase="free_week",
                                                  room=tier_room(agency_id))
                    contact_id = svc.create_contact(actor, agency_id, client_id, first_name=first, last_name=last,
                                                    company=org, email=email, phone=phone, source="outreach")
                    svc.add_note(actor, agency_id, client_id, contact_id, _brief_note(prospect, det)[:4000])
                    if email and store().is_suppressed(owner, email):
                        # 2026-12-08 (integration): they unsubscribed from outreach; the CRM must not email them either
                        svc.record_consent(actor, agency_id, client_id, contact_id, channel="email", status="opted_out",
                                           source="outreach_unsubscribe", evidence="Unsubscribed from an outreach email")
                price = " ".join(str(request.form.get("monthly") or "").split())[:14]
                opened = app.extensions.get("agency_feature_open")   # review I5: payments follow the agency's plan
                money_plan = opened is None or opened(agency_id, "money")
                if price and same is None and not money_plan:
                    price_note = " Payments open with the Solwise plan, so no price was set."
                elif price and same is None and "billing.manage" in ctx["can"] and app.config.get("MONEY") is not None:
                    from gambit.money import billing   # value lift: their first month, paid on the agency's Stripe
                    service = str((store().run(owner, prospect["run_id"]) or {}).get("inputs", {}).get("service") or "Monthly")
                    billing.create_retainer(svc, actor, agency_id, client_id, name=f"{service} for {org}"[:120], monthly=price)
                    session["agency_notice_link"] = {"href": url_for("agency_billing", client_id=client_id),
                                                     "text": "Copy their pay link"}
                elif price:   # review M8: say why the price was not used
                    price_note = (" They were already a client, so no new price was set." if same is not None else
                                  " Prices need money set up and permission to bill.")
        except Forbidden:
            flash("You cannot do that for this agency.")
            return redirect(back)
        except (Invalid, NotFound) as problem:
            flash(str(problem) or "That could not be done.")
            return redirect(back)
        det["client_id"], det["client_agency_id"] = client_id, agency_id
        store().set_prospect_details(owner, prospect_id, json.dumps(det))
        unaccept(owner, prospect)
        session["agency_notice"] = f"{org} is now a client. Set them up next." + price_note
        return redirect(url_for("agency_client", client_id=client_id))

    @app.post("/work/outreach/prospects/<int:prospect_id>/approve", endpoint="work_outreach_approve")
    def work_outreach_approve(prospect_id: int, back: str = "") -> Any:
        """A held prospect with a published address (for example info@): the user approves writing to it, then it is drafted."""
        owner = post_guard()
        prospect = store().prospect(owner, prospect_id)
        if prospect is None:
            abort(404)
        run = own_run(owner, prospect["run_id"])
        to_lead = back or lead_back(run["id"], prospect_id)
        if not runs.sender_ready(store().sender(owner)):   # 2026-12-13: the details every email needs, asked for here
            session["outreach_setup"] = {"run_id": run["id"], "prospect_id": prospect_id, "at": int(time.time()),
                                         "lead": request.form.get("back") == "lead"}   # 2026-12-22: back to that page
            flash("Add your name, business address and one fact about your business, then press Save. "
                  "Solwise writes the email after that; nothing is sent until you press Send.")
            return redirect(url_for("work_outreach") + "#or-sender")
        drafted = any(d["prospect_id"] == prospect_id for d in store().drafts(owner, run["id"]))
        address = prospect["contact_email"] or ""
        if not drafted and address and (store().is_suppressed(owner, address) or store().contacted(owner, address)):
            flash("This address has unsubscribed or you have already emailed it, so no email is written.")   # review
            return redirect(to_lead)
        if prospect["decision"] == "qualified" and prospect["contact_email"] and not drafted:   # found before the details
            deps = runs.for_run(deps_for(owner), run)   # 2026-12-14 (owner): free search, free writer
            meter = runs.run_meter(owner, deps, store(), run)
            try:
                runs.make_draft(owner, run["id"], prospect, store().sender(owner) or {}, RunInputs.from_dict(run["inputs"]),
                                store=store(), deps=deps, meter=meter)
            except runs.BudgetStop as stop:
                flash(str(stop))
            except Exception as error:   # noqa: BLE001 - the lead stays as it was
                log.warning("Write email failed (%s)", type(error).__name__)
                flash("The email could not be written this time. Try Write email again.")
            return redirect(to_lead)
        if prospect["decision"] == "held" and prospect["contact_email"] and prospect["email_status"] == "published" \
                and not drafted:
            store().set_prospect_decision(owner, prospect_id, "approved")
            deps = runs.for_run(deps_for(owner), run)   # 2026-12-14 (owner): free search, free writer, no paid lookup
            meter = runs.run_meter(owner, deps, store(), run)
            try:
                runs.make_draft(owner, run["id"], store().prospect(owner, prospect_id), store().sender(owner) or {},
                                RunInputs.from_dict(run["inputs"]), store=store(), deps=deps, meter=meter)
                # 2026-11-23: the approved lead's missing phone or address is looked up in the background (it can take
                # minutes); 2026-12-14 (owner): only on a paid search with budget left, since the lookup is paid
                if deps.research_budget > 0:
                    runs.fill_details_later(owner, prospect_id, RunInputs.from_dict(run["inputs"]), store=store(),
                                            deps=runs.for_run(deps_for(owner), store().run(owner, run["id"]) or run))
            except runs.BudgetStop as stop:
                store().set_prospect_decision(owner, prospect_id, "held")   # 2026-12-08 (review L6): can be approved again
                flash(str(stop))
            except Exception as error:   # noqa: BLE001 - a failed draft leaves the lead held, never approved with no draft
                log.warning("Approve and draft failed (%s)", type(error).__name__)
                store().set_prospect_decision(owner, prospect_id, "held")
                flash("The email could not be written this time. The lead is still held; try Approve again.")
        return redirect(to_lead)

    # ------------------------------------------------------------------ send
    @app.post("/work/outreach/runs/<int:run_id>/send", endpoint="work_outreach_send")
    def work_outreach_send(run_id: int) -> Any:
        owner = post_guard()
        run = own_run(owner, run_id)
        back, only = url_for("work_outreach_run", run_id=run_id), None
        if request.form.get("back") == "lead":   # 2026-12-22: pressed on a lead's page, so that lead's email and no other
            only = request.form.get("lead", 0, type=int)
            if (store().prospect(owner, only) or {}).get("run_id") != run_id:
                abort(404)
            back = lead_back(run_id, only)
        problem = live_url_problem()
        if problem:
            flash(problem)
            return redirect(back)
        adapter = adapter_for(config, calendars(), owner)
        if adapter is None:
            flash("Connect your Gmail first. Nothing was sent.")
            return redirect(back)
        summary = send_accepted(owner, run_id, store=store(), adapter=adapter, sender=store().sender(owner),
                                audit_url=audit_link(owner),
                                inputs=RunInputs.from_dict(run["inputs"]), unsubscribe_url=unsubscribe_url(owner), only=only)
        verb = "Saved {n} to the test outbox" if config.demo else "Sent {n} from {account}"
        parts = [verb.format(n=summary.sent, account=getattr(adapter, "from_addr", "your Gmail")) + "."]
        if summary.held:
            parts.append(f"{summary.held} held for a problem shown on the email.")
        if summary.uncertain:
            parts.append(f"{summary.uncertain} may not have gone out; check your Sent folder and answer on the email.")
        if summary.failed:
            parts.append(f"{summary.failed} refused by Gmail; nothing was sent for those.")
        flash(" ".join(parts))
        return redirect(back)

    @app.post("/work/outreach/followups", endpoint="work_outreach_followup")
    def work_outreach_followup() -> Any:
        """Send, Skip or They replied for a follow up (2026-11-26). Nothing goes out without this press."""
        from gambit.outreach.sending import send_followup
        owner = post_guard()
        op = request.form.get("op", "")
        fid = request.form.get("followup", 0, type=int)
        found = store().followup(owner, fid)
        if found is None:
            abort(404)
        of = store().draft(owner, int(found["draft_id"]))   # 2026-12-22: pressed on that lead's page, or in Your leads
        back = (url_for("work_outreach_lead", prospect_id=of["prospect_id"]) if of and request.form.get("back") == "lead"
                else url_for("work_outreach_leads") + "#needs-follow_up")
        if op == "replied":
            store().stop_followups(owner, draft_id=int(found["draft_id"]), reason="they replied")
            lead = store().prospect(owner, of["prospect_id"]) if of else None
            if lead and pipeline.stage_of(lead, of) == "emailed":   # 2026-12-22: a reply is a stage, not only a stop
                store().set_stage(owner, lead["id"], "replied")
            flash("Good. No more follow ups to them. Answer them in your own inbox, then move them to the next stage.")
            return redirect(back)
        if op == "skip":
            if found["status"] == "waiting":
                store().finish_followup(owner, fid, "skipped")
            flash("Skipped.")
            return redirect(back)
        if op in ("went", "notwent") and found["status"] == "uncertain":   # review 5: the user answers for it
            store().finish_followup(owner, fid, "sent" if op == "went" else "waiting")
            flash("Thanks. Marked as sent." if op == "went" else "Thanks. It is waiting again.")
            return redirect(back)
        if op != "send":
            abort(400)
        if live_url_problem():   # first, as for first emails (review 4)
            flash(live_url_problem())
            return redirect(back)
        adapter = adapter_for(config, calendars(), owner)
        if adapter is None:
            flash("Connect your Gmail first. Nothing was sent.")
            return redirect(back)
        draft = store().draft(owner, int(found["draft_id"])) or {}
        run = own_run(owner, int(draft.get("run_id") or 0))
        result = send_followup(owner, fid, store=store(), adapter=adapter, sender=store().sender(owner),
                               inputs=RunInputs.from_dict(run["inputs"]), unsubscribe_url=unsubscribe_url(owner))
        flash({"sent": "Sent." if not config.demo else "Saved to the test outbox.",
               "uncertain": "Gmail did not answer in time. Check your Sent folder before sending again.",
               "failed": "Gmail refused it. Nothing was sent."}.get(result, "Not sent: " + result.removeprefix("held: ") + "."))
        return redirect(back)

    @app.post("/work/outreach/drafts/<int:draft_id>/resolve", endpoint="work_outreach_resolve")
    def work_outreach_resolve(draft_id: int) -> Any:
        owner = post_guard()
        draft = own_draft(owner, draft_id)
        resolve_uncertain(owner, draft_id, str(request.form.get("outcome") or ""), store=store())
        return redirect(lead_back(draft["run_id"], draft["prospect_id"], f"draft-{draft_id}"))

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
            log.warning("Connecting Gmail failed (code=%s)", error.code)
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

    # ------------------------------------------------------------------ public lead audit page (value lift)
    @app.get("/a/<token>", endpoint="outreach_audit")
    def outreach_audit(token: str) -> Any:
        """What the research found about one business, for that business: its own public, cited details only (never
        another business's, never the sender's other leads). The signed token is the authority; a deleted search or a
        changed token is a 404. Read only: no fetch and no AI call."""
        from gambit.outreach.optout import read_audit_token
        found = read_audit_token(token[:400], secret())
        if found is None:
            abort(404)
        owner, pid = found
        prospect = store().prospect(owner, pid)
        if prospect is None or not (prospect.get("details") or {}).get("brief"):
            abort(404)
        run = store().run(owner, prospect["run_id"]) or {}
        sender = store().sender(owner) or {}
        response = page_response(render_template("outreach_audit.html", page="", prospect=prospect,
                                                 det=prospect.get("details") or {}, sender=sender,
                                                 service=(run.get("inputs") or {}).get("service", "")))
        response.headers["X-Robots-Tag"] = "noindex"
        return response

    # ------------------------------------------------------------------ public unsubscribe
    @app.route("/u/<token>", methods=["GET", "POST"], endpoint="outreach_unsubscribe")
    def outreach_unsubscribe(token: str) -> Any:
        # 2026-12-13 (secret rotation): a link signed before the secret changed still works, but only for an address this
        # business really emailed, so the old secret cannot be used to unsubscribe anyone else. A link that does not
        # work says how to stop the emails instead of a bare "not found".
        found = read_token_rotated(token[:400], secret(), tuple(app.config.get("OUTREACH_OPTOUT_PREVIOUS", lambda: ())()))
        if found is not None and not found[2] and not store().contacted(found[0], found[1]):
            found = None
        if found is None:
            return page_response(render_template("outreach_unsubscribe.html", page="", done=False, broken=True)), 404
        owner, address, _current = found
        if request.method == "POST":
            store().suppress(owner, address, "unsubscribe")
            return page_response(render_template("outreach_unsubscribe.html", page="", done=True))
        return page_response(render_template("outreach_unsubscribe.html", page="", done=False, token=token))

    # ------------------------------------------------------------------ call list (2026-12-13)
    from gambit.web.call_routes import register_call_routes

    register_call_routes(app, guard=guard, post_guard=post_guard, store=store, framed=framed, flash=flash,
                         pop_notice=lambda: session.pop("outreach_notice", None))


def _brief_note(prospect: dict[str, Any], det: dict[str, Any]) -> str:
    """The research brief as a plain note, every line with its source (one product, 2026-11-26; review M6)."""
    b = det.get("brief") or {}
    lines = [f"From Outreach: {prospect.get('organization') or ''}"]

    def cite(url: Any) -> str:
        return f" ({url})" if url else ""
    if b.get("what"):
        lines.append(f"What they do: {b['what'].get('text', '')}{cite(b['what'].get('source_url'))}")
    if b.get("owner"):
        lines.append(f"Owner: {b['owner'].get('text', '')}{cite(b['owner'].get('source_url'))}")
    for c in (det.get("phones") or [])[:1]:
        lines.append(f"Phone: {c.get('value', '')}{cite(c.get('source_url'))}")
    for c in (det.get("addresses") or [])[:1]:
        lines.append(f"Address: {c.get('value', '')}{cite(c.get('source_url'))}")
    for r in b.get("ratings") or []:
        lines.append(f"Rating: {r.get('stars')} on {r.get('on')}" + (f", {r.get('reviews')} reviews" if r.get("reviews") else "")
                     + cite(r.get("source_url")))
    for s in b.get("signals") or []:
        lines.append(f"Why they need you: \"{s.get('quote', '')}\"{cite(s.get('source_url'))}")
    for n in det.get("needs") or []:
        if n.get("fits"):
            lines.append(f"Seen: {n.get('gap', '')}{cite(n.get('source_url'))}")
    email_from = det.get("email_from") or {}
    if prospect.get("contact_email"):
        how = email_from.get("how")
        where = " (you added it)" if how == "typed" else (f" (from {how}{', ' + email_from['source_url'] if email_from.get('source_url') else ''})"
                                                          if how else "")
        lines.append(f"Email: {prospect['contact_email']}{where}")
    return "\n".join(lines)

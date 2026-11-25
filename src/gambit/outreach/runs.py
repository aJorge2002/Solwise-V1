"""One outreach run (2026-11-21): candidates -> the candidate's own pages -> qualification with evidence -> drafts.

``execute`` is the synchronous core (pure apart from the injected dependencies). ``start_background`` runs it in a daemon
thread after the user's Run press; the run page shows its progress. Hard caps: the requested count (at most 25 drafts),
600 seconds of wall time, the per run spending cap and the user's AI limits in the ledger. Paid calls are reserved at
their worst case before the request and settled after it; one request, no retry. Nothing is ever sent from here.

Round 2 (2026-11-22, owner): a live event feed (steps, results and the AI's reasoning summaries) and the AI's fit
judgement as a middle ground: the AI decides how well a business fits, code keeps the contact, area and opt out rules."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits
from gambit.outreach.buyers import RunInputs
from gambit.outreach.checks import copy_problems, protected_spans
from gambit.outreach.config import OutreachConfig
from gambit.outreach.drafting import SYSTEM_PROMPT, Writer, build_packet, offline_repair, offline_write
from gambit.outreach.fit import FIT_PROMPT, validate_fit
from gambit.outreach.htmlparse import INJECTION_RE
from gambit.outreach import claude_client
from gambit.outreach.details import Details, apply_gap_fill, details_from_json, free_details
from gambit.outreach.openai_client import MAX_ANALYSIS_TOKENS, MAX_SEARCH_TOKENS, MAX_WRITE_TOKENS
from gambit.outreach.profile import page_text
from gambit.outreach.qualify import EvidenceItem, qualify
from gambit.outreach.sources import Candidate, collect_pages, dedupe, domain_of
from gambit.outreach.store import OutreachStore
from gambit.research.safe_fetch import FetchBlocked

log = logging.getLogger(__name__)
MAX_SECONDS = 600
PROVIDER = "openai"
PURPOSE_WRITE = "outreach_draft"
PURPOSE_SEARCH = "outreach_search"
PURPOSE_FIT = "outreach_fit"
PURPOSE_PROFILE = "outreach_profile"
PURPOSE_DETAILS = "outreach_details"
MAX_WRITE_OUTPUT = MAX_WRITE_TOKENS     # worst case reserved = the most the client lets the model produce
MAX_SEARCH_INPUT, MAX_SEARCH_OUTPUT = 60_000, MAX_SEARCH_TOKENS   # three searches bring in many result pages
MAX_DETAILS_INPUT, MAX_DETAILS_OUTPUT = 60_000, claude_client.MAX_DETAILS_TOKENS
MAX_SEARCHES = claude_client.WEB_SEARCH_TOOL["max_uses"]
SEARCH_WHEN_FEWER_THAN = 3   # times the requested drafts: below that, the web search tops up the map's list
FIT_PAGE_CHARS = 6000
DEFAULT_FIT_MIN = 6


class BudgetStop(Exception):
    """The run's spending cap or the user's AI limit was reached."""


@dataclass
class RunDeps:
    config: OutreachConfig
    ledger: AiLedger
    limits: Limits
    candidates: Callable[[RunInputs], list[Candidate]]
    fetcher_factory: Callable[[str], Any]
    writer: Writer | None = None        # None: the free offline writer
    searcher: Any = None                 # an OpenAIClient with .search, or None
    assessor: Any = None                 # an OpenAIClient with .assess, or None (no AI fit judgement)
    detailer: Any = None                 # a ClaudeClient with .find_details, or None (free details only)
    empty_message: str | None = None     # shown when no candidate was found at all (for example: no search set up)
    fit_min: int = DEFAULT_FIT_MIN       # AI fit score needed to draft; lower scores are held for the user
    source_label: str = "the map"        # how the candidate source is named in the live feed
    clock: Callable[[], float] = time.monotonic
    max_seconds: int = MAX_SECONDS
    now_text: Callable[[], str] = field(default=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


class _Meter:
    """Per run spending: the run cap here, the user's and the app's limits in the ledger."""

    def __init__(self, owner: str, deps: RunDeps) -> None:
        self.owner, self.deps, self.spent = owner, deps, 0

    def call(self, purpose: str, est_input: int, max_output: int, fn: Callable[[], tuple[Any, int, int]], *,
             client: Any = None, max_searches: int = 0) -> Any:
        """``max_searches``: web searches the call may make (Claude charges each); ``client`` reports how many it made."""
        cfg = self.deps.config.openai
        if cfg is None:
            raise BudgetStop("Paid writing is not set up.")
        search_fee = cfg.search_micro_per_call
        worst = cfg.pricing.cost_micro(est_input, max_output) + max_searches * search_fee
        if self.spent + worst > self.deps.config.run_max_micro:
            raise BudgetStop("This run used its spending budget. The drafts so far are kept.")
        try:
            reservation = self.deps.ledger.reserve(self.owner, provider=cfg.provider or PROVIDER, model=cfg.model, purpose=purpose,
                                                   max_cost_micro=worst, limits=self.deps.limits, credits=0)
        except BudgetExceeded:
            raise BudgetStop("Your AI budget is used up for now. The drafts so far are kept.") from None
        try:
            result, inp, out = fn()
        except Exception as error:
            code = getattr(error, "code", "unexpected")
            # the provider billed these (it answered, but cut off, declined or unreadable): charge the worst case reserved
            billed = code in ("timeout", "unexpected", "truncated", "refused", "malformed")
            self.deps.ledger.fail(reservation, error_code=str(code), charge_micro=worst if billed else 0)
            self.spent += worst if billed else 0
            raise
        searches = int(getattr(client, "last_searches", 0) or 0)
        cost = cfg.pricing.cost_micro(inp, out) + searches * search_fee if inp or out else worst
        self.deps.ledger.settle(reservation, input_tokens=inp or est_input, output_tokens=out or max_output,
                                tokens_reported=bool(inp or out), cost_micro=cost)
        self.spent += cost
        return result


def _limit(deps: RunDeps, openai_max: int, claude_max: int) -> int:
    """The worst case reserved for one call: the most that provider's client lets the model produce (Claude's adaptive
    thinking counts as output, so its limits are higher)."""
    ai = deps.config.openai
    return claude_max if ai is not None and ai.provider == "claude" else openai_max


def _thought(note: Callable[[str, str], None], client: Any) -> None:
    summary = getattr(client, "last_summary", "") or ""
    if summary and not INJECTION_RE.search(summary):   # summaries can echo page text: planted instructions are not shown
        note("thought", summary)


def make_draft(owner: str, run_id: int, prospect: dict[str, Any], sender: dict[str, Any], inputs: RunInputs, *,
               store: OutreachStore, deps: RunDeps, meter: _Meter, note: Callable[[str, str], None] | None = None) -> int:
    """Write, check and save one draft for a qualified (or approved) prospect. Returns the draft id. A draft that still
    fails the copy checks after one repair is saved as held with its problems."""
    note = note or (lambda kind, text: None)
    packet = build_packet(sender, inputs, prospect)
    if deps.writer is None:
        draft = offline_write(packet)
    else:
        est = len(SYSTEM_PROMPT) // 3 + len(str(packet)) // 3 + 50
        draft = meter.call(PURPOSE_WRITE, est, _limit(deps, MAX_WRITE_OUTPUT, claude_client.MAX_WRITE_TOKENS), lambda: deps.writer.write(packet))
        _thought(note, deps.writer)
    problems = copy_problems(packet, draft, sender, prospect)
    if problems:
        repaired = offline_repair(draft, protected_spans(sender, prospect))
        if copy_problems(packet, repaired, sender, prospect) and deps.writer is not None:
            note("step", "Rewriting the draft once to fix: " + problems[0])
            est = len(SYSTEM_PROMPT) // 3 + len(str(packet)) // 3 + 400
            try:
                repaired = meter.call(PURPOSE_WRITE, est, _limit(deps, MAX_WRITE_OUTPUT, claude_client.MAX_WRITE_TOKENS),
                                      lambda: deps.writer.write(packet, repair_notes=problems, previous=draft))
                _thought(note, deps.writer)
            except BudgetStop:
                pass
        draft, problems = repaired, copy_problems(packet, repaired, sender, prospect)
    if problems:
        note("result", f"Draft for {prospect.get('organization')} needs your edit: {problems[0]}")
    return store.add_draft(owner, run_id, prospect["id"], draft["subject"], draft["body"], draft.get("facts_used", []),
                           "held" if problems else "proposed", problems)


def _judge(cand: Candidate, domain: str, pages: list, inputs: RunInputs, sender: dict[str, Any], deps: RunDeps, meter: _Meter,
           note: Callable[[str, str], None], skip_email: Callable[[str], bool] | None = None):
    """Rules first, then (when set up) the AI's fit judgement on top: the middle ground the owner chose."""
    when = deps.now_text()
    d = qualify(cand.name, domain, pages, inputs, when)
    if deps.assessor is None or d.decision == "skipped":   # code's no (out of area, unusable inbox) is never overridden
        return d
    no_location = d.reason.startswith("where the work")
    # What the contact rules say regardless of area: the AI is only paid for when an email could ever be sent.
    probe = qualify(cand.name, domain, pages, inputs, when, area_confirmed=("", "", "")) if no_location else d
    email = probe.contact_email or ""
    if not email or probe.email_status != "published" or probe.decision == "skipped" or (skip_email and skip_email(email)):
        return d
    profile = sender.get("profile") or {}
    payload = {"offer": {"service": inputs.service, "from": sender.get("business_name", ""), "summary": profile.get("summary", ""),
                         "ideal_buyers": [inputs.kind.label, *inputs.extra_words], "places": [*inputs.cities, *inputs.zips]},
               "organization": cand.name, "pages": page_text(pages, FIT_PAGE_CHARS)}
    est = (len(FIT_PROMPT) + len(str(payload))) // 3 + 50
    try:
        raw = meter.call(PURPOSE_FIT, est, MAX_ANALYSIS_TOKENS, lambda: deps.assessor.assess(payload))
    except BudgetStop:
        raise
    except Exception as error:   # a refusal or a bad reply never stops the run: the rules' decision stands
        note("result", f"{cand.name}: the AI check did not work, so the rules decided.")
        log.info("Outreach fit check failed (%s)", getattr(error, "code", type(error).__name__))
        return d
    _thought(note, deps.assessor)
    fit = validate_fit(raw, pages, inputs)
    if fit.location_ok and no_location:   # only fills a gap: never overrides an out of area finding
        d = qualify(cand.name, domain, pages, inputs, when, area_confirmed=(fit.location_city, fit.location_quote, fit.location_url))
    for r in fit.reasons:
        d.evidence.append(EvidenceItem(f"R{len(d.evidence) + 1}", "fit", r.url, r.quote, when, {"reason": r.text}))
    d.background = fit.background
    d.fit_score = fit.score
    d.fit_reason = next((r.text for r in fit.reasons if r.text), "")
    contact_ok = bool(d.contact_email) and d.email_status == "published"
    in_area = d.site_city is not None or d.site_zip is not None   # set only once the area check passed (else skipped/held)
    if contact_ok and in_area and d.decision in ("qualified", "held"):
        if fit.score < deps.fit_min:
            d.decision = "held"
            d.reason = f"AI fit only {fit.score}/10" + (f": {d.fit_reason}" if d.fit_reason else "")
            d.next_action = "Approve it if you still want to write to them"
        elif fit.fits and fit.reasons:   # promotion needs at least one verified reason; otherwise the rules' decision stands
            d.decision = "qualified"
            d.reason = f"AI fit {fit.score}/10: {d.fit_reason}" if d.fit_reason else f"AI fit {fit.score}/10"
            d.next_action = inputs.next_step
    return d


def _place(inputs: RunInputs) -> str:
    return ", ".join((*inputs.cities, *inputs.zips))


def fill_details(owner: str, prospect: dict[str, Any], inputs: RunInputs, *, store: OutreachStore, deps: RunDeps,
                 meter: _Meter, note: Callable[[str, str], None] | None = None) -> None:
    """Paid gap fill for a prospect's missing phone or address (qualified in a run, or held and then approved). A value
    is kept only when a cited, allowed source names the business; otherwise the card says where it was looked for."""
    note = note or (lambda kind, text: None)
    details = details_from_json(json.dumps(prospect.get("details") or {}))
    missing = details.missing()
    if not missing or deps.detailer is None:
        return
    org, site = str(prospect.get("organization") or ""), str(prospect.get("website") or "")
    note("step", f"Looking up {' and '.join(missing)} for {org}...")
    try:
        raw = meter.call(PURPOSE_DETAILS, MAX_DETAILS_INPUT, MAX_DETAILS_OUTPUT,
                         lambda: deps.detailer.find_details(org, site, _place(inputs), missing),
                         client=deps.detailer, max_searches=MAX_SEARCHES)
    except BudgetStop:
        raise
    except Exception as error:   # a failed lookup never stops the run: the card says where it was looked for
        log.info("Outreach details lookup failed (%s)", getattr(error, "code", type(error).__name__))
        raw = {"text": "", "citations": []}
    details = apply_gap_fill(details, org, str(prospect.get("domain") or domain_of(site)), raw)
    store.set_prospect_details(owner, int(prospect["id"]), details.to_json())


def fill_details_later(owner: str, prospect_id: int, inputs: RunInputs, *, store: OutreachStore, deps: RunDeps) -> threading.Thread:
    """Approve's lookup off the request (review fix, 2026-11-23): a web lookup can take minutes, past the tunnel's limit."""
    def work() -> None:
        try:
            prospect = store.prospect(owner, prospect_id)
            if prospect is not None:
                fill_details(owner, prospect, inputs, store=store, deps=deps, meter=_Meter(owner, deps))
        except Exception as error:   # a background lookup never surfaces as an error page; the card says where it looked
            log.info("Outreach details lookup after approve failed (%s)", type(error).__name__)
    thread = threading.Thread(target=work, name="outreach-details", daemon=True)
    thread.start()
    return thread


def _first_details(pages: list, cand: Candidate, d: Any) -> Details:
    details = free_details(pages, cand)
    background = list(getattr(d, "background", None) or [])
    details.background = {"text": " ".join(b.text for b in background),
                          "sources": list(dict.fromkeys(b.url for b in background))}
    if details.missing():
        details.checked = ["their website", "OpenStreetMap"]
    return details


def execute(owner: str, run_id: int, *, store: OutreachStore, deps: RunDeps) -> None:
    run = store.run(owner, run_id)
    if run is None:
        return
    inputs = RunInputs.from_dict(run["inputs"])

    def note(kind: str, text: str) -> None:
        try:
            store.add_event(owner, run_id, kind, text)
        except Exception:   # the feed never stops a run
            log.info("Outreach event not saved")

    sender = store.sender(owner)
    if not sender or not sender.get("business_name") or not any(f.get("approved") for f in sender.get("facts", [])):
        store.update_run(owner, run_id, status="failed", message="Add your sender details and one approved fact first.")
        note("result", "Stopped: add your sender details and one approved fact first.")
        return
    started = deps.clock()
    meter = _Meter(owner, deps)
    counts = {"found": 0, "qualified": 0, "held": 0, "skipped": 0, "drafted": 0}
    status, message = "done", ""
    places = ", ".join((*inputs.cities, *inputs.zips))
    who = inputs.kind.label.lower() if inputs.buyer_kind != "other" else ", ".join(inputs.extra_words)
    note("step", f"Looking for {who} in {places} who could buy {inputs.service}.")
    ai = deps.config.openai
    ai_name = "Claude" if ai is not None and ai.provider == "claude" else "OpenAI"
    try:
        note("step", f"Searching {deps.source_label} in {places}...")
        candidates = list(deps.candidates(inputs))
        note("result", f"{len(candidates)} with a website found on {deps.source_label}.")
        if deps.searcher is not None and len(candidates) < SEARCH_WHEN_FEWER_THAN * inputs.count:
            from gambit.outreach.sources import search_query
            query = search_query(inputs)
            note("step", f"Asking {ai_name} to search the web for more...")
            try:
                found = meter.call(PURPOSE_SEARCH, MAX_SEARCH_INPUT, _limit(deps, MAX_SEARCH_OUTPUT, claude_client.MAX_SEARCH_TOKENS), lambda: deps.searcher.search(query),
                                   client=deps.searcher, max_searches=MAX_SEARCHES)
                _thought(note, deps.searcher)
                note("result", f"{ai_name} suggested {len(found)} more. Each site is still read and checked here.")
                candidates += found
            except BudgetStop:
                raise
            except Exception as error:
                note("result", f"{ai_name} search did not work this time; carrying on with what was found.")
                log.info("Outreach search failed (code=%s)", getattr(error, "code", type(error).__name__))
        unique = dedupe(candidates)
        for n, cand in enumerate(unique, 1):
            if counts["drafted"] >= inputs.count:
                break
            if deps.clock() - started > deps.max_seconds:
                status, message = "stopped", "This run reached its time limit. The drafts so far are kept."
                break
            counts["found"] += 1
            domain = domain_of(cand.website)
            note("step", f"Reading {domain} ({n} of {len(unique)})...")
            try:
                pages = collect_pages(deps.fetcher_factory(cand.website), cand.website)
            except FetchBlocked as blocked:
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, the site could not be read ({blocked.code.replace('_', ' ')}).")
                log.info("Outreach could not read %s (%s)", domain, blocked.code)
                store.update_run(owner, run_id, **counts)
                continue
            d = _judge(cand, domain, pages, inputs, sender, deps, meter, note,
                       skip_email=lambda e: store.is_suppressed(owner, e) or store.contacted(owner, e) or store.has_contact(owner, e))
            pid = store.add_prospect(owner, run_id, cand.name, domain, cand.website, cand.source, d)
            if pid is None:   # this owner already has this contact from an earlier run
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, already in an earlier search.")
                store.update_run(owner, run_id, **counts)
                continue
            store.set_prospect_details(owner, pid, _first_details(pages, cand, d).to_json())
            if d.decision == "qualified":
                fill_details(owner, store.prospect(owner, pid), inputs, store=store, deps=deps, meter=meter, note=note)
            key = {"qualified": "qualified", "held": "held"}.get(d.decision, "skipped")
            counts[key] += 1
            label = {"qualified": "good fit", "held": "held for you", "skipped": "skipped"}[key]
            note("result", f"{cand.name}: {label}. {d.reason[:1].upper() + d.reason[1:]}")
            if d.decision == "qualified" and not store.is_suppressed(owner, d.contact_email or "") \
                    and not store.contacted(owner, d.contact_email or ""):
                note("step", f"Drafting email {counts['drafted'] + 1} of {inputs.count} for {cand.name}...")
                make_draft(owner, run_id, store.prospect(owner, pid), sender, inputs, store=store, deps=deps, meter=meter, note=note)
                counts["drafted"] += 1
            store.update_run(owner, run_id, **counts)
    except BudgetStop as stop:
        status, message = "stopped", str(stop)
    except Exception as error:   # never show internals; the drafts so far are kept
        log.error("Outreach run failed (%s)", type(error).__name__)
        status, message = "failed", "Something went wrong during this run. The drafts so far are kept."
    if status == "done":
        if counts["found"] == 0:
            message = deps.empty_message or "No businesses were found for these places. Try other cities, ZIP codes or kinds of buyer."
        else:
            message = f"Found {counts['found']}, drafted {counts['drafted']}."
    store.update_run(owner, run_id, status=status, message=message, cost_micro=meter.spent, **counts)
    note("result", ("Done. " if status == "done" else "Stopped. ") + message)


def start_background(owner: str, run_id: int, *, store: OutreachStore, deps: RunDeps) -> threading.Thread:
    thread = threading.Thread(target=execute, args=(owner, run_id), kwargs={"store": store, "deps": deps},
                              name=f"outreach-run-{run_id}", daemon=True)
    thread.start()
    return thread


def recover(store: OutreachStore) -> int:
    """At startup: runs left 'running' by a restart become 'interrupted'; drafts left 'submitting' become 'uncertain'."""
    store.release_submitting()
    return store.mark_interrupted()

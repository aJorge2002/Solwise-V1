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
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from itertools import islice
from typing import Any

from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits
from gambit.outreach.buyers import RunInputs
from gambit.outreach.checks import copy_problems, protected_spans, verbatim_facts
from gambit.outreach.config import OutreachConfig
from gambit.outreach.drafting import PRO_PROMPT, SYSTEM_PROMPT, Writer, build_packet, offline_repair, offline_write
from gambit.outreach.fit import FIT_PROMPT, validate_fit
from gambit.outreach.htmlparse import INJECTION_RE
from gambit.outreach import buyer_type, claude_client
from gambit.outreach.details import Details, apply_gap_fill, details_from_json, free_details
from gambit.outreach.openai_client import MAX_ANALYSIS_TOKENS, MAX_SEARCH_TOKENS, MAX_WRITE_TOKENS
from gambit.outreach.profile import page_text
from gambit.outreach import needs as lead_needs
from gambit.outreach.brief import Brief, add_page_sources, parse_brief
from gambit.outreach.brief import page_text as source_text
from gambit.outreach.cache import business_key
from gambit.outreach.cards import email_group, ready_breakdown
from gambit.outreach.htmlparse import parse as parse_html
from gambit.outreach.details import Contact, format_phone, normalize_phone
from gambit.outreach.page_cache import read_site
from gambit.outreach.qualify import ADDR_RE, Decision, EvidenceItem, qualify
from gambit.outreach.sources import (MAX_MAP_PAGES, Candidate, collect_pages, dedupe, domain_of, has_site, name_key, search_query,
                                     trade_words)
from gambit.outreach.store import OutreachStore
from gambit.outreach.textrules import WANTS_RE
from gambit.research.safe_fetch import FetchBlocked

log = logging.getLogger(__name__)
MAX_SECONDS = 1200   # 2026-11-25 (owner: "push limits a bit"): room for several search rounds and lookups
PROVIDER = "openai"
PURPOSE_WRITE = "outreach_draft"
PURPOSE_SEARCH = "outreach_search"
PURPOSE_FIT = "outreach_fit"
PURPOSE_PROFILE = "outreach_profile"
PURPOSE_DETAILS = "outreach_details"
PURPOSE_BRIEF = "outreach_brief"
SOURCE_FETCH_SECONDS = 10
MAX_BRIEF_INPUT, MAX_BRIEF_OUTPUT = 60_000, claude_client.MAX_BRIEF_TOKENS
MAX_BRIEF_SEARCHES = claude_client.BRIEF_SEARCH_TOOL["max_uses"]
PRO_MAX_SECONDS = 1800      # 2026-11-26 (Outreach Pro): a brief and three messages per lead need more time than drafts did
PRO_MAX_ROUNDS = 8          # the broad search, one per trade word, then the widening rounds
MAX_WRITE_OUTPUT = MAX_WRITE_TOKENS     # worst case reserved = the most the client lets the model produce
MAX_SEARCH_INPUT, MAX_SEARCH_OUTPUT = 120_000, MAX_SEARCH_TOKENS   # several searches bring in many result pages
MAX_DETAILS_INPUT, MAX_DETAILS_OUTPUT = 60_000, claude_client.MAX_DETAILS_TOKENS
MAX_SEARCHES = claude_client.WEB_SEARCH_TOOL["max_uses"]
MAX_CANDIDATE_SEARCHES = claude_client.CANDIDATE_SEARCH_TOOL["max_uses"]
MAX_SEARCH_ROUNDS = 4   # 2026-11-25 (owner: "if I want 10 leads, I expect 10"): Claude searches again until the count is met
PER_LEAD_BUDGET_MICRO = 300_000      # the run cap grows with the leads asked for: $0.30 a lead...
RAISED_RUN_CAP_MICRO = 6_000_000     # ...up to $6 a run (the configured cap still applies when it is higher)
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
    researcher: Any = None               # 2026-11-26: a ClaudeClient with .research: the Outreach Pro path (brief per lead)
    area_factory: Callable[[RunInputs], Any] | None = None   # RunInputs -> area.RunArea (25 miles), or None
    places: Any = None                   # 2026-11-26: Google listings add on (places.PlacesClient), off without a key
    empty_message: str | None = None     # shown when no candidate was found at all (for example: no search set up)
    fit_min: int = DEFAULT_FIT_MIN       # AI fit score needed to draft; lower scores are held for the user
    source_label: str = "the map"        # how the candidate source is named in the live feed
    clock: Callable[[], float] = time.monotonic
    max_seconds: int = MAX_SECONDS
    now_text: Callable[[], str] = field(default=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    cache: Any = None                    # 2026-12-08: cache.ResearchCache shared research, or None (always pay)
    # 2026-12-08 (integration): the agency's current clients (name keys, website domains), left out of every run
    known_clients: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset())
    # 2026-12-12 (Leads): the next map page, (inputs, page, places with more) -> sources.Found, or None (no paging). A run
    # with no web search reads further down the map until it has its leads, the map has no more, or MAX_MAP_PAGES.
    more_candidates: Callable[[RunInputs, int, tuple[str, ...] | None], Any] | None = None
    # 2026-12-19 (business profiles): told which profile customer categories each map listing was found as, so the
    # results page can explain each business; None leaves runs exactly as before
    attribute: Callable[[str, int, list[Candidate]], None] | None = None
    research_budget: int = 0   # 2026-12-13: the user's approved spend for this search (caps _Meter); 0 = no cap set here
    # 2026-12-19 (contact intelligence): the regional website index (website_index), or None. Looked up locally for a
    # business with no website or one that would not open; the finding is stored for review, never applied.
    sites_db: Any = None
    # 2026-12-19 (contact intelligence): the profile services a business was found for, (owner, run, candidate) ->
    # "service, service" or "". Ranks the people found during the search the way "Research further" does.
    service_for: Callable[[str, int, Candidate], str] | None = None
    read_ahead: int = 0   # 2026-12-21: how many businesses' websites a free search reads at once (0: one at a time)
    pages: Any = None     # 2026-12-21: page_cache.PageCache, public pages read this week, or None (always read)


FIRST_LIST_PAGE = 3   # Nationwide starts with this many pages more than one (240 listings)


# 2026-12-21: websites being read at once by every search together. The server has 2 GB of memory: two searches run at full
# speed, more share it and take longer.
READING = threading.BoundedSemaphore(40)


class _ReadAhead:
    """Reads several businesses' websites side by side (2026-12-21) and hands each over as soon as it is read, so one
    slow site never holds up the rest. Each business has its own reader: one site is never asked for two pages at once.
    ``read_ahead`` 0 reads them one at a time, in the listed order."""

    def __init__(self, deps: RunDeps, cands: list[Candidate]) -> None:
        self.deps, self.cands, self.size, self.closed = deps, cands, max(0, deps.read_ahead), False
        self.pool = ThreadPoolExecutor(self.size, thread_name_prefix="outreach-read") if self.size else None

    def _read(self, cand: Candidate) -> list:
        with READING:
            return [] if self.closed else read_site(self.deps.fetcher_factory, cand.website, self.deps.pages)

    def each(self, stop: Callable[[], bool]) -> Iterator[tuple[Candidate, Callable[[], list]]]:
        """(business, a call that returns its pages or raises what reading raised), until all are read or ``stop``."""
        if self.pool is None:
            for cand in self.cands:
                yield cand, partial(self._read, cand)
            return
        waiting: dict[Future, Candidate] = {}
        rest = iter(self.cands)
        while True:
            for cand in islice(rest, self.size - len(waiting)):
                waiting[self.pool.submit(self._read, cand)] = cand
            if not waiting:
                return
            done, _ = wait(waiting, timeout=0.5, return_when=FIRST_COMPLETED)
            if not done and stop():
                return
            for future in done:
                yield waiting.pop(future), future.result

    def close(self) -> None:
        self.closed = True   # a read still waiting for its turn is dropped
        if self.pool is not None:   # reads already under way end on their own time limit; nothing waits for them
            self.pool.shutdown(wait=False, cancel_futures=True)


class _Meter:
    """Per run spending: the run cap here, the user's and the app's limits in the ledger."""

    def __init__(self, owner: str, deps: RunDeps, leads: int = 0, *, run: tuple[Any, int, int] | None = None) -> None:
        """``run``: (store, run_id, approved budget) of a paid search; each call then reserves its worst case on that
        search first, atomically, so concurrent actions share one budget (2026-12-14, owner)."""
        self.owner, self.deps, self.spent, self.run = owner, deps, 0, run
        configured = deps.config.run_max_micro
        self.cap = max(configured, min(leads * PER_LEAD_BUDGET_MICRO, max(configured, RAISED_RUN_CAP_MICRO)))
        if getattr(deps, "research_budget", 0) > 0:   # 2026-12-13 (owner): never more than the user approved for this search
            self.cap = min(self.cap, deps.research_budget)

    def call(self, purpose: str, est_input: int, max_output: int, fn: Callable[[], tuple[Any, int, int]], *,
             client: Any = None, max_searches: int = 0) -> Any:
        """``max_searches``: web searches the call may make (Claude charges each); ``client`` reports how many it made."""
        cfg = self.deps.config.openai
        if cfg is None:
            raise BudgetStop("Paid writing is not set up.")
        search_fee = cfg.search_micro_per_call
        model, pricing = cfg.route(purpose)   # 2026-12-08: a job may run on the cheaper model, at that model's prices
        worst = pricing.cost_micro(est_input, max_output) + max_searches * search_fee
        if self.spent + worst > self.cap:
            raise BudgetStop("This run used its spending budget. The drafts so far are kept.")
        if self.run is not None:
            store, run_id, budget = self.run
            if not store.reserve_run_spend(self.owner, run_id, worst, budget):
                raise BudgetStop("The paid AI research you approved for this search is used up. Nothing more was spent.")
        try:
            reservation = self.deps.ledger.reserve(self.owner, provider=cfg.provider or PROVIDER, model=model, purpose=purpose,
                                                   max_cost_micro=worst, limits=self.deps.limits, credits=0)
        except BudgetExceeded:
            self._settle_run(worst, 0)
            raise BudgetStop("Your AI budget is used up for now. The drafts so far are kept.") from None
        try:
            result, inp, out = fn()
        except Exception as error:
            code = getattr(error, "code", "unexpected")
            # the provider billed these (it answered, but cut off, declined or unreadable): charge the worst case reserved
            billed = code in ("timeout", "unexpected", "truncated", "refused", "malformed")
            self.deps.ledger.fail(reservation, error_code=str(code), charge_micro=worst if billed else 0)
            self.spent += worst if billed else 0
            self._settle_run(worst, worst if billed else 0)
            raise
        searches = int(getattr(client, "last_searches", 0) or 0)
        cost = pricing.cost_micro(inp, out) + searches * search_fee if inp or out else worst
        self.deps.ledger.settle(reservation, input_tokens=inp or est_input, output_tokens=out or max_output,
                                tokens_reported=bool(inp or out), cost_micro=cost)
        self.spent += cost
        self._settle_run(worst, cost)
        return result

    def _settle_run(self, reserved: int, cost: int) -> None:
        if self.run is not None and cost != reserved:
            store, run_id, _budget = self.run
            store.adjust_run_spend(self.owner, run_id, cost - reserved)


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
               store: OutreachStore, deps: RunDeps, meter: _Meter, note: Callable[[str, str], None] | None = None,
               write: Callable[[dict[str, Any]], dict[str, Any]] | None = None) -> int:
    """Write, check and save one draft for a qualified (or approved) prospect. Returns the draft id. A draft that still
    fails the copy checks after one repair is saved as held with its problems."""
    note = note or (lambda kind, text: None)
    packet = build_packet(sender, inputs, prospect, manual_proposal=write is not None)
    if write is not None:   # 2026-12-17: a manual proposal draft's own free writer (proposal_manual.manual_write)
        draft = write(packet)
    elif deps.writer is None:
        draft = offline_write(packet)
    else:
        prompt = PRO_PROMPT if packet.get("pro") else SYSTEM_PROMPT
        est = len(prompt) // 3 + len(str(packet)) // 3 + 50
        draft = meter.call(PURPOSE_WRITE, est, _limit(deps, MAX_WRITE_OUTPUT, claude_client.MAX_WRITE_TOKENS), lambda: deps.writer.write(packet))
        _thought(note, deps.writer)
    problems = copy_problems(packet, draft, sender, prospect)
    if problems:
        # 2026-12-18: an approved résumé excerpt is never rewritten; the checks below still decide the status
        repaired = offline_repair(draft, protected_spans(sender, prospect) + verbatim_facts(sender or {}))
        if copy_problems(packet, repaired, sender, prospect) and deps.writer is not None:
            note("step", "Rewriting the draft once to fix: " + problems[0])
            est += (len(str(draft)) + len(str(problems))) // 3 + 400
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
                           "held" if problems else "proposed", problems, call_opener=str(draft.get("call_opener") or ""),
                           text_message=str(draft.get("text_message") or ""),
                           followup_1=str(draft.get("follow_up_1") or ""), followup_2=str(draft.get("follow_up_2") or ""))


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
    # 2026-12-12 (buyer intent, as Pro's review I4): the reason shown is the verified quote, never the AI's own words,
    # which could claim they are asking for providers when the page only shows what they sell
    d.fit_reason = next((f'"{r.quote}"' for r in fit.reasons if r.quote), "")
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
    if raw.get("text"):   # 2026-12-08: check the named source pages too, since answers rarely carry citations
        raw = add_page_sources(raw, (), lambda url: _read_source(deps, url))
    details = apply_gap_fill(details, org, str(prospect.get("domain") or domain_of(site)), raw)
    store.set_prospect_details(owner, int(prospect["id"]), details.to_json())


def _read_source(deps: RunDeps, url: str) -> str | None:
    """One source page, read with the run's safe fetcher (10 seconds at most), as plain text."""
    fetcher = deps.fetcher_factory(url)
    if hasattr(fetcher, "limit_total"):
        fetcher.limit_total(SOURCE_FETCH_SECONDS)
    got = fetcher.fetch_page(url)
    return source_text(parse_html(got.url, got.html))


def fill_details_later(owner: str, prospect_id: int, inputs: RunInputs, *, store: OutreachStore, deps: RunDeps) -> threading.Thread:
    """Approve's lookup off the request (review fix, 2026-11-23): a web lookup can take minutes, past the tunnel's limit."""
    def work() -> None:
        try:
            prospect = store.prospect(owner, prospect_id)
            if prospect is not None:
                meter = _Meter(owner, deps, run=(store, prospect["run_id"], inputs.research_budget)
                               if deps.research_budget > 0 else None)
                fill_details(owner, prospect, inputs, store=store, deps=deps, meter=meter)
        except Exception as error:   # a background lookup never surfaces as an error page; the card says where it looked
            log.info("Outreach details lookup after approve failed (%s)", type(error).__name__)
    thread = threading.Thread(target=work, name="outreach-details", daemon=True)
    thread.start()
    return thread


def sender_ready(sender: dict[str, Any] | None) -> bool:
    """2026-12-13: the details every email needs (a business name and one approved fact) are in place."""
    sender = sender or {}
    return bool(sender.get("business_name")) and any(f.get("approved") for f in sender.get("facts", []) or [])


def _first_details(pages: list, cand: Candidate, d: Any, needs: list | None = None, service: str = "",
                   inputs: Any = None) -> Details:
    details = free_details(pages, cand)
    found = list(needs or [])
    details.needs = lead_needs.to_dicts(found)
    details.pitch = lead_needs.pitch(found, service)
    details.match = lead_needs.offer_match(pages, service)   # 2026-12-13: evidence tied to the offer itself
    details.contact_form = lead_needs.contact_form(pages)
    if inputs is not None and pages:
        details.buyer_type = buyer_type.check(cand, pages, inputs)   # 2026-12-21: is it the kind of buyer asked for
        unsure = details.buyer_type.get("ok") is False and getattr(d, "fit_score", None) is None
        proof = not details.buyer_type.get("seller") and WANTS_RE.search(details.match.get("quote") or "") or any(e.kind == "vendor_page" for e in getattr(d, "evidence", None) or [])   # what their site lacks, or a word it shares with the offer, says nothing about what kind of business it is
        if unsure and getattr(d, "decision", "") == "qualified" and (details.buyer_type.get("other") or not proof):   # 2026-12-23: shown, and written to only once its owner has looked
            d.decision, d.reason = "held", f"we could not confirm from their site that this is one of: {details.buyer_type['label'].lower()}"
            d.next_action = "Look at their site. Approve it if it fits"
    email = getattr(d, "contact_email", None)
    role = next((e for e in getattr(d, "evidence", None) or [] if e.kind == "role" and (e.data or {}).get("email") == email), None)
    if email and role is not None and not details.email_from:   # where the address was published, and on which domain
        details.email_from = {"how": "their website", "source_url": role.url,
                              **({"other_domain": True} if (role.data or {}).get("cross_domain") else {})}
    background = list(getattr(d, "background", None) or [])
    details.background = {"text": " ".join(b.text for b in background),
                          "sources": list(dict.fromkeys(b.url for b in background))}
    if details.missing():
        details.checked = (["their website", "OpenStreetMap"] if has_site(cand) else
                           ["OpenStreetMap", "web search"] if cand.source.endswith("_search") else ["OpenStreetMap"])
    return details


def _call_lead(cand: Candidate, needs: list, inputs: RunInputs, when: str, why: str) -> Decision:
    """A business to phone, not email (2026-11-25): no website of its own, or one that would not open. Held, never drafted;
    the card shows what it lacks, what to offer and how to reach it."""
    pitch = lead_needs.pitch(needs, inputs.service)
    d = Decision(decision="held", reason=why + (f". {pitch}" if pitch else ""), next_action="Call them")
    url = cand.listing_url or (cand.website if has_site(cand) else "") or "https://www.openstreetmap.org"
    for n in needs:
        d.evidence.append(EvidenceItem(f"R{len(d.evidence) + 1}", "need", n.source_url or url, n.gap, when,
                                       {"offer": n.offer, "fits": n.fits}))
    return d


def execute(owner: str, run_id: int, *, store: OutreachStore, deps: RunDeps) -> None:
    """Run one search. 2026-12-07 audit: whatever goes wrong, the run ends with a final status. An error outside the
    loop's own handler (sender, area or known-business lookups, or the final save) used to kill the thread and leave the
    run 'running', which refused every new run for that owner until the server restarted."""
    try:
        _execute(owner, run_id, store=store, deps=deps)
    except Exception as error:   # noqa: BLE001 - never show internals; mark the run so the owner can start again
        log.error("Outreach run %s failed outside the search loop (%s)", run_id, type(error).__name__, exc_info=True)
        try:
            store.update_run(owner, run_id, status="failed",
                             message="Something went wrong during this run. The drafts so far are kept.")
        except Exception:   # noqa: BLE001 - recover() at the next start marks it interrupted
            log.error("Outreach run %s could not be marked failed", run_id, exc_info=True)


def _execute(owner: str, run_id: int, *, store: OutreachStore, deps: RunDeps) -> None:
    run = store.run(owner, run_id)
    if run is None:
        return
    inputs = RunInputs.from_dict(run["inputs"])

    def note(kind: str, text: str) -> None:
        try:
            store.add_event(owner, run_id, kind, text)
        except Exception:   # the feed never stops a run
            log.info("Outreach event not saved")

    # 2026-12-13 (Leads first run): searching needs no sender details. Emails are written only once the user has them
    # (here during the run, or later when they press Write email on a lead).
    sender = store.sender(owner) or {}
    can_write = sender_ready(sender)
    if not can_write:
        note("step", "Emails are written once you add your details. Finding buyers first.")
    started = deps.clock()
    paid_search = getattr(deps, "research_budget", 0) > 0
    meter = _Meter(owner, deps, inputs.count, run=(store, run_id, deps.research_budget) if paid_search else None)
    counts = {"found": 0, "qualified": 0, "held": 0, "skipped": 0, "drafted": 0}
    status, message = "done", ""
    stop_reason = ""   # 2026-12-12 (Leads): why a free run stopped short of its count (said in the final message)
    emailable = 0   # 2026-12-08: leads with an email address to send to (the rest are to call)
    leads = 0   # 2026-11-25: businesses you can reach (an email draft or a phone) that need what you sell
    # 2026-12-13 (owner): on the free path (no web search, no research) the target is unique businesses ready to email;
    # businesses to call are counted apart and never fill the target
    ready, to_call = 0, 0
    by_group = {"named": 0, "business": 0}   # 2026-12-13 (owner): the email-ready count, said apart
    ready_keys: set[str] = set()   # addresses and their domains already counted, so one business counts once
    # 2026-12-13 (owner): every search, free or paid, counts businesses ready to email; calls are reported apart
    count_ready = True
    places = ("any location" if inputs.anywhere else "the whole business list (Nationwide)" if inputs.nationwide
              else ", ".join((*inputs.cities, *inputs.zips)))
    first_place = (inputs.zips or inputs.cities or ("",))[0]
    who = inputs.kind.label.lower() if inputs.buyer_kind != "other" else ", ".join(inputs.extra_words)
    note("step", f"Looking for {inputs.count} {who} in {places} who need {inputs.service}.")
    if inputs.buyer_kind == "other" and inputs.plan:   # 2026-12-21: how the user's own words were read (own_words)
        from gambit.outreach import own_words
        read = own_words.read(inputs.extra_words)
        note("step", f"Searching for: {read.text}."
             + (" Not searched: " + ", ".join(f'"{w}"' for w in read.left_out) + " (no kind of business named)."
                if read.left_out else ""))
    ai = deps.config.openai
    ai_name = "Claude" if ai is not None and ai.provider == "claude" else "OpenAI"
    searches_done = 0
    searches_failed = 0   # 2026-12-08: failed searches are reported, not counted as searched
    seen_names: set[str] = set()
    seen_domains: set[str] = set()
    if run.get("again_of"):   # Stage 4 Run again: only businesses earlier searches did not find
        seen_names, seen_domains = store.known_businesses(owner, run_id)
        note("step", "Businesses your earlier searches found are left out.")
    pro = deps.researcher is not None and ai is not None and ai.provider == "claude"
    area = deps.area_factory(inputs) if deps.area_factory is not None and not inputs.no_area else None
    near = area.near if area is not None else None
    radius = getattr(area, "radius", 0)
    if pro:
        deps.max_seconds = max(deps.max_seconds, PRO_MAX_SECONDS)
    search_plan: list[str] = ["", *trade_words(inputs)] if pro else []

    client_names, client_domains = deps.known_clients

    def tell_found(cands: Any) -> None:
        if deps.attribute is None or not (inputs.categories or inputs.plan):
            return
        try:
            deps.attribute(owner, run_id, [c for c in cands or [] if getattr(c, "categories", ())])
        except Exception:   # explanations never stop a run
            log.info("Outreach could not record why businesses were found")

    def fresh(cands: list[Candidate]) -> list[Candidate]:
        out = []
        clients = 0
        for c in dedupe(cands):
            key, dom = name_key(c.name), domain_of(c.website)
            if key in seen_names or (dom and dom in seen_domains):
                continue
            if key in client_names or (dom and dom in client_domains):   # already the agency's client: never pitched
                seen_names.add(key)
                clients += 1
                continue
            seen_names.add(key)
            if dom:
                seen_domains.add(dom)
            out.append(c)
        if clients:
            note("result", f"{clients} already your client{'s' if clients != 1 else ''}, left out.")
        return out

    def search_round(n: int) -> list[Candidate]:
        """One Claude web search for businesses not seen yet. Later rounds reach nearby towns and other listing sites."""
        nonlocal searches_done, searches_failed
        searches_done += 1
        trade = search_plan[n] if n < len(search_plan) else ""
        widen = n - (len(search_plan) - 1) if search_plan and n >= len(search_plan) else (n if not search_plan else 0)
        query = search_query(inputs, round_no=widen, exclude=sorted(seen_names), trade=trade, radius=radius)
        # 2026-12-08: the same search (without the "already found" list) within 14 days reuses the saved businesses
        cache_query = search_query(inputs, round_no=widen, trade=trade, radius=radius)
        saved = deps.cache.get_search(cache_query) if deps.cache is not None else None
        if saved is not None:
            new = fresh([Candidate(**{k: c[k] for k in Candidate.__dataclass_fields__ if k in c}) for c in saved
                         if c.get("name")])
            note("result", f"Reused a recent search: {len(new)} new ({sum(1 for c in new if not has_site(c))} with no "
                           "website), no AI cost.")
            return new
        note("step", f"Asking {ai_name} to search the web" + (f" for {trade} businesses" if trade else "")
             + (" (nearby towns and more listing sites)" if widen else "") + ", including businesses with no website...")
        try:
            found = meter.call(PURPOSE_SEARCH, MAX_SEARCH_INPUT, _limit(deps, MAX_SEARCH_OUTPUT, claude_client.MAX_SEARCH_TOKENS),
                               lambda: deps.searcher.search(query), client=deps.searcher, max_searches=MAX_CANDIDATE_SEARCHES)
        except BudgetStop:
            raise
        except Exception as error:
            searches_failed += 1
            note("result", f"{ai_name} search did not work this time; carrying on with what was found.")
            log.info("Outreach search failed (code=%s)", getattr(error, "code", type(error).__name__))
            return []
        _thought(note, deps.searcher)
        if deps.cache is not None:
            deps.cache.put_search(cache_query, [asdict(c) for c in found])
        new = fresh(list(found))
        note("result", f"{ai_name} found {len(new)} new ({sum(1 for c in new if not has_site(c))} with no website).")
        return new

    def out_of_time() -> bool:
        return deps.clock() - started > deps.max_seconds

    def save_site_details(pid: int, details: Details, pages: list, cand: Candidate, decision: Decision) -> None:
        # Only use the pages already fetched. Research stays outside qualification and drafting.
        if pages and decision.decision != "skipped" and not decision.contact_email and (
                not decision.no_email or decision.customer_portal):
            from gambit.outreach.contacts import review
            service = inputs.service
            if deps.service_for is not None:
                try:
                    service = deps.service_for(owner, run_id, cand) or service
                except Exception:   # an explanation lookup never stops a run
                    log.info("Outreach could not read the profile services for a business")
            result = review(pages, cand.name, service,
                            unavailable=lambda emails: store.unavailable_contacts(owner, emails))
            if result["contacts"]:
                details.contact_research = {**result, "from_search": True, "checked_at": deps.now_text()}
        store.set_prospect_details(owner, pid, details.to_json())

    site_failures: dict[int, tuple[str, str]] = {}   # id(candidate) -> (why its website failed, where it forwarded)

    def site_finding(cand: Candidate, batch: list[Candidate]) -> dict[str, Any]:
        """2026-12-19: a local website-index lookup (no network) for a business with no website or a broken one."""
        from gambit.outreach import website_discovery
        failed, target = site_failures.get(id(cand), ("", ""))
        if (deps.sites_db is None and not target) or (failed and failed not in website_discovery.REPLACEABLE):
            return {}
        taken = {domain_of(c.website) for c in batch if c is not cand and has_site(c)} - {""}
        try:
            found = website_discovery.lookup(deps.sites_db, website_discovery.listing_from_candidate(cand),
                                             taken_hosts=taken, failed=failed, redirect_target=target)
        except Exception:   # a broken index file must never stop a search
            log.info("Website index lookup failed")
            return {}
        if found["status"] == "unavailable":
            return {}
        return {**found, "from_search": True, "checked_at": deps.now_text()}

    def target_met() -> bool:
        return (ready if count_ready else leads) >= inputs.count

    def progress() -> str:
        if count_ready:
            return f"{ready} of {inputs.count} ready to email ({to_call} to call)"
        return f"{leads} of {inputs.count} leads"

    def tally_ready(email: Any, domain: Any, group: str = "named") -> str:
        """2026-12-13 (owner): one counting rule for free and paid searches. A lead with an email address counts once
        toward the target (by address or its own site, not the mail domain: many share gmail.com); one without is to
        call. Returns the address ('' for a lead to call)."""
        nonlocal ready, to_call
        address = str(email or "").strip().lower()
        keys = {address, str(domain or "").lower()} - {""}
        if address and not keys & ready_keys:
            ready += 1
            by_group[group if group in by_group else "named"] += 1
            ready_keys.update(keys)
        elif not address:
            to_call += 1
        return address

    def count_lead(pid: int, fits: bool, group: str) -> bool:
        """A lead counts when it can be reached and needs what is sold. A missing phone is looked up (paid) first.
        ``group``: cards.email_group of the stored lead ("" when it is not ready to email)."""
        nonlocal leads, ready, to_call
        emailed = bool(group)
        if not (fits or emailed):
            return False
        prospect = store.prospect(owner, pid)
        if not emailed and not (prospect.get("details") or {}).get("phones"):
            fill_details(owner, prospect, inputs, store=store, deps=deps, meter=meter, note=note)
            prospect = store.prospect(owner, pid)
        det = details_from_json(json.dumps(prospect.get("details") or {}))
        if not emailed and not det.phones:
            note("result", f"{prospect['organization']}: no phone number could be found, so it is not counted as a lead.")
            return False
        det.lead = True
        store.set_prospect_details(owner, pid, det.to_json())
        leads += 1
        address = tally_ready(prospect.get("contact_email") if emailed else "", prospect.get("domain"), group)
        if count_ready:
            note("result", (f"Ready to email {ready} of {inputs.count}" if address else f"To call ({to_call})")
                 + f": {prospect['organization']}.")
        else:
            note("result", f"Lead {leads} of {inputs.count}: {prospect['organization']}.")
        return True

    def work(batch: list[Candidate]) -> None:
        sited = [c for c in batch if has_site(c)]
        reading = _ReadAhead(deps, sited)
        try:
            work_through(batch, sited, reading)
        finally:
            reading.close()

    def work_through(batch: list[Candidate], sited: list[Candidate], reading: _ReadAhead) -> None:
        nonlocal status, message
        call_list: list[tuple[Candidate, list, str]] = []
        for n, (cand, read) in enumerate(reading.each(out_of_time), 1):
            if target_met():
                return
            if out_of_time():
                status, message = "stopped", "This run reached its time limit. The leads so far are kept."
                return
            domain = domain_of(cand.website)
            note("step", f"Reading {domain} ({n} of {len(sited)})...")
            try:
                pages = read()
            except FetchBlocked as blocked:
                site_failures[id(cand)] = (blocked.code, getattr(blocked, "target", ""))
                broken = lead_needs.broken_site_needs(cand.website, blocked.code, str(blocked), inputs.service)
                if broken:   # a website that will not open is a need, not a dead end: a call lead below
                    call_list.append((cand, broken, "their website would not open"))
                    note("result", f"{cand.name}: their website would not open ({blocked.code.replace('_', ' ')}).")
                else:
                    counts["found"] += 1
                    counts["skipped"] += 1
                    note("result", f"{cand.name}: skipped, the site could not be read ({blocked.code.replace('_', ' ')}).")
                log.info("Outreach could not read %s (%s)", domain, blocked.code)
                store.update_run(owner, run_id, **counts)
                continue
            counts["found"] += 1
            d = _judge(cand, domain, pages, inputs, sender, deps, meter, note,
                       skip_email=lambda e: store.is_suppressed(owner, e) or store.contacted(owner, e) or store.has_contact(owner, e))
            found_needs = lead_needs.site_needs(pages, inputs.service, published_email=bool(d.contact_email))
            fits = any(x.fits for x in found_needs)
            pitch = lead_needs.pitch(found_needs, inputs.service)
            if d.decision == "held" and not d.contact_email and fits and not d.reason.startswith("where the work"):
                d.next_action = "Call them"   # no email to write to, but it needs what you sell: phone them
                d.reason = f"{d.reason}. {pitch}"
            first = _first_details(pages, cand, d, found_needs, inputs.service, inputs)   # before it is saved: this may hold the lead, and a hold that is not saved has no Approve button (third independent test)
            pid = store.add_prospect(owner, run_id, cand.name, domain, cand.website, cand.source, d)
            if pid is None:   # this owner already has this contact from an earlier run
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, already in an earlier search.")
                store.update_run(owner, run_id, **counts)
                continue
            save_site_details(pid, first, pages, cand, d)
            if d.decision == "qualified":
                fill_details(owner, store.prospect(owner, pid), inputs, store=store, deps=deps, meter=meter, note=note)
            key = {"qualified": "qualified", "held": "held"}.get(d.decision, "skipped")
            counts[key] += 1
            label = {"qualified": "good fit", "held": "held for you", "skipped": "skipped"}[key]
            note("result", f"{cand.name}: {label}. {d.reason[:1].upper() + d.reason[1:]}")
            fitting = [x.gap for x in found_needs if x.fits]
            if fitting and key != "skipped":
                note("result", f"{cand.name} needs what you sell: {fitting[0]}")
            # 2026-12-21: a draft for every lead counted ready to email (cards.email_group), so the ready count and the
            # drafts agree; before, an eligible general inbox counted as ready but got no draft. Drafted only with sender details.
            blocked = bool(d.contact_email) and (store.is_suppressed(owner, d.contact_email)
                                                 or store.contacted(owner, d.contact_email))
            group = email_group(store.prospect(owner, pid), deps.fit_min, blocked) if key != "skipped" else ""
            if group and can_write:
                note("step", f"Drafting email {counts['drafted'] + 1} for {cand.name}...")
                make_draft(owner, run_id, store.prospect(owner, pid), sender, inputs, store=store, deps=deps, meter=meter, note=note)
                counts["drafted"] += 1
            if key != "skipped":
                count_lead(pid, fits, group)
            store.update_run(owner, run_id, **counts)
        if out_of_time() and not target_met():   # the time ran out while only slow sites were left
            status, message = "stopped", "This run reached its time limit. The leads so far are kept."
            return

        # Businesses with no website: the clearest need there is, and nothing to read.
        call_list += [(c, lead_needs.no_website_needs(c.listing_url or "https://www.openstreetmap.org", inputs.service),
                       "no website of their own") for c in batch if not has_site(c)]
        for cand, found_needs, why in call_list:
            if target_met():
                return
            if out_of_time():
                status, message = "stopped", "This run reached its time limit. The leads so far are kept."
                return
            if not any(x.fits for x in found_needs):   # what they lack is not what you sell: not a lead for you
                continue
            if store.known_call_lead(owner, cand.name):
                counts["found"] += 1
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, already in an earlier search.")
                continue
            d = _call_lead(cand, found_needs, inputs, deps.now_text(), why)
            finding = site_finding(cand, batch)
            if finding.get("status") in ("confirmed", "likely"):   # 2026-12-19: "no website" may no longer be true
                d.reason += f" Public records list a possible website ({finding['host']}); check it before you call."
            domain = domain_of(cand.website)
            pid = store.add_prospect(owner, run_id, cand.name, domain, cand.website if domain else "", cand.source, d)
            if pid is None:
                continue
            first = _first_details([], cand, d, found_needs, inputs.service)
            first.website_research = finding
            store.set_prospect_details(owner, pid, first.to_json())
            counts["found"] += 1
            counts["held"] += 1
            note("result", f"{cand.name}: call lead. {d.reason[:1].upper() + d.reason[1:]}")
            count_lead(pid, True, "")
            store.update_run(owner, run_id, **counts)

    def place_of(address: str) -> tuple[str, str, str]:
        m = ADDR_RE.search(address or "")
        return (m.group(1), m.group(2), m.group(3) or "") if m else ("", "", "")

    def fetch_source(url: str) -> str | None:
        return _read_source(deps, url)

    def work_pro(batch: list[Candidate]) -> None:
        """2026-11-26 (Outreach Pro): every candidate that passes the free first screen gets one cited research brief;
        a lead is a business in the area that needs what is sold and can be reached; every lead gets an email draft, a
        call opener and a text, with or without an address to send to."""
        nonlocal status, message, leads, emailable
        with_site, without = [c for c in batch if has_site(c)], [c for c in batch if not has_site(c)]
        ordered = without + with_site if lead_needs.no_site_first(inputs.service) else with_site + without
        for cand in ordered:
            if target_met():
                return
            if out_of_time():
                status, message = "stopped", "This run reached its time limit. The leads so far are kept."
                return
            domain = domain_of(cand.website)
            pages: list = []
            found_needs: list = []
            pro_finding: dict[str, Any] = {}
            if domain:
                note("step", f"Reading {domain}...")
                try:
                    pages = collect_pages(deps.fetcher_factory(cand.website), cand.website, outreach=True)
                except FetchBlocked as blocked:
                    site_failures[id(cand)] = (blocked.code, getattr(blocked, "target", ""))
                    found_needs = lead_needs.broken_site_needs(cand.website, blocked.code, str(blocked), inputs.service)
                    if not found_needs:
                        counts["found"] += 1
                        counts["skipped"] += 1
                        note("result", f"{cand.name}: skipped, the site could not be read ({blocked.code.replace('_', ' ')}).")
                        store.update_run(owner, run_id, **counts)
                        continue
            elif store.known_call_lead(owner, cand.name):
                counts["found"] += 1
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, already in an earlier search.")
                continue
            counts["found"] += 1
            when = deps.now_text()
            if pages:
                d = qualify(cand.name, domain, pages, inputs, when, near=near)
                found_needs = lead_needs.site_needs(pages, inputs.service, published_email=bool(d.contact_email))
            else:
                d = Decision(decision="held", reason="where the work would happen is not shown on the organization's pages")
                pro_finding = site_finding(cand, batch)
                if pro_finding.get("status") in ("confirmed", "likely"):
                    # 2026-12-19: public records list a possible website, so "no website" is not claimed in a draft
                    d.reason += f". Public records list a possible website ({pro_finding['host']}); check it first"
                elif not found_needs:
                    found_needs = lead_needs.no_website_needs(cand.listing_url or "https://www.openstreetmap.org",
                                                              inputs.service)
            email = (d.contact_email or "").lower()
            if d.decision == "skipped" or (email and (store.is_suppressed(owner, email) or store.contacted(owner, email)
                                                       or store.has_contact(owner, email))):
                why = d.reason if d.decision == "skipped" else "already contacted or in an earlier search"
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, {why}.")
                if d.decision == "skipped":
                    store.add_prospect(owner, run_id, cand.name, domain, cand.website, cand.source, d)
                store.update_run(owner, run_id, **counts)
                continue
            # 2026-12-08 (focus review): a business with no website and no known address is looked up on Google
            # listings first. In the eval, about 52 of 61 such businesses were researched (paid) and then held because
            # their location could not be confirmed. Found: its Google address is used for the area check. Not found
            # there: skipped with no paid research.
            if not domain and not cand.address and deps.places is not None and not inputs.no_area:
                from gambit.outreach.places import locate
                got, hit = locate(deps.places, cand.name, first_place, owner)
                if got == "found" and hit:
                    cand = replace(cand, address=hit["address"], listing_url=cand.listing_url or hit["listing_url"])
                elif got == "none":
                    d.decision, d.reason = "skipped", f"not found on Google listings near {first_place}, so no research was paid for"
                    counts["skipped"] += 1
                    note("result", f"{cand.name}: skipped, {d.reason}.")
                    store.add_prospect(owner, run_id, cand.name, domain, cand.website, cand.source, d)
                    store.update_run(owner, run_id, **counts)
                    continue
            free_gaps = [n.gap for n in found_needs if n.fits]
            if pages and not free_gaps and lead_needs.screenable(inputs.service):
                # 2026-11-28: their own site shows nothing the service would fix, so no paid brief is spent on them
                d.decision, d.reason = "skipped", f"their website already shows nothing {inputs.service.lower()} would fix"
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, {d.reason}.")
                store.add_prospect(owner, run_id, cand.name, domain, cand.website, cand.source, d)
                store.update_run(owner, run_id, **counts)
                continue
            # 2026-12-08: research on the same business for the same offer within 30 days is reused (shared, no AI
            # cost); new research is checked against its source pages, not only Claude's citations
            bkey = business_key(cand.name, domain, places)
            raw = deps.cache.get_brief(bkey, inputs.service) if deps.cache is not None else None
            if raw is not None:
                note("step", f"Reusing recent research on {cand.name} (no AI cost)...")
            else:
                note("step", f"Researching {cand.name}...")
                try:
                    raw = meter.call(PURPOSE_BRIEF, MAX_BRIEF_INPUT, MAX_BRIEF_OUTPUT,
                                     lambda: deps.researcher.research(cand.name, cand.website if domain else "",
                                                                      "anywhere (no fixed area)" if inputs.no_area
                                                                      else f"within {radius or 25} miles of {places}",
                                                                      inputs.service, free_gaps),
                                     client=deps.researcher, max_searches=MAX_BRIEF_SEARCHES)
                    _thought(note, deps.researcher)
                except BudgetStop:
                    raise
                except Exception as error:   # a failed brief never stops the run: the free checks still stand
                    log.info("Outreach brief failed (%s)", getattr(error, "code", type(error).__name__))
                    note("result", f"Research on {cand.name} did not work this time; only the free checks are used.")
                    raw = {"text": "", "citations": []}
                if raw.get("text"):
                    raw = add_page_sources(raw, pages, fetch_source)
                    if deps.cache is not None:
                        deps.cache.put_brief(bkey, inputs.service, raw)
            b: Brief = parse_brief(raw, cand.name, domain)
            # ---- area: the site's own address first, then the brief's and the listing's cited addresses
            distance = d.distance
            in_area = inputs.no_area or d.site_city is not None or d.site_zip is not None
            if not in_area:   # review I7: every address is tried before one far address skips the business
                far = None
                for addr in [a["value"] for a in b.addresses] + ([cand.address] if cand.address else []):
                    city, state, zip_code = place_of(addr)
                    if zip_code in inputs.zips or inputs.names_city(city, state):
                        in_area, distance = True, None
                    elif near is not None and (city or zip_code):
                        found = near(city, state, zip_code)
                        if found is not None:
                            in_area, distance = True, found
                        elif far is None and area is not None:
                            far = area.miles(city, state, zip_code)
                    if in_area:
                        d.site_city = d.site_city or (city or None)
                        d.site_zip = d.site_zip or (zip_code or None)
                        break
                if not in_area and far is not None:
                    d.decision, d.reason = "skipped", f"{far[0]:.0f} miles from {far[1]}, outside your 25 miles"
            if d.decision == "skipped":
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, {d.reason}.")
                store.add_prospect(owner, run_id, cand.name, domain, cand.website, cand.source, d)
                store.update_run(owner, run_id, **counts)
                continue
            # ---- reach: the site's email, else the brief's cited one (own site or a listing)
            email_from: dict[str, str] = {}
            if d.contact_email:
                email_from = {"how": "their website", "source_url": next((e.url for e in d.evidence if e.kind == "role"), "")}
            elif b.email and not d.no_email and not (store.is_suppressed(owner, b.email["value"]) or store.contacted(owner, b.email["value"])
                                  or store.has_contact(owner, b.email["value"])):
                d.contact_email, d.email_status = b.email["value"], "published"
                d.role = d.role or "published business contact"
                email_from = {"how": b.email["how"], "source_url": b.email["source_url"]}
            fits = any(n.fits for n in found_needs) or bool(b.signals)
            d.fit_score = b.fit
            # review I4: the reason shown is the cited quote, never the AI's own words
            d.fit_reason = f'"{b.signals[0]["quote"]}"' if b.signals else (free_gaps[0] if free_gaps else "")
            for s in b.signals:
                d.evidence.append(EvidenceItem(f"R{len(d.evidence) + 1}", "signal", s["source_url"], s["quote"], when,
                                               {"reason": s["text"]}))
            low_fit = b.fit is not None and b.fit < deps.fit_min
            details = _first_details(pages, cand, d, found_needs, inputs.service)
            if not pages:   # no website, or one that would not open (2026-12-19)
                details.website_research = pro_finding
            keys = {normalize_phone(c.value) for c in details.phones}
            for ph in b.phones:
                if normalize_phone(ph["value"]) not in keys and len(details.phones) < 2:
                    keys.add(normalize_phone(ph["value"]))
                    details.phones.append(Contact(ph["value"], "Main" if not details.phones else "Second location",
                                                  ph["source_url"], "web search"))
            for ad in b.addresses:
                if len(details.addresses) < 2 and all(ad["value"] != c.value for c in details.addresses):
                    details.addresses.append(Contact(ad["value"], "Main" if not details.addresses else "Second location",
                                                     ad["source_url"], "web search"))
            brief = b.to_dict()
            if cand.rating and cand.listing_url and not any(r["on"] == "Google" for r in brief["ratings"]):
                brief["ratings"].insert(0, {"stars": cand.rating, "reviews": cand.reviews or None, "on": "Google",
                                            "source_url": cand.listing_url})
            details.brief = brief
            details.distance = {"miles": distance[0], "from": distance[1]} if distance else {}
            details.email_from = email_from
            details.checked = [] if not details.missing() else ["their website", "listings", "web search"]
            reachable = bool(d.contact_email) or bool(details.phones)
            if d.no_email:   # review C1: they asked not to be emailed; the portal or a call is the way in
                d.decision = "held"
                d.next_action = d.next_action or "Register through their portal"
            elif not in_area:
                d.decision, d.reason = "held", "where they work could not be confirmed within 25 miles"
                d.next_action = "Check where they work before contacting them"
            elif low_fit:
                d.decision, d.reason = "held", f"fit only {b.fit}/10" + (f": {d.fit_reason}" if d.fit_reason else "")
                d.next_action = "Approve it if you still want to write to them"
            elif not fits:
                d.decision, d.reason = "held", "nothing found that says they need what you sell"
                d.next_action = "Look at the brief before contacting them"
            elif not reachable:
                d.decision, d.reason = "held", "no email or phone could be traced to a source"
                d.next_action = "Find the right contact yourself"
            elif d.contact_email:
                d.decision = "qualified"
                d.reason = (f"fit {b.fit}/10: " if b.fit else "") + (d.fit_reason or "in your area and a fit")
                d.next_action = inputs.next_step
            else:
                d.decision = "held"
                d.reason = (f"fit {b.fit}/10: " if b.fit else "") + (d.fit_reason or "needs what you sell") + "; no email found"
                d.next_action = "Call them"
            is_lead = in_area and not low_fit and fits and reachable and not d.no_email
            pid = store.add_prospect(owner, run_id, cand.name, domain, cand.website if domain else "", cand.source, d)
            if pid is None:
                counts["skipped"] += 1
                note("result", f"{cand.name}: skipped, already in an earlier search.")
                store.update_run(owner, run_id, **counts)
                continue
            details.lead = is_lead
            save_site_details(pid, details, pages, cand, d)
            key = "qualified" if d.decision == "qualified" else "held"
            counts[key] += 1
            note("result", f"{cand.name}: " + ("lead" if is_lead else "held for you") + f". {d.reason[:1].upper() + d.reason[1:]}")
            if is_lead:
                leads += 1
                emailable += 1 if d.contact_email else 0
                group = email_group(store.prospect(owner, pid), deps.fit_min) if d.contact_email else ""
                tally_ready(d.contact_email if group else "", domain, group)   # 2026-12-13 (owner): the same rule as a free search
                note("result", (f"Ready to email {ready} of {inputs.count}" if d.contact_email else f"To call ({to_call})")
                     + f": {cand.name}.")
                if can_write:
                    note("step", f"Writing the email, call opener and text for {cand.name}...")
                    make_draft(owner, run_id, store.prospect(owner, pid), sender, inputs, store=store, deps=deps, meter=meter,
                               note=note)
                    counts["drafted"] += 1
            store.update_run(owner, run_id, **counts)

    map_page = 0
    try:
        if inputs.anywhere:   # 2026-12-08: no map and no local listings; the web search finds them
            from gambit.outreach.sources import Found
            listed = Found()
        else:
            note("step", f"Searching {deps.source_label} in {places}...")
            if inputs.nationwide and deps.read_ahead and deps.more_candidates is not None:
                # 2026-12-21: our own list costs nothing to read further, and a longer first page keeps every reader busy
                map_page = FIRST_LIST_PAGE
                listed = deps.more_candidates(inputs, map_page, None)
            else:
                listed = deps.candidates(inputs)
        if deps.places is not None and not inputs.anywhere:   # 2026-11-26: Google listings first when the owner's key is set
            try:
                google = deps.places.find(inputs, owner)
                note("result", f"{len(google)} found on Google listings.")
                if getattr(deps.places, "last_limited", False):   # 2026-12-08: say why, not just "0 found"
                    note("result", "Google listings reached today's limit, so some places were not searched there.")
                if getattr(deps.places, "last_failed", 0):
                    note("result", f"{deps.places.last_failed} Google listings request(s) did not answer.")
                from gambit.outreach.sources import Found
                listed = Found(list(google) + list(listed), problems=list(getattr(listed, "problems", None) or []))
            except Exception as error:   # the add on never stops a run
                log.info("Outreach Google listings failed (%s)", getattr(error, "code", type(error).__name__))
                note("result", "Google listings did not answer this time; carrying on with the map and web search.")
        map_more = tuple(getattr(listed, "more", None) or ())   # places whose map page came back full
        tell_found(listed)
        for problem in getattr(listed, "problems", None) or []:
            note("result", problem)
        batch = fresh(list(listed))
        with_site = sum(1 for c in batch if has_site(c))
        if not inputs.anywhere:   # (Nationwide too: it reads the same list)
            note("result", f"{len(batch)} found on {deps.source_label}: {with_site} with a website, "
                           f"{len(batch) - with_site} without one.")
        if inputs.research_budget and not deps.config.demo and with_site < inputs.count:
            import os
            from gambit.outreach.apish_places import supplement
            try:
                extra = supplement(inputs, with_site, os.environ.get("GAMBIT_APISH_API_KEY"),
                                   store.path.with_name("apish_quota.db"))
                if extra:
                    added = fresh(extra)
                    batch.extend(added)
                    note("result", f"{len(added)} additional businesses from API.SH Maps.")
            except Exception:
                note("result", "Extra map listings unavailable. Continuing with existing results.")
        rounds, empty_rounds = 0, 0
        if deps.searcher is not None and len(batch) < SEARCH_WHEN_FEWER_THAN * inputs.count:
            batch += search_round(0)
            rounds = 1
        while True:
            (work_pro if pro else work)(batch)
            if target_met() or status != "done":
                break
            if deps.searcher is None:
                # 2026-12-12 (Leads): no web search, so read further down the map, new businesses only
                if deps.more_candidates is None or inputs.anywhere:
                    break
                if not map_more:
                    stop_reason = ("the business list has no more businesses of this kind (source exhausted)"
                                   if inputs.nationwide else
                                   "the map has no more businesses of this kind in your area (source exhausted)")
                    break
                if map_page + 1 >= MAX_MAP_PAGES:
                    stop_reason = (f"this run's work limit was reached ({MAX_MAP_PAGES} map pages, "
                                   f"{counts['found']} businesses checked; the list has more)")
                    break
                map_page += 1
                note("step", f"{progress()} so far. Looking further down the map...")
                listed = deps.more_candidates(inputs, map_page, map_more)
                map_more = tuple(getattr(listed, "more", None) or ())
                tell_found(listed)
                for problem in getattr(listed, "problems", None) or []:
                    note("result", problem)
                batch = fresh(list(listed))
                note("result", f"{len(batch)} more found on {deps.source_label}.")
                continue
            if rounds >= (PRO_MAX_ROUNDS if pro else MAX_SEARCH_ROUNDS):
                break
            note("step", f"{leads} of {inputs.count} leads so far. Asking {ai_name} to look further...")
            batch = search_round(rounds)
            rounds += 1
            empty_rounds = 0 if batch else empty_rounds + 1
            if empty_rounds >= 2 and rounds >= len(search_plan):
                note("result", f"{ai_name} found no new businesses twice in a row, so the search stops here.")
                break
    except BudgetStop as stop:
        status, message = "stopped", str(stop)
    except Exception as error:   # never show internals; the drafts so far are kept
        log.error("Outreach run failed (%s)", type(error).__name__)
        status, message = "failed", "Something went wrong during this run. The drafts so far are kept."
    if status == "done":
        if counts["found"] == 0 and searches_failed and searches_failed == searches_done:
            # 2026-12-08: a search that failed is not "nothing here"
            message = "The web search did not work this time, so nothing was found. Try again in a few minutes."
        elif counts["found"] == 0:
            message = deps.empty_message or ("No businesses matched. Describe your buyers more broadly." if inputs.anywhere else
                                             "Solwise's business list has no businesses of this kind. Try another kind of "
                                             "buyer under Search options." if inputs.nationwide else   # 2026-12-13 (review)
                                             "No businesses were found for these places. Try other cities, ZIP codes or kinds of buyer.")
        elif count_ready:   # 2026-12-13: the target is businesses ready to email; calls are reported apart
            found = f"{ready} of {inputs.count} businesses ready to email found, plus {to_call} to call"
            if ready >= inputs.count:
                message = f"{found}."
            else:
                more = ("Nationwide covers only the states listed beside it." if inputs.nationwide else
                        "Add nearby cities or ZIP codes to find the rest.")
                where = ""
                if searches_done:   # 2026-12-13: a paid search says which searches it used, as before
                    ok = searches_done - searches_failed
                    where = (f" in {'' if inputs.anywhere else 'the map and '}{ok} web search{'es' if ok != 1 else ''}"
                             + (f" ({searches_failed} more did not work)" if searches_failed else ""))
                why = stop_reason or (f"no more businesses were found{where} that need {inputs.service} and can be emailed "
                                      "(source exhausted)")
                message = f"Only {found}: the search stopped because {why}. {more}"
        elif leads >= inputs.count and pro:
            # 2026-12-08: say how many can be emailed; a draft without an address is for calling or texting
            message = (f"{leads} of {inputs.count} leads found: {emailable} with an email address, {leads - emailable} to "
                       "call. Each has an email draft, a call opener and a text.")
        elif leads >= inputs.count:
            message = f"{leads} of {inputs.count} leads found ({counts['drafted']} emails drafted, {leads - counts['drafted']} to call)."
        else:
            ok = searches_done - searches_failed
            web = f"{ok} web search{'es' if ok != 1 else ''}" + (f" ({searches_failed} more did not work)" if searches_failed else "")
            searched = (web if inputs.anywhere else f"the map and {web}") if searches_done else deps.source_label
            more = ("Describe your buyers more broadly to find the rest." if inputs.anywhere
                    else "Add nearby cities or ZIP codes to find the rest.")
            message = (f"Only {leads} of {inputs.count} leads found in {searched}: no more businesses were found "
                       f"that need {inputs.service} and can be reached. {more}")
            if stop_reason:
                message = (f"Only {leads} of {inputs.count} leads found in {searched}: the search stopped because "
                           f"{stop_reason}. {more}")
    elif count_ready and status == "stopped" and message.startswith("This run used its spending budget"):
        # 2026-12-13 (owner): a spend limit, said as one: the user's approved amount, or this run's own budget
        limit = (f"paid research reached the ${deps.research_budget / 1_000_000:.2f} you approved" if deps.research_budget
                 else f"this run's AI spending budget (${meter.cap / 1_000_000:.2f}) was reached")
        message = (f"{ready} of {inputs.count} businesses ready to email found, plus {to_call} to call: the search stopped "
                   f"because {limit} (${meter.spent / 1_000_000:.2f} spent), not because the list ran out. The leads so "
                   "far are kept.")
    elif count_ready and status == "stopped" and message.startswith("This run reached its time limit"):
        message = (f"{ready} of {inputs.count} businesses ready to email found, plus {to_call} to call: the search stopped "
                   f"because this run's time limit was reached ({deps.max_seconds // 60} minutes, {counts['found']} "
                   "businesses checked), not because the list ran out. The leads so far are kept.")
    elif leads:
        message += f" {leads} of {inputs.count} leads found so far."
    if count_ready and ready and "businesses ready to email found" in message:
        message += " " + ready_breakdown(by_group["named"], by_group["business"])
    spend = {} if meter.run is not None else {"cost_micro": meter.spent}   # a paid search counted its spend as it went
    store.update_run(owner, run_id, status=status, message=message, **spend, **counts)
    note("result", ("Done. " if status == "done" else "Stopped. ") + message)


def free_path(deps: RunDeps) -> bool:
    """2026-12-13: no web search and no research (calls apart)."""
    return deps.searcher is None and deps.researcher is None


PAID_PARTS = ("searcher", "researcher", "assessor", "detailer", "places", "writer")


def for_search(deps: RunDeps, inputs: RunInputs) -> RunDeps:
    """2026-12-13 (owner): the dependencies one search may use. A free search (no research budget approved) gets no
    paid provider at all, even on a server with paid keys: no AI web search, research, fit check, details search,
    Google listings or AI writing (emails are written by the free writer). A paid search keeps them, capped by its
    budget in ``_Meter``."""
    if inputs.research_budget > 0:
        return replace(deps, research_budget=inputs.research_budget)
    return replace(deps, **{part: None for part in PAID_PARTS})


def for_run(deps: RunDeps, run: dict[str, Any]) -> RunDeps:
    """2026-12-14 (owner): what an action on one search's lead (Write email, Approve, Write it again) may use. A lead
    from a free search is written by the free writer with no paid lookup; a paid search keeps only what is left of the
    budget the user approved for it. Old searches saved before the choice existed have no approved budget: free."""
    inputs = RunInputs.from_dict(run.get("inputs") or {})
    left = max(0, inputs.research_budget - int(run.get("cost_micro") or 0))
    return for_search(deps, replace(inputs, research_budget=left))


def run_meter(owner: str, deps: RunDeps, store: OutreachStore, run: dict[str, Any]) -> _Meter:
    """The meter for an action on a search's lead: on a paid search every call is reserved against what is left of
    the approved budget, atomically, and counted on the search as it happens (2026-12-14, owner)."""
    approved = RunInputs.from_dict(run.get("inputs") or {}).research_budget
    return _Meter(owner, deps, run=(store, run["id"], approved) if deps.research_budget > 0 else None)


def offers_research(deps: RunDeps) -> bool:
    """Whether this server can do paid research at all (shown as a separate choice on the form)."""
    return deps.researcher is not None


def start_background(owner: str, run_id: int, *, store: OutreachStore, deps: RunDeps) -> threading.Thread:
    thread = threading.Thread(target=execute, args=(owner, run_id), kwargs={"store": store, "deps": deps},
                              name=f"outreach-run-{run_id}", daemon=True)
    thread.start()
    return thread


def recover(store: OutreachStore) -> int:
    """At startup: runs left 'running' by a restart become 'interrupted'; drafts left 'submitting' become 'uncertain'."""
    store.release_submitting()
    return store.mark_interrupted()

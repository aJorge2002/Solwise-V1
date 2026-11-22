"""One outreach run (2026-11-21): candidates -> the candidate's own pages -> qualification with evidence -> drafts.

``execute`` is the synchronous core (pure apart from the injected dependencies). ``start_background`` runs it in a daemon
thread after the user's Run press; the run page shows its progress. Hard caps: the requested count (at most 25 drafts),
600 seconds of wall time, the per run spending cap and the user's AI limits in the ledger. Paid calls are reserved at
their worst case before the request and settled after it; one request, no retry. Nothing is ever sent from here."""

from __future__ import annotations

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
from gambit.outreach.openai_client import MAX_SEARCH_TOKENS, MAX_WRITE_TOKENS
from gambit.outreach.qualify import qualify
from gambit.outreach.sources import Candidate, collect_pages, dedupe, domain_of
from gambit.outreach.store import OutreachStore
from gambit.research.safe_fetch import FetchBlocked

log = logging.getLogger(__name__)
MAX_SECONDS = 600
PROVIDER = "openai"
PURPOSE_WRITE = "outreach_draft"
PURPOSE_SEARCH = "outreach_search"
MAX_WRITE_OUTPUT = MAX_WRITE_TOKENS     # worst case reserved = the most the client lets the model produce
MAX_SEARCH_INPUT, MAX_SEARCH_OUTPUT = 20_000, MAX_SEARCH_TOKENS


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
    empty_message: str | None = None     # shown when no candidate was found at all (for example: no search set up)
    clock: Callable[[], float] = time.monotonic
    max_seconds: int = MAX_SECONDS
    now_text: Callable[[], str] = field(default=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


class _Meter:
    """Per run spending: the run cap here, the user's and the app's limits in the ledger."""

    def __init__(self, owner: str, deps: RunDeps) -> None:
        self.owner, self.deps, self.spent = owner, deps, 0

    def call(self, purpose: str, est_input: int, max_output: int, fn: Callable[[], tuple[Any, int, int]]) -> Any:
        cfg = self.deps.config.openai
        if cfg is None:
            raise BudgetStop("Paid writing is not set up.")
        worst = cfg.pricing.cost_micro(est_input, max_output)
        if self.spent + worst > self.deps.config.run_max_micro:
            raise BudgetStop("This run used its spending budget. The drafts so far are kept.")
        try:
            reservation = self.deps.ledger.reserve(self.owner, provider=PROVIDER, model=cfg.model, purpose=purpose,
                                                   max_cost_micro=worst, limits=self.deps.limits, credits=0)
        except BudgetExceeded:
            raise BudgetStop("Your AI budget is used up for now. The drafts so far are kept.") from None
        try:
            result, inp, out = fn()
        except Exception as error:
            code = getattr(error, "code", "unexpected")
            self.deps.ledger.fail(reservation, error_code=str(code), charge_micro=worst if code in ("timeout", "unexpected") else 0)
            self.spent += worst if code in ("timeout", "unexpected") else 0
            raise
        cost = cfg.pricing.cost_micro(inp, out) if inp or out else worst
        self.deps.ledger.settle(reservation, input_tokens=inp or est_input, output_tokens=out or max_output,
                                tokens_reported=bool(inp or out), cost_micro=cost)
        self.spent += cost
        return result


def make_draft(owner: str, run_id: int, prospect: dict[str, Any], sender: dict[str, Any], inputs: RunInputs, *,
               store: OutreachStore, deps: RunDeps, meter: _Meter) -> int:
    """Write, check and save one draft for a qualified (or approved) prospect. Returns the draft id. A draft that still
    fails the copy checks after one repair is saved as held with its problems."""
    packet = build_packet(sender, inputs, prospect)
    if deps.writer is None:
        draft = offline_write(packet)
    else:
        est = len(SYSTEM_PROMPT) // 3 + len(str(packet)) // 3 + 50
        draft = meter.call(PURPOSE_WRITE, est, MAX_WRITE_OUTPUT, lambda: deps.writer.write(packet))
    problems = copy_problems(packet, draft, sender, prospect)
    if problems:
        repaired = offline_repair(draft, protected_spans(sender, prospect))
        if copy_problems(packet, repaired, sender, prospect) and deps.writer is not None:
            est = len(SYSTEM_PROMPT) // 3 + len(str(packet)) // 3 + 400
            try:
                repaired = meter.call(PURPOSE_WRITE, est, MAX_WRITE_OUTPUT,
                                      lambda: deps.writer.write(packet, repair_notes=problems, previous=draft))
            except BudgetStop:
                pass
        draft, problems = repaired, copy_problems(packet, repaired, sender, prospect)
    return store.add_draft(owner, run_id, prospect["id"], draft["subject"], draft["body"], draft.get("facts_used", []),
                           "held" if problems else "proposed", problems)


def execute(owner: str, run_id: int, *, store: OutreachStore, deps: RunDeps) -> None:
    run = store.run(owner, run_id)
    if run is None:
        return
    inputs = RunInputs.from_dict(run["inputs"])
    sender = store.sender(owner)
    if not sender or not sender.get("business_name") or not any(f.get("approved") for f in sender.get("facts", [])):
        store.update_run(owner, run_id, status="failed", message="Add your sender details and one approved fact first.")
        return
    started = deps.clock()
    meter = _Meter(owner, deps)
    counts = {"found": 0, "qualified": 0, "held": 0, "skipped": 0, "drafted": 0}
    status, message = "done", ""
    try:
        candidates = list(deps.candidates(inputs))
        if deps.searcher is not None:
            from gambit.outreach.sources import search_query
            query = search_query(inputs)
            try:
                candidates += meter.call(PURPOSE_SEARCH, MAX_SEARCH_INPUT, MAX_SEARCH_OUTPUT, lambda: deps.searcher.search(query))
            except BudgetStop:
                raise
            except Exception as error:
                log.info("Outreach search failed (code=%s)", getattr(error, "code", type(error).__name__))
        for cand in dedupe(candidates):
            if counts["drafted"] >= inputs.count:
                break
            if deps.clock() - started > deps.max_seconds:
                status, message = "stopped", "This run reached its time limit. The drafts so far are kept."
                break
            counts["found"] += 1
            domain = domain_of(cand.website)
            try:
                pages = collect_pages(deps.fetcher_factory(cand.website), cand.website)
            except FetchBlocked as blocked:
                counts["skipped"] += 1
                log.info("Outreach could not read %s (%s)", domain, blocked.code)
                store.update_run(owner, run_id, **counts)
                continue
            d = qualify(cand.name, domain, pages, inputs, deps.now_text())
            pid = store.add_prospect(owner, run_id, cand.name, domain, cand.website, cand.source, d)
            if pid is None:   # this owner already has this contact from an earlier run
                counts["skipped"] += 1
                store.update_run(owner, run_id, **counts)
                continue
            key = {"qualified": "qualified", "held": "held"}.get(d.decision, "skipped")
            counts[key] += 1
            if d.decision == "qualified" and not store.is_suppressed(owner, d.contact_email or "") \
                    and not store.contacted(owner, d.contact_email or ""):
                make_draft(owner, run_id, store.prospect(owner, pid), sender, inputs, store=store, deps=deps, meter=meter)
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


def start_background(owner: str, run_id: int, *, store: OutreachStore, deps: RunDeps) -> threading.Thread:
    thread = threading.Thread(target=execute, args=(owner, run_id), kwargs={"store": store, "deps": deps},
                              name=f"outreach-run-{run_id}", daemon=True)
    thread.start()
    return thread


def recover(store: OutreachStore) -> int:
    """At startup: runs left 'running' by a restart become 'interrupted'; drafts left 'submitting' become 'uncertain'."""
    store.release_submitting()
    return store.mark_interrupted()

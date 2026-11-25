"""The two-layer check on a held file: layer 1 is Python (the importer or engine plus an independent cross-check), layer 2 is the AI
second check (design: .kiro/specs/solwise-two-layer-check/design.md). One click, one metered request per file, nothing sent without
the tick. A concern from either layer blocks saving until the owner decides. Decisions and the AI outcome live with the held file."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.books_import.grid import GridError, read_grid
from gambit.research import groq
from gambit.review import ai_review
from gambit.review.crosscheck import balance_crosscheck, batch_crosscheck, pl_crosscheck, sales_crosscheck
from gambit.crm_import.detect import DOC_KINDS
from gambit.review.crm import (aging_crosscheck, aging_facts, cashflow_crosscheck, cashflow_facts, pipeline_crosscheck, pipeline_facts, stock_crosscheck, stock_facts,
                               targets_crosscheck, targets_facts)
from gambit.review.facts import Facts, balance_facts, pl_facts, sales_facts
from gambit.review.model import Concern, ReviewState, label, open_concerns, save_blocker
from gambit.sales_import.reader import read_sales_grid

REVIEWED_KINDS = ("pl", "sales", "balance", "pipeline", "targets", "cashflow", "stock", "receivables", "payables")


def _ready(result: Any) -> bool:
    """P&L and sales have separate ImportStatus enums; both say "ready" when layer 1 is done."""
    return str(getattr(result.status, "value", result.status)).lower().endswith("ready")


def second_check_required(environ: Any) -> bool:
    """On unless the server sets GAMBIT_SECOND_CHECK=off (used by tests that predate the second layer)."""
    source = environ if environ is not None else os.environ  # a live server passes no dict: use the real environment
    return str(source.get("GAMBIT_SECOND_CHECK", "on")).strip().lower() != "off"


class ReviewFlow:
    def __init__(self, *, held: Callable[[], Any], ledger: Callable[[], Any], client_factory: Callable[[], Any],
                 environ: Callable[[], Any], pricing: Any, limits: Any, pl_result: Callable[[Any], Any], sales: Any, balance: Any, docs: Any = None) -> None:
        self.held, self.ledger, self.client_factory, self.environ = held, ledger, client_factory, environ
        self.pricing, self.limits, self.pl_result, self.sales, self.balance, self.docs = pricing, limits, pl_result, sales, balance, docs

    # ---------------------------------------------------------------- layer 1: Python, ready or not

    def ai_possible(self) -> bool:
        return bool(groq.api_key_from(self.environ()))

    def required(self) -> bool:
        return second_check_required(self.environ())

    def python_layer(self, record: Any) -> tuple[Facts | None, tuple[Concern, ...]]:
        """(what layer 2 may see, Python's own cross-check concerns incl. an identical file in the same batch)."""
        facts, concerns = self._python_layer(record)
        if record.batch_id:
            mates = self.held().batch(record.owner_id, record.batch_id)
            concerns = concerns + batch_crosscheck([(r.upload_id, r.filename or "a file", r.sha256) for r in mates]).get(record.upload_id, ())
        return facts, concerns

    def _python_layer(self, record: Any) -> tuple[Facts | None, tuple[Concern, ...]]:
        facts, concerns = self._build(record)
        return (self._with_notes(facts, record) if facts is not None else None), concerns

    @staticmethod
    def _with_notes(facts: Facts, record: Any) -> Facts:
        """What the AI cannot see or was told by the owner, so it does not mistake either for an error."""
        notes = ["Python adds up every row of the file. You see only some rows, so rows that do not add up to a total are expected."]
        order = getattr(getattr(record, "sales_options", None), "date_order", None)
        if order in ("DMY", "MDY"):
            notes.append("The owner chose the date order " + ("day.month.year" if order == "DMY" else "month.day.year")
                         + ", so 08.05.2026 is correctly read that way.")
        if facts.kind == "sales_targets_and_commission":
            notes.append("The sheet's own percentage, commission and total cells are not used: Python recalculates attainment (actuals over target), "
                         "commission and team totals from the rep rows, so a difference from the sheet's cell is expected, not an error.")
        return replace(facts, counts={**facts.counts, "notes": notes})

    def _build(self, record: Any) -> tuple[Facts | None, tuple[Concern, ...]]:
        if record.kind not in REVIEWED_KINDS:
            return None, ()
        try:
            if record.kind == "pl":
                result = self.pl_result(record)
                if not _ready(result):
                    return None, ()
                return pl_facts(result, read_grid(record.data).rows), pl_crosscheck(result)
            if record.kind == "sales":
                result = self.sales.result(record)
                if not _ready(result):
                    return None, ()
                return sales_facts(result, read_sales_grid(record.data).rows, record.sha256), sales_crosscheck(result)
            if record.kind in DOC_KINDS:
                result = self.docs.result(record)
                if result.status != "ready":
                    return None, ()
                analysis = self.docs.analysis(record, result)
                grid = read_grid(record.data)
                if record.kind == "cashflow":
                    from gambit.crm_import.cashflow import sent_columns
                    return cashflow_facts(result, analysis, grid.rows, sent_columns(record.data)), cashflow_crosscheck(result, analysis)
                if record.kind in ("receivables", "payables"):
                    return aging_facts(result, analysis, grid.rows, record.sha256), aging_crosscheck(result, analysis)
                if record.kind == "stock":
                    from gambit.crm_import.stock import sent_columns as stock_columns
                    return stock_facts(result, analysis, grid.rows, record.sha256, stock_columns(record.data)), stock_crosscheck(result, analysis)
                if record.kind == "pipeline":
                    from gambit.crm_import.pipeline import SYNONYMS as P_SYN
                    from gambit.crm_import.headers import find_header as _find
                    cols = _find(grid, P_SYN, ("stage", "amount"))[1]
                    return pipeline_facts(result, analysis, grid.rows, record.sha256, cols), pipeline_crosscheck(result, analysis)
                from gambit.crm_import.targets import SYNONYMS as T_SYN
                from gambit.crm_import.headers import find_header as _find
                from gambit.crm_import.targets import QUARTER, norm as _norm
                header, cols = _find(grid, T_SYN, ("rep", "target"))
                cols = {**cols, **{f"q{QUARTER.match(_norm(h)).group(1)}": i for i, h in enumerate(grid.rows[header]) if QUARTER.match(_norm(h))}}
                return targets_facts(result, analysis, grid.rows, cols), targets_crosscheck(result, analysis)
            view = to_dict(analyze_balance_sheet(record.data, self.balance.options(record)))
            if view["status"] != "ready":
                return None, ()
            return balance_facts(view, read_grid(record.data).rows), balance_crosscheck(view)
        except GridError:
            return None, ()

    @staticmethod
    def fingerprint(facts: Facts) -> str:
        return hashlib.sha256(facts.to_prompt().encode("utf-8")).hexdigest()

    def state(self, record: Any, facts: Facts | None) -> ReviewState:
        """The AI outcome for this file as it is NOW: a review of an older reading of the file counts as not run."""
        state = record.review if isinstance(record.review, ReviewState) else ReviewState()
        if facts is not None and state.status in ("done", "incomplete") and state.fingerprint != self.fingerprint(facts):
            return ReviewState()
        return state

    # ---------------------------------------------------------------- what the page shows and what saving needs

    def gate(self, record: Any) -> str | None:
        """Why this file cannot be saved yet, or None. Applies to every reviewed kind once layer 1 is ready."""
        if not self.required() or record.kind not in REVIEWED_KINDS:
            return None
        facts, python_concerns = self.python_layer(record)
        if facts is None:
            return None  # layer 1 is not ready: its own questions and problems already block saving
        return save_blocker(self.state(record, facts), python_concerns, self.ai_possible())

    def label_for(self, record: Any) -> str:
        facts, _ = self.python_layer(record)
        return label(self.state(record, facts), self.ai_possible())

    def context(self, record: Any) -> dict[str, Any]:
        """Everything the review panel needs; ``applicable`` False hides it (not a reviewed kind, or layer 1 not ready)."""
        if not self.required() or record.kind not in REVIEWED_KINDS:
            return {"applicable": False}
        facts, python_concerns = self.python_layer(record)
        if facts is None:
            return {"applicable": False, "waiting": True}
        state = self.state(record, facts)
        open_now = open_concerns(state, python_concerns)
        shown = []
        for concern in (*python_concerns, *state.concerns):
            rows = []
            figure = next((f for f in facts.figures if f["id"] == concern.ref), None)
            numbers = figure["rows"] if figure else ([int(concern.ref[1:])] if concern.ref[1:].isdigit() and concern.ref.startswith("r") else [])
            for number in numbers[:3]:
                if str(number) in facts.rows:
                    rows.append({"number": number, "cells": facts.rows[str(number)]})
            shown.append({"id": concern.id, "title": concern.title, "explanation": concern.explanation, "source": concern.source,
                          "value": concern.value, "label": figure["label"] if figure else "", "rows": rows,
                          "open": concern.id not in state.decided})
        return {"applicable": True, "status": state.status, "message": state.message, "sampled": facts.sampled, "concerns": shown,
                "open_count": len(open_now), "ai_possible": self.ai_possible(), "stale_note": record.review is not None and state.status == "not_run",
                "blocker": save_blocker(state, python_concerns, self.ai_possible()), "python_only": state.status != "done",
                "label": label(state, self.ai_possible()), "credits": ai_review.CREDITS, "upload_id": record.upload_id}

    # ---------------------------------------------------------------- actions

    def client(self) -> Any | None:
        key = groq.api_key_from(self.environ())
        factory = self.client_factory()
        return factory(key) if key and factory is not None else (groq.GroqClient(key) if key else None)

    def run(self, owner_id: str, record: Any) -> str:
        """Run layer 2 for one file. Returns "" or a plain-words reason it did not run. Never called without the owner's tick."""
        facts, _ = self.python_layer(record)
        if facts is None:
            return "Answer the open questions first: the AI check starts once the Python check is ready."
        outcome = ai_review.review(facts, owner_id=owner_id, client=self.client(), ledger=self.ledger(), pricing=self.pricing,
                                   limits=self.limits)
        old = record.review if isinstance(record.review, ReviewState) else ReviewState()
        if outcome.state in ("done", "incomplete"):
            new_ids = {c.id for c in outcome.concerns}
            state = ReviewState(outcome.state, outcome.concerns, old.decided & new_ids, facts.sampled, outcome.message,
                                self.fingerprint(facts))
        else:
            status = "unavailable" if outcome.state in ("unavailable", "limit") else "failed"
            state = ReviewState(status, (), frozenset(), facts.sampled, outcome.message)
        self.held().update_fields(owner_id, record.upload_id, review=state)
        return "" if outcome.state == "done" else outcome.message

    def decide(self, owner_id: str, record: Any, concern_id: str) -> bool:
        facts, python_concerns = self.python_layer(record)
        state = self.state(record, facts)
        if concern_id not in {c.id for c in (*python_concerns, *state.concerns)}:
            return False
        base = state if state.status != "not_run" else replace(state, status="not_run")
        self.held().update_fields(owner_id, record.upload_id, review=base.with_decision(concern_id))
        return True

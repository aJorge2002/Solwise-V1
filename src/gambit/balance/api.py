"""Public entry point: bytes in, a verified result out. Pure; no storage, network or AI."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any

from .engine import compare, evaluate
from .findings import build_findings
from .model import BalanceOptions, BalanceReject, BalanceResult, Finding, Metric
from .reader import read_statement

SCHEMA_VERSION = "gambit.balance.report.v1"


def analyze_balance_sheet(data: bytes, options: BalanceOptions | None = None) -> BalanceResult:
    try:
        statement = read_statement(data, options)
    except BalanceReject as exc:
        return BalanceResult("rejected", "", None, None, "not recorded", (), (), (), (), reject_reason=exc.message)
    common = dict(entity=statement.entity, currency=statement.currency, unit_scale=statement.unit_scale, basis=statement.basis,
                  rounding_unit=statement.rounding_unit)
    if statement.questions:
        return BalanceResult("needs_clarification", dates=(), questions=statement.questions, issues=statement.issues,
                             ignored=statement.ignored, assumptions=statement.assumptions, **common)
    evaluation = evaluate(statement)
    changes = compare(evaluation)
    issues = statement.issues + evaluation.issues
    findings = build_findings(evaluation.dates, issues, changes)
    dates = tuple(replace(d, findings=findings[d.as_at]) for d in evaluation.dates)
    return BalanceResult("ready", dates=dates, questions=(), issues=issues, ignored=statement.ignored,
                         changes=changes, optional_questions=statement.optional_questions,
                         assumptions=statement.assumptions, **common)


_CENTS = Decimal("0.01")


def _money(value: Decimal | None) -> str | None:
    """Two decimals when that loses nothing; otherwise every digit (never rounded)."""
    if value is None:
        return None
    return format(value.quantize(_CENTS), "f") if value == value.quantize(_CENTS) else format(value, "f")


def _metric(metric: Metric) -> dict[str, Any]:
    shown = None if metric.value is None else (format(metric.value, "f") if metric.exact else _money(metric.value))
    return {"status": metric.status, "value": shown, "exact": metric.exact,
            "reason": metric.reason, "evidence": list(metric.evidence)}


def _finding(finding: Finding) -> dict[str, str]:
    return {"finding": finding.finding, "evidence": finding.evidence, "impact": finding.impact,
            "next_action": finding.next_action, "uncertainty": finding.uncertainty}


def to_dict(result: BalanceResult) -> dict[str, Any]:
    """Plain JSON data: strings, ints, bools, None, lists, dicts. Money is a decimal string."""
    return {
        "schema_version": SCHEMA_VERSION,
        "status": result.status,
        "reject_reason": result.reject_reason,
        "entity": result.entity,
        "currency": result.currency,
        "unit_scale": result.unit_scale,
        "basis": result.basis,
        "rounding_tolerance": _money(result.rounding_unit),
        "dates": [
            {
                "as_at": d.as_at,
                "state": d.state,
                "balance_check": d.balance_check,
                "difference": _money(d.difference),
                "sections": {k: _money(v) for k, v in d.sections.items()},
                "metrics": {k: _metric(m) for k, m in d.metrics.items()},
                "findings": [_finding(f) for f in d.findings],
            }
            for d in result.dates
        ],
        "changes": [
            {"metric": c.metric, "from": c.from_date, "to": c.to_date, "change": _money(c.change)}
            for c in result.changes
        ],
        "questions": [{"id": q.id, "prompt": q.prompt, "choices": list(q.choices), "row": q.row} for q in result.questions],
        "optional_questions": [{"id": q.id, "prompt": q.prompt, "choices": list(q.choices), "row": q.row} for q in result.optional_questions],
        "issues": [
            {"code": i.code, "severity": i.severity, "message": i.message, "row": i.row, "as_at": i.as_at}
            for i in result.issues
        ],
        "ignored": [{"row": i.row, "text": i.text, "reason": i.reason} for i in result.ignored],
    }

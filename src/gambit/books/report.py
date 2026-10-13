"""The offline pipeline and the versioned JSON report.

``analyze_csv`` runs read -> normalise -> validate -> reconcile -> calculate -> findings and
returns an immutable :class:`Analysis`. ``build_report`` turns it into a plain dictionary that
contains only strings, integers, booleans, nulls, lists and dictionaries, so it serialises
deterministically. Money is a decimal string such as ``"95000.00"``. A ratio has two forms:
``value_exact`` is the full-precision fraction of its minor-unit operands (``"6000000/9500000"``)
and ``value`` is that fraction rounded to 6 places, half-even (``"0.631579"``, not a percentage).
Nothing is ever serialised through a binary float.

``find_reference_problems`` checks a built report for invented or dangling evidence references.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal

from gambit.books.contracts import (
    REPORT_SCHEMA_VERSION,
    FinancialSnapshot,
    Finding,
    FindingClass,
    FindingStatus,
    Issue,
    MetricResult,
    MetricStatus,
    Money,
    ResultStatus,
    Severity,
    SnapshotState,
    ValueKind,
    make_issue,
)
from gambit.books.csv_reader import CsvReadError, Limits, read_csv
from gambit.books.findings import build_findings, period_label, structural_finding
from gambit.books.metrics import (
    BASE_KEYS,
    CORE_COMPARISON_KEYS,
    CORE_PERIOD_KEYS,
    FORMULAS,
    compute_metrics,
    trace_lines,
)
from gambit.books.normalize import build_snapshot, normalize
from gambit.books.reconcile import reconcile
from gambit.books.validate import apply_line_statuses, blocked_periods, validate_snapshot

REPORT_LIMITATIONS = (
    "Input is a single-entity CSV profit-and-loss statement in USD. XLSX, other currencies and "
    "currency conversion are not supported.",
    "Stated subtotals and totals must reconcile exactly. Statements rounded to declared units are "
    "not yet supported.",
    "Values are owner-supplied and unaudited. Solwise has not confirmed them with the owner or "
    "an accountant, and cannot tell whether the records are complete or authentic.",
    "Storage, encryption, retention and owner confirmation are not part of this engine.",
    "Results describe what the statement shows. They do not explain why a number changed.",
)


@dataclass(frozen=True, slots=True)
class Analysis:
    snapshot: FinancialSnapshot | None
    source_sha256: str
    issues: tuple[Issue, ...]
    metrics: tuple[MetricResult, ...]
    findings: tuple[Finding, ...]
    blocked: dict[str, tuple[str, ...]]
    result_status: ResultStatus


def _key(metric: MetricResult) -> str:
    return metric.formula_id.rsplit(".", 1)[0]


def analyze_csv(data: bytes, limits: Limits = Limits()) -> Analysis:
    sha = hashlib.sha256(data).hexdigest()
    try:
        table = read_csv(data, limits)
    except CsvReadError as exc:
        issue = make_issue(
            exc.code, exc.message, source_ref=f"csv:row {exc.record}" if exc.record else None
        )
        return Analysis(None, sha, (issue,), (), (structural_finding(issue),), {}, ResultStatus.BLOCKED)

    normalized = normalize(table)
    snapshot = build_snapshot(normalized, source_sha256=sha, record_count=len(table.rows))
    issues = list(normalized.issues) + validate_snapshot(snapshot)
    blocked = blocked_periods(snapshot, issues)
    reconciliation, reconcile_issues = reconcile(snapshot, blocked)
    issues += reconcile_issues
    blocked = blocked_periods(snapshot, issues)
    metrics = compute_metrics(snapshot, blocked) + reconciliation

    if not snapshot.periods or len(blocked) == len(snapshot.periods):
        state = SnapshotState.BLOCKED
    elif blocked:
        state = SnapshotState.PARTIAL
    else:
        state = SnapshotState.VALIDATED
    snapshot = replace(
        snapshot, lines=apply_line_statuses(snapshot.lines, issues), validation_state=state
    )

    if not snapshot.periods:
        first_error = next(i for i in issues if i.severity is Severity.ERROR)
        findings: tuple[Finding, ...] = (structural_finding(first_error),)
    else:
        findings = build_findings(snapshot, metrics, blocked)

    core = [m for m in metrics if _key(m) in CORE_PERIOD_KEYS or _key(m) in CORE_COMPARISON_KEYS]
    if state is SnapshotState.BLOCKED:
        status = ResultStatus.BLOCKED
    elif all(m.status is MetricStatus.OK for m in core):
        status = ResultStatus.COMPLETE
    else:
        status = ResultStatus.PARTIAL
    return Analysis(snapshot, sha, tuple(issues), tuple(metrics), findings, blocked, status)


# --------------------------------------------------------------------------- JSON


def utc_now_text() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _clean_label(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", text).strip()
    cleaned = "".join(ch for ch in collapsed if unicodedata.category(ch) not in ("Cc", "Cf"))
    return cleaned[:80] or "Unnamed business"


def _value_text(metric: MetricResult) -> str | bool | None:
    value = metric.value
    if isinstance(value, Money):
        return value.format()
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def _metric_json(metric: MetricResult) -> dict[str, object]:
    formula = FORMULAS[_key(metric)]
    return {
        "id": metric.metric_id,
        "formula_id": metric.formula_id,
        "label": formula.label,
        "period_id": metric.period_id,
        "comparison_period_id": metric.comparison_period_id,
        "subject": metric.subject,
        "value_kind": str(metric.value_kind),
        "value": _value_text(metric),
        "value_exact": f"{metric.exact[0]}/{metric.exact[1]}" if metric.exact else None,
        "unit": metric.unit,
        "status": str(metric.status),
        "evidence_refs": list(metric.inputs),
        "reason": metric.reason,
        "missing": list(metric.missing),
    }


def _issue_json(issue: Issue) -> dict[str, object]:
    return {
        "error_code": issue.error_code,
        "severity": str(issue.severity),
        "explanation": issue.explanation,
        "period_id": issue.period_id,
        "source_ref": issue.source_ref,
        "line_id": issue.line_id,
        "blocks_confirmation": issue.blocks_confirmation,
        "blocks_calculation": issue.blocks_calculation,
    }


def _missing_information(analysis: Analysis) -> list[dict[str, object]]:
    snapshot = analysis.snapshot
    if snapshot is None:
        return []
    entries: list[dict[str, object]] = []
    periods = sorted(snapshot.periods, key=lambda p: (p.start_date, p.end_date))
    for period in periods:
        pid = period.period_id
        if pid in analysis.blocked:
            entries.append({
                "period_id": pid,
                "requirement": "blocking_issues_resolved",
                "label": "Resolve blocking validation issues",
                "reason": "Not analysed because of: " + ", ".join(analysis.blocked[pid]) + ".",
                "metric_id": None,
                "affects": [],
            })
            continue
        mine = {_key(m): m for m in analysis.metrics if m.period_id == pid and m.comparison_period_id is None and m.subject is None and not _key(m) == "reconciliation_check"}
        unavailable = [
            FORMULAS[k].label for k in CORE_PERIOD_KEYS
            if k not in BASE_KEYS and mine[k].status is MetricStatus.MISSING
        ]
        for key in BASE_KEYS:
            metric = mine[key]
            if metric.status is MetricStatus.MISSING:
                entries.append({
                    "period_id": pid,
                    "requirement": key,
                    "label": FORMULAS[key].label,
                    "reason": metric.reason,
                    "metric_id": metric.metric_id,
                    "affects": unavailable,
                })
        if period.accounting_basis == "unknown":
            entries.append({
                "period_id": pid,
                "requirement": "accounting_basis",
                "label": "Accounting basis (cash or accrual)",
                "reason": "Not stated. It is disclosed as unknown and never inferred.",
                "metric_id": None,
                "affects": [],
            })
    return entries


def _explanation(analysis: Analysis) -> list[str]:
    lines = [
        "Solwise calculated these results from the file you supplied using fixed formulas. No AI "
        "model was used and no external service was contacted."
    ]
    lines.append({
        ResultStatus.COMPLETE: "All supported calculations are available for the periods in the file.",
        ResultStatus.PARTIAL: "Some results are available and others are not. What is missing or "
        "blocked is listed in the report.",
        ResultStatus.BLOCKED: "No results could be calculated because of the issues listed in the "
        "report.",
    }[analysis.result_status])
    facts = [
        f.text for f in analysis.findings
        if f.classification in (FindingClass.CALCULATION, FindingClass.VERIFIED_FACT)
        and f.status is FindingStatus.VERIFIED
    ]
    lines.extend(facts)
    lines.extend(
        "Possible area to examine (not a verified cause): " + f.text
        for f in analysis.findings if f.classification is FindingClass.HYPOTHESIS
    )
    lines.append(
        "These figures describe the statement you supplied. Solwise has not audited them or "
        "confirmed that they are complete or authentic, and a calculation does not explain why a "
        "number changed."
    )
    return lines


def build_report(
    analysis: Analysis, *, business_label: str = "", generated_at: str | None = None
) -> dict[str, object]:
    snapshot = analysis.snapshot
    metrics = [_metric_json(m) for m in analysis.metrics]
    counts = {severity: 0 for severity in Severity}
    for issue in analysis.issues:
        counts[issue.severity] += 1

    periods_json: list[dict[str, object]] = []
    lines_json: dict[str, object] = {}
    snapshot_json: dict[str, object] | None = None
    if snapshot is not None:
        for period in sorted(snapshot.periods, key=lambda p: (p.start_date, p.end_date)):
            blocked_by = analysis.blocked.get(period.period_id, ())
            periods_json.append({
                "period_id": period.period_id,
                "start_date": period.start_date.isoformat(),
                "end_date": period.end_date.isoformat(),
                "label": period_label(period),
                "period_type": str(period.period_type),
                "accounting_basis": str(period.accounting_basis),
                "status": "blocked" if blocked_by else "analyzed",
                "blocked_by": list(blocked_by),
            })
        for line in snapshot.lines:
            lines_json[line.line_id] = {
                "source_ref": line.source_ref,
                "period_id": line.period_id,
                "account": line.account_label,
                "subcategory": line.subcategory,
                "original_category": line.original_category_label,
                "category": str(line.category) if line.category else None,
                "suggested_categories": list(line.suggested_categories),
                "mapping_status": str(line.mapping_status),
                "line_role": str(line.line_role),
                "value_state": str(line.value_state),
                "validation_status": str(line.validation_status),
                "amount": line.amount.format() if line.amount else None,
                "currency": line.currency or None,
            }
        snapshot_json = {
            "snapshot_id": snapshot.snapshot_id,
            "content_hash": snapshot.content_hash,
            "schema_version": snapshot.schema_version,
            "validation_state": str(snapshot.validation_state),
            "currency": snapshot.currency,
            "unit_scale": snapshot.unit_scale,
        }

    used = sorted({m.formula_id for m in analysis.metrics})
    report: dict[str, object] = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "business_label": _clean_label(business_label),
        "generated_at": generated_at or utc_now_text(),
        "result_status": str(analysis.result_status),
        "snapshot": snapshot_json,
        "reporting_periods": periods_json,
        "validation_summary": {
            "errors": counts[Severity.ERROR],
            "warnings": counts[Severity.WARNING],
            "info": counts[Severity.INFO],
            "blocks_confirmation": any(i.blocks_confirmation for i in analysis.issues),
            "blocks_calculation": any(i.blocks_calculation for i in analysis.issues),
            "issues": [_issue_json(i) for i in analysis.issues],
        },
        "metrics": metrics,
        "findings": [
            {
                "id": f.finding_id,
                "classification": str(f.classification),
                "status": str(f.status),
                "text": f.text,
                "metric_ids": list(f.metric_ids),
                "evidence_refs": list(f.evidence_refs),
                "limitations": list(f.limitations),
            }
            for f in analysis.findings
        ],
        "missing_information": _missing_information(analysis),
        "provenance_summary": {
            "source": {
                "kind": snapshot.provenance.source_kind if snapshot else "csv",
                "sha256": analysis.source_sha256,
                "record_count": snapshot.provenance.record_count if snapshot else 0,
                "parser_version": snapshot.provenance.parser_version if snapshot else None,
                "owner_confirmation": snapshot.provenance.owner_confirmation if snapshot else "not_confirmed",
            },
            "formulas": {
                fid: {
                    "label": FORMULAS[fid.rsplit(".", 1)[0]].label,
                    "expression": FORMULAS[fid.rsplit(".", 1)[0]].expression,
                }
                for fid in used
            },
            "lines": lines_json,
            "counts": {
                "lines": len(lines_json),
                "metrics": len(metrics),
                "metrics_ok": sum(1 for m in analysis.metrics if m.status is MetricStatus.OK),
                "findings": len(analysis.findings),
            },
        },
        "explanation": _explanation(analysis),
        "limitations": list(REPORT_LIMITATIONS),
    }
    problems = find_reference_problems(report)
    if problems:
        raise ValueError("Report has untraceable evidence: " + "; ".join(problems[:5]))
    return report


def to_json(report: dict[str, object]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def analyze_to_report(
    data: bytes,
    *,
    business_label: str = "",
    generated_at: str | None = None,
    limits: Limits = Limits(),
) -> dict[str, object]:
    return build_report(analyze_csv(data, limits), business_label=business_label, generated_at=generated_at)


# --------------------------------------------------------------------------- evidence check


def find_reference_problems(report: dict[str, object]) -> list[str]:
    """Return problems with evidence references in a report. An empty list means traceable.

    Every ``line:``, ``metric:`` and ``period:`` reference must exist, every calculated money or
    ratio value must trace to at least one source line, and a ``verified`` finding must rest only
    on OK metrics.
    """
    problems: list[str] = []
    metrics = {m["id"]: m for m in report["metrics"]}  # type: ignore[index, union-attr]
    lines = report["provenance_summary"]["lines"]  # type: ignore[index]
    periods = {p["period_id"] for p in report["reporting_periods"]}  # type: ignore[union-attr]

    def check(ref: str, owner: str) -> None:
        kind, _, value = ref.partition(":")
        known = {"line": lines, "metric": metrics, "period": periods}.get(kind)
        if known is None or value not in known:
            problems.append(f"{owner} cites unknown reference {ref}")

    as_results = {
        mid: MetricResult(
            metric_id=mid, formula_id=m["formula_id"], value_kind=ValueKind(m["value_kind"]),
            value=None, status=MetricStatus(m["status"]), unit="", period_id=m["period_id"],
            inputs=tuple(m["evidence_refs"]),
        )
        for mid, m in metrics.items()
    }
    for mid, metric in metrics.items():
        for ref in metric["evidence_refs"]:
            check(ref, f"metric {mid}")
        if (
            metric["status"] == "ok"
            and metric["value_kind"] in ("money", "ratio")
            and not trace_lines(mid, as_results)
        ):
            problems.append(f"metric {mid} is OK but traces to no source line")
        if metric["status"] == "ok" and metric["value_kind"] == "flag" and not metric["evidence_refs"]:
            problems.append(f"metric {mid} is OK but cites no evidence")
    for finding in report["findings"]:  # type: ignore[union-attr]
        for mid in finding["metric_ids"]:
            if mid not in metrics:
                problems.append(f"finding {finding['id']} cites unknown metric {mid}")
            elif finding["status"] == "verified" and metrics[mid]["status"] != "ok":
                problems.append(f"finding {finding['id']} is verified but {mid} is not OK")
        for ref in finding["evidence_refs"]:
            check(ref, f"finding {finding['id']}")
        if finding["status"] == "verified" and not finding["evidence_refs"]:
            problems.append(f"finding {finding['id']} is verified but cites no evidence")
    return problems
